"""Fiches des partenaires prévenus des activations de PCS : une adresse ajoutée par une commune
ne donne pas un compte du service, et le partenaire apprend l'ajout (22/12/2026)."""
from unittest.mock import patch

import pytest
from django.core import mail
from rest_framework.test import APIClient

from core import views_activations_pcs
from core.auth_validation import InstitutionEmailValidator
from core.models import ContactActivationPCS, EnvoiActivationPCS, Notification, User
from core.tests.pilotage.test_diffusion_pcs import _client, _diffuser, terrain  # noqa: F401
from core.tests.outils_vues import patch_vues

ADRESSE_DE_MAIRIE = "secretariat@mairie-diffusion.fr"


def _jeton(email):
    return next(e.jeton for e in EnvoiActivationPCS.objects.all() if e.email == email)


@pytest.mark.django_db
class TestCompteDepuisLeMessage:

    def test_une_adresse_de_mairie_ajoutee_a_la_fiche_de_la_prefecture_attend_un_administrateur(self, terrain):  # noqa: F811
        # Le point de départ : cette adresse a bien « l'allure institutionnelle ».
        assert InstitutionEmailValidator.validate_email_domain(ADRESSE_DE_MAIRIE)[0]
        r = _client(terrain["maire"]).post("/api/activations-pcs/", {"genre": "prefecture", "email": ADRESSE_DE_MAIRIE},
                                           format="json")
        assert r.status_code == 201, r.data
        _diffuser(terrain["crise"], terrain["mairie"])
        with patch_vues("send_institution_account_email"), \
                patch("core.notifications_admin.notifier_administrateurs") as admins:
            r = APIClient().post(f"/api/suivi-pcs/{_jeton(ADRESSE_DE_MAIRIE)}/compte/",
                                 {"prenom": "Agent", "nom": "De Mairie"}, format="json")
        assert r.status_code == 201 and r.data["rattache"] is False, r.data
        user = next(u for u in User.objects.all() if u.email == ADRESSE_DE_MAIRIE)
        # Pas de compte de la préfecture : le rattachement attend l'administrateur.
        assert user.institution_id is None and admins.called

    def test_l_adresse_posee_par_le_partenaire_lui_meme_reste_rattachee_d_office(self, terrain):  # noqa: F811
        _diffuser(terrain["crise"], terrain["mairie"])
        with patch_vues("send_institution_account_email"):
            r = APIClient().post(f"/api/suivi-pcs/{_jeton('sidpc@loire.gouv.fr')}/compte/",
                                 {"prenom": "Anne", "nom": "Préfet"}, format="json")
        assert r.status_code == 201 and r.data["rattache"] is True, r.data
        user = next(u for u in User.objects.all() if u.email == "sidpc@loire.gouv.fr")
        assert user.institution_id == terrain["prefecture"].id

    def test_ce_qui_designe_le_service(self, terrain):  # noqa: F811
        prefecture, sdis = terrain["prefecture"], terrain["sdis"]
        par_la_commune = ContactActivationPCS.objects.create(institution=prefecture, email="x@mairie-diffusion.fr",
                                                             ajoutee_par_institution=terrain["mairie"])
        par_le_partenaire = ContactActivationPCS.objects.create(institution=prefecture, email="y@prefecture-loire.fr")

        def envoi(contact=None, genre="prefecture"):
            return EnvoiActivationPCS(contact=contact, genre=genre)

        juge = views_activations_pcs._adresse_du_service
        assert juge(envoi(par_la_commune), prefecture, "mairie-diffusion.fr") is False
        assert juge(envoi(par_le_partenaire), prefecture, "prefecture-loire.fr") is True
        assert juge(envoi(), prefecture, "loire.gouv.fr") is True
        assert juge(envoi(), prefecture, "pasgouv.fr") is False
        assert juge(envoi(genre="sdis"), sdis, "sdis42.fr") is True
        assert juge(envoi(genre="sdis"), sdis, "mairie-diffusion.fr") is False


@pytest.mark.django_db
def test_le_partenaire_qui_a_un_compte_apprend_qu_une_commune_complete_sa_fiche(terrain):  # noqa: F811
    r = _client(terrain["maire"]).post("/api/activations-pcs/", {"genre": "sdis", "email": "cta@sdis42.fr"}, format="json")
    assert r.status_code == 201, r.data
    notes = list(Notification.objects.filter(utilisateur=terrain["chef_sdis"]))
    assert len(notes) == 1 and "cta@sdis42.fr" in notes[0].message and "Mairie de Diffusion" in notes[0].titre
    # Le partenaire qui complète sa propre fiche ne se prévient pas lui-même.
    _client(terrain["chef_sdis"]).post("/api/activations-pcs/", {"email": "garde@sdis42.fr"}, format="json")
    assert Notification.objects.filter(utilisateur=terrain["chef_sdis"]).count() == 1
    assert mail.outbox == []
