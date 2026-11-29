"""Bilan par nœud MeshCore (29/11/2026) : santé dans le temps des companions et des
observateurs, trafic, nœuds entendus, traceroutes."""
import datetime

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core.ingestion_observateurs_meshcore import MessageObservateur, enregistrer_etat
from core.mesures_meshcore import enregistrer_mesure, valeurs_connues
from core.models import (
    CompagnonMeshCore, CompteurPaquetsMeshCore, ContactMeshCore, LiaisonMeshCore, MesureRadioMeshCore,
    NoeudPublicMeshCore, TracerouteMeshCore, UserRole,
)

CLE = "8e" * 32
OBS = "ab" * 32


@pytest.fixture
def sh3(db):
    return CompagnonMeshCore.objects.create(nom="FR40SAUG-SH3", connexion_type="TCP", tcp_host="10.0.0.1",
                                            pubkey_hex=CLE, dernier_etat="CONNECTE")


@pytest.fixture
def admin(create_user):
    client = APIClient()
    client.force_authenticate(user=create_user(username="bilan-mc@test.fr", email="bilan-mc@test.fr",
                                               type=UserRole.ADMINISTRATOR))
    return client


@pytest.fixture
def pont(create_user):
    compte = create_user(username="pont-bilan@assista-crise.local", email="pont-bilan@assista-crise.local", type="ADMIN")
    compte.compte_service_pont = True
    compte.save(update_fields=["compte_service_pont"])
    client = APIClient()
    client.force_authenticate(user=compte)
    return client


def test_valeurs_connues_lit_premier_niveau_sous_objets_et_texte():
    assert valeurs_connues({"battery_mv": "4100", "stats": {"noise_floor": -116, "packets_recv": 12, "sent": True},
                            "radio": {"last_snr": "7.5"}, "nom": "x"}) == {
        "batterie_mv": 4100, "bruit_de_fond": -116, "paquets_recus": 12, "dernier_snr": 7.5}
    assert valeurs_connues({"status": "online"}) == {}


@pytest.mark.django_db
def test_une_mesure_par_minute_au_plus_et_purge_a_30_jours():
    t = timezone.now()
    MesureRadioMeshCore.objects.create(pubkey_hex=CLE, source="COMPAGNON", horodatage=t - datetime.timedelta(days=31),
                                       batterie_mv=1)
    assert enregistrer_mesure(CLE, "COMPAGNON", {"battery_mv": 4100}, "PROD", t) is not None
    assert enregistrer_mesure(CLE, "COMPAGNON", {"battery_mv": 4101}, "PROD", t + datetime.timedelta(seconds=30)) is None
    assert enregistrer_mesure(CLE, "COMPAGNON", {"rien": 1}, "PROD", t + datetime.timedelta(minutes=5)) is None
    assert list(MesureRadioMeshCore.objects.values_list("batterie_mv", flat=True)) == [4100]


@pytest.mark.django_db
def test_l_etat_d_un_observateur_alimente_son_historique():
    enregistrer_etat(MessageObservateur("BOD", OBS, "status", {"origin": "Obs", "stats": {"noise_floor": -110}}))
    m = MesureRadioMeshCore.objects.get(pubkey_hex=OBS)
    assert (m.source, m.bruit_de_fond) == ("OBSERVATEUR", -110)


@pytest.mark.django_db
def test_statistiques_du_companion_reservees_au_pont(sh3, pont, create_user):
    """Comme les trames observées (EstComptePont) : un compte ordinaire ne fabrique pas de mesures."""
    url = reverse("compagnonmeshcore-rapporter-statistiques", args=[sh3.id])
    corps = {"battery_mv": 4157, "uptime_secs": 870, "noise_floor": -116, "tx_air_secs": 3, "recv": 5}
    ordinaire = APIClient()
    ordinaire.force_authenticate(user=create_user(username="ord-bilan@test.fr", email="ord-bilan@test.fr",
                                                  type=UserRole.SIMPLE_USER))
    assert ordinaire.post(url, corps, format="json").status_code == 403
    r = pont.post(url, corps, format="json")
    assert r.status_code == 200 and r.data == {"enregistree": True}
    m = MesureRadioMeshCore.objects.get(pubkey_hex=CLE)
    assert (m.source, m.batterie_mv, m.bruit_de_fond, m.paquets_recus) == ("COMPAGNON", 4157, -116, 5)


