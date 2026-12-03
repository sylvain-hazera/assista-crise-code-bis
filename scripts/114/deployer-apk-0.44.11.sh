#!/bin/bash
# Met en ligne l'APK 0.44.11 (01/12/2026) : rien ne part sans region, region par canal.
# Redeploie le site, qui sert l'APK. Sans migration. (Le proxy MeshCore est deja deploye.)
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Depot modifie (fichiers suivis) : deploiement refuse."; exit 1
fi
scripts/114/deployer.sh frontend
echo "--- version publiee"
curl -s -A client-test --resolve www.assista-crise.fr:443:172.16.1.114 https://www.assista-crise.fr/mobile/version.json; echo
