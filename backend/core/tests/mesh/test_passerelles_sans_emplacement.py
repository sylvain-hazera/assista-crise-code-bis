"""Passerelles MeshCore sans emplacement de canal (03/12/2026) : émission brute d'un canal installé
sur aucune radio, repli quand le firmware refuse, écho de nos paquets, ménage des emplacements.

Voir core/emission_meshcore.py, core/echos_meshcore.py, core/emplacements_meshcore.py."""
import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core import decodeur_meshcore as dec
from core import echos_meshcore
from core.emplacements_meshcore import empreinte_cle
from core.models import (
    CanalMeshCore,
    CompagnonMeshCore,
    Institution,
    InstitutionType,
    MessageCanalMeshCore,
    ProvisionCanalMeshCore,
    Team,
)


@pytest.fixture
def gironde(db):
    itype, _ = InstitutionType.objects.get_or_create(code="DEPARTEMENT", defaults={"libelle": "Département"})
    return Institution.objects.create(nom="Gironde", type=itype)


@pytest.fixture
def landes(db):
    itype, _ = InstitutionType.objects.get_or_create(code="DEPARTEMENT", defaults={"libelle": "Département"})
    return Institution.objects.create(nom="Landes", type=itype)


@pytest.fixture
def sh5(db):
    return CompagnonMeshCore.objects.create(nom="SH5", connexion_type="TCP", dernier_etat="CONNECTE", principal=True)


@pytest.fixture
def canal_equipe(gironde):
    equipe = Team.objects.create(name="Cuves", institution=gironde)
    return CanalMeshCore.objects.create(equipe=equipe, institution=gironde, nom="#ac-33-cuves",
                                        cle_partagee_hex=dec.deriver_cle_canal("#ac-33-cuves").hex())


@pytest.fixture
def pont(create_user):
    compte = create_user(username="pont-brut@assista-crise.local", email="pont-brut@assista-crise.local", type="ADMIN")
    client = APIClient()
    client.force_authenticate(user=compte)
    return client


def _file(pont, compagnon):
    return pont.get(reverse('messagecanalmeshcore-a-envoyer'), {"compagnon": str(compagnon.id)}).data


def _relire(paquet_hex, cle):
    decode = dec.decoder_paquet(paquet_hex)
    charge = bytes.fromhex(decode["brut"])[6:]
    return dec.lire_message_canal(dec.dechiffrer_canal(cle, charge[1:3], charge[3:]))


