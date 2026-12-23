"""Écran des alertes automatiques : la formation ne règle pas une institution réelle, la crise
reliée à une alerte est une crise où l'on est engagé, une date sans fuseau se lit (22/12/2026)."""
import pytest
from django.contrib.gis.geos import Point
from rest_framework.test import APIClient

from core.models import Crisis, RegleAlerte
from core.tests.plateforme.test_alertes_naturelles import (  # noqa: F401
    _evaluer, _regle, _seisme, agent, client_agent, mairie,
)

URL = "/api/alertes-automatiques/"


@pytest.mark.django_db
class TestZoneDeFormation:

    def test_un_administrateur_de_formation_ne_regle_pas_une_institution_reelle(self, mairie, create_user):  # noqa: F811
        formateur = create_user(username="formateur-alertes@test.fr", email="formateur-alertes@test.fr",
                                type="UTIL_SIMPLE", demo_role="ADMIN")
        client = APIClient()
        client.force_authenticate(user=formateur)
        r = client.post(URL + "toutes/", {"institution": str(mairie.id), "actif": True}, format="json",
                        HTTP_X_ENVIRONMENT="DEMO")
        assert r.status_code == 403, r.data
        assert not RegleAlerte.objects.filter(institution=mairie).exists()

    def test_les_options_de_la_fiche_reelle_ne_se_changent_pas_depuis_la_formation(self, mairie, agent, client_agent):  # noqa: F811
        agent.demo_role = "AUT_LOCALE"
        agent.save(update_fields=["demo_role"])
        r = client_agent.post(URL + "options/", {"institution": str(mairie.id), "departement": True}, format="json",
                              HTTP_X_ENVIRONMENT="DEMO")
        assert r.status_code == 403, r.data
        mairie.refresh_from_db()
        assert mairie.alertes_departement is False
        # En production, le même geste passe.
        r = client_agent.post(URL + "options/", {"institution": str(mairie.id), "departement": True}, format="json")
        assert r.status_code == 200, r.data
        mairie.refresh_from_db()
        assert mairie.alertes_departement is True


@pytest.mark.django_db
class TestCriseDepuisUneAlerte:

    def test_on_ne_relie_que_la_crise_ou_l_on_est_engage(self, mairie, agent, client_agent):  # noqa: F811
        _regle(mairie)
        (alerte,) = _evaluer([_seisme("a", 3.8)])
        etrangere = Crisis.objects.create(name="Crise d'une autre commune", type="INONDATION",
                                          location=Point(2.0, 48.0, srid=4326))
        url = f"{URL}{alerte.id}/crise/"
        r = client_agent.post(url, {"crise": str(etrangere.id)}, format="json")
        assert r.status_code == 404 and "autre commune" not in str(r.data)
        alerte.refresh_from_db()
        assert alerte.crise_id is None
        assert client_agent.post(url, {"crise": "pas-un-identifiant"}, format="json").status_code == 404
        # La crise que l'on vient de déclarer, elle, se relie.
        mienne = Crisis.objects.create(name="Séisme du jour", type="SEISME", location=Point(4.39, 45.43, srid=4326),
                                       author=agent)
        r = client_agent.post(url, {"crise": str(mienne.id)}, format="json")
        assert r.status_code == 200, r.data
        alerte.refresh_from_db()
        assert alerte.crise_id == mienne.id


@pytest.mark.django_db
def test_l_historique_accepte_une_date_sans_fuseau(mairie, client_agent):  # noqa: F811
    r = client_agent.get(URL + "historique/", {"institution": str(mairie.id), "avant": "2026-12-01T10:00:00"})
    assert r.status_code == 200, r.data
    assert client_agent.get(URL + "historique/", {"institution": "pas-un-identifiant"}).status_code == 404
