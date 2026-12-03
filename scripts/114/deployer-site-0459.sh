#!/bin/bash
# Redeploie le site seul (02/12/2026) : il sert l'APK intervenant 0.45.9 (une radio reseau sur un seul emplacement, choix Meshtastic, page pilotage 0.45.6-7,
# plusieurs radios par passerelle). Sans migration, sans toucher au proxy ni au WAF.
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Depot modifie (fichiers suivis) : deploiement refuse."; exit 1
fi
scripts/114/deployer.sh frontend
appel() { curl -s -A client-test --max-time 30 --resolve "www.assista-crise.fr:443:172.16.1.114" "$@"; }
sleep 3
echo "--- accueil : $(appel -o /dev/null -w '%{http_code}' https://www.assista-crise.fr/)"
echo "--- version publiee :"; appel https://www.assista-crise.fr/mobile/version.json; echo
