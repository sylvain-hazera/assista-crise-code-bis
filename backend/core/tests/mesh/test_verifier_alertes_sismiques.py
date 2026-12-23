"""Couvre la diffusion communautaire EMCOM du management command verifier_alertes_sismiques --
voir sa docstring. Avant ce fichier, aucun test n'existait pour cette commande ; on se limite
ici à la partie ajoutée le 16/10 (diffusion MeshCore "Public" en plus de Meshtastic Fr_EMCOM),
pas à l'appel aux API sismiques externes (franceseisme.fr/EMSC), hors de portée d'un test
unitaire sans mock réseau dédié."""
import pytest
from django.utils import timezone

from core.management.commands.verifier_alertes_sismiques import Command
from core.models import (
    CanalMeshCore, CanalMeshtastic, CompagnonMeshCore, CompagnonMeshtastic,
    MessageCanalMeshCore, MessageCanalMeshtastic, SeismeDiffuse,
)

EVT = {
    "event_id": "fr-test-1", "date": timezone.now(), "latitude": 44.8, "longitude": -0.6,
    "magnitude": 4.2, "lieu": "near Bordeaux (France hexagonale)", "sources": {"FR"},
}


@pytest.mark.django_db
class TestDiffusionEmcom:

    def test_meshcore_public_recoit_le_meme_message_que_meshtastic_emcom(self):
        """Les deux canaux communautaires (Fr_EMCOM côté Meshtastic, Public côté MeshCore)
        reçoivent le même texte -- demande utilisateur du 16/10."""
        CompagnonMeshtastic.objects.create(nom='Compagnon test', node_num=12345)
        canal_mt = CanalMeshtastic.objects.create(nom='Fr_EMCOM', actif=True)
        canal_mc = CanalMeshCore.objects.create(
            nom='Public', cle_partagee_hex=CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT, actif=True,
        )

        diffuse = Command()._diffuser_emcom(EVT)

        assert diffuse is True
        msg_mt = MessageCanalMeshtastic.objects.get(canal=canal_mt)
        msg_mc = MessageCanalMeshCore.objects.get(canal=canal_mc)
        assert msg_mt.contenu == msg_mc.contenu
        assert "4.2" in msg_mt.contenu and "Bordeaux" in msg_mt.contenu
        assert "44.800N 0.600O" in msg_mt.contenu and msg_mt.contenu.isascii()
        assert SeismeDiffuse.objects.filter(event_id="fr-test-1").count() == 1

    def test_meshcore_diffuse_meme_sans_canal_meshtastic(self):
        """Les deux diffusions sont indépendantes : l'absence de Fr_EMCOM ne doit jamais
        empêcher la diffusion MeshCore (ni l'inverse, voir le test symétrique ci-dessous)."""
        canal_mc = CanalMeshCore.objects.create(
            nom='Public', cle_partagee_hex=CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT, actif=True,
        )

        diffuse = Command()._diffuser_emcom({**EVT, "event_id": "fr-test-2"})

        assert diffuse is True
        assert MessageCanalMeshCore.objects.filter(canal=canal_mc).exists()
        assert not MessageCanalMeshtastic.objects.exists()

    def test_meshtastic_diffuse_meme_sans_canal_meshcore_public(self):
        CompagnonMeshtastic.objects.create(nom='Compagnon test', node_num=12345)
        canal_mt = CanalMeshtastic.objects.create(nom='Fr_EMCOM', actif=True)

        diffuse = Command()._diffuser_emcom({**EVT, "event_id": "fr-test-3"})

        assert diffuse is True
        assert MessageCanalMeshtastic.objects.filter(canal=canal_mt).exists()
        assert not MessageCanalMeshCore.objects.exists()

    def test_aucun_canal_communautaire_ne_diffuse_rien(self):
        """Ni Fr_EMCOM ni Public n'existent (phase de test) : pas une erreur, juste rien à
        diffuser -- aucun SeismeDiffuse créé (sinon l'évènement serait marqué diffusé à tort,
        bloquant un futur passage une fois les canaux réellement créés)."""
        diffuse = Command()._diffuser_emcom({**EVT, "event_id": "fr-test-4"})

        assert diffuse is False
        assert not SeismeDiffuse.objects.exists()

    def test_canal_public_inactif_ignore(self):
        """Un canal MeshCore "Public" désactivé (actif=False) ne doit jamais recevoir de
        diffusion -- même garde que pour les canaux par institution."""
        CanalMeshCore.objects.create(
            nom='Public', cle_partagee_hex=CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT, actif=False,
        )

        diffuse = Command()._diffuser_emcom({**EVT, "event_id": "fr-test-5"})

        assert diffuse is False
        assert not MessageCanalMeshCore.objects.exists()

    def test_un_canal_public_par_companion(self):
        """Plusieurs companions ayant chacun détecté le canal Public (voir
        signaler_canaux_detectes) reçoivent chacun leur propre message -- pas de risque de
        collision ici, contrairement à Meshtastic (MessageCanalMeshCore n'a pas de champ
        `compagnon`, chaque CanalMeshCore "Public" est déjà lié à SON companion, au slot 0)."""
        from core.models import ProvisionCanalMeshCore
        c1 = CompagnonMeshCore.objects.create(nom='Companion 1', connexion_type='TCP', tcp_host='127.0.0.1', tcp_port=5000)
        c2 = CompagnonMeshCore.objects.create(nom='Companion 2', connexion_type='TCP', tcp_host='127.0.0.1', tcp_port=5001)
        for c in (c1, c2):
            public = CanalMeshCore.objects.create(
                nom='Public', cle_partagee_hex=CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT, actif=True,
            )
            ProvisionCanalMeshCore.objects.create(canal=public, compagnon=c, canal_idx=0)

        diffuse = Command()._diffuser_emcom({**EVT, "event_id": "fr-test-6"})

        assert diffuse is True
        assert MessageCanalMeshCore.objects.count() == 2


