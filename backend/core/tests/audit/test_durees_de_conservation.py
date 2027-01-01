"""Durées de conservation validées le 01/01/2027 : six mois pour les traces des personnes et les
notifications, trente jours pour les traces de machines, la radio publique et les positions."""
from datetime import timedelta
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.core.management import call_command
from django.utils import timezone

from core.models import (
    AuditAction, AuditLog, CanalMeshtastic, Crisis, HistoriquePositionUtilisateur, MessageCanalMeshtastic,
    Notification, NotificationApplication,
)

pytestmark = pytest.mark.django_db


def _vieillir(objet, champ, jours):
    type(objet).objects.filter(pk=objet.pk).update(**{champ: timezone.now() - timedelta(days=jours)})
    return objet


@pytest.fixture
def personne():
    return get_user_model().objects.create_user(username="personne@essai.exemple", email="personne@essai.exemple", password="x")


class TestMainCourante:

    def _trace(self, jours, code="CREATION", **champs):
        champs = {"objet_type": "Dossier", "succes": True, **champs}
        return _vieillir(AuditLog.objects.create(action=AuditAction.objects.get(code=code), **champs), "date_action", jours)

    def test_six_mois_pour_les_personnes_trente_jours_pour_les_machines(self, personne):
        gardees = {self._trace(45, utilisateur=personne).pk, self._trace(45, "LECTURE", utilisateur=personne).pk,
                   self._trace(45).pk, self._trace(10, compte_systeme=True).pk}
        self._trace(200, utilisateur=personne)
        self._trace(45, compte_systeme=True)
        self._trace(45, utilisateur=personne, objet_type="relais_serie")
        self._trace(45, "LECTURE", objet_type="branding")

        call_command("purge_audit_logs", "--dry-run", stdout=StringIO())
        assert AuditLog.objects.count() == 8
        call_command("purge_audit_logs", stdout=StringIO())

        assert set(AuditLog.objects.values_list("pk", flat=True)) == gardees


class TestMessagesEtPositions:

    def test_rien_de_radio_ni_de_position_sans_le_demander(self, personne):
        canal = CanalMeshtastic.objects.create(nom="Fr_Essai")
        _vieillir(MessageCanalMeshtastic.objects.create(canal=canal, direction="ENTRANT", contenu="x"), "date_creation", 90)
        _vieillir(NotificationApplication.objects.create(utilisateur=personne, genre="INFORMATION", titre="t"), "date_creation", 200)
        recente = _vieillir(NotificationApplication.objects.create(utilisateur=personne, genre="INFORMATION", titre="t"), "date_creation", 90)

        call_command("purger_messages_anciens", stdout=StringIO())

        assert MessageCanalMeshtastic.objects.count() == 1
        assert list(NotificationApplication.objects.all()) == [recente] and Notification.objects.count() == 0

    def test_seuls_les_messages_publics_recus_partent(self):
        def message(direction="ENTRANT", jours=45, **canal):
            c = CanalMeshtastic.objects.create(nom=f"C{CanalMeshtastic.objects.count()}", **canal)
            return _vieillir(MessageCanalMeshtastic.objects.create(canal=c, direction=direction, contenu="x"), "date_creation", jours)
        crise = Crisis.objects.create(name="Essai", location=Point(-0.57, 44.84, srid=4326))
        gardes = {message("SORTANT").pk, message(jours=10).pk, message(crise=crise).pk}
        message()

        call_command("purger_messages_anciens", "--radio", "--dry-run", stdout=StringIO())
        assert MessageCanalMeshtastic.objects.count() == 4
        call_command("purger_messages_anciens", "--radio", stdout=StringIO())

        assert set(MessageCanalMeshtastic.objects.values_list("pk", flat=True)) == gardes
