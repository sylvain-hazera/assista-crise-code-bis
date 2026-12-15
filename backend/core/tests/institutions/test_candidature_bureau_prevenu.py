"""Le bureau d'une association est prévenu des candidatures et les valide (15/12/2026) : une
inscription qui choisit l'association dans l'annuaire, ou qui suit un lien d'invitation, devient
une candidature de l'onglet Candidatures ; accepter active le compte."""
from unittest.mock import patch

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import (
    CandidatureAssociation, Commune, ContactInstitution, Institution, InstitutionType,
    InvitationAssociation, Notification, User,
)


def _client(u):
    c = APIClient()
    c.force_authenticate(user=u)
    return c


@pytest.fixture
def malte(db):
    Commune.objects.update_or_create(code="42218", defaults={"nom": "Saint-Étienne", "departement_code": "42"})
    t, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    return Institution.objects.create(nom="Ordre de Malte essai 42", type=t, commune_code="42218",
                                      commune_nom="Saint-Étienne", departement_code="42")


@pytest.fixture
def fred(create_user, malte):
    u = create_user(username="fred@malte.org", email="fred@malte.org", type="SECOURS", institution=malte)
    ContactInstitution.objects.create(institution=malte, utilisateur=u, actif=True, membre_bureau=True)
    return u


def _inscrire(client, **extra):
    corps = {"username": "pax@exemple.fr", "email": "pax@exemple.fr", "password": "TestPass123!",
             "first_name": "Paul", "last_name": "Pax", "type": "SECOURS", "phone_number": "0612345678",
             "postal_code": "42000", "institution_type": "aasc", "institution_name": "",
             "commune_name": "Saint-Étienne", "commune_code": "42218", **extra}
    with patch("core.audit.send_mail_logged") as mail:
        reponse = client.post(reverse("user-register"), corps, format="json")
    return reponse, mail


@pytest.mark.django_db
class TestInscriptionPrevientLeBureau:
    def test_choisie_dans_l_annuaire(self, api_client, malte, fred):
        reponse, mail = _inscrire(api_client, association_id=str(malte.id))
        assert reponse.status_code == 201, reponse.data
        pax = User.objects.get(id=reponse.data["user"]["id"])
        candidature = CandidatureAssociation.objects.get(utilisateur=pax, institution=malte)
        assert candidature.etape == "DEMANDE"
        assert Notification.objects.filter(utilisateur=fred).exists()
        assert any("fred@malte.org" in (appel.args[4] if len(appel.args) > 4 else appel.kwargs.get("recipient_list", []))
                   for appel in mail.call_args_list)

    def test_le_bureau_accepte_et_le_compte_s_active(self, api_client, malte, fred):
        reponse, _ = _inscrire(api_client, association_id=str(malte.id))
        pax = User.objects.get(id=reponse.data["user"]["id"])
        assert not pax.is_active
        candidature = CandidatureAssociation.objects.get(utilisateur=pax)
        accepte = _client(fred).post(reverse("candidatureassociation-accepter", args=[candidature.id]))
        assert accepte.status_code == 200, accepte.data
        pax.refresh_from_db()
        assert pax.is_active and pax.enabled and pax.pending_institution_id is None
        assert ContactInstitution.objects.filter(institution=malte, utilisateur=pax, actif=True).exists()

    def test_par_lien_d_invitation(self, api_client, malte, fred):
        invitation = InvitationAssociation.objects.create(institution=malte, cree_par=fred, libelle="Forum")
        apercu = api_client.get(reverse("association_invitation_apercu"), {"jeton": invitation.jeton})
        assert apercu.status_code == 200 and apercu.data["association"]["nom"] == malte.nom
        assert api_client.get(reverse("association_invitation_apercu"), {"jeton": "faux"}).status_code == 404
        reponse, _ = _inscrire(api_client, association_id=str(malte.id), invitation=invitation.jeton)
        candidature = CandidatureAssociation.objects.get(utilisateur_id=reponse.data["user"]["id"])
        assert candidature.invitation_id == invitation.id

    def test_validation_par_l_administrateur_ferme_le_dossier(self, api_client, malte, fred, create_user):
        reponse, _ = _inscrire(api_client, association_id=str(malte.id))
        pax = User.objects.get(id=reponse.data["user"]["id"])
        admin = create_user(username="adm@t.fr", email="adm@t.fr", type="ADMIN")
        with patch("django.core.mail.send_mail"):
            assert _client(admin).post(reverse("user-approve-account", kwargs={"pk": pax.id})).status_code == 200
        assert CandidatureAssociation.objects.get(utilisateur=pax).etape == "ACCEPTE"

    def test_refus_par_l_administrateur_ferme_le_dossier(self, api_client, malte, fred, create_user):
        reponse, _ = _inscrire(api_client, association_id=str(malte.id))
        pax = User.objects.get(id=reponse.data["user"]["id"])
        admin = create_user(username="adm2@t.fr", email="adm2@t.fr", type="ADMIN")
        with patch("django.core.mail.send_mail"):
            _client(admin).post(reverse("user-reject-account", kwargs={"pk": pax.id}), {"reason": "Doublon"}, format="json")
        candidature = CandidatureAssociation.objects.get(utilisateur=pax)
        assert candidature.etape == "REFUSE" and candidature.motif_refus == "Doublon"


@pytest.mark.django_db
def test_candidature_spontanee_previent_le_bureau(malte, fred, create_user):
    marie = create_user(username="marie@exemple.fr", email="marie@exemple.fr", type="UTIL_SIMPLE")
    with patch("core.recrutement_association.prevenir_bureau") as prevenir:
        reponse = _client(marie).post(reverse("candidatureassociation-list"), {"institution": str(malte.id)}, format="json")
    assert reponse.status_code == 201, reponse.data
    assert prevenir.call_count == 1
