#!/usr/bin/env bash
# =====================================================================================
#  INSTALLATION RECOMMANDÉE — une seule commande, aucune question (20/10/2026)
#
#    ./installer.sh installer <JETON>
#
#  Le jeton (et la commande complète, prête à copier) s'obtiennent sur la page Satellites du
#  central. Le script : installe Docker si besoin, enrôle ce satellite, ATTEND qu'un
#  administrateur clique « Valider » sur la page Satellites, récupère SEUL ses identifiants,
#  génère tous les secrets locaux, détecte les radios branchées (MeshCore / Meshtastic),
#  trouve la carte hors ligne du département, puis démarre. Interrompu (Ctrl+C, coupure) :
#  relancer `./installer.sh installer` (sans jeton) reprend où il en était.
#  Radio branchée plus tard : `./installer.sh connecter-noeud`.
# =====================================================================================
#
# Ancien parcours en deux temps (toujours accepté) détaillé ci-dessous.
#
# Wizard d'installation d'un satellite — voir le cadrage "Chantier B" (plan) : Raspberry Pi OS
# standard + Docker, PAS une image disque pré-construite (décision du 2026-09-17).
#
# En deux phases, parce que la validation d'un satellite est un geste humain volontaire côté
# central (SatelliteViewSet.valider, un administrateur clique dans la page Satellites) — ce
# script ne peut pas se l'auto-accorder, ni récupérer les identifiants à la place de cet
# administrateur (affichés UNE SEULE FOIS à qui clique "Valider") :
#
#   1. ./installer.sh enroler <jeton> <nom> <profil>
#        - jeton : généré par un administrateur central (page Satellites -> "Générer un
#          jeton"), valable 24h, usage unique.
#        - nom : nom de ce satellite (ex: "satellite-mairie-xyz").
#        - profil : gw ou full.
#      -> crée l'entrée EN_ATTENTE côté central, affiche l'UUID du satellite. Un administrateur
#         doit ensuite le valider depuis la page Satellites et vous communiquer les
#         identifiants affichés à cet instant (email + mot de passe), à saisir à l'étape 2.
#
#   2. ./installer.sh demarrer
#      -> installe Docker si besoin, demande les informations restantes de façon interactive
#         (identifiants reçus à l'étape 1, connexion au(x) nœud(s) radio), écrit .env, lance
#         `docker compose --profile <profil> up -d`.
#
# Nœud MeshCore : à l'étape "demarrer", en plus de SERIE/TCP, un troisième choix "AUCUN" permet
# d'installer sans nœud branché (demande utilisateur du 16/10 — scénario "installation sans
# nœud connecté, mais une vraie option") : meshcore-proxy est alors gardé à 0 réplique (--scale,
# voir phase_demarrer) plutôt que de planter au démarrage sur un device /dev inexistant — tout
# le reste du satellite (détection continue, assista-crise local en profil full, etc.)
# fonctionne normalement en l'attendant. Une fois le nœud branché (plus tard, scénario 2) :
#
#   3. ./installer.sh connecter-noeud
#      -> relance la détection ponctuelle (même outil que `detecter-noeud`), écrit le device/
#         l'identifiant CompagnonMeshCore trouvés dans .env, recrée meshcore-proxy (qui ne
#         plantera plus, le device existe désormais) et appliquer-config-proxy (pour qu'il
#         reparte avec le bon MESHCORE_COMPAGNON_ID).
#
# Non testé sur un vrai Raspberry Pi à ce jour (rédigé sans matériel sous la main, voir le
# commit qui l'introduit) — l'installation de Docker et la détection série sont les points à
# vérifier en priorité au premier vrai essai.
set -euo pipefail

REPERTOIRE_SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FICHIER_ENV="$REPERTOIRE_SCRIPT/.env"
# Mémoire de l'enrôlement (id, secret de récupération, profil, département...) : permet de
# reprendre `installer` après une interruption. Permissions restreintes (contient un secret).
FICHIER_ENROLEMENT="$REPERTOIRE_SCRIPT/.enrolement"

log() { echo "==> $*"; }
erreur() { echo "ERREUR : $*" >&2; exit 1; }

demander() {
    # demander "Question" "valeur_par_defaut" -> imprime la réponse sur stdout.
    local question="$1" defaut="${2:-}" reponse
    if [ -n "$defaut" ]; then
        read -r -p "$question [$defaut] : " reponse
        echo "${reponse:-$defaut}"
    else
        read -r -p "$question : " reponse
        echo "$reponse"
    fi
}

demander_secret() {
    local question="$1" reponse
    read -r -s -p "$question : " reponse
    echo >&2
    echo "$reponse"
}

verifier_prerequis() {
    command -v curl >/dev/null 2>&1 || erreur "curl est requis : sudo apt install -y curl"
    command -v python3 >/dev/null 2>&1 || erreur "python3 est requis : sudo apt install -y python3"
}

# Champ d'un objet JSON (vide si absent) -- python3 plutôt qu'un grep fragile : c'est un grep
# sur la mauvaise clé ("id" au lieu de "satellite_id") qui empêchait l'ancien parcours de
# mémoriser l'identifiant du satellite.
json_champ() {
    python3 -c 'import json,sys
try:
    v = json.loads(sys.argv[1]).get(sys.argv[2])
except Exception:
    v = None
print("" if v is None else v)' "$1" "$2"
}

json_champ_imbrique() {
    # json_champ_imbrique <json> <objet> <cle> -> valeur (vide si absente). Le branding arrive
    # dans un sous-objet : json_champ ne sait lire que la racine.
    python3 -c 'import json,sys
try:
    v = (json.loads(sys.argv[1]).get(sys.argv[2]) or {}).get(sys.argv[3])
except Exception:
    v = None
print("" if v is None else v)' "$1" "$2" "$3"
}

secret_aleatoire() {
    python3 -c 'import secrets; print(secrets.token_urlsafe(36))'
}

