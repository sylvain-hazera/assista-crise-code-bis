#!/bin/sh
# Mise à niveau de la base locale après un changement d'image PostgreSQL (20/12/2026).
#
# Lancé à chaque démarrage par le service `mettre-a-jour-base` (docker-compose.yml), avant le
# serveur. Ne fait rien si tout est à jour, sinon, pour chaque base :
#   - la bibliothèque C du système a changé (postgis 15-3.3 Debian 11 -> 15-3.7 Debian 13 :
#     glibc 2.31 -> 2.41) : les index triés par la collation ne sont plus fiables tant qu'ils
#     ne sont pas reconstruits -> REINDEX DATABASE puis REFRESH COLLATION VERSION ;
#   - PostGIS a changé de version : postgis_extensions_upgrade().
# Personne n'est sur place sur un satellite : c'est la seule façon d'enchaîner ces étapes.
set -eu
export PGHOST="${PGHOST:-db}" PGUSER="$DB_USER" PGPASSWORD="$DB_PASS" PGDATABASE=postgres
psql_q() { psql -v ON_ERROR_STOP=1 -qAt "$@"; }

for i in $(seq 1 60); do pg_isready -q && break; sleep 2; done

psql_q -c "select datname from pg_database where datallowconn" | while read -r base; do
    perimee=$(psql_q -d "$base" -c "select datcollversion is distinct from pg_database_collation_actual_version(oid)
                                    from pg_database where datname = current_database()" 2>/dev/null)
    if [ "$perimee" = "t" ]; then
        echo "[$base] collation du système changée : reconstruction des index..."
        psql_q -d "$base" -c "REINDEX DATABASE \"$base\""
        psql_q -c "ALTER DATABASE \"$base\" REFRESH COLLATION VERSION"
        echo "[$base] index reconstruits."
    fi
    if [ "$(psql_q -d "$base" -c "select count(*) from pg_extension where extname = 'postgis'")" = "1" ]; then
        avant=$(psql_q -d "$base" -c "select extversion from pg_extension where extname = 'postgis'")
        dispo=$(psql_q -d "$base" -c "select default_version from pg_available_extensions where name = 'postgis'")
        if [ "$avant" != "$dispo" ]; then
            echo "[$base] PostGIS $avant -> $dispo..."
            psql_q -d "$base" -c "select postgis_extensions_upgrade()" >/dev/null
            echo "[$base] PostGIS $(psql_q -d "$base" -c "select extversion from pg_extension where extname = 'postgis'")."
        fi
    fi
done
# template0 n'accepte pas de connexion : seule sa version de collation est à rafraîchir.
psql_q -c "ALTER DATABASE template0 REFRESH COLLATION VERSION" >/dev/null 2>&1 || true
echo "Base à jour."
