from core.tests.outils_chiffre import filtrer_chiffre
from core.tests.outils_droits import rendre_gestionnaire
import pytest
from django.core import mail
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from core.models import (
    AffectationRoleOperationnel,
    Competence,
    Crisis,
    Dossier,
    DossierParticipant,
    Institution,
    InstitutionType,
    Notification,
    Request,
    RoleOperationnel,
    Team,
)

REQUEST_PAYLOAD = {
    "title": "Besoin de nourriture",
    "location": "POINT (5.7245 45.1885)",
    "first_name_request": "Marie",
    "last_name_request": "Demandeuse",
    "email_request": "marie.demandeuse@test.fr",
    "phone_request": "0600000000",
    "status": "NON_TRAITEE",
}


@pytest.fixture
def crisis(db):
    return Crisis.objects.create(name="Crise test demandes", type="INCENDIE", location="POINT (5.72 45.18)")


@pytest.fixture
def request_obj(db, request_type, crisis, create_user):
    author = create_user(username="demandeur@test.fr", email="demandeur@test.fr", type="UTIL_SIMPLE")
    return Request.objects.create(request_type=request_type, crisis=crisis, author=author, **REQUEST_PAYLOAD)


@pytest.fixture
def team(db):
    return Team.objects.create(name="Equipe Alpha", description="", color="#3b82f6")


