# Service-pont MeshCore — phase de test

Connecte assista-crise à UN companion MeshCore réel (série USB, BLE ou TCP), pour valider le
matériel avant de construire la fonctionnalité définitive décrite dans le document de conception
« Maillage Terrain ». Voir `bridge.py` pour les détails et les limites connues.

Le proxy (`ac_meshcore_proxy` sur `.113`) sert plusieurs clients à la fois sur le même
companion réel : Home Assistant, un téléphone de test, le pont `ac_meshcore_bridge` de `.113`
lui-même, **et le pont de `.114` (site démonstration), qui s'y connecte à distance** — partage
volontaire du même companion physique entre les deux sites, pas une fuite de configuration.

## Préparer un companion de test

1. Créer une ligne `CompagnonMeshCore` via le Django admin (`/django-admin/core/compagnonmeshcore/`)
   ou directement via l'API (`POST /api/compagnons-meshcore/`) — noter son `id`.
2. Créer un compte utilisateur dédié pour le pont (pas votre compte personnel) — c'est lui qui
   s'authentifie auprès de l'API pour journaliser/envoyer les messages.

## Variables d'environnement

| Variable | Obligatoire | Exemple |
|---|---|---|
| `DJANGO_API_URL` | oui | `http://backend:8000/api` |
| `DJANGO_BRIDGE_EMAIL` | oui | adresse du compte de service du pont |
| `DJANGO_BRIDGE_PASSWORD` | oui | — |
| `COMPAGNON_ID` | oui | l'UUID du `CompagnonMeshCore` créé ci-dessus |
| `COMPAGNON_NOM` | non | nom de la fiche du compagnon : la retrouve si elle a été supprimée puis recréée (nouvel identifiant) |
| `MESHCORE_CONNEXION_TYPE` | non (secours) | `TCP`, `SERIE` ou `BLE`. Depuis le 01/12/2026, le type, l'adresse et le port sont lus sur la fiche du compagnon à chaque connexion ; les variables `MESHCORE_*` ne servent qu'en secours (fiche injoignable ou champ vide) |
| `MESHCORE_TCP_HOST` / `MESHCORE_TCP_PORT` | si TCP | `192.168.1.50` / `5000` |
| `MESHCORE_SERIE_DEVICE` | si SERIE | `/dev/ttyUSB0` |
| `MESHCORE_BLE_ADRESSE` | si BLE | adresse MAC du companion |
| `POLL_INTERVAL_SECONDS` | non (def. 15) | fréquence d'interrogation des messages à envoyer |
| `LOG_LEVEL` | non (def. INFO) | passer en `DEBUG` pour voir les payloads bruts des événements |

## Bascule vers l'assista-crise local (satellite, profil Full)

Ajouté le 2026-09-17 : `DjangoClient` bascule automatiquement vers une cible locale quand
`satellite/etat_connectivite.py` signale le central `assista-crise.fr` hors-ligne (lu depuis
`FICHIER_ETAT_CONNECTIVITE`, un fichier partagé — ce pont ne refait jamais sa propre
vérification réseau). Absent = comportement historique inchangé (central uniquement), c'est le
cas de `.113`/`.114` et de tout satellite GW seul sans profil Full colocalisé.

**Comment le pont trouve l'adresse du backend local** (`resoudre_url_locale`, résolu une seule
fois au démarrage, pas re-sondé en boucle) — trois niveaux, dans cet ordre :
1. `LOCAL_API_URL` renseignée à la main dans `.env` → utilisée telle quelle, aucune détection.
   Utile si mDNS est bloqué sur le réseau, ou pour fixer une IP précise explicitement.
