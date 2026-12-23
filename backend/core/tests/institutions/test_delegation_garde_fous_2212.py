"""Délégation de gestion : ce que l'association fait au nom d'une collectivité se voit, et ne sort
ni de son territoire ni de sa zone (22/12/2026)."""
from unittest import mock

import pytest
from django.urls import reverse

from core.models import (
    ContactInstitution, DelegationGestion, Institution, InvitationCollectivite, Notification, ReferentCollectivite,
    User,
)
from core.tests.institutions.test_invitation_collectivite import _client, _type, monde  # noqa: F401
from core.tests.outils_vues import patch_vues


@pytest.fixture
def commune_deleguee(monde):  # noqa: F811
    """Une délégation sur la mairie elle-même : c'est là que l'association invite des personnes."""
    aasc = monde["d"].aasc
    d = DelegationGestion.objects.create(collectivite=monde["mairie"], aasc=aasc, convention_signee_le="2026-10-01",
                                         environment="PROD")
    return {**monde, "dm": d}


def _inviter_des_personnes(monde, delegation, emails, **entetes):  # noqa: F811
    with mock.patch("core.branding.send_branded_mail") as envoi:
        r = _client(monde["cadre"]).post(reverse("delegationgestion-inviter", args=[delegation.id]),
                                         {"emails": emails}, format="json", **entetes)
    return r, envoi


@pytest.mark.django_db
class TestInviterDesPersonnes:

    def test_la_collectivite_apprend_a_son_adresse_officielle_qui_a_ete_invite(self, commune_deleguee):
        r, envoi = _inviter_des_personnes(commune_deleguee, commune_deleguee["dm"], ["quelquun@ailleurs.exemple"])
        assert r.status_code == 200 and r.data["invites"] == 1
        destinataires = [appel.kwargs["recipient_list"] for appel in envoi.call_args_list]
        assert ["quelquun@ailleurs.exemple"] in destinataires
        # L'adresse officielle de la mairie reçoit l'avis, avec l'adresse invitée.
        avis = next(appel for appel in envoi.call_args_list if appel.kwargs["recipient_list"] == ["mairie@ville.exemple"])
        assert "quelquun@ailleurs.exemple" in avis.kwargs["message"]

    def test_les_membres_deja_la_sont_prevenus(self, commune_deleguee):
        maire = User.objects.create_user(username="maire@ville.exemple", email="maire@ville.exemple", password="x",
                                         type="AUT_LOCALE", institution=commune_deleguee["mairie"])
        ContactInstitution.objects.create(institution=commune_deleguee["mairie"], utilisateur=maire, actif=True)
        r, _ = _inviter_des_personnes(commune_deleguee, commune_deleguee["dm"], ["nouveau@ailleurs.exemple"])
        assert r.status_code == 200
        notes = [n for n in Notification.objects.filter(utilisateur=maire)]
        assert len(notes) == 1 and "nouveau@ailleurs.exemple" in notes[0].message

    def test_la_zone_de_formation_ne_cree_pas_de_compte(self, commune_deleguee):
        cadre = commune_deleguee["cadre"]
        cadre.demo_role = "SECOURS"
        cadre.save(update_fields=["demo_role"])
        fictive = Institution.objects.create(nom="Mairie de formation", type=_type("mairie"), commune_code="42186",
                                             environment="DEMO")
        d = DelegationGestion.objects.create(collectivite=fictive, aasc=commune_deleguee["d"].aasc,
                                             convention_signee_le="2026-10-01", environment="DEMO")
        avant = User.objects.count()
        r, envoi = _inviter_des_personnes(commune_deleguee, d, ["essai@ailleurs.exemple"], HTTP_X_ENVIRONMENT="DEMO")
        assert r.status_code == 403, r.data
        assert User.objects.count() == avant and not envoi.called


