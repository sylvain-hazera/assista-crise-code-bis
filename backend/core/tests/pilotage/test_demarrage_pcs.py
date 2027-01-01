"""Parcours « Démarrer mon plan en une heure » (core/demarrage_pcs.py)."""
import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.demarrage_pcs import etapes
from core.models import Institution, InstitutionType


def _contenu(**extra):
    base = {"fonctions": [], "moyens_alerte": [], "astreintes": [], "points": [], "annuaire": {},
            "exercices": [], "activations_reelles": [], "dossier": {"astreinte_transmise_prefecture_le": None}}
    base.update(extra)
    return base


def test_un_plan_vide_a_tout_a_faire():
    liste = etapes(_contenu())
    assert len(liste) == 8
    assert not any(e["fait"] for e in liste)
    assert all(e["reste"] for e in liste)


def test_les_etapes_se_cochent_d_apres_le_plan():
    aujourd_hui = timezone.localdate()
    liste = {e["code"]: e for e in etapes(_contenu(
        fonctions=[{"code": "DOS", "titulaire": "M. le maire", "fiche_propre": True},
                   {"code": "COORDINATION", "titulaire": "DGS", "fiche_propre": True},
                   {"code": "LOGISTIQUE", "titulaire": "", "fiche_propre": True}],
        astreintes=[{"debut": aujourd_hui - datetime.timedelta(days=1), "fin": aujourd_hui + datetime.timedelta(days=6)}],
        dossier={"astreinte_transmise_prefecture_le": aujourd_hui},
        points=[{"capacite": 80}], annuaire={"Services de l'État": [{"nom": "Préfecture"}, {"nom": "Gendarmerie"}],
                                          "Secours": [{"nom": "SDIS"}]},
        alertes_automatiques={"actives": 12, "reglees": 21, "total": 21},
        moyens_alerte=[{"fiche_propre": False}], exercices=[{"date": aujourd_hui}],
    ))}
    assert all(e["fait"] for e in liste.values()), [c for c, e in liste.items() if not e["fait"]]


def test_deux_fiches_ne_suffisent_pas():
    liste = {e["code"]: e for e in etapes(_contenu(fonctions=[
        {"code": "DOS", "titulaire": "x", "fiche_propre": True},
        {"code": "COORDINATION", "titulaire": "y", "fiche_propre": True}]))}
    assert liste["DECIDER"]["fait"] is True
    assert liste["FICHES"]["fait"] is False
    assert "2 fiche(s)" in liste["FICHES"]["reste"]


@pytest.mark.django_db
def test_l_api_sert_la_collectivite_de_l_appelant(create_user):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    mairie = Institution.objects.create(nom="Mairie de Pleyben", type=itype, commune_code="29162")
    user = create_user(username="maire@pleyben.fr", email="maire@pleyben.fr", type="AUT_LOCALE")
    user.institution = mairie
    user.save()
    client = APIClient()
    client.force_authenticate(user)
    reponse = client.get("/api/demarrage-pcs/")
    assert reponse.status_code == 200
    assert reponse.data["collectivite"] == "Mairie de Pleyben"
    assert len(reponse.data["etapes"]) == 8
    assert reponse.data["minutes_restantes"] == 75


def _etape(code, **contenu):
    return next(e for e in etapes(_contenu(**contenu)) if e["code"] == code)


def test_qui_appeler_exige_trois_contacts():
    assert not _etape("ANNUAIRE", annuaire={"Secours": [{"nom": "SDIS"}, {"nom": "SAMU"}]})["fait"]
    assert _etape("ANNUAIRE", annuaire={"Secours": [{"nom": "SDIS"}]})["reste"].startswith("1 contact(s) sur 3")
    assert _etape("ANNUAIRE", annuaire={"Secours": [{"nom": "SDIS"}, {"nom": "SAMU"}], "État": [{"nom": "Préfecture"}]})["fait"]


def test_les_alertes_automatiques_disent_leur_etat_reel():
    assert "Aucune alerte n'est réglée" in _etape("ALERTES_AUTO")["reste"]
    coupees = _etape("ALERTES_AUTO", alertes_automatiques={"actives": 0, "reglees": 21, "total": 21})
    assert not coupees["fait"] and "coupées" in coupees["reste"]
    actives = _etape("ALERTES_AUTO", alertes_automatiques={"actives": 3, "reglees": 21, "total": 21})
    assert actives["fait"] and actives["etat"] == "3 alerte(s) active(s) sur 21."


@pytest.mark.django_db
def test_un_gymnase_cree_dans_centres_valide_l_etape_et_entre_au_dicrim(create_user):
    from django.contrib.gis.geos import Point

    from core import document_pcs
    from core.models import Crisis, PointOperationnel, PointType
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    mairie = Institution.objects.create(nom="Mairie de Pleyben", type=itype, commune_code="29162")
    voisine = Institution.objects.create(nom="Mairie voisine", type=itype, commune_code="29019")
    accueil, _ = PointType.objects.get_or_create(code="HEBERGEMENT", defaults={"libelle": "Centre d'accueil"})
    clients = {}
    for institution in (mairie, voisine):
        agent = create_user(username=f"{institution.commune_code}@t.fr", email=f"{institution.commune_code}@t.fr", type="AUT_LOCALE")
        agent.institution = institution
        agent.save()
        clients[institution] = APIClient()
        clients[institution].force_authenticate(agent)
    r = clients[mairie].post("/api/points-operationnels/", {"nom": "Gymnase Jaurès", "type": str(accueil.id),
                                                            "capacite_accueil": 50}, format="json")
    assert r.status_code == 201, r.data
    essai = Crisis.objects.create(name="Essai", type="INONDATION", location=Point(-4, 48, srid=4326), essai=True)
    PointOperationnel.objects.create(nom="Salle fictive", type=accueil, crise=essai, capacite_accueil=9,
                                     responsable=PointOperationnel.objects.get().responsable)

    def accueillir(institution):
        return next(e for e in clients[institution].get("/api/demarrage-pcs/").data["etapes"] if e["code"] == "ACCUEIL")
    assert accueillir(mairie)["fait"] and accueillir(mairie)["route"] == "/admin/centres"
    assert not accueillir(voisine)["fait"]
    dicrim = document_pcs.texte_public_du_dicrim(document_pcs.rassembler(mairie, "PROD"))
    assert "Gymnase Jaurès" in dicrim and "Salle fictive" not in dicrim
