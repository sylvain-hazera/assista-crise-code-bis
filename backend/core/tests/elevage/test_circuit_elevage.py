"""Animaux d'élevage (12/12/2026, core/elevage.py) : tout le circuit d'un troupeau, du champ au
retour — déclaration, ordre, réponse, demande routée, transferts fractionnés, écarts, accueil,
mélange sanitaire, divagants, visibilité, chiffrement."""
from unittest import mock

import pytest
from django.contrib.gis.geos import Point, Polygon
from django.db import connection
from rest_framework.test import APIClient

from core import elevage
from core.models import (
    AccueilAnimaux, AuditLog, Besoin, BesoinCompetence, Competence, AffectationCompetence, Crisis,
    Dossier, Institution, InstitutionType, LotAnimaux, LotOrdreAnimaux, Request, RequestType,
    RequestTypeBesoin, SignalementAnimaux, Team, TransfertAnimaux,
)

A, B = "29026", "29027"
CHAMP_A = (-3.98, 48.19)
CHAMP_B = (-3.90, 48.25)


def _commune(point):
    return A if point.x < -3.95 else B


@pytest.fixture(autouse=True)
def geo():
    secteur = {"epci_code": "242900000", "departement_code": "29", "region_code": "53"}
    with mock.patch("core.geo_lookup.commune_code_from_point", side_effect=_commune), \
            mock.patch("core.geo_lookup.commune_secteur_codes", return_value=secteur):
        yield


def _type(code):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})
    return t


@pytest.fixture
def crise(db):
    return Crisis.objects.create(name="Crue de l'Aulne", type="INONDATION", location="POINT (-3.98 48.19)",
                                 zone_communes=[A, B])


@pytest.fixture
def mairie_a(db):
    return Institution.objects.create(nom="Mairie A", type=_type("MAIRIE"), commune_code=A)


@pytest.fixture
def evac(db, crise):
    """La famille EVAC avec sa cascade, et une équipe chevaux sur la crise."""
    RequestType.objects.filter(code="EVAC").update(code=None)
    t = RequestType.objects.create(type="Évacuation test", code="EVAC")
    besoin = Besoin.objects.create(nom="Évacuation besoin élevage")
    RequestTypeBesoin.objects.create(request_type=t, besoin=besoin)
    animaux = Competence.objects.create(nom="Évacuation d'animaux élevage")
    equides = Competence.objects.create(nom="Évacuation d'équidés élevage")
    BesoinCompetence.objects.create(besoin=besoin, competence=animaux, beneficiaire="ANIMAUX")
    BesoinCompetence.objects.create(besoin=besoin, competence=equides, beneficiaire="ANIMAUX",
                                    categorie_animaux="EQUIDES")
    equipe = Team.objects.create(name="Cavaliers", description="", color="#000000")
    AffectationCompetence.objects.create(crise=crise, competence=equides, equipe=equipe, active=True)
    return {"type": t, "equipe": equipe, "competence": equides}


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def detenteur(create_user):
    return create_user(username="eleveur@elevage.fr", email="eleveur@elevage.fr", type="UTIL_SIMPLE",
                       first_name="Jeanne", last_name="Éleveuse")


@pytest.fixture
def maire(create_user, mairie_a):
    u = create_user(username="maire@elevage.fr", email="maire@elevage.fr", type="AUT_LOCALE")
    u.institution = mairie_a
    u.save()
    return u


def _lot(**kw):
    donnees = dict(espece="EQUIDES", nombre_tetes=6, location=Point(*CHAMP_A, srid=4326), commune_code=A,
                   detenteur_nom="Jeanne", detenteur_telephone="0611223344")
    donnees.update(kw)
    return LotAnimaux.objects.create(**donnees)


