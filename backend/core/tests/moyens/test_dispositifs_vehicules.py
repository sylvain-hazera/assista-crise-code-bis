"""Modèles de dispositif, véhicules et prévision (16/12/2026).

« Combien de dispositifs puis-je armer samedi de 14 h à 23 h ? » : les titres qui en incluent
d'autres, les postes répétés, l'équipage des véhicules, la plage d'ouverture et les relèves.
"""
import datetime

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import (
    ContactInstitution, DisponibiliteOffre, FicheBenevole, IndisponibiliteVehicule, Institution,
    InstitutionType, Manifestation, ModeleDispositif, ModeleVehicule, Qualification, QualificationMembre,
    Vehicule,
)
from core.prevision_dispositifs import ouvertures, prevoir
from core.qualifications_incluses import equivalents, fermeture, titres_effectifs

DEMAIN = datetime.date.today() + datetime.timedelta(days=1)


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _ressource(membre, institution):
    from core.fiches_benevoles import ressource_du_benevole
    fiche, _ = FicheBenevole.objects.get_or_create(utilisateur=membre, defaults={"environment": "PROD"})
    return ressource_du_benevole(fiche, institution)[0]


def _disponible(membre, institution, jour=DEMAIN, creneaux=("MATIN", "MIDI", "SOIR", "NUIT")):
    offre = _ressource(membre, institution)
    for c in creneaux:
        DisponibiliteOffre.objects.get_or_create(offer=offre, date=jour, creneau=c,
                                                 defaults={"environment": "PROD"})


def _titre(membre, qualification, statut="VERIFIEE", expiration=None):
    QualificationMembre.objects.create(utilisateur=membre, qualification=qualification, statut=statut,
                                       date_expiration=expiration, environment="PROD")


@pytest.fixture
def titres(db):
    psc1 = Qualification.objects.create(nom="T-PSC1")
    pse1 = Qualification.objects.create(nom="T-PSE1")
    pse2 = Qualification.objects.create(nom="T-PSE2")
    permis = Qualification.objects.create(nom="T-Permis B")
    pse2.inclut.add(pse1)
    pse1.inclut.add(psc1)
    return {"psc1": psc1, "pse1": pse1, "pse2": pse2, "permis": permis}


@pytest.fixture
def asso(create_user):
    t, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    a = Institution.objects.create(nom="Secours d'essai", type=t, commune_code="29027")
    president = create_user(username="pres@dispo.fr", email="pres@dispo.fr", type="UTIL_SIMPLE")
    ContactInstitution.objects.create(institution=a, utilisateur=president, actif=True, membre_bureau=True)
    return a, president


def _membres(create_user, asso, n, prefixe="m"):
    gens = []
    for i in range(n):
        u = create_user(username=f"{prefixe}{i}@dispo.fr", email=f"{prefixe}{i}@dispo.fr", type="UTIL_SIMPLE")
        ContactInstitution.objects.create(institution=asso, utilisateur=u, actif=True)
        gens.append(u)
    return gens


def _binomes(asso, titres, multiplicateur=2, **plage):
    """Binôme de secours × n : 1 chef PSE2 + 1 équipier PSE1 par binôme."""
    client = _client(asso[1])
    reponse = client.post(reverse("modele-dispositif-list"), {
        "institution": str(asso[0].id), "nom": "Poste de secours", **plage,
        "postes": [{"nom": "Binôme de secours", "multiplicateur": multiplicateur, "besoins": [
            {"role": "Chef de binôme", "nombre": 1, "qualifications": [str(titres["pse2"].id)]},
            {"role": "Équipier", "nombre": 1, "qualifications": [str(titres["pse1"].id)]},
        ]}],
    }, format="json")
    assert reponse.status_code == 201, reponse.data
    return ModeleDispositif.objects.get(pk=reponse.data["id"])