@pytest.mark.django_db
def test_bilan_d_un_companion(sh3, admin):
    t = timezone.now()
    for i, (air, recus) in enumerate([(0, 10), (30, 20), (60, 35)]):
        MesureRadioMeshCore.objects.create(pubkey_hex=CLE, source="COMPAGNON",
                                           horodatage=t - datetime.timedelta(minutes=10 * (2 - i)),
                                           batterie_mv=4100, bruit_de_fond=-115, antenne_tx_s=air, paquets_recus=recus)
    CompteurPaquetsMeshCore.objects.create(recepteur_pubkey_hex=CLE, heure=t.replace(minute=0, second=0, microsecond=0),
                                           type_paquet="ADVERT", nombre=7)
    NoeudPublicMeshCore.objects.create(instance="x", pubkey_hex="cd" * 32, nom="Rep Landes", role="repeater",
                                       date_import=t)
    LiaisonMeshCore.objects.create(emetteur_prefixe_hex="cdcdcdcd", prefixe_octets=4, recepteur_pubkey_hex=CLE,
                                   source="RF", snr=6.5, nombre=3, dernier_vu=t)
    ContactMeshCore.objects.create(compagnon=sh3, pubkey_hex="ef" * 32, nom="Relayé", type_contact="COMPANION",
                                   nombre_sauts=2, dernier_advert=t)
    TracerouteMeshCore.objects.create(compagnon=sh3, statut="TERMINE", date_reponse=t,
                                      chemin=[{"hash": "cd", "snr": 5.0}, {"snr": 6.0}])

    r = admin.get(reverse("tableau-radio-meshcore-noeud"), {"pubkey": CLE, "fenetre": "6h"})
    assert r.status_code == 200, r.data
    assert r.data["noeud"]["passerelle"]["etat"] == "CONNECTE" and r.data["noeud"]["observateur"] is None
    assert r.data["nombre_mesures"] == 3
    assert [p["v"] for p in r.data["series"]["batterie"]][-1] == 4.1
    assert sum(p["v"] for p in r.data["series"]["paquets_recus"]) == 25
    assert all(4.9 < p["v"] < 5.1 for p in r.data["series"]["antenne_tx"])  # 30 s sur 600 s
    assert r.data["types"] == [{"type": "ADVERT", "trames": 7}]
    direct, relaye = r.data["entendus"]
    assert (direct["nom"], direct["role"], direct["snr"], direct["receptions"]) == ("Rep Landes", "REPEATER", 6.5, 3)
    assert (relaye["nom"], relaye["snr"], relaye["sauts"]) == ("Relayé", None, 2)
    [tr] = r.data["traceroutes"]
    assert tr["sauts"][0] == {"hash": "cd", "snr": 5.0, "nom": "Rep Landes"}


@pytest.mark.django_db
def test_bilan_d_un_observateur_et_liste_des_noeuds(sh3, admin):
    enregistrer_etat(MessageObservateur("BOD", OBS, "status", {"origin": "Obs Porge", "battery_mv": 3900}))
    r = admin.get(reverse("tableau-radio-meshcore-noeud"), {"pubkey": OBS})
    assert r.status_code == 200
    assert r.data["noeud"]["observateur"]["iata"] == "BOD" and r.data["noeud"]["passerelle"] is None
    liste = admin.get(reverse("tableau-radio-meshcore")).data["noeuds_bilan"]
    assert [(n["nom"], n["passerelle"], n["observateur"]) for n in liste] == [
        ("FR40SAUG-SH3", True, False), ("Obs Porge", False, True)]


@pytest.mark.django_db
def test_bilan_cle_invalide_inconnue_ou_sans_acces(admin, create_user):
    url = reverse("tableau-radio-meshcore-noeud")
    assert admin.get(url, {"pubkey": "zz"}).status_code == 400
    assert admin.get(url, {"pubkey": "12" * 32}).status_code == 404
    citoyen = APIClient()
    citoyen.force_authenticate(user=create_user(username="cit-bilan@test.fr", email="cit-bilan@test.fr",
                                                type=UserRole.SIMPLE_USER))
    assert citoyen.get(url, {"pubkey": CLE}).status_code == 403
