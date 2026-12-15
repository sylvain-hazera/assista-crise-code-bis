"""Candidature à une réserve associative (15/12/2026) : la case cochée à l'inscription sur le
site de la réserve devient une candidature de l'onglet Candidatures, le bureau est prévenu et
sa décision solde la candidature du compte."""
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from core.crypto_fields import blind_index
from core.models import (
    CandidatureAssociation, ContactInstitution, Institution, InstitutionType,
    InstitutionWebDomaine, Notification, User,
)
from core.notifications_admin import filtre_comptes_en_attente
from core.recrutement_association import accepter, refuser

DOMAINE = "reserve-asso.exemple.fr"


@pytest.fixture
def reserve(db, settings):
    settings.ALLOWED_HOSTS = list(settings.ALLOWED_HOSTS) + [DOMAINE]
    itype, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    institution = Institution.objects.create(nom="Reserve Asso Test", type=itype, reserve_active=True)
    InstitutionWebDomaine.objects.create(institution=institution, hostname=DOMAINE)
    return institution


@pytest.fixture
def bureau(create_user, reserve):
    u = create_user(username="chef@reserve.fr", email="chef@reserve.fr", type="SECOURS", institution=reserve)
    ContactInstitution.objects.create(institution=reserve, utilisateur=u, actif=True, membre_bureau=True)
    return u


def _inscrire(email):
    with patch("core.audit.send_mail_logged"):
        r = APIClient().post("/api/register/", {
            "username": email, "email": email, "password": "MotDePasse!2026", "first_name": "Jon",
            "last_name": "Jin", "type": "UTIL_SIMPLE", "souhaite_rejoindre_reserve": True,
        }, format="json", HTTP_HOST=DOMAINE)
    assert r.status_code == 201, r.data
    return User.objects.get(email_bidx=blind_index(email))


@pytest.mark.django_db
class TestCandidatureReserve:
    def test_la_case_cree_une_candidature_et_previent_le_bureau(self, reserve, bureau):
        candidat = _inscrire("jon@exemple.fr")
        c = CandidatureAssociation.objects.get(utilisateur=candidat, institution=reserve)
        assert c.etape == "DEMANDE"
        assert Notification.objects.filter(utilisateur=bureau).exists()
        # Compte citoyen actif tout de suite, jamais en validation des comptes.
        assert candidat.is_active and candidat.enabled
        assert not User.objects.filter(filtre_comptes_en_attente(), pk=candidat.pk).exists()

    def test_accepter_rattache_et_solde(self, reserve, bureau):
        candidat = _inscrire("jon2@exemple.fr")
        c = CandidatureAssociation.objects.get(utilisateur=candidat)
        accepter(c, bureau)
        candidat.refresh_from_db()
        assert candidat.reserve_verifiee is True
        assert candidat.type == "UTIL_SIMPLE"
        assert ContactInstitution.objects.filter(institution=reserve, utilisateur=candidat, actif=True).exists()

    def test_refuser_solde_aussi(self, reserve, bureau):
        candidat = _inscrire("jon3@exemple.fr")
        refuser(CandidatureAssociation.objects.get(utilisateur=candidat), bureau, "Hors secteur")
        candidat.refresh_from_db()
        assert candidat.reserve_verifiee is True
