#!/bin/bash
# Animaux d'elevage (backend/core/elevage.py) : relance annuelle des detenteurs dont le lot n'a
# pas ete confirme depuis un an. Une fois par jour suffit ; chaque lot n'est relance qu'une fois
# par an.

set -euo pipefail

BACKEND=$(docker ps --format '{{.Names}}' | grep -xE 'ac_backend|backend' | head -1)

docker exec "$BACKEND" python manage.py relancer_eleveurs