@pytest.mark.django_db
class TestEmissionBrute:

    def test_canal_sans_emplacement_servi_en_paquet(self, pont, sh5, canal_equipe):
        message = MessageCanalMeshCore.objects.create(canal=canal_equipe, direction="SORTANT", contenu="Point à 14h")
        file = _file(pont, sh5)
        assert len(file) == 1 and "canal_idx" not in file[0]
        lu = _relire(file[0]["paquet_hex"], dec.deriver_cle_canal("#ac-33-cuves"))
        assert lu["message"] == "Point à 14h" and lu["expediteur"] == "Gironde"
        assert lu["horodatage"] == int(message.date_creation.timestamp())
        message.refresh_from_db()
        assert message.empreintes_paquets == [file[0]["empreinte"]]
        assert _file(pont, sh5)[0]["paquet_hex"] == file[0]["paquet_hex"]      # resservi à l'identique

    def test_canal_installe_reste_sur_son_emplacement(self, pont, sh5, canal_equipe):
        ProvisionCanalMeshCore.objects.create(canal=canal_equipe, compagnon=sh5, canal_idx=4)
        MessageCanalMeshCore.objects.create(canal=canal_equipe, direction="SORTANT", contenu="x")
        file = _file(pont, sh5)
        assert [m.get("canal_idx") for m in file] == [4] and "paquet_hex" not in file[0]

    def test_vieux_message_bloque_ne_part_pas(self, pont, sh5, canal_equipe):
        m = MessageCanalMeshCore.objects.create(canal=canal_equipe, direction="SORTANT", contenu="d'il y a une semaine")
        MessageCanalMeshCore.objects.filter(pk=m.pk).update(date_creation=timezone.now() - timezone.timedelta(days=7))
        assert _file(pont, sh5) == []

    def test_public_jamais_en_brut(self, pont, sh5):
        public = CanalMeshCore.objects.create(nom="Public", cle_partagee_hex=CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT)
        MessageCanalMeshCore.objects.create(canal=public, direction="SORTANT", contenu="x")
        assert _file(pont, sh5) == []

    def test_une_seule_radio_emet_et_jamais_celle_d_une_autre_institution(self, pont, sh5, canal_equipe, gironde, landes):
        radio_gironde = CompagnonMeshCore.objects.create(nom="Sat 33", institution=gironde, connexion_type="SERIE", dernier_etat="CONNECTE")
        radio_landes = CompagnonMeshCore.objects.create(nom="Sat 40", institution=landes, connexion_type="SERIE", dernier_etat="CONNECTE")
        MessageCanalMeshCore.objects.create(canal=canal_equipe, direction="SORTANT", contenu="x")
        assert len(_file(pont, radio_gironde)) == 1                       # celle de l'institution d'abord
        assert _file(pont, sh5) == [] and _file(pont, radio_landes) == []

    def test_radio_d_un_relais_n_emet_pas_en_brut(self, pont, canal_equipe, gironde):
        relais = CompagnonMeshCore.objects.create(nom="Tablette", institution=gironde, connexion_type="NAVIGATEUR",
                                                  dernier_etat="CONNECTE")
        MessageCanalMeshCore.objects.create(canal=canal_equipe, direction="SORTANT", contenu="x")
        assert _file(pont, relais) == []

    def test_relais_qui_annonce_l_emission_brute_la_recoit(self, pont, canal_equipe, gironde, create_user):
        from core.models import SessionRelaisNavigateur
        relais = CompagnonMeshCore.objects.create(nom="Tablette", institution=gironde, connexion_type="NAVIGATEUR",
                                                  dernier_etat="CONNECTE")
        tenant = create_user(username="tablette@x.fr", email="tablette@x.fr", type="AUT_LOCALE")
        SessionRelaisNavigateur.objects.create(compagnon=relais, utilisateur=tenant, emission_brute=True)
        MessageCanalMeshCore.objects.create(canal=canal_equipe, direction="SORTANT", contenu="x")
        assert len(_file(pont, relais)) == 1 and "paquet_hex" in _file(pont, relais)[0]

    def test_firmware_sans_emission_brute_repli_sur_un_emplacement(self, pont, sh5, canal_equipe):
        MessageCanalMeshCore.objects.create(canal=canal_equipe, direction="SORTANT", contenu="x")
        assert pont.post(reverse('compagnonmeshcore-signaler-brut-refuse', args=[sh5.id])).status_code == 200
        sh5.refresh_from_db()
        assert sh5.brut_refuse
        assert _file(pont, sh5) == []
        a_installer = pont.get(reverse('compagnonmeshcore-canaux-a-provisionner', args=[sh5.id])).data
        assert str(canal_equipe.id) in {c["id"] for c in a_installer}