@pytest.mark.django_db
class TestHeureEtLieu:
    """04/12/2026 : l'heure de l'événement et un lieu précis dans le message."""

    def test_commune_proche_distance_direction_et_heure_de_paris(self):
        import datetime

        from core.models import Commune
        Commune.objects.create(code="67482", nom="Strasbourg", centre_latitude=48.5734, centre_longitude=7.7521,
                               departement_code="67")
        CanalMeshCore.objects.create(nom='Public', cle_partagee_hex=CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT, actif=True)
        quand = datetime.datetime(2026, 12, 4, 8, 52, tzinfo=datetime.timezone.utc)
        evt = {**EVT, "event_id": "fr-test-hl", "date": quand, "latitude": 48.64, "longitude": 7.85,
               "magnitude": 3.1, "lieu": "Strasbourg (Monde)"}

        Command()._diffuser_emcom(evt)

        assert MessageCanalMeshCore.objects.get().contenu == (
            "Seisme M3.1 le 04/12 a 09h52, 10 km NE de Strasbourg (67), 48.640N 7.850E.")

    def test_loin_de_toute_commune_le_libelle_du_catalogue_et_les_coordonnees(self):
        import datetime

        CanalMeshCore.objects.create(nom='Public', cle_partagee_hex=CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT, actif=True)

        Command()._diffuser_emcom({**EVT, "event_id": "fr-test-loin",
                                   "date": datetime.datetime(2026, 7, 1, 23, 30, tzinfo=datetime.timezone.utc), "lieu": "Golfe de Gascogne",
                                   "latitude": 45.0, "longitude": -3.0})

        assert MessageCanalMeshCore.objects.get().contenu == (
            "Seisme M4.2 le 02/07 a 01h30, Golfe de Gascogne, 45.000N 3.000O.")   # heure d'été


