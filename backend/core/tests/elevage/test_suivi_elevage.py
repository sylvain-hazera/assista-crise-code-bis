"""Un élevage touché par une crise : une décision, un dossier partagé avec l'éleveur, un suivi
jusqu'à la clôture (31/12/2026, core/suivi_elevage.py)."""
import datetime

import pytest
from django.utils import timezone

from core import elevage, suivi_elevage
from core.models import (
    ContactInstitution, Dossier, DossierHistorique, LotOrdreAnimaux, Notification, Request, RequestType, SuiviAnimaux,
)
from core.tests.elevage.test_ordres_et_transferts_2212 import (  # noqa: F401
    _client, _lot, crise, eleveur, geo, maire,
)

SUIVIS = "/api/animaux/suivis/"


@pytest.fixture(autouse=True)
def decor(db, monkeypatch, maire):  # noqa: F811
    monkeypatch.setattr("core.tasks.prevenir_les_eleveurs_task.apply_async",
                        lambda args=None, **k: elevage.prevenir_les_detenteurs(args[0]))
    for code, nom in (("AUTRE", "Autre"), ("NOUR", "Nourriture"), ("EVAC", "Évacuation"), ("SOIN", "Soins")):
        RequestType.objects.get_or_create(code=code, parent=None, defaults={"type": f"{nom} (suivi)"})
    ContactInstitution.objects.create(institution=maire.institution, utilisateur=maire, actif=True)


@pytest.fixture
def pilote(crise, maire):  # noqa: F811
    from core.models import ImplicationInstitution
    ImplicationInstitution.objects.create(crise=crise, institution=maire.institution, utilisateur=maire,
                                          type_implication="ACTEUR", statut="VALIDEE", responsable=maire)
    return _client(maire)


def _titres(user):
    return [n.titre for n in Notification.objects.filter(utilisateur=user)]


def _decider(pilote, suivi, conduite, **plus):  # noqa: F811
    return pilote.post(f"{SUIVIS}{suivi.id}/decider/", {"conduite": conduite, **plus}, format="json")


def _geste(suivi):
    return suivi_elevage.prochain_geste(SuiviAnimaux.objects.get(pk=suivi.pk))["code"]


def test_un_ordre_ouvre_un_dossier_par_elevage_partage_avec_l_eleveur(crise, maire, eleveur):  # noqa: F811
    lot = _lot(detenteur=eleveur)
    elevage.emettre_ordre(crise, "EVACUER", auteur=maire, lots=[lot.id])
    elevage.emettre_ordre(crise, "EVACUER", auteur=maire, lots=[lot.id])
    suivi = SuiviAnimaux.objects.get()
    assert suivi.conduite == "EVACUER" and suivi.decide_par == maire
    assert Dossier.objects.count() == 1 and suivi.dossier.demande.lot_animaux == lot
    assert suivi.dossier.participants.filter(utilisateur=eleveur, role="DEMANDEUR").exists()
    assert _client(eleveur).get(f"/api/dossiers/{suivi.dossier_id}/").status_code == 200
    sien = _client(eleveur).get("/api/animaux/lots/").data[0]["suivi"]
    assert sien["conduite"] == "EVACUER" and sien["dossier_numero"] == suivi.dossier.numero


