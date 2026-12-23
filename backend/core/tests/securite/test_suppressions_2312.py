"""Supprimer une institution ou une crise n'emporte plus leur histoire (23/12/2026)."""
import pytest
from django.contrib.gis.geos import Point
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import ContactInstitution, Crisis, Institution, InstitutionType, JalonCrise, Request, RequestType

CRISE = {"name": "Crue ouverte par erreur", "type": "INONDATION", "location": "POINT (4.4 45.5)", "radius": 2}


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def admin_client(create_user):
    user = create_user(username="admin-retrait@test.fr", email="admin-retrait@test.fr", type="ADMIN")
    return _client(user), user


@pytest.fixture
def mairie(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie", "est_public": True})
    return Institution.objects.create(nom="Mairie à retirer", type=itype, commune_code="42207")


@pytest.fixture
def agent(create_user, mairie):
    user = create_user(username="agent-retrait@test.fr", email="agent-retrait@test.fr", type="AUT_LOCALE")
    user.institution = mairie
    user.save()
    ContactInstitution.objects.create(institution=mairie, utilisateur=user, actif=True)
    return user


@pytest.mark.django_db
class TestInstitution:
    def test_un_membre_la_desactive_sans_rien_emporter(self, mairie, agent):
        reponse = _client(agent).delete(reverse("institution-detail", args=[mairie.id]))

        assert reponse.status_code == 204
        mairie.refresh_from_db()
        assert mairie.actif is False
        assert ContactInstitution.objects.filter(institution=mairie).exists()

    def test_l_administrateur_supprime_celle_a_laquelle_rien_ne_tient(self, agent, admin_client):
        admin, _ = admin_client
        itype, _ = InstitutionType.objects.get_or_create(code="ESSAI_RETRAIT", defaults={"libelle": "Structure d'essai"})
        erreur = Institution.objects.create(nom="Créée par erreur", type=itype)
        ContactInstitution.objects.create(institution=erreur, utilisateur=agent, actif=True)

        reponse = admin.delete(reverse("institution-detail", args=[erreur.id]))

        assert reponse.status_code == 204, reponse.data
        assert not Institution.objects.filter(pk=erreur.id).exists()

    def test_l_administrateur_est_refuse_s_il_reste_une_histoire(self, mairie, agent, admin_client):
        admin, _ = admin_client
        crise = Crisis.objects.create(name="Crue", type="INONDATION", location=Point(4.4, 45.5, srid=4326))
        JalonCrise.objects.create(crise=crise, institution=mairie, auteur=agent, libelle="Cellule ouverte")

        reponse = admin.delete(reverse("institution-detail", args=[mairie.id]))

        assert reponse.status_code == 400 and "Désactivez-la" in str(reponse.data)
        assert Institution.objects.filter(pk=mairie.id).exists() and JalonCrise.objects.filter(institution=mairie).exists()


@pytest.mark.django_db
class TestCrise:
    def test_une_crise_qui_a_servi_ne_se_supprime_pas(self, admin_client, agent):
        admin, _ = admin_client
        crise = Crisis.objects.create(name="Crue réelle", type="INONDATION", location=Point(4.4, 45.5, srid=4326))
        rt, _ = RequestType.objects.get_or_create(type="Essai suppression")
        Request.objects.create(title="Cave inondée", request_type=rt, crisis=crise, author=agent,
                               first_name_request="A", last_name_request="B", email_request="a@test.fr")

        reponse = admin.delete(reverse("crisis-detail", args=[crise.id]))

        assert reponse.status_code == 400 and "Clôturez-la" in str(reponse.data)
        assert Crisis.objects.filter(pk=crise.id).exists() and Request.objects.filter(crisis=crise).exists()

    def test_une_crise_vide_se_supprime(self, admin_client):
        admin, _ = admin_client
        crise = Crisis.objects.create(name="Ouverte par erreur", type="INONDATION", location=Point(4.4, 45.5, srid=4326))

        assert admin.delete(reverse("crisis-detail", args=[crise.id])).status_code == 204
        assert not Crisis.objects.filter(pk=crise.id).exists()

    def test_celle_qu_on_vient_de_declarer_par_erreur_se_supprime(self, agent, admin_client):
        creee = _client(agent).post(reverse("crisis-list"), CRISE, format="json")
        assert creee.status_code == 201, creee.data
        admin, _ = admin_client

        reponse = admin.delete(reverse("crisis-detail", args=[creee.data["id"]]))

        assert reponse.status_code == 204, reponse.data
