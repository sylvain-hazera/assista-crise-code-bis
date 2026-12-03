#!/bin/bash
# APK "Pilotage" (02/12/2026) : telechargement prive depuis l'administration, main courante
# hors connexion (migration 0409, additive), APKs 0.45.2 (radios en USB, plusieurs radios par passerelle).
# DE NUIT : migration. La base est sauvegardee d'abord.
#   1. sauvegarde de la base
#   2. backend (migration), frontend (page + APK intervenant), proxy (location interne)
#   3. controles
set -euo pipefail
cd "$(dirname "$0")/../.."
LAN=172.16.1.114
appel() { curl -s -A client-test --max-time 30 --resolve "www.assista-crise.fr:443:$LAN" "$@"; }

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Depot modifie (fichiers suivis) : deploiement refuse."; exit 1
fi
[ -f backend/core/migrations/0409_journal_hors_connexion.py ] || { echo "Migration 0409 absente : rien n'a ete touche."; exit 1; }
PRIVE="${APK_PILOTAGE_HOTE:-$HOME/apk-pilotage}"
[ -f "$PRIVE/version.json" ] || { echo "APK pilotage non publiee ($PRIVE/version.json absent) : lancer scripts/publier-mobile.sh d'abord."; exit 1; }

echo "=== 1/3 sauvegarde de la base ==="
/home/sylvain/scripts/backup-assista-db.sh || { echo ">>> sauvegarde en echec, arret"; exit 1; }
ls -lt /home/sylvain/backups/assista-db | sed -n 2p

echo "=== 2/3 deploiement ==="
docker tag assista-crise-backend:prod assista-crise-backend:avant-pilotage
docker tag assista-crise-frontend:prod assista-crise-frontend:avant-pilotage
docker compose -f docker-compose.114.yml build proxy
# Configuration nginx verifiee avec les volumes du proxy en place, avant de le remplacer.
docker run --rm --network container:ac_proxy --volumes-from ac_proxy -v "$PRIVE":/var/www/apk-pilotage:ro --entrypoint nginx \
  assista-crise-proxy:prod -t \
  || { echo ">>> configuration nginx invalide : proxy inchange"; exit 1; }
scripts/114/deployer.sh backend frontend proxy
# Le proxy recree change d'adresse interne : le WAF garde l'ancienne tant qu'il n'est pas
# recharge (502 partout, constate le 02/12/2026). Rechargement seul, configuration inchangee.
sleep 3
docker exec ac_proxy nginx -s reload || true
docker exec ac_waf nginx -s reload

echo "=== 3/3 controles ==="
n=0
until [ "$(appel -o /dev/null -w '%{http_code}' https://www.assista-crise.fr/api/branding/)" = "200" ]; do
  n=$((n+1)); [ "$n" -ge 90 ] && { echo ">>> le serveur ne repond pas"; docker logs --tail 40 ac_backend; exit 1; }
  sleep 2
done
docker exec ac_backend python manage.py showmigrations core | tail -2
echo "--- version publique (intervenant) :"; appel https://www.assista-crise.fr/mobile/version.json; echo
echo "--- APK pilotage sans compte (attendu 401) : $(appel -o /dev/null -w '%{http_code}' https://www.assista-crise.fr/api/applications/pilotage/)"
echo "--- emplacement interne en direct (attendu 404) : $(appel -o /dev/null -w '%{http_code}' https://www.assista-crise.fr/apk-pilotage-interne/version.json)"
