"""Parc radio et plans de canaux (17/12/2026) : core/plan_canaux.py, core/views_parc_radio.py."""
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from core import emplacements_plan as ep
from core import plan_canaux as pc
from core.models import ContactInstitution, Institution, InstitutionType, PlanCanaux, Team

pytestmark = pytest.mark.django_db


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def asso(create_user):
    t, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    asso = Institution.objects.create(nom="Transmissions de la Loire", type=t, commune_code="42218")
    pres = create_user(username="pres@radio.fr", email="pres@radio.fr", type="UTIL_SIMPLE")
    ContactInstitution.objects.create(institution=asso, utilisateur=pres, actif=True, membre_bureau=True)
    membre = create_user(username="membre@radio.fr", email="membre@radio.fr", type="UTIL_SIMPLE")
    contact = ContactInstitution.objects.create(institution=asso, utilisateur=membre, actif=True)
    equipe = Team.objects.create(name="Alpha", institution=asso)
    equipe.members.add(membre)
    return {"asso": asso, "pres": pres, "membre": membre, "contact": contact, "equipe": equipe}


class TestRegles:

    def test_pmr446_par_numero_et_controles(self):
        c = pc.valider_canal({"famille": "PMR446", "canal": 12})
        assert c["frequence"] == Decimal("446.14375")
        assert any("8 canaux" in m for m in pc.avertissements_canal(c))
        for mauvais in ({"famille": "PMR446", "frequence": "446.2"}, {"famille": "PMR446", "canal": 3, "puissance": "2W"},
                        {"famille": "PMR446", "canal": 3, "duplex": "+", "decalage": "1"}):
            with pytest.raises(pc.ErreurCanal):
                pc.valider_canal(mauvais)

    def test_cb_amateur_et_licence(self):
        cb = pc.valider_canal({"famille": "CB", "canal": 9, "mode": "AM"})
        assert any("urgence" in m for m in pc.avertissements_canal(cb))
        relais = pc.valider_canal({"famille": "AMATEUR", "frequence": "145.6", "duplex": "-", "decalage": "0.6",
                                   "tonalite_tx": "123"})
        assert pc.frequence_emission(relais) == Decimal("145.00000")
        assert any("autorisées" in m for m in pc.avertissements_canal(relais))
        with pytest.raises(pc.ErreurCanal):
            pc.valider_canal({"famille": "AMATEUR", "frequence": "147.0"})
        with pytest.raises(pc.ErreurCanal):
            pc.valider_canal({"famille": "AMATEUR", "frequence": "145.5", "tonalite_tx": "100.5"})
        with pytest.raises(pc.ErreurCanal):
            pc.valider_canal({"famille": "DMR", "frequence": "439.1", "mode": "DMR", "dmr_couleur": 1})

    def test_famille_devinee(self):
        assert pc.deviner_famille(Decimal("446.00625")) == "PMR446"
        assert pc.deviner_famille(Decimal("27.205")) == "CB"
        assert pc.deviner_famille(Decimal("433.5")) == "AMATEUR"
        assert pc.deviner_famille(Decimal("161.2")) == "PRO"

    def test_mesh(self):
        assert pc.valider_mesh({"meshtastic": {"region": "eu_868", "preset": "long_fast", "slot": ""}}) == {
            "meshtastic": {"region": "EU_868", "preset": "LONG_FAST", "slot": None}}
        with pytest.raises(pc.ErreurCanal):
            pc.valider_mesh({"meshcore": {"frequence": "900"}})


