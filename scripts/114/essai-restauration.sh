#!/usr/bin/env bash
# Essai mensuel de restauration de la base (01/01/2027).
#
# Une sauvegarde jamais relue n'est pas une sauvegarde. La cle qui ouvre les sauvegardes chiffrees
# n'est pas sur ce serveur, volontairement : ce script ne peut donc pas relire l'archive .age. Il
# refait la meme extraction que backup-assista-db.sh (memes options) et la recharge dans une base
# jetable, sans reseau, effacee a la fin. Il prouve que l'extraction se recharge et qu'elle est
# complete ; ouvrir une archive avec la cle reste un geste a faire hors du serveur.
#
# Rien n'est ecrit en clair ailleurs que dans le volume de la base jetable, supprime avec elle.
# Sortie 0 et une ligne « OK » si tout concorde ; sinon un mail et une sortie non nulle.
set -uo pipefail
NOM=ac_essai_restauration
SOURCE=ac_db
BASE=assista-db
PLACE_MIN_GO=25
MAIL=/home/sylvain/scripts/send-cert-mail.py
TEMOINS="core_user core_institution core_crisis core_dossier core_request core_team django_migrations"
JOURNAL=$(mktemp)

nettoyer() { docker rm -fv "$NOM" > /dev/null 2>&1; rm -f "$JOURNAL"; }
echouer() {
  echo "$(date -Iseconds) ECHEC : $1"
  tail -5 "$JOURNAL" | cut -c1-300
  python3 "$MAIL" "[assista-crise] ECHEC de l'essai de restauration de la base" "$1

Les sauvegardes quotidiennes continuent, mais leur relecture n'est pas prouvee ce mois-ci." || true
  exit 1
}
# Un essai deja en cours garde sa base : on n'y touche pas.
if docker ps -a --format '{{.Names}}' | grep -qx "$NOM"; then echo "Un essai est deja en cours ($NOM)."; exit 2; fi
trap nettoyer EXIT

LIBRE=$(df --output=avail -BG /var/lib/docker | tail -1 | tr -dc 0-9)
[ "$LIBRE" -ge "$PLACE_MIN_GO" ] || echouer "Place disque insuffisante : ${LIBRE} Go libres, ${PLACE_MIN_GO} demandes."
IMAGE=$(docker inspect "$SOURCE" --format '{{.Config.Image}}') || echouer "Conteneur $SOURCE introuvable."
compter() { for t in $TEMOINS; do echo "select '$t', count(*) from $t;"; done; }

docker run -d --name "$NOM" --network none --memory 1g --cpus 1 -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_USER=svc_dbmaint \
  -e POSTGRES_DB=vide "$IMAGE" postgres -c fsync=off -c full_page_writes=off -c max_wal_size=2GB > /dev/null || echouer "La base jetable ne demarre pas."
PRETE=non
for _ in $(seq 1 60); do docker exec "$NOM" pg_isready -q -h 127.0.0.1 -U svc_dbmaint && { PRETE=oui; break; }; sleep 2; done
[ "$PRETE" = oui ] || echouer "La base jetable ne repond pas."
# Les roles ne sont pas dans pg_dump : sans eux, les droits ne se rechargent pas.
for R in $(docker exec "$SOURCE" psql -U svc_dbmaint -d "$BASE" -Atc "select rolname from pg_roles where rolname !~ '^pg_' and rolname <> 'svc_dbmaint'"); do
  docker exec "$NOM" psql -q -U svc_dbmaint -d vide -c "create role \"$R\"" >> "$JOURNAL" 2>&1
done
docker exec "$NOM" psql -q -U svc_dbmaint -d vide -c "create database \"$BASE\" template template0" >> "$JOURNAL" 2>&1 || echouer "Creation de la base jetable impossible."

AVANT=$(compter | docker exec -i "$SOURCE" psql -U svc_dbmaint -d "$BASE" -At)
DEBUT=$(date +%s)
nice -n 15 docker exec "$SOURCE" pg_dump -U svc_dbmaint --no-unlogged-table-data "$BASE" \
  | docker exec -i "$NOM" psql -q -v ON_ERROR_STOP=1 -U svc_dbmaint -d "$BASE" >> "$JOURNAL" 2>&1 || echouer "L'extraction ne se recharge pas."
APRES=$(compter | docker exec -i "$NOM" psql -U svc_dbmaint -d "$BASE" -At)
FIN=$(compter | docker exec -i "$SOURCE" psql -U svc_dbmaint -d "$BASE" -At)
# La production vit pendant l'essai : chaque table doit valoir ce qu'elle valait avant ou apres.
for t in $TEMOINS; do
  n=$(grep "^$t|" <<< "$APRES" | cut -d'|' -f2); a=$(grep "^$t|" <<< "$AVANT" | cut -d'|' -f2); f=$(grep "^$t|" <<< "$FIN" | cut -d'|' -f2)
  if [ -z "$n" ] || [ -z "$a" ] || [ -z "$f" ]; then echouer "Table $t absente ou illisible."; fi
  mini=$(( a < f ? a : f )); maxi=$(( a > f ? a : f ))
  if [ "$n" -lt "$mini" ] || [ "$n" -gt "$maxi" ]; then echouer "Table $t : $n lignes rechargees, $mini a $maxi attendues."; fi
done
echo "$(date -Iseconds) OK base rechargee en $(( ($(date +%s) - DEBUT) / 60 )) min, $(wc -w <<< "$TEMOINS") tables controlees."
