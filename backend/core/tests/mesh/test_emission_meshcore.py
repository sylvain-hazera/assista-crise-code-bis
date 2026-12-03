"""Émission brute d'un message de canal MeshCore (core/emission_meshcore.py, 03/12/2026).

Le vecteur ci-dessous a été capturé le 03/12/2026 : la radio FR33BORD-SH5 (firmware compagnon,
région par défaut #fr) a émis « vecteur de test » sur #test, et le T-Deck SH1 a journalisé la
trame brute (0x88). Le construire à l'identique prouve qu'on parle exactement comme le firmware,
code de région compris.
"""
from core import decodeur_meshcore as dec
from core import emission_meshcore as em

HORODATAGE = 1796295233
TRAME_FIRMWARE = (
    "14b81f000040d9f3532b7836e4845595e9bc2bf93aff589fe733103ddd75ecbc1b0559cb8a651291e6359ff5"
    "71bbd82d6e22f1bc94eaf19706"
)


def test_reproduit_a_l_octet_pres_un_paquet_du_firmware():
    paquet = em.paquet_canal(dec.deriver_cle_canal("#test"), "FR33BORD-SH5", "vecteur de test", HORODATAGE, "fr")
    assert paquet.hex() == TRAME_FIRMWARE


def test_le_decodeur_relit_le_paquet():
    cle = bytes(range(16))
    paquet = em.paquet_canal(cle, "PC Talence", "Point de situation à 14h", 1796300000, "fr")
    decode = dec.decoder_paquet(paquet.hex())
    assert decode["entete"]["nom_charge"] == "GRP_TXT"
    assert decode["chemin"]["nombre_sauts"] == 0 and decode["chemin"]["taille_hash"] == 2
    charge = bytes.fromhex(decode["brut"])[6:]
    clair = dec.dechiffrer_canal(cle, charge[1:3], charge[3:])
    assert dec.lire_message_canal(clair) == {"horodatage": 1796300000, "expediteur": "PC Talence",
                                            "message": "Point de situation à 14h"}


def test_sans_region_inondation_simple():
    paquet = em.paquet_canal(bytes(16), "", "x", 1, region=None)
    assert paquet[0] == 0x15 and paquet[1] == em.CHEMIN_VIDE


def test_code_region_reserve():
    # 0000 et FFFF sont réservés par le firmware : jamais émis.
    for _ in range(3):
        code = em.code_region(em.cle_region("fr"), 5, b"abc")
        assert code not in (b"\x00\x00", b"\xff\xff")


def test_empreinte_ne_depend_pas_du_chemin():
    paquet = bytes.fromhex(TRAME_FIRMWARE)
    relaye = paquet[:5] + bytes([0x41]) + b"\xab\xcd" + paquet[6:]   # un saut ajouté par un relais
    assert em.empreinte_paquet(paquet) == em.empreinte_paquet(relaye)
    assert len(em.empreinte_paquet(paquet)) == 16


def test_message_trop_long_refuse():
    import pytest
    with pytest.raises(em.MessageTropLong):
        em.charge_canal(bytes(16), "X", "a" * 300, 1)