@pytest.mark.django_db
class TestEcho:

    def test_echo_note_sauts_et_relais(self, pont, sh5, canal_equipe):
        message = MessageCanalMeshCore.objects.create(canal=canal_equipe, direction="SORTANT", contenu="Point à 14h")
        paquet = bytes.fromhex(_file(pont, sh5)[0]["paquet_hex"])
        echos_meshcore.oublier_cache()
        relaye = paquet[:5] + bytes([0x42]) + bytes.fromhex("aaaabbbb") + paquet[6:]      # 2 sauts
        assert echos_meshcore.noter(dec.decoder_paquet(relaye.hex())) == message.pk
        message.refresh_from_db()
        assert message.echo_le is not None and message.echo_sauts == 2 and message.echo_relais == ["aaaa", "bbbb"]
        assert message.echo_entendu_par == []

    def test_echo_note_qui_l_a_entendu(self, pont, sh5, canal_equipe):
        """19/12/2026 : chaque radio ou observateur qui entend l'écho est noté une fois."""
        message = MessageCanalMeshCore.objects.create(canal=canal_equipe, direction="SORTANT", contenu="Point à 15h")
        paquet = bytes.fromhex(_file(pont, sh5)[0]["paquet_hex"])
        echos_meshcore.oublier_cache()
        relaye = paquet[:5] + bytes([0x41]) + bytes.fromhex("aaaa") + paquet[6:]
        for qui in ("8EE5D04D7D71E078" + "1" * 48, "8ee5d04d7d71e078" + "2" * 48, "239cf2093274a4fd" + "0" * 48):
            echos_meshcore.noter(dec.decoder_paquet(relaye.hex()), recepteur=qui)
        message.refresh_from_db()
        assert message.echo_entendu_par == ["8ee5d04d7d71e078", "239cf2093274a4fd"]

    def test_paquet_d_un_autre_ignore(self, sh5, canal_equipe):
        from core.emission_meshcore import paquet_canal
        echos_meshcore.oublier_cache()
        autre = paquet_canal(bytes(16), "X", "y", 1, "fr")
        assert echos_meshcore.noter(dec.decoder_paquet(autre.hex())) is None

    def test_trames_du_pont_passent_par_l_echo(self, pont, sh5, canal_equipe):
        message = MessageCanalMeshCore.objects.create(canal=canal_equipe, direction="SORTANT", contenu="z")
        paquet_hex = _file(pont, sh5)[0]["paquet_hex"]
        echos_meshcore.oublier_cache()
        from core.observations_meshcore import ingerer_trames
        ingerer_trames([{"raw": paquet_hex, "snr": 10}], "ab" * 32, sh5.environment)
        message.refresh_from_db()
        assert message.echo_le is not None


@pytest.mark.django_db
class TestEmplacements:

    def _releve(self, pont, compagnon, emplacements):
        r = pont.post(reverse('compagnonmeshcore-rapporter-emplacements', args=[compagnon.id]),
                      {"emplacements": emplacements}, format="json")
        assert r.status_code == 200, r.data

    def test_classement_et_liberation(self, pont, sh5, canal_equipe):
        connue = empreinte_cle(dec.deriver_cle_canal("#ac-33-cuves"))
        perdue = empreinte_cle(bytes.fromhex("20a9e60caed1fba9bf760afbffa39558"))
        self._releve(pont, sh5, [
            {"canal_idx": 1, "nom": "#ac-33-cuves", "empreinte_cle": connue},
            {"canal_idx": 2, "nom": "Équipe Les Cuves Pompes", "empreinte_cle": perdue},
            {"canal_idx": 3, "nom": "Équipe Les Cuves Pompes", "empreinte_cle": perdue},
            {"canal_idx": 5, "nom": "#test", "empreinte_cle": empreinte_cle(dec.deriver_cle_canal("#test"))},
        ])
        statuts = {e["canal_idx"]: e["statut"] for e in pont.get(reverse('compagnonmeshcore-emplacements', args=[sh5.id])).data}
        assert statuts == {1: "connu", 2: "orphelin", 3: "doublon", 5: "public"}

        url = reverse('compagnonmeshcore-liberer-emplacement', args=[sh5.id])
        assert pont.post(url, {"canal_idx": 1}, format="json").status_code == 400      # un canal connu reste
        assert pont.post(url, {"canal_idx": 2}, format="json").status_code == 200
        a_liberer = pont.get(reverse('compagnonmeshcore-emplacements-a-liberer', args=[sh5.id])).data
        assert a_liberer == [{"canal_idx": 2, "empreinte_cle": perdue}]
        # Un nouveau relevé avant l'effacement garde la demande.
        self._releve(pont, sh5, [{"canal_idx": 2, "nom": "Équipe Les Cuves Pompes", "empreinte_cle": perdue}])
        assert len(pont.get(reverse('compagnonmeshcore-emplacements-a-liberer', args=[sh5.id])).data) == 1
        pont.post(reverse('compagnonmeshcore-rapporter-emplacement-libere', args=[sh5.id]), {"canal_idx": 2}, format="json")
        assert pont.get(reverse('compagnonmeshcore-emplacements-a-liberer', args=[sh5.id])).data == []

    def test_reserve_aux_ponts_et_aux_gestionnaires(self, create_user, sh5):
        citoyen = APIClient()
        citoyen.force_authenticate(user=create_user(username="cit-empl@x.fr", email="cit-empl@x.fr", type="CITIZEN"))
        assert citoyen.post(reverse('compagnonmeshcore-rapporter-emplacements', args=[sh5.id]),
                            {"emplacements": []}, format="json").status_code == 403
        assert citoyen.get(reverse('compagnonmeshcore-emplacements', args=[sh5.id])).status_code == 403
        assert citoyen.post(reverse('compagnonmeshcore-signaler-brut-refuse', args=[sh5.id])).status_code == 403


