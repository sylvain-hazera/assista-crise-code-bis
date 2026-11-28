#!/bin/bash
# Emplacements a privilegier pour de nouveaux repeteurs (Gironde), en tache de fond, puis mail.
#   nohup scripts/radio/emplacements-repeteurs.sh > /home/sylvain/repeteurs-gironde/calcul.log 2>&1 &
# Faible priorite (nice 19, io au repos), un seul coeur, 3 Go au plus. Relancable : il reprend
# les couvertures deja calculees. Envoie le resultat par mail, ou l'erreur si ca echoue.
set -uo pipefail
DEPOT="$(cd "$(dirname "$0")/../.." && pwd)"
ICI="${REPETEURS_DOSSIER:-/home/sylvain/repeteurs-gironde}"
DONNEES="$ICI/donnees"
TRAVAIL="${REPETEURS_TRAVAIL:-$ICI/travail}"
IMAGE="${REPETEURS_IMAGE:-assista-crise-backend:candidat}"
mkdir -p "$DONNEES" "$TRAVAIL"
exec 9>"$ICI/.verrou"; flock -n 9 || { echo ">>> un calcul est deja en cours"; exit 1; }

echec() {
  echo ">>> ECHEC : $1"
  tail -40 "$ICI/calcul.log" > "$TRAVAIL/erreur.txt" 2>/dev/null || echo "$1" > "$TRAVAIL/erreur.txt"
  python3 "$DEPOT/scripts/radio/envoyer_resultat.py" "[assista-crise] Emplacements de repeteurs : echec" "$TRAVAIL/erreur.txt"
  exit 1
}

echo "=== $(date -Is) debut"
# 1. Donnees IGN (licence ouverte), une fois.
cd "$DONNEES" || exit 1
if ! ls ./*/BDALTIV2/*/*/*.asc >/dev/null 2>&1; then
  curl -sfL -A client-carto -o bdalti.7z "https://data.geopf.fr/telechargement/download/BDALTI/BDALTIV2_2-0_25M_ASC_LAMB93-IGN69_D033_2021-05-11/BDALTIV2_2-0_25M_ASC_LAMB93-IGN69_D033_2021-05-11.7z" || echec "telechargement BD ALTI"
fi
if ! ls ./*/BDTOPO/*/*/*.gpkg >/dev/null 2>&1; then
  curl -sfL -A client-carto -o bdtopo.7z "https://data.geopf.fr/telechargement/download/BDTOPO/BDTOPO_3-5_TOUSTHEMES_GPKG_LAMB93_D033_2026-09-15/BDTOPO_3-5_TOUSTHEMES_GPKG_LAMB93_D033_2026-09-15.7z" || echec "telechargement BD TOPO"
fi
if ls ./*.7z >/dev/null 2>&1; then
  nice -n 19 docker run --rm --memory 512m -v "$DONNEES":/d -w /d alpine:latest sh -c \
    "apk add -q 7zip >/dev/null 2>&1 && for f in *.7z; do 7zz x -y -bd \"\$f\" >/dev/null || exit 1; done; chown -R $(id -u):$(id -g) /d" || echec "decompression"
  rm -f ./*.7z
fi

# 2. Repeteurs connus et communes (lecture seule).
SQL_REP="COPY (
  select 'public', nom, ST_X(ST_Transform(location,2154)), ST_Y(ST_Transform(location,2154)) from core_noeudpublicmeshcore
   where environment='PROD' and role in ('repeater','room') and location is not null and dernier_vu > now() - interval '30 days'
     and ST_Within(location, ST_MakeEnvelope(-1.7,44.0,0.6,45.8,4326))
  union all
  select 'association', nom, ST_X(ST_Transform(location,2154)), ST_Y(ST_Transform(location,2154)) from core_relaismeshcore
   where environment='PROD' and actif and location is not null and ST_Within(location, ST_MakeEnvelope(-1.7,44.0,0.6,45.8,4326))
) TO STDOUT WITH CSV"
SQL_COM="COPY (select nom, ST_X(p), ST_Y(p) from (select nom, ST_Transform(ST_SetSRID(ST_MakePoint(centre_longitude, centre_latitude),4326),2154) p
  from core_commune where departement_code='33' and centre_latitude is not null) c) TO STDOUT WITH CSV"
docker exec ac_db psql -U svc_dbmaint -d assista-db -X -q -c "$SQL_REP" > "$TRAVAIL/repeteurs.csv" || echec "lecture des repeteurs"
docker exec ac_db psql -U svc_dbmaint -d assista-db -X -q -c "$SQL_COM" > "$TRAVAIL/communes.csv" || echec "lecture des communes"
echo "  $(wc -l < "$TRAVAIL/repeteurs.csv") repeteurs, $(wc -l < "$TRAVAIL/communes.csv") communes"

# 3. Calcul.
nice -n 19 ionice -c 3 docker run --rm --name repeteurs-gironde --cpus 1 --memory 3g --memory-swap 3g \
  --user "$(id -u):$(id -g)" -e OMP_NUM_THREADS=1 -e OPENBLAS_NUM_THREADS=1 -e LIMITE_CANDIDATS="${LIMITE_CANDIDATS:-0}" \
  -v "$DEPOT/scripts/radio":/code:ro -v "$DONNEES":/data/donnees:ro -v "$TRAVAIL":/data/travail \
  --entrypoint python "$IMAGE" -u /code/emplacements_repeteurs.py /data/donnees /data/travail || echec "calcul"

# 4. Mail.
R="$TRAVAIL/resultat"
[ -s "$R/resume.txt" ] || echec "pas de resultat"
[ "${PAS_DE_MAIL:-0}" = 1 ] || python3 "$DEPOT/scripts/radio/envoyer_resultat.py" "[assista-crise] Emplacements de repeteurs en Gironde" \
  "$R/resume.txt" "$R/emplacements.csv" "$R/emplacements.gpx" "$R/emplacements.geojson" || echec "envoi du mail"
echo "=== $(date -Is) fini"
