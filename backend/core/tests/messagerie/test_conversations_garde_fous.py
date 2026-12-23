"""Messagerie interne : le tri reste dans sa crise, un canal se retrouve dans la zone de l'appelant,
un identifiant mal formé ne casse rien (22/12/2026)."""
import pytest
from django.contrib.gis.geos import Point
from django.urls import reverse

from core import views_conversations
from core.models import (
    CanalMeshtastic, Crisis, Dossier, DossierCommentaire, GenreConversation, MessageConversation,
)
from core.tests.messagerie.test_canaux_crise import _client, _recevoir, scene  # noqa: F401


@pytest.mark.django_db
def test_un_message_ne_se_range_pas_dans_le_dossier_d_une_autre_crise(scene):  # noqa: F811
    _recevoir(scene, "MESHTASTIC", "cave inondée rue Haute")
    m = MessageConversation.objects.get(conversation__genre=GenreConversation.A_TRIER)
    ailleurs = Crisis.objects.create(name="Feu d'ailleurs", type="INCENDIE", location=Point(2.0, 48.0, srid=4326))
    etranger = Dossier.objects.create(numero="DOS-AILLEURS-1", crise=ailleurs, titre="Dossier d'une autre crise")
    url = reverse("conversation-ranger", args=[m.id])
    r = _client(scene["regul"]).post(url, {"dossier": str(etranger.id)}, format="json")
    assert r.status_code == 400, r.data
    assert "DOS-AILLEURS" not in str(r.data)
    assert not DossierCommentaire.objects.filter(dossier=etranger).exists()
    m.refresh_from_db()
    assert m.range_le is None
    # Un identifiant mal formé est un refus propre, pas une erreur du serveur.
    assert _client(scene["regul"]).post(url, {"dossier": "pas-un-identifiant"}, format="json").status_code == 400


@pytest.mark.django_db
def test_une_crise_mal_designee_est_un_refus_propre(scene):  # noqa: F811
    client = _client(scene["regul"])
    for nom in ("conversation-a-trier", "radio-plan", "radio-lien-crise"):
        assert client.get(reverse(nom), {"crise": "pas-un-identifiant"}).status_code == 400, nom


@pytest.mark.django_db
def test_le_canal_de_la_zone_de_l_appelant_passe_d_abord(scene):  # noqa: F811
    """Deux canaux de même nom, l'un réel, l'autre de formation : les droits de celui qui rapporte
    un message entendu se jugent sur celui de sa zone."""
    reel = scene["mt"]
    formation = CanalMeshtastic.objects.create(nom=reel.nom, psk_hex="cd" * 16, environment="DEMO")
    assert views_conversations._canal_par_nom(CanalMeshtastic, reel.nom, "PROD") == reel
    assert views_conversations._canal_par_nom(CanalMeshtastic, reel.nom, "DEMO") == formation
    # Sans homonyme dans sa zone, le canal connu reste trouvé.
    formation.delete()
    assert views_conversations._canal_par_nom(CanalMeshtastic, reel.nom, "DEMO") == reel