class TestParcEtPlans:

    def _plan(self, client, asso, canaux):
        r = client.post("/api/parc-radio/plans/", {"institution": str(asso.id), "nom": "Départemental", "canaux": canaux},
                        format="json")
        assert r.status_code == 201, r.content
        return r.json()

    def test_le_bureau_gere_le_parc_et_le_simple_membre_lit(self, asso):
        client = _client(asso["pres"])
        r = client.get(f"/api/parc-radio/?institution={asso['asso'].id}")
        assert r.status_code == 200, r.content
        assert r.json()["institution"]["peut_designer"] is True
        plan = self._plan(client, asso["asso"], [{"famille": "PMR446", "canal": 3, "nom": "PMR 3"},
                                                 {"famille": "AMATEUR", "frequence": "145.5", "nom": "Appel"}])
        assert plan["licence"] and plan["avertissement_licence"]
        radio = client.post("/api/parc-radio/radios/", {
            "institution": str(asso["asso"].id), "designation": "Portable 1", "radio_genre": "PORTABLE",
            "radio_familles": ["PMR446", "AMATEUR"], "equipe": str(asso["equipe"].id), "plan_canaux": plan["id"]},
            format="json")
        assert radio.status_code == 201, radio.content
        radio = radio.json()
        assert radio["a_jour"] is False
        programmee = client.post(f"/api/parc-radio/radios/{radio['id']}/programmee/")
        assert programmee.json()["a_jour"] is True
        # Une modification des canaux monte la version : la radio est à reprogrammer.
        r = client.patch(f"/api/parc-radio/plans/{plan['id']}/", {"canaux": [{"famille": "PMR446", "canal": 4}]}, format="json")
        assert r.json()["version"] == 2 and r.json()["a_reprogrammer"] == 1
        # Le même contenu ne change pas la version.
        r = client.patch(f"/api/parc-radio/plans/{plan['id']}/", {"canaux": r.json()["canaux"]}, format="json")
        assert r.json()["version"] == 2

        membre = _client(asso["membre"])
        assert membre.get(f"/api/parc-radio/?institution={asso['asso'].id}").status_code == 403
        assert membre.patch(f"/api/parc-radio/radios/{radio['id']}/", {"designation": "x"}, format="json").status_code == 403
        mes = membre.get("/api/mes-radios/").json()
        assert [r["designation"] for r in mes["radios"]] == ["Portable 1"]
        assert mes["radios"][0]["peut_programmer"] is False
        assert mes["plans"][0]["canaux"][0]["canal"] == 4

    def test_referent_designe_par_le_bureau(self, asso):
        membre = _client(asso["membre"])
        assert membre.post("/api/parc-radio/referents/", {"contact": str(asso["contact"].id), "referent": True},
                           format="json").status_code == 403
        r = _client(asso["pres"]).post("/api/parc-radio/referents/", {"contact": str(asso["contact"].id), "referent": True},
                                       format="json")
        assert r.status_code == 200
        page = membre.get("/api/parc-radio/")
        assert page.status_code == 200 and page.json()["institution"]["peut_designer"] is False
        assert membre.get("/api/me/").json()["acces_parc_radio"] is True

    def test_une_autre_structure_reste_fermee(self, asso, create_user):
        t, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
        autre = Institution.objects.create(nom="Autre association", type=t, commune_code="42218")
        pres = asso["pres"]
        assert _client(pres).get(f"/api/parc-radio/?institution={autre.id}").status_code == 403
        assert _client(pres).post("/api/parc-radio/plans/", {"institution": str(autre.id), "nom": "x"},
                                  format="json").status_code == 403

    def test_chirp_aller_retour(self, asso):
        client = _client(asso["pres"])
        plan = self._plan(client, asso["asso"], [
            {"famille": "PMR446", "canal": 5, "nom": "PMR5", "tonalite_tx": "88.5", "tonalite_rx": "88.5"},
            {"famille": "AMATEUR", "frequence": "145.6", "duplex": "-", "decalage": "0.6", "tonalite_tx": "123", "nom": "R0"},
            {"famille": "PRO", "frequence": "161.2", "dcs_tx": 23, "dcs_rx": 23, "nom": "Pro"},
            {"famille": "AMATEUR", "frequence": "433.5", "tonalite_rx": "67", "dcs_tx": 54, "nom": "Croise"},
        ])
        csv = client.get(f"/api/parc-radio/plans/{plan['id']}/chirp/")
        assert csv.status_code == 200 and csv["Content-Type"].startswith("text/csv")
        texte = csv.content.decode()
        assert texte.startswith("Location,Name,Frequency")
        assert "446.056250" in texte and ",TSQL," in texte and ",DTCS," in texte and "DTCS->Tone" in texte
        vide = PlanCanaux.objects.create(institution=asso["asso"], nom="Copie")
        r = client.post(f"/api/parc-radio/plans/{vide.id}/chirp/", {"contenu": texte + "9,Faux,145.500000,,0,Tone,100.5,88.5,023,NN,023,Tone->Tone,FM,5.00,,,,,,,\r\n",
                                                                    "mode": "remplacer"}, format="json")
        assert r.status_code == 200, r.content
        assert r.json()["importes"] == 4 and len(r.json()["erreurs"]) == 1
        canaux = {c["nom"]: c for c in r.json()["plan"]["canaux"]}
        assert canaux["PMR5"]["famille"] == "PMR446" and canaux["PMR5"]["tonalite_rx"] == "88.5"
        assert canaux["R0"]["duplex"] == "-" and canaux["R0"]["tonalite_tx"] == "123.0"
        assert canaux["Croise"]["dcs_tx"] == 54 and canaux["Croise"]["tonalite_rx"] == "67.0"