@pytest.mark.django_db
class TestTitresInclus:

    def test_l_inclusion_est_transitive(self, titres):
        assert fermeture([titres["pse2"].id]) == {titres["pse2"].id, titres["pse1"].id, titres["psc1"].id}
        assert equivalents(titres["psc1"].id) == {titres["psc1"].id, titres["pse1"].id, titres["pse2"].id}

    def test_un_titre_perime_ou_refuse_n_inclut_rien(self, create_user, titres):
        a = create_user(username="a@t.fr", email="a@t.fr")
        b = create_user(username="b@t.fr", email="b@t.fr")
        c = create_user(username="c@t.fr", email="c@t.fr")
        _titre(a, titres["pse2"], expiration=datetime.date.today() - datetime.timedelta(days=1))
        _titre(b, titres["pse2"], statut="REFUSEE")
        _titre(c, titres["pse2"], statut="DECLAREE")
        effectifs = titres_effectifs([a.id, b.id, c.id], "PROD")
        assert a.id not in effectifs and b.id not in effectifs
        assert titres["psc1"].id in effectifs[c.id]
        assert c.id not in titres_effectifs([c.id], "PROD", verifies_seulement=True)

    def test_le_ciblage_accepte_un_titre_superieur(self, create_user, asso, titres):
        from core.ciblage_benevoles import _filtre_qualifications
        from core.models import Offer
        porteur, = _membres(create_user, asso[0], 1)
        _titre(porteur, titres["pse2"])
        offre = _ressource(porteur, asso[0])
        retenus = _filtre_qualifications(Offer.objects.filter(pk=offre.pk), [titres["pse1"]], True, "PROD")
        assert list(retenus) == [offre]


@pytest.mark.django_db
class TestModeles:

    def test_le_bureau_compose_un_vehicule_et_son_equipage(self, asso, titres):
        reponse = _client(asso[1]).post(reverse("modele-vehicule-list"), {
            "institution": str(asso[0].id), "nom": "VPSP", "places": 5, "caracteristiques": ["brancard"],
            "equipage": [
                {"role": "Conducteur", "nombre": 1, "qualifications": [str(titres["permis"].id), str(titres["pse1"].id)]},
                {"role": "Équipier", "nombre": 2, "qualifications": [str(titres["pse2"].id)]},
            ],
        }, format="json")
        assert reponse.status_code == 201, reponse.data
        roles = reponse.data["equipage_detail"]
        assert [(r["role"], r["nombre"], len(r["qualifications"])) for r in roles] == [
            ("Conducteur", 1, 2), ("Équipier", 2, 1)]

    def test_un_simple_membre_lit_mais_n_ecrit_pas(self, create_user, asso):
        membre, = _membres(create_user, asso[0], 1)
        ModeleVehicule.objects.create(institution=asso[0], nom="VL", environment="PROD")
        client = _client(membre)
        assert len(client.get(reverse("modele-vehicule-list")).data) == 1
        refus = client.post(reverse("modele-vehicule-list"), {"institution": str(asso[0].id), "nom": "Quad"},
                            format="json")
        assert refus.status_code == 403

    def test_un_etranger_ne_voit_rien(self, create_user, asso):
        ModeleVehicule.objects.create(institution=asso[0], nom="VL", environment="PROD")
        dehors = create_user(username="dehors@dispo.fr", email="dehors@dispo.fr", type="UTIL_SIMPLE")
        assert _client(dehors).get(reverse("modele-vehicule-list")).data == []

    def test_le_multiplicateur_et_l_equipage_s_ajoutent(self, asso, titres):
        vpsp = ModeleVehicule.objects.create(institution=asso[0], nom="VPSP", environment="PROD")
        vpsp.equipage.create(role="Conducteur", nombre=1)
        reponse = _client(asso[1]).post(reverse("modele-dispositif-list"), {
            "institution": str(asso[0].id), "nom": "PS", "postes": [
                {"nom": "Binôme", "multiplicateur": 3, "besoins": [{"role": "Secouriste", "nombre": 2}]},
                {"nom": "Évacuation", "vehicules": [{"modele": str(vpsp.id), "nombre": 1}],
                 "besoins": [{"role": "Chef", "nombre": 1}]},
            ]}, format="json")
        assert reponse.status_code == 201, reponse.data
        # 3 × 2 secouristes + 1 chef + 1 conducteur du VPSP
        assert reponse.data["resume"]["personnes"] == 8
        assert reponse.data["resume"]["vehicules"] == [{"modele": "VPSP", "nombre": 1}]

    def test_hors_h24_il_faut_des_heures(self, asso):
        reponse = _client(asso[1]).post(reverse("modele-dispositif-list"), {
            "institution": str(asso[0].id), "nom": "PS", "h24": False,
            "postes": [{"nom": "B", "besoins": [{"role": "S"}]}]}, format="json")
        assert reponse.status_code == 400

    def test_un_poste_vide_est_refuse(self, asso):
        reponse = _client(asso[1]).post(reverse("modele-dispositif-list"), {
            "institution": str(asso[0].id), "nom": "PS", "postes": [{"nom": "Vide"}]}, format="json")
        assert reponse.status_code == 400
        assert not ModeleDispositif.objects.exists()


