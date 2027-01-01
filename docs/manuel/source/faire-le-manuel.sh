#!/usr/bin/env bash
# Pile du manuel de formation et fabrication du PDF (05/12/2026).
#
#   docs/manuel/source/faire-le-manuel.sh demarrer   crée ou relance la pile (http://127.0.0.1:8480)
#   docs/manuel/source/faire-le-manuel.sh captures   reprend les captures d'écran (manuel-captures.py) ; SEULEMENT=nom1,nom2 pour quelques-unes
#   docs/manuel/source/faire-le-manuel.sh document   fabrique docs/manuel/Manuel-Assista-Crise.docx et .pdf
#   docs/manuel/source/faire-le-manuel.sh arreter    arrête la pile (rien n'est effacé)
#
# La pile : une commune inventée, en exercice, sur une base à part (manuel-db). Rien ne touche
# la production. Elle vit hors du dépôt dans ~/manuel-assista :
#   backend.env, db.env   identifiants et clés de la pile (mode 600, jamais dans le dépôt)
#   fichiers/, statiques/ médias et statiques du backend de la pile
#   captures/manuel/      captures lues par fabriquer.js
#   node_modules/         docx (npm), d'après package.json ; refait par « npm ci » s'il manque
# La base est dans le volume nommé manuel_db_data.
set -euo pipefail

DEPOT="$(cd "$(dirname "$0")/../../.." && pwd)"
SOURCE="$DEPOT/docs/manuel/source"
M="${MANUEL_DIR:-$HOME/manuel-assista}"
RESEAU=manuel-net
IMAGE_BACKEND="${IMAGE_BACKEND:-assista-crise-backend:candidat}"
NODE="node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400"

existe() { docker container inspect "$1" >/dev/null 2>&1; }

demarrer() {
    docker network inspect "$RESEAU" >/dev/null 2>&1 || docker network create "$RESEAU" >/dev/null
    if ! existe manuel-db; then
        docker run -d --name manuel-db --network "$RESEAU" --security-opt no-new-privileges:true \
            --env-file "$M/db.env" -v manuel_db_data:/var/lib/postgresql/data assista-crise-db:prod >/dev/null
    else
        docker start manuel-db >/dev/null
    fi
    sleep 8
    # Même image que la base de production (20/12/2026) ; une base créée par l'ancienne image
    # (PostGIS 15-3.3, glibc 2.31) est mise à niveau ici : index, collation, PostGIS.
    docker exec -i -e PGHOST=localhost manuel-db sh -c 'DB_USER="$POSTGRES_USER" DB_PASS="$POSTGRES_PASSWORD" sh -s' \
        < "$DEPOT/satellite/mettre-a-jour-base.sh"
    if ! existe manuel-backend; then
        # Le code du dépôt monté en lecture seule : la pile suit la branche courante.
        # Lancé sous l'utilisateur courant : fichiers/ et statiques/ lui appartiennent.
        docker run -d --name manuel-backend --network "$RESEAU" --security-opt no-new-privileges:true -u "$(id -u):$(id -g)" \
            --env-file "$M/backend.env" \
            -v "$DEPOT/backend:/app:ro" -v "$M/fichiers:/app/media" -v "$M/statiques:/app/staticfiles" \
            "$IMAGE_BACKEND" sh -c 'export PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus-multiproc && mkdir -p "$PROMETHEUS_MULTIPROC_DIR" && exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers ${GUNICORN_WORKERS:-3} --timeout 60 --no-control-socket' >/dev/null
    else
        docker start manuel-backend >/dev/null
    fi
    sleep 8
    # Le conteneur migre aussi en démarrant : les deux à la fois se gênent (01/01/2027), on réessaie.
    for essai in 1 2 3 4; do
        docker exec manuel-backend python manage.py migrate --noinput 2>&1 | tail -2 && break
        [ "$essai" = 4 ] && { echo "Migrations impossibles : docker logs manuel-backend" >&2; exit 1; }
        sleep 10
    done
    # Le frontend est reconstruit à chaque fois : les captures montrent l'interface du jour.
    docker build -q -f "$DEPOT/frontend/Dockerfile.prod" -t manuel-frontend:latest "$DEPOT/frontend" >/dev/null
    docker rm -f manuel-frontend >/dev/null 2>&1 || true
    docker run -d --name manuel-frontend --network "$RESEAU" --security-opt no-new-privileges:true manuel-frontend:latest >/dev/null
    if ! existe manuel-proxy; then
        docker run -d --name manuel-proxy --network "$RESEAU" --security-opt no-new-privileges:true -p 127.0.0.1:8480:80 \
            -v "$SOURCE/nginx-manuel.conf:/etc/nginx/conf.d/default.conf:ro" nginx:alpine >/dev/null
    else
        docker start manuel-proxy >/dev/null
    fi
    # Platexco d'exemple (pages px-*) : sans lui, le manuel se remplissait de pages « 502 » (01/01/2027).
    if existe manuel-platexco; then docker restart manuel-platexco >/dev/null
    else echo "manuel-platexco absent : les captures px-* seront vides" >&2; fi
    sleep 3
    curl -s -o /dev/null -w 'site %{http_code}\n' http://127.0.0.1:8480/
    curl -s -o /dev/null -w 'api %{http_code}\n' http://127.0.0.1:8480/api/branding/
}

