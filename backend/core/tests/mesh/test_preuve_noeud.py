"""Preuve de détention d'un nœud radio (22/12/2026) : une déclaration n'ouvre le domaine radio
qu'une fois prouvée, par signature du nœud (MeshCore) ou par un code reçu par radio."""
import datetime

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core import acces_radio, preuve_noeud
from core.models import (
    CompagnonMeshCore, CompagnonMeshtastic, MessageMeshLog, MessageMeshtasticLog, NoeudMeshUtilisateur,
    NoeudUtilisateurMeshtastic, PreuveNoeud,
)


@pytest.fixture(autouse=True)
def _cache_vide():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def porteur(create_user):
    return create_user(username="porteur@test.fr", email="porteur@test.fr")


@pytest.fixture
def radio():
    """Une radio MeshCore : sa clé privée ne sort pas de l'appareil, sa clé publique est son identité."""
    cle = Ed25519PrivateKey.generate()
    publique = cle.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return cle, publique.hex()


def _client(utilisateur):
    client = APIClient()
    client.force_authenticate(user=utilisateur)
    return client


def _demander(utilisateur, **corps):
    return _client(utilisateur).post(reverse("preuve-noeud-demander"), corps, format="json")


def _confirmer(utilisateur, identifiant, **corps):
    return _client(utilisateur).post(reverse("preuve-noeud-confirmer", args=[identifiant]), corps, format="json")


@pytest.mark.django_db
class TestSignatureMeshCore:
    def test_le_noeud_signe_le_nombre_et_le_compte_devient_operateur(self, porteur, radio):
        cle, pubkey = radio

        demande = _demander(porteur, protocole="MESHCORE", pubkey_hex=pubkey)

        assert demande.status_code == 201, demande.data
        assert len(demande.data["nonce_hex"]) == 64 and demande.data["code_par_radio"] is False
        noeud = NoeudMeshUtilisateur.objects.get(pubkey_hex=pubkey)
        assert noeud.utilisateur == porteur and noeud.prouve_le is None
        # Déclaré, pas prouvé : aucun droit sur le domaine radio.
        assert acces_radio.niveau_acces_radio(porteur) == acces_radio.NiveauAccesRadio.AUCUN

        signature = cle.sign(bytes.fromhex(demande.data["nonce_hex"])).hex()
        reponse = _confirmer(porteur, demande.data["id"], signature_hex=signature)

        assert reponse.status_code == 200 and reponse.data == {"prouve": True, "methode": "SIGNATURE"}
        noeud.refresh_from_db()
        assert noeud.prouve_le and noeud.methode_preuve == "SIGNATURE"
        assert acces_radio.niveau_acces_radio(porteur) != acces_radio.NiveauAccesRadio.AUCUN
        # Rejouée, la confirmation rend la même réponse.
        assert _confirmer(porteur, demande.data["id"], signature_hex=signature).data["prouve"] is True

    def test_la_signature_d_une_autre_radio_est_refusee(self, porteur, radio):
        _, pubkey = radio
        demande = _demander(porteur, protocole="MESHCORE", pubkey_hex=pubkey)
        fausse = Ed25519PrivateKey.generate().sign(bytes.fromhex(demande.data["nonce_hex"])).hex()

        reponse = _confirmer(porteur, demande.data["id"], signature_hex=fausse)

        assert reponse.status_code == 400 and "detail" in reponse.data
        assert NoeudMeshUtilisateur.objects.get(pubkey_hex=pubkey).prouve_le is None

    def test_la_preuve_d_un_autre_compte_est_inconnue(self, porteur, radio, create_user):
        cle, pubkey = radio
        demande = _demander(porteur, protocole="MESHCORE", pubkey_hex=pubkey)
        curieux = create_user(username="curieux-noeud@test.fr", email="curieux-noeud@test.fr")
        signature = cle.sign(bytes.fromhex(demande.data["nonce_hex"])).hex()

        assert _confirmer(curieux, demande.data["id"], signature_hex=signature).status_code == 404
        # Et le nœud déjà déclaré ne se redemande pas sous un autre compte.
        assert _demander(curieux, protocole="MESHCORE", pubkey_hex=pubkey).status_code == 409

    def test_une_preuve_expiree_ne_vaut_plus(self, porteur, radio):
        cle, pubkey = radio
        demande = _demander(porteur, protocole="MESHCORE", pubkey_hex=pubkey)
        PreuveNoeud.objects.update(expire_le=timezone.now() - datetime.timedelta(minutes=1))

        reponse = _confirmer(porteur, demande.data["id"],
                             signature_hex=cle.sign(bytes.fromhex(demande.data["nonce_hex"])).hex())

        assert reponse.status_code == 400 and "expiré" in reponse.data["detail"]

    def test_une_cle_mal_formee_est_refusee(self, porteur):
        assert _demander(porteur, protocole="MESHCORE", pubkey_hex="zz").status_code == 400
        assert _demander(porteur, protocole="AUTRE", pubkey_hex="ab" * 32).status_code == 400
        assert not NoeudMeshUtilisateur.objects.exists()


