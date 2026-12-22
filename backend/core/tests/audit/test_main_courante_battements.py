"""Battements (AuditTraceMiddleware, 12/12/2026) : un pont radio relève sa file de tâches toutes
les quelques secondes, par POST. Un battement réussi sans information n'écrit plus qu'une ligne
par heure ; une tâche réellement prise, un échec gardent la leur."""
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from core.models import (
    AuditLog, CompagnonMeshtastic, Institution, InstitutionType, MeshtasticConnexionType,
    TacheAdminMeshtastic,
)

URL = "/api/taches-admin-meshtastic/prendre/"


@pytest.fixture
def regroupement(settings):
    settings.AUDIT_BATTEMENT_REGROUPEMENT_S = 3600
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def passerelle(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    institution = Institution.objects.create(nom="Mairie Battements", type=itype)
    return CompagnonMeshtastic.objects.create(
        nom="Passerelle série", node_num=0x1000, institution=institution,
        connexion_type=MeshtasticConnexionType.SERIE, serie_device="/dev/ttyACM0",
    )


@pytest.fixture
def pont(create_user, passerelle):
    user = create_user(username="pont-battement@x.fr", email="pont-battement@x.fr",
                       type="UTIL_SIMPLE", institution=passerelle.institution)
    # Le compte de service du pont, marqué comme en production (22/12/2026).
    type(user).objects.filter(pk=user.pk).update(compte_service_pont=True)
    user.refresh_from_db()
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _lignes():
    return AuditLog.objects.filter(action__code="CREATION", objet_type="TacheAdminMeshtastic")


@pytest.mark.django_db
class TestBattements:

    def test_une_releve_vide_n_ecrit_qu_une_ligne(self, regroupement, pont, passerelle):
        for _ in range(5):
            assert pont.post(URL, {"compagnon": str(passerelle.id)}, format="json").data == []
        assert _lignes().count() == 1
        assert "battement" in _lignes().get().commentaire

    def test_une_tache_prise_garde_sa_ligne(self, regroupement, pont, passerelle):
        pont.post(URL, {"compagnon": str(passerelle.id)}, format="json")
        TacheAdminMeshtastic.objects.create(
            compagnon=passerelle, type_tache="LIRE_CONFIG_LORA", environment="PROD")
        reponse = pont.post(URL, {"compagnon": str(passerelle.id)}, format="json")
        assert len(reponse.data) == 1
        assert _lignes().count() == 2

    def test_un_echec_garde_sa_ligne(self, regroupement, pont):
        for _ in range(3):
            assert pont.post(URL, {}, format="json").status_code == 400
        assert _lignes().count() == 3

    def test_reglage_a_zero_une_ligne_par_battement(self, settings, pont, passerelle):
        settings.AUDIT_BATTEMENT_REGROUPEMENT_S = 0
        cache.clear()
        for _ in range(3):
            pont.post(URL, {"compagnon": str(passerelle.id)}, format="json")
        assert _lignes().count() == 3
