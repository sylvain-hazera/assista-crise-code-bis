"""SITAC des collectivités (31/12/2026, core/sitac.py) : dessin, moyens, signalements dans les
deux sens, versions figées, droits."""
import pytest
from django.contrib.gis.geos import Point

from core import marqueurs_terrain as mt
from core import sitac
from core.models import (
    ContactInstitution, DernierePositionUtilisateur, Dossier, ImplicationInstitution, Information, InformationType,
    Institution, JournalCollectivite, MarqueurTerrain, Notification, ObjetSitac, Request, RequestType, SitacFigee, Team,
)
from core.tests.elevage.test_ordres_et_transferts_2212 import _client, crise, geo, maire  # noqa: F401

URL, VERSIONS = "/api/sitac/", "/api/sitac-versions/"
LIGNE = {"type": "LineString", "coordinates": [[-3.99, 48.19], [-3.98, 48.19], [-3.97, 48.19]]}
ZONE = {"type": "Polygon", "coordinates": [[[-3.99, 48.18], [-3.97, 48.18], [-3.97, 48.2], [-3.99, 48.2], [-3.99, 48.18]]]}
POINT = {"type": "Point", "coordinates": [-3.985, 48.185]}


@pytest.fixture
def pilote(crise, maire):  # noqa: F811
    ContactInstitution.objects.create(institution=maire.institution, utilisateur=maire, actif=True)
    ImplicationInstitution.objects.create(crise=crise, institution=maire.institution, utilisateur=maire,
                                          type_implication="ACTEUR", statut="VALIDEE", responsable=maire)
    InformationType.objects.get_or_create(type="Route barrée")
    return _client(maire)


@pytest.fixture
def etranger(maire, create_user):  # noqa: F811
    voisin = create_user(username="v@o.fr", email="v@o.fr", type="AUT_LOCALE")
    voisin.institution = Institution.objects.create(nom="Mairie loin", type=maire.institution.type, commune_code="33063")
    voisin.save()
    return _client(voisin)


def _poser(client, crise, genre, geometrie, **plus):  # noqa: F811
    return client.post(URL, {"crise": str(crise.id), "genre": genre, "geometrie": geometrie, **plus}, format="json")


def _etat(client, crise):  # noqa: F811
    r = client.get(URL, {"crise": str(crise.id)})
    assert r.status_code == 200, r.data
    return r.data


def _equipe(crise, maire, create_user, nom="Réserve"):  # noqa: F811
    chef = create_user(username=f"{nom}@o.fr", email=f"{nom}@o.fr", type="INTERVENANT")
    equipe = Team.objects.create(name=nom, institution=maire.institution, leader=chef)
    equipe.assigned_crises.add(crise)
    return equipe, chef


def test_dessiner_modifier_retirer_un_secteur(crise, pilote, maire):  # noqa: F811
    r = _poser(pilote, crise, "SECTEUR", ZONE, libelle="Nord", responsable="Adjoint sécurité", canal="PMR 4")
    assert r.status_code == 201, r.data
    vue = _etat(pilote, crise)
    assert vue["peut_ecrire"] and [o["libelle"] for o in vue["objets"]] == ["Nord"] and vue["objets"][0]["modifiable"]
    assert {g["code"] for g in vue["genres"]} == set(sitac.GENRES)
    assert pilote.patch(f"{URL}{r.data['id']}/", {"etat": "PREVU", "libelle": "Nord-Est"}, format="json").data["etat"] == "PREVU"
    assert pilote.delete(f"{URL}{r.data['id']}/").status_code == 204
    assert _etat(pilote, crise)["objets"] == [] and ObjetSitac.objects.get().retire_le is not None
    lignes = [j.contenu for j in JournalCollectivite.objects.filter(institution=maire.institution).order_by("numero")]
    assert lignes[0] == "SITAC : Secteur « Nord » posé" and lignes[-1].endswith("retiré")
    assert not any("Adjoint" in l for l in lignes)


@pytest.mark.parametrize("genre, geometrie", [
    ("SECTEUR", POINT), ("INCONNU", ZONE), ("ROUTE_COUPEE", None), ("PC", {"type": "Point", "coordinates": [500, 48]}),
    ("SECTEUR", {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}),
])
def test_un_trace_impossible_est_refuse(crise, pilote, genre, geometrie):  # noqa: F811
    assert _poser(pilote, crise, genre, geometrie).status_code == 400
    assert not ObjetSitac.objects.exists()


