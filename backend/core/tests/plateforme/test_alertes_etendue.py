"""Alertes au-delà du secteur (18/12/2026, Ordre de Malte 42) : la table des départements
limitrophes ; une structure départementale coche « alertes des départements voisins » ; une
commune active « les alertes sur le département », avec des seuils à part."""
import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import alertes_naturelles
from core.models import (
    AlerteNaturelle, AuditLog, Commune, ContactInstitution, Departement, Institution, InstitutionType, RegleAlerte,
)

MIDI = timezone.make_aware(datetime.datetime(2026, 12, 18, 12, 0))
URL = "/api/alertes-automatiques/"


def _commune(code, nom, dep, lat, lon):
    Commune.objects.update_or_create(code=code, defaults={"nom": nom, "centre_latitude": lat,
                                                           "centre_longitude": lon, "departement_code": dep})


def _seisme(identifiant, magnitude, lat, lon):
    return {"event_id": identifiant, "magnitude": magnitude, "latitude": lat, "longitude": lon, "lieu": "France"}


def _evaluer(*seismes):
    return alertes_naturelles.evaluer(("SEISME",), maintenant=MIDI, contexte={"seismes": list(seismes)})


@pytest.fixture
def territoire(db):
    for code, nom in (("42", "Loire"), ("43", "Haute-Loire"), ("69", "Rhône"), ("33", "Gironde")):
        Departement.objects.update_or_create(code=code, defaults={"nom": nom})
    Departement.objects.get(code="42").limitrophes.set(["43", "69"])
    Departement.objects.get(code="33").limitrophes.set([])
    _commune("42218", "Saint-Étienne", "42", 45.43, 4.39)
    _commune("42147", "Montbrison", "42", 45.61, 4.06)
    _commune("43268", "Yssingeaux", "43", 45.14, 4.12)
    _commune("69123", "Lyon", "69", 45.76, 4.83)
    _commune("33229", "Lanton", "33", 44.70, -1.04)


@pytest.fixture
def malte(territoire):
    itype, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    return Institution.objects.create(nom="Ordre de Malte essai", type=itype, commune_code="42218",
                                      departement_code="42", echelon_intervention="DEPARTEMENT")


@pytest.fixture
def mairie(territoire):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    return Institution.objects.create(nom="Mairie de Saint-Étienne essai", type=itype, commune_code="42218",
                                      departement_code="42")


def _client(create_user, institution, nom):
    personne = create_user(username=f"{nom}@test.fr", email=f"{nom}@test.fr", type="AUT_LOCALE")
    personne.institution = institution
    personne.save()
    ContactInstitution.objects.create(institution=institution, utilisateur=personne, actif=True, contact_principal=True)
    client = APIClient()
    client.force_authenticate(personne)
    return client


def test_la_table_est_symetrique(territoire):
    assert alertes_naturelles.departements_voisins("42") == ["43", "69"]
    assert "42" in alertes_naturelles.departements_voisins("43")
    assert alertes_naturelles.nom_departement("43") == "Haute-Loire (43)"


def test_la_table_de_reference_est_remplie_par_la_migration(db):
    # Les vraies données (migration 0441), sans le jeu d'essai ci-dessus.
    loire = Departement.objects.get(code="42")
    assert sorted(loire.limitrophes.values_list("code", flat=True)) == ["03", "07", "38", "43", "63", "69", "71"]
    assert list(Departement.objects.get(code="2A").limitrophes.values_list("code", flat=True)) == ["2B"]
    assert Departement.objects.count() >= 101


class TestStructureDepartementale:
    def test_une_association_surveille_son_echelon_d_intervention(self, malte):
        perimetre = alertes_naturelles.perimetre_de(malte)
        assert perimetre.niveau == "departement" and perimetre.departements == ["42"]
        assert alertes_naturelles.peut_voir_voisins(malte) and not alertes_naturelles.peut_voir_departement(malte)

    def test_les_departements_voisins_coches(self, malte):
        malte.alertes_departements_voisins = True
        perimetre = alertes_naturelles.perimetre_de(malte)
        assert perimetre.departements == ["42", "43", "69"]
        assert alertes_naturelles.libelle_perimetre(perimetre) == (
            "département Loire (42) et départements voisins : Haute-Loire (43), Rhône (69)")

    def test_un_seisme_chez_un_voisin_n_alerte_que_si_c_est_coche(self, malte):
        RegleAlerte.objects.create(institution=malte, phenomene="SEISME", actif=True,
                                   seuils={"alerte": 3.5, "exceptionnel": 4.5, "rayon_km": 10})
        yssingeaux = _seisme("ys", 3.8, 45.15, 4.12)
        assert _evaluer(yssingeaux) == []
        malte.alertes_departements_voisins = True
        malte.save(update_fields=["alertes_departements_voisins"])
        (alerte,) = _evaluer(yssingeaux)
        assert "Yssingeaux (43)" in alerte.titre and alerte.portee == "SECTEUR"


