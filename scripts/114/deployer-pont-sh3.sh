#!/bin/bash
# Relance le pont MeshCore de Saugnac (SH3) sur sa nouvelle fiche et sa nouvelle adresse
# (10.255.255.48), 01/12/2026. Sans migration.
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Depot modifie (fichiers suivis) : deploiement refuse."; exit 1
fi
docker compose -f docker-compose.114.yml up -d --no-deps meshcore-bridge-sh3
sleep 20
docker logs --since 1m ac_meshcore_bridge_sh3 2>&1 | grep -v -E "httpx|httpcore" | grep -E "INFO|WARNING|ERROR" | tail -8