2. Sinon, test direct de `localhost:8010` (port du backend local d'un satellite) — cas le plus courant : pont et backend Full sur le
   MÊME Raspberry Pi, pas besoin de réseau pour se trouver.
3. Sinon, découverte mDNS (`_ac-local._tcp.local.`) — satellite à 2 Pi sur le même site (un Pi
   GW seul + un Pi Full séparé, voir le cadrage "Chantier B") : le backend local s'annonce
   lui-même via `satellite/annoncer_backend_local.py`.
4. Si rien de tout ça ne répond → pas de repli local, comportement historique (central
   uniquement).

| Variable | Obligatoire | Exemple |
|---|---|---|
| `LOCAL_API_URL` | non | `http://192.168.1.50:8010/api` — force l'étape 1, saute la détection |
| `LOCAL_BRIDGE_EMAIL` / `LOCAL_BRIDGE_PASSWORD` | oui si une cible locale existe | identifiants valides sur CE backend local (réutilise en pratique `DJANGO_SUPERUSER_EMAIL`/`PASSWORD`) |
| `FICHIER_ETAT_CONNECTIVITE` | non (def. `/var/run/satellite/etat_connectivite.json`) | — |

**Limite connue, non résolue à ce jour** : un `CompagnonMeshCore`/message n'a de sens des deux
côtés que s'il existe avec le MÊME UUID dans les deux bases (centrale et locale) — pas garanti
tant que la synchro locale -> centrale (cadrage "Chantier B") n'est pas construite. Cette
bascule évite au pont de rester bloqué sur un central injoignable ; elle ne résout pas encore
la réconciliation des données écrites pendant la coupure.

## Quand le serveur ou la radio ne répond pas (22/12/2026)

Le réseau radio sert quand il n'y a plus rien d'autre : ce que le pont entend ne doit pas
dépendre de l'état du serveur au même instant.

- **Messages entendus.** Chaque message reçu est écrit dans un fichier local *avant* le premier
  essai de remise au serveur, rejoué jusqu'à ce que le serveur l'accepte (toutes les 5 s, puis
  jusqu'à 60 s d'écart), et retrouvé au redémarrage du pont. Les copies du même message par
  d'autres relais ne sont pas gardées deux fois. Chaque remise porte `cle_pont` (la même à
  chaque nouvel essai) et `entendu_le` (l'heure d'écoute).
- **Messages à émettre.** Un message n'est dit « envoyé » qu'une fois parti. Si le serveur ne
  reçoit pas ce statut, le pont le lui rend au cycle suivant sans émettre une seconde fois.
- **Signe de vie.** Le pont touche un fichier `vivant-…` toutes les 30 s ; un pont figé cesse de
  le faire. Sonde possible pour le conteneur :
  `python stockage_local.py --verifier 180` (sort en erreur si un pont du dossier n'a plus donné
  signe de vie depuis 180 s).

| Variable | Défaut | Rôle |
|---|---|---|
| `PONT_DOSSIER_LOCAL` | sous-dossier du dossier temporaire | dossier du fichier des messages en attente et des signes de vie. **Y monter un volume** pour que la file survive à la recréation du conteneur (un simple redémarrage la conserve déjà) ; conteneur en lecture seule : volume ou tmpfs obligatoire |
| `PONT_FILE_PLAFOND` | `5000` | messages gardés au plus ; au-delà les plus anciens tombent (ligne d'erreur au journal) |
| `PONT_FILE_AGE_MAX_S` | 7 jours | âge au-delà duquel un message jamais accepté est abandonné (`0` = jamais) |
| `PONT_SIGNE_DE_VIE_INTERVALLE_S` | `30` | rythme du signe de vie |
| `BATTEMENT_INTERVALLE_S` | `300` | rythme auquel le pont redit son état au serveur tant que sa liaison tient |
| `BATTEMENT_ECHECS_AVANT_REPRISE` | `3` | vérifications de la radio restées sans réponse avant de fermer et rouvrir la session |

Le fichier s'appelle `entrants-meshcore-<identifiant du compagnon>.jsonl` (un par radio : le
superviseur fait tourner un pont par compagnon dans le même conteneur). Il contient le texte des
messages en clair le temps qu'ils attendent ; il n'est lisible que par le compte du pont et se
vide dès la remise.

