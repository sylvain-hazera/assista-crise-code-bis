"""Le rôle sur une crise et ce qu'il permet (core/role_crise.py, 15/12/2026).

Constat de Sylvain : « une AASC non membre de la crise peut voir le détail de la crise. Elle ne
devrait pas tout voir et pas avoir tous les pouvoirs. » Une association pouvait se nommer
responsable d'une déclaration en attente, puis modifier, clôturer et exporter la crise ; ou se
déclarer « impliquée », validée d'office, puis passer « acteur » sur toute la crise.
"""
import pytest
from django.test import RequestFactory
from django.urls import reverse
from rest_framework.test import APIClient

from core import role_crise
from core.models import (
    Commune, ContactInstitution, Crisis, ImplicationInstitution, Institution, InstitutionType,
    PointOperationnel, Team,
)

A, B = "29027", "29111"


def _type(code, public=False):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})
    if public and not t.est_public:
        t.est_public = True
        t.save(update_fields=["est_public"])
    return t


@pytest.fixture
def crise(db):
    for code in (A, B):
        Commune.objects.update_or_create(code=code, defaults={"nom": f"Commune {code}", "departement_code": "29"})
    return Crisis.objects.create(name="Tempête d'essai", type="TEMPETE", location="POINT (-3.8 48.18)",
                                 zone_communes=[A, B])


def _compte(create_user, institution, email, type_compte):
    user = create_user(username=email, email=email, type=type_compte)
    user.institution = institution
    user.save()
    ContactInstitution.objects.create(institution=institution, utilisateur=user, actif=True)
    client = APIClient()
    client.force_authenticate(user=user)
    return user, client


@pytest.fixture
def mairie(create_user, crise):
    m = Institution.objects.create(nom="Mairie A", type=_type("MAIRIE"), commune_code=A)
    user, client = _compte(create_user, m, "maire@role.fr", "AUT_LOCALE")
    ImplicationInstitution.objects.create(crise=crise, institution=m, type_implication="IMPLIQUE",
                                          utilisateur=user, actif=True)
    return m, user, client


@pytest.fixture
def association(create_user):
    # Siège DANS la zone de la crise : ce n'est pas pour autant une collectivité qui pilote.
    a = Institution.objects.create(nom="Casques d'essai", type=_type("aasc"), commune_code=A)
    user, client = _compte(create_user, a, "asso@role.fr", "SECOURS")
    return a, user, client


def _req(user):
    r = RequestFactory().get("/")
    r.user = user
    return r


@pytest.mark.django_db
class TestRoles:

    def test_mairie_de_la_zone_pilote(self, mairie, crise):
        assert role_crise.role(_req(mairie[1]), crise) == role_crise.GESTIONNAIRE

    def test_association_sans_implication_n_a_aucun_role(self, association, crise):
        assert role_crise.role(_req(association[1]), crise) == role_crise.AUCUN

    def test_responsable_d_une_proposition_en_attente_ou_refusee_n_a_aucun_pouvoir(self, association, crise):
        asso, user, _ = association
        impl = ImplicationInstitution.objects.create(crise=crise, institution=asso, type_implication="ACTEUR",
                                                     utilisateur=user, responsable=user, statut="EN_ATTENTE")
        assert role_crise.role(_req(user), crise) == role_crise.EN_ATTENTE
        impl.statut = "REFUSEE"
        impl.save()
        assert role_crise.role(_req(user), crise) == role_crise.AUCUN

    def test_association_acceptee_est_acteur_pas_gestionnaire(self, association, crise):
        asso, user, _ = association
        ImplicationInstitution.objects.create(crise=crise, institution=asso, type_implication="ACTEUR",
                                              utilisateur=user, statut="VALIDEE", communes=[A])
        assert role_crise.role(_req(user), crise) == role_crise.ACTEUR

    def test_commune_en_renfort_est_acteur(self, create_user, crise):
        voisine = Institution.objects.create(nom="Mairie voisine", type=_type("MAIRIE"), commune_code="29200")
        user, _ = _compte(create_user, voisine, "renfort@role.fr", "AUT_LOCALE")
        ImplicationInstitution.objects.create(crise=crise, institution=voisine, type_implication="ACTEUR",
                                              utilisateur=user, statut="VALIDEE", renfort=True, communes=[A])
        assert role_crise.role(_req(user), crise) == role_crise.ACTEUR