def test_une_route_barree_tracee_devient_un_signalement_puis_se_libere(crise, pilote):  # noqa: F811
    r = _poser(pilote, crise, "ROUTE_COUPEE", LIGNE, libelle="Rue du Port")
    assert r.status_code == 201 and r.data["publie"]
    marqueur = MarqueurTerrain.objects.get()
    assert marqueur.genre == "ROUTE_COUPEE_2S" and abs(marqueur.location.x + 3.98) < 1e-6
    info = Information.objects.get()
    assert info.actif and "Rue du Port" in info.title
    assert _etat(pilote, crise)["signalements"] == []   # pas deux fois sur la carte
    assert pilote.delete(f"{URL}{r.data['id']}/").status_code == 204
    info.refresh_from_db()
    assert not info.actif and MarqueurTerrain.objects.filter(actif=True, genre="ROUTE_LIBEREE").count() == 1


def test_une_route_liberee_par_le_terrain_quitte_la_sitac(crise, pilote, maire):  # noqa: F811
    _poser(pilote, crise, "ROUTE_COUPEE", LIGNE)
    m = MarqueurTerrain.objects.get()
    mt.enregistrer("PROD", "⛔", m.location.y, m.location.x, "1 sens", crise=crise, source="MESHCORE")
    assert [o["genre"] for o in _etat(pilote, crise)["objets"]] == ["ROUTE_1_SENS"]
    mt.enregistrer("PROD", "✅", m.location.y, m.location.x, "", crise=crise, source="MESHCORE")
    assert _etat(pilote, crise)["objets"] == []


def test_un_signalement_du_terrain_apparait_et_se_trace(crise, pilote):  # noqa: F811
    m, _ = mt.enregistrer("PROD", "⛔", 48.19, -3.98, "2 sens · arbre", crise=crise, source="APPLICATION")
    assert [(s["libelle"], s["note"]) for s in _etat(pilote, crise)["signalements"]] == [("Route coupée dans les 2 sens", "arbre")]
    r = _poser(pilote, crise, "ROUTE_COUPEE", LIGNE, marqueur=str(m.id))
    assert r.status_code == 201 and MarqueurTerrain.objects.count() == 1
    vue = _etat(pilote, crise)
    assert vue["signalements"] == [] and len(vue["objets"]) == 1


def test_prevu_ne_signale_rien_tant_que_ce_n_est_pas_en_place(crise, pilote):  # noqa: F811
    r = _poser(pilote, crise, "ROUTE_COUPEE", LIGNE, etat="PREVU")
    assert not MarqueurTerrain.objects.exists()
    assert pilote.patch(f"{URL}{r.data['id']}/", {"etat": "EN_PLACE"}, format="json").data["publie"]
    assert MarqueurTerrain.objects.filter(actif=True).count() == 1
    pilote.patch(f"{URL}{r.data['id']}/", {"etat": "PREVU"}, format="json")
    assert not MarqueurTerrain.objects.filter(actif=True).exclude(genre="ROUTE_LIBEREE").exists()
    assert len(_etat(pilote, crise)["objets"]) == 1


def test_les_moyens_engages_et_d_ou_vient_leur_position(crise, pilote, maire, create_user):  # noqa: F811
    equipe, chef = _equipe(crise, maire, create_user)
    moyen = lambda: _etat(pilote, crise)["moyens"][0]  # noqa: E731
    assert (moyen()["source"], moyen()["position"], moyen()["effectif"]) == ("INCONNUE", None, 1)
    demande = Request.objects.create(title="Eau", request_type=RequestType.objects.create(type="Eau (sitac)"), crisis=crise,
                                     location=Point(-3.9812345, 48.1912345, srid=4326), environment="PROD")
    Dossier.objects.create(numero="DOS-S1", crise=crise, demande=demande, titre="Eau", equipe=equipe, statut="EN_COURS")
    assert (moyen()["source"], moyen()["position"], moyen()["statut"]) == ("INTERVENTION", [-3.981, 48.191], "EN_INTERVENTION")
    r = _poser(pilote, crise, "MOYEN", POINT, equipe=str(equipe.id))
    assert r.status_code == 201, r.data
    _poser(pilote, crise, "MOYEN", POINT, equipe=str(equipe.id))
    assert moyen()["source"] == "POSEE" and ObjetSitac.objects.filter(retire_le__isnull=True).count() == 1
    assert _etat(pilote, crise)["objets"] == []
    DernierePositionUtilisateur.objects.create(utilisateur=chef, environment="PROD", location=Point(-3.97, 48.2, srid=4326))
    assert (moyen()["source"], moyen()["position"]) == ("TELEPHONE", [-3.97, 48.2])