def test_besoin_d_aide_confie_le_meme_dossier_a_une_equipe(crise, maire, eleveur, pilote):  # noqa: F811
    lot = _lot(detenteur=eleveur)
    elevage.emettre_ordre(crise, "EVACUER", auteur=maire, lots=[lot.id])
    ligne = LotOrdreAnimaux.objects.get()
    suivi = SuiviAnimaux.objects.get()
    assert _geste(suivi) == "ATTENDRE"
    r = _client(eleveur).post("/api/animaux/reponse-ordre/", {"ligne": str(ligne.id), "reponse": "BESOIN_AIDE",
                                                              "commentaire": "Deux juments pleines"}, format="json")
    assert r.status_code == 200, r.data
    suivi.refresh_from_db()
    assert Dossier.objects.count() == 1 and Request.objects.count() == 1
    assert suivi.famille == "EVAC" and suivi.dossier.statut == "EN_ATTENTE_AFFECTATION"
    assert suivi.dossier.commentaires.count() == 1 and _geste(suivi) == "VOYAGE"
    # Le voyage : prévu, chargé, arrivé, puis retour et clôture.
    t = pilote.post("/api/animaux/transferts/", {"lot": str(lot.id), "crise": str(crise.id), "tetes_prevues": 6}, format="json")
    assert t.status_code == 201, t.data
    for statut in ("CHARGE", "EN_ROUTE", "ARRIVE"):
        assert pilote.post(f"/api/animaux/transferts/{t.data['id']}/avancer/", {"statut": statut}, format="json").status_code == 200
        if statut == "EN_ROUTE":
            assert pilote.post(f"{SUIVIS}{suivi.id}/clore/", {}, format="json").status_code == 400
    assert DossierHistorique.objects.filter(dossier=suivi.dossier, evenement__icontains="arrivé").exists()
    assert "Vos animaux : du nouveau" in _titres(eleveur)
    elevage.emettre_ordre(crise, "RETOUR", auteur=maire, lots=[lot.id])
    assert _geste(suivi) == "VOYAGE_RETOUR"
    t = pilote.post("/api/animaux/transferts/", {"lot": str(lot.id), "crise": str(crise.id), "tetes_prevues": 6,
                                                 "sens": "RETOUR"}, format="json")
    for statut in ("CHARGE", "ARRIVE"):
        pilote.post(f"/api/animaux/transferts/{t.data['id']}/avancer/", {"statut": statut}, format="json")
    assert _geste(suivi) == "CLORE"
    assert pilote.post(f"{SUIVIS}{suivi.id}/clore/", {"motif": "Tous revenus"}, format="json").status_code == 200
    suivi.dossier.refresh_from_db()
    assert suivi.dossier.statut == "CLOTURE" and "Votre demande est traitée" in _titres(eleveur)
    assert pilote.get(SUIVIS).data == []


def test_nourrir_sur_place_equipe_ravitaillement_et_rappel(crise, maire, eleveur, pilote):  # noqa: F811
    lot = _lot(detenteur=eleveur)
    suivi, _ = suivi_elevage.ouvrir(lot, crise, auteur=maire)
    assert _geste(suivi) == "DECIDER"
    r = _decider(pilote, suivi, "NOURRIR", note="Accès par le chemin du haut")
    assert r.status_code == 200, r.data
    suivi.refresh_from_db(), lot.refresh_from_db()
    assert (suivi.conduite, suivi.famille, lot.etat) == ("NOURRIR", "NOUR", "MIS_A_L_ABRI")
    assert suivi.dossier.statut == "EN_ATTENTE_AFFECTATION" and Dossier.objects.count() == 1
    assert "Vos animaux : nourrir sur place" in _titres(eleveur)
    assert r.data["prochain_geste"]["code"] == "RAVITAILLER"
    l = pilote.post("/api/animaux/livraisons/", {"lot": str(lot.id), "crise": str(crise.id), "nature": "FOURRAGE",
                                                 "quantite": 60}, format="json")
    assert l.status_code == 201 and _geste(suivi) == "ATTENDRE"
    pilote.post(f"/api/animaux/livraisons/{l.data['id']}/avancer/", {"statut": "LIVREE"}, format="json")
    suivi.refresh_from_db()
    assert suivi.dernier_ravitaillement_le is not None and suivi_elevage.rappeler() == 0
    Notification.objects.all().delete()
    demain = timezone.now() + datetime.timedelta(hours=27)
    assert suivi_elevage.rappeler(demain) == 1 and suivi_elevage.rappeler(demain) == 0
    assert _titres(maire) == [f"Élevages à suivre — {crise.name}"] and _titres(eleveur) == []
    assert pilote.post(f"{SUIVIS}{suivi.id}/ravitaille/", {}, format="json").status_code == 200