@pytest.mark.django_db
class TestPriseDePouvoirImpossible:

    def test_se_nommer_responsable_ne_donne_ni_modification_ni_cloture_ni_export(self, association, crise):
        asso, user, client = association
        reponse = client.post("/api/implications-crises/", {
            "crise": str(crise.id), "institution": str(asso.id), "type_implication": "ACTEUR",
            "themes": [], "responsable": str(user.id)}, format="json")
        # Sans thème : refusé ; avec, en attente, et sans responsable.
        assert reponse.status_code == 400
        from core.models import Besoin
        besoin = Besoin.objects.create(nom="Hébergement (rôle)")
        reponse = client.post("/api/implications-crises/", {
            "crise": str(crise.id), "institution": str(asso.id), "type_implication": "ACTEUR",
            "themes": [str(besoin.id)], "responsable": str(user.id)}, format="json")
        assert reponse.status_code == 201, reponse.data
        impl = ImplicationInstitution.objects.get(pk=reponse.data["id"])
        assert impl.statut == "EN_ATTENTE" and impl.responsable_id is None

        assert client.patch(f"/api/crises/{crise.id}/", {"name": "Prise"}, format="json").status_code == 403
        assert client.post(f"/api/crises/{crise.id}/cloturer/").status_code == 403
        assert client.get(f"/api/crises/{crise.id}/export/").status_code == 403
        assert client.get(f"/api/crises/{crise.id}/rapport/").status_code == 403

    def test_une_association_ne_se_declare_pas_impliquee(self, association, crise):
        asso, _, client = association
        reponse = client.post("/api/implications-crises/", {
            "crise": str(crise.id), "institution": str(asso.id), "type_implication": "IMPLIQUE"}, format="json")
        assert reponse.status_code == 400
        assert not ImplicationInstitution.objects.filter(institution=asso).exists()

    def test_le_type_d_une_implication_ne_se_change_pas(self, mairie, crise):
        m, user, client = mairie
        impl = ImplicationInstitution.objects.get(institution=m, crise=crise)
        reponse = client.patch(f"/api/implications-crises/{impl.id}/", {"type_implication": "ACTEUR"}, format="json")
        assert reponse.status_code == 400
        impl.refresh_from_db()
        assert impl.type_implication == "IMPLIQUE"

    def test_rattacher_son_equipe_ne_cree_pas_d_implication(self, association, crise):
        asso, user, client = association
        equipe = Team.objects.create(name="Équipe asso", institution=asso)
        reponse = client.post(f"/api/teams/{equipe.id}/assigner-crise/", {"crise_id": str(crise.id)}, format="json")
        assert reponse.status_code == 403
        assert not ImplicationInstitution.objects.filter(institution=asso).exists()
        assert not equipe.assigned_crises.exists()

    def test_sans_implication_ni_zone_ni_territoire_ni_points(self, association, mairie, crise):
        _, _, client = association
        assert client.post(f"/api/crises/{crise.id}/fusionner-zone/",
                           {"wkt": "POLYGON((-3.9 48.1,-3.7 48.1,-3.7 48.3,-3.9 48.1))"},
                           format="json").status_code == 403
        assert client.post(f"/api/crises/{crise.id}/territoire-commune/",
                           {"code": A, "partielle": True}, format="json").status_code == 403
        assert client.post(f"/api/crises/{crise.id}/ajouter-zone/",
                           {"wkt": "POLYGON((-3.9 48.1,-3.7 48.1,-3.7 48.3,-3.9 48.1))"},
                           format="json").status_code == 403
        assert client.get(f"/api/crises/{crise.id}/stocks-comparaison/").status_code == 403

    def test_mes_droits(self, association, mairie, crise):
        assert association[2].get(f"/api/crises/{crise.id}/mes-droits/").data["role"] == "AUCUN"
        assert association[2].get(f"/api/crises/{crise.id}/mes-droits/").data["proposer_aide"] is True
        droits = mairie[2].get(f"/api/crises/{crise.id}/mes-droits/").data
        assert droits["role"] == "GESTIONNAIRE" and droits["cloturer"] is True

    def test_la_liste_des_implications_est_cloisonnee(self, association, mairie, crise):
        _, _, client = association
        assert client.get(f"/api/implications-crises/?crise={crise.id}").data == []
        assert len(mairie[2].get(f"/api/implications-crises/?crise={crise.id}").data) == 1