@pytest.mark.django_db
class TestCodeParRadio:
    def test_le_code_part_en_message_direct_et_prouve_le_noeud(self, porteur):
        passerelle = CompagnonMeshtastic.objects.create(nom="Passerelle", node_num=0x11111111, actif=True, principal=True)

        demande = _demander(porteur, protocole="MESHTASTIC", node_num=0x2A2B2C2D)

        assert demande.status_code == 201 and demande.data["code_par_radio"] is True
        message = MessageMeshtasticLog.objects.get()
        assert message.compagnon == passerelle and message.contact_node_num == 0x2A2B2C2D and message.canal is None
        assert message.contenu.startswith("AC-PREUVE ") and len(message.contenu) == len("AC-PREUVE ") + 6
        code = message.contenu.split()[1]

        assert _confirmer(porteur, demande.data["id"], code="XXXXXX").status_code == 400
        reponse = _confirmer(porteur, demande.data["id"], code=code.lower())   # tel que relu, casse comprise

        assert reponse.data == {"prouve": True, "methode": "CODE_RADIO"}
        assert NoeudUtilisateurMeshtastic.objects.get(node_num=0x2A2B2C2D).methode_preuve == "CODE_RADIO"

    def test_cinq_essais_puis_la_preuve_est_fermee(self, porteur):
        CompagnonMeshtastic.objects.create(nom="Passerelle", node_num=0x11111111, actif=True, principal=True)
        demande = _demander(porteur, protocole="MESHTASTIC", node_num=0x2A2B2C2D)
        code = MessageMeshtasticLog.objects.get().contenu.split()[1]

        for _ in range(5):
            assert _confirmer(porteur, demande.data["id"], code="ZZZZZZ").status_code == 400
        assert _confirmer(porteur, demande.data["id"], code=code).status_code == 429
        assert NoeudUtilisateurMeshtastic.objects.get(node_num=0x2A2B2C2D).prouve_le is None

    def test_redemander_ne_fait_pas_reemettre(self, porteur):
        """Chaque code occupe les ondes : la même preuve est rendue, sans second message."""
        CompagnonMeshCore.objects.create(nom="Passerelle", connexion_type="TCP", actif=True, principal=True)
        premiere = _demander(porteur, protocole="MESHCORE", pubkey_hex="cd" * 32)
        seconde = _demander(porteur, protocole="MESHCORE", pubkey_hex="cd" * 32)

        assert premiere.status_code == 201 and seconde.status_code == 200
        assert seconde.data["id"] == premiere.data["id"]
        assert MessageMeshLog.objects.filter(direction="SORTANT").count() == 1

    def test_sans_passerelle_pas_de_code(self, porteur):
        demande = _demander(porteur, protocole="MESHTASTIC", node_num=0x2A2B2C2D)
        assert demande.status_code == 201 and demande.data["code_par_radio"] is False


@pytest.mark.django_db
class TestCeQueLaDeclarationNOuvrePlus:
    def test_un_noeud_declare_sans_preuve_ne_se_regle_pas(self, porteur):
        noeud = NoeudUtilisateurMeshtastic.objects.create(utilisateur=porteur, node_num=0x2A2B2C2D)
        assert acces_radio.niveau_acces_radio(porteur) == acces_radio.NiveauAccesRadio.AUCUN

        NoeudUtilisateurMeshtastic.objects.filter(pk=noeud.pk).update(prouve_le=timezone.now())
        assert acces_radio.peut_administrer_noeud(porteur, 0x2A2B2C2D) is True

    def test_la_preuve_ne_s_ecrit_pas_par_l_api_des_noeuds(self, porteur):
        from core.serializers import NoeudUtilisateurMeshtasticSerializer
        champs = NoeudUtilisateurMeshtasticSerializer().fields
        assert champs["prouve_le"].read_only and champs["methode_preuve"].read_only

    def test_mes_preuves(self, porteur, radio):
        cle, pubkey = radio
        NoeudUtilisateurMeshtastic.objects.create(utilisateur=porteur, node_num=7, prouve_le=timezone.now(),
                                                  methode_preuve="ANTERIEURE")
        demande = _demander(porteur, protocole="MESHCORE", pubkey_hex=pubkey)

        lignes = _client(porteur).get(reverse("preuve-noeud")).data

        par_protocole = {ligne["protocole"]: ligne for ligne in lignes}
        assert par_protocole["MESHCORE"]["id"] == demande.data["id"] and par_protocole["MESHCORE"]["prouve"] is False
        assert par_protocole["MESHTASTIC"]["prouve"] is True and par_protocole["MESHTASTIC"]["methode"] == "ANTERIEURE"

    def test_six_demandes_par_heure(self, porteur, monkeypatch):
        monkeypatch.setattr(acces_radio, "RECLAMATIONS_PAR_JOUR", 100)
        for i in range(preuve_noeud.DEMANDES_PAR_HEURE):
            assert _demander(porteur, protocole="MESHTASTIC", node_num=1000 + i).status_code == 201
        assert _demander(porteur, protocole="MESHTASTIC", node_num=2000).status_code == 429