@pytest.mark.django_db
class TestPrevision:

    def test_compte_les_dispositifs_et_dit_ce_qui_manque(self, create_user, asso, titres):
        dispositif = _binomes(asso, titres)            # 2 binômes : 2 PSE2 + 2 PSE1
        gens = _membres(create_user, asso[0], 5)
        for u in gens[:3]:
            _titre(u, titres["pse2"])
        for u in gens[3:]:
            _titre(u, titres["pse1"])
        for u in gens:
            _disponible(u, asso[0])
        ouverture = prevoir(dispositif, "PROD", debut=DEMAIN, fin=DEMAIN)["ouvertures"][0]
        assert ouverture["complets"] == 1
        assert sum(m["manque"] for m in ouverture["manque"]) == 3   # 4 + 4 requis, 5 présents

    def test_un_pse2_tient_un_role_de_pse1(self, create_user, asso, titres):
        dispositif = _binomes(asso, titres)
        gens = _membres(create_user, asso[0], 4)
        for u in gens:
            _titre(u, titres["pse2"])
            _disponible(u, asso[0])
        assert prevoir(dispositif, "PROD", debut=DEMAIN, fin=DEMAIN)["ouvertures"][0]["complets"] == 1

    def test_une_meme_personne_ne_compte_qu_une_fois(self, create_user, asso, titres):
        dispositif = _binomes(asso, titres, multiplicateur=1)
        u, = _membres(create_user, asso[0], 1)
        _titre(u, titres["pse2"])
        _disponible(u, asso[0])
        assert prevoir(dispositif, "PROD", debut=DEMAIN, fin=DEMAIN)["ouvertures"][0]["complets"] == 0

    def test_les_titres_declares_sont_comptes_a_part(self, create_user, asso, titres):
        dispositif = _binomes(asso, titres, multiplicateur=1)
        gens = _membres(create_user, asso[0], 2)
        _titre(gens[0], titres["pse2"])
        _titre(gens[1], titres["pse1"], statut="DECLAREE")
        for u in gens:
            _disponible(u, asso[0])
        ouverture = prevoir(dispositif, "PROD", debut=DEMAIN, fin=DEMAIN)["ouvertures"][0]
        assert (ouverture["complets"], ouverture["complets_si_titres_declares"]) == (0, 1)

    def test_la_plage_d_ouverture_decide_des_creneaux(self, create_user, asso, titres):
        """14 h → 23 h demande midi, soir et la première heure de la nuit."""
        dispositif = _binomes(asso, titres, multiplicateur=1, h24=False,
                              heure_ouverture="14:00", heure_fermeture="23:00", duree_minimale_heures=6)
        gens = _membres(create_user, asso[0], 2)
        _titre(gens[0], titres["pse2"])
        _titre(gens[1], titres["pse1"])
        _disponible(gens[0], asso[0], creneaux=("MIDI", "SOIR", "NUIT"))
        _disponible(gens[1], asso[0], creneaux=("MIDI", "SOIR"))     # part à 22 h : 8 h sur 9
        resultat = prevoir(dispositif, "PROD", debut=DEMAIN, fin=DEMAIN + datetime.timedelta(days=1))
        demain = resultat["ouvertures"][0]
        assert (demain["debut"].hour, demain["fin"].hour) == (14, 23)
        assert demain["presents_toute_l_ouverture"] == 1 and demain["presents_en_partie"] == 1
        assert demain["complets"] == 0 and demain["avec_releves"] == 1
        assert resultat["ouvertures"][1]["complets"] == 0          # le surlendemain, personne
        assert len(resultat["ouvertures"]) == 2

    def test_une_plage_qui_passe_minuit(self, asso, titres):
        dispositif = _binomes(asso, titres, multiplicateur=1, h24=False,
                              heure_ouverture="20:00", heure_fermeture="02:00")
        (a, b), = ouvertures(dispositif, debut=DEMAIN, fin=DEMAIN)[0]
        assert b - a == datetime.timedelta(hours=6)

    def test_une_manifestation_donne_son_horaire(self, create_user, asso, titres):
        from django.utils import timezone
        dispositif = _binomes(asso, titres, multiplicateur=1)
        debut = timezone.make_aware(datetime.datetime.combine(DEMAIN, datetime.time(9)))
        manif = Manifestation.objects.create(institution=asso[0], titre="Course", debut=debut,
                                             fin=debut + datetime.timedelta(hours=3), environment="PROD")
        reponse = _client(asso[1]).get(reverse("modele-dispositif-prevision", args=[dispositif.id]),
                                       {"manifestation": str(manif.id)})
        assert reponse.status_code == 200, reponse.data
        assert len(reponse.data["ouvertures"]) == 1

    def test_les_vehicules_et_leur_equipage_comptent(self, create_user, asso, titres):
        vpsp = ModeleVehicule.objects.create(institution=asso[0], nom="VPSP", environment="PROD")
        conducteur = vpsp.equipage.create(role="Conducteur", nombre=1)
        conducteur.qualifications.set([titres["permis"]])
        dispositif = ModeleDispositif.objects.create(institution=asso[0], nom="Évac", environment="PROD")
        poste = dispositif.postes.create(nom="Évacuation")
        poste.vehicules.create(modele=vpsp, nombre=1)
        u, = _membres(create_user, asso[0], 1)
        _titre(u, titres["permis"])
        _disponible(u, asso[0])

        def complets():
            return prevoir(dispositif, "PROD", debut=DEMAIN, fin=DEMAIN)["ouvertures"][0]

        sans = complets()
        assert sans["complets"] == 0 and any(m.get("vehicule") for m in sans["manque"])
        v = Vehicule.objects.create(institution=asso[0], modele=vpsp, indicatif="VPSP 1", environment="PROD")
        assert complets()["complets"] == 1
        from django.utils import timezone
        IndisponibiliteVehicule.objects.create(vehicule=v, debut=timezone.now(), motif="MAINTENANCE",
                                               environment="PROD")
        assert complets()["complets"] == 0

    def test_la_prevision_est_reservee_au_bureau(self, create_user, asso, titres):
        dispositif = _binomes(asso, titres)
        membre, = _membres(create_user, asso[0], 1)
        reponse = _client(membre).get(reverse("modele-dispositif-prevision", args=[dispositif.id]),
                                      {"debut": DEMAIN.isoformat()})
        assert reponse.status_code == 403


