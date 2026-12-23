"""Tableaux de pilotage (centres, situation) : pour les institutions de la crise, dans sa zone
(22/12/2026)."""

import pytest
from django.contrib.gis.geos import Point
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import Crisis, Institution, InstitutionType, UserRole
from core.tests.outils_droits import rendre_gestionnaire

ROUTES = ("pilotage-centres", "pilotage-situation")


def _client(user, zone=None):
    client = APIClient()
    client.force_authenticate(user=user)
    if zone:
        client.credentials(HTTP_X_ENVIRONMENT=zone)
    return client


@pytest.fixture
def scene(db, create_user):
    crise = Crisis.objects.create(name="Crue du pilotage", type="INONDATION", location=Point(5.6, 45.3, srid=4326))
    pilote = create_user(username="pilote-perim@test.fr", email="pilote-perim@test.fr", type=UserRole.LOCAL_AUTHORITY)
    rendre_gestionnaire(pilote, crise)
    itype, _ = InstitutionType.objects.get_or_create(code="mairie", defaults={"libelle": "Mairie"})
    etranger = create_user(username="ailleurs-perim@test.fr", email="ailleurs-perim@test.fr", type=UserRole.LOCAL_AUTHORITY)
    etranger.institution = Institution.objects.create(nom="Mairie sans lien", type=itype, actif=True)
    etranger.save()
    return {"crise": crise, "pilote": pilote, "etranger": etranger}


@pytest.mark.django_db
@pytest.mark.parametrize("route", ROUTES)
class TestPerimetreDuPilotage:

    def test_l_institution_de_la_crise_lit_son_tableau(self, scene, route):
        reponse = _client(scene["pilote"]).get(reverse(route), {"crise": str(scene["crise"].id)})

        assert reponse.status_code == 200, reponse.data

    def test_une_mairie_sans_lien_avec_la_crise_ne_le_lit_pas(self, scene, route):
        reponse = _client(scene["etranger"]).get(reverse(route), {"crise": str(scene["crise"].id)})

        assert reponse.status_code == 403

    def test_une_vraie_crise_ne_se_lit_pas_depuis_la_zone_de_formation(self, scene, route):
        reponse = _client(scene["pilote"], zone="DEMO").get(reverse(route), {"crise": str(scene["crise"].id)})

        assert reponse.status_code in (400, 403)

    @pytest.mark.parametrize("identifiant", ["", "pas-un-identifiant", "00000000-0000-4000-8000-000000000000"])
    def test_crise_inconnue_ou_illisible(self, scene, route, identifiant):
        reponse = _client(scene["pilote"]).get(reverse(route), {"crise": identifiant})

        assert reponse.status_code == 400
