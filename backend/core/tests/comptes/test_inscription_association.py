"""Inscription d'un bénévole ou d'un responsable d'AASC (14/12/2026, compte de l'Ordre de Malte 42) :
l'association se CHOISIT dans l'annuaire (département, commune, association) ; si elle n'y est
pas, la personne remplit sa fiche, que l'administrateur valide -- elle en devient le bureau."""
import pytest
from unittest.mock import patch
from django.urls import reverse
from rest_framework import status

from core.models import (
    Commune, ContactInstitution, DemandeAdhesionAssociation, Institution, InstitutionType, User,
)


def _aasc(nom="Protection Civile Loire", commune="42218", dep="42"):
    t, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    return Institution.objects.create(nom=nom, type=t, commune_code=commune, commune_nom="Saint-Étienne",
                                      departement_code=dep)


def _payload(**extra):
    return {"username": "fred@asso.org", "email": "fred@asso.org", "password": "TestPass123!",
            "first_name": "Fred", "last_name": "B", "type": "SECOURS", "phone_number": "0612345678",
            "postal_code": "42000", "institution_type": "aasc", "institution_name": "",
            "commune_name": "Saint-Étienne", "commune_code": "42218", **extra}


@pytest.fixture
def commune(db):
    return Commune.objects.create(code="42218", nom="Saint-Étienne", centre_latitude=45.43,
                                  centre_longitude=4.39, departement_code="42")


@pytest.mark.django_db
class TestAnnuaire:
    def test_departement_puis_commune_puis_associations(self, api_client):
        a = _aasc()
        _aasc(nom="Sans commune", commune=None, dep="42")
        deps = api_client.get(reverse('associations_annuaire')).data["departements"]
        assert deps[0]["code"] == "42" and deps[0]["nombre"] == 2
        communes = api_client.get(reverse('associations_annuaire'), {"departement": "42"}).data["communes"]
        assert [c["code"] for c in communes] == ["42218", "NR-42"]
        assos = api_client.get(reverse('associations_annuaire'), {"commune": "42218"}).data["associations"]
        assert assos == [{"id": str(a.id), "nom": a.nom, "commune_nom": "Saint-Étienne", "agreee": True}]
        assert [x["nom"] for x in api_client.get(reverse('associations_annuaire'),
                                                 {"commune": "NR-42"}).data["associations"]] == ["Sans commune"]


@pytest.mark.django_db
class TestBenevoleChoisitSonAssociation:
    def test_rattachement_exact_a_l_approbation(self, api_client):
        a = _aasc()
        r = api_client.post(reverse('user-register'), _payload(association_id=str(a.id)), format='json')
        assert r.status_code == status.HTTP_201_CREATED, r.data
        user = User.objects.get(id=r.data["user"]["id"])
        assert user.pending_institution_id == a.id and user.pending_institution_name == a.nom
        admin = User.objects.create_user(username="adm", email="adm@t.fr", password="x", type="ADMIN", enabled=True)
        api_client.force_authenticate(user=admin)
        with patch('django.core.mail.send_mail'):
            assert api_client.post(reverse('user-approve-account', kwargs={'pk': user.id})).status_code == 200
        assert ContactInstitution.objects.filter(institution=a, utilisateur=user, actif=True).exists()
        user.refresh_from_db()
        assert user.pending_institution_id is None

    def test_association_inconnue_refusee(self, api_client):
        import uuid
        r = api_client.post(reverse('user-register'), _payload(association_id=str(uuid.uuid4())), format='json')
        assert r.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestResponsableInscritSonAssociation:
    fiche = {"nom": "Ordre de Malte France - Loire", "activite": "Secours et aide aux personnes",
             "commune_code": "42218", "agrement": "Arrêté du 1er janvier 2026", "fonction": "Délégué départemental"}

    def test_fiche_deposee_puis_validee_par_l_admin(self, api_client, commune):
        r = api_client.post(reverse('user-register'), _payload(association_a_creer=self.fiche), format='json')
        assert r.status_code == status.HTTP_201_CREATED, r.data
        user = User.objects.get(id=r.data["user"]["id"])
        demande = DemandeAdhesionAssociation.objects.get(demandeur=user)
        assert demande.environment == "PROD" and demande.agrement
        assert not user.is_active

        admin = User.objects.create_user(username="adm", email="adm@t.fr", password="x", type="ADMIN", enabled=True)
        api_client.force_authenticate(user=admin)
        r = api_client.post(reverse('adhesion_demande', kwargs={'pk': demande.id}), {"geste": "accepter"}, format='json')
        assert r.status_code == 200, r.data
        user.refresh_from_db()
        assert user.is_active and user.enabled and user.pending_institution_type is None
        contact = ContactInstitution.objects.get(utilisateur=user)
        assert contact.membre_bureau and contact.institution.type.code == "aasc"

    def test_approbation_du_compte_avant_la_fiche_ne_cree_rien(self, api_client, commune):
        r = api_client.post(reverse('user-register'), _payload(association_a_creer=self.fiche), format='json')
        user = User.objects.get(id=r.data["user"]["id"])
        admin = User.objects.create_user(username="adm", email="adm@t.fr", password="x", type="ADMIN", enabled=True)
        api_client.force_authenticate(user=admin)
        with patch('django.core.mail.send_mail'):
            api_client.post(reverse('user-approve-account', kwargs={'pk': user.id}))
        assert not ContactInstitution.objects.filter(utilisateur=user).exists()
        api_client.force_authenticate(user=user)
        me = api_client.get(reverse('auth_me')).data
        assert me["association_a_declarer"] == {"nom": self.fiche["nom"], "statut": "EN_ATTENTE"}
        r = api_client.put(reverse('adhesion_demandes'), {"telephone": "0477000000", "nom": "Ordre de Malte - Loire"}, format='json')
        assert r.status_code == 200 and r.data["nom"] == "Ordre de Malte - Loire"

    def test_fiche_incomplete_refusee(self, api_client, commune):
        fiche = {**self.fiche, "agrement": ""}
        r = api_client.post(reverse('user-register'), _payload(association_a_creer=fiche), format='json')
        assert r.status_code == status.HTTP_400_BAD_REQUEST
        assert "agrement" in r.data["association_a_creer"]

    def test_doublon_renvoye_vers_l_annuaire(self, api_client, commune):
        _aasc(nom=self.fiche["nom"])
        r = api_client.post(reverse('user-register'), _payload(association_a_creer=self.fiche), format='json')
        assert r.status_code == status.HTTP_400_BAD_REQUEST
        assert "annuaire" in str(r.data)


@pytest.mark.django_db
def test_ancien_compte_sans_association_invite_a_remplir_la_fiche(api_client):
    """Cas de l'Ordre de Malte 42 : nom tapé, association absente, compte validé."""
    user = User.objects.create_user(username="f@o.org", email="f@o.org", password="x", type="SECOURS",
                                    enabled=True, is_active=True, pending_institution_name="UDIOM42",
                                    pending_institution_type="aasc")
    api_client.force_authenticate(user=user)
    assert api_client.get(reverse('auth_me')).data["association_a_declarer"] == {"nom": "UDIOM42", "statut": "A_DECLARER"}