@pytest.mark.django_db
class TestTerritoireEtZone:

    def test_l_apercu_ne_rend_pas_le_destinataire_d_une_collectivite_hors_territoire(self, monde):  # noqa: F811
        corps = {"sujet": "Votre espace", "corps": "Rejoindre : [LIEN]", "connecteur": "plateforme"}
        url = reverse("delegationgestion-campagne-invitation", args=[monde["d"].id])
        c = _client(monde["cadre"])
        dedans = c.post(url, {**corps, "apercu": str(monde["mairie"].id)}, format="json")
        assert dedans.status_code == 200 and dedans.data["destinataire"] == "mairie@ville.exemple"
        dehors = c.post(url, {**corps, "apercu": str(monde["ailleurs"].id)}, format="json")
        assert dehors.status_code == 400 and "lyon" not in str(dehors.data).lower()
        assert c.post(url, {**corps, "apercu": "pas-un-identifiant"}, format="json").status_code == 400

    def test_une_delegation_de_formation_n_atteint_pas_les_vraies_mairies(self, monde):  # noqa: F811
        cadre = monde["cadre"]
        cadre.demo_role = "SECOURS"
        cadre.save(update_fields=["demo_role"])
        cg_fictif = Institution.objects.create(nom="Conseil départemental de formation", type=_type("cg"),
                                               commune_code="42218", departement_code="42",
                                               secteur_override="departement", environment="DEMO")
        d = DelegationGestion.objects.create(collectivite=cg_fictif, aasc=monde["d"].aasc,
                                             convention_signee_le="2026-10-01", environment="DEMO")
        c = _client(cadre)
        # Ni invitation envoyée à la vraie mairie…
        with mock.patch("core.branding.send_branded_mail") as envoi:
            r = c.post(reverse("delegationgestion-inviter-collectivites", args=[d.id]),
                       {"institutions": [str(monde["mairie"].id)]}, format="json", HTTP_X_ENVIRONMENT="DEMO")
        assert r.status_code == 200 and r.data["envoyees"] == 0 and r.data["hors_territoire"] == 1
        assert not envoi.called and not InvitationCollectivite.objects.exists()
        # … ni fiche réelle retouchée depuis la formation.
        r = c.post(reverse("delegationgestion-coordonnees", args=[d.id]),
                   {"institution": str(monde["mairie"].id), "officiel": {"email": "detourne@ailleurs.exemple"}},
                   format="json", HTTP_X_ENVIRONMENT="DEMO")
        assert r.status_code == 400
        monde["mairie"].refresh_from_db()
        assert monde["mairie"].email == "mairie@ville.exemple"


@pytest.mark.django_db
class TestCoordonnees:

    def test_l_adresse_officielle_d_une_collectivite_qui_a_ses_comptes_ne_se_reecrit_pas(self, monde):  # noqa: F811
        agent = User.objects.create_user(username="agent@ville.exemple", email="agent@ville.exemple", password="x",
                                         type="AUT_LOCALE", institution=monde["mairie"])
        ContactInstitution.objects.create(institution=monde["mairie"], utilisateur=agent, actif=True)
        url = reverse("delegationgestion-coordonnees", args=[monde["d"].id])
        r = _client(monde["cadre"]).post(url, {"institution": str(monde["mairie"].id),
                                               "officiel": {"email": "autre@ailleurs.exemple"},
                                               "referent": {"nom": "Paul", "email": "paul@ville.exemple"}}, format="json")
        assert r.status_code == 400
        monde["mairie"].refresh_from_db()
        assert monde["mairie"].email == "mairie@ville.exemple"
        # Rien n'a été écrit à moitié : le référent du même envoi n'est pas enregistré non plus.
        assert not ReferentCollectivite.objects.filter(institution=monde["mairie"]).exists()
        # La personne référente, elle, reste possible.
        r = _client(monde["cadre"]).post(url, {"institution": str(monde["mairie"].id),
                                               "referent": {"nom": "Paul", "email": "paul@ville.exemple"}}, format="json")
        assert r.status_code == 200

    def test_une_adresse_officielle_illisible_est_refusee(self, monde):  # noqa: F811
        url = reverse("delegationgestion-coordonnees", args=[monde["d"].id])
        r = _client(monde["cadre"]).post(url, {"institution": str(monde["muette"].id),
                                               "officiel": {"email": "pas une adresse"}}, format="json")
        assert r.status_code == 400
        monde["muette"].refresh_from_db()
        assert not monde["muette"].email
        assert _client(monde["cadre"]).post(url, {"institution": "pas-un-identifiant"}, format="json").status_code == 400


@pytest.mark.django_db
def test_rejoindre_par_le_referent_previent_aussi_l_adresse_officielle(monde):  # noqa: F811
    """L'invitation partie chez une personne référente : la mairie apprend à son adresse
    officielle qu'un compte a été ouvert en son nom."""
    ReferentCollectivite.objects.create(institution=monde["mairie"], nom="Julie Martin", email="j.martin@commune.exemple",
                                        environment=monde["mairie"].environment)
    with mock.patch("core.branding.send_branded_mail"):
        _client(monde["cadre"]).post(reverse("delegationgestion-inviter-collectivites", args=[monde["d"].id]),
                                     {"institutions": [str(monde["mairie"].id)]}, format="json")
    jeton = InvitationCollectivite.objects.get().jeton
    corps = {"prenom": "Jean", "nom": "Inconnu", "email": "jean@ailleurs.exemple", "convention_acceptee": True}
    with mock.patch("core.branding.send_branded_mail") as envoi, patch_vues("send_mail_logged"):
        r = _client().post(reverse("rejoindre_collectivite", args=[jeton]), corps, format="json")
    assert r.status_code == 201, r.data
    destinataires = [appel.kwargs["recipient_list"] for appel in envoi.call_args_list]
    assert ["mairie@ville.exemple"] in destinataires and ["j.martin@commune.exemple"] in destinataires
