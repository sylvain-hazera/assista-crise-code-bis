"""APK pilotage (01/12/2026) : jamais publique, servie par le proxy après contrôle d'accès."""
import json

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core import views_applications


@pytest.fixture
def publiee(tmp_path, monkeypatch):
    (tmp_path / "assista-crise-pilotage.apk").write_bytes(b"PK-ac")
    (tmp_path / "reserve-resilience-pilotage.apk").write_bytes(b"PK-rr")
    (tmp_path / "version.json").write_text(json.dumps({
        "version": "0.1.0", "code": 1, "date": "2026-12-01T20:00:00Z",
        "applications": {
            "assista-crise": {"fichier": "assista-crise-pilotage.apk", "taille": 5, "sha256": "aa"},
            "reserve-resilience": {"fichier": "reserve-resilience-pilotage.apk", "taille": 5, "sha256": "bb"},
        }}), encoding="utf-8")
    monkeypatch.setattr(views_applications, "DOSSIER", tmp_path)
    return tmp_path


def _client(user=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user=user)
    return c


@pytest.mark.django_db
def test_refusee_sans_compte_et_aux_citoyens(create_user, publiee):
    citoyen = create_user(email="c@exemple.fr", username="c@exemple.fr", type="CITOYEN")
    for c in (_client(), _client(citoyen)):
        assert c.get(reverse("application_pilotage")).status_code in (401, 403)
        assert c.get(reverse("application_pilotage_telecharger")).status_code in (401, 403)


@pytest.mark.django_db
def test_institutionnel_recoit_la_version_et_le_fichier_de_sa_marque(create_user, publiee):
    agent = create_user(email="agent@exemple.fr", username="agent@exemple.fr", type="AUT_LOCALE")
    c = _client(agent)
    v = c.get(reverse("application_pilotage"), HTTP_HOST="www.assista-crise.fr")
    assert v.status_code == 200 and v.data["version"] == "0.1.0" and v.data["marque"] == "assista-crise"
    t = c.get(reverse("application_pilotage_telecharger"), HTTP_HOST="www.assista-crise.fr")
    assert t.status_code == 200
    assert t["X-Accel-Redirect"] == "/apk-pilotage-interne/assista-crise-pilotage.apk"
    rr = c.get(reverse("application_pilotage_telecharger"), HTTP_HOST="app.reserve-resilience.org")
    assert rr["X-Accel-Redirect"] == "/apk-pilotage-interne/reserve-resilience-pilotage.apk"


@pytest.mark.django_db
def test_rien_de_publie(create_user, tmp_path, monkeypatch):
    monkeypatch.setattr(views_applications, "DOSSIER", tmp_path)
    agent = create_user(email="agent2@exemple.fr", username="agent2@exemple.fr", type="AUT_LOCALE")
    assert _client(agent).get(reverse("application_pilotage")).status_code == 404


@pytest.mark.django_db
def test_un_nom_de_fichier_douteux_est_refuse(create_user, publiee):
    (publiee / "version.json").write_text(json.dumps({"version": "x", "applications": {
        "assista-crise": {"fichier": "../secrets.env"}}}), encoding="utf-8")
    agent = create_user(email="agent3@exemple.fr", username="agent3@exemple.fr", type="AUT_LOCALE")
    assert _client(agent).get(reverse("application_pilotage_telecharger"), HTTP_HOST="www.assista-crise.fr").status_code == 404
