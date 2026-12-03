#!/bin/bash
# Deploie (01/12/2026), sans migration :
#  - le proxy MeshCore : rien ne sort de SH5 sans region (#fr par defaut) ;
#  - le site, qui sert l'APK 0.44.10 (rien ne sort sans region depuis l'appli).
# Le proxy redemarre : Home Assistant et les ponts se reconnectent seuls.
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Depot modifie (fichiers suivis) : deploiement refuse."; exit 1
fi
scripts/114/deployer.sh frontend meshcore-proxy
sleep 8
echo "--- proxy MeshCore"
docker logs --since 1m ac_meshcore_proxy 2>&1 | grep -E "Connect|gion" || true
echo "--- version publiee"
curl -s -A client-test --resolve www.assista-crise.fr:443:172.16.1.114 https://www.assista-crise.fr/mobile/version.json; echo
