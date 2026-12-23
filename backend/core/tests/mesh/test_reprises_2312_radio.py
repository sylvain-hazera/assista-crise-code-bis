"""Relecture du 22/12/2026, zone radio-sync, besoins serveur des ponts (23/12/2026) : `cle_pont`
rend la remise d'un message direct rejouable, `entendu_le` le date, et « chercher le doublon puis
créer » se fait sous un verrou par canal."""
import datetime

import pytest
from django.contrib.gis.geos import Point
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core.canaux_locaux import canaux_de_crise
from core.models import CompagnonMeshCore, Crisis, MessageCanalMeshCore, MessageCanalMeshtastic, MessageMeshLog


@pytest.fixture
def scene(db, create_user):
    crise = Crisis.objects.create(name="Crue reprise", type="INONDATION", location=Point(4.51, 45.47, srid=4326))
    mt, mc = canaux_de_crise(crise, "PROD")
    pont = APIClient()
    pont.force_authenticate(user=create_user(username="pont-reprise@assista-crise.local",
                                             email="pont-reprise@assista-crise.local", type="ADMIN"))
    radio = CompagnonMeshCore.objects.create(nom="Radio reprise", environment="PROD")
    return {"crise": crise, "mt": mt, "mc": mc, "pont": pont, "radio": radio}


def _canal(scene, url, canal, contenu, **extra):
    return scene["pont"].post(reverse(url), {"canal": str(canal.id), "direction": "ENTRANT", "contenu": contenu, **extra},
                              format="json")


@pytest.mark.django_db
class TestEntenduLe:
    def test_le_message_porte_l_heure_ou_la_radio_l_a_entendu(self, scene):
        il_y_a_une_heure = timezone.now() - datetime.timedelta(hours=1)
        r = _canal(scene, "messagecanalmeshcore-list", scene["mc"], "Léa: pont coupé",
                   entendu_le=il_y_a_une_heure.isoformat())
        assert r.status_code == 201, r.data
        message = MessageCanalMeshCore.objects.get(pk=r.data["id"])
        assert abs((message.date_creation - il_y_a_une_heure).total_seconds()) < 1

    def test_borne_a_sept_jours_et_jamais_dans_le_futur(self, scene):
        vieux = _canal(scene, "messagecanalmeshtastic-list", scene["mt"], "vieux", contact_node_num=1,
                       entendu_le=(timezone.now() - datetime.timedelta(days=30)).isoformat())
        futur = _canal(scene, "messagecanalmeshtastic-list", scene["mt"], "futur", contact_node_num=2,
                       entendu_le=(timezone.now() + datetime.timedelta(days=2)).isoformat())
        maintenant = timezone.now()
        date_vieux = MessageCanalMeshtastic.objects.get(pk=vieux.data["id"]).date_creation
        date_futur = MessageCanalMeshtastic.objects.get(pk=futur.data["id"]).date_creation
        assert datetime.timedelta(days=6, hours=23) < maintenant - date_vieux <= datetime.timedelta(days=7, minutes=1)
        assert date_futur <= maintenant

    def test_sans_entendu_le_rien_ne_change(self, scene):
        r = _canal(scene, "messagecanalmeshcore-list", scene["mc"], "Léa: rien")
        assert timezone.now() - MessageCanalMeshCore.objects.get(pk=r.data["id"]).date_creation < datetime.timedelta(minutes=1)


@pytest.mark.django_db
class TestClePont:
    def _dm(self, scene, contenu, **extra):
        return scene["pont"].post(reverse("messagemeshlog-list"), {
            "compagnon": str(scene["radio"].id), "direction": "ENTRANT", "contact_pubkey_hex": "ab12cd34ef56",
            "contenu": contenu, **extra}, format="json")

    def test_une_remise_rejouee_ne_double_pas_le_message_direct(self, scene):
        premier = self._dm(scene, "Bien reçu", cle_pont="dm:ab12cd34ef56:1764000000")
        rejeu = self._dm(scene, "Bien reçu", cle_pont="dm:ab12cd34ef56:1764000000")
        assert premier.status_code == 201, premier.data
        assert rejeu.status_code == 200 and rejeu.data["id"] == premier.data["id"]
        assert MessageMeshLog.objects.filter(contenu__isnull=False).count() == 1

    def test_deux_messages_distincts_restent_deux(self, scene):
        self._dm(scene, "Un", cle_pont="dm:ab12cd34ef56:1")
        self._dm(scene, "Deux", cle_pont="dm:ab12cd34ef56:2")
        self._dm(scene, "Trois")
        assert MessageMeshLog.objects.count() == 3


@pytest.mark.django_db
class TestVerrouParCanal:
    def test_chercher_puis_creer_passe_par_le_verrou_du_canal(self, scene, monkeypatch):
        from core import doublons_radio
        vus = []
        original = doublons_radio.verrouiller
        monkeypatch.setattr(doublons_radio, "verrouiller", lambda p, c: (vus.append((p, c.pk)), original(p, c)))
        _canal(scene, "messagecanalmeshcore-list", scene["mc"], "Léa: verrou")
        _canal(scene, "messagecanalmeshtastic-list", scene["mt"], "verrou", contact_node_num=3)
        assert vus[0] == ("MESHCORE", scene["mc"].pk) and ("MESHTASTIC", scene["mt"].pk) in vus
