import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from core.models import (
    AffectationCompetence,
    AuditLog,
    Competence,
    ContactInstitution,
    Crisis,
    Institution,
    InstitutionType,
    Team,
)


@pytest.fixture
def competence(db):
    return Competence.objects.create(nom="Compétence équipe test")


@pytest.fixture
def team(db):
    return Team.objects.create(name="Equipe thèmes test", description="", color="#3b82f6")


@pytest.fixture
def crisis(db):
    return Crisis.objects.create(name="Crise affectation test", type="INCENDIE", location="POINT (5.72 45.18)")


@pytest.fixture
def institutional_client(create_user):
    user = create_user(username="institution-affectation@test.fr", email="institution-affectation@test.fr", type="AUT_LOCALE")
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.mark.django_db
class TestTeamCompetences:

    def test_competence_ids_readable_and_writable(self, institutional_client, team, competence):
        client, _ = institutional_client

        response = client.patch(
            reverse('team-detail', args=[team.id]),
            {"competence_ids": [str(competence.id)]},
            format='json',
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.data["competence_ids"] == [competence.id] or [str(x) for x in response.data["competence_ids"]] == [str(competence.id)]
        team.refresh_from_db()
        assert list(team.competences.all()) == [competence]


@pytest.mark.django_db
class TestAffectationCompetencePermissions:

    def test_institutional_actor_can_create(self, institutional_client, crisis, competence, team):
        client, user = institutional_client
        _rattacher(team, user)   # son équipe (22/12/2026)

        response = client.post(
            reverse('affectationcompetence-list'),
            {"crise": str(crisis.id), "competence": str(competence.id), "equipe": str(team.id)},
            format='json',
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert AuditLog.objects.filter(objet_type="AffectationCompetence", action__code="AFFECTATION").exists()

    def test_simple_user_cannot_create(self, create_user, crisis, competence, team):
        outsider = create_user(username="simple-affectation-comp@test.fr", email="simple-affectation-comp@test.fr", type="UTIL_SIMPLE")
        client = APIClient()
        client.force_authenticate(user=outsider)

        response = client.post(
            reverse('affectationcompetence-list'),
            {"crise": str(crisis.id), "competence": str(competence.id), "equipe": str(team.id)},
            format='json',
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_update_logs_modification(self, institutional_client, crisis, competence, team):
        client, user = institutional_client
        _rattacher(team, user)   # son équipe (22/12/2026)
        affectation = AffectationCompetence.objects.create(crise=crisis, competence=competence, equipe=team, active=True)

        response = client.patch(
            reverse('affectationcompetence-detail', args=[affectation.id]),
            {"active": False},
            format='json',
        )

        assert response.status_code == status.HTTP_200_OK
        assert AuditLog.objects.filter(objet_type="AffectationCompetence", action__code="MODIFICATION").exists()


@pytest.mark.django_db
class TestSpecialitesVersAffectations:
    """Cocher une spécialité sur la fiche équipe ne produisait aucune suggestion : seule une
    AffectationCompetence est lue par le moteur. La fiche la crée désormais pour chaque crise de
    l'équipe (24/10/2026) -- même correctif que dans le wizard de démarrage de crise."""

    def test_competence_et_crise_creent_l_affectation(self, institutional_client, team, competence, crisis):
        client, _ = institutional_client

        reponse = client.patch(
            reverse('team-detail', args=[team.id]),
            {"competence_ids": [str(competence.id)], "assigned_crisis_ids": [str(crisis.id)]},
            format='json',
        )

        assert reponse.status_code == status.HTTP_200_OK
        assert AffectationCompetence.objects.filter(
            crise=crisis, competence=competence, equipe=team, active=True,
        ).count() == 1

    def test_sans_crise_aucune_affectation(self, institutional_client, team, competence):
        client, _ = institutional_client

        client.patch(reverse('team-detail', args=[team.id]),
                     {"competence_ids": [str(competence.id)]}, format='json')

        assert not AffectationCompetence.objects.exists()

    def test_rejouer_la_meme_modification_ne_duplique_pas(self, institutional_client, team, competence, crisis):
        client, _ = institutional_client
        corps = {"competence_ids": [str(competence.id)], "assigned_crisis_ids": [str(crisis.id)]}

        client.patch(reverse('team-detail', args=[team.id]), corps, format='json')
        client.patch(reverse('team-detail', args=[team.id]), corps, format='json')

        assert AffectationCompetence.objects.filter(crise=crisis, competence=competence, equipe=team).count() == 1

    def test_retirer_la_competence_ne_supprime_pas_l_affectation(self, institutional_client, team, competence, crisis):
        # Une affectation a pu être posée à la main, ou apprise depuis la cellule de crise : elle
        # ne se reflète pas dans Team.competences et ne doit jamais être perdue par une édition.
        client, _ = institutional_client
        client.patch(reverse('team-detail', args=[team.id]),
                     {"competence_ids": [str(competence.id)], "assigned_crisis_ids": [str(crisis.id)]}, format='json')

        client.patch(reverse('team-detail', args=[team.id]), {"competence_ids": []}, format='json')

        assert AffectationCompetence.objects.filter(crise=crisis, competence=competence, equipe=team).exists()


def _rattacher(team, user):
    """L'équipe et l'acteur doivent partager une institution : assigner une crise n'est permis
    qu'aux équipes de sa propre institution, et l'appartenance se lit sur ContactInstitution,
    pas sur User.institution (voir _appartient_a_institution)."""
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "MAIRIE"})
    institution, _ = Institution.objects.get_or_create(nom="Mairie affectation test", defaults={"type": itype})
    user.institution = institution
    user.save(update_fields=['institution'])
    ContactInstitution.objects.get_or_create(
        institution=institution, utilisateur=user, defaults={"fonction": "Référent", "actif": True},
    )
    team.institution = institution
    team.save(update_fields=['institution'])


@pytest.mark.django_db
class TestAffectationsAuRattachementCrise:
    """Le wizard de démarrage de crise affecte souvent une équipe qui EXISTE DÉJÀ, avec ses
    spécialités renseignées de longue date. Rattacher cette équipe à la nouvelle crise ne créait
    aucune AffectationCompetence, et le moteur de suggestion
    (meilleure_equipe_pour_competence, qui ne lit QUE ces affectations) ne la voyait pas :
    l'équipe restait muette sur la crise, alors qu'une équipe créée au même moment fonctionnait
    (signalé par Nicolas Larvor le 26/10/2026)."""

    def test_assigner_crise_cree_les_affectations_des_specialites(self, institutional_client, team, competence, crisis):
        client, user = institutional_client
        _rattacher(team, user)
        team.competences.add(competence)

        response = client.post(
            reverse('team-assigner-crise', args=[team.id]),
            {"crise_id": str(crisis.id)},
            format='json',
        )

        assert response.status_code == status.HTTP_200_OK
        assert AffectationCompetence.objects.filter(
            crise=crisis, competence=competence, equipe=team, active=True,
        ).count() == 1

    def test_assigner_crise_est_idempotent(self, institutional_client, team, competence, crisis):
        client, user = institutional_client
        _rattacher(team, user)
        team.competences.add(competence)

        client.post(reverse('team-assigner-crise', args=[team.id]), {"crise_id": str(crisis.id)}, format='json')
        client.post(reverse('team-assigner-crise', args=[team.id]), {"crise_id": str(crisis.id)}, format='json')

        assert AffectationCompetence.objects.filter(crise=crisis, competence=competence, equipe=team).count() == 1

    def test_equipe_sans_specialite_ne_cree_rien(self, institutional_client, team, crisis):
        client, user = institutional_client
        _rattacher(team, user)

        client.post(reverse('team-assigner-crise', args=[team.id]), {"crise_id": str(crisis.id)}, format='json')

        assert not AffectationCompetence.objects.exists()
