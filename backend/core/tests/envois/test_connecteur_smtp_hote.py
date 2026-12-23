"""Connecteur SMTP : il joint le serveur d'un fournisseur, pas le réseau de la plateforme, et un
échec rend son motif sans la réponse brute du serveur (22/12/2026)."""
import smtplib
from unittest import mock

import pytest
from rest_framework.test import APIClient

from core import envoi_connecteurs
from core.models import ConnecteurSMTP, ContactInstitution, Institution, InstitutionType


@pytest.mark.parametrize("hote", ["127.0.0.1", "localhost", "ac_redis", "10.0.0.5", "192.168.1.10", "172.16.1.114",
                                  "169.254.169.254", "::1", "[::1]", "fe80::1", "0.0.0.0", "", "base.internal", "nas.local"])
def test_un_hote_du_reseau_interne_est_refuse(hote):
    assert envoi_connecteurs.hote_interne(hote, resoudre=False) is True


@pytest.mark.parametrize("hote", ["smtp.fournisseur.example", "8.8.8.8", "2001:4860:4860::8888"])
def test_un_serveur_public_passe(hote):
    assert envoi_connecteurs.hote_interne(hote, resoudre=False) is False


def test_un_nom_public_qui_mene_a_une_adresse_privee_est_refuse():
    reponse = [(2, 1, 6, "", ("10.1.2.3", 0))]
    with mock.patch("socket.getaddrinfo", return_value=reponse):
        assert envoi_connecteurs.hote_interne("smtp.fournisseur.example") is True


def test_un_reseau_local_peut_etre_autorise_par_reglage(settings):
    settings.SMTP_CONNECTEUR_RESEAU_PRIVE = True
    assert envoi_connecteurs.hote_interne("192.168.1.10") is False


@pytest.fixture
def bureau(db, create_user):
    itype, _ = InstitutionType.objects.get_or_create(code="ASSO", defaults={"libelle": "Association"})
    asso = Institution.objects.create(nom="Association du connecteur", type=itype)
    membre = create_user(username="bureau-smtp@test.fr", email="bureau-smtp@test.fr", type="UTIL_SIMPLE")
    ContactInstitution.objects.create(institution=asso, utilisateur=membre, actif=True, membre_bureau=True)
    client = APIClient()
    client.force_authenticate(user=membre)
    return asso, client


def _corps(asso, hote):
    return {"institution": str(asso.id), "nom": "Messagerie", "hote": hote, "port": 587, "chiffrement": "STARTTLS",
            "identifiant": "i", "mot_de_passe": "m", "expediteur_email": "envoi@asso.example"}


@pytest.mark.django_db
class TestConnecteur:

    def test_l_enregistrement_refuse_un_hote_interne(self, bureau):
        asso, client = bureau

        reponse = client.post("/api/connecteurs-smtp/", _corps(asso, "ac_redis"), format="json")

        assert reponse.status_code == 400 and "hote" in reponse.data
        assert not ConnecteurSMTP.objects.exists()
        with mock.patch("socket.getaddrinfo", side_effect=AssertionError("pas de résolution à l'enregistrement")):
            assert client.post("/api/connecteurs-smtp/", _corps(asso, "smtp.fournisseur.example"), format="json").status_code == 201

    def test_l_essai_ne_part_pas_vers_le_reseau_interne(self, bureau):
        asso, client = bureau
        connecteur = ConnecteurSMTP.objects.create(institution=asso, nom="Ancien", hote="127.0.0.1", port=6379,
                                                   expediteur_email="envoi@asso.example")

        with mock.patch("core.envoi_connecteurs.get_connection") as connexion:
            reponse = client.post(f"/api/connecteurs-smtp/{connecteur.pk}/essai/", {}, format="json")

        assert reponse.status_code == 502 and not connexion.called
        assert "joignable" in reponse.data["error"]

    def test_l_echec_ne_rend_pas_la_reponse_brute_du_serveur(self, bureau):
        asso, client = bureau
        connecteur = ConnecteurSMTP.objects.create(institution=asso, nom="Fournisseur", hote="smtp.fournisseur.example",
                                                   port=587, expediteur_email="envoi@asso.example")
        brute = smtplib.SMTPServerDisconnected("-ERR bannière interne 7.2.4 secret")

        # `EmailMessage.send` est remplacé pour tout le monde : le courriel aux administrateurs que
        # déclenche une réponse 502 lèverait la même erreur à la place du vrai résultat.
        with mock.patch("core.envoi_connecteurs.hote_interne", return_value=False), \
                mock.patch("django.utils.log.AdminEmailHandler.emit"), \
                mock.patch("core.envoi_connecteurs.EmailMessage.send", side_effect=brute):
            reponse = client.post(f"/api/connecteurs-smtp/{connecteur.pk}/essai/", {}, format="json")

        connecteur.refresh_from_db()
        assert reponse.status_code == 502
        assert "bannière" not in reponse.data["error"] and "bannière" not in connecteur.dernier_echec_motif
        assert connecteur.dernier_echec_motif == "Le serveur d'envoi a refusé le message."