class TestFicheEtMaterielDuVehicule:
    """La fiche du véhicule et le matériel à bord (16/12/2026)."""

    def _vehicule(self, asso, **fiche):
        client = _client(asso[1])
        m = client.post(reverse("modele-vehicule-list"), {"institution": str(asso[0].id), "nom": "VTU"},
                        format="json").json()
        r = client.post(reverse("vehicule-list"), {"institution": str(asso[0].id), "modele": m["id"],
                                                   "indicatif": "VTU 1", **fiche}, format="json")
        assert r.status_code == 201, r.content
        return client, r.json()

    def test_la_fiche_dit_les_echeances_depassees(self, asso):
        hier = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        bientot = (datetime.date.today() + datetime.timedelta(days=10)).isoformat()
        _, v = self._vehicule(asso, marque="Renault", modele_constructeur="Master", carburant="GAZOLE",
                              kilometrage=84000, echeance_controle_technique=hier, echeance_assurance=bientot)
        assert v["marque"] == "Renault" and v["kilometrage"] == 84000
        niveaux = sorted(a["niveau"] for a in v["alertes"])
        assert niveaux == ["depasse", "proche"]

    def test_charger_puis_decharger_du_materiel(self, asso):
        from core.models import DepotStock
        client, v = self._vehicule(asso)
        url = reverse("vehicule-materiel", args=[v["id"]])
        r = client.post(url, {"designation": "Trousse de secours", "unite": "unité", "quantite": 2}, format="json")
        assert r.status_code == 200, r.content
        contenu = r.json()
        assert [(l["designation"], l["quantite"]) for l in contenu["lignes"]] == [("Trousse de secours", "2")]
        depot = DepotStock.objects.get(pk=contenu["depot"])
        assert depot.nom == "Véhicule VTU 1"

        # Un transfert depuis le local, puis un retour au local.
        local = DepotStock.objects.create(institution=asso[0], nom="Local", environment="PROD")
        article = contenu["lignes"][0]["article"]
        assert client.post(url, {"article": article, "quantite": 3, "depuis": str(local.id)},
                           format="json").status_code == 400          # le local est vide
        from core import stocks
        from core.models import ArticleStock, TypeMouvementStock
        from django.db import transaction
        with transaction.atomic():
            stocks.enregistrer(article=ArticleStock.objects.get(pk=article), depot=local,
                               type_mouvement=TypeMouvementStock.ENTREE, quantite=5)
        r = client.post(url, {"article": article, "quantite": 3, "depuis": str(local.id)}, format="json")
        assert r.json()["lignes"][0]["quantite"] == "5"
        retirer = reverse("vehicule-retirer-materiel", args=[v["id"]])
        assert client.post(retirer, {"article": article, "quantite": 1}, format="json").status_code == 400  # ni motif ni dépôt
        r = client.post(retirer, {"article": article, "quantite": 1, "motif": "Consommée"}, format="json")
        assert r.json()["lignes"][0]["quantite"] == "4"
        r = client.post(retirer, {"article": article, "quantite": 4, "vers": str(local.id)}, format="json")
        assert r.json()["lignes"] == []
        assert stocks.quantite_en_stock(ArticleStock.objects.get(pk=article), local) == 6

    def test_un_simple_membre_charge_son_vehicule(self, create_user, asso):
        """16/12/2026 : le bénévole qui fait l'inventaire de son VPSP charge et décharge (il est
        membre de l'association) ; un inconnu de l'association, non."""
        client, v = self._vehicule(asso)
        membre = _membres(create_user, asso[0], 1, prefixe="lecteur")[0]
        url = reverse("vehicule-materiel", args=[v["id"]])
        assert _client(membre).get(url).status_code == 200
        assert _client(membre).post(url, {"designation": "Couverture", "quantite": 1},
                                    format="json").status_code in (200, 201)
        inconnu = create_user(username="inconnu-vehicule@test.fr", email="inconnu-vehicule@test.fr", type="UTIL_SIMPLE")
        assert _client(inconnu).post(url, {"designation": "Couverture", "quantite": 1},
                                     format="json").status_code == 404

    def test_le_depot_suit_l_indicatif(self, asso):
        from core.models import Vehicule
        client, v = self._vehicule(asso)
        client.post(reverse("vehicule-materiel", args=[v["id"]]), {"designation": "Pelle", "quantite": 1}, format="json")
        client.patch(reverse("vehicule-detail", args=[v["id"]]), {"indicatif": "VTU 2"}, format="json")
        assert Vehicule.objects.get(pk=v["id"]).depot.nom == "Véhicule VTU 2"


