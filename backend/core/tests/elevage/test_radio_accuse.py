"""Code unique et accusé du serveur pour les envois radio (12/12/2026, décision de Sylvain) :
accusé reçu, c'est réglé ; pas d'accusé, le téléphone renvoie en 4G avec le même code et le
serveur dédoublonne."""
from unittest import mock

import pytest
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from rest_framework.test import APIClient

from core import messages_terrain as mt
from core.models import (
    CanalMeshCore, CanalMeshtastic, Crisis, MessageCanalMeshCore, MessageCanalMeshtastic, MessageTerrain,
    SignalementAnimaux, Team, User,
)

A = "29026"
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")


@pytest.fixture(autouse=True)
def geo():
    cache.clear()
    with mock.patch("core.geo_lookup.commune_code_from_point", return_value=A), \
            mock.patch("core.geo_lookup.commune_secteur_codes", return_value={}), \
            mock.patch("core.notifications_application.prevenir"):
        yield


@pytest.fixture
def radio(db):
    intervenant = User.objects.create_user(username="radio-ani@test.fr", email="radio-ani@test.fr", password="x",
                                           type="UTIL_SIMPLE")
    equipe = Team.objects.create(name="Équipe Aulne", environment="PROD")
    equipe.members.add(intervenant)
    crise = Crisis.objects.create(name="Tempête", type="TEMPETE", location=Point(-3.8, 48.2, srid=4326), zone_communes=[A])
    pont = User.objects.create_user(username="pont-ani@test.fr", email="pont-ani@test.fr", password="x", type="ADMIN")
    return dict(intervenant=intervenant, equipe=equipe, crise=crise, pont=pont)


def _client(u):
    c = APIClient()
    c.force_authenticate(user=u)
    return c


def _etiquette(user, ident="c0ffee", corps="DV·EQ 3 48.19000,-3.98000 route"):
    return f"SH1: ⚑ANI ------.{user.id.hex[:6]}.{ident} {corps}"


@pytest.mark.django_db
class TestAccuseDuServeur:

    def test_l_etiquette_entendue_recoit_son_accuse_sur_le_meme_canal(self, radio):
        canal = CanalMeshCore.objects.create(nom="AC-AULNE", environment="PROD")
        r = _client(radio["pont"]).post(reverse("messagecanalmeshcore-list"), {
            "canal": canal.id, "direction": "ENTRANT", "contenu": _etiquette(radio["intervenant"])}, format="json")
        assert r.status_code in (200, 201), r.data
        accuse = MessageCanalMeshCore.objects.get(canal=canal, direction="SORTANT")
        assert accuse.contenu == "✓ A-c0ffee" and mt.lire_accuse_serveur("Assista: " + accuse.contenu) == "c0ffee"
        s = SignalementAnimaux.objects.get()
        assert (s.signale_par, s.identifiant_client, s.crise) == (radio["intervenant"], "c0ffee", radio["crise"])

    def test_entendu_par_deux_passerelles_un_seul_accuse(self, radio):
        canal = CanalMeshtastic.objects.create(nom="AC-AULNE", environment="PROD")
        for _ in range(2):
            _client(radio["pont"]).post(reverse("messagecanalmeshtastic-list"), {
                "canal": canal.id, "direction": "ENTRANT", "contenu": _etiquette(radio["intervenant"])}, format="json")
        assert MessageCanalMeshtastic.objects.filter(canal=canal, direction="SORTANT").count() == 1
        assert SignalementAnimaux.objects.count() == 1

    def test_pas_d_accuse_pour_un_inconnu(self, radio):
        canal = CanalMeshCore.objects.create(nom="AC-AULNE", environment="PROD")
        _client(radio["pont"]).post(reverse("messagecanalmeshcore-list"), {
            "canal": canal.id, "direction": "ENTRANT", "contenu": "SH1: ⚑ANI ------.ffffff.c0ffee DV·EQ 3"}, format="json")
        assert not MessageCanalMeshCore.objects.filter(direction="SORTANT").exists()

    def test_hors_mission_un_debut_d_identifiant_ambigu_n_est_pas_devine(self, radio):
        assert mt.auteur_hors_mission(radio["intervenant"].id.hex[:6]) == radio["intervenant"]
        assert mt.auteur_hors_mission("zzzzzz") is None


@pytest.mark.django_db
class TestDedoublonnage:

    def test_radio_puis_4g_le_meme_signalement_et_la_photo_arrive(self, radio):
        mt.depuis_radio(_etiquette(radio["intervenant"]), "MESHCORE")
        r = _client(radio["intervenant"]).post("/api/animaux/signalements/", {
            "type_signalement": "DIVAGANT", "espece": "EQUIDES", "nombre": 3, "latitude": 48.19, "longitude": -3.98,
            "identifiant_client": "c0ffee", "photo": SimpleUploadedFile("a.png", PNG, content_type="image/png")},
            format="multipart")
        assert r.status_code == 200, r.data
        s = SignalementAnimaux.objects.get()
        assert bool(s.photo)

    def test_4g_puis_radio_pas_de_doublon(self, radio):
        r = _client(radio["intervenant"]).post("/api/animaux/signalements/", {
            "type_signalement": "DIVAGANT", "espece": "EQUIDES", "nombre": 3, "latitude": 48.19, "longitude": -3.98,
            "identifiant_client": "c0ffee"}, format="multipart")
        assert r.status_code == 201, r.data
        mt.depuis_radio(_etiquette(radio["intervenant"]), "MESHCORE")
        assert SignalementAnimaux.objects.count() == 1

    def test_4g_renvoye_deux_fois_pas_de_doublon(self, radio):
        donnees = {"type_signalement": "MORT", "espece": "OVINS", "nombre": 2, "latitude": 48.19, "longitude": -3.98,
                   "identifiant_client": "beef01"}
        c = _client(radio["intervenant"])
        assert c.post("/api/animaux/signalements/", donnees, format="multipart").status_code == 201
        assert c.post("/api/animaux/signalements/", donnees, format="multipart").status_code == 200
        assert SignalementAnimaux.objects.count() == 1

    def test_le_meme_code_chez_deux_personnes_fait_deux_signalements(self, radio):
        autre = User.objects.create_user(username="autre-ani@test.fr", email="autre-ani@test.fr", password="x")
        donnees = {"type_signalement": "MORT", "espece": "OVINS", "nombre": 2, "latitude": 48.19, "longitude": -3.98,
                   "identifiant_client": "beef01"}
        _client(radio["intervenant"]).post("/api/animaux/signalements/", donnees, format="multipart")
        _client(autre).post("/api/animaux/signalements/", donnees, format="multipart")
        assert SignalementAnimaux.objects.count() == 2

    def test_un_message_de_terrain_par_radio_puis_4g_reste_unique(self, radio):
        mt.depuis_radio(_etiquette(radio["intervenant"]), "MESHCORE")
        mt.enregistrer(radio["intervenant"], None, "ANIMAUX", texte="DV·EQ 3 48.19000,-3.98000 route",
                       identifiant_client="c0ffee")
        assert MessageTerrain.objects.count() == 1 and SignalementAnimaux.objects.count() == 1
