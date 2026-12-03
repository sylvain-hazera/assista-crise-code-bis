#!/bin/bash
# Remplace les deux ponts MeshCore (ac_meshcore_bridge, ac_meshcore_bridge_sh3) par le
# superviseur ac_meshcore_ponts, qui lance un pont par fiche de la page Compagnons MeshCore
# (01/12/2026). Sans migration. Coupure radio d'environ une minute.
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Depot modifie (fichiers suivis) : deploiement refuse."; exit 1
fi
COMPOSE=(docker compose -f docker-compose.114.yml)
"${COMPOSE[@]}" build meshcore-ponts
# Les anciens ponts d'abord : le noeud de Saugnac n'accepte qu'une connexion TCP a la fois.
docker stop ac_meshcore_bridge ac_meshcore_bridge_sh3 2>/dev/null || true
docker rm ac_meshcore_bridge ac_meshcore_bridge_sh3 2>/dev/null || true
"${COMPOSE[@]}" up -d --no-deps meshcore-ponts
sleep 40
docker logs --since 2m ac_meshcore_ponts 2>&1 | grep -v -E "httpx|httpcore" | grep -E "Superviseur|lanc|fiche|Fiche|Connexion TCP|Connecté|ERROR" | tail -12
