#!/bin/bash
# Annonce les crises ouvertes sur le canal radio #ac-crises (backend/core/crises_radio.py), pour
# qu'une tablette de pilotage sans data sache qu'une crise est en cours a proximite et la
# rejoigne. Pas de celery-beat : cron toutes les 30 minutes, meme motif que
# cloturer-crises-proposees.sh. Installe par deployer-canaux-ouverts.sh.
set -euo pipefail
BACKEND=$(docker ps --format '{{.Names}}' | grep -xE 'ac_backend|backend' | head -1)
docker exec "$BACKEND" python manage.py annoncer_crises_radio
