#!/usr/bin/env bash
# Déploiement du coffre (05/12/2026) sur .114, en une commande :
#   scripts/114/deployer-coffre.sh
#
# 1. garde-fous : pas de pytest ni de construction en cours, assez de mémoire libre ;
# 2. clés du coffre (scripts/114/preparer-coffre.sh), puis sauvegarde de la configuration vers
#    le NAS AVANT tout (la clé privée doit y être avant la première fiche scellée), puis de la base ;
# 3. image du backend : l'actuelle est gardée sous :avant-coffre (retour arrière) ;
# 4. le coffre d'abord, attendu en bonne santé ; puis backend et workers (la migration 0416
#    passe au démarrage : en production le registre et les pièces d'identité sont vides) et
#    Prometheus (réseau du coffre, nouvelles alertes) ;
# 5. vérifications de bout en bout, depuis le conteneur du backend.
#
# Retour arrière (affiché aussi en cas d'échec) :
#   docker tag assista-crise-backend:avant-coffre assista-crise-backend:prod
#   docker compose -f docker-compose.114.yml up -d --no-deps backend celery-worker celery-worker-lourd \
#       observateurs-meshcore orages blitzortung sonnette && docker exec ac_proxy nginx -s reload
# (les fiches créées entre-temps seraient scellées : l'ancien code ne les relirait pas.)
set -euo pipefail
cd "$(dirname "$0")/../.."
COMPOSE=(docker compose -f docker-compose.114.yml)
etape() { printf '\n== %s\n' "$*"; }
retour_arriere() {
    cat >&2 <<'TXT'

ÉCHEC. Retour arrière :
  docker tag assista-crise-backend:avant-coffre assista-crise-backend:prod
  docker compose -f docker-compose.114.yml up -d --no-deps backend celery-worker celery-worker-lourd observateurs-meshcore orages blitzortung sonnette
  docker exec ac_proxy nginx -s reload
TXT
}

etape "Garde-fous"
if pgrep -f "pytest|docker build|docker compose .*build|gradle" >/dev/null; then
    echo "Un pytest ou une construction tourne : attendre qu'il finisse." >&2; exit 1
fi
dispo=$(free -m | awk '/^Mem:/ {print $7}')
[ "$dispo" -ge 2000 ] || { echo "Seulement ${dispo} Mo disponibles (2000 requis) : rien fait." >&2; exit 1; }
echo "Mémoire disponible : ${dispo} Mo"

etape "Clés du coffre"
scripts/114/preparer-coffre.sh

etape "Sauvegardes (configuration avec la clé du coffre, puis base)"
/home/sylvain/scripts/backup-config-secrets.sh
/home/sylvain/scripts/backup-assista-db.sh
ls -t /home/sylvain/backups/assista-db/ | head -1

trap retour_arriere ERR

etape "Image actuelle gardée sous :avant-coffre, construction de la nouvelle"
docker tag assista-crise-backend:prod assista-crise-backend:avant-coffre
"${COMPOSE[@]}" build backend

etape "Le coffre"
"${COMPOSE[@]}" up -d --no-deps coffre-fort
for _ in $(seq 1 30); do
    etat=$(docker inspect -f '{{.State.Health.Status}}' ac_coffre_fort 2>/dev/null || echo absent)
    [ "$etat" = healthy ] && break
    sleep 2
done
[ "$etat" = healthy ] || { docker logs --tail 30 ac_coffre_fort; echo "Coffre : $etat" >&2; false; }
echo "ac_coffre_fort : $etat"

etape "Backend, workers et Prometheus"
scripts/114/deployer.sh backend prometheus

etape "Vérifications"
for _ in $(seq 1 60); do
    docker exec ac_backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/metrics', timeout=3)" 2>/dev/null && break
    sleep 3
done
docker exec ac_backend python manage.py showmigrations core 2>/dev/null | grep -q "\[X\] 0416_coffre_registre_pieces" \
    && echo "Migration 0416 appliquée." || { echo "Migration 0416 non appliquée." >&2; false; }
docker exec ac_backend python manage.py shell -c "
from coffre_fort import noyau
from core import coffre
assert coffre.actif(), 'clé publique absente du backend'
from django.conf import settings
assert not settings.COFFRE_CLE_PRIVEE, 'le backend ne doit pas avoir la clé privée'
class Fiche: pk = 'verification-deploiement'
f = Fiche()
f.__dict__['nom'] = coffre.Scelle(noyau.sceller_texte('ok', coffre._cle_publique(), 'Verification.nom'), 'Verification.nom')
coffre.ouvrir([f], motif='Vérification du déploiement', champs=['nom'])
assert f.__dict__['nom'] == 'ok'
print('Sceller puis ouvrir par le coffre : ok')
"
docker exec ac_coffre_fort tail -1 /journal/coffre.jsonl
docker exec ac_backend sh -c 'env | grep -c COFFRE_CLE_PRIVEE' | grep -qx 0 && echo "Aucune clé privée dans le backend."
if docker exec ac_coffre_fort python -c "import urllib.request; urllib.request.urlopen('https://example.org', timeout=4)" 2>/dev/null; then
    echo "ATTENTION : le coffre joint Internet (réseau non interne ?)" >&2
else
    echo "Le coffre ne joint pas l'extérieur."
fi
sleep 20
docker exec ac_prometheus wget -qO- 'http://127.0.0.1:9090/api/v1/query?query=up%7Bjob%3D%22coffre%22%7D' 2>/dev/null | grep -q '"1"\]' \
    && echo "Prometheus voit le coffre." \
    || echo "Prometheus ne voit pas encore le coffre (vérifier dans une minute : up{job=\"coffre\"})."
trap - ERR
etape "Coffre déployé. Image précédente : assista-crise-backend:avant-coffre (à retirer dans quelques jours)."
