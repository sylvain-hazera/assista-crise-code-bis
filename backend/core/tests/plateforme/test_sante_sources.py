"""Page « Santé des sources » (core/sante_sources.py)."""
import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import ReleveSourceOuverte
from core.sante_sources import tableau

URL = "/api/sante-sources/"


def _client(create_user, type_role, email):
    user = create_user(username=email, email=email, type=type_role)
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.mark.django_db
class TestSanteSources:

    def test_etats(self):
        maintenant = timezone.now()
        ReleveSourceOuverte.objects.create(source="VIGILANCE_METEO", dernier_succes=maintenant,
                                           dernier_essai=maintenant, lignes=12)
        ReleveSourceOuverte.objects.create(source="VIGILANCE_CRUES", dernier_essai=maintenant,
                                           dernier_succes=maintenant - datetime.timedelta(days=2),
                                           erreur="ConnectTimeout : vigicrues")
        ReleveSourceOuverte.objects.create(source="HAUTEURS_EAU", dernier_essai=maintenant,
                                           dernier_succes=maintenant - datetime.timedelta(minutes=30),
                                           erreur="HTTPError : 503")
        par_code = {l["code"]: l for l in tableau(maintenant)["sources"]}
        assert par_code["VIGILANCE_METEO"]["etat"] == "OK"
        assert par_code["VIGILANCE_CRUES"]["etat"] == "PERIMEE"
        assert par_code["HAUTEURS_EAU"]["etat"] == "ECHEC_RECENT"
        assert par_code["NIVEAUX_MER"]["etat"] == "JAMAIS"
        # les sources périmées d'abord
        assert tableau(maintenant)["sources"][0]["etat"] == "PERIMEE"

    def test_reserve_a_l_administrateur(self, create_user):
        assert _client(create_user, "SECOURS", "secours-sources@x.fr").get(URL).status_code == 403
        reponse = _client(create_user, "ADMIN", "admin-sources@x.fr").get(URL)
        assert reponse.status_code == 200
        assert len(reponse.data["sources"]) > 20
