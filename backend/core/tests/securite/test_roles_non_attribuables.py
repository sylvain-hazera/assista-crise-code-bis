"""Relecture du 21/12/2026 : personne ne s'attribue un rôle, ni à l'inscription ni ensuite."""
import pytest
from rest_framework.test import APIClient

from core.models import User
from core.crypto_fields import blind_index

INSCRIPTION = {"email": "inconnu@test.fr", "password": "Xk9!plmqa77Zz", "first_name": "In", "last_name": "Connu"}


def _client(personne):
    c = APIClient()
    c.force_authenticate(personne)
    return c


@pytest.fixture(autouse=True)
def _sans_defi():
    from unittest import mock
    with mock.patch("core.defi_inscription.controler", return_value=None):
        yield


@pytest.mark.django_db
@pytest.mark.parametrize("url", ["/api/register/", "/api/users/register/", "/api/users/"])
@pytest.mark.parametrize("champs", [{"type": "REGULATEUR"}, {"type": "UTIL_SIMPLE", "demo_role": "ADMIN"}])
def test_l_inscription_ne_donne_aucun_role(url, champs, create_user):
    client = APIClient() if "register" in url else _client(
        create_user(username="simple@test.fr", email="simple@test.fr", type="UTIL_SIMPLE"))
    client.post(url, {**INSCRIPTION, **champs}, format="json")
    cree = User.objects.filter(email_bidx=blind_index("inconnu@test.fr")).first()
    assert cree is None or (cree.type == "UTIL_SIMPLE" and not cree.demo_role), (cree.type, cree.demo_role, cree.is_active)


@pytest.mark.django_db
@pytest.mark.parametrize("url", ["/api/me/", None])
def test_un_agent_ne_se_nomme_pas_administrateur(url, create_user):
    agent = create_user(username="agent@test.fr", email="agent@test.fr", type="AUT_LOCALE")
    _client(agent).patch(url or f"/api/users/{agent.pk}/", {"type": "ADMIN", "demo_role": "ADMIN"}, format="json")
    agent.refresh_from_db()
    assert agent.type == "AUT_LOCALE" and not agent.demo_role


@pytest.mark.django_db
def test_un_agent_ne_modifie_pas_un_compte_etranger(create_user):
    agent = create_user(username="agent@test.fr", email="agent@test.fr", type="AUT_LOCALE")
    admin = create_user(username="chef@test.fr", email="chef@test.fr", type="ADMIN")
    r = _client(agent).patch(f"/api/users/{admin.pk}/", {"email": "pirate@test.fr"}, format="json")
    admin.refresh_from_db()
    assert r.status_code in (403, 404) and admin.email == "chef@test.fr"
    r = _client(agent).delete(f"/api/users/{admin.pk}/")
    admin.refresh_from_db()
    assert r.status_code in (403, 404) and admin.is_active


@pytest.mark.django_db
def test_un_role_de_demonstration_n_ecrit_pas_sur_les_vrais_comptes(create_user):
    demo = create_user(username="demo@test.fr", email="demo@test.fr", type="UTIL_SIMPLE")
    User.objects.filter(pk=demo.pk).update(demo_role="ADMIN")
    demo.refresh_from_db()
    _client(demo).patch("/api/me/", {"type": "ADMIN"}, format="json", HTTP_X_ENVIRONMENT="DEMO")
    demo.refresh_from_db()
    assert demo.type == "UTIL_SIMPLE"


@pytest.mark.django_db
def test_le_mot_de_passe_n_est_jamais_ecrit_en_clair(create_user):
    simple = create_user(username="simple@test.fr", email="simple@test.fr", type="UTIL_SIMPLE")
    avant = simple.password
    _client(simple).patch("/api/me/", {"password": "NouveauSecret!42"}, format="json")
    simple.refresh_from_db()
    assert simple.password == avant


@pytest.mark.django_db
def test_l_administrateur_garde_la_main(create_user):
    admin = create_user(username="chef@test.fr", email="chef@test.fr", type="ADMIN")
    cible = create_user(username="cible@test.fr", email="cible@test.fr", type="UTIL_SIMPLE")
    r = _client(admin).patch(f"/api/users/{cible.pk}/", {"type": "REGULATEUR", "demo_role": "AUT_LOCALE"},
                             format="json")
    cible.refresh_from_db()
    assert r.status_code == 200 and cible.type == "REGULATEUR" and cible.demo_role == "AUT_LOCALE"


@pytest.mark.django_db
def test_l_ancienne_connexion_sans_second_facteur_n_existe_plus(create_user):
    create_user(username="agent@test.fr", email="agent@test.fr", type="AUT_LOCALE", password="Secret!42abc")
    r = APIClient().post("/api/users/login/", {"email": "agent@test.fr", "password": "Secret!42abc"}, format="json")
    assert r.status_code in (401, 403, 404, 405) and "token" not in (getattr(r, "data", None) or {})


@pytest.mark.django_db
def test_le_second_point_d_inscription_passe_le_controle_anti_robot():
    from unittest import mock

    from core import defi_inscription
    with mock.patch("core.defi_inscription.controler", return_value=defi_inscription.DEFI_REQUIS):
        r = APIClient().post("/api/users/register/", INSCRIPTION, format="json")
    assert r.status_code == 428


@pytest.mark.django_db
def test_un_compte_ne_declare_pas_de_domaine_pour_une_mairie(create_user):
    from core.models import Institution, InstitutionDomaine, InstitutionType
    type_, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    mairie = Institution.objects.create(nom="Mairie visée", type=type_)
    for role in ("UTIL_SIMPLE", "AUT_LOCALE"):
        compte = create_user(username=f"{role}@test.fr", email=f"{role}@test.fr", type=role)
        corps = {"institution": str(mairie.pk), "domaine": "mondomaine.fr"}
        assert _client(compte).post("/api/institutions-domaines/", corps, format="json").status_code == 403
        assert _client(compte).get("/api/institutions-domaines/").status_code == 200
    assert not InstitutionDomaine.objects.filter(institution=mairie).exists()


@pytest.mark.django_db
def test_un_lien_de_connexion_ne_part_qu_au_titulaire(create_user, rf):
    from core.views import build_magic_link
    agent = create_user(username="agent@test.fr", email="agent@test.fr", type="AUT_LOCALE")
    autre = create_user(username="chef@test.fr", email="chef@test.fr", type="ADMIN")
    requete = rf.get("/")
    requete.user = agent
    # Demande saisie par l'agent pour un appelant : le compte est celui de l'agent.
    lien = build_magic_link(requete, agent, "magic-login", next_url="/dossier-suivi/1", destinataire="appelant@test.fr")
    assert lien.endswith("/dossier-suivi/1") and "/connexion-magique/" not in lien
    assert "/connexion-magique/" in build_magic_link(requete, agent, "magic-login", destinataire="Agent@test.fr")
    assert "/connexion-magique/" in build_magic_link(requete, autre, "magic-login")
    # En DEMO, le courriel revient à celui qui agit : jamais le lien d'un autre.
    requete = rf.get("/", HTTP_X_ENVIRONMENT="DEMO")
    requete.user = agent
    assert "/connexion-magique/" not in build_magic_link(requete, autre, "magic-login")