@pytest.mark.django_db
class TestDeclaration:

    def test_le_detenteur_declare_son_troupeau(self, detenteur):
        r = _client(detenteur).post("/api/animaux/lots/", {
            "espece": "OVINS", "nombre_tetes": 40, "latitude": CHAMP_A[1], "longitude": CHAMP_A[0],
            "autonomie": "AIDE_PARTIELLE", "detenteur_telephone": "0611223344",
        }, format="json")
        assert r.status_code == 201, r.data
        lot = LotAnimaux.objects.get()
        assert (lot.detenteur, lot.declare_par, lot.commune_code) == (detenteur, "DETENTEUR", A)
        assert lot.detenteur_nom == "Jeanne Éleveuse"
        assert lot.categorie_animaux == "BETAIL"
        assert r.data["besoins"]["eau_litres_jour"] == 320  # 40 brebis x 8 L
        assert lot.autonomie == "AIDE_PARTIELLE" and r.data["autonomie"] == "AIDE_PARTIELLE"
        r = _client(detenteur).patch(f"/api/animaux/lots/{lot.id}/", {"autonomie": "AIDE_TOTALE"}, format="json")
        lot.refresh_from_db()
        assert lot.autonomie == "AIDE_TOTALE"
        assert AuditLog.objects.filter(objet_type="LotAnimaux", action__code="CREATION").exists()

    def test_la_mairie_declare_pour_un_eleveur_sans_compte(self, maire):
        r = _client(maire).post("/api/animaux/lots/", {
            "espece": "BOVINS", "nombre_tetes": 30, "latitude": CHAMP_A[1], "longitude": CHAMP_A[0],
            "pour_autrui": True, "detenteur_nom": "M. Le Gall", "detenteur_telephone": "0298000000",
        }, format="json")
        assert r.status_code == 201, r.data
        lot = LotAnimaux.objects.get()
        assert (lot.detenteur, lot.declare_par, lot.institution.nom) == (None, "MAIRIE", "Mairie A")

    def test_un_citoyen_ne_peut_pas_se_dire_mairie(self, detenteur):
        _client(detenteur).post("/api/animaux/lots/", {
            "espece": "BOVINS", "nombre_tetes": 3, "latitude": CHAMP_A[1], "longitude": CHAMP_A[0],
            "pour_autrui": True, "declare_par": "MAIRIE"}, format="json")
        assert LotAnimaux.objects.get().declare_par == "DETENTEUR"

    def test_coordonnees_chiffrees_en_base(self, detenteur):
        lot = _lot(detenteur_telephone="0611223344", identifiants="SIRE 250001")
        with connection.cursor() as cur:
            cur.execute("SELECT detenteur_telephone, identifiants FROM core_lotanimaux WHERE id = %s", [lot.id])
            tel, ident = cur.fetchone()
        assert "0611223344" not in tel and "250001" not in ident

    def test_un_citoyen_ne_voit_que_ses_lots(self, detenteur, create_user):
        _lot(detenteur=detenteur)
        _lot()
        assert len(_client(detenteur).get("/api/animaux/lots/").data) == 1
        autre = create_user(username="autre@elevage.fr", email="autre@elevage.fr", type="UTIL_SIMPLE")
        assert _client(autre).get("/api/animaux/lots/").data == []


@pytest.mark.django_db
class TestVisibilite:

    def test_la_mairie_voit_ses_lots_pas_ceux_de_la_voisine(self, maire):
        _lot(nom="chez moi")
        _lot(nom="chez la voisine", location=Point(*CHAMP_B, srid=4326), commune_code=B)
        assert [l["nom"] for l in _client(maire).get("/api/animaux/lots/").data] == ["chez moi"]

    def test_la_mairie_ne_modifie_pas_le_lot_de_la_voisine(self, maire):
        lot = _lot(location=Point(*CHAMP_B, srid=4326), commune_code=B)
        r = _client(maire).post(f"/api/animaux/lots/{lot.id}/pertes/", {"tetes_mortes": 1}, format="json")
        assert r.status_code == 404


