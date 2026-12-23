"""Cellule de crise : une crise d'essai n'écrit pas aux partenaires, et les heures des documents
sont celles de la collectivité, pas celles du serveur (22/12/2026)."""
import datetime

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from core import documents_cellule
from core.heure_locale import heure_pour
from core.models import Crisis, Institution, InterlocuteurAlertePCS, PointSituation
from core.tests.pilotage.test_cellule_guides import _client, _journal, cellule  # noqa: F401


def _point_diffuse(cellule):  # noqa: F811
    client = _client(cellule["maire"])
    r = client.post(reverse("cellule-point-list"), {"crise": str(cellule["crise"].id), "situation": "Eau à 1,20 m rue Basse"},
                    format="json")
    assert r.status_code in (200, 201), r.data
    return client, r.data


@pytest.mark.django_db
def test_le_compte_rendu_d_une_crise_d_essai_revient_a_son_auteur(cellule):  # noqa: F811
    Crisis.objects.filter(pk=cellule["crise"].pk).update(essai=True)
    client, point = _point_diffuse(cellule)
    prefecture = InterlocuteurAlertePCS.objects.create(nom="SIDPC", organisme="Préfecture", categorie="PREFECTURE",
                                                       mode_alerte="EMAIL", email="sidpc@prefecture.invalid")
    prefecture.institutions.add(cellule["mairie"])
    mail.outbox.clear()
    r = client.post(reverse("cellule-compte-rendu-envoyer", args=[point["id"]]),
                    {"destinataires": [str(prefecture.id)]}, format="json")
    assert r.status_code == 200, r.data
    assert [m.to for m in mail.outbox] == [["maire-gd@test.fr"]]
    assert mail.outbox[0].subject.startswith("[EXERCICE]") and "n'a PAS été envoyé" in mail.outbox[0].body
    assert any("[EXERCICE]" in e.contenu and "envoi retenu" in e.contenu for e in _journal(cellule))


@pytest.mark.django_db
class TestHeureDeLaCollectivite:
    """La mairie est à La Réunion (UTC+4) : rien ne s'écrit à l'heure de Paris."""

    @pytest.fixture
    def a_la_reunion(self, cellule):  # noqa: F811
        Institution.objects.filter(pk=cellule["mairie"].pk).update(departement_code="974")
        cellule["mairie"].refresh_from_db()
        return cellule

    def test_la_saisine_fr_alert(self, a_la_reunion):
        maintenant = timezone.now()
        apercu = _client(a_la_reunion["maire"]).get(reverse("cellule-fr-alert-apercu"),
                                                    {"crise": str(a_la_reunion["crise"].id)}).data
        attendues = {heure_pour(maintenant + datetime.timedelta(minutes=m), "%d/%m/%Y %H:%M",
                                departement="974", mention=False) for m in (0, 1)}
        assert apercu["saisine_le"] in attendues

    def test_la_demande_envoyee_s_inscrit_a_l_heure_locale(self, a_la_reunion):
        r = _client(a_la_reunion["maire"]).post(reverse("cellule-fr-alert-envoyee"), {
            "crise": str(a_la_reunion["crise"].id), "le": "2026-12-20T08:12:00+00:00"}, format="json")
        assert r.status_code == 200, r.data
        assert any("à 12:12." in e.contenu for e in _journal(a_la_reunion))

    def test_le_compte_rendu_dit_son_fuseau(self, a_la_reunion):
        _client_, point = _point_diffuse(a_la_reunion)
        instant = datetime.datetime(2026, 12, 20, 8, 12, tzinfo=datetime.timezone.utc)
        PointSituation.objects.filter(pk=point["id"]).update(diffuse_le=instant)
        objet = PointSituation.objects.get(pk=point["id"])
        message = documents_cellule.message_compte_rendu(objet, a_la_reunion["mairie"])
        assert "20/12/2026 12:12 (heure de La Réunion, UTC+4)" in message

    def test_en_metropole_rien_ne_change(self, cellule):  # noqa: F811
        instant = datetime.datetime(2026, 12, 20, 8, 12, tzinfo=datetime.timezone.utc)
        assert documents_cellule._local(instant, institution=cellule["mairie"]) == "20/12/2026 09:12"
