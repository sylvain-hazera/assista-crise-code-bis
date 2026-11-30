"""Le jeton d'accès du satellite auprès du central, gardé en mémoire (core/jeton_central.py,
30/11/2026) : une connexion par heure au lieu d'une par passage de synchronisation."""
import pytest
import requests

from core import jeton_central


class Reponse:
    def __init__(self, donnees=None, statut=200):
        self._donnees, self.status_code = donnees or {}, statut

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)

    def json(self):
        return self._donnees


@pytest.fixture
def connexions(monkeypatch):
    appels = []

    def poster(url, json=None, timeout=None):
        appels.append(url)
        return Reponse({"access": f"jeton-{len(appels)}"})
    monkeypatch.setattr(jeton_central.requests, "post", poster)
    return appels


def test_le_jeton_sert_jusqu_a_cinquante_minutes(connexions):
    t = {"s": 0.0}
    compte = jeton_central.JetonCentral("https://central.test/", "sat@exemple.fr", "x", horloge=lambda: t["s"])
    assert compte.jeton() == "jeton-1"
    t["s"] = jeton_central.DUREE_DE_VIE_S - 1
    assert compte.jeton() == "jeton-1"
    t["s"] = jeton_central.DUREE_DE_VIE_S
    assert compte.jeton() == "jeton-2"
    assert connexions == ["https://central.test/api/token/"] * 2


def test_un_refus_401_fait_oublier_le_jeton_les_autres_erreurs_non(connexions):
    compte = jeton_central.JetonCentral("https://central.test", "sat@exemple.fr", "x")
    compte.jeton()
    compte.oublier_si_refuse(requests.HTTPError(response=Reponse(statut=503)))
    compte.oublier_si_refuse(requests.ConnectionError("coupé"))
    compte.jeton()
    assert len(connexions) == 1
    compte.oublier_si_refuse(requests.HTTPError(response=Reponse(statut=401)))
    assert compte.jeton() == "jeton-2"


def test_le_meme_compte_garde_le_meme_jeton_tout_au_long_du_processus(connexions):
    jeton_central.pour("https://central.test", "sat@exemple.fr", "x").jeton()
    jeton_central.pour("https://central.test/", "sat@exemple.fr", "x").jeton()
    assert len(connexions) == 1
    # Mot de passe changé (nouvelle installation) : on ne garde pas l'ancien jeton.
    jeton_central.pour("https://central.test", "sat@exemple.fr", "y").jeton()
    assert len(connexions) == 2


def test_la_boucle_survit_a_un_passage_en_echec(monkeypatch):
    passages = []

    class Commande(jeton_central.CommandeEnBoucle):
        def un_passage(self, *a, **k):
            passages.append(1)
            if len(passages) == 1:
                raise RuntimeError("panne simulée")
            if len(passages) == 3:
                raise KeyboardInterrupt  # fin du test

    monkeypatch.setattr(jeton_central.time, "sleep", lambda s: None)
    monkeypatch.setattr("django.db.close_old_connections", lambda: None)
    with pytest.raises(KeyboardInterrupt):
        Commande().handle(boucle=30)
    assert len(passages) == 3


def test_sans_boucle_un_seul_passage():
    passages = []

    class Commande(jeton_central.CommandeEnBoucle):
        def un_passage(self, *a, **k):
            passages.append(1)

    Commande().handle(boucle=0)
    assert passages == [1]