@pytest.mark.django_db
class TestCircuitComplet:

    def test_du_champ_au_retour(self, crise, maire, detenteur, evac):
        lot = _lot(detenteur=detenteur, autonomie="AIDE_PARTIELLE")
        _lot(nom="ailleurs", location=Point(10, 10, srid=4326), commune_code="99999")
        mairie = _client(maire)

        # 1. L'ordre vise les lots des communes de la crise, et prévient le détenteur.
        with mock.patch("core.notifications_application.notifier", return_value=object()) as notif:
            r = mairie.post("/api/animaux/ordres/", {"crise": str(crise.id), "niveau": "EVACUER",
                                                     "message": "Montée des eaux cette nuit."}, format="json")
        assert r.status_code == 201, r.data
        assert r.data["bilan"]["lots"] == 1
        notif.assert_called_once()
        lot.refresh_from_db()
        assert (lot.etat, lot.crise) == ("A_EVACUER", crise)

        # 2. Le détenteur répond « besoin d'aide » : une demande EVAC rattachée au lot, routée
        #    vers l'équipe chevaux.
        ligne = LotOrdreAnimaux.objects.get()
        r = _client(detenteur).post("/api/animaux/reponse-ordre/", {"ligne": str(ligne.id), "reponse": "BESOIN_AIDE"},
                                    format="json")
        assert r.status_code == 200, r.data
        demande = Request.objects.get(lot_animaux=lot)
        assert (demande.beneficiaire, demande.categorie_animaux, demande.request_type) == ("ANIMAUX", "EQUIDES", evac["type"])
        assert Dossier.objects.get(demande=demande).equipe == evac["equipe"]

        # 3. Un champ validé par la mairie ; deux voyages (4 puis 2).
        r = mairie.post("/api/animaux/accueils/", {"nom": "Pré communal", "latitude": 48.2, "longitude": -3.99,
                                                   "type_accueil": "PRE", "surface_ha": 5}, format="json")
        assert r.status_code == 201 and r.data["valide"], r.data
        accueil = r.data["id"]
        r = mairie.post("/api/animaux/transferts/", {"lot": str(lot.id), "tetes_prevues": 4, "accueil": accueil,
                                                     "equipe": str(evac["equipe"].id)}, format="json")
        assert r.status_code == 201, r.data
        t1 = r.data["id"]
        mairie.post(f"/api/animaux/transferts/{t1}/avancer/", {"statut": "CHARGE", "personne": "Jeanne"}, format="json")
        e = elevage.effectifs(lot)
        assert (e["sur_place"], e["en_route"]) == (2, 4)
        lot.refresh_from_db()
        assert lot.etat == "EN_COURS"
        r = mairie.post(f"/api/animaux/transferts/{t1}/avancer/", {"statut": "ARRIVE", "tetes": 3, "personne": "Paul"},
                        format="json")
        assert r.data["ecart"] == 1  # un cheval manque à l'arrivée : ça se voit
        r = mairie.post("/api/animaux/transferts/", {"lot": str(lot.id), "tetes_prevues": 2, "accueil": accueil},
                        format="json")
        mairie.post(f"/api/animaux/transferts/{r.data['id']}/avancer/", {"statut": "ARRIVE"}, format="json")
        lot.refresh_from_db()
        assert lot.etat == "EVACUE"
        assert elevage.effectifs(lot)["accueillis"] == 5
        occ = elevage.occupation(AccueilAnimaux.objects.get())
        # 5 ha = 10 chevaux ; 5 arrivés occupent 2,5 ha : il reste 5 chevaux, ou 25 brebis.
        assert occ["surface_libre_ha"] == 2.5
        assert occ["places_libres"]["EQUIDES"] == 5 and occ["places_libres"]["OVINS"] == 25

        # 4. Le retour.
        r = mairie.post("/api/animaux/transferts/", {"lot": str(lot.id), "tetes_prevues": 5, "accueil": accueil,
                                                     "sens": "RETOUR"}, format="json")
        mairie.post(f"/api/animaux/transferts/{r.data['id']}/avancer/", {"statut": "ARRIVE"}, format="json")
        lot.refresh_from_db()
        e = elevage.effectifs(lot)
        assert (lot.etat, e["sur_place"], e["accueillis"], e["revenus"]) == ("RETOURNE", 5, 0, 5)

        # 5. Le point de situation compte par espèce.
        s = mairie.get(f"/api/animaux/synthese/?crise={crise.id}").data
        equides = next(l for l in s["par_espece"] if l["espece"] == "EQUIDES")
        assert (equides["revenus"], equides["tetes"]) == (5, 6)
        assert s["tetes_transportees"] == 11

    def test_un_transfert_charge_ne_s_annule_pas(self, crise):
        lot = _lot()
        t = TransfertAnimaux.objects.create(lot=lot, tetes_prevues=2)
        elevage.avancer_transfert(t, "CHARGE")
        with pytest.raises(elevage.TransfertRefuse):
            elevage.avancer_transfert(t, "ANNULE")
        with pytest.raises(elevage.TransfertRefuse):
            elevage.avancer_transfert(t, "PREVU")

    def test_pas_de_transfert_vers_un_accueil_non_valide(self, maire, detenteur):
        lot = _lot(detenteur=detenteur)
        r = _client(detenteur).post("/api/animaux/accueils/", {"nom": "Mon pré", "latitude": 48.2, "longitude": -3.99,
                                                               "surface_ha": 2}, format="json")
        assert r.status_code == 201 and not r.data["valide"]
        r = _client(maire).post("/api/animaux/transferts/", {"lot": str(lot.id), "tetes_prevues": 2,
                                                             "accueil": r.data["id"]}, format="json")
        assert r.status_code == 400

    def test_non_evacuable_mis_a_l_abri(self, crise, maire):
        lot = _lot(espece="VOLAILLES", nombre_tetes=8000, autonomie="NON_EVACUABLE")
        with mock.patch("core.notifications_application.notifier", return_value=None):
            elevage.emettre_ordre(crise, "EVACUER", lots=[lot.id])
        lot.refresh_from_db()
        assert lot.etat == "MIS_A_L_ABRI"

    def test_sans_moyen_de_prevenir_la_mairie_doit_appeler(self, crise, maire):
        _lot(detenteur_email="")
        with mock.patch("core.notifications_application.notifier", return_value=None):
            r = _client(maire).post("/api/animaux/ordres/", {"crise": str(crise.id), "niveau": "PREPARER"}, format="json")
        assert r.data["bilan"]["a_appeler"] == 1
        assert r.data["lignes"][0]["detenteur_telephone"] == "0611223344"


