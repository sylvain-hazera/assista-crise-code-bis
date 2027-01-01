"""Un centre qui se remplit prévient ceux qui le tiennent (31/12/2026)."""
import pytest
from django.contrib.gis.geos import Point
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import (
    ContactInstitution, Crisis, Institution, InstitutionType, Notification, PointOperationnel, PointType, RegistrePresence, Team,
)
from core.pilotage_centres import suivre_occupation
from core.tests.outils_droits import impliquer


@pytest.fixture
def scene(db, create_user):
    t, _ = InstitutionType.objects.get_or_create(code="mairie", defaults={"libelle": "Mairie"})
    mairie = Institution.objects.create(nom="Mairie de Voreppe", type=t, actif=True)
    crise = Crisis.objects.create(name="Crue", type="INONDATION", location=Point(5.6, 45.3, srid=4326))
    hebergement, _ = PointType.objects.get_or_create(code="HEBERGEMENT", defaults={"libelle": "Centre d'accueil"})
    gens = {}
    for nom in ("maire", "responsable"):
        gens[nom] = create_user(username=f"{nom}-occ@test.fr", email=f"{nom}-occ@test.fr", type="AUT_LOCALE")
    gens["maire"].institution = mairie
    gens["maire"].save()
    ContactInstitution.objects.create(institution=mairie, utilisateur=gens["maire"], actif=True)
    impliquer(mairie, crise, gens["maire"])
    gymnase = PointOperationnel.objects.create(nom="Gymnase", type=hebergement, crise=crise, capacite_accueil=10,
                                               equipe=Team.objects.create(name="Gymnase", institution=mairie),
                                               responsable=gens["responsable"], actif=True)
    client = APIClient()
    client.force_authenticate(user=gens["maire"])
    Notification.objects.all().delete()
    return {"crise": crise, "gymnase": gymnase, "client": client, **gens}


def _arrivee(scene, nombre):
    r = scene["client"].post(reverse("registrepresence-list"), {
        "point": str(scene["gymnase"].id), "type_personne": "EVACUE", "nombre": nombre, "nom": "Famille Durand"}, format="json")
    assert r.status_code == 201, r.data
    return r.data["id"]


def _titres(personne):
    return [n.titre for n in Notification.objects.filter(utilisateur=personne).order_by("date_creation")]


@pytest.mark.django_db
class TestOccupation:
    def test_une_annonce_par_franchissement_et_jamais_de_refus(self, scene):
        _arrivee(scene, 5)
        _arrivee(scene, 4)
        _arrivee(scene, 3)      # 12 pour 10
        _arrivee(scene, 3)
        attendus = ["Premières arrivées à Gymnase", "Centre bientôt plein : Gymnase", "Centre plein : Gymnase"]
        assert _titres(scene["maire"]) == attendus and _titres(scene["responsable"]) == attendus
        assert not any("Durand" in n.message for n in Notification.objects.all())

    def test_il_faut_redescendre_nettement_pour_etre_reannonce(self, scene):
        groupe, une, deux = _arrivee(scene, 7), _arrivee(scene, 1), _arrivee(scene, 2)
        sortie = lambda ident: scene["client"].post(reverse("registrepresence-sortie", args=[ident]))
        Notification.objects.all().delete()
        sortie(une)                             # 9 : pas nettement
        _arrivee(scene, 1)
        assert _titres(scene["maire"]) == []
        sortie(groupe)                          # 3 : remis à zéro
        scene["gymnase"].refresh_from_db()
        assert scene["gymnase"].seuil_annonce == ""
        _arrivee(scene, 7)
        assert _titres(scene["maire"]) == ["Centre plein : Gymnase"]

    def test_deux_passages_sur_la_meme_occupation_n_annoncent_qu_une_fois(self, scene):
        RegistrePresence.objects.create(point=scene["gymnase"], type_personne="EVACUE", nombre=10)
        a, b = (PointOperationnel.objects.get(pk=scene["gymnase"].pk) for _ in range(2))
        assert (suivre_occupation(a), suivre_occupation(b)) == ("PLEIN", "")

    def test_une_panne_de_notification_laisse_passer_l_arrivee(self, scene, monkeypatch):
        def panne(*a, **k):
            raise RuntimeError("panne")
        monkeypatch.setattr("core.pilotage_centres._prevenir_du_centre", panne)
        _arrivee(scene, 12)
        assert RegistrePresence.objects.count() == 1

    def test_un_centre_prevu_qui_accueille_compte_et_propose_l_ouverture(self, scene):
        liste = lambda: scene["client"].get(reverse("pilotage-centres"), {"crise": str(scene["crise"].id)}).data
        assert (liste()["alertes"], liste()["centres"][0]["ouverture_a_proposer"]) == (0, False)
        _arrivee(scene, 9)
        assert (liste()["alertes"], liste()["centres"][0]["ouverture_a_proposer"]) == (1, True)
        scene["client"].post(reverse("pilotage-centre-etat", args=[scene["gymnase"].id]), {"geste": "ouvrir"}, format="json")
        assert (liste()["alertes"], liste()["centres"][0]["ouverture_a_proposer"]) == (1, False)

    def test_une_admission_du_secretariat_compte_aussi(self, scene):
        r = scene["client"].post("/api/declarations-securite/", {
            "centre_accueil": str(scene["gymnase"].id), "type_declarant": "GROUPE", "nom_referent": "Durand",
            "prenom_referent": "Paul", "contact_non_communique": True, "nombre_adultes": 10, "nombre_enfants": 0,
            "situation": "EN_CENTRE"}, format="json")
        assert r.status_code == 201, r.data
        assert "Centre plein : Gymnase" in _titres(scene["responsable"])

    def test_centre_tenu_par_une_association_la_mairie_de_la_crise_est_prevenue(self, scene):
        t, _ = InstitutionType.objects.get_or_create(code="AASC", defaults={"libelle": "Association agréée"})
        asso = Institution.objects.create(nom="Secours", type=t, actif=True)
        scene["gymnase"].equipe.institution = asso
        scene["gymnase"].equipe.save()
        RegistrePresence.objects.create(point=scene["gymnase"], type_personne="EVACUE", nombre=10)
        suivre_occupation(scene["gymnase"])
        assert _titres(scene["maire"]) == ["Centre plein : Gymnase"]