class TestCommune:
    def test_le_departement_a_ses_propres_seuils(self, mairie):
        assert alertes_naturelles.peut_voir_departement(mairie) and not alertes_naturelles.peut_voir_voisins(mairie)
        RegleAlerte.objects.create(institution=mairie, phenomene="SEISME", actif=True,
                                   seuils={"alerte": 3.0, "exceptionnel": 4.0, "rayon_km": 10})
        RegleAlerte.objects.create(institution=mairie, phenomene="SEISME", portee="DEPARTEMENT", actif=True,
                                   seuils={"alerte": 4.0, "exceptionnel": 5.0, "rayon_km": 10})
        montbrison_faible, montbrison_fort = _seisme("mb1", 3.5, 45.61, 4.06), _seisme("mb2", 4.2, 45.61, 4.07)
        # Pas encore demandé : rien hors de la commune.
        assert _evaluer(montbrison_fort) == []
        mairie.alertes_departement = True
        mairie.save(update_fields=["alertes_departement"])
        # Sous le seuil du département : rien ; au-dessus : une alerte « département ».
        assert _evaluer(montbrison_faible) == []
        (alerte,) = _evaluer(_seisme("mb3", 4.2, 45.61, 4.06))
        assert alerte.portee == "DEPARTEMENT" and "Montbrison (42)" in alerte.titre
        assert "votre seuil pour le département" in alertes_naturelles.pourquoi(
            RegleAlerte.objects.get(institution=mairie, portee="DEPARTEMENT"), alerte)
        # Chez elle, ses seuils à elle, et une seule alerte pour un même séisme.
        (chez_elle,) = _evaluer(_seisme("se", 3.2, 45.43, 4.39))
        assert chez_elle.portee == "SECTEUR"
        # Au-dessus des deux seuils chez elle : une seule alerte, pas une par règle.
        assert len(_evaluer(_seisme("fort", 4.6, 45.43, 4.39))) == 1
        assert AlerteNaturelle.objects.filter(institution=mairie).count() == 3

    def test_hors_du_departement_jamais(self, mairie):
        mairie.alertes_departement = True
        perimetre = alertes_naturelles.perimetre_de(mairie, "DEPARTEMENT")
        assert perimetre.departements == ["42"] and perimetre.codes == {"42218", "42147"}


class TestApi:
    def test_la_structure_departementale_coche_les_voisins(self, create_user, malte):
        client = _client(create_user, malte, "bureau-malte")
        matrice = client.get(URL, {"institution": str(malte.id)}).json()
        assert matrice["options"]["voisins"] == {"possible": True, "actif": False,
                                                 "departements": ["Haute-Loire (43)", "Rhône (69)"]}
        assert matrice["options"]["departement"]["possible"] is False
        reponse = client.post(URL + "options/", {"institution": str(malte.id), "voisins": True}, format="json")
        assert reponse.status_code == 200, reponse.content
        assert reponse.json()["options"]["voisins"]["actif"] is True
        assert reponse.json()["perimetre"]["departements"] == ["42", "43", "69"]
        assert AuditLog.objects.filter(objet_type="Institution", objet_id=malte.id).exists()
        # Une association départementale n'a pas l'option « département » (c'est déjà le sien).
        assert client.post(URL + "options/", {"institution": str(malte.id), "departement": True},
                           format="json").status_code == 400

    def test_la_commune_active_le_departement_et_regle_ses_seuils(self, create_user, mairie):
        client = _client(create_user, mairie, "agent-se")
        assert client.post(URL + "options/", {"institution": str(mairie.id), "voisins": True},
                           format="json").status_code == 400
        reponse = client.post(URL + "options/", {"institution": str(mairie.id), "departement": True}, format="json")
        assert reponse.json()["perimetre_departement"]["libelle"] == "département Loire (42)"
        reponse = client.post(URL + "regle/", {"institution": str(mairie.id), "phenomene": "SEISME",
                                               "portee": "DEPARTEMENT", "actif": True,
                                               "seuils": {"alerte": 4.0, "exceptionnel": 5.0, "rayon_km": 10}},
                              format="json")
        assert reponse.status_code == 200, reponse.content
        client.post(URL + "regle/", {"institution": str(mairie.id), "phenomene": "SEISME", "actif": True,
                                     "seuils": {"alerte": 3.0, "exceptionnel": 4.0, "rayon_km": 10}}, format="json")
        seisme = next(p for p in client.get(URL, {"institution": str(mairie.id)}).json()["phenomenes"]
                      if p["code"] == "SEISME")
        assert seisme["regle"]["seuils"]["alerte"] == 3.0
        assert seisme["regle_departement"]["seuils"]["alerte"] == 4.0
        tout = client.post(URL + "toutes/", {"institution": str(mairie.id), "actif": True, "portee": "DEPARTEMENT"},
                           format="json")
        assert tout.status_code == 200
        assert RegleAlerte.objects.filter(institution=mairie, portee="DEPARTEMENT", actif=True).count() > 1

    def test_une_autre_structure_ne_touche_pas_aux_options(self, create_user, malte, mairie):
        client = _client(create_user, mairie, "agent-voisin")
        reponse = client.post(URL + "options/", {"institution": str(malte.id), "voisins": True}, format="json")
        assert reponse.status_code in (403, 404)
        malte.refresh_from_db()
        assert malte.alertes_departements_voisins is False


def test_l_administrateur_place_dans_l_association_la_regle(create_user, malte, mairie):
    """18/12/2026 : placé dans l'Ordre de Malte 42, l'administrateur voyait sa propre structure
    et prenait un 403 ; il règle maintenant celle qu'il regarde."""
    admin = create_user(username="admin-alertes@test.fr", email="admin-alertes@test.fr", type="ADMIN")
    admin.institution = mairie
    admin.save()
    client = APIClient()
    client.force_authenticate(admin)
    regard = {"HTTP_X_PERIMETRE": str(malte.id)}
    matrice = client.get(URL, **regard)
    assert matrice.status_code == 200, matrice.content
    assert matrice.json()["institution"]["id"] == str(malte.id)
    assert [c["id"] for c in matrice.json()["choix"]] == [str(malte.id)]
    assert client.post(URL + "options/", {"voisins": True}, format="json", **regard).status_code == 200
    assert client.post(URL + "toutes/", {"actif": True}, format="json", **regard).status_code == 200
    assert RegleAlerte.objects.filter(institution=malte, actif=True).count() > 1
    malte.refresh_from_db()
    assert malte.alertes_departements_voisins is True