class TestOrganiserLesEquipes:
    """Créer équipes, sous-équipes et spécialités, désigner chef et cadres depuis la page
    Membres (16/12/2026), avec un compte simple au bureau."""

    def test_le_bureau_cree_une_equipe_vide_puis_une_sous_equipe(self, create_user, asso):
        from core.models import Competence, Team
        client = _client(asso[1])
        secours = Competence.objects.create(nom="T-Secourisme")
        r = client.post(reverse("team-creer-equipe"), {"institution": str(asso[0].id), "nom": "Secours",
                                                        "competences": [str(secours.id)]}, format="json")
        assert r.status_code == 201, r.content
        parente = r.json()["team"]
        assert parente["competence_ids"] == [str(secours.id)]
        gens = _membres(create_user, asso[0], 3, prefixe="eq")
        r = client.post(reverse("team-creer-equipe"), {
            "institution": str(asso[0].id), "nom": "Binôme 1", "equipe_parente": parente["id"],
            "membres": [str(g.id) for g in gens[:2]], "chef": str(gens[0].id), "cadres": [str(gens[0].id)],
        }, format="json")
        assert r.status_code == 201, r.content
        sous = Team.objects.get(pk=r.json()["team"]["id"])
        assert sous.equipe_parente_id == parente["id"] or str(sous.equipe_parente_id) == parente["id"]
        assert sous.leader_id == gens[0].id
        assert list(sous.membres_encadrement.all()) == [gens[0]]
        gens[0].refresh_from_db()
        assert gens[0].type == "SECOURS"   # promu à l'encadrement

    def test_un_cadre_hors_des_membres_est_refuse(self, create_user, asso):
        gens = _membres(create_user, asso[0], 2, prefixe="hors")
        r = _client(asso[1]).post(reverse("team-creer-equipe"), {
            "institution": str(asso[0].id), "nom": "Logistique", "membres": [str(gens[0].id)],
            "cadres": [str(gens[1].id)]}, format="json")
        assert r.status_code == 400

    def test_valider_les_cadres_et_changer_le_chef(self, create_user, asso):
        from core.models import Team
        client = _client(asso[1])
        gens = _membres(create_user, asso[0], 3, prefixe="cad")
        equipe = client.post(reverse("team-creer-equipe"), {
            "institution": str(asso[0].id), "nom": "Transmissions",
            "membres": [str(g.id) for g in gens]}, format="json").json()["team"]
        r = client.post(reverse("team-definir-encadrement", args=[equipe["id"]]),
                        {"membres_encadrement": [str(gens[1].id), str(gens[2].id)]}, format="json")
        assert r.status_code == 200, r.content
        r = client.post(reverse("team-modifier-structure", args=[equipe["id"]]),
                        {"chef": str(gens[1].id), "nom": "Transmissions radio"}, format="json")
        assert r.status_code == 200, r.content
        t = Team.objects.get(pk=equipe["id"])
        assert t.name == "Transmissions radio" and t.leader_id == gens[1].id
        r = client.post(reverse("team-retirer-membres", args=[equipe["id"]]),
                        {"utilisateurs": [str(gens[1].id)]}, format="json")
        assert r.status_code == 200
        t.refresh_from_db()
        assert t.leader_id is None and gens[1] not in t.membres_encadrement.all()

    def test_pas_de_boucle_dans_l_arbre(self, asso):
        client = _client(asso[1])
        a = client.post(reverse("team-creer-equipe"), {"institution": str(asso[0].id), "nom": "A"},
                        format="json").json()["team"]
        b = client.post(reverse("team-creer-equipe"), {"institution": str(asso[0].id), "nom": "B",
                                                        "equipe_parente": a["id"]}, format="json").json()["team"]
        r = client.post(reverse("team-modifier-structure", args=[a["id"]]), {"equipe_parente": b["id"]}, format="json")
        assert r.status_code == 400

    def test_un_simple_membre_ne_cree_pas_d_equipe(self, create_user, asso):
        membre = _membres(create_user, asso[0], 1, prefixe="simple")[0]
        r = _client(membre).post(reverse("team-creer-equipe"), {"institution": str(asso[0].id), "nom": "X"},
                                 format="json")
        assert r.status_code == 403
