"""Standard de crise et point de situation : sur les crises où son institution intervient, dans la
zone où l'on travaille ; une fiche n'ouvre qu'un dossier (22/12/2026)."""
import pytest
from django.urls import reverse

from core import standard_crise
from core.models import AppelStandard, Crisis, Dossier
from core.tests.crises.test_standard_et_point_de_situation import _appel, crise, mairie  # noqa: F401
from core.tests.outils_droits import impliquer


@pytest.fixture
def ailleurs(db):
    return Crisis.objects.create(name="Feu d'une autre commune", type="INCENDIE", location="POINT (2.3 48.8)")


@pytest.mark.django_db
class TestCriseDeSonInstitution:

    def test_pas_de_fiche_sur_la_crise_d_une_autre_commune(self, mairie, ailleurs):
        reponse = _appel(mairie[1], ailleurs)

        assert reponse.status_code == 403, reponse.data
        assert not AppelStandard.objects.exists()

    def test_pas_de_fiche_sur_une_crise_de_l_autre_zone(self, mairie, crise):
        impliquer(mairie[0], crise)
        Crisis.objects.filter(pk=crise.pk).update(environment="DEMO")

        assert _appel(mairie[1], crise).status_code in (400, 403)
        assert not AppelStandard.objects.exists()

    def test_la_fiche_sans_crise_reste_possible(self, mairie):
        assert _appel(mairie[1]).status_code == 201

    def test_le_point_de_situation_d_une_autre_commune_est_ferme(self, mairie, crise, ailleurs):
        institution, client = mairie
        impliquer(institution, crise)

        assert client.get(reverse("point_de_situation"), {"crise": str(crise.id)}).status_code == 200
        assert client.get(reverse("point_de_situation"), {"crise": str(ailleurs.id)}).status_code == 403
        assert client.get(reverse("point_de_situation"), {"crise": "pas-un-identifiant"}).status_code == 400

    def test_la_synthese_avec_un_identifiant_illisible_ne_tombe_pas(self, mairie):
        assert mairie[1].get(reverse("appelstandard-synthese"), {"crise": "pas-un-identifiant"}).status_code == 200


@pytest.mark.django_db
def test_deux_appuis_n_ouvrent_qu_un_dossier(mairie, crise):
    institution, client = mairie
    impliquer(institution, crise)
    fiche = _appel(client, crise).data
    # Les deux requêtes ont lu la fiche avant que l'une n'ouvre le dossier.
    premiere, seconde = AppelStandard.objects.get(pk=fiche["id"]), AppelStandard.objects.get(pk=fiche["id"])
    agent = premiere.recu_par

    un = standard_crise.ouvrir_un_dossier(premiere, agent)
    deux = standard_crise.ouvrir_un_dossier(seconde, agent)

    assert un.pk == deux.pk and Dossier.objects.count() == 1