port_occupe() {
    # port_occupe <port> -> vrai si un programme de la machine écoute déjà sur ce port TCP
    if command -v ss >/dev/null 2>&1; then
        ss -ltnH 2>/dev/null | awk '{print $4}' | grep -Eq "[:.]$1\$"
    else
        (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
    fi
}

port_libre() {
    # port_libre <port souhaité> -> ce port s'il est libre, sinon le suivant libre
    local port="$1"
    while port_occupe "$port"; do port=$((port + 1)); done
    echo "$port"
}

fixer_env() {
    # fixer_env <CLE> <valeur> : remplace ou ajoute la ligne dans .env
    if grep -qE "^$1=" "$FICHIER_ENV"; then
        sed -i "s|^$1=.*|$1=$2|" "$FICHIER_ENV"
    else
        echo "$1=$2" >> "$FICHIER_ENV"
    fi
}

appliquer_branding() {
    # Charte graphique de l'institution propriétaire, FIGÉE À L'ENRÔLEMENT (13/11/2026).
    #
    # Sans elle, un satellite déployé par une association affichait « Assista-Crise » : on y
    # arrive par l'IP locale, donc aucun domaine ne correspond côté central et le branding
    # retombait sur le défaut. Sur un dispositif déployé au nom de l'association, en crise,
    # c'est la cohérence visuelle qui fait reconnaître l'outil comme le sien.
    #
    # Figée : un changement de logo côté central n'arrive ici qu'à la prochaine mise à jour
    # (git pull + ./installer.sh demarrer). Choix assumé — pas de rafraîchissement continu.
    # Mono-institution : un satellite appartient à une institution et à une seule.
    local nom logo_url
    nom="$(valeur_fichier "$FICHIER_ENROLEMENT" BRANDING_NOM)"
    [ -n "$nom" ] || return 0

    fixer_env SATELLITE_BRANDING_NOM "$nom"
    fixer_env SATELLITE_BRANDING_COULEUR_PRIMAIRE "$(valeur_fichier "$FICHIER_ENROLEMENT" BRANDING_COULEUR_PRIMAIRE)"
    fixer_env SATELLITE_BRANDING_COULEUR_SECONDAIRE "$(valeur_fichier "$FICHIER_ENROLEMENT" BRANDING_COULEUR_SECONDAIRE)"
    fixer_env SATELLITE_BRANDING_POLICE_TITRE "$(valeur_fichier "$FICHIER_ENROLEMENT" BRANDING_POLICE_TITRE)"
    fixer_env SATELLITE_BRANDING_POLICE_TEXTE "$(valeur_fichier "$FICHIER_ENROLEMENT" BRANDING_POLICE_TEXTE)"
    fixer_env SATELLITE_BRANDING_RESERVE_ACTIVE "$(valeur_fichier "$FICHIER_ENROLEMENT" BRANDING_RESERVE_ACTIVE)"

    # Le logo est téléchargé MAINTENANT, tant qu'internet est là : ensuite le satellite le
    # sert lui-même, hors ligne, depuis ./data/branding monté en lecture seule dans le backend.
    logo_url="$(valeur_fichier "$FICHIER_ENROLEMENT" BRANDING_LOGO_URL)"
    if [ -n "$logo_url" ]; then
        mkdir -p "$REPERTOIRE_SCRIPT/data/branding"
        local extension fichier
        extension="$(python3 -c 'import sys,os;from urllib.parse import urlparse
chemin = urlparse(sys.argv[1]).path
print((os.path.splitext(chemin)[1] or ".png").lower()[:5])' "$logo_url")"
        fichier="logo$extension"
        if [ -s "$REPERTOIRE_SCRIPT/data/branding/$fichier" ]; then
            # Déjà là : on ne retélécharge pas. Un satellite redémarre souvent hors ligne, et
            # écraser un logo valide par un échec réseau serait un recul.
            fixer_env SATELLITE_BRANDING_LOGO "/media/branding-satellite/$fichier"
        elif curl -fsSL --max-time 30 -o "$REPERTOIRE_SCRIPT/data/branding/.logo.part" "$logo_url" \
             && [ -s "$REPERTOIRE_SCRIPT/data/branding/.logo.part" ]; then
            # Téléchargé à part puis déplacé : un curl interrompu ne doit pas laisser un
            # fichier tronqué que le satellite servirait ensuite comme logo.
            mv "$REPERTOIRE_SCRIPT/data/branding/.logo.part" \
               "$REPERTOIRE_SCRIPT/data/branding/$fichier"
            fixer_env SATELLITE_BRANDING_LOGO "/media/branding-satellite/$fichier"
            log "Logo de « $nom » récupéré pour l'affichage hors ligne."
        else
            # Pas bloquant : la charte sans logo vaut mieux que pas de charte du tout, et le
            # logo se rattrapera au prochain démarrage avec internet.
            rm -f "$REPERTOIRE_SCRIPT/data/branding/.logo.part"
            log "AVERTISSEMENT : logo de « $nom » non téléchargé. Le satellite affichera son"
            log "nom et ses couleurs, sans logo. Réessayez avec : $0 demarrer"
        fi
    fi
    log "Charte graphique de « $nom » appliquée (figée : elle ne suivra un changement côté"
    log "central qu'à la prochaine mise à jour de ce satellite)."
}

cles_chiffrement() {
    # Clés de chiffrement des champs personnels du backend local (core/crypto_fields.py) :
    # sans elles il ne démarre pas (« FIELD_BLIND_INDEX_KEY n'est pas configurée », constaté le
    # 20/10/2026). Générées une seule fois : les changer rendrait les données locales illisibles.
    if [ -z "$(valeur_env FIELD_ENCRYPTION_KEY)" ]; then
        fixer_env FIELD_ENCRYPTION_KEY "$(python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
    fi
    if [ -z "$(valeur_env FIELD_BLIND_INDEX_KEY)" ]; then
        fixer_env FIELD_BLIND_INDEX_KEY "$(secret_aleatoire)"
    fi
    # Chiffrement des FICHIERS déposés sur place (core/file_crypto.py) : pièces d'identité,
    # justificatifs de qualification. Ajoutée le 13/11/2026 — elle manquait, et le dépôt d'une
    # pièce depuis un satellite échouait donc sur « FILE_ENCRYPTION_KEY n'est pas configurée ».
    # Le satellite démarrait quand même : l'erreur ne survient qu'à l'écriture d'un fichier,
    # ce qui la rendait invisible jusqu'à ce qu'un bénévole essaie.
    if [ -z "$(valeur_env FILE_ENCRYPTION_KEY)" ]; then
        fixer_env FILE_ENCRYPTION_KEY "$(python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
        log "Clé de chiffrement des fichiers générée POUR CE SATELLITE."
        log "ATTENTION : elle lui est propre et n'est pas partagée avec le central. Les pièces"
        log "justificatives déposées ici restent donc LOCALES — elles ne remontent pas, et le"
        log "central ne saurait pas les déchiffrer. Sauvegardez .env : cette clé perdue, les"
        log "fichiers déjà déposés sur place deviennent illisibles."
    fi
}

reglages_mqtt() {
    # Broker MQTT local du site (mosquitto-config/mosquitto.conf) : un mot de passe par compte,
    # généré une seule fois. Les régénérer couperait les nœuds radio déjà configurés sur place,
    # donc on ne remplace jamais une valeur existante.
    if [ -z "$(valeur_env MQTT_PONT_PASSWORD)" ]; then
        fixer_env MQTT_PONT_PASSWORD "$(secret_aleatoire)"
    fi
    if [ -z "$(valeur_env MQTT_PASSERELLE_PASSWORD)" ]; then
        fixer_env MQTT_PASSERELLE_PASSWORD "$(secret_aleatoire)"
    fi
    # IP du LAN sur laquelle publier le port 1883. Réécrite à chaque passage de l'installeur,
    # contrairement aux mots de passe : un satellite peut changer de réseau (déménagement,
    # nouvelle box), et une IP périmée rendrait le broker injoignable sans rien signaler.
    # Si plusieurs IP privées existent, on prend la première -- ips_privees exclut déjà les
    # réseaux internes de Docker.
    local ip_lan
    ip_lan="$(ips_privees | head -n1)"
    if [ -n "$ip_lan" ]; then
        fixer_env SATELLITE_LAN_IP "$ip_lan"
        log "Broker MQTT local publié sur $ip_lan:1883 (comptes « pont » et « passerelle »)."
    else
        # Jamais 0.0.0.0 en repli : mieux vaut un broker injoignable qu'un broker ouvert à tous.
        fixer_env SATELLITE_LAN_IP "127.0.0.1"
        log "ATTENTION : aucune IP privée détectée, broker MQTT limité à 127.0.0.1." \
            "Aucun nœud radio du réseau local ne pourra s'y connecter : renseignez" \
            "SATELLITE_LAN_IP dans .env puis relancez."
    fi
}

libelle_profil() {
    # En clair, pour qu'on voie tout de suite si c'est le bon : « gw » ne dit rien à personne.
    case "$1" in
        full) echo "COMPLET : passerelle radio + site local, consultable sur cette machine sans Internet" ;;
        gw|"") echo "PASSERELLE RADIO seule : relaie les radios vers le central, SANS site local (rien sur http://127.0.0.1)" ;;
        *) echo "$1" ;;
    esac
}

phase_reinitialiser() {
    # Remet la machine dans l'état « jamais enrôlée », pour repartir avec un nouveau jeton :
    # autre profil, autre collectivité. Rien n'est détruit sans confirmation, et la
    # configuration (dont les clés de chiffrement de la base locale) est mise de côté, pas effacée.
    local sauvegarde="$HOME/sauvegarde-satellite/$(date +%Y%m%d-%H%M%S)"
    if [ ! -f "$FICHIER_ENROLEMENT" ] && [ ! -f "$FICHIER_ENV" ]; then
        log "Cette machine n'est pas enrôlée : rien à réinitialiser. Lancez : $0 installer <JETON>"
        return 0
    fi
    echo
    log "Cette machine est enrôlée :"
    log "    satellite    : $(valeur_fichier "$FICHIER_ENROLEMENT" SATELLITE_NOM 2>/dev/null)"
    log "    collectivité : $(valeur_fichier "$FICHIER_ENROLEMENT" INSTITUTION 2>/dev/null)"
    log "    profil       : $(libelle_profil "$(valeur_fichier "$FICHIER_ENROLEMENT" PROFIL 2>/dev/null)")"
    log "Réinitialiser arrête ses conteneurs et met sa configuration de côté dans :"
    log "    $sauvegarde"
    [ "$(demander "Continuer ? (oui/non)" "non")" = "oui" ] || erreur "Abandon : rien n'a été modifié."

    (cd "$REPERTOIRE_SCRIPT" && docker compose --profile gw --profile full down >/dev/null 2>&1) || true
    mkdir -p "$sauvegarde" && chmod 700 "$sauvegarde"
    local fichier
    for fichier in "$FICHIER_ENV" "$FICHIER_ENROLEMENT" "$REPERTOIRE_SCRIPT/.profil" "$REPERTOIRE_SCRIPT/.satellite_id"; do
        [ -f "$fichier" ] && mv "$fichier" "$sauvegarde/"
    done
    log "Configuration mise de côté."

    # La base locale (profil complet) : ses données sont chiffrées avec les clés qu'on vient de
    # mettre de côté. Une nouvelle installation en génère d'autres et ne saurait plus la lire.
    local volume
    volume="$(docker volume ls -q 2>/dev/null | grep -E '^satellite_postgres_data$' || true)"
    if [ -n "$volume" ]; then
        echo
        log "Une base locale existe ($volume). La prochaine installation ne pourra pas la relire"
        log "(nouvelles clés de chiffrement) : elle repartira d'une base neuve, remplie depuis le central."
        log "Ce qui a été saisi ici sans jamais remonter au central serait perdu."
        if [ "$(demander "Effacer cette base locale ? (oui/non)" "non")" = "oui" ]; then
            docker volume rm "$volume" >/dev/null && log "Base locale effacée."
        else
            log "Base locale conservée. Pour la reprendre plus tard, il faudra remettre le .env gardé dans"
            log "    $sauvegarde"
        fi
    fi
    echo
    log "Prêt pour un nouvel enrôlement : $0 installer <JETON>"
    log "Sur le central, pensez à révoquer l'ancienne ligne de cette machine (page Satellites)."
}

