"""31/12/2026 : regarder une autre commune que la sienne bouclait sans fin (RecursionError, 500)."""
import pytest
from rest_framework.test import APIClient

from core.models import Commune, ContactInstitution, Institution, InstitutionType, User

URLS = ("/api/institutions/", "/api/dossiers/", "/api/informations/", "/api/stats/dashboard/")


def _client(code_type, commune):
    for code, nom, dep in (("29232", "Quimper", "29"), ("29046", "Douarnenez", "29")):
        Commune.objects.update_or_create(code=code, defaults={"nom": nom, "departement_code": dep, "region_code": "53"})
    t, _ = InstitutionType.objects.get_or_create(code=code_type, defaults={"libelle": code_type, "est_public": True})
    inst = Institution.objects.create(nom=f"{code_type} essai", type=t, commune_code=commune, environment="PROD")
    u = User.objects.create_user(username="z@t.test", email="z@t.test", password="x", type="AUT_LOCALE", institution=inst, enabled=True)
    ContactInstitution.objects.create(institution=inst, utilisateur=u, actif=True, environment="PROD")
    c = APIClient(raise_request_exception=True)
    c.force_authenticate(user=u)
    return c


@pytest.mark.django_db
@pytest.mark.parametrize("url", URLS)
@pytest.mark.parametrize("code_type, commune", [("MAIRIE", "29232"), ("MAIRIE", None), ("EPCI", None), ("PREFECTURE", "29232")])
def test_regarder_une_autre_commune_ne_boucle_pas(url, code_type, commune):
    c = _client(code_type, commune)
    for params in ({}, {"commune": "29046"}, {"commune": "29232"}):
        assert c.get(url, params, HTTP_X_ENVIRONMENT="PROD").status_code < 500


@pytest.mark.django_db
def test_demander_une_commune_n_en_donne_pas_le_droit():
    r = _client("MAIRIE", "29232").get("/api/vue-mairie/", {"commune": "29046"}, HTTP_X_ENVIRONMENT="PROD")
    assert r.status_code in (403, 404)
