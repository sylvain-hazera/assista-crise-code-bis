"""Un chien ou un chat resté chez son propriétaire : déclaration, consignes d'accès, prise en
charge, restitution (31/12/2026)."""
import pytest

from core import elevage, suivi_elevage
from core.models import Dossier, LotAnimaux, Notification, Request, SuiviAnimaux, Team
from core.tests.elevage.test_ordres_et_transferts_2212 import _client, crise, eleveur, geo, maire  # noqa: F401
from core.tests.elevage.test_suivi_elevage import SUIVIS, _decider, _titres, decor, pilote  # noqa: F401

SECRET = "Digicode 4512, clé chez la voisine"


def _declarer(personne, **plus):
    r = _client(personne).post("/api/animaux/lots/", {
        "espece": "COMPAGNIE", "nombre_tetes": 1, "nom": "Filou", "latitude": 48.19, "longitude": -3.98, "au_domicile": True,
        "adresse": "3 rue du Port", "consignes_acces": SECRET, "seul_depuis": "2026-12-31T08:00:00Z", **plus}, format="json")
    assert r.status_code == 201, r.data
    return LotAnimaux.objects.get(pk=r.data["id"])


def _equipier(create_user, maire):  # noqa: F811
    chef = create_user(username="eq@o.fr", email="eq@o.fr", type="INTERVENANT")
    return chef, Team.objects.create(name="Animaux", institution=maire.institution, leader=chef)


def test_du_signalement_au_retour_chez_son_maitre(crise, maire, eleveur, pilote, create_user):  # noqa: F811
    lot = _declarer(eleveur)
    suivi = SuiviAnimaux.objects.get()
    assert lot.categorie_animaux == "COMPAGNIE" and "Animal resté seul au domicile" in _titres(maire)
    assert suivi.dossier.titre == "Animal au domicile : Filou (1)"
    assert "3 rue du Port" in suivi.dossier.description and "4512" not in suivi.dossier.description
    r = _decider(pilote, suivi, "EVACUER")
    assert r.status_code == 200, r.data
    assert r.data["prochain_geste"]["libelle"] == "Aller chercher l'animal au domicile"
    suivi.refresh_from_db()
    assert suivi.famille == "EVAC" and suivi.dossier.statut == "EN_ATTENTE_AFFECTATION"
    assert not lot.lignes_ordres.exists() and "On va chercher votre animal" in _titres(eleveur)
    chef, equipe = _equipier(create_user, maire)
    Dossier.objects.update(equipe=equipe, statut="AFFECTE")
    assert _client(chef).get(f"/api/dossiers/{suivi.dossier_id}/").data["consignes_acces"] == SECRET
    assert _client(chef).post(f"/api/dossiers/{suivi.dossier_id}/terminer-terrain/", {}, format="json").status_code in (200, 404)
    Dossier.objects.update(statut="RESOLU")
    assert _client(chef).get(f"/api/dossiers/{suivi.dossier_id}/").data.get("consignes_acces") is None
    assert suivi_elevage.prochain_geste(SuiviAnimaux.objects.get())["code"] == "CLORE"
    assert pilote.post(f"{SUIVIS}{suivi.id}/clore/", {}, format="json").status_code == 200
    lot.refresh_from_db()
    assert (lot.actif, lot.consignes_acces, Request.objects.get().consignes_acces) == (False, "", "")


def test_les_consignes_d_acces_ne_sortent_nulle_part_ailleurs(crise, maire, eleveur, pilote):  # noqa: F811
    lot = _declarer(eleveur)
    dossier = Dossier.objects.get()
    assert _client(eleveur).get("/api/animaux/lots/").data[0]["consignes_acces"] == SECRET
    for url in ("/api/animaux/lots/", SUIVIS, "/api/dossiers/", "/api/demandes/", f"/api/demandes/{dossier.demande_id}/"):
        r = pilote.get(url)
        assert r.status_code == 200 and "4512" not in r.content.decode(), url
    assert pilote.get("/api/animaux/lots/").data[0]["a_consignes_acces"] is True
    assert pilote.get(f"/api/dossiers/{dossier.id}/").data["consignes_acces"] == SECRET
    liste = pilote.get("/api/dossiers/").data
    liste = liste["results"] if isinstance(liste, dict) else liste
    assert [d["a_consignes_acces"] for d in liste] == [True]
    assert not any("4512" in (n.message or "") for n in Notification.objects.all())
    r = _client(eleveur).patch(f"/api/animaux/lots/{lot.id}/", {"consignes_acces": "Portail ouvert"}, format="json")
    assert r.status_code == 200, r.data
    assert Request.objects.get().consignes_acces == "Portail ouvert"


def test_recupere_par_son_proprietaire(crise, maire, eleveur):  # noqa: F811
    lot = _declarer(eleveur)
    assert _client(eleveur).post(f"/api/animaux/lots/{lot.id}/recupere/", {}, format="json").status_code == 200
    lot.refresh_from_db()
    assert not lot.actif and Dossier.objects.get().statut == "CLOTURE"
    assert "Animal récupéré par son propriétaire" in _titres(maire)
    troupeau = _client(eleveur).post("/api/animaux/lots/", {"espece": "OVINS", "nombre_tetes": 3, "latitude": 48.19,
                                                            "longitude": -3.98}, format="json").data["id"]
    assert _client(eleveur).post(f"/api/animaux/lots/{troupeau}/recupere/", {}, format="json").status_code == 400


def test_sans_crise_la_mairie_est_prevenue_quand_meme(maire, eleveur, geo, decor):  # noqa: F811
    _declarer(eleveur)
    demande = Request.objects.get()
    assert demande.crisis is None and demande.consignes_acces == SECRET and demande.categorie_animaux == "COMPAGNIE"
    assert "Animal resté seul au domicile" in _titres(maire)


def test_un_ordre_aux_eleveurs_ne_vise_pas_un_chat_seul(crise, maire, eleveur):  # noqa: F811
    lot = _declarer(eleveur)
    assert lot not in elevage.lots_vises("PROD", communes=[lot.commune_code])
    assert elevage.besoins(lot) == {"tetes": 1, "eau_litres_jour": 1, "nourriture_kg_jour": 1, "estime": True}


def test_une_demande_ordinaire_porte_aussi_des_consignes(crise, maire, eleveur, pilote):  # noqa: F811
    from core.models import RequestType
    import json
    r = _client(eleveur).post("/api/demandes/", {
        "title": "Aide", "first_name_request": "A", "last_name_request": "B", "phone_request": "0600000000", "crisis": str(crise.id),
        "email_request": "a@b.fr", "location": json.dumps({"type": "Point", "coordinates": [-3.98, 48.19]}), "commune_code": "29027",
        "request_type": str(RequestType.objects.get(code="AUTRE").id), "consignes_acces": SECRET}, format="json")
    assert r.status_code == 201, r.data
    assert Request.objects.get().consignes_acces == SECRET
    assert "4512" not in pilote.get("/api/demandes/").content.decode()