aligner_mot_de_passe_db() {
    # La base locale garde le mot de passe de sa toute première création (volume
    # postgres_data) : une réinstallation qui régénère DB_PASS faisait échouer le backend
    # (« password authentication failed for user », constaté le 20/10/2026). On réaligne
    # toujours la base sur .env, par la connexion locale du conteneur (sans mot de passe).
    local utilisateur mot_de_passe
    utilisateur="$(valeur_env DB_USER)"; mot_de_passe="$(valeur_env DB_PASS)"
    [ -n "$utilisateur" ] && [ -n "$mot_de_passe" ] || return 0
    (cd "$REPERTOIRE_SCRIPT" && docker compose --profile full up -d db >/dev/null)
    local i
    for i in $(seq 1 30); do
        (cd "$REPERTOIRE_SCRIPT" && docker compose --profile full exec -T db pg_isready -U "$utilisateur" -d assista-db >/dev/null 2>&1) && break
        sleep 2
    done
    if (cd "$REPERTOIRE_SCRIPT" && docker compose --profile full exec -T db \
            psql -q -U "$utilisateur" -d assista-db -c "ALTER USER \"$utilisateur\" PASSWORD '$mot_de_passe';" >/dev/null 2>&1); then
        log "Mot de passe de la base locale aligné sur .env."
    else
        log "Attention : mot de passe de la base locale non réaligné (voir docker compose logs db)."
    fi
}

ports_publies() {
    # Ports publiés par le profil full (backend local, application web) : si un autre programme les
    # occupe déjà sur la machine (ex. une autre appli en 8000, constaté le 20/10/2026 : « failed
    # to set up container networking ... external connectivity »), on prend le suivant libre.
    # Un port déjà tenu par CE satellite (relance) est gardé tel quel.
    local cle defaut service actuel
    # MQTT_PORT ajoute le 13/11/2026 : un satellite peut cohabiter avec un AUTRE broker deja
    # installe sur la machine (constate chez le satellite de la Loire, dont le 1883 etait pris).
    # Le broker echouait a lier son port, et `backend` ayant un depends_on dessus, `docker
    # compose up` rapportait un echec sur toute la pile.
    #
    # Conséquence à connaître : un noeud Meshtastic deja configure pour 1883 devra etre
    # reconfigure sur le port publie. La valeur retenue est affichee et ecrite dans .env.
    # MESHCORE_PROXY_PORT ajouté le 18/12/2026 : sur le NAS de BURDIGALA, le 5050 local est tenu
    # par un service QNAP (cc3-fastcgi) ; le proxy MeshCore, en réseau hôte, ne pouvait l'avoir.
    for cle_defaut_service in BACKEND_PORT:8010:backend WEB_PORT:80:frontend MQTT_PORT:1883:mosquitto \
                              MESHCORE_PROXY_PORT:5050:meshcore-proxy; do
        IFS=: read -r cle defaut service <<< "$cle_defaut_service"
        actuel="$(valeur_env "$cle")"; actuel="${actuel:-$defaut}"
        if port_occupe "$actuel" && [ -z "$(cd "$REPERTOIRE_SCRIPT" && docker compose ps -q "$service" 2>/dev/null)" ]; then
            local nouveau
            nouveau="$(port_libre "$((actuel + 1))")"
            log "Port $actuel déjà utilisé sur cette machine : $service publié sur $nouveau."
            actuel="$nouveau"
        fi
        fixer_env "$cle" "$actuel"
    done
}

ips_privees() {
    # Adresses IPv4 privées (RFC 1918) de la machine, hors réseaux internes de Docker : celles
    # par lesquelles un téléphone du site ouvre l'appli
    ip -4 -o addr show 2>/dev/null \
        | awk '$2 !~ /^(lo|docker|br-|veth|virbr)/ {split($4, a, "/"); print a[1]}' \
        | grep -E '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' || true
}

afficher_acces_web() {
    # URL de l'application locale et compte admin local (profil full uniquement)
    local port email mot_de_passe ip suffixe
    port="$(valeur_env WEB_PORT)"; port="${port:-80}"
    suffixe="$([ "$port" = "80" ] && echo "" || echo ":$port")"
    email="$(valeur_env DJANGO_SUPERUSER_EMAIL)"
    mot_de_passe="$(valeur_env DJANGO_SUPERUSER_PASSWORD)"
    echo
    echo "================  Accès à l'application du satellite (sans internet)  ================"
    echo "  Depuis un téléphone ou un PC connecté au même réseau (Wi-Fi / câble) :"
    local trouve=0
    for ip in $(ips_privees); do
        echo "    http://$ip$suffixe/"
        trouve=1
    done
    [ "$trouve" = 1 ] || echo "    http://<adresse IP de cette machine>$suffixe/   (aucune IP privée détectée)"
    echo "  Compte administrateur local :"
    echo "    identifiant  : ${email:-(non défini)}"
    # Le mot de passe ne s'affiche que devant quelqu'un (un terminal). Lancé par l'agent de
    # mise à jour, la sortie part dans un journal envoyé au central : constaté le 17/11/2026,
    # le mot de passe s'y retrouvait.
    if [ -t 1 ]; then
        echo "    mot de passe : ${mot_de_passe:-(non défini)}"
    else
        echo "    mot de passe : (affiché seulement dans un terminal : $0 acces-web)"
    fi
    echo "  Les comptes de l'institution sont aussi recopiés ici (synchronisation toutes les"
    echo "  5 min tant qu'internet est disponible) : chacun garde son identifiant habituel."
    echo "  Réafficher ces informations : $0 acces-web"
    echo "======================================================================================"
}

valeur_fichier() {
    # valeur_fichier <fichier> <CLE> -> valeur (vide si absente)
    { grep -E "^$2=" "$1" 2>/dev/null || true; } | tail -n1 | cut -d= -f2-
}

# Docker juste installé : l'utilisateur n'est pas encore dans le groupe "docker" (il faudrait
# se reconnecter) -- on passe alors par sudo plutôt que d'arrêter l'installation.
DOCKER_SUDO=0
docker() {
    if [ "$DOCKER_SUDO" = 1 ]; then sudo docker "$@"; else command docker "$@"; fi
}
preparer_acces_docker() {
    if command docker info >/dev/null 2>&1; then
        DOCKER_SUDO=0
    elif sudo docker info >/dev/null 2>&1; then
        DOCKER_SUDO=1
        log "Docker utilisé via sudo (reconnectez-vous plus tard pour vous en passer)."
    else
        erreur "Docker ne répond pas (même via sudo) : vérifiez son installation (sudo systemctl status docker)."
    fi
}

phase_enroler() {
    local jeton="$1" nom="$2" profil="$3" profil_api
    [ "$profil" = "gw" ] || [ "$profil" = "full" ] || erreur "profil doit être 'gw' ou 'full' (reçu : $profil)."
    # L'API (ProfilSatellite, backend/core/models.py) attend "GW"/"FULL" en majuscules — pas la
    # même convention que --profile de docker compose (minuscules) utilisé partout ailleurs
    # dans ce script. Trouvé en testant pour de vrai contre .113 (sinon 400 "profil requis",
    # message trompeur qui ne dit pas que c'est une question de casse).
    profil_api="$(echo "$profil" | tr '[:lower:]' '[:upper:]')"

    local central_url
    central_url="$(demander "URL du central" "https://assista-crise.fr")"

    log "Enrôlement auprès de $central_url..."
    local reponse code corps
    reponse="$(curl -sS -w '\n%{http_code}' -X POST "${central_url%/}/api/satellites/enroler/" \
        -H 'Content-Type: application/json' \
        -d "{\"jeton\": \"$jeton\", \"nom\": \"$nom\", \"profil\": \"$profil_api\"}")"
    code="$(echo "$reponse" | tail -n1)"
    corps="$(echo "$reponse" | sed '$d')"

    if [ "$code" != "201" ]; then
        erreur "L'enrôlement a échoué (HTTP $code) : $corps"
    fi

    log "Enrôlé avec succès :"
    echo "$corps"
    echo

    # Mémorisé à part (comme .profil) : .env n'existe pas encore à ce stade (créé par
    # phase_demarrer) — relu et écrit dans SATELLITE_ID à l'étape 2, nécessaire à la
    # synchronisation local -> central (sync-sortant, voir synchroniser_sortant.py).
    local satellite_id
    satellite_id="$(json_champ "$corps" satellite_id)"
    if [ -n "$satellite_id" ]; then
        echo "$satellite_id" > "$REPERTOIRE_SCRIPT/.satellite_id"
        log "Identifiant du satellite mémorisé ($satellite_id) — sera écrit dans .env à l'étape 2."
    else
        log "AVERTISSEMENT : impossible d'extraire l'identifiant du satellite de la réponse ci-dessus."
        log "Notez-le manuellement, vous devrez le renseigner dans SATELLITE_ID (fichier .env)."
    fi

    log "PROCHAINE ÉTAPE (humaine, côté central) : demandez à un administrateur de valider ce"
    log "satellite depuis la page Satellites — il obtiendra un email et un mot de passe affichés"
    log "UNE SEULE FOIS à cet instant. Notez-les, vous en aurez besoin pour : $0 demarrer"
}

