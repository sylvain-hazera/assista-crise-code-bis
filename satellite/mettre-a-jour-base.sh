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
#
# Une connexion perdue au démarrage (réseau Docker pas encore stable) laissait psql attendre deux
# heures, serveur arrêté (BURDIGALA, 31/12/2026) : elle est maintenant vue en 30 s environ, et tout
# le contrôle est repris. Chaque étape peut être refaite sans dommage.
set -eu
export PGHOST="${PGHOST:-db}" PGUSER="$DB_USER" PGPASSWORD="$DB_PASS" PGCONNECT_TIMEOUT=10
ESSAIS="${ESSAIS:-5}"
PAUSE_S="${PAUSE_S:-5}"
VEILLE="keepalives_idle=10 keepalives_interval=5 keepalives_count=4 tcp_user_timeout=30000"

# psql_q <base> <options...>
psql_q() { b="$1"; shift; psql -v ON_ERROR_STOP=1 -qAt -d "dbname='$b' $VEILLE" "$@"; }

mettre_a_jour() (
    set -eu
    bases=$(psql_q postgres -c "select datname from pg_database where datallowconn")
    for base in $bases; do
        perimee=$(psql_q "$base" -c "select datcollversion is distinct from pg_database_collation_actual_version(oid)
                                     from pg_database where datname = current_database()")
        if [ "$perimee" = "t" ]; then
            echo "[$base] collation du système changée : reconstruction des index..."
            psql_q "$base" -c "REINDEX DATABASE \"$base\""
            psql_q postgres -c "ALTER DATABASE \"$base\" REFRESH COLLATION VERSION"
            echo "[$base] index reconstruits."
        fi
        avant=$(psql_q "$base" -c "select extversion from pg_extension where extname = 'postgis'")
        if [ -n "$avant" ]; then
            dispo=$(psql_q "$base" -c "select default_version from pg_available_extensions where name = 'postgis'")
            if [ "$avant" != "$dispo" ]; then
                echo "[$base] PostGIS $avant -> $dispo..."
                psql_q "$base" -c "select postgis_extensions_upgrade()" >/dev/null
                echo "[$base] PostGIS mis à niveau."
            fi
        fi
    done
)

for i in $(seq 1 60); do pg_isready -q -t 3 && break; sleep 2; done

essai=1
while :; do
    # Pas de `if mettre_a_jour` : le shell y ignorerait `set -e` à l'intérieur de la fonction.
    set +e; mettre_a_jour; code=$?; set -e
    [ "$code" -eq 0 ] && break
    if [ "$essai" -ge "$ESSAIS" ]; then
        echo "Contrôle de la base impossible après $ESSAIS essais (code $code)." >&2
        exit "$code"
    fi
    echo "Contrôle de la base interrompu (code $code), nouvel essai ($essai/$ESSAIS)..." >&2
    essai=$((essai + 1)); sleep "$PAUSE_S"
done
# template0 n'accepte pas de connexion : seule sa version de collation est à rafraîchir.
psql_q postgres -c "ALTER DATABASE template0 REFRESH COLLATION VERSION" >/dev/null 2>&1 || true
echo "Base à jour."