@pytest.mark.django_db
class TestReprises2312:
    """Relecture du 22/12, reprises du 23/12/2026."""

    def _public(self):
        return CanalMeshCore.objects.create(nom='Public', cle_partagee_hex=CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT,
                                            actif=True)

    def test_la_marque_est_posee_avec_un_lieu_trop_long(self):
        self._public()
        evt = {**EVT, "event_id": "x" * 80, "lieu": "L" * 400}
        assert Command()._diffuser_emcom(evt) is True
        marque = SeismeDiffuse.objects.get()
        assert len(marque.event_id) == 64 and len(marque.lieu) == 255

    def test_le_meme_seisme_sous_l_identifiant_de_l_autre_catalogue_ne_repart_pas(self):
        from core.management.commands.verifier_alertes_sismiques import _deja_diffuse

        self._public()
        Command()._diffuser_emcom({**EVT, "event_id": "emsc-777"})
        relu = {**EVT, "event_id": "fr2026xyz", "date": EVT["date"] + timezone.timedelta(seconds=40),
                "latitude": 44.82, "longitude": -0.61}
        assert _deja_diffuse(relu) is True
        assert _deja_diffuse({**relu, "latitude": 47.0}) is False

    def test_une_reponse_emsc_mal_formee_n_arrete_pas_les_phenomenes_rapides(self):
        from unittest import mock

        from django.core.management import call_command

        def repondre(url, params=None, timeout=None):
            if "seismicportal" in url:
                return mock.Mock(status_code=200, content=b"[]", json=lambda: [], raise_for_status=lambda: None)
            return mock.Mock(status_code=200, text="#entete\n", raise_for_status=lambda: None)

        with mock.patch("core.management.commands.verifier_alertes_sismiques.requests.get", side_effect=repondre), \
                mock.patch("core.alertes_naturelles.evaluer", return_value=[]) as evaluer, \
                mock.patch("core.suivi_alertes.suivre", return_value=0):
            call_command("verifier_alertes_sismiques")
        evaluer.assert_called_once()

    def test_des_heures_avec_et_sans_fuseau_se_comparent(self):
        from core.management.commands.verifier_alertes_sismiques import _date, _fusionner_evenements

        fr = {**EVT, "event_id": "fr-1", "date": _date("2026-12-23T10:00:00")}
        emsc = {**EVT, "event_id": "emsc-1", "date": _date("2026-12-23T10:00:05Z"), "sources": {"EMSC"}}
        (seul,) = _fusionner_evenements([fr], [emsc])
        assert seul["event_id"] == "fr-1" and seul["sources"] == {"FR", "EMSC"}

    def test_deux_cycles_ensemble_n_emettent_qu_une_fois(self):
        """La marque nationale (sans institution) est unique en base : le second cycle qui
        arrive avec le même séisme est refusé par la base et n'émet rien."""
        from django.db import IntegrityError, transaction

        from core.models import SeismeDiffuse

        CompagnonMeshtastic.objects.create(nom='Compagnon doublon', node_num=54321)
        canal = CanalMeshtastic.objects.create(nom='Fr_EMCOM', actif=True)
        evt = {**EVT, "event_id": "fr-doublon-1"}
        assert Command()._diffuser_emcom(evt) is True
        envoyes = MessageCanalMeshtastic.objects.filter(canal=canal).count()

        with pytest.raises(IntegrityError), transaction.atomic():
            SeismeDiffuse.objects.create(institution=None, event_id="fr-doublon-1", magnitude=4.0, lieu="x",
                                         latitude=45.0, longitude=4.0, date_evenement=evt["date"])
        # Le cycle concurrent, qui n'a pas vu la marque de l'autre avant d'écrire la sienne.
        assert Command()._diffuser_emcom(evt) is False
        assert MessageCanalMeshtastic.objects.filter(canal=canal).count() == envoyes
