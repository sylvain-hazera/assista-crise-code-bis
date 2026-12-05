"""Une personne qui se rattache elle-même à une collectivité choisit librement son rôle, mais
les membres en place en sont prévenus (05/12/2026)."""
from unittest.mock import patch

import pytest

from core.institution_attachment import attach_user_with_role
from core.models import AffectationRoleOperationnel, Institution, InstitutionType, RoleOperationnel, User


def _role(code, libelle):
    return RoleOperationnel.objects.get_or_create(code=code, defaults={"libelle": libelle})[0]


def _personne(email, prenom="P"):
    return User.objects.create_user(username=email, email=email, password="x", type="AUT_LOCALE",
                                    first_name=prenom, last_name="Test")


@pytest.fixture
def mairie(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE_ARRIVEE", defaults={"libelle": "Mairie"})
    return Institution.objects.create(nom="Mairie d'Arrivée", type=itype, commune_code="42998")


def _rattacher(user, mairie, code):
    with patch("core.institution_attachment.send_branded_mail") as mail, \
            patch("core.notifications_application.notifier") as notif:
        attach_user_with_role(user, mairie, code)
    return [c.kwargs["recipient_list"][0] for c in mail.call_args_list], notif


@pytest.mark.django_db
def test_les_dirigeants_sont_prevenus_et_le_role_est_garde(mairie):
    dos, intervenant = _role("DOS", "Directeur des opérations de secours"), _role("INTERVENANT", "Intervenant")
    maire, agent = _personne("maire@arrivee.fr"), _personne("agent@arrivee.fr")
    AffectationRoleOperationnel.objects.create(utilisateur=maire, institution=mairie, role=dos, actif=True)
    AffectationRoleOperationnel.objects.create(utilisateur=agent, institution=mairie, role=intervenant, actif=True)

    nouveau = _personne("nouveau@arrivee.fr", "Nina")
    destinataires, notif = _rattacher(nouveau, mairie, "DOS")

    assert AffectationRoleOperationnel.objects.filter(utilisateur=nouveau, role=dos, actif=True).exists()
    assert destinataires == ["maire@arrivee.fr"]
    titre, corps = notif.call_args.args[2], notif.call_args.args[3]
    assert "Nina" in titre and dos.libelle in corps


@pytest.mark.django_db
def test_sans_dirigeant_tous_les_membres_sont_prevenus(mairie):
    intervenant = _role("INTERVENANT", "Intervenant")
    for email in ("a@arrivee.fr", "b@arrivee.fr"):
        AffectationRoleOperationnel.objects.create(utilisateur=_personne(email), institution=mairie,
                                                   role=intervenant, actif=True)
    destinataires, _ = _rattacher(_personne("c@arrivee.fr"), mairie, "INTERVENANT")
    assert sorted(destinataires) == ["a@arrivee.fr", "b@arrivee.fr"]


@pytest.mark.django_db
def test_le_premier_membre_ne_previent_personne(mairie):
    _role("DOS", "DOS")
    destinataires, notif = _rattacher(_personne("premier@arrivee.fr"), mairie, "DOS")
    assert destinataires == [] and not notif.called


@pytest.mark.django_db
def test_un_second_rattachement_identique_ne_previent_pas_deux_fois(mairie):
    dos = _role("DOS", "DOS")
    AffectationRoleOperationnel.objects.create(utilisateur=_personne("m@arrivee.fr"), institution=mairie,
                                               role=dos, actif=True)
    _role("INTERVENANT", "Intervenant")
    nouveau = _personne("n@arrivee.fr")
    _rattacher(nouveau, mairie, "INTERVENANT")
    destinataires, _ = _rattacher(nouveau, mairie, "INTERVENANT")
    assert destinataires == []