Toutes les `BATTEMENT_INTERVALLE_S`, le pont demande l'heure à la radio (commande locale, rien
n'est émis sur les ondes). Si elle répond, il redit « connecté » au serveur ; après
`BATTEMENT_ECHECS_AVANT_REPRISE` vérifications sans réponse, il rapporte l'erreur, ferme la
session et la rouvre.

## `proxy.py` — variables d'environnement propres au proxy

Comme `bridge.py`, accepte `MESHCORE_CONNEXION_TYPE` = `TCP` (def., companion sur le LAN) ou
`SERIE` (companion branché en USB directement sur l'hôte du proxy — cas d'un satellite
Raspberry Pi, voir `satellite/docker-compose.yml`). Pas de BLE ici, contrairement à
`bridge.py` : ce proxy tourne sans interaction humaine pour l'appairage. En SERIE, utilise
`MESHCORE_SERIE_DEVICE` (voir plus haut) et `MESHCORE_SERIE_BAUDRATE` (non listé plus haut,
propre au proxy — def. `115200`), pas `MESHCORE_TCP_HOST`/`PORT`.

En plus de `LOG_LEVEL` ci-dessus :

| Variable | Obligatoire | Exemple |
|---|---|---|
| `PROXY_LISTEN_HOST` | non (def. `0.0.0.0`) | interface d'écoute locale |
| `PROXY_LISTEN_PORT` | non (def. `5050`) | port local partagé par plusieurs clients (HA, ce pont, etc.) |
| `PROXY_REGION_IMPOSEE` | non (def. vide) | région donnée à ce qui partirait sans région (ex. `fr` pour `#fr`) : « envoyer sans région » (SET_FLOOD_SCOPE [54,1]) et l'effacement de la région par défaut sont réécrits ; une région précise choisie par un client est gardée ; à chaque connexion, la région par défaut est posée si la radio n'en a pas |
| `RECONNECT_DELAY_SECONDS` | non (def. `5`) | délai avant nouvelle tentative si le companion réel se déconnecte |
| `PROXY_CLIENTS_AUTORISES` | non (def. vide) | adresses ou réseaux admis à se connecter, séparés par des virgules (`172.16.1.124, 172.18.0.0/16`) ; la machine du proxy l'est toujours. **Vide : toute machine qui joint le port parle à la radio** (émettre, lire les clés des canaux, la reconfigurer) — le proxy le rappelle à son démarrage. Penser aux réseaux Docker des ponts qui passent par le proxy |
| `PROXY_DELAI_ECRITURE_CLIENT_S` | non (def. `2`) | un client qui ne lit plus ce qu'on lui envoie depuis ce délai est déconnecté, pour ne pas retenir les autres |
| `PROXY_MDNS_ANNONCE` | non (def. `true`) | `false` pour désactiver l'annonce mDNS du proxy sur le LAN |
| `PROXY_MDNS_NOM` | non (def. hostname du conteneur) | nom d'instance mDNS — à fixer explicitement si le hostname Docker change à chaque recréation |

Le proxy s'annonce en mDNS (`_meshcore._tcp.local.`, `properties={"role": "proxy"}`) comme le
ferait un vrai nœud MeshCore sur le LAN — voir `satellite/decouverte_lan.py`. Sur un déploiement
Docker avec un réseau isolé (ex: `assista-back`), l'IP annoncée serait l'IP interne du
conteneur, pas joignable depuis le vrai LAN — c'est pourquoi `ac_meshcore_proxy` tourne
**en `--network host` sur `.113`**, voir ci-dessous.

## Déploiement réel sur `.113` (`ac_meshcore_proxy` + `ac_meshcore_bridge`)

Ces deux conteneurs ne sont **pas gérés par docker-compose** (contrairement au reste du projet)
— recréés manuellement à chaque changement de code, même image `assista-crise-code-bis-meshcore-bridge:latest`
pour les deux, `Cmd` différent :