def test_la_carte_generale_montre_les_moyens_des_crises_suivies(crise, pilote, etranger, maire, create_user):  # noqa: F811
    equipe, _chef = _equipe(crise, maire, create_user)
    assert pilote.get(f"{URL}moyens/").data == []
    _poser(pilote, crise, "MOYEN", POINT, equipe=str(equipe.id))
    assert [(m["nom"], m["crise"]) for m in pilote.get(f"{URL}moyens/").data] == [("Réserve", crise.name)]
    assert [(c["id"], c["peut_ecrire"]) for c in pilote.get(f"{URL}crises/").data] == [(str(crise.id), True)]
    assert etranger.get(f"{URL}moyens/").data == [] and etranger.get(f"{URL}crises/").data == []


def test_un_intervenant_engage_lit_sans_ecrire(crise, pilote, maire, create_user):  # noqa: F811
    from core.models import Mission
    equipe, chef = _equipe(crise, maire, create_user)
    c = _client(chef)
    assert c.get(URL, {"crise": str(crise.id)}).status_code == 403
    Mission.objects.create(titre="Digue", crise=crise, statut="EN_COURS").equipes.add(equipe)
    assert _etat(c, crise)["peut_ecrire"] is False
    assert _poser(c, crise, "SECTEUR", ZONE).status_code == 403


def _demande(crise, commune="29026", **plus):  # noqa: F811
    type_, _ = RequestType.objects.get_or_create(type="Évacuation")
    return Request.objects.create(title="Chez Mme Durand", first_name_request="Anne", last_name_request="Durand",
                                  email_request="anne@exemple.fr", phone_request="0600000000", crisis=crise, request_type=type_,
                                  location=Point(-3.98, 48.19, srid=4326), commune_code=commune, environment=crise.environment, **plus)


def test_une_equipe_chargee_d_un_dossier_lit_la_situation(crise, maire, pilote, create_user):  # noqa: F811
    from core.views_carte_terrain import crises_du_perimetre
    equipe, chef = _equipe(crise, maire, create_user)
    dossier = Dossier.objects.create(titre="Caves", equipe=equipe, crise=crise, statut="AFFECTE", environment=crise.environment)
    assert [c.pk for c in crises_du_perimetre(chef, crise.environment)[0]] == [crise.pk]
    _demande(crise)
    assert _etat(_client(chef), crise)["demandes"] == []     # il a les dossiers de son équipe, pas les autres
    dossier.statut = "RESOLU"
    dossier.save()
    assert _client(chef).get(URL, {"crise": str(crise.id)}).status_code == 403


def test_les_demandes_d_aide_de_mon_secteur_sans_nommer_personne(crise, pilote, maire, create_user):  # noqa: F811
    equipe, _chef = _equipe(crise, maire, create_user)
    prise, libre, finie, _voisine = _demande(crise), _demande(crise), _demande(crise), _demande(crise, commune="29027")
    _demande(crise, status="TRAITEE"), _demande(crise, actif=False)
    Dossier.objects.filter(demande__in=[prise, libre, finie]).delete()
    Dossier.objects.create(titre="a", numero="DOS-A", demande=prise, equipe=equipe, crise=crise, statut="EN_COURS", priorite="URGENTE", environment=crise.environment)
    Dossier.objects.create(titre="b", numero="DOS-B", demande=finie, crise=crise, statut="RESOLU", environment=crise.environment)
    Request.objects.filter(pk=finie.pk).update(status="EN_COURS")
    vues = {d["id"]: d for d in _etat(pilote, crise)["demandes"]}
    assert set(vues) == {str(prise.pk), str(libre.pk)}
    assert vues[str(prise.pk)]["prise_en_charge"] and vues[str(prise.pk)]["urgente"] and vues[str(prise.pk)]["equipe"] == equipe.name
    assert not vues[str(libre.pk)]["prise_en_charge"] and vues[str(libre.pk)]["type"] == "Évacuation"
    assert "Durand" not in str(vues) and "0600000000" not in str(vues)
    r = pilote.post(VERSIONS, {"crise": str(crise.id), "titre": "18 h"}, format="json")
    assert r.status_code == 201 and SitacFigee.objects.get().instantane["demandes"] == []