def test_la_decision_d_evacuer_rejoint_l_ordre_et_demande_l_aide_connue(crise, maire, eleveur, pilote):  # noqa: F811
    autre, lot = _lot(), _lot(detenteur=eleveur, autonomie="AIDE_TOTALE")
    ordre = elevage.emettre_ordre(crise, "EVACUER", auteur=maire, lots=[autre.id])
    suivi, _ = suivi_elevage.ouvrir(lot, crise, auteur=maire)
    r = _decider(pilote, suivi, "EVACUER")
    assert r.status_code == 200, r.data
    assert ordre.lignes.filter(lot=lot, prevenu_le__isnull=False, demande=suivi.dossier.demande).exists()
    lot.refresh_from_db()
    assert lot.etat == "A_EVACUER" and r.data["prochain_geste"]["code"] == "VOYAGE"
    # Sans ordre en cours, la décision en émet un pour ce seul lot.
    seul = _lot()
    ordre.delete()
    s2, _ = suivi_elevage.ouvrir(seul, crise, auteur=maire)
    assert _decider(pilote, s2, "EVACUER").status_code == 200
    assert list(LotOrdreAnimaux.objects.values_list("lot_id", flat=True)) == [seul.id]


def test_refus_non_evacuable_decision_inconnue_et_droits(crise, maire, eleveur, pilote, create_user):  # noqa: F811
    suivi, _ = suivi_elevage.ouvrir(_lot(detenteur=eleveur, autonomie="NON_EVACUABLE"), crise, auteur=maire)
    assert _decider(pilote, suivi, "EVACUER").status_code == 400
    assert _decider(pilote, suivi, "A_DECIDER").status_code == 400
    assert _decider(_client(eleveur), suivi, "NOURRIR").status_code == 404
    assert _client(eleveur).get(SUIVIS).data == []
    from core.models import Institution
    voisin = create_user(username="v@o.fr", email="v@o.fr", type="AUT_LOCALE")
    voisin.institution = Institution.objects.create(nom="Mairie C", type=maire.institution.type, commune_code="33063")
    voisin.save()
    assert _client(voisin).get(SUIVIS).data == []
    assert _decider(_client(voisin), suivi, "NOURRIR").status_code in (403, 404)
    assert pilote.get(SUIVIS, {"crise": "pas-un-identifiant"}).status_code == 400


def test_un_second_metier_ouvre_un_second_dossier(crise, maire, eleveur, pilote):  # noqa: F811
    lot = _lot(detenteur=eleveur)
    suivi, _ = suivi_elevage.ouvrir(lot, crise, auteur=maire)
    _decider(pilote, suivi, "NOURRIR")
    c = _client(eleveur)
    assert c.post(f"/api/animaux/lots/{lot.id}/soins/", {"crise": str(crise.id)}, format="json").status_code == 201
    assert Dossier.objects.count() == 2
    assert c.post(f"/api/animaux/lots/{lot.id}/ravitaillement/", {"crise": str(crise.id)}, format="json").status_code == 201
    assert Dossier.objects.count() == 2


def test_crise_d_essai_le_vrai_eleveur_n_est_ni_prevenu_ni_participant(crise, maire, eleveur, pilote):  # noqa: F811
    crise.essai = True
    crise.save()
    lot = _lot(detenteur=eleveur, detenteur_email="eleveur@ordres.fr")
    suivi, _ = suivi_elevage.ouvrir(lot, crise, auteur=maire)
    assert _decider(pilote, suivi, "NOURRIR").status_code == 200
    lot.refresh_from_db(), suivi.refresh_from_db()
    assert lot.etat == "EN_PLACE" and _titres(eleveur) == []
    assert not suivi.dossier.participants.filter(utilisateur=eleveur).exists()
    assert suivi.dossier.demande.author == maire and suivi.dossier.demande.email_request == ""
    assert _client(eleveur).get("/api/animaux/lots/").data[0]["suivi"] is None
    assert suivi_elevage.rappeler(timezone.now() + datetime.timedelta(days=2)) == 0


def test_des_animaux_declares_pendant_la_crise_sans_ordre_ouvrent_un_suivi(crise, maire, eleveur):  # noqa: F811
    r = _client(eleveur).post("/api/animaux/lots/", {"espece": "OVINS", "nombre_tetes": 12, "latitude": 48.19,
                                                     "longitude": -3.98}, format="json")
    assert r.status_code == 201, r.data
    assert SuiviAnimaux.objects.get().conduite == "A_DECIDER"
    assert "Animaux déclarés pendant la crise" in _titres(maire)
    assert suivi_elevage.rappeler(timezone.now() + datetime.timedelta(hours=3)) == 1


