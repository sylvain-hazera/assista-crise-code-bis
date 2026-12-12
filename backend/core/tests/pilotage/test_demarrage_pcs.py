"""Parcours « Démarrer mon plan en une heure » (core/demarrage_pcs.py)."""
import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.demarrage_pcs import etapes
from core.models import Institution, InstitutionType


def _contenu(**extra):
    base = {"fonctions": [], "moyens_alerte": [], "astreintes": [], "points": [], "annuaire": [],
            "exercices": [], "activations_reelles": [], "dossier": {"astreinte_transmise_prefecture_le": None}}
    base.update(extra)
    return base


def test_un_plan_vide_a_tout_a_faire():
    liste = etapes(_contenu())
    assert len(liste) == 7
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
        points=[{"capacite": 80}], annuaire=[{"nom": "Préfecture"}],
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
    assert len(reponse.data["etapes"]) == 7
    assert reponse.data["minutes_restantes"] == 70
