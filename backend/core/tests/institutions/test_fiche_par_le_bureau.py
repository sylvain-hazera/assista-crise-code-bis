"""La fiche de l'association tenue par son bureau, même en compte simple (16/12/2026).

Le bureau d'une AASC est souvent inscrit en simple bénévole : la page Institutions doit lui
servir sa fiche (coordonnées, envois) sans le rendre « acteur institutionnel »."""
import pytest
from rest_framework.test import APIClient

from core.models import ContactInstitution, Institution, InstitutionType

pytestmark = pytest.mark.django_db


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def asso(create_user):
    t, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    asso = Institution.objects.create(nom="Secours de la fiche", type=t, commune_code="29027")
    pres = create_user(username="pres@fiche.fr", email="pres@fiche.fr", type="UTIL_SIMPLE")
    ContactInstitution.objects.create(institution=asso, utilisateur=pres, actif=True, membre_bureau=True)
    membre = create_user(username="membre@fiche.fr", email="membre@fiche.fr", type="UTIL_SIMPLE")
    ContactInstitution.objects.create(institution=asso, utilisateur=membre, actif=True)
    return asso, pres, membre


def test_la_page_se_charge_pour_le_bureau(asso):
    _, pres, _ = asso
    client = _client(pres)
    for url in ("/api/institutions/", "/api/institution-types/", "/api/roles-operationnels/",
                "/api/institutions-domaines/", "/api/competences/"):
        assert client.get(url).status_code == 200, url


def test_le_bureau_modifie_sa_fiche_et_ses_envois(asso):
    institution, pres, _ = asso
    client = _client(pres)
    r = client.patch(f"/api/institutions/{institution.id}/", {"telephone": "0477000000"}, format="json")
    assert r.status_code == 200, r.content
    assert client.get(f"/api/institutions/{institution.id}/configuration-envoi/").status_code == 200


def test_un_simple_membre_ne_modifie_pas_la_fiche_de_son_association(asso):
    institution, _, membre = asso
    r = _client(membre).patch(f"/api/institutions/{institution.id}/", {"telephone": "0600000000"}, format="json")
    assert r.status_code == 403


def test_satellites_tablettes_et_canaux_du_bureau_limites_a_son_association(asso, create_user):
    institution, pres, membre = asso
    t, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    mairie = Institution.objects.create(nom="Mairie voisine", type=t, commune_code="29027")
    ContactInstitution.objects.create(institution=mairie, utilisateur=pres, actif=True)   # simple contact
    client = _client(pres)
    assert client.get("/api/satellites/").status_code == 200
    assert client.get("/api/appareils-collectivite/").status_code == 200
    assert client.get(f"/api/institutions/{institution.id}/plan-emplacements/").status_code == 200
    # La mairie où il n'est que contact : rien.
    assert client.get(f"/api/institutions/{mairie.id}/plan-emplacements/").status_code == 403
    assert client.post("/api/satellites/generer-jeton/", {"institution": str(mairie.id)}, format="json").status_code == 403
    jeton = client.post("/api/satellites/generer-jeton/", {"institution": str(institution.id)}, format="json")
    assert jeton.status_code in (200, 201), jeton.content
    # Un bénévole sans le bureau : ni satellites ni tablettes.
    assert _client(membre).get("/api/satellites/").status_code == 403
    assert _client(membre).get("/api/appareils-collectivite/").status_code == 403
