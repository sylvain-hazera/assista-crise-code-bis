#!/bin/sh
# Installer un satellite sur une machine qui n'a que Docker (NAS QNAP, Synology... ; 18/12/2026).
#
# Ni systemd, ni git, ni python3 sur la machine : l'installeur habituel (installer.sh) tourne dans
# l'image des outils (Dockerfile.agent), le dépôt et le socket Docker de la machine montés au même
# chemin. L'agent de mise à jour pilotée par le central est installé dès cette première fois,
# dans le conteneur `assista-satellite-agent` (redémarré seul avec la machine).
#
# Usage, dans le dossier où cloner le dépôt (sur un volume de données du NAS) :
#   docker run --rm -v "$PWD:$PWD" -w "$PWD" alpine/git clone --depth 1 https://github.com/sylvain-hazera/assista-crise-code-bis.git
#   sh assista-crise-code-bis/satellite/installer-nas.sh installer <JETON>
# Toute autre commande d'installer.sh passe de la même façon (demarrer, etat, acces-web...).
set -eu

SATELLITE="$(cd "$(dirname "$0")" && pwd)"
DEPOT="$(dirname "$SATELLITE")"
SOCKET="${DOCKER_SOCKET:-/var/run/docker.sock}"
[ -S "$SOCKET" ] || { echo "Socket Docker introuvable ($SOCKET) : DOCKER_SOCKET=... sh $0 $*" >&2; exit 1; }

docker build -q -f "$SATELLITE/Dockerfile.agent" -t assista-satellite-agent "$SATELLITE" >/dev/null
TERMINAL=""
[ -t 0 ] && TERMINAL="-it"
# shellcheck disable=SC2086
exec docker run --rm $TERMINAL --network host \
    -v "$DEPOT:$DEPOT" -v "$SOCKET:/var/run/docker.sock" -w "$SATELLITE" \
    -e ASSISTA_HOTE_NOM="$(hostname)" -e ASSISTA_INSTALLATION_NAS=1 -e ASSISTA_SANS_CONSTRUCTION="${ASSISTA_SANS_CONSTRUCTION:-}" \
    assista-satellite-agent ./installer.sh "$@"
