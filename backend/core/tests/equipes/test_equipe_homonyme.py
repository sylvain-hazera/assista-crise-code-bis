"""Pas deux équipes actives du même nom dans une institution (13/12/2026).

Relevé sur un essai réel : « RCSC 1 Guidage » créée trois fois en six secondes, faute de
retour visible après le clic. Le serveur refuse désormais le doublon, sans casse ni accents."""
import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import ContactInstitution, Institution, InstitutionType, Team


@pytest.fixture
def mairie(db, create_user):
    itype, _ = InstitutionType.objects.get_or_create(code="mairie", defaults={"libelle": "Mairie"})
    commune = Institution.objects.create(nom="Mairie de Homonymie", type=itype)
    elu = create_user(username="elu@homonymie.test", email="elu@homonymie.test", type="AUT_LOCALE")
    elu.institution = commune
    elu.save(update_fields=["institution"])
    ContactInstitution.objects.create(institution=commune, utilisateur=elu, actif=True, contact_principal=True)
    client = APIClient()
    client.force_authenticate(user=elu)
    return {"commune": commune, "client": client}


def _creer(client, nom):
    return client.post(reverse("team-list"), {"name": nom}, format="json")


@pytest.mark.django_db
class TestEquipeHomonyme:

    def test_le_second_envoi_est_refuse(self, mairie):
        assert _creer(mairie["client"], "RCSC 1 Guidage").status_code == 201
        r = _creer(mairie["client"], "RCSC 1 Guidage")
        assert r.status_code == 400
        assert "existe déjà" in r.data["name"][0]
        assert Team.objects.filter(institution=mairie["commune"], name="RCSC 1 Guidage").count() == 1

    def test_ni_casse_ni_accents_ne_font_un_autre_nom(self, mairie):
        assert _creer(mairie["client"], "Équipe Appui").status_code == 201
        assert _creer(mairie["client"], "equipe appui").status_code == 400

    def test_un_autre_nom_passe(self, mairie):
        assert _creer(mairie["client"], "RCSC Appui").status_code == 201
        assert _creer(mairie["client"], "RCSC Soutien").status_code == 201

    def test_une_equipe_retiree_libere_son_nom(self, mairie):
        r = _creer(mairie["client"], "Guidage")
        Team.objects.filter(pk=r.data["id"]).update(actif=False)
        assert _creer(mairie["client"], "Guidage").status_code == 201

    def test_renommer_vers_un_nom_pris_est_refuse(self, mairie):
        _creer(mairie["client"], "Appui")
        autre = _creer(mairie["client"], "Soutien").data["id"]
        r = mairie["client"].patch(reverse("team-detail", args=[autre]), {"name": "APPUI"}, format="json")
        assert r.status_code == 400
        # Garder son propre nom n'est pas un doublon.
        r = mairie["client"].patch(reverse("team-detail", args=[autre]), {"name": "Soutien"}, format="json")
        assert r.status_code == 200