```bash
# Rebuild après un changement de code (bridge.py, proxy.py ou requirements.txt) :
docker build -t assista-crise-code-bis-meshcore-bridge:latest -f meshcore-bridge/Dockerfile meshcore-bridge/

docker stop ac_meshcore_proxy ac_meshcore_bridge && docker rm ac_meshcore_proxy ac_meshcore_bridge

docker run -d --name ac_meshcore_proxy --network host \
  -e LOG_LEVEL=DEBUG -e MESHCORE_TCP_HOST=172.16.1.58 -e MESHCORE_TCP_PORT=5000 -e PROXY_LISTEN_PORT=5050 \
  --restart unless-stopped \
  assista-crise-code-bis-meshcore-bridge:latest python -u proxy.py

docker run -d --name ac_meshcore_bridge --network assista-back \
  -e MESHCORE_CONNEXION_TYPE=TCP -e MESHCORE_TCP_HOST=172.16.1.113 -e MESHCORE_TCP_PORT=5050 \
  -e LOG_LEVEL=DEBUG \
  -e DJANGO_API_URL=http://backend:8000/api \
  -e DJANGO_BRIDGE_EMAIL=<voir le compte de service existant> \
  -e DJANGO_BRIDGE_PASSWORD=<voir le compte de service existant> \
  -e COMPAGNON_ID=<UUID du CompagnonMeshCore> \
  --restart unless-stopped \
  assista-crise-code-bis-meshcore-bridge:latest python -u bridge.py
```

**`ac_meshcore_proxy` DOIT rester en `--network host`** (pas `assista-back`) pour que l'annonce
mDNS porte une IP réellement joignable sur le LAN (voir plus haut) — `ac_meshcore_bridge`, lui,
reste sur `assista-back` (il doit aussi joindre `backend:8000`) et se connecte au proxy via
l'IP LAN de `.113`, pas via le nom de conteneur Docker (qui ne résout plus une fois le proxy
sorti du réseau `assista-back`).

**Prérequis pare-feu (déjà en place sur `.113`, à ne pas oublier lors d'une réinstallation)** :
`ufw` bloque par défaut tout le trafic entrant, et un conteneur en `--network host` est vu par
le noyau comme un simple process de l'hôte — il lui faut donc une règle **`ALLOW IN`**, pas
`ALLOW FWD` (celle-ci ne vaut que pour la publication de port classique d'un conteneur en
réseau bridge, `docker run -p`, qui traverse le hôte plutôt que de s'y terminer) :
```bash
sudo ufw allow in 5050/tcp
```
Erreur rencontrée le 2026-09-17 : une règle `ALLOW FWD` avait été ajoutée par réflexe (le
schéma habituel pour un port docker publié), ce qui ne débloquait rien puisque le trafic vers ce
port en mode host ne "traverse" pas l'hôte, il s'y termine directement — `ufw status verbose`
doit montrer `5050/tcp ALLOW IN`, pas `FWD`.

## Lancer en local (sans Docker)

```
cd meshcore-bridge
pip install -r requirements.txt
export DJANGO_API_URL=http://localhost:8000/api
export DJANGO_BRIDGE_EMAIL=... DJANGO_BRIDGE_PASSWORD=...
export COMPAGNON_ID=...
export MESHCORE_CONNEXION_TYPE=TCP MESHCORE_TCP_HOST=192.168.1.50 MESHCORE_TCP_PORT=5000
python bridge.py
```

## Non vérifié — à confirmer au premier test matériel

- Noms exacts des champs dans les événements `CONTACT_MSG_RECV` et `SELF_INFO` (voir
  commentaires dans `bridge.py`, `LOG_LEVEL=DEBUG` affiche les payloads bruts pour ajuster).
- Comportement de `send_msg` si le companion ciblé a changé de chemin réseau (délai de
  réparation avant redécouverte, voir le document de conception).
- Comportement en cas de connexion série interrompue (câble débranché) — la reconnexion
  automatique de ce pont n'a été testée que sur le principe, pas en conditions réelles.
