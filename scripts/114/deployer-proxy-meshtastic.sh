#!/bin/bash
# Deploie le proxy Meshtastic (01/12/2026) : il sert lui-meme la base des noeuds, que le noeud
# reel (memoire saturee) ne supporte plus d'envoyer. Sans migration. Les clients se reconnectent.
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Depot modifie (fichiers suivis) : deploiement refuse."; exit 1
fi
scripts/114/deployer.sh meshtastic-proxy
sleep 10
docker logs --since 1m ac_meshtastic_proxy 2>&1 | grep -E "INFO|WARNING|ERROR" | tail -8
