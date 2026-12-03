#!/bin/bash
# Canaux ouverts, plan d'emplacements, bouton Recu, crises annoncees sur #ac-crises (03/12/2026).
# Contient aussi la livraison precedente (passerelles sans emplacement, migration 0410) si elle
# n'a pas encore ete deployee.
# DE NUIT : migrations 0410 et 0411 (additives). La base est sauvegardee d'abord.
#   1. sauvegarde de la base
#   2. backend (migrations), frontend (site + APK 0.46.0), pont MeshCore
#   3. canaux d'equipe par defaut alignes sur #ac-<dep>-<indicatif> (cle tiree du nom)
#   4. cron des annonces de crises (toutes les 30 min) et premiere annonce
#   5. controles
set -euo pipefail
cd "$(dirname "$0")/../.."
LAN=172.16.1.114
appel() { curl -s -A client-test --max-time 30 --resolve "www.assista-crise.fr:443:$LAN" "$@"; }

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Depot modifie (fichiers suivis) : deploiement refuse."; exit 1
fi
[ -f backend/core/migrations/0411_canaux_ouverts_plan_recu_crises.py ] || { echo "Migration 0411 absente : rien n'a ete touche."; exit 1; }

echo "=== 1/5 sauvegarde de la base ==="
/home/sylvain/scripts/backup-assista-db.sh || { echo ">>> sauvegarde en echec, arret"; exit 1; }
ls -lt /home/sylvain/backups/assista-db | sed -n 2p

echo "=== 2/5 deploiement ==="
docker tag assista-crise-backend:prod assista-crise-backend:avant-ouverts
docker tag assista-crise-frontend:prod assista-crise-frontend:avant-ouverts
docker tag assista-crise-meshcore-bridge:prod assista-crise-meshcore-bridge:avant-ouverts
scripts/114/deployer.sh backend frontend meshcore-ponts
sleep 3
docker exec ac_waf nginx -s reload || true
n=0
until [ "$(appel -o /dev/null -w '%{http_code}' https://www.assista-crise.fr/api/branding/)" = "200" ]; do
  n=$((n+1)); [ "$n" -ge 90 ] && { echo ">>> le serveur ne repond pas"; docker logs --tail 40 ac_backend; exit 1; }
  sleep 2
done
docker exec ac_backend python manage.py showmigrations core | tail -3

echo "=== 3/5 canaux d'equipe par defaut ==="
docker exec ac_backend python manage.py aligner_canaux_equipe

echo "=== 4/5 annonces des crises sur #ac-crises ==="
ligne="*/30 * * * * $PWD/scripts/114/annoncer-crises-radio.sh >> /home/sylvain/logs/annoncer-crises-radio.log 2>&1"
mkdir -p /home/sylvain/logs
if ! crontab -l 2>/dev/null | grep -q annoncer-crises-radio.sh; then
  ( crontab -l 2>/dev/null; echo "$ligne" ) | crontab -
  echo "cron installe : $ligne"
else
  echo "cron deja present"
fi
scripts/114/annoncer-crises-radio.sh || echo ">>> premiere annonce en echec (voir ci-dessus)"

echo "=== 5/5 controles ==="
echo "--- version publique (intervenant) :"; appel https://www.assista-crise.fr/mobile/version.json; echo
sleep 60
docker logs --since 2m ac_meshcore_ponts 2>&1 | grep -E "Connect|emplacement|brut|ERROR" | tail -10
echo
echo "Retour arriere si besoin : images *:avant-ouverts (migrations additives, elles peuvent rester)."