SIGNATURE = "data:image/png;base64,iVBORw0KGgo="


class TestSortiesEtRetours:

    def _materiel(self, client, asso, **extra):
        r = client.post("/api/parc-radio/radios/", {"institution": str(asso["asso"].id), "designation": "Portable",
                                                     "radio_genre": "PORTABLE", "lot": "Valise DPS 1", **extra}, format="json")
        assert r.status_code == 201, r.content
        return r.json()

    def test_plusieurs_exemplaires_et_qr(self, asso):
        client = _client(asso["pres"])
        batteries = client.post("/api/parc-radio/radios/", {"institution": str(asso["asso"].id), "designation": "Batterie",
                                                            "radio_genre": "BATTERIE", "nombre": 3}, format="json").json()
        assert [b["designation"] for b in batteries] == ["Batterie n° 1", "Batterie n° 2", "Batterie n° 3"]
        assert batteries[0]["est_radio"] is False
        qr = client.get(f"/api/parc-radio/radios/{batteries[0]['id']}/etiquette/")
        assert qr.status_code == 200 and qr["Content-Type"] == "image/png"
        # Le simple membre lit la fiche et signale une panne, sans gérer.
        membre = _client(asso["membre"])
        fiche = membre.get(f"/api/parc-radio/radios/{batteries[0]['id']}/").json()
        assert fiche["peut_programmer"] is False
        assert membre.get(f"/api/parc-radio/radios/{batteries[0]['id']}/etiquette/").status_code == 403
        panne = membre.post(f"/api/parc-radio/radios/{batteries[0]['id']}/panne/", {"commentaire": "Ne charge plus"}, format="json")
        assert panne.json()["etat"] == "EN_PANNE"

    def test_sortie_signee_retour_et_manifestation(self, asso):
        from django.utils import timezone

        from core.models import Manifestation
        client = _client(asso["pres"])
        a = self._materiel(client, asso)
        b = self._materiel(client, asso, designation="Portable 2")
        m = Manifestation.objects.create(institution=asso["asso"], titre="Course", debut=timezone.now(),
                                         fin=timezone.now() + timezone.timedelta(hours=4), statut="PUBLIEE")
        sortie = client.post("/api/parc-radio/sorties/", {"institution": str(asso["asso"].id), "appareils": [a["id"], b["id"]],
                                                          "equipe": str(asso["equipe"].id), "manifestation": str(m.id)}, format="json")
        assert sortie.status_code == 201, sortie.content
        sortie = sortie.json()
        assert sortie["reference"].startswith("S-") and sortie["a_signer"] == ["REMET", "RECOIT"]
        # Déjà dehors : refusé.
        deux = client.post("/api/parc-radio/sorties/", {"institution": str(asso["asso"].id), "appareils": [a["id"]], "nom": "Jean"},
                           format="json")
        assert deux.status_code == 400 and "déjà sorti" in deux.json()["detail"]
        signe = client.post(f"/api/parc-radio/bons/sortie/{sortie['id']}/", {"role": "REMET", "nom": "Pres", "image": SIGNATURE},
                            format="json")
        assert signe.status_code == 200 and signe.json()["a_signer"] == ["RECOIT"]
        assert signe.json()["signatures"]["REMET"]["image"] == SIGNATURE
        assert client.post(f"/api/parc-radio/bons/sortie/{sortie['id']}/", {"role": "REMET", "nom": "X", "image": SIGNATURE},
                           format="json").status_code == 400
        # La manifestation ne se termine pas tant que du matériel est dehors.
        fin = client.post(f"/api/manifestations/{m.id}/geste/", {"geste": "terminer"}, format="json")
        assert fin.status_code == 400 and "pas rentré" in fin.json()["detail"]
        tableau = client.get(f"/api/parc-radio/sorties/?institution={asso['asso'].id}&manifestation={m.id}").json()
        assert len(tableau["dehors"]) == 1
        ligne_b = next(l for l in sortie["lignes"] if l["appareil"] == b["id"])
        retour = client.post("/api/parc-radio/retours/", {"institution": str(asso["asso"].id), "sortie": sortie["id"],
                                                          "etats": {ligne_b["id"]: "HS"}}, format="json")
        assert retour.status_code == 201, retour.content
        assert retour.json()["bilan"] == "PROBLEME" and retour.json()["reference"].startswith("R-")
        assert client.get(f"/api/parc-radio/radios/{b['id']}/").json()["etat"] == "EN_PANNE"
        assert client.post(f"/api/manifestations/{m.id}/geste/", {"geste": "terminer"}, format="json").status_code == 200
        # Le membre ne fait ni sortie ni signature.
        membre = _client(asso["membre"])
        assert membre.post("/api/parc-radio/sorties/", {"institution": str(asso["asso"].id), "appareils": [a["id"]], "nom": "x"},
                           format="json").status_code == 403