def test_un_dossier_clos_a_la_main_se_rouvre_avec_un_nouvel_ordre(crise, maire):  # noqa: F811
    lot = _lot()
    suivi, _ = suivi_elevage.ouvrir(lot, crise, auteur=maire)
    Dossier.objects.update(statut="CLOTURE")
    assert suivi_elevage.en_cours(lot, crise) is None
    elevage.emettre_ordre(crise, "PREPARER", auteur=maire, lots=[lot.id])
    suivi.refresh_from_db()
    assert suivi.dossier.statut == "EN_COURS" and suivi.conduite == "A_DECIDER"
    elevage.purger_crise(crise)
    assert not SuiviAnimaux.objects.exists()


def test_changer_de_decision_garde_un_seul_dossier_et_libere_l_equipe(crise, maire, eleveur, pilote, create_user):  # noqa: F811
    from core.models import Team
    lot = _lot(detenteur=eleveur, autonomie="AIDE_TOTALE")
    suivi, _ = suivi_elevage.ouvrir(lot, crise, auteur=maire)
    assert _decider(pilote, suivi, "EVACUER").status_code == 200
    chauffeur = create_user(username="ch@o.fr", email="ch@o.fr", type="INTERVENANT")
    equipe = Team.objects.create(name="Bétaillère", institution=maire.institution, leader=chauffeur)
    Dossier.objects.update(equipe=equipe, statut="AFFECTE")
    t = pilote.post("/api/animaux/transferts/", {"lot": str(lot.id), "crise": str(crise.id), "tetes_prevues": 6}, format="json")
    assert t.status_code == 201, t.data
    assert _decider(pilote, suivi, "NOURRIR").status_code == 200
    suivi.refresh_from_db(), lot.refresh_from_db()
    assert Dossier.objects.count() == 1 and suivi.famille == "NOUR" and suivi.dossier.equipe is None
    assert lot.etat == "MIS_A_L_ABRI" and lot.transferts.get().statut == "ANNULE"
    assert any("mission annulée" in titre for titre in _titres(chauffeur))
    assert _decider(pilote, suivi, "SURVEILLER").status_code == 200
    suivi.refresh_from_db(), lot.refresh_from_db()
    assert suivi.dossier.statut == "EN_COURS" and lot.etat == "EN_PLACE"


def test_l_eleveur_ne_peut_pas_partir_la_mairie_est_rappelee_et_la_cloture_remet_en_place(crise, maire, eleveur, pilote):  # noqa: F811
    lot = _lot(detenteur=eleveur)
    elevage.emettre_ordre(crise, "EVACUER", auteur=maire, lots=[lot.id])
    ligne = LotOrdreAnimaux.objects.get()
    elevage.repondre(ligne, "NON_EVACUABLE", auteur=eleveur)
    suivi = SuiviAnimaux.objects.get()
    assert _geste(suivi) == "DECIDER"
    assert suivi_elevage.rappeler(timezone.now() + datetime.timedelta(hours=3)) == 1
    assert _decider(pilote, suivi, "NOURRIR").status_code == 200
    assert pilote.post(f"{SUIVIS}{suivi.id}/clore/", {}, format="json").status_code == 200
    lot.refresh_from_db()
    assert lot.etat == "EN_PLACE"


def test_l_alerte_a_la_mairie_part_meme_si_le_dossier_ne_s_ouvre_pas(crise, maire, eleveur, monkeypatch):  # noqa: F811
    def echec(*a, **k):
        raise RuntimeError("panne")
    monkeypatch.setattr(suivi_elevage, "ouvrir", echec)
    assert elevage.avertir_lot_hors_ordre(_lot(detenteur=eleveur)) is True
    assert "Animaux déclarés pendant la crise" in _titres(maire)


def test_le_message_de_l_eleveur_previent_la_mairie_avant_toute_decision(crise, maire, eleveur):  # noqa: F811
    suivi, _ = suivi_elevage.ouvrir(_lot(detenteur=eleveur), crise, auteur=eleveur)
    r = _client(eleveur).post("/api/dossier-commentaires/", {"dossier": str(suivi.dossier_id),
                                                              "commentaire": "Le puits est à sec"}, format="json")
    assert r.status_code == 201, r.data
    assert _titres(maire) == [f"Message d'un éleveur — dossier {suivi.dossier.numero}"]
