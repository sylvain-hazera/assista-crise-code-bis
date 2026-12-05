#!/usr/bin/env bash
# Sort les clés et mots de passe du backend de backend.env vers des fichiers secrets Docker
# (05/12/2026, après l'attaque de Gironde Numérique). Un fichier par valeur, dans
# $SECRETS_DIR/cles/, propriétaire sylvain, groupe 10001 (appuser des conteneurs), mode 0440 :
# lisible par sylvain (sauvegardes) et par les conteneurs du backend, par personne d'autre.
#
#   scripts/114/preparer-secrets-backend.sh            prépare les fichiers (sans rien afficher)
#   scripts/114/preparer-secrets-backend.sh --retirer  ensuite, une fois le déploiement vérifié :
#                                                      retire ces valeurs de backend.env (copie
#                                                      gardée en backend.env.avant-secrets)
#
# Le mot de passe de Redis est tiré au hasard la première fois, puis gardé.
# Les fichiers existants ne sont jamais écrasés : pour changer une clé, supprimez son fichier.
set -euo pipefail

SECRETS_DIR="${SECRETS_DIR:-/home/sylvain/.config/assista-crise/secrets}"
ENV_FILE="$SECRETS_DIR/backend.env"
CLES="$SECRETS_DIR/cles"
# nom du fichier secret = variable de backend.env
declare -A VARIABLES=(
    [django_secret_key]=SECRET_KEY
    [db_pass]=DB_PASS
    [field_encryption_key]=FIELD_ENCRYPTION_KEY
    [field_blind_index_key]=FIELD_BLIND_INDEX_KEY
    [file_encryption_key]=FILE_ENCRYPTION_KEY
    [oidc_rsa_private_key]=OIDC_RSA_PRIVATE_KEY
    [grafana_jwt_private_key]=GRAFANA_JWT_PRIVATE_KEY
)

valeur() {   # la valeur brute (format raw du compose : tout ce qui suit le premier =)
    grep -m1 "^$1=" "$ENV_FILE" | cut -d= -f2- || true
}

if [ "${1:-}" = "--retirer" ]; then
    for nom in "${!VARIABLES[@]}"; do
        [ -s "$CLES/$nom" ] || { echo "Manque $CLES/$nom : rien retiré." >&2; exit 1; }
    done
    cp -p "$ENV_FILE" "$ENV_FILE.avant-secrets"
    motif="^($(IFS='|'; echo "${VARIABLES[*]}")|EMAIL_HOST_PASSWORD)="
    grep -Ev "$motif" "$ENV_FILE.avant-secrets" > "$ENV_FILE.nouveau"
    chmod 600 "$ENV_FILE.nouveau"
    mv "$ENV_FILE.nouveau" "$ENV_FILE"
    echo "Valeurs retirées de backend.env (copie : backend.env.avant-secrets, à supprimer après contrôle)."
    echo "Recréer les conteneurs du backend pour qu'ils perdent l'ancien environnement."
    exit 0
fi

umask 077
mkdir -p "$CLES"
for nom in "${!VARIABLES[@]}"; do
    [ -s "$CLES/$nom" ] && continue
    v="$(valeur "${VARIABLES[$nom]}")"
    [ -n "$v" ] || { echo "${VARIABLES[$nom]} absente de backend.env" >&2; exit 1; }
    printf '%s' "$v" > "$CLES/$nom"
done
if [ ! -s "$CLES/redis_password" ]; then
    python3 -c 'import secrets; print(secrets.token_hex(32), end="")' > "$CLES/redis_password"
fi

# Groupe 10001 : sylvain n'en est pas membre, seul root peut le donner -- par un conteneur jetable.
docker run --rm -v "$CLES:/cles" alpine:3.20 sh -c \
    'chown 1000:10001 /cles/* && chmod 0440 /cles/* && chown 1000:1000 /cles && chmod 0750 /cles'
ls -l "$CLES" | awk 'NR>1 {print $1, $3, $4, $NF}'