def test_une_connexion_a_part_pour_la_page(asso):
    r = _client(asso["membre"]).post("/api/token/page/")
    assert r.status_code == 200 and r.json()["access"] and r.json()["refresh"]


class TestEmplacementsMesh:

    def _defaut(self, client, asso):
        page = client.get(f"/api/parc-radio/?institution={asso['asso'].id}").json()
        plans = [p for p in page["plans"] if p["par_defaut"]]
        assert len(plans) == 1
        return plans[0]

    def test_grille_cles_et_liens(self, asso):
        from core.radio_equipe import assurer_canaux
        assurer_canaux(asso["equipe"])
        client = _client(asso["pres"])
        plan = self._defaut(client, asso)
        r = client.patch(f"/api/parc-radio/plans/{plan['id']}/", {
            "mesh": {"meshtastic": {"region": "EU_868", "preset": "LONG_FAST"}},
            "emplacements_mesh": {
                "meshtastic": [
                    {"emplacement": 0, "genre": "COMMUNAUTAIRE", "nom": "DEFAUT"},
                    {"emplacement": 1, "genre": "COMMUNAUTAIRE", "nom": "Fr_EMCOM"},
                    {"emplacement": 2, "genre": "PRIVE", "nom": "Bureau", "generer": True},
                    {"emplacement": 6, "genre": "ROLE", "role": "equipe"},
                ],
                "meshcore": [
                    {"emplacement": 0, "genre": "COMMUNAUTAIRE", "nom": "Public"},
                    {"emplacement": 1, "genre": "OUVERT", "nom": "loire-secours"},
                    {"emplacement": 2, "genre": "PRIVE", "nom": "Bureau", "cle": "00112233445566778899aabbccddeeff"},
                ]}}, format="json")
        assert r.status_code == 200, r.content
        d = r.json()
        assert d["version"] == 2
        # La page ne montre jamais les clés privées : une empreinte seulement.
        prive = next(e for e in d["emplacements_mesh"]["meshtastic"] if e["genre"] == "PRIVE")
        assert prive["cle_hex"] is None and prive["empreinte"]
        assert d["emplacements_mesh"]["meshcore"][1]["nom"] == "#loire-secours"

        # Renvoyer la grille sans les clés garde les clés.
        grille = d["emplacements_mesh"]
        r = client.patch(f"/api/parc-radio/plans/{plan['id']}/", {"emplacements_mesh": {
            "meshtastic": [{k: e[k] for k in ("emplacement", "genre", "role", "nom")} for e in grille["meshtastic"]],
        }}, format="json")
        assert r.status_code == 200, r.content
        assert r.json()["version"] == 2

        # Deux canaux au même emplacement, emplacement hors grille : refusés.
        for mauvais in ([{"emplacement": 1, "genre": "OUVERT", "nom": "a"}, {"emplacement": 1, "genre": "OUVERT", "nom": "b"}],
                        [{"emplacement": 8, "genre": "OUVERT", "nom": "a"}]):
            assert client.patch(f"/api/parc-radio/plans/{plan['id']}/", {"emplacements_mesh": {"meshtastic": mauvais}},
                                format="json").status_code == 400

        # Le gestionnaire reçoit les clés et les liens ; le rôle « équipe » est rempli pour son équipe.
        m = _client(asso["membre"]).get(f"/api/parc-radio/plans/{plan['id']}/mesh/").json()
        assert m["cles"] is True
        equipe = next(e for e in m["meshtastic"] if e["genre"] == "ROLE")
        assert equipe["cle_hex"] and not equipe["a_remplir"]
        assert m["liens"]["meshtastic"].startswith("https://meshtastic.org/e/#")
        assert m["liens"]["meshtastic_decale"] is True      # 6 → 3 : le lien range à la suite
        assert m["meshcore"][2]["lien"] == "meshcore://channel/add?name=Bureau&secret=00112233445566778899aabbccddeeff"
        qr = _client(asso["membre"]).get(f"/api/parc-radio/plans/{plan['id']}/mesh/qr/")
        assert qr.status_code == 200 and qr["Content-Type"] == "image/png"

        # La préparation de radio d'urgence suit le plan de la structure.
        from core.radio_equipe import plan_urgence
        urgence = plan_urgence(asso["equipe"], "PROD")
        noms = {(e["role"], e["nom"], e.get("emplacement")) for e in urgence["meshtastic"]}
        assert ("equipe", asso["equipe"].canal_meshtastic.nom, 6) in noms
        assert ("annonces", "Fr_EMCOM", 1) in noms         # Fr_EMCOM rangé par le plan, pas en double
        assert any(e["role"] == "structure" and e["nom"] == "Bureau" and e["emplacement"] == 2 for e in urgence["meshtastic"])

    def test_lien_meshtastic_lisible(self):
        lien = ep.lien_meshtastic_plan([{"emplacement": 0, "genre": "COMMUNAUTAIRE", "nom": "", "cle_hex": "01"},
                                        {"emplacement": 1, "genre": "PRIVE", "nom": "Bureau", "cle_hex": "ab" * 16}],
                                       {"region": "EU_868", "preset": "LONG_FAST"})
        from core.radio_equipe import lire_lien_meshtastic
        assert lire_lien_meshtastic(lien) == [("", b"\x01"), ("Bureau", b"\xab" * 16)]

    def test_un_membre_sans_radio_ni_equipe_ne_voit_pas_les_cles(self, asso, create_user):
        client = _client(asso["pres"])
        plan = self._defaut(client, asso)
        client.patch(f"/api/parc-radio/plans/{plan['id']}/", {"emplacements_mesh": {"meshcore": [
            {"emplacement": 3, "genre": "PRIVE", "nom": "Bureau", "generer": True}]}}, format="json")
        seul = create_user(username="seul@radio.fr", email="seul@radio.fr", type="UTIL_SIMPLE")
        ContactInstitution.objects.create(institution=asso["asso"], utilisateur=seul, actif=True)
        m = _client(seul).get(f"/api/parc-radio/plans/{plan['id']}/mesh/").json()
        assert m["cles"] is False and m["meshcore"][0]["cle_hex"] is None and "liens" not in m
        assert _client(seul).get(f"/api/parc-radio/plans/{plan['id']}/mesh/qr/").status_code == 403
        etranger = create_user(username="x@radio.fr", email="x@radio.fr", type="UTIL_SIMPLE")
        assert _client(etranger).get(f"/api/parc-radio/plans/{plan['id']}/mesh/").status_code == 403

    def test_aligner_sur_le_plan_partage_d_une_autre_structure(self, asso, create_user):
        t, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
        adrasec = Institution.objects.create(nom="ADRASEC 42", type=t, commune_code="42218")
        chef = create_user(username="chef@adrasec.fr", email="chef@adrasec.fr", type="UTIL_SIMPLE")
        ContactInstitution.objects.create(institution=adrasec, utilisateur=chef, actif=True, membre_bureau=True)
        c_adrasec = _client(chef)
        source = c_adrasec.post("/api/parc-radio/plans/", {"institution": str(adrasec.id), "nom": "Plan départemental",
                                                          "canaux": [{"famille": "PMR446", "canal": 5}]}, format="json").json()
        c_adrasec.patch(f"/api/parc-radio/plans/{source['id']}/", {"emplacements_mesh": {"meshtastic": [
            {"emplacement": 0, "genre": "PRIVE", "nom": "ADRA42", "generer": True}]}}, format="json")

        client = _client(asso["pres"])
        plan = self._defaut(client, asso)
        # Pas partagé : invisible et refusé.
        assert client.get(f"/api/parc-radio/plans-partages/?institution={asso['asso'].id}").json() == []
        assert client.post(f"/api/parc-radio/plans/{plan['id']}/aligner/", {"source": source["id"]},
                           format="json").status_code == 403
        c_adrasec.patch(f"/api/parc-radio/plans/{source['id']}/", {"partage": True}, format="json")
        partages = client.get(f"/api/parc-radio/plans-partages/?institution={asso['asso'].id}").json()
        assert [p["nom"] for p in partages] == ["Plan départemental"]
        r = client.post(f"/api/parc-radio/plans/{plan['id']}/aligner/", {"source": source["id"]}, format="json")
        assert r.status_code == 200, r.content
        aligne = r.json()
        assert aligne["aligne_sur"]["a_jour"] is True and aligne["par_defaut"] is True
        assert aligne["canaux"][0]["canal"] == 5 and aligne["emplacements_mesh"]["meshtastic"][0]["nom"] == "ADRA42"
        # La source change : à réaligner ; le réalignement recopie.
        c_adrasec.patch(f"/api/parc-radio/plans/{source['id']}/", {"canaux": [{"famille": "PMR446", "canal": 6}]}, format="json")
        assert client.get(f"/api/parc-radio/plans/{plan['id']}/").json()["aligne_sur"]["a_jour"] is False
        r = client.post(f"/api/parc-radio/plans/{plan['id']}/aligner/", {}, format="json").json()
        assert r["aligne_sur"]["a_jour"] is True and r["canaux"][0]["canal"] == 6
        assert client.delete(f"/api/parc-radio/plans/{plan['id']}/aligner/").json()["aligne_sur"] is None
        # Le plan de la structure ne se supprime pas.
        assert client.delete(f"/api/parc-radio/plans/{plan['id']}/").status_code == 400

    def test_l_ancienne_page_ecrit_dans_le_plan_de_la_structure(self, asso):
        client = _client(asso["pres"])
        r = client.put(f"/api/institutions/{asso['asso'].id}/plan-emplacements/",
                       {"protocole": "MESHTASTIC", "emplacements": {"crise": 3}, "supplementaires": []}, format="json")
        assert r.status_code == 200, r.content
        plan = PlanCanaux.objects.get(institution=asso["asso"], par_defaut=True)
        assert [(e.emplacement, e.genre, e.role) for e in plan.emplacements_mesh.all()] == [(3, "ROLE", "crise")]


def test_le_detenteur_note_la_programmation_avec_le_plan_de_la_structure(asso):
    client = _client(asso["pres"])
    client.get(f"/api/parc-radio/?institution={asso['asso'].id}")      # crée le plan de la structure
    radio = client.post("/api/parc-radio/radios/", {"institution": str(asso["asso"].id), "designation": "Nœud 1",
                                                    "radio_genre": "PORTABLE", "radio_familles": ["MESHTASTIC"],
                                                    "equipe": str(asso["equipe"].id)}, format="json").json()
    r = _client(asso["membre"]).post(f"/api/parc-radio/radios/{radio['id']}/programmee/")
    assert r.status_code == 200, r.content
    assert r.json()["a_jour"] is True and r.json()["plan_nom"] == "Plan de la structure"
    assert r.json()["peut_programmer"] is False
