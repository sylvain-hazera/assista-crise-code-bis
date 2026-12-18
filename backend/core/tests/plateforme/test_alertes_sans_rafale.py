"""Alertes sans rafale (18/12/2026) : SH3, tenue par le satellite de BURDIGALA, décrochait toutes
les 30 s et faisait sonner les administrateurs chaque minute. Et « Tout marquer comme lu »."""
import logging

import pytest
from rest_framework.test import APIClient

from core import une_fois
from core.models import CompagnonMeshCore, Notification
from core.views import _alerter_panne_companion


@pytest.fixture(autouse=True)
def cache_local(monkeypatch):
    """Sans Redis dans les tests : le repli sur le cache du processus, vidé à chaque test."""
    from django.core.cache import cache

    monkeypatch.setattr(une_fois, "_redis", lambda: None)
    cache.clear()


@pytest.mark.django_db
def test_une_passerelle_qui_decroche_en_boucle_n_est_signalee_qu_une_fois(caplog):
    sh3 = CompagnonMeshCore.objects.create(nom="FR40SAUG-SH3", connexion_type="TCP", tcp_host="10.0.0.48")
    with caplog.at_level(logging.INFO, logger="core.views"):
        for _ in range(5):
            _alerter_panne_companion(None, sh3, True)
            _alerter_panne_companion(None, sh3, False)
    erreurs = [r for r in caplog.records if r.levelno >= logging.ERROR and r.name == "core.views"]
    assert len(erreurs) == 1 and "hors ligne" in erreurs[0].getMessage()
    retours = [r for r in caplog.records if "de nouveau connecté" in r.getMessage()]
    assert len(retours) == 1


@pytest.mark.django_db
def test_un_retour_sans_coupure_signalee_ne_dit_rien(caplog):
    sh3 = CompagnonMeshCore.objects.create(nom="SH3-bis", connexion_type="TCP", tcp_host="10.0.0.49")
    with caplog.at_level(logging.INFO, logger="core.views"):
        _alerter_panne_companion(None, sh3, False)
    assert not [r for r in caplog.records if "de nouveau connecté" in r.getMessage()]


def test_le_garde_fou_des_erreurs_est_commun():
    from core.logging_handlers import _autorise

    assert _autorise("meme-message") is True
    assert _autorise("meme-message") is False


@pytest.mark.django_db
def test_tout_marquer_comme_lu(create_user):
    moi = create_user(username="moi-notifs@x.fr", email="moi-notifs@x.fr", type="ADMIN")
    autre = create_user(username="autre-notifs@x.fr", email="autre-notifs@x.fr", type="ADMIN")
    for i in range(3):
        Notification.objects.create(utilisateur=moi, titre=f"n{i}", message="")
    Notification.objects.create(utilisateur=autre, titre="autre", message="")
    client = APIClient()
    client.force_authenticate(moi)
    r = client.post("/api/notifications/tout-lire/")
    assert r.status_code == 200 and r.json() == {"lues": 3}
    assert not Notification.objects.filter(utilisateur=moi, lu=False).exists()
    assert Notification.objects.filter(utilisateur=autre, lu=False).count() == 1