captures() {
    docker image inspect manuel-captures:latest >/dev/null 2>&1 \
        || docker build -t manuel-captures:latest -f "$SOURCE/Dockerfile.captures" "$SOURCE"
    mkdir -p "$M/captures/manuel"
    # Les comptes d'exemple n'ont pas de code de sécurité : leur délai repart, sinon la connexion
    # est refusée au bout de quinze jours (01/01/2027). Base d'exemple seulement.
    docker exec manuel-backend python manage.py shell -c "from datetime import timedelta; from django.utils import timezone; from core.models import User; User.objects.filter(second_facteur_exige_le__isnull=False).update(second_facteur_exige_le=timezone.now() + timedelta(days=14))" >/dev/null
    docker run --rm --network "$RESEAU" --memory 1500m -u "$(id -u):$(id -g)" -e HOME=/tmp -e SEULEMENT="${SEULEMENT:-}" \
        -v "$SOURCE:/m:ro" -v "$M/captures:/captures" manuel-captures:latest python /m/manuel-captures.py 2>&1 | tail -3
}

document() {
    if [ ! -d "$M/node_modules/docx" ]; then
        docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$SOURCE:/s:ro" -v "$M:/m" -w /m "$NODE" \
            sh -c 'cp /s/package.json /s/package-lock.json . && npm ci --omit=dev --no-audit --no-fund' >/dev/null
    fi
    docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -e NODE_PATH=/node_modules \
        -v "$SOURCE:/doc:ro" -v "$M/node_modules:/node_modules:ro" -v "$M/captures/manuel:/captures:ro" \
        -v "$DEPOT/docs/manuel:/sortie" -w /doc "$NODE" node fabriquer.js
    cd "$DEPOT/docs/manuel"
    zip -d Manuel-Assista-Crise.docx '*/' >/dev/null 2>&1 || true
    soffice --headless --convert-to pdf Manuel-Assista-Crise.docx >/dev/null
    echo "PDF : $DEPOT/docs/manuel/Manuel-Assista-Crise.pdf ($(pdfinfo Manuel-Assista-Crise.pdf 2>/dev/null | awk '/^Pages/ {print $2}') pages)"
}

arreter() {
    docker stop manuel-platexco manuel-proxy manuel-frontend manuel-backend manuel-db >/dev/null 2>&1 || true
    echo "Pile du manuel arrêtée."
}

case "${1:-}" in
    demarrer|captures|document|arreter) "$1" ;;
    *) sed -n '2,8p' "$0"; exit 1 ;;
esac
