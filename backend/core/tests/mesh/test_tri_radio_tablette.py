"""La tablette remonte tout ce qu'elle entend ; le serveur trie, sans doublon (31/12/2026)."""
from datetime import timedelta

import pytest
from django.contrib.gis.geos import Point
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import (
    CanalMeshCore, CanalMeshtastic, Crisis, ImplicationInstitution, Institution, InstitutionType, JournalCollectivite,
    MessageCanalMeshCore, MessageCanalMeshtastic,
)

URL = "/api/journal-collectivite/"


@pytest.fixture
def poste(db, create_user):
    t, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    institution = Institution.objects.create(nom="Mairie tablette", type=t, environment="PROD")
    crise = Crisis.objects.create(name="Crue", location=Point(-0.6, 44.8, srid=4326), environment="PROD")
    ImplicationInstitution.objects.create(institution=institution, crise=crise, type_implication="IMPLIQUE", actif=True)
    client = APIClient()
    client.force_authenticate(user=create_user(email="tab@t.test", username="tab@t.test", type="AUT_LOCALE", institution=institution))
    test, _ = CanalMeshCore.objects.get_or_create(nom="#test", institution=None, crise=None, environment="PROD")
    public, _ = CanalMeshCore.objects.get_or_create(nom="Public", institution=None, crise=None, environment="PROD")
    CanalMeshCore.objects.create(nom="#crisecrue", crise=crise, environment="PROD")
    quand = timezone.now() - timedelta(hours=3)

    def deposer(texte, cle, ecart=0, env="PROD"):
        return client.post(URL, {"contenu": texte, "crise": str(crise.id), "origine": "radio", "cle_client": cle,
                                 "date_evenement": (quand + timedelta(seconds=ecart)).isoformat()}, format="json", HTTP_X_ENVIRONMENT=env)
    return dict(deposer=deposer, crise=crise, test=test, public=public, quand=quand, client=client)


def test_un_canal_public_va_au_journal_radio_a_son_heure_et_une_fois(poste):
    for cle, ecart in (("a", 0), ("a", 0), ("b", 40)):          # un renvoi, puis une autre tablette
        r = poste["deposer"]("Reçu par radio sur « #test » : Yann: bonjour", cle, ecart)
        assert r.status_code == 200 and r.data["rangement"] == "CANAL"
    (m,) = MessageCanalMeshCore.objects.filter(canal=poste["test"])
    assert m.contenu == "Yann: bonjour" and m.direction == "ENTRANT" and m.statut == "RECU"
    assert abs((m.date_creation - poste["quand"]).total_seconds()) < 1
    assert not JournalCollectivite.objects.exists()


def test_ce_qu_une_passerelle_a_deja_recu_n_est_pas_double(poste):
    deja = MessageCanalMeshCore.objects.create(canal=poste["public"], direction="ENTRANT", contenu="Zoé: ça passe ?", environment="PROD")
    MessageCanalMeshCore.objects.filter(pk=deja.pk).update(date_creation=poste["quand"] + timedelta(minutes=4))
    assert poste["deposer"]("Reçu par radio sur « Public Channel » : Zoé: ça  passe ?", "c").data["rangement"] == "CANAL"
    assert MessageCanalMeshCore.objects.count() == 1
    poste["deposer"]("Reçu par radio sur « Public Channel » : Zoé: ça passe ?", "d", ecart=3600)   # une heure après : un autre
    assert MessageCanalMeshCore.objects.count() == 2


def test_meshtastic_retrouve_son_canal_et_son_noeud(poste):
    canal, _ = CanalMeshtastic.objects.get_or_create(nom="Fr_BlaBla", institution=None, crise=None, environment="PROD")
    poste["deposer"]("Reçu par radio sur « Fr_BlaBla » de !1a2b3c4d : salut", "e")
    m = MessageCanalMeshtastic.objects.get(canal=canal)
    assert m.contenu == "salut" and m.contact_node_num == 0x1A2B3C4D


@pytest.mark.parametrize("texte", [
    "Reçu par radio sur « #crisecrue » : Yann: pont coupé", "Entendu par radio sur « #crisecrue » : Yann: pont coupé",
    "Reçu par radio de Yann : je rentre", "Reçu par radio sur « #test » : SOS bloqué au moulin",
    "Émis par radio sur #test : essai"])
def test_ce_qui_concerne_la_cellule_reste_au_fil_une_seule_fois(poste, texte):
    premier, second = poste["deposer"](texte, "f"), poste["deposer"](texte, "g", ecart=15)
    assert premier.status_code == 201 and premier.data["radio_publique"] is False
    assert second.status_code == 200 and second.data["id"] == premier.data["id"]
    assert poste["deposer"](texte, "h", ecart=600).status_code == 201                  # dit à nouveau plus tard
    assert JournalCollectivite.objects.count() == 2 and not MessageCanalMeshCore.objects.exists()


def test_un_canal_inconnu_n_est_pas_perdu_mais_range_a_part(poste):
    r = poste["deposer"]("Reçu par radio sur « #radioclub » : Luc: essai", "i")
    assert r.status_code == 201 and r.data["radio_publique"] is True


def test_une_ecoute_en_formation_n_ecrit_pas_dans_le_journal_reel(poste):
    from core.tri_radio_tablette import ranger_canal_ouvert
    from django.db import transaction
    with transaction.atomic():
        assert ranger_canal_ouvert("Reçu par radio sur « #test » : Yann: essai", poste["quand"], "DEMO") is False
    assert not MessageCanalMeshCore.objects.exists()


def test_une_saisie_de_la_cellule_n_est_jamais_triee(poste):
    r = poste["client"].post(URL, {"contenu": "Reçu par radio sur « #test » : cité par la cellule", "crise": str(poste["crise"].id)}, format="json")
    assert r.status_code == 201 and r.data["radio_publique"] is False