@pytest.fixture
def local_authority_client(create_user, crisis):
    user = create_user(username="autorite-requests@test.fr", email="autorite-requests@test.fr", type="AUT_LOCALE")
    # (15/12/2026 : droits resserrés, core/role_crise.peut_reguler) : affecter une demande de
    # crise revient à la collectivité qui pilote la crise, plus à tout compte institutionnel.
    rendre_gestionnaire(user, crisis)
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.mark.django_db
class TestAssignRequestToTeam:

    def test_assign_creates_dossier_with_demandeur_participant(self, local_authority_client, request_obj, team):
        client, _ = local_authority_client

        response = client.post(
            reverse('request-assign-team', args=[request_obj.id]),
            {"team": str(team.id)},
            format='json',
        )

        assert response.status_code == status.HTTP_200_OK
        dossier = Dossier.objects.get(id=response.data["dossier"])
        assert dossier.demande == request_obj
        assert dossier.equipe == team
        assert dossier.crise == request_obj.crisis
        assert dossier.statut == Dossier.Statut.AFFECTE
        assert DossierParticipant.objects.filter(
            dossier=dossier, utilisateur=request_obj.author, role=DossierParticipant.Role.DEMANDEUR
        ).exists()
        assert team.assigned_requests.filter(pk=request_obj.pk).exists()

    def test_demandeur_receives_email(self, local_authority_client, request_obj, team):
        client, _ = local_authority_client
        client.post(reverse('request-assign-team', args=[request_obj.id]), {"team": str(team.id)}, format='json')

        assert len(mail.outbox) == 1
        assert request_obj.email_request in mail.outbox[0].to

    def test_team_regulateur_gets_notified(self, local_authority_client, request_obj, team, create_user):
        client, _ = local_authority_client
        regulateur = create_user(username="regulateur@test.fr", email="regulateur@test.fr", type="UTIL_SIMPLE")
        team.members.add(regulateur)
        role, _ = RoleOperationnel.objects.get_or_create(code="REGULATEUR", defaults={"libelle": "Régulateur"})
        competence = Competence.objects.create(nom="Nourriture (test)")
        team.competences.add(competence)
        itype = InstitutionType.objects.create(code="MAIRIE_REQ_TEST", libelle="Mairie")
        institution = Institution.objects.create(nom="Mairie regulateur test", type=itype)
        AffectationRoleOperationnel.objects.create(
            utilisateur=regulateur, institution=institution, competence=competence, role=role, actif=True,
        )

        response = client.post(
            reverse('request-assign-team', args=[request_obj.id]), {"team": str(team.id)}, format='json'
        )

        assert response.data["regulateurs_notifies"] == 1
        assert filtrer_chiffre(Notification.objects.filter(utilisateur=regulateur), titre__icontains="affectée").exists()

    def test_reassigning_same_team_is_noop(self, local_authority_client, request_obj, team):
        client, _ = local_authority_client
        client.post(reverse('request-assign-team', args=[request_obj.id]), {"team": str(team.id)}, format='json')
        assert Dossier.objects.filter(demande=request_obj).count() == 1

        response = client.post(
            reverse('request-assign-team', args=[request_obj.id]), {"team": str(team.id)}, format='json'
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.data.get("already_assigned") is True
        assert Dossier.objects.filter(demande=request_obj).count() == 1

    def test_request_without_crisis_cannot_be_assigned(self, local_authority_client, request_type, team, create_user):
        client, _ = local_authority_client
        author = create_user(username="sanscrisis@test.fr", email="sanscrisis@test.fr", type="UTIL_SIMPLE")
        orphan_request = Request.objects.create(
            request_type=request_type, crisis=None, author=author,
            **{**REQUEST_PAYLOAD, "email_request": "sanscrisis@test.fr"},
        )

        response = client.post(
            reverse('request-assign-team', args=[orphan_request.id]), {"team": str(team.id)}, format='json'
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not Dossier.objects.filter(demande=orphan_request).exists()
        assert not team.assigned_requests.filter(pk=orphan_request.pk).exists()

    def test_simple_user_cannot_assign_request_to_team(self, authenticated_client, request_obj, team):
        client, _ = authenticated_client
        response = client.post(
            reverse('request-assign-team', args=[request_obj.id]), {"team": str(team.id)}, format='json'
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestTeamPatchAssignedRequestsCreatesDossier:
    """PATCH générique sur une équipe (assigned_request_ids) — voie utilisée par
    teams.component, onglet "Demandes assignées" — doit créer le même dossier de suivi que
    RequestViewSet.assign_team (voir TeamViewSet.perform_update). Avant ce correctif, ce
    chemin ajoutait bien la demande à Team.assigned_requests mais ne créait jamais de dossier."""

    def test_adding_request_via_team_patch_creates_dossier(self, local_authority_client, request_obj, team):
        client, _ = local_authority_client

        response = client.patch(
            reverse('team-detail', args=[team.id]),
            {"assigned_request_ids": [str(request_obj.id)]},
            format='json',
        )

        assert response.status_code == status.HTTP_200_OK
        dossier = Dossier.objects.get(demande=request_obj)
        assert dossier.equipe == team
        assert dossier.crise == request_obj.crisis
        assert dossier.statut == Dossier.Statut.AFFECTE
        assert team.assigned_requests.filter(pk=request_obj.pk).exists()

    def test_patch_with_already_assigned_request_does_not_duplicate_dossier(self, local_authority_client, request_obj, team):
        client, _ = local_authority_client
        client.patch(reverse('team-detail', args=[team.id]), {"assigned_request_ids": [str(request_obj.id)]}, format='json')
        assert Dossier.objects.filter(demande=request_obj).count() == 1

        response = client.patch(
            reverse('team-detail', args=[team.id]),
            {"assigned_request_ids": [str(request_obj.id)]},
            format='json',
        )

        assert response.status_code == status.HTTP_200_OK
        assert Dossier.objects.filter(demande=request_obj).count() == 1

    def test_removing_request_via_patch_does_not_delete_dossier(self, local_authority_client, request_obj, team):
        client, _ = local_authority_client
        client.patch(reverse('team-detail', args=[team.id]), {"assigned_request_ids": [str(request_obj.id)]}, format='json')
        dossier = Dossier.objects.get(demande=request_obj)

        response = client.patch(reverse('team-detail', args=[team.id]), {"assigned_request_ids": []}, format='json')

        assert response.status_code == status.HTTP_200_OK
        assert not team.assigned_requests.filter(pk=request_obj.pk).exists()
        assert Dossier.objects.filter(id=dossier.id).exists()

    def test_patch_unrelated_field_does_not_create_dossier(self, local_authority_client, request_obj, team):
        """Changer un autre champ (ex: couleur) sans toucher assigned_request_ids ne doit rien
        déclencher — assigned_requests n'est simplement pas dans validated_data."""
        client, _ = local_authority_client

        response = client.patch(reverse('team-detail', args=[team.id]), {"color": "#ff0000"}, format='json')

        assert response.status_code == status.HTTP_200_OK
        assert not Dossier.objects.filter(demande=request_obj).exists()


@pytest.mark.django_db
class TestNotificationApi:

    def test_user_only_sees_own_notifications(self, create_user):
        me = create_user(username="me@test.fr", email="me@test.fr", type="UTIL_SIMPLE")
        other = create_user(username="other@test.fr", email="other@test.fr", type="UTIL_SIMPLE")
        Notification.objects.create(utilisateur=me, titre="Pour moi", message="...")
        Notification.objects.create(utilisateur=other, titre="Pas pour moi", message="...")

        client = APIClient()
        client.force_authenticate(user=me)
        response = client.get(reverse('notification-list'))

        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["titre"] == "Pour moi"

    def test_anonymous_cannot_list_notifications(self):
        client = APIClient()
        response = client.get(reverse('notification-list'))
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_user_can_mark_own_notification_as_read(self, create_user):
        me = create_user(username="me2@test.fr", email="me2@test.fr", type="UTIL_SIMPLE")
        notif = Notification.objects.create(utilisateur=me, titre="Test", message="...")

        client = APIClient()
        client.force_authenticate(user=me)
        response = client.patch(reverse('notification-detail', args=[notif.id]), {"lu": True}, format='json')

        assert response.status_code == status.HTTP_200_OK
        notif.refresh_from_db()
        assert notif.lu is True


@pytest.mark.django_db
class TestRequestHebergementDetails:
    """Critères détaillés du logement recherché (voir HebergementDetailsMixin, partagé avec
    Offer) — Request n'avait jusqu'ici aucun champ hébergement (contrairement à Offer)."""

    def test_declares_full_hebergement_details(self, api_client, request_type):
        payload = {
            **REQUEST_PAYLOAD,
            "email_request": "hebergement-recherche@test.fr",
            "request_type": str(request_type.id),
            "hebergement_duree": "TEMPORAIRE",
            "type_loyer": "GRATUIT",
            "type_logement": "MAISON",
            "niveau_logement": "PLAIN_PIED",
            "nombre_pieces": 3,
            "nombre_chambres": 2,
            "capacite_adultes": 3,
            "capacite_enfants": 2,
            "animaux_acceptes": True,
            "jardin": True,
            "pmr_compatible": False,
        }
        response = api_client.post(reverse('request-list'), payload, format='json')
        assert response.status_code == status.HTTP_201_CREATED
        d = response.data
        assert d['hebergement_duree'] == "TEMPORAIRE"
        assert d['type_loyer'] == "GRATUIT"
        assert d['type_logement'] == "MAISON"
        assert d['niveau_logement'] == "PLAIN_PIED"
        assert d['nombre_pieces'] == 3
        assert d['nombre_chambres'] == 2
        assert d['capacite_adultes'] == 3
        assert d['capacite_enfants'] == 2
        assert d['animaux_acceptes'] is True
        assert d['jardin'] is True
        assert d['pmr_compatible'] is False

    def test_hebergement_details_all_optional(self, request_obj):
        assert request_obj.hebergement_duree is None
        assert request_obj.type_loyer is None
        assert request_obj.type_logement is None
        assert request_obj.animaux_acceptes is False
        assert request_obj.jardin is False
        assert request_obj.pmr_compatible is False

    def test_type_logement_rejects_invalid_choice(self, api_client, request_type):
        payload = {
            **REQUEST_PAYLOAD,
            "email_request": "logement-invalide@test.fr",
            "request_type": str(request_type.id),
            "type_logement": "CHATEAU",
        }
        response = api_client.post(reverse('request-list'), payload, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestRequestZoneRechercheHebergement:
    """Une demande d'hébergement n'a pas d'adresse précise : sa zone de recherche (une ou
    plusieurs communes + rayon optionnel) remplace `location`/`commune_code` — voir
    request-help-form, qui n'envoie plus aucune adresse pour ce besoin."""

    def test_creates_without_location_using_zone_communes(self, api_client, request_type):
        payload = {
            "title": "Recherche logement zone",
            "first_name_request": "Marie",
            "last_name_request": "Demandeuse",
            "email_request": "zone-recherche@test.fr",
            "phone_request": "0600000000",
            "status": "NON_TRAITEE",
            "request_type": str(request_type.id),
            "zone_recherche_communes": ["38185", "38151"],
            "zone_recherche_rayon_km": 20,
            "commune_code": "38185",
        }
        response = api_client.post(reverse('request-list'), payload, format='json')
        assert response.status_code == status.HTTP_201_CREATED
        from core.crypto_fields import blind_index
        req = Request.objects.get(email_request_bidx=blind_index("zone-recherche@test.fr"))
        assert req.location is None
        assert req.zone_recherche_communes == ["38185", "38151"]
        assert req.zone_recherche_rayon_km == 20
        assert req.commune_code == "38185"

    def test_zone_recherche_defaults_to_empty_list(self, request_obj):
        assert request_obj.zone_recherche_communes == []
        assert request_obj.zone_recherche_rayon_km is None

    def test_location_now_optional_on_request(self, request_type):
        """Assouplissement nécessaire pour la zone de recherche (voir migration 0099) — même
        patron qu'Offer.location, déjà nullable."""
        req = Request.objects.create(
            title="Sans localisation", request_type=request_type,
            first_name_request="Zz", last_name_request="Test",
            email_request="sans-location@test.fr", phone_request="0600000000",
        )
        assert req.location is None
