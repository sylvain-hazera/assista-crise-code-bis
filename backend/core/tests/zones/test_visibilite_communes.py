"""Visibilité entre collectivités d'une même crise (décision du 12/12/2026, voir
core/visibilite_communes.py) : le détail chez soi, la synthèse chez les voisines, l'ouverture
par le maire, la vue de toute la crise aux services de l'État."""
import pytest
from django.test import RequestFactory
from rest_framework.test import APIClient

from core.models import (
    AuditLog, Crisis, ImplicationInstitution, Institution, InstitutionType, Request as Demande,
    RequestType, StatutImplication, TypeImplication,
)
from core.zone_scoping import filter_queryset_to_viewer_zone, viewer_perimetre

A, B, C = "29026", "29027", "29028"


def _type(code):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})
    return t


@pytest.fixture
def crise(db):
    return Crisis.objects.create(name="Crue de l'Aulne", type="INONDATION", location="POINT (-3.98 48.19)",
                                 zone_communes=[A, B, C])


@pytest.fixture
def mairie_a(db):
    return Institution.objects.create(nom="Mairie A", type=_type("MAIRIE"), commune_code=A)


@pytest.fixture
def mairie_b(db):
    return Institution.objects.create(nom="Mairie B", type=_type("MAIRIE"), commune_code=B)


def _acteur(crise, institution, communes=None, renfort=False):
    return ImplicationInstitution.objects.create(
        crise=crise, institution=institution, type_implication=TypeImplication.ACTEUR,
        statut=StatutImplication.VALIDEE, actif=True, communes=communes or [], renfort=renfort)


def _compte(create_user, institution, nom, type_compte="AUT_LOCALE"):
    user = create_user(username=nom, email=nom, type=type_compte)
    user.institution = institution
    user.save()
    return user


def _requete(user):
    r = RequestFactory().get("/")
    r.user = user
    return r


def _demande(titre, commune):
    rtype, _ = RequestType.objects.get_or_create(type="Besoin visibilite", defaults={"description": ""})
    return Demande.objects.create(title=titre, commune_code=commune, request_type=rtype)


@pytest.mark.django_db
class TestDetailChezSoi:

    def test_une_mairie_acteur_ne_voit_plus_ses_voisines(self, create_user, crise, mairie_a):
        _acteur(crise, mairie_a)
        user = _compte(create_user, mairie_a, "maire-a@visi.fr")
        assert viewer_perimetre(_requete(user)) == [("commune", A)]
        _demande("Chez moi", A)
        _demande("Chez la voisine", B)
        assert [d.title for d in filter_queryset_to_viewer_zone(_requete(user), Demande.objects.all())] == ["Chez moi"]

    def test_le_maire_voisin_ouvre_son_detail(self, create_user, crise, mairie_a, mairie_b):
        _acteur(crise, mairie_a)
        crise.communes_detail_ouvert = [B]
        crise.save()
        user = _compte(create_user, mairie_a, "maire-a2@visi.fr")
        assert set(viewer_perimetre(_requete(user))) == {("commune", A), ("commune", B)}

    def test_l_ouverture_vaut_aussi_pour_une_mairie_touchee_sans_declaration(
            self, create_user, crise, mairie_a):
        crise.communes_detail_ouvert = [C]
        crise.save()
        user = _compte(create_user, mairie_a, "maire-a3@visi.fr")
        assert set(viewer_perimetre(_requete(user))) == {("commune", A), ("commune", C)}

    def test_une_crise_close_ne_montre_plus_rien(self, create_user, crise, mairie_a):
        from django.utils import timezone
        crise.communes_detail_ouvert = [B]
        crise.end_date = timezone.now()
        crise.save()
        user = _compte(create_user, mairie_a, "maire-a4@visi.fr")
        assert viewer_perimetre(_requete(user)) == [("commune", A)]

    def test_le_renfort_accepte_en_bloc_garde_toute_la_crise(self, create_user, crise, mairie_a):
        _acteur(crise, mairie_a, renfort=True)
        user = _compte(create_user, mairie_a, "maire-a5@visi.fr")
        assert {("commune", A), ("commune", B), ("commune", C)} <= set(viewer_perimetre(_requete(user)))

    def test_le_sdis_garde_la_vue_de_toute_la_crise(self, create_user, crise):
        sdis = Institution.objects.create(nom="SDIS 29", type=_type("sdis"), departement_code="29")
        _acteur(crise, sdis)
        user = _compte(create_user, sdis, "sdis@visi.fr", "SECOURS")
        assert {("commune", A), ("commune", B), ("commune", C)} <= set(viewer_perimetre(_requete(user)))


@pytest.mark.django_db
class TestSyntheseEtOuverture:

    def test_la_synthese_donne_des_chiffres_sans_fiche(self, create_user, crise, mairie_a):
        _acteur(crise, mairie_a)
        d = _demande("Chez la voisine", B)
        d.crisis = crise
        d.save()
        client = APIClient()
        client.force_authenticate(_compte(create_user, mairie_a, "maire-a6@visi.fr"))
        reponse = client.get(f"/api/synthese-communes/?crise={crise.id}")
        assert reponse.status_code == 200
        par_code = {c["code"]: c for c in reponse.data["communes"]}
        assert par_code[B]["demandes"] == 1
        assert par_code[B]["detail_visible"] is False
        assert par_code[A]["detail_visible"] is True
        assert "Chez la voisine" not in str(reponse.data)
        assert reponse.data["mes_communes"] == [A]

    def test_le_maire_n_ouvre_que_chez_lui(self, create_user, crise, mairie_a):
        client = APIClient()
        client.force_authenticate(_compte(create_user, mairie_a, "maire-a7@visi.fr"))
        reponse = client.post("/api/synthese-communes/", {"crise": str(crise.id), "ouvrir": True}, format="json")
        assert reponse.status_code == 200
        crise.refresh_from_db()
        assert crise.communes_detail_ouvert == [A]
        assert AuditLog.objects.filter(objet_type="Crisis", objet_id=crise.id,
                                       action__code="MODIFICATION").exists()
        client.post("/api/synthese-communes/", {"crise": str(crise.id), "ouvrir": False}, format="json")
        crise.refresh_from_db()
        assert crise.communes_detail_ouvert == []

    def test_sans_commune_dans_la_crise_on_n_ouvre_rien(self, create_user, crise):
        ailleurs = Institution.objects.create(nom="Mairie hors crise", type=_type("MAIRIE"), commune_code="35238")
        client = APIClient()
        client.force_authenticate(_compte(create_user, ailleurs, "maire-hors@visi.fr"))
        assert client.post("/api/synthese-communes/", {"crise": str(crise.id), "ouvrir": True},
                           format="json").status_code == 403
