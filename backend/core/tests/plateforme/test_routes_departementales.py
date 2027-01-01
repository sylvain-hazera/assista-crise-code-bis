"""Routes départementales publiées par la Gironde (01/01/2027) : lecture, emplacement, garde-fous."""
import json

import pytest
import requests
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from core import routes_departementales as rd, trafic_routier
from core.models import Commune, EvenementRoutier

PAGE = """<html><body><h1>Inforoutes, les travaux sur nos routes</h1>
<p>Tempête Eric&nbsp;<br>1er janvier 2027, à 15h<br></p><ul class="tuile">
<li><strong>Cadillac – D230 </strong>: chaussée inondée, balisage en place.</li>
<li><strong>Capian – D140</strong> : route barrée en raison d'une inondation. Balisage en place.</li>
<li><strong>Ville Inconnue – D9</strong> : route barrée.</li>
<li><strong>Lanton – D3</strong> : route rouverte à la circulation.</li></ul>
<p>Travaux du 9 novembre 2027, à 8h</p><ul><li>Un autre sujet</li></ul></body></html>"""


@pytest.fixture
def gironde(db, monkeypatch):
    cache.clear()
    for code, nom, lat, lon in (("33081", "Cadillac-sur-Garonne", 44.64, -0.32), ("33082", "Cadillac-en-Fronsadais", 44.99, -0.36),
                                ("33093", "Capian", 44.71, -0.33), ("33229", "Lanton", 44.7, -1.03)):
        Commune.objects.update_or_create(code=code, defaults={
            "nom": nom, "departement_code": "33", "centre_latitude": lat, "centre_longitude": lon})
    traces = {"D230": ("33081", [[-0.30, 44.63, 1], [-0.31, 44.64, 1], [-0.32, 44.65, 1]])}

    class Reponse:
        def __init__(self, route):
            code, points = traces.get(route, (None, []))
            self.corps = {"features": [{"properties": {"insee_commune_gauche": code, "insee_commune_droite": "33999"},
                                        "geometry": {"coordinates": points}}] if code else []}

        def raise_for_status(self):
            pass

        def json(self):
            return json.loads(json.dumps(self.corps))

    monkeypatch.setattr(rd.requests, "get", lambda url, params=None, **k: Reponse(params["CQL_FILTER"].split("'")[1]))
    yield
    cache.clear()


def test_lecture_de_la_page():
    publie_le, lignes = rd.analyser(PAGE)
    assert timezone.localtime(publie_le).strftime("%d/%m/%Y %H:%M") == "01/01/2027 15:00"
    assert [(ligne["lieu"], ligne["route"]) for ligne in lignes] == [
        ("Cadillac", "D230"), ("Capian", "D140"), ("Ville Inconnue", "D9"), ("Lanton", "D3")]


@pytest.mark.parametrize("texte, attendu", [
    ("route barrée en raison d'une inondation, déviation mise en place.", ("FERMETURE", ["Route barrée", "Inondation", "Déviation"])),
    ("chaussée inondée, signalisation du danger", ("OBSTACLE", ["Inondation"])),
    ("arbre sur la chaussée.", ("OBSTACLE", ["Arbre"])),
    ("circulation alternée en raison d'un arbre tombé", ("CONDITIONS", ["Arbre", "Circulation alternée"])),
    ("route rouverte", None), ("la route n'est plus barrée", None)])
def test_classement(texte, attendu):
    assert rd.classer(texte) == attendu


def test_une_page_qui_change_de_forme_echoue():
    with pytest.raises(ValueError):
        rd.analyser("<h1>Inforoutes</h1><p>La D115 : route barrée à Lignan</p>")
    with pytest.raises(ValueError):
        rd.analyser("<h1>Page en maintenance</h1>")
    assert rd.analyser("<h1>Inforoutes</h1><p>Travaux en cours</p>") == (None, [])


def test_la_route_designe_la_bonne_commune(gironde):
    ecrites, perdues = rd.enregistrer(rd.GIRONDE, *rd.analyser(PAGE))
    assert ecrites == 2 and perdues == ["Ville Inconnue - D9"]
    cadillac = EvenementRoutier.objects.get(route="D230")
    assert cadillac.commune_nom == "Cadillac-sur-Garonne" and (cadillac.location.x, cadillac.location.y) == (-0.31, 44.64)
    assert EvenementRoutier.objects.get(route="D140").localisation == rd.CENTRE


def test_ign_muet_centre_de_la_commune(gironde, monkeypatch):
    def panne(*a, **k):
        raise requests.ConnectionError("muet")
    monkeypatch.setattr(rd.requests, "get", panne)
    communes = list(Commune.objects.filter(departement_code="33"))
    assert rd.situer("Capian", "D140", communes)[3] == rd.CENTRE
    assert rd.situer("Cadillac", "D230", communes) is None        # deux communes possibles : on ne devine pas


def test_les_deux_releves_ne_s_effacent_pas(gironde):
    rd.enregistrer(rd.GIRONDE, *rd.analyser(PAGE))
    national = {"reference": "s1", "categorie": "ACCIDENT", "natures": [], "location": EvenementRoutier.objects.first().location}
    trafic_routier.enregistrer([national])
    assert EvenementRoutier.objects.count() == 3
    rd.enregistrer(rd.GIRONDE, None, [])
    assert list(EvenementRoutier.objects.values_list("reference", flat=True)) == ["s1"]


def test_l_ecran_recoit_la_source_et_son_heure(gironde):
    rd.enregistrer(rd.GIRONDE, *rd.analyser(PAGE))
    corps = APIClient().get("/api/evenements-routiers/?lat=44.7&lon=-0.33&rayon_km=20").json()
    (page,) = corps["departementales"]
    assert page["departement"] == "33" and page["perime"] is True and page["sans_position"] == ["Ville Inconnue - D9"]
    assert page["publie_le"].startswith("2027-01-01T") and {r["route"] for r in corps["resultats"]} == {"D230", "D140"}
    assert APIClient().get("/api/evenements-routiers/?lat=45.5&lon=4.5&rayon_km=20").json()["departementales"] == []
