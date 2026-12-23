"""La confirmation d'un satellite par l'administrateur réel (23/12/2026) : elle ouvre la copie des
comptes d'administrateur de la plateforme, et elle ne s'écrit pas par un simple PATCH."""
import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import ContactInstitution, Institution, InstitutionType, Satellite


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def scene(create_user):
    itype, _ = InstitutionType.objects.get_or_create(code="TEST_TYPE_SAT_CONF", defaults={"libelle": "Test"})
    institution = Institution.objects.create(nom="Mairie du satellite à confirmer", type=itype)
    maire = create_user(username="maire-conf@test.fr", email="maire-conf@test.fr", type="AUT_LOCALE", institution=institution)
    ContactInstitution.objects.create(institution=institution, utilisateur=maire, actif=True)
    satellite = Satellite.objects.create(institution=institution, nom="Satellite à confirmer", profil="FULL")
    assert _client(maire).post(reverse("satellite-valider", args=[satellite.id]), {}, format="json").status_code == 200
    admin = create_user(username="admin-conf@test.fr", email="admin-conf@test.fr", type="ADMIN")
    return {"satellite": satellite, "maire": maire, "admin": admin}


@pytest.mark.django_db
class TestConfirmation:
    def test_valide_par_son_institution_il_n_est_pas_confirme(self, scene):
        scene["satellite"].refresh_from_db()
        assert scene["satellite"].statut_enrolement == "APPROUVE"
        assert scene["satellite"].valide_par_administrateur is False

    def test_un_patch_de_l_institution_ne_vaut_pas_confirmation(self, scene):
        url = reverse("satellite-detail", args=[scene["satellite"].id])

        _client(scene["maire"]).patch(url, {"valide_par_administrateur": True, "valide_par": str(scene["admin"].id)},
                                      format="json")

        scene["satellite"].refresh_from_db()
        assert scene["satellite"].valide_par_administrateur is False
        assert scene["satellite"].valide_par_id == scene["maire"].id

    def test_seul_l_administrateur_reel_confirme(self, scene):
        url = reverse("satellite-confirmer", args=[scene["satellite"].id])

        assert _client(scene["maire"]).post(url).status_code == 403
        scene["satellite"].refresh_from_db()
        assert scene["satellite"].valide_par_administrateur is False

        reponse = _client(scene["admin"]).post(url)

        assert reponse.status_code == 200, reponse.data
        assert reponse.data["valide_par_administrateur"] is True
        scene["satellite"].refresh_from_db()
        assert scene["satellite"].valide_par_administrateur is True
