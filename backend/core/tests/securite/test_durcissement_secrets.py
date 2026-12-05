"""Durcissement après l'attaque de Gironde Numérique (05/12/2026).

1. Les clés et mots de passe se lisent dans des fichiers (secrets Docker), plus seulement dans
   l'environnement : NAME_FILE l'emporte sur NAME.
2. Redis a un mot de passe, ajouté à l'adresse au moment de se connecter, jamais écrit dedans.
3. La collecte massive se voit : le plus gros lecteur de la main courante des 15 dernières
   minutes est exposé à Prometheus, sans jamais nommer le compte.
"""
import datetime
import uuid

import pytest
from django.utils import timezone

from config.redis_auth import url_redis
from config.settings import env_secret
from core.metrics import COLLECTEURS, SecuriteCollector
from core.models import AuditAction, AuditLog


# ── 1. Secrets en fichiers ─────────────────────────────────────────────────────────────────

def test_le_fichier_l_emporte_sur_la_variable(tmp_path, monkeypatch):
    fichier = tmp_path / "field_encryption_key"
    fichier.write_text("cle-du-fichier\n")
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", "cle-de-l-environnement")
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY_FILE", str(fichier))
    assert env_secret("FIELD_ENCRYPTION_KEY", "") == "cle-du-fichier"


def test_sans_fichier_la_variable_sert_encore(monkeypatch):
    """Les satellites et les postes de développement gardent leurs clés en variables."""
    monkeypatch.delenv("FILE_ENCRYPTION_KEY_FILE", raising=False)
    monkeypatch.setenv("FILE_ENCRYPTION_KEY", "cle-de-l-environnement")
    assert env_secret("FILE_ENCRYPTION_KEY", "") == "cle-de-l-environnement"


def test_les_cles_de_chiffrement_passent_par_env_secret():
    """Une clé relue par os.environ.get ignorerait son fichier et partirait vide en production."""
    from pathlib import Path
    reglages = (Path(__file__).resolve().parents[3] / "config" / "settings.py").read_text()
    for nom in ("FIELD_ENCRYPTION_KEY", "FIELD_BLIND_INDEX_KEY", "FILE_ENCRYPTION_KEY",
                "OIDC_RSA_PRIVATE_KEY", "GRAFANA_JWT_PRIVATE_KEY", "EMAIL_HOST_PASSWORD", "SECRET_KEY"):
        assert f"env_secret('{nom}'" in reglages or f'env_secret("{nom}"' in reglages, nom
        assert f"os.environ.get('{nom}'" not in reglages and f'os.environ.get("{nom}"' not in reglages, nom


# ── 2. Mot de passe de Redis ───────────────────────────────────────────────────────────────

def test_sans_mot_de_passe_l_adresse_est_rendue_telle_quelle(monkeypatch):
    monkeypatch.delenv("REDIS_PASSWORD_FILE", raising=False)
    monkeypatch.delenv("REDIS_PASSWORD", raising=False)
    assert url_redis("redis://redis:6379/2") == "redis://redis:6379/2"
    assert url_redis(None) is None


def test_le_mot_de_passe_est_ajoute_depuis_son_fichier(tmp_path, monkeypatch):
    fichier = tmp_path / "redis_password"
    fichier.write_text("s3cr/t+@\n")
    monkeypatch.setenv("REDIS_PASSWORD_FILE", str(fichier))
    assert url_redis("redis://redis:6379/1") == "redis://:s3cr%2Ft%2B%40@redis:6379/1"


def test_une_adresse_qui_porte_ses_identifiants_n_est_pas_touchee(monkeypatch):
    monkeypatch.setenv("REDIS_PASSWORD", "autre")
    monkeypatch.delenv("REDIS_PASSWORD_FILE", raising=False)
    assert url_redis("redis://:le-sien@ailleurs:6379/0") == "redis://:le-sien@ailleurs:6379/0"


# ── 3. Collecte massive ────────────────────────────────────────────────────────────────────

def _valeurs():
    return {f.name: f.samples[0].value for f in SecuriteCollector().collect()}


@pytest.fixture
def tracer(db):
    lecture = AuditAction.objects.get(code="LECTURE")
    telechargement = AuditAction.objects.get(code="TELECHARGEMENT")

    def ecrire(utilisateur, objet_type="User", nb=0, telecharge=False, il_y_a_minutes=1, **champs):
        ligne = AuditLog.objects.create(
            utilisateur=utilisateur, action=telechargement if telecharge else lecture,
            objet_type=objet_type, objets_ids=[uuid.uuid4() for _ in range(nb)] or None,
            environment="PROD", **champs)
        AuditLog.objects.filter(pk=ligne.pk).update(
            date_action=timezone.now() - datetime.timedelta(minutes=il_y_a_minutes))
        return ligne
    return ecrire


def test_le_collecteur_est_servi_en_production():
    assert SecuriteCollector in COLLECTEURS


@pytest.mark.django_db
def test_seul_le_plus_gros_lecteur_compte(tracer, create_user):
    a = create_user(username="lecteur-a@test.fr", email="lecteur-a@test.fr")
    b = create_user(username="lecteur-b@test.fr", email="lecteur-b@test.fr")
    tracer(a, "PersonneVulnerable", nb=300)
    tracer(a, "Offer", nb=200)
    tracer(b, "User", nb=40)
    tracer(b, telecharge=True, objet_type="DocumentPCS")
    tracer(b, telecharge=True, objet_type="DocumentPCS")
    valeurs = _valeurs()
    assert valeurs["assista_securite_fiches_personnes_max_15m"] == 500
    assert valeurs["assista_securite_telechargements_max_15m"] == 2
    assert valeurs["assista_securite_requetes_max_15m"] == 3


@pytest.mark.django_db
def test_ce_qui_n_est_pas_une_personne_ni_recent_ni_humain_ne_compte_pas(tracer, create_user):
    a = create_user(username="lecteur-c@test.fr", email="lecteur-c@test.fr")
    tracer(a, "SalonMatrixEquipe", nb=5000)            # pas des personnes
    tracer(a, "User", nb=5000, il_y_a_minutes=30)      # hors du quart d'heure
    tracer(a, "User", nb=5000, compte_systeme=True)    # pont radio, satellite
    assert _valeurs()["assista_securite_fiches_personnes_max_15m"] == 0


@pytest.mark.django_db
def test_aucune_etiquette_ne_nomme_un_compte(tracer, create_user):
    tracer(create_user(username="lecteur-d@test.fr", email="lecteur-d@test.fr"), nb=10)
    for famille in SecuriteCollector().collect():
        for echantillon in famille.samples:
            assert echantillon.labels == {}