@pytest.mark.django_db
class TestRecu:
    """Bouton « Reçu » (03/12/2026, core/accuses_radio.py)."""

    def _entrant(self, pont, canal, contenu, cle_radio=None):
        corps = {"canal": str(canal.id), "direction": "ENTRANT", "contenu": contenu}
        if cle_radio:
            corps["cle_radio"] = cle_radio
        return pont.post(reverse('messagecanalmeshcore-list'), corps, format="json")

    def test_accuse_d_un_message_emis_rattache_et_pas_dans_le_fil(self, pont, sh5, canal_equipe):
        from core.accuses_radio import reference
        message = MessageCanalMeshCore.objects.create(canal=canal_equipe, direction="SORTANT", contenu="Point à 14h")
        _file(pont, sh5)
        message.refresh_from_db()
        ref = reference(int(message.date_creation.timestamp()), "Gironde: Point à 14h")
        assert message.references_radio == [ref]
        avant = MessageCanalMeshCore.objects.count()
        assert self._entrant(pont, canal_equipe, f"SH1: ✓ R-{ref}").status_code == 200
        self._entrant(pont, canal_equipe, f"SH1: ✓ R-{ref}")                      # une fois par nom
        message.refresh_from_db()
        assert [a["nom"] for a in message.accuses] == ["SH1"]
        assert MessageCanalMeshCore.objects.count() == avant

    def test_accuse_inconnu_absorbe(self, pont, canal_equipe):
        avant = MessageCanalMeshCore.objects.count()
        assert self._entrant(pont, canal_equipe, "X: ✓ R-ffff").status_code == 200
        assert MessageCanalMeshCore.objects.count() == avant

    def test_recu_depuis_le_site_pour_un_message_entendu(self, pont, canal_equipe):
        r = self._entrant(pont, canal_equipe, "SH1: on arrive", cle_radio="1796295233:a3f2b1c0")
        assert r.status_code == 201, r.data
        message = MessageCanalMeshCore.objects.get(pk=r.data["id"])
        assert message.references_radio == ["a3f2"]
        url = reverse('messagecanalmeshcore-accuser', args=[message.id])
        assert pont.post(url).status_code == 200
        assert pont.post(url).status_code == 200                                    # idempotent
        envoyes = MessageCanalMeshCore.objects.filter(canal=canal_equipe, direction="SORTANT")
        assert [m.contenu for m in envoyes] == ["✓ R-a3f2"]
        message.refresh_from_db()
        assert message.accuses[0]["nous"] is True

    def test_lire_le_format(self):
        from core.accuses_radio import lire
        assert lire("SH1: ✓ R-A3F2") == ("SH1", "a3f2")
        assert lire("✓ R-a3f2") == (None, "a3f2")
        assert lire("Reçu ✓ R-a3f2 merci") is None
