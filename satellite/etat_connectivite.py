"""Détecteur de connectivité au central (assista-crise.fr) — source de vérité PARTAGÉE pour
tout le reste du satellite (bannière "vous utilisez le local alors que le central est
joignable", écran TFT de statut, décision d'un satellite GW de vers qui relayer) : un seul
processus vérifie et écrit l'état dans un fichier, tous les autres composants le LISENT plutôt
que de refaire chacun leur propre requête réseau — voir le cadrage "Chantier B" section 5
("le health-check central doit tester assista-crise spécifiquement, pas la connectivité
internet brute", décision reprise ici côté satellite).

Écriture atomique (fichier temporaire puis renommage) : un lecteur concurrent (ex: le futur
script d'écran TFT, lu en boucle) ne doit jamais voir un JSON tronqué en cours d'écriture."""
import asyncio
import json
import logging
import os
import time

import httpx

logger = logging.getLogger("etat-connectivite")

CENTRAL_URL = os.environ.get("CENTRAL_URL", "https://assista-crise.fr").rstrip("/")
# Point d'accès dédié (SondeView côté central) : la vérification y est tracée comme
# « Vérification de fonctionnement » de CE satellite, pas comme une consultation anonyme en
# échec de la racine /api/ (2 900 lignes par jour dans la main courante avant le 22/10/2026).
CHEMIN_VERIFICATION = os.environ.get("CHEMIN_VERIFICATION", "/api/sonde/")
INTERVALLE_VERIFICATION_SECONDES = int(os.environ.get("INTERVALLE_VERIFICATION_SECONDES", "30"))
TIMEOUT_VERIFICATION_SECONDES = float(os.environ.get("TIMEOUT_VERIFICATION_SECONDES", "5"))
FICHIER_ETAT = os.environ.get("FICHIER_ETAT_CONNECTIVITE", "/var/run/satellite/etat_connectivite.json")

# Signal de vie au central (POST /api/satellites/<id>/contact/) : c'est lui qui fait passer le
# satellite « Actif » dans la page Satellites. Rien ne l'appelait jusqu'ici (constaté le
# 20/10/2026 : satellite approuvé, ponts radio actifs, mais « jamais contacté »).
SATELLITE_ID = os.environ.get("SATELLITE_ID", "")
SATELLITE_EMAIL = os.environ.get("SATELLITE_EMAIL", "")
SATELLITE_PASSWORD = os.environ.get("SATELLITE_PASSWORD", "")
VERSION_LOGICIELLE = os.environ.get("VERSION_LOGICIELLE", "")
INTERVALLE_CONTACT_SECONDES = int(os.environ.get("INTERVALLE_CONTACT_SECONDES", "120"))
# Écrit par annoncer_backend_local.py (profil full, réseau de l'hôte) : les adresses où les
# téléphones du site joignent le site local, transmises au central avec le signal de vie
# (23/11/2026). Absent en profil gw : rien n'est transmis.
FICHIER_ADRESSES = os.environ.get("FICHIER_ADRESSES_LOCALES", "/var/run/satellite/adresses_locales.json")


def lire_adresses_locales(fichier=None):
    try:
        with open(fichier or FICHIER_ADRESSES, encoding="utf-8") as f:
            donnees = json.load(f)
        return donnees if isinstance(donnees, dict) else None
    except (OSError, ValueError):
        return None


# Le jeton d'accès est gardé en mémoire et réutilisé (30/11/2026) au lieu d'une connexion à
# chaque signal de vie. Le central le fait vivre une heure : renouvelé au bout de 50 min, ou dès
# un refus 401.
DUREE_JETON_S = 50 * 60
_jeton = {"valeur": None, "obtenu": 0.0}


async def _jeton_d_acces(client: httpx.AsyncClient) -> str:
    if _jeton["valeur"] and time.monotonic() - _jeton["obtenu"] < DUREE_JETON_S:
        return _jeton["valeur"]
    reponse = await client.post(
        f"{CENTRAL_URL}/api/token/", json={"email": SATELLITE_EMAIL, "password": SATELLITE_PASSWORD},
        timeout=TIMEOUT_VERIFICATION_SECONDES,
    )
    reponse.raise_for_status()
    _jeton.update(valeur=reponse.json()["access"], obtenu=time.monotonic())
    return _jeton["valeur"]