demander_connexion_meshcore() {
    # Remplit par référence (nameref bash) les variables nommées $1 (connexion_type) et $2
    # (serie_device) -- mutualisé, SEULE façon d'appeler ceci depuis phase_demarrer (demande
    # utilisateur du 16/10 : "installation sans nœud connecté (mais une vraie option)").
    local -n _connexion_type="$1"
    local -n _serie_device="$2"
    local saisie
    saisie="$(demander "Connexion MeshCore : SERIE (USB), TCP (LAN) ou AUCUN (pas de nœud pour l'instant -- à connecter plus tard avec '$0 connecter-noeud')" "SERIE")"
    _connexion_type="$(echo "$saisie" | tr '[:lower:]' '[:upper:]')"
    case "$_connexion_type" in
        SERIE)
            echo
            log "Devices série détectés sur cette machine (préférez un nom /dev/serial/by-id/... :"
            log "il suit la radio, alors que /dev/ttyACM0 et /dev/ttyACM1 peuvent s'inverser au redémarrage) :"
            ls -l /dev/serial/by-id/ 2>/dev/null | sed -n 's/^.* \(usb-[^ ]*\) -> .*\/\(tty[^/]*\)$/  \/dev\/serial\/by-id\/\1  (\2)/p'
            ls /dev/ttyUSB* /dev/ttyACM* 2>/dev/null || echo "  (aucun trouvé — branchez le nœud puis relancez, ou choisissez AUCUN pour continuer sans)"
            echo
            _serie_device="$(demander "Device série du nœud MeshCore" "$(ls /dev/serial/by-id/* 2>/dev/null | head -n1 || true)")"
            _serie_device="${_serie_device:-/dev/ttyUSB0}"
            ;;
        TCP)
            _serie_device="/dev/ttyUSB0"
            ;;
        AUCUN)
            _serie_device="/dev/ttyUSB0"
            log "Installation sans nœud MeshCore pour l'instant — meshcore-proxy restera arrêté"
            log "(0 réplique) jusqu'à ce que vous lanciez : $0 connecter-noeud"
            ;;
        *)
            erreur "Connexion invalide : '$saisie' (attendu SERIE, TCP ou AUCUN)."
            ;;
    esac
}

installer_docker_si_absent() {
    # type -P : le binaire, pas la fonction docker() définie plus haut (qui existe toujours).
    if type -P docker >/dev/null 2>&1; then
        log "Docker déjà installé ($(docker --version))."
        return
    fi
    log "Docker absent — installation via le script officiel get.docker.com..."
    curl -fsSL https://get.docker.com | sh
    log "Docker installé. Vous devrez peut-être vous reconnecter (ou relancer ce script) pour"
    log "que l'appartenance au groupe 'docker' prenne effet sans sudo."
}

# Valeur d'une variable du .env du satellite (vide si absente).
valeur_env() {
    # `|| true` : une clé absente n'est pas une erreur (set -o pipefail arrêtait sinon le script
    # en silence sur un .env plus ancien, constaté le 20/10/2026).
    { grep -E "^$1=" "$FICHIER_ENV" 2>/dev/null || true; } | tail -n1 | cut -d= -f2-
}

garder_cle_signature() {
    # La clé publique qui signe les versions est COPIÉE ici une fois, hors du dépôt, et n'est
    # plus jamais remplacée automatiquement : l'agent de mise à jour ne fait confiance qu'à
    # cette copie. Si elle suivait le dépôt, il suffirait de pousser une nouvelle clé pour
    # faire accepter n'importe quelle version à tous les satellites -- la signature ne
    # protégerait plus de rien. Changer de clé se fait donc sur place, délibérément :
    # supprimer .cle-signature.pub puis relancer ce script.
    local source="$REPERTOIRE_SCRIPT/../backend/core/signature_satellites.pub"
    local cible="$REPERTOIRE_SCRIPT/.cle-signature.pub"
    [ -s "$cible" ] && return 0
    if grep -q '^ssh-ed25519 ' "$source" 2>/dev/null; then
        grep '^ssh-ed25519 ' "$source" > "$cible"
        chmod 644 "$cible"
        log "Clé de signature des mises à jour gardée sur ce satellite ($cible)."
    else
        log "Aucune clé de signature n'est encore publiée : ce satellite n'acceptera pas de"
        log "mise à jour à distance tant qu'une mise à jour sur place ne lui en aura pas donné une."
    fi
}

installer_agent_maj() {
    # Agent de mise à jour à distance (agent_mise_a_jour.py) : un minuteur systemd SUR LA
    # MACHINE, pas un conteneur -- une mise à jour remplace les conteneurs, et un conteneur
    # qui se mettrait à jour lui-même se couperait en plein travail. Idempotent : ne touche à
    # rien (et ne demande donc pas sudo) si l'installation est déjà en place et identique.
    # N'échoue JAMAIS l'installation : sans agent, le satellite fonctionne, il se met
    # seulement à jour à la main.
    garder_cle_signature
    if [ "${ASSISTA_AGENT_CONTENEUR:-}" = 1 ] || ! command -v systemctl >/dev/null 2>&1 || [ ! -d /run/systemd/system ]; then
        installer_agent_conteneur
        return 0
    fi
    local utilisateur dossier_unites service minuteur
    utilisateur="$(id -un)"
    dossier_unites="/etc/systemd/system"
    service="[Unit]
Description=Assista-Crise : mises a jour du satellite ordonnees par le central
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
User=$utilisateur
WorkingDirectory=$REPERTOIRE_SCRIPT
Environment=HOME=$HOME
ExecStart=/usr/bin/env python3 $REPERTOIRE_SCRIPT/agent_mise_a_jour.py
TimeoutStartSec=infinity"
    minuteur="[Unit]
Description=Assista-Crise : passage de l'agent de mise a jour du satellite

[Timer]
OnBootSec=3min
OnUnitInactiveSec=2min

[Install]
WantedBy=timers.target"

    if [ "$(cat "$dossier_unites/assista-satellite-maj.service" 2>/dev/null)" = "$service" ] \
        && [ "$(cat "$dossier_unites/assista-satellite-maj.timer" 2>/dev/null)" = "$minuteur" ] \
        && systemctl is-enabled --quiet assista-satellite-maj.timer 2>/dev/null; then
        return 0
    fi

    # Sans terminal (appel par l'agent lui-même, pendant une mise à jour) : sudo ne doit pas
    # attendre un mot de passe que personne ne saisira.
    local SUDO="sudo"
    [ -t 0 ] || SUDO="sudo -n"
    [ "$(id -u)" = 0 ] && SUDO=""
    log "Installation de l'agent de mise à jour à distance (systemd)..."
    if printf '%s\n' "$service" | $SUDO tee "$dossier_unites/assista-satellite-maj.service" >/dev/null \
        && printf '%s\n' "$minuteur" | $SUDO tee "$dossier_unites/assista-satellite-maj.timer" >/dev/null \
        && $SUDO systemctl daemon-reload \
        && $SUDO systemctl enable --now assista-satellite-maj.timer >/dev/null 2>&1; then
        # L'agent lance docker sans sudo : il faut que ce compte soit dans le groupe.
        if ! id -nG "$utilisateur" | tr ' ' '\n' | grep -qx docker; then
            $SUDO usermod -aG docker "$utilisateur" 2>/dev/null \
                || log "  Ajoutez ce compte au groupe docker : sudo usermod -aG docker $utilisateur"
        fi
        log "  Agent en service : ce satellite peut être mis à jour depuis la page Satellites."
    else
        log "  Agent NON installé (droits insuffisants). Le satellite fonctionne ; pour le"
        log "  mettre à jour à distance, relancer sur place : $0 demarrer"
    fi
}

installer_agent_conteneur() {
    # Sans systemd (NAS QNAP/Synology, installer-nas.sh ; 18/12/2026, satellite de BURDIGALA) :
    # l'agent tourne en boucle dans le conteneur `assista-satellite-agent`, HORS du projet compose
    # (une mise à jour remplace les conteneurs du projet, jamais celui-ci), relancé avec la
    # machine (--restart unless-stopped). Le dépôt et le socket Docker y sont montés au même
    # chemin que sur la machine. Idempotent ; n'échoue jamais l'installation.
    if [ "${ASSISTA_AGENT_EN_SERVICE:-}" = 1 ]; then
        return 0   # appelé par l'agent lui-même pendant une mise à jour : il ne se remplace pas
    fi
    local depot image actuelle
    depot="$(cd "$REPERTOIRE_SCRIPT/.." && pwd)"
    log "Agent de mise à jour à distance (conteneur, machine sans systemd)..."
    if ! docker build -q -f "$REPERTOIRE_SCRIPT/Dockerfile.agent" -t assista-satellite-agent "$REPERTOIRE_SCRIPT" >/dev/null 2>&1; then
        log "  Agent NON installé (image non construite). Le satellite fonctionne ; mise à jour sur place : $0 mettre-a-jour"
        return 0
    fi
    image="$(docker image inspect -f '{{.Id}}' assista-satellite-agent 2>/dev/null)"
    actuelle="$(docker inspect -f '{{.Image}} {{.State.Running}}' assista-satellite-agent 2>/dev/null || true)"
    if [ "$actuelle" = "$image true" ]; then
        return 0
    fi
    docker rm -f assista-satellite-agent >/dev/null 2>&1 || true
    if docker run -d --name assista-satellite-agent --restart unless-stopped --network host \
        -v "$depot:$depot" -v /var/run/docker.sock:/var/run/docker.sock -w "$REPERTOIRE_SCRIPT" \
        -e ASSISTA_AGENT_EN_SERVICE=1 -e ASSISTA_HOTE_NOM="${ASSISTA_HOTE_NOM:-$(hostname)}" \
        assista-satellite-agent >/dev/null; then
        log "  Agent en service (conteneur assista-satellite-agent) : ce satellite peut être mis à jour"
        log "  depuis la page Satellites. Journal : docker logs assista-satellite-agent"
    else
        log "  Agent NON installé (conteneur refusé). Le satellite fonctionne ; mise à jour sur place : $0 mettre-a-jour"
    fi
}

installer_ecran() {
    # Écran d'état sur la console de la machine (tty1), à la manière de Home Assistant OS :
    # IP, URL, liaison au central, version, mises à jour (ecran_etat.py). Rien de secret n'y
    # est affiché. `auto` (au démarrage) : seulement sur une machine SANS bureau graphique --
    # sur un poste de bureau, la première console peut porter l'affichage graphique, et la
    # prendre le perturberait ; on y installe alors l'écran à la demande ($0 ecran).
    # N'échoue jamais l'installation.
    local mode="${1:-auto}"
    if ! command -v systemctl >/dev/null 2>&1 || [ ! -d /run/systemd/system ]; then
        [ "$mode" = auto ] || log "systemd absent : écran d'état impossible ici (réafficher : $0 etat)."
        return 0
    fi
    if [ "$mode" = auto ] && systemctl is-active --quiet display-manager 2>/dev/null; then
        log "Bureau graphique détecté : écran d'état non installé sur la console (le voir : $0 etat ;"
        log "  l'installer quand même sur la console texte : $0 ecran)."
        return 0
    fi
    local utilisateur dossier_unites service SUDO="sudo"
    [ -t 0 ] || SUDO="sudo -n"
    [ "$(id -u)" = 0 ] && SUDO=""
    utilisateur="$(id -un)"
    dossier_unites="/etc/systemd/system"
    service="[Unit]
Description=Assista-Crise : ecran d'etat du satellite sur la console
After=network-online.target docker.service systemd-user-sessions.service
Wants=network-online.target
Conflicts=getty@tty1.service

[Service]
User=$utilisateur
SupplementaryGroups=tty docker
WorkingDirectory=$REPERTOIRE_SCRIPT
Environment=HOME=$HOME TERM=linux
ExecStart=/usr/bin/env python3 $REPERTOIRE_SCRIPT/ecran_etat.py --boucle
StandardInput=tty
StandardOutput=tty
TTYPath=/dev/tty1
TTYReset=yes
TTYVTDisallocate=yes
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target"
    if [ "$mode" = retirer ]; then
        $SUDO systemctl disable --now assista-satellite-ecran.service >/dev/null 2>&1 || true
        $SUDO rm -f "$dossier_unites/assista-satellite-ecran.service"
        $SUDO systemctl daemon-reload 2>/dev/null || true
        $SUDO systemctl start getty@tty1.service 2>/dev/null || true
        log "Écran d'état retiré : la console retrouve son invite de connexion."
        return 0
    fi
    if [ "$(cat "$dossier_unites/assista-satellite-ecran.service" 2>/dev/null)" = "$service" ] \
        && systemctl is-enabled --quiet assista-satellite-ecran.service 2>/dev/null; then
        return 0
    fi
    log "Installation de l'écran d'état sur la console (tty1)..."
    if printf '%s\n' "$service" | $SUDO tee "$dossier_unites/assista-satellite-ecran.service" >/dev/null \
        && $SUDO systemctl daemon-reload \
        && $SUDO systemctl enable --now assista-satellite-ecran.service >/dev/null 2>&1; then
        log "  Écran d'état en service sur l'écran de la machine. Console de connexion : Alt+F2."
    else
        log "  Écran d'état NON installé (droits insuffisants). Le voir dans un terminal : $0 etat"
    fi
}

phase_demarrer() {
    installer_docker_si_absent

    if [ -f "$FICHIER_ENV" ]; then
        log "Configuration existante réutilisée ($FICHIER_ENV)."
    else
        log "Configuration du satellite (Entrée pour garder la valeur par défaut entre crochets)."
        local central_url satellite_nom satellite_email satellite_password profil
        central_url="$(demander "URL du central" "https://assista-crise.fr")"
        satellite_nom="$(demander "Nom de ce satellite" "satellite-1")"
        satellite_email="$(demander "Email du compte de service (reçu de l'administrateur)" "")"
        satellite_password="$(demander_secret "Mot de passe du compte de service (reçu de l'administrateur)")"
        profil="$(demander "Profil (gw ou full)" "gw")"

        local connexion_type serie_device compagnon_id
        demander_connexion_meshcore connexion_type serie_device
        if [ "$connexion_type" = "AUCUN" ]; then
            compagnon_id=""
            touch "$REPERTOIRE_SCRIPT/.sans_noeud"
        else
            compagnon_id="$(demander "UUID du CompagnonMeshCore (laisser vide si pas encore créé)" "")"
            rm -f "$REPERTOIRE_SCRIPT/.sans_noeud"
        fi

        local satellite_id
        satellite_id="$(cat "$REPERTOIRE_SCRIPT/.satellite_id" 2>/dev/null || echo "")"
        satellite_id="$(demander "Identifiant du satellite (SATELLITE_ID, mémorisé à l'enrôlement)" "$satellite_id")"

        # "AUCUN" n'est compris que par ce script (voir .sans_noeud, le vrai signal lu par le
        # bloc docker compose up ci-dessous) -- jamais écrit tel quel dans .env, qui doit rester
        # une valeur SERIE/TCP valide pour tout autre lecteur (meshcore-proxy, appliquer-config-
        # proxy) -- SERIE ici n'est qu'un placeholder dormant tant que meshcore-proxy est à 0
        # réplique, remplacé par le vrai device dès `connecter-noeud`.
        local connexion_type_env
        connexion_type_env="$([ "$connexion_type" = "AUCUN" ] && echo "SERIE" || echo "$connexion_type")"

        cat > "$FICHIER_ENV" <<EOF
CENTRAL_URL=$central_url
SATELLITE_EMAIL=$satellite_email
SATELLITE_PASSWORD=$satellite_password
SATELLITE_ID=$satellite_id
SATELLITE_NOM=$satellite_nom
MESHCORE_CONNEXION_TYPE=$connexion_type_env
MESHCORE_SERIE_DEVICE=$serie_device
MESHCORE_TCP_HOST=
MESHCORE_TCP_PORT=5000
MESHCORE_PROXY_PORT=5050
MESHCORE_COMPAGNON_ID=$compagnon_id
LOCAL_API_URL=
LOG_LEVEL=INFO
EOF
        if [ "$profil" = "full" ]; then
            log "Profil full : quelques réglages supplémentaires."
            {
                echo "SECRET_KEY=$(demander_secret 'SECRET_KEY Django (une chaîne aléatoire longue)')"
                echo "DB_USER=assista_app"
                echo "DB_PASS=$(demander_secret 'Mot de passe de la base de données locale')"
                echo "DJANGO_SUPERUSER_EMAIL=$(demander 'Email admin local' "$satellite_email")"
                echo "DJANGO_SUPERUSER_PASSWORD=$(demander_secret 'Mot de passe admin local')"
                echo "SATELLITE_DEPARTEMENT=$(demander 'Code département (pour les tuiles offline)' '38')"
                echo "PMTILES_SOURCE=$(demander 'URL du build PMTiles (https://maps.protomaps.com/builds)' '')"
            } >> "$FICHIER_ENV"
        fi
        chmod 600 "$FICHIER_ENV"
        log "$FICHIER_ENV écrit (permissions restreintes — contient des identifiants)."

        # Le profil choisi à l'installation n'est pas relu automatiquement au prochain
        # `up -d` : on le mémorise à part pour que ce script sache quoi relancer.
        echo "$profil" > "$REPERTOIRE_SCRIPT/.profil"
    fi

    local profil
    profil="$(cat "$REPERTOIRE_SCRIPT/.profil" 2>/dev/null || demander "Profil à démarrer (gw ou full)" "gw")"

    # .sans_noeud (posé par demander_connexion_meshcore si "AUCUN" choisi, retiré dès
    # connecter-noeud) -- relu à CHAQUE lancement de phase_demarrer, pas seulement à la première
    # configuration ci-dessus, pour qu'un simple "demarrer" répété garde meshcore-proxy à 0
    # réplique tant que connecter-noeud n'a pas été lancé (sinon il planterait sur un device
    # /dev inexistant, voir docker-compose.yml:meshcore-proxy).
    local scale_args=()
    if [ -f "$REPERTOIRE_SCRIPT/.sans_noeud" ]; then
        log "Pas de nœud MeshCore connecté -- meshcore-proxy restera à 0 réplique jusqu'à :"
        log "  $0 connecter-noeud"
        scale_args=(--scale meshcore-proxy=0)
    fi

    # Périphériques série absents (PC sans radio branchée, nœud débranché) : docker compose
    # refuse de démarrer un service dont le device /dev n'existe pas, et fait alors échouer TOUT
    # le démarrage ("error gathering device information ... no such file or directory", constaté
    # le 20/10/2026 sur un PC portable). Le service concerné est mis en attente (0 réplique) ; le
    # reste du satellite démarre normalement. Rebrancher la radio puis relancer "demarrer".
    local connexion meshcore_dev meshtastic_dev
    connexion="$(valeur_env MESHCORE_CONNEXION_TYPE)"
    meshcore_dev="$(valeur_env MESHCORE_SERIE_DEVICE)"; meshcore_dev="${meshcore_dev:-/dev/ttyUSB0}"
    meshtastic_dev="$(valeur_env MESHTASTIC_SERIE_DEVICE)"; meshtastic_dev="${meshtastic_dev:-/dev/ttyACM0}"
    if [ ! -f "$REPERTOIRE_SCRIPT/.sans_noeud" ] && [ "${connexion:-SERIE}" = "SERIE" ] && [ ! -e "$meshcore_dev" ]; then
        log "Nœud MeshCore introuvable ($meshcore_dev) -- meshcore-proxy mis en attente (0 réplique)."
        scale_args+=(--scale meshcore-proxy=0)
    fi
    # Le pont MeshCore ne sert à rien sans relais radio, et s'arrête aussitôt sans compagnon
    # déclaré (COMPAGNON_ID vide) : il tournerait alors en boucle de redémarrage, ce que la mise
    # à jour à distance prend pour une panne (constaté le 14/12/2026). Il attend avec le relais.
    if [[ " ${scale_args[*]} " == *" meshcore-proxy=0 "* ]] || [ -z "$(valeur_env MESHCORE_COMPAGNON_ID)" ]; then
        log "Pas de compagnon MeshCore en service -- meshcore-bridge mis en attente (0 réplique)."
        scale_args+=(--scale meshcore-bridge=0)
    fi
    if [ -f "$REPERTOIRE_SCRIPT/.sans_meshtastic" ] || [ ! -e "$meshtastic_dev" ]; then
        log "Radio Meshtastic introuvable ($meshtastic_dev) -- meshtastic-bridge mis en attente (0 réplique)."
        scale_args+=(--scale meshtastic-bridge=0)
    fi

    # version affichée sur la page Satellites (signal de vie, etat_connectivite.py)
    fixer_env VERSION_LOGICIELLE "$(git -C "$REPERTOIRE_SCRIPT" rev-parse HEAD 2>/dev/null || echo inconnue)"
    if [ "$profil" = "full" ]; then
        cles_chiffrement
        # Rejouée à chaque démarrage, mais depuis le fichier d'enrôlement : les valeurs y
        # sont celles capturées le jour de l'enrôlement, donc la charte reste FIGÉE. C'est ce
        # passage qui la repose si quelqu'un a édité .env à la main, et qui rattrape un logo
        # dont le téléchargement avait échoué.
        appliquer_branding
        reglages_mqtt          # broker MQTT local : comptes et IP du LAN (profil full seulement)
        ports_publies
        aligner_mot_de_passe_db
    fi

    log "Démarrage (profil $profil)..."
    # ASSISTA_SANS_CONSTRUCTION=1 (18/12/2026) : images déjà présentes, construites ailleurs et
    # chargées (docker load). Le NAS de BURDIGALA ne sait pas construire l'interface : `npm install`
    # y échoue toujours en ENOENT sur le système de fichiers de Docker (noyau QNAP 5.10).
    local construire=(--build)
    [ "${ASSISTA_SANS_CONSTRUCTION:-}" = 1 ] && construire=()
    (cd "$REPERTOIRE_SCRIPT" && docker compose --profile "$profil" up -d "${construire[@]}" "${scale_args[@]}")

    installer_agent_maj
    installer_ecran auto

    log "Terminé. Vérifier l'état :"
    echo "  cd $REPERTOIRE_SCRIPT && docker compose --profile $profil ps"
    echo "  docker compose --profile $profil logs -f meshcore-proxy meshcore-bridge"
    if [ "$profil" = "full" ]; then
        afficher_acces_web
    fi
}

configurer_radios() {
    # Détecte TOUTES les radios branchées (outil detecter-noeud, mode DETECTION_TOUTES), les
    # enregistre au central et écrit leur configuration dans .env -- aucune question. Une radio
    # absente met simplement son service en attente (.sans_noeud / .sans_meshtastic).
    log "Recherche des radios branchées (MeshCore / Meshtastic)..."
    # Les services radio d'une installation existante tiennent les ports série ouverts : sondés
    # pendant qu'ils tournent, les radios ne répondent pas et aucune n'est reconnue (constaté le
    # 22/10/2026 à la mise à jour du satellite de la Loire). On les arrête le temps de la
    # détection ; phase_demarrer les relance juste après.
    local profil_actuel
    profil_actuel="$(cat "$REPERTOIRE_SCRIPT/.profil" 2>/dev/null || echo full)"
    (cd "$REPERTOIRE_SCRIPT" && docker compose --profile "$profil_actuel" stop \
        meshcore-bridge meshcore-proxy meshtastic-bridge surveiller-noeuds >/dev/null 2>&1 || true)
    # --build : sans lui, `run` réutilise l'image de détection construite à la première
    # installation, avec l'ancien code (constaté le 22/10/2026).
    local radios journal
    journal="$(mktemp)"
    radios="$(cd "$REPERTOIRE_SCRIPT" && docker compose --profile outillage run --build --rm -e DETECTION_TOUTES=true detecter-noeud 2>"$journal" | tail -n1)"
    [ -n "$radios" ] || { radios="[]"; log "  Détection en échec :"; tail -n 5 "$journal" | sed 's/^/    /'; }
    rm -f "$journal"

    local meshcore meshtastic
    meshcore="$(python3 -c 'import json,sys
r = [x for x in json.loads(sys.argv[1] or "[]") if x.get("protocole") == "meshcore"]
print(json.dumps(r[0]) if r else "")' "$radios" 2>/dev/null || true)"
    meshtastic="$(python3 -c 'import json,sys
r = [x for x in json.loads(sys.argv[1] or "[]") if x.get("protocole") == "meshtastic"]
print(json.dumps(r[0]) if r else "")' "$radios" 2>/dev/null || true)"

    if [ -n "$meshcore" ]; then
        local device compagnon
        device="$(json_champ "$meshcore" device)"; compagnon="$(json_champ "$meshcore" compagnon_id)"
        sed -i -e "s|^MESHCORE_CONNEXION_TYPE=.*|MESHCORE_CONNEXION_TYPE=SERIE|" \
               -e "s|^MESHCORE_SERIE_DEVICE=.*|MESHCORE_SERIE_DEVICE=$device|" \
               -e "s|^MESHCORE_COMPAGNON_ID=.*|MESHCORE_COMPAGNON_ID=$compagnon|" "$FICHIER_ENV"
        rm -f "$REPERTOIRE_SCRIPT/.sans_noeud"
        log "  MeshCore    : $device${compagnon:+ (enregistré au central)}"
    elif [ "$(valeur_env MESHCORE_CONNEXION_TYPE)" = "TCP" ] && [ -n "$(valeur_env MESHCORE_TCP_HOST)" ]; then
        # Nœud joint par le réseau (relier-noeud-tcp) : aucune radio USB à chercher, on le garde.
        rm -f "$REPERTOIRE_SCRIPT/.sans_noeud"
        log "  MeshCore    : nœud réseau $(valeur_env MESHCORE_TCP_HOST):$(valeur_env MESHCORE_TCP_PORT) conservé"
    elif [ "$(valeur_env MESHCORE_CONNEXION_TYPE)" = "SERIE" ] && [ -e "$(valeur_env MESHCORE_SERIE_DEVICE)" ]; then
        # Non reconnue au sondage mais déjà configurée et présente : on garde la configuration
        # plutôt que de couper une radio qui fonctionnait.
        rm -f "$REPERTOIRE_SCRIPT/.sans_noeud"
        log "  MeshCore    : non reconnue au sondage, configuration actuelle conservée ($(valeur_env MESHCORE_SERIE_DEVICE))"
    else
        touch "$REPERTOIRE_SCRIPT/.sans_noeud"
        log "  MeshCore    : aucune radio -- service en attente"
    fi
    if [ -n "$meshtastic" ]; then
        local device
        device="$(json_champ "$meshtastic" device)"
        if grep -q "^MESHTASTIC_SERIE_DEVICE=" "$FICHIER_ENV"; then
            sed -i "s|^MESHTASTIC_SERIE_DEVICE=.*|MESHTASTIC_SERIE_DEVICE=$device|" "$FICHIER_ENV"
        else
            echo "MESHTASTIC_SERIE_DEVICE=$device" >> "$FICHIER_ENV"
        fi
        rm -f "$REPERTOIRE_SCRIPT/.sans_meshtastic"
        log "  Meshtastic  : $device"
    elif [ ! -f "$REPERTOIRE_SCRIPT/.sans_meshtastic" ] && [ -e "$(valeur_env MESHTASTIC_SERIE_DEVICE)" ]; then
        log "  Meshtastic  : non reconnue au sondage, configuration actuelle conservée ($(valeur_env MESHTASTIC_SERIE_DEVICE))"
    else
        touch "$REPERTOIRE_SCRIPT/.sans_meshtastic"
        log "  Meshtastic  : aucune radio -- service en attente"
    fi
}

phase_installer() {
    local jeton="${1:-}" nom="${2:-}"
    installer_docker_si_absent
    preparer_acces_docker

    # --- 1. Enrôlement (ou reprise d'une installation interrompue)
    if [ -f "$FICHIER_ENROLEMENT" ]; then
        # Un enrôlement existe déjà : un NOUVEAU jeton serait ignoré sans un mot, et la machine
        # repartirait sur l'ancien profil et l'ancienne collectivité (trois réinstallations
        # perdues ainsi le 16/11/2026). On le dit, et on s'arrête.
        if [ -n "$jeton" ]; then
            echo
            log "Cette machine est DÉJÀ enrôlée :"
            log "    satellite    : $(valeur_fichier "$FICHIER_ENROLEMENT" SATELLITE_NOM)"
            log "    collectivité : $(valeur_fichier "$FICHIER_ENROLEMENT" INSTITUTION)"
            log "    profil       : $(libelle_profil "$(valeur_fichier "$FICHIER_ENROLEMENT" PROFIL)")"
            log "Le jeton que vous donnez ne serait pas utilisé. Deux possibilités :"
            log "  - continuer cette installation-là :       $0 installer"
            log "  - repartir de zéro avec le nouveau jeton : $0 reinitialiser   puis   $0 installer <JETON>"
            erreur "Rien n'a été modifié."
        fi
        log "Reprise de l'installation du satellite « $(valeur_fichier "$FICHIER_ENROLEMENT" SATELLITE_NOM) »"
        log "    pour $(valeur_fichier "$FICHIER_ENROLEMENT" INSTITUTION), profil $(libelle_profil "$(valeur_fichier "$FICHIER_ENROLEMENT" PROFIL)")."
    else
        [ -n "$jeton" ] || erreur "Usage : $0 installer <JETON>  (jeton et commande complète : page Satellites du central)"
        local central_url="${CENTRAL_URL:-https://assista-crise.fr}"
        nom="${nom:-${ASSISTA_HOTE_NOM:-$(hostname)}}"
        log "Enrôlement de « $nom » auprès de $central_url..."
        local reponse code corps
        reponse="$(curl -sS -w '\n%{http_code}' -X POST "${central_url%/}/api/satellites/enroler/" \
            -H 'Content-Type: application/json' \
            -d "{\"jeton\": \"$jeton\", \"nom\": \"$nom\", \"version_logicielle\": \"$(git -C "$REPERTOIRE_SCRIPT" rev-parse HEAD 2>/dev/null || echo inconnue)\"}")"
        code="$(echo "$reponse" | tail -n1)"
        corps="$(echo "$reponse" | sed '$d')"
        [ "$code" = "201" ] || erreur "Enrôlement refusé (HTTP $code) : $(json_champ "$corps" error) -- jeton expiré ou déjà utilisé ? Générez-en un nouveau sur la page Satellites."
        local satellite_id secret
        satellite_id="$(json_champ "$corps" satellite_id)"; secret="$(json_champ "$corps" secret_recuperation)"
        [ -n "$satellite_id" ] && [ -n "$secret" ] || erreur "Réponse d'enrôlement inattendue : $corps"
        umask 077
        cat > "$FICHIER_ENROLEMENT" <<EOF
CENTRAL_URL=${central_url%/}
SATELLITE_ID=$satellite_id
SECRET_RECUPERATION=$secret
SATELLITE_NOM=$(json_champ "$corps" nom)
PROFIL=$(json_champ "$corps" profil | tr '[:upper:]' '[:lower:]')
DEPARTEMENT=$(json_champ "$corps" departement)
INSTITUTION=$(json_champ "$corps" institution_nom)
BRANDING_NOM=$(json_champ_imbrique "$corps" branding nom_affichage)
BRANDING_LOGO_URL=$(json_champ_imbrique "$corps" branding logo_url)
BRANDING_COULEUR_PRIMAIRE=$(json_champ_imbrique "$corps" branding couleur_primaire)
BRANDING_COULEUR_SECONDAIRE=$(json_champ_imbrique "$corps" branding couleur_secondaire)
BRANDING_POLICE_TITRE=$(json_champ_imbrique "$corps" branding police_titre)
BRANDING_POLICE_TEXTE=$(json_champ_imbrique "$corps" branding police_texte)
BRANDING_RESERVE_ACTIVE=$(json_champ_imbrique "$corps" branding reserve_active)
EOF
        echo "$satellite_id" > "$REPERTOIRE_SCRIPT/.satellite_id"
        log "Enrôlé : « $nom » pour $(valeur_fichier "$FICHIER_ENROLEMENT" INSTITUTION) (profil $(valeur_fichier "$FICHIER_ENROLEMENT" PROFIL))."
        log "    => $(libelle_profil "$(valeur_fichier "$FICHIER_ENROLEMENT" PROFIL)")"
        log "    Ce n'est pas ce que vous attendiez ? Ctrl+C maintenant, ne validez pas sur le central,"
        log "    puis : $0 reinitialiser   et un nouveau jeton, du bon type, pour la bonne collectivité."
    fi
    local central_url satellite_id secret satellite_nom profil departement
    central_url="$(valeur_fichier "$FICHIER_ENROLEMENT" CENTRAL_URL)"
    satellite_id="$(valeur_fichier "$FICHIER_ENROLEMENT" SATELLITE_ID)"
    secret="$(valeur_fichier "$FICHIER_ENROLEMENT" SECRET_RECUPERATION)"
    satellite_nom="$(valeur_fichier "$FICHIER_ENROLEMENT" SATELLITE_NOM)"
    profil="$(valeur_fichier "$FICHIER_ENROLEMENT" PROFIL)"; profil="${profil:-gw}"
    departement="$(valeur_fichier "$FICHIER_ENROLEMENT" DEPARTEMENT)"

    # --- 2. Validation par un administrateur, puis identifiants récupérés automatiquement
    if [ ! -f "$FICHIER_ENV" ]; then
        echo
        log "ÉTAPE ADMINISTRATEUR : sur $central_url/admin/satellites, cliquez « Valider » sur la"
        log "ligne « $satellite_nom ». Ce script attend et continue tout seul (Ctrl+C possible :"
        log "relancez '$0 installer' pour reprendre)."
        local reponse code corps email password
        while true; do
            reponse="$(curl -sS -w '\n%{http_code}' -X POST "$central_url/api/satellites/$satellite_id/recuperer-identifiants/" \
                -H 'Content-Type: application/json' -d "{\"secret\": \"$secret\"}" 2>/dev/null || echo -e "\n000")"
            code="$(echo "$reponse" | tail -n1)"; corps="$(echo "$reponse" | sed '$d')"
            case "$code" in
                200) email="$(json_champ "$corps" email)"; password="$(json_champ "$corps" password)"; echo; break ;;
                202|000) printf '.'; sleep 10 ;;   # en attente de validation (ou réseau coupé : on réessaie)
                410) echo; erreur "Ce satellite a été révoqué sur le central." ;;
                *) echo; erreur "$(json_champ "$corps" error) (HTTP $code)" ;;
            esac
        done
        log "Validé : identifiants reçus automatiquement."

        # --- 3. Configuration complète, sans question (secrets générés ici, jamais affichés)
        umask 077
        cat > "$FICHIER_ENV" <<EOF
CENTRAL_URL=$central_url
SATELLITE_EMAIL=$email
SATELLITE_PASSWORD=$password
SATELLITE_ID=$satellite_id
SATELLITE_NOM=$satellite_nom
MESHCORE_CONNEXION_TYPE=SERIE
MESHCORE_SERIE_DEVICE=/dev/ttyUSB0
MESHCORE_TCP_HOST=
MESHCORE_TCP_PORT=5000
MESHCORE_PROXY_PORT=5050
MESHCORE_COMPAGNON_ID=
MESHTASTIC_SERIE_DEVICE=/dev/ttyACM0
LOCAL_API_URL=
LOG_LEVEL=INFO
EOF
        if [ "$profil" = "full" ]; then
            cat >> "$FICHIER_ENV" <<EOF
SECRET_KEY=$(secret_aleatoire)
DB_USER=assista_app
DB_PASS=$(secret_aleatoire)
DJANGO_SUPERUSER_EMAIL=admin-local@service.assista-crise.local
DJANGO_SUPERUSER_PASSWORD=$(secret_aleatoire)
SATELLITE_DEPARTEMENT=${departement:-38}
PMTILES_SOURCE=
EOF
        fi
        chmod 600 "$FICHIER_ENV"
        echo "$profil" > "$REPERTOIRE_SCRIPT/.profil"
        log "Configuration écrite ($FICHIER_ENV, lisible par vous seul)."
    fi

    # --- 4. Radios, puis démarrage
    configurer_radios
    phase_demarrer

    echo
    log "Satellite « $satellite_nom » installé (profil $profil). Il apparaît « Actif » sur la page"
    log "Satellites du central d'ici une minute. Radio branchée plus tard : $0 connecter-noeud"
}

phase_relier_noeud_tcp() {
    # relier-noeud-tcp <compagnon_id> <hôte> [port] (18/12/2026) : le satellite tient un nœud
    # MeshCore joint par le réseau (SH3 pour BURDIGALA) au lieu d'une radio branchée en USB.
    # Sans question. Le device série pointe sur /dev/null : docker compose refuse un service dont
    # le device n'existe pas, et un NAS n'a pas de /dev/ttyUSB0. Côté central, rattacher la fiche
    # au satellite (champ « satellite » de la passerelle) pour que le central s'en écarte.
    local compagnon="${1:-}" hote="${2:-}" port="${3:-5000}"
    [ -n "$compagnon" ] && [ -n "$hote" ] || erreur "Usage : $0 relier-noeud-tcp <identifiant de la passerelle> <hôte> [port]"
    [ -f "$FICHIER_ENV" ] || erreur "$FICHIER_ENV introuvable — installez d'abord : $0 installer <JETON>"
    fixer_env MESHCORE_CONNEXION_TYPE TCP
    fixer_env MESHCORE_TCP_HOST "$hote"
    fixer_env MESHCORE_TCP_PORT "$port"
    fixer_env MESHCORE_SERIE_DEVICE /dev/null
    fixer_env MESHCORE_COMPAGNON_ID "$compagnon"
    rm -f "$REPERTOIRE_SCRIPT/.sans_noeud"
    log "Nœud MeshCore relié en TCP : $hote:$port (passerelle $compagnon)."
    phase_demarrer
}

phase_connecter_noeud() {
    # Radio branchée après l'installation : même détection automatique que `installer`
    # (MeshCore et/ou Meshtastic), puis recréation des seuls services radio concernés.
    [ -f "$FICHIER_ENV" ] || erreur "$FICHIER_ENV introuvable — installez d'abord : $0 installer <JETON>"
    installer_docker_si_absent
    preparer_acces_docker
    configurer_radios
    phase_demarrer
}

phase_mettre_a_jour() {
    # Mise à jour complète : récupérer le code, puis redémarrer. Ajoutée le 13/11/2026 après
    # que Fred a lancé `./installer.sh` sans argument en croyant que c'était la commande de
    # mise à jour — le mode d'emploi ne la mentionnait que dans une parenthèse sur la ligne
    # `demarrer`, et le code de sortie 1 de l'aide ressemblait à une erreur.
    log "Récupération du code..."
    if ! git -C "$REPERTOIRE_SCRIPT" pull --ff-only; then
        erreur "git pull a échoué. Causes habituelles : pas de réseau, ou des modifications
locales dans le dépôt. Dans ce second cas : 'git -C $REPERTOIRE_SCRIPT status' pour voir quoi,
puis 'git stash' pour les mettre de côté."
    fi

    # RELANCE DU SCRIPT, et ce n'est pas une précaution de style : bash lit un script au fil de
    # son exécution. Si le `git pull` vient de remplacer CE fichier, poursuivre exécuterait un
    # mélange de l'ancienne et de la nouvelle version — un classique, et silencieux. On repart
    # donc proprement sur la version fraîchement récupérée.
    log "Redémarrage du satellite avec la nouvelle version..."
    exec "$0" demarrer
}

case "${1:-}" in
    mettre-a-jour)
        verifier_prerequis
        phase_mettre_a_jour
        ;;
    installer)
        verifier_prerequis
        phase_installer "${2:-}" "${3:-}"
        ;;
    reinitialiser)
        verifier_prerequis
        phase_reinitialiser
        ;;
    enroler)
        verifier_prerequis
        [ $# -eq 4 ] || erreur "Usage : $0 enroler <jeton> <nom> <gw|full>"
        phase_enroler "$2" "$3" "$4"
        ;;
    demarrer)
        verifier_prerequis
        phase_demarrer
        ;;
    connecter-noeud)
        verifier_prerequis
        phase_connecter_noeud
        ;;
    relier-noeud-tcp)
        verifier_prerequis
        shift
        phase_relier_noeud_tcp "$@"
        ;;
    acces-web)
        afficher_acces_web
        ;;
    etat)
        exec python3 "$REPERTOIRE_SCRIPT/ecran_etat.py"
        ;;
    ecran)
        [ "${2:-}" = retirer ] && installer_ecran retirer || installer_ecran force
        ;;
    *)
        echo "Usage :"
        echo "  $0 mettre-a-jour        # METTRE À JOUR : récupère le code et redémarre"
        echo "  $0 installer <JETON>    # installation complète, sans question (recommandé)"
        echo "  $0 installer            # reprendre une installation interrompue"
        echo "  $0 reinitialiser        # repartir de zéro : autre profil ou autre collectivité (puis installer <JETON>)"
        echo "  $0 connecter-noeud      # radio branchée après l'installation"
        echo "  $0 relier-noeud-tcp <passerelle> <hôte> [port]  # nœud MeshCore joint par le réseau"
        echo "  $0 demarrer             # redémarrer sans récupérer le code"
        echo "  $0 acces-web            # URL de l'application et compte admin local (profil full)"
        echo "  $0 etat                 # état du satellite : IP, URL, central, version, mises à jour"
        echo "  $0 ecran [retirer]      # cet état en permanence sur l'écran de la machine (console)"
        echo
        echo "Ancien parcours (installations commencées avant le 20/10/2026) :"
        echo "  $0 enroler <jeton> <nom> <gw|full>  puis  $0 demarrer"
        exit 1
        ;;
esac
