"""Parc radio et plans de canaux (17/12/2026) : core/plan_canaux.py, core/views_parc_radio.py."""
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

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
