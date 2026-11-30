"""Relais radio de la position (core/relais_radio.py, 30/11/2026) : contact data perdu depuis
5 min -> position demandée par radio, toutes les 5 min ; retour de la data -> on n'y touche plus."""
import time

import pytest
from django.contrib.gis.geos import Point

from core import relais_radio, sonnette
from core.models import DernierePositionUtilisateur


class FauxRedis:
    def __init__(self):
        self.d = {}

    def mget(self, cles):
        return [self.d.get(c) for c in cles]

    def set(self, cle, valeur, nx=False, ex=None):
        if nx and cle in self.d:
            return False
        self.d[cle] = valeur
        return True


@pytest.fixture
def redis_(monkeypatch):
    faux = FauxRedis()
    monkeypatch.setattr(sonnette, "_redis", lambda: faux)
    return faux


def test_etats_du_contact(redis_):
    maintenant = time.time()
    redis_.d[relais_radio.cle_vu("a")] = str(maintenant - 30)
    redis_.d[relais_radio.cle_vu("b")] = str(maintenant - 400)
    assert relais_radio.etats_contact(["a", "b", "c"], maintenant) == {"a": "data", "b": "perdu", "c": "inconnu"}


def test_seuls_les_contacts_perdus_ou_inconnus_sont_interroges_une_fois_par_cinq_minutes(redis_):
    maintenant = time.time()
    redis_.d[relais_radio.cle_vu("a")] = str(maintenant - 30)      # data : laissé tranquille
    redis_.d[relais_radio.cle_vu("b")] = str(maintenant - 400)     # perdu depuis plus de 5 min
    paires = [("noeud-a", "a"), ("noeud-b", "b"), ("noeud-c", "c")]
    assert relais_radio.a_interroger(paires, maintenant) == ["noeud-b", "noeud-c"]
    assert relais_radio.a_interroger(paires, maintenant) == []      # déjà demandé il y a moins de 5 min


def test_sans_redis_on_interroge_comme_avant(monkeypatch):
    monkeypatch.setattr(sonnette, "_redis", lambda: None)
    assert relais_radio.a_interroger([("n1", "u1"), ("n2", "u2")]) == ["n1", "n2"]


@pytest.mark.django_db
class TestPositionRadio:

    def test_la_radio_prend_le_relais_quand_le_contact_data_est_perdu(self, redis_, create_user):
        u = create_user(username="radio@exemple.fr", email="radio@exemple.fr", type="UTIL_SIMPLE")
        redis_.d[relais_radio.cle_vu(u.pk)] = str(time.time() - 600)
        assert relais_radio.position_radio_recue(u.pk, Point(4.5, 45.5, srid=4326), "PROD")
        assert DernierePositionUtilisateur.objects.get(utilisateur=u).location.x == pytest.approx(4.5)

    def test_au_retour_de_la_data_le_telephone_garde_la_main(self, redis_, create_user):
        u = create_user(username="data@exemple.fr", email="data@exemple.fr", type="UTIL_SIMPLE")
        DernierePositionUtilisateur.objects.create(utilisateur=u, environment="PROD", location=Point(1, 1, srid=4326))
        redis_.d[relais_radio.cle_vu(u.pk)] = str(time.time() - 20)
        assert not relais_radio.position_radio_recue(u.pk, Point(4.5, 45.5, srid=4326), "PROD")
        assert DernierePositionUtilisateur.objects.get(utilisateur=u).location.x == pytest.approx(1)


@pytest.mark.django_db
class TestPositionsADemanderMeshtastic:
    """Le pont Meshtastic demande sa position à un nœud personnel d'engagé sans contact data,
    seulement s'il l'a entendu dans les dernières 24 h (30/11/2026)."""

    def test_seuls_les_noeuds_entendus_recemment_sont_rendus(self, monkeypatch, create_user):
        import datetime

        from django.urls import reverse
        from django.utils import timezone
        from rest_framework.test import APIClient

        from core.models import (CompagnonMeshtastic, ContactMeshtastic, Institution, InstitutionType,
                                 Mission, NoeudUtilisateurMeshtastic, Team)
        monkeypatch.setattr(sonnette, "_redis", lambda: None)       # personne vue : « inconnu »
        itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
        institution = Institution.objects.create(nom="Commune d'essai", type=itype)
        compagnon = CompagnonMeshtastic.objects.create(
            nom="Companion d'essai", institution=institution, node_num=0x11111111)
        u = create_user(username="engage@exemple.fr", email="engage@exemple.fr", type="UTIL_SIMPLE")
        equipe = Team.objects.create(name="Alpha")
        equipe.members.add(u)
        equipe.mission_active = Mission.objects.create(titre="Reconnaissance", statut="EN_COURS")
        equipe.save(update_fields=["mission_active"])
        vieux = timezone.now() - datetime.timedelta(hours=30)
        for num, entendu in ((101, timezone.now()), (102, vieux), (103, None)):
            NoeudUtilisateurMeshtastic.objects.create(utilisateur=u, node_num=num)
            ContactMeshtastic.objects.create(compagnon=compagnon, node_num=num, dernier_entendu=entendu)
        pont = create_user(username="pont-relais@exemple.fr", email="pont-relais@exemple.fr",
                           type="UTIL_SIMPLE", compte_service_pont=True)
        client = APIClient(); client.force_authenticate(user=pont)
        reponse = client.get(reverse("compagnonmeshtastic-positions-a-demander", args=[compagnon.id]))
        assert reponse.status_code == 200, reponse.data
        assert reponse.data["noeuds"] == [101]
