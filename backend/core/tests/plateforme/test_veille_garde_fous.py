"""Réglage des annonces automatiques (vigilance, feu) : pour sa propre institution seulement ;
une échéance impossible en paramètre ne fait pas tomber la page (22/12/2026)."""
import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import (
    ConfigurationAlerteFeu, ConfigurationAlerteVigilance, ContactInstitution, Institution, InstitutionType,
)


@pytest.fixture
def scene(db, create_user):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    mienne = Institution.objects.create(nom="Mairie de l'agent", type=itype)
    autre = Institution.objects.create(nom="Mairie voisine", type=itype)
    agent = create_user(username="agent-reglage@test.fr", email="agent-reglage@test.fr", type="AUT_LOCALE")
    ContactInstitution.objects.create(institution=mienne, utilisateur=agent, actif=True)
    client = APIClient()
    client.force_authenticate(user=agent)
    return {"mienne": mienne, "autre": autre, "client": client}


@pytest.mark.django_db
@pytest.mark.parametrize("route, modele", [
    ("configurationalertevigilance-list", ConfigurationAlerteVigilance),
    ("configurationalertefeu-list", ConfigurationAlerteFeu),
])
class TestReglageDeSaSeuleInstitution:

    def test_on_ne_regle_pas_l_annonce_d_une_autre_institution(self, scene, route, modele):
        reponse = scene["client"].post(reverse(route), {"institution": str(scene["autre"].id), "actif": True}, format="json")

        assert reponse.status_code == 403, reponse.data
        assert not modele.objects.exists()

    def test_on_regle_la_sienne(self, scene, route, modele):
        reponse = scene["client"].post(reverse(route), {"institution": str(scene["mienne"].id), "actif": True}, format="json")

        assert reponse.status_code == 201, reponse.data
        assert modele.objects.get().institution_id == scene["mienne"].id

    def test_un_identifiant_illisible_ne_fait_pas_tomber_la_page(self, scene, route, modele):
        reponse = scene["client"].post(reverse(route), {"institution": "pas-un-identifiant", "actif": True}, format="json")

        assert reponse.status_code < 500
        assert not modele.objects.filter(institution=scene["autre"]).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("route, parametre", [
    ("pluie_prevue_image", "echeance"), ("orages_radar_image", "heure"), ("vent_prevu", "echeance"),
])
def test_une_echeance_impossible_n_est_pas_une_panne(route, parametre):
    # Bien formée mais impossible (mois 13) : `parse_datetime` lève au lieu de rendre None.
    reponse = APIClient().get(reverse(route), {parametre: "2026-13-45T25:61:00Z"})

    assert reponse.status_code in (200, 404)
