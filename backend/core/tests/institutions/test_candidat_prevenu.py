"""Le candidat apprend la décision de l'association, et sa fiche existe dès l'acceptation (31/12/2026)."""
import pytest

from core import recrutement_association as ra
from core.models import (
    CandidatureAssociation, ContactInstitution, FicheBenevole, Institution, InstitutionType, Notification, Offer, User,
)


@pytest.fixture
def candidature(db):
    t, _ = InstitutionType.objects.get_or_create(code="AASC", defaults={"libelle": "AASC"})
    asso = Institution.objects.create(nom="Secours d'essai", type=t, actif=True)
    bureau = User.objects.create_user(username="b@cand.test", email="b@cand.test", password="x", type="UTIL_SIMPLE")
    ContactInstitution.objects.create(institution=asso, utilisateur=bureau, actif=True, membre_bureau=True)
    candidat = User.objects.create_user(username="c@cand.test", email="c@cand.test", password="x", type="UTIL_SIMPLE")
    return CandidatureAssociation.objects.create(institution=asso, utilisateur=candidat), bureau


def test_acceptee(candidature, mailoutbox, django_capture_on_commit_callbacks):
    c, bureau = candidature
    with django_capture_on_commit_callbacks(execute=True):
        ra.accepter(c, bureau)
    assert any(n.titre.startswith("Candidature acceptée") for n in Notification.objects.filter(utilisateur=c.utilisateur))
    assert any(m.subject.startswith("Candidature acceptée") and m.to == ["c@cand.test"] for m in mailoutbox)
    assert FicheBenevole.objects.filter(utilisateur=c.utilisateur).exists()
    assert Offer.objects.filter(author=c.utilisateur, institution=c.institution, visibilite="INTERNE").count() == 1


def test_refusee_le_motif_seulement_dans_le_courriel(candidature, mailoutbox, django_capture_on_commit_callbacks):
    c, bureau = candidature
    with django_capture_on_commit_callbacks(execute=True):
        ra.refuser(c, bureau, "Section complète cette année")
    n = next(n for n in Notification.objects.filter(utilisateur=c.utilisateur) if n.titre.startswith("Candidature non retenue"))
    assert "Section complète" not in n.message
    assert any("Motif : Section complète cette année" in m.body for m in mailoutbox)
    assert not FicheBenevole.objects.filter(utilisateur=c.utilisateur).exists()
