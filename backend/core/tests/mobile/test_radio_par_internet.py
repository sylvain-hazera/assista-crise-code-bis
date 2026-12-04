"""Messages de canal reçus par Internet, remis à la messagerie radio de l'APK (04/12/2026,
core/views_application.py, RadioParInternetView).

Ce que ces tests verrouillent :
1. Seulement les messages ENTRANTS des canaux nommés par la tablette, du plus ancien au plus récent.
2. Jamais un canal d'équipe ni le canal d'une autre institution.
3. `depuis_ms` ne rend que la suite ; la fenêtre s'arrête à 24 h.
4. Meshtastic : l'émetteur « !1a2b3c4d » et son nom quand le serveur le connaît.
5. Réservé aux comptes institutionnels.
"""
import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import (
    CanalMeshCore, CanalMeshtastic, CompagnonMeshtastic, ContactMeshtastic, DirectionMessageMesh, Institution, InstitutionType,
    MessageCanalMeshCore, MessageCanalMeshtastic, Team,
)

URL = "/api/radio-par-internet/"


@pytest.fixture
def mairie(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE_RPI", defaults={"libelle": "Mairie"})
    return Institution.objects.create(nom="Mairie RPI", type=itype, commune_code="38185")


@pytest.fixture
def autre(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE_RPI", defaults={"libelle": "Mairie"})
    return Institution.objects.create(nom="Autre RPI", type=itype, commune_code="38000")


@pytest.fixture
def agent(create_user, mairie):
    u = create_user(username="agent@rpi.fr", email="agent@rpi.fr", type="AUT_LOCALE")
    u.institution = mairie
    u.save()
    return u


def _client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def _entrant(canal, texte, num=None, il_y_a=None):
    m = MessageCanalMeshtastic.objects.create(canal=canal, direction=DirectionMessageMesh.ENTRANT,
                                              contenu=texte, contact_node_num=num)
    if il_y_a is not None:
        MessageCanalMeshtastic.objects.filter(pk=m.pk).update(date_creation=timezone.now() - il_y_a)
    return m


def _lire(client, **params):
    r = client.get(URL, {"protocole": "MESHTASTIC", **params})
    assert r.status_code == 200, r.content
    return r.json()


def test_messages_entrants_des_canaux_nommes(agent):
    blabla = CanalMeshtastic.objects.create(nom="Fr_BlaBla")
    tech = CanalMeshtastic.objects.create(nom="Fr_Tech")
    _entrant(blabla, "Oui le 23", num=0x6057CE70, il_y_a=datetime.timedelta(minutes=5))
    _entrant(blabla, "Plus récent", il_y_a=datetime.timedelta(minutes=1))
    _entrant(tech, "Pas demandé")
    MessageCanalMeshtastic.objects.create(canal=blabla, direction=DirectionMessageMesh.SORTANT, contenu="Le mien")
    compagnon = CompagnonMeshtastic.objects.create(nom="Passerelle RPI", node_num=0x11112222)
    ContactMeshtastic.objects.create(compagnon=compagnon, node_num=0x6057CE70, long_name="Radio bureau")

    rep = _lire(_client(agent), canaux="fr_blabla")
    assert [m["texte"] for m in rep["messages"]] == ["Oui le 23", "Plus récent"]
    premier = rep["messages"][0]
    assert premier["canal"] == "Fr_BlaBla"
    assert premier["de"] == "!6057ce70"
    assert premier["auteur"] == "Radio bureau"
    assert rep["messages"][1]["de"] is None
    assert rep["maintenant_ms"] >= premier["recu_le_ms"]


def test_jamais_un_canal_d_equipe_ni_d_une_autre_institution(agent, autre, mairie):
    equipe = Team.objects.create(name="Equipe RPI", institution=mairie)
    _entrant(CanalMeshtastic.objects.create(nom="Equipe1", equipe=equipe), "équipe")
    _entrant(CanalMeshtastic.objects.create(nom="Voisin", institution=autre), "voisin")
    _entrant(CanalMeshtastic.objects.create(nom="Commune", institution=mairie), "commune")
    rep = _lire(_client(agent), canaux="Equipe1,Voisin,Commune")
    assert [m["texte"] for m in rep["messages"]] == ["commune"]


def test_depuis_et_fenetre(agent):
    canal = CanalMeshtastic.objects.create(nom="Fr_Tech")
    _entrant(canal, "trop vieux", il_y_a=datetime.timedelta(hours=30))
    vu = _entrant(canal, "déjà vu", il_y_a=datetime.timedelta(minutes=10))
    _entrant(canal, "nouveau", il_y_a=datetime.timedelta(minutes=2))
    client = _client(agent)
    assert [m["texte"] for m in _lire(client, canaux="Fr_Tech")["messages"]] == ["déjà vu", "nouveau"]
    vu.refresh_from_db()
    depuis = int(vu.date_creation.timestamp() * 1000) + 1
    assert [m["texte"] for m in _lire(client, canaux="Fr_Tech", depuis_ms=depuis)["messages"]] == ["nouveau"]


def test_meshcore(agent):
    canal = CanalMeshCore.objects.create(nom="Public")
    MessageCanalMeshCore.objects.create(canal=canal, direction=DirectionMessageMesh.ENTRANT, contenu="Léa: test")
    rep = _client(agent).get(URL, {"protocole": "MESHCORE", "canaux": "Public"}).json()
    assert rep["messages"][0]["texte"] == "Léa: test"
    assert rep["messages"][0]["de"] is None


def test_reserve_aux_institutionnels(create_user, db):
    citoyen = create_user(username="c@rpi.fr", email="c@rpi.fr", type="CITIZEN")
    assert _client(citoyen).get(URL, {"protocole": "MESHTASTIC", "canaux": "Fr_Tech"}).status_code == 403
    assert APIClient().get(URL).status_code == 401
