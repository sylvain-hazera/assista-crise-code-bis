#!/bin/bash
# Déploiement courant sur .114 : reconstruit puis recrée les services donnés, rien d'autre.
#   scripts/114/deployer.sh backend frontend
#   scripts/114/deployer.sh proxy
# Remplace les `docker stop && docker rm && docker run ...` à la main.
set -euo pipefail
cd "$(dirname "$0")/../.."

COMPOSE=(docker compose -f docker-compose.114.yml)
[ $# -gt 0 ] || { echo "Usage : $0 <service> [service...]  (services : $("${COMPOSE[@]}" config --services | sort | tr '\n' ' '))"; exit 1; }

SERVICES=("$@")
# celery-worker tourne sur l'image du backend : toujours redéployé avec lui.
if printf '%s\n' "${SERVICES[@]}" | grep -qx backend && ! printf '%s\n' "${SERVICES[@]}" | grep -qx celery-worker; then
  SERVICES+=(celery-worker)
fi
# Même image pour le worker des travaux lourds (22/11/2026), l'ingestion des observateurs
# MeshCore, l'analyse des orages (19/11/2026), la sonnette (30/11/2026) et le coffre-fort, dont
# le code (core/coffre) vit dans cette image : oublié ici, il gardait l'ancien (22/12/2026).
for meme_image in celery-worker-lourd observateurs-meshcore orages blitzortung sonnette coffre-fort; do
  if printf '%s\n' "${SERVICES[@]}" | grep -qx backend && ! printf '%s\n' "${SERVICES[@]}" | grep -qx "$meme_image"; then
    SERVICES+=("$meme_image")
  fi
done

demande() { printf '%s\n' "${SERVICES[@]}" | grep -qx "$1"; }
etape() { printf '\n== %s\n' "$*"; }

# ── Avant de toucher à quoi que ce soit (22/12/2026) ────────────────────────────────────────
# Le script recréait tout d'un coup : migration au démarrage sans sauvegarde, pas d'image
# précédente à relancer, workers démarrés sur une base pas encore migrée, et il rendait 0 même
# quand le backend bouclait. Ce qui suit reprend ce que les scripts « d'un soir » faisaient à la main.
if demande backend; then
  if pgrep -f "pytest|gradle" >/dev/null; then
    echo "Un pytest ou un build Gradle tourne : attendre qu'il finisse." >&2; exit 1
  fi
  if [ "${SANS_SAUVEGARDE:-0}" != 1 ]; then
    etape "Sauvegarde de la base (SANS_SAUVEGARDE=1 pour s'en passer)"
    /home/sylvain/scripts/backup-assista-db.sh
    ls -t /home/sylvain/backups/assista-db/ | head -1
  fi
  etape "Image en service gardée sous :precedente"
  docker tag assista-crise-backend:prod assista-crise-backend:precedente
  retour_arriere() {
    cat >&2 <<'TXT'

ÉCHEC. Retour à l'image précédente (si une migration est passée, voir d'abord si l'ancien code la supporte) :
  docker tag assista-crise-backend:precedente assista-crise-backend:prod
  docker compose -f docker-compose.114.yml up -d --no-deps coffre-fort backend celery-worker celery-worker-lourd observateurs-meshcore orages blitzortung sonnette
  docker exec ac_proxy nginx -s reload
TXT
  }
  trap retour_arriere ERR
fi

# L'image d'analyse météo (service orages) est construite SUR celle du backend : le backend
# d'abord, sinon elle repartirait de l'ancienne image et embarquerait l'ancien code.
etape "Construction"
if demande backend; then
  "${COMPOSE[@]}" build backend
  AUTRES=()
  for s in "${SERVICES[@]}"; do [ "$s" = backend ] || AUTRES+=("$s"); done
  [ ${#AUTRES[@]} -eq 0 ] || "${COMPOSE[@]}" build "${AUTRES[@]}"
else
  "${COMPOSE[@]}" build "${SERVICES[@]}"
fi

if demande proxy; then
  # Le fichier est seulement copié à la construction : une faute passait, et tout le site tombait.
  etape "Contrôle de la configuration du proxy"
  docker run --rm --network assista-front --tmpfs /var/log/nginx-real --entrypoint nginx assista-crise-proxy:prod -t
fi

if demande backend; then
  # La migration d'abord, dans un conteneur jetable de la nouvelle image : si elle échoue, rien
  # n'a encore été recréé et le site tourne toujours. Les workers ne démarrent qu'ensuite.
  etape "Migrations"
  "${COMPOSE[@]}" run --rm --no-deps -T --entrypoint python backend manage.py migrate --noinput

  if demande coffre-fort; then
    etape "Le coffre d'abord"
    "${COMPOSE[@]}" up -d --no-deps coffre-fort
    for _ in $(seq 1 30); do
      [ "$(docker inspect -f '{{.State.Health.Status}}' ac_coffre_fort 2>/dev/null || echo absent)" = healthy ] && break
      sleep 2
    done
    [ "$(docker inspect -f '{{.State.Health.Status}}' ac_coffre_fort)" = healthy ] || { echo "Le coffre ne répond pas." >&2; false; }
  fi

  etape "Le backend, attendu avant le reste"
  "${COMPOSE[@]}" up -d --no-deps backend
  pret=0
  for _ in $(seq 1 60); do
    if docker exec ac_backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/branding/', timeout=3)" 2>/dev/null; then
      pret=1; break
    fi
    sleep 3
  done
  [ "$pret" = 1 ] || { echo "Le backend ne répond pas après trois minutes : docker logs --tail 50 ac_backend" >&2; false; }

  RESTE=()
  for s in "${SERVICES[@]}"; do [ "$s" = backend ] || [ "$s" = coffre-fort ] || RESTE+=("$s"); done
  [ ${#RESTE[@]} -eq 0 ] || "${COMPOSE[@]}" up -d --no-deps "${RESTE[@]}"
else
  "${COMPOSE[@]}" up -d --no-deps "${SERVICES[@]}"
fi

# ac_proxy résout backend/frontend une seule fois au démarrage : sans reload, il continue
# d'envoyer vers l'ancienne IP du conteneur recréé (502 par intermittence).
if demande backend || demande frontend; then
  docker exec ac_proxy nginx -s reload
fi
# Même chose un étage plus haut : le WAF garde l'ancienne adresse d'un proxy recréé (502
# partout, constaté le 02/12/2026).
if demande proxy; then
  docker exec ac_waf nginx -s reload
fi

trap - ERR
"${COMPOSE[@]}" ps "${SERVICES[@]}"
if demande backend; then
  echo
  echo "Image précédente gardée : assista-crise-backend:precedente"
fi