async def signaler_contact(client: httpx.AsyncClient) -> bool:
    """Signal de vie avec le compte de service du satellite. Jamais d'exception : un échec est
    journalisé et retenté au prochain intervalle."""
    if not (SATELLITE_ID and SATELLITE_EMAIL and SATELLITE_PASSWORD):
        return False
    try:
        jeton = await _jeton_d_acces(client)
        corps = {"version_logicielle": VERSION_LOGICIELLE} if VERSION_LOGICIELLE else {}
        adresses = lire_adresses_locales()
        if adresses:
            corps["adresses_locales"] = adresses
        reponse = await client.post(
            f"{CENTRAL_URL}/api/satellites/{SATELLITE_ID}/contact/", json=corps,
            headers={"Authorization": f"Bearer {jeton}"},
            timeout=TIMEOUT_VERIFICATION_SECONDES,
        )
        reponse.raise_for_status()
        return True
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 401:
            _jeton["valeur"] = None
        logger.warning("Signal de vie au central refusé ou impossible : %s", exc)
        return False


async def verifier_une_fois(client: httpx.AsyncClient) -> bool:
    """En ligne = le SITE répond (même une erreur 4xx/5xx applicative prouve qu'on l'a
    atteint) — seule une erreur réseau/timeout signifie hors-ligne. Ne vérifie jamais juste
    "internet en général" (ex: pinguer 8.8.8.8) : un DNS local en panne ou un pare-feu qui
    bloque spécifiquement assista-crise.fr doivent compter comme hors-ligne même si le reste
    d'internet fonctionne."""
    try:
        reponse = await client.get(
            f"{CENTRAL_URL}{CHEMIN_VERIFICATION}", timeout=TIMEOUT_VERIFICATION_SECONDES,
            headers={"X-Sonde-Source": f"satellite:{SATELLITE_ID}"} if SATELLITE_ID else None,
        )
    except httpx.HTTPError:
        return False
    # 502, 503, 504 : le proxy répond mais le site est absent (redéploiement, panne). Le compter
    # en ligne faisait viser le central par les ponts, et les messages entendus se perdaient
    # (23/12/2026). Une autre erreur (4xx, 500) prouve que le site lui-même a répondu.
    return getattr(reponse, "status_code", 200) not in CODES_SITE_ABSENT


#: Réponses du proxy quand le site derrière lui ne répond pas.
CODES_SITE_ABSENT = (502, 503, 504)


def ecrire_etat(en_ligne: bool, depuis: float, fichier=None):
    fichier = fichier or FICHIER_ETAT
    os.makedirs(os.path.dirname(fichier), exist_ok=True)
    tmp = fichier + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({
            "en_ligne": en_ligne,
            "depuis": depuis,
            "derniere_verification": time.time(),
            "central_url": CENTRAL_URL,
        }, f)
    os.replace(tmp, fichier)


async def boucle(client=None, fichier_etat=None, une_seule_iteration=False):
    etat_precedent = None
    depuis = time.time()
    dernier_contact = 0.0
    ferme_client = client is None
    client = client or httpx.AsyncClient()
    try:
        while True:
            en_ligne = await verifier_une_fois(client)
            maintenant = time.time()
            if en_ligne != etat_precedent:
                logger.info(
                    "Changement d'état : %s -> %s",
                    etat_precedent, "EN_LIGNE" if en_ligne else "HORS_LIGNE",
                )
                depuis = maintenant
                etat_precedent = en_ligne
            ecrire_etat(en_ligne, depuis, fichier=fichier_etat)
            if en_ligne and maintenant - dernier_contact >= INTERVALLE_CONTACT_SECONDES:
                if await signaler_contact(client):
                    dernier_contact = maintenant
            if une_seule_iteration:
                return en_ligne
            await asyncio.sleep(INTERVALLE_VERIFICATION_SECONDES)
    finally:
        if ferme_client:
            await client.aclose()


if __name__ == "__main__":
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.run(boucle())