@pytest.mark.django_db
class TestRavitaillementEtSanitaire:

    def test_demande_d_eau_et_de_nourriture_preremplie(self, crise, detenteur):
        RequestType.objects.filter(code="NOUR").update(code=None)
        RequestType.objects.create(type="Nourriture test", code="NOUR")
        lot = _lot(detenteur=detenteur, espece="BOVINS", nombre_tetes=10, crise=crise)
        r = _client(detenteur).post(f"/api/animaux/lots/{lot.id}/ravitaillement/", {}, format="json")
        assert r.status_code == 201, r.data
        d = Request.objects.get(lot_animaux=lot)
        assert "800 L" in d.description and "150 kg" in d.description
        assert d.crisis == crise and d.categorie_animaux == "BETAIL"

    def test_alerte_de_melange_de_deux_elevages(self):
        accueil = AccueilAnimaux.objects.create(nom="Foirail", location=Point(*CHAMP_A, srid=4326),
                                                type_accueil="STABULATION", capacites={"BOVINS": 50}, valide_le="2026-12-12T10:00Z")
        for _ in range(2):
            t = TransfertAnimaux.objects.create(lot=_lot(espece="BOVINS", nombre_tetes=5), tetes_prevues=5,
                                                accueil=accueil)
            elevage.avancer_transfert(t, "ARRIVE")
        assert elevage.occupation(accueil)["melanges"] == ["BOVINS"]


@pytest.mark.django_db
class TestDivagants:

    def test_des_chevaux_echappes_rapproches_du_lot_voisin(self, maire, create_user, crise):
        lot = _lot(tetes_perdues=2)
        _lot(espece="BOVINS")
        intervenant = create_user(username="terrain@elevage.fr", email="terrain@elevage.fr", type="UTIL_SIMPLE")
        r = _client(intervenant).post("/api/animaux/signalements/", {
            "type_signalement": "DIVAGANT", "espece": "EQUIDES", "nombre": 2, "crise": str(crise.id),
            "latitude": 48.195, "longitude": -3.985}, format="multipart")
        assert r.status_code == 201, r.data
        s = SignalementAnimaux.objects.get()
        candidats = _client(maire).get(f"/api/animaux/signalements/{s.id}/candidats/").data
        assert [c["id"] for c in candidats] == [str(lot.id)]
        r = _client(maire).post(f"/api/animaux/signalements/{s.id}/traiter/", {"lot": str(lot.id)}, format="json")
        assert r.data["statut"] == "RAPPROCHE"

    def test_un_citoyen_ne_traite_pas(self, detenteur):
        s = SignalementAnimaux.objects.create(type_signalement="MORT", espece="OVINS", nombre=3,
                                              location=Point(*CHAMP_A, srid=4326), signale_par=detenteur)
        assert _client(detenteur).post(f"/api/animaux/signalements/{s.id}/traiter/", {"clore": True},
                                       format="json").status_code == 403


@pytest.mark.django_db
def test_reference_pour_les_formulaires(detenteur):
    r = _client(detenteur).get("/api/animaux/lots/reference/")
    assert {e["code"] for e in r.data["especes"]} >= {"EQUIDES", "BOVINS", "OVINS", "APICULTURE"}
