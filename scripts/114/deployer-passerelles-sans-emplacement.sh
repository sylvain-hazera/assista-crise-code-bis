#!/bin/bash
# Passerelles MeshCore sans emplacement (03/12/2026) : emission brute des canaux d'equipe
# (CMD_SEND_RAW_PACKET), echo des messages emis, menage des emplacements (page « Emplacements »
# des passerelles), et le site avec l'APK intervenant 0.45.9.
# DE NUIT : migration 0410 (additive). La base est sauvegardee d'abord.
#   1. sauvegarde de la base
#   2. backend (migration ; worker, observateurs suivent), frontend, pont MeshCore
#   3. controles
set -euo pipefail
cd "$(dirname "$0")/../.."
LAN=172.16.1.114
appel() { curl -s -A client-test --max-time 30 --resolve "www.assista-crise.fr:443:$LAN" "$@"; }

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Depot modifie (fichiers suivis) : deploiement refuse."; exit 1
fi
[ -f backend/core/migrations/0410_emission_brute_meshcore.py ] || { echo "Migration 0410 absente : rien n'a ete touche."; exit 1; }

echo "=== 1/3 sauvegarde de la base ==="
/home/sylvain/scripts/backup-assista-db.sh || { echo ">>> sauvegarde en echec, arret"; exit 1; }
ls -lt /home/sylvain/backups/assista-db | sed -n 2p

echo "=== 2/3 deploiement ==="
docker tag assista-crise-backend:prod assista-crise-backend:avant-brut
docker tag assista-crise-frontend:prod assista-crise-frontend:avant-brut
docker tag assista-crise-meshcore-bridge:prod assista-crise-meshcore-bridge:avant-brut
scripts/114/deployer.sh backend frontend meshcore-ponts
# backend/frontend recrees : ac_proxy recharge par deployer.sh ; le WAF aussi, par prudence.
sleep 3
docker exec ac_waf nginx -s reload || true

echo "=== 3/3 controles ==="
n=0
until [ "$(appel -o /dev/null -w '%{http_code}' https://www.assista-crise.fr/api/branding/)" = "200" ]; do
  n=$((n+1)); [ "$n" -ge 90 ] && { echo ">>> le serveur ne repond pas"; docker logs --tail 40 ac_backend; exit 1; }
  sleep 2
done
docker exec ac_backend python manage.py showmigrations core | tail -2
echo "--- version publique (intervenant) :"; appel https://www.assista-crise.fr/mobile/version.json; echo
echo "--- pont MeshCore (releve des emplacements apres ~30 s) :"
sleep 60
docker logs --since 2m ac_meshcore_ponts 2>&1 | grep -E "Connect|emplacement|brut|ERROR" | tail -10
echo
echo "Retour arriere si besoin : images *:avant-brut (la migration 0410 est additive, elle peut rester)."