def test_une_equipe_non_engagee_ne_se_pose_pas(crise, pilote, maire):  # noqa: F811
    equipe = Team.objects.create(name="Ailleurs", institution=maire.institution)
    assert _poser(pilote, crise, "MOYEN", POINT, equipe=str(equipe.id)).status_code == 400


def test_droits_etranger_refuse_et_crise_close_en_lecture_seule(crise, pilote, etranger, api_client):  # noqa: F811
    r = _poser(pilote, crise, "SECTEUR", ZONE)
    assert etranger.get(URL, {"crise": str(crise.id)}).status_code == 403
    assert _poser(etranger, crise, "SECTEUR", ZONE).status_code == 403
    assert etranger.patch(f"{URL}{r.data['id']}/", {"libelle": "X"}, format="json").status_code == 404
    assert etranger.get(VERSIONS, {"crise": str(crise.id)}).status_code == 403
    assert pilote.patch(f"{URL}pas-un-id/", {}, format="json").status_code == 404
    from django.utils import timezone
    type(crise).objects.filter(pk=crise.pk).update(end_date=timezone.now())
    assert not _etat(pilote, crise)["peut_ecrire"]
    assert _poser(pilote, crise, "SECTEUR", ZONE).status_code == 403


def test_une_collectivite_ne_touche_pas_au_dessin_d_une_autre(crise, pilote, maire, create_user):  # noqa: F811
    r = _poser(pilote, crise, "SECTEUR", ZONE)
    collegue = create_user(username="c@o.fr", email="c@o.fr", type="AUT_LOCALE")
    collegue.institution = Institution.objects.create(nom="Mairie voisine", type=maire.institution.type, commune_code="29026")
    collegue.save()
    ImplicationInstitution.objects.create(crise=crise, institution=collegue.institution, utilisateur=collegue,
                                          type_implication="ACTEUR", statut="VALIDEE", responsable=collegue)
    c = _client(collegue)
    assert [o["modifiable"] for o in _etat(c, crise)["objets"]] == [False]
    assert c.delete(f"{URL}{r.data['id']}/").status_code == 403
    assert _poser(c, crise, "SECTEUR", ZONE).status_code == 201


def test_figer_garde_la_carte_sans_les_notes_du_public(crise, pilote, etranger):  # noqa: F811
    _poser(pilote, crise, "SECTEUR", ZONE, libelle="Nord", responsable="Mme Martin", note="Clé chez elle")
    mt.enregistrer("PROD", "🌊", 48.19, -3.98, "Chez M. Durand", crise=crise, source="APPLICATION")
    v = pilote.post(VERSIONS, {"crise": str(crise.id), "titre": "18 h"}, format="json")
    assert v.status_code == 201 and v.data["numero"] == 1
    ObjetSitac.objects.update(libelle="Changé")
    relue = pilote.get(f"{VERSIONS}{v.data['id']}/").data["situation"]
    assert relue["objets"][0]["libelle"] == "Nord" and relue["signalements"][0]["note"] == ""
    assert etranger.get(f"{VERSIONS}{v.data['id']}/").status_code == 404
    assert pilote.post(VERSIONS, {"crise": str(crise.id)}, format="json").data["numero"] == 2
    sitac.purger(crise)
    purgee = SitacFigee.objects.get(numero=1).instantane["objets"][0]
    assert (purgee["libelle"], purgee["responsable"], purgee["note"]) == ("Nord", "", "")


def test_le_point_de_situation_fige_la_carte(crise, pilote):  # noqa: F811
    corps = {"crise": str(crise.id), "situation": "Calme"}
    assert pilote.post("/api/cellule/points/", corps, format="json").status_code == 201
    assert not SitacFigee.objects.exists()   # rien de dessiné
    _poser(pilote, crise, "PC", POINT)
    assert pilote.post("/api/cellule/points/", corps, format="json").status_code == 201
    assert SitacFigee.objects.get().titre == "Point de situation n° 2"
