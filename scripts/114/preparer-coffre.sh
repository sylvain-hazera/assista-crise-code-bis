#!/usr/bin/env bash
# Prépare le coffre (05/12/2026, backend/coffre_fort/) : sa paire de clés, le jeton que le backend
# lui présente, et son volume de journal. À lancer une fois, avant le premier déploiement du
# service coffre-fort ; sans effet ensuite (rien n'est jamais écrasé).
#
#   $SECRETS_DIR/cles/coffre_cle_privee    montée dans coffre-fort SEULEMENT
#   $SECRETS_DIR/cles/coffre_cle_publique  backend et workers : sceller
#   $SECRETS_DIR/cles/coffre_jeton         backend et coffre-fort
#
# LA CLÉ PRIVÉE EST LA SEULE QUI OUVRE LE REGISTRE ET LES PIÈCES D'IDENTITÉ : la perdre, c'est
# perdre ces données. Elle part avec la sauvegarde de configuration (dossier cles/) vers le NAS ;
# ce script en vérifie la présence et rappelle d'en garder aussi une copie hors ligne.
set -euo pipefail
cd "$(dirname "$0")/../.."
SECRETS_DIR="${SECRETS_DIR:-/home/sylvain/.config/assista-crise/secrets}"
CLES="$SECRETS_DIR/cles"
VOLUME="${COFFRE_VOLUME:-ac_coffre_journal}"   # autre nom pour un essai à blanc
[ -d "$CLES" ] || { echo "Manque $CLES (scripts/114/preparer-secrets-backend.sh d'abord)." >&2; exit 1; }

umask 077
nouvelles=0
if [ ! -s "$CLES/coffre_cle_privee" ]; then
    [ ! -e "$CLES/coffre_cle_publique" ] || { echo "Clé publique sans clé privée : rien fait." >&2; exit 1; }
    python3 - "$CLES" <<'PY'
import sys
sys.path.insert(0, "backend")
from coffre_fort.noyau import nouvelle_paire
privee, publique = nouvelle_paire()
for nom, valeur in (("coffre_cle_privee", privee), ("coffre_cle_publique", publique)):
    with open(f"{sys.argv[1]}/{nom}", "w") as f:
        f.write(valeur)
PY
    nouvelles=1
fi
if [ ! -s "$CLES/coffre_jeton" ]; then
    python3 -c 'import secrets; print(secrets.token_urlsafe(48), end="")' > "$CLES/coffre_jeton"
fi

# Vérification : la clé publique correspond bien à la clé privée.
python3 - "$CLES" <<'PY'
import sys
sys.path.insert(0, "backend")
from coffre_fort import noyau
d = sys.argv[1]
privee, publique = (open(f"{d}/{n}").read().strip() for n in ("coffre_cle_privee", "coffre_cle_publique"))
scelle = noyau.sceller_texte("verification", noyau.cle_publique(publique), "verif")
env, reste = noyau.decouper(scelle)
assert noyau.dechiffrer(reste, noyau.ouvrir_enveloppe(env, noyau.cle_privee(privee), "verif"), "verif") == b"verification"
print("Paire de clés du coffre : cohérente.")
PY

# Groupe 10001 (appuser des conteneurs), comme les autres secrets : par un conteneur jetable.
docker run --rm -v "$CLES:/cles" alpine:3.20 sh -c \
    'chown 1000:10001 /cles/coffre_* && chmod 0440 /cles/coffre_*'
# Volume du journal, écrit par appuser.
docker volume inspect "$VOLUME" >/dev/null 2>&1 || docker volume create "$VOLUME" >/dev/null
docker run --rm -v "$VOLUME:/journal" alpine:3.20 sh -c 'chown 10001:10001 /journal && chmod 0700 /journal'
ls -l "$CLES"/coffre_* | awk '{print $1, $3, $4, $NF}'

if [ "$nouvelles" = 1 ]; then
    cat <<'TXT'

Nouvelle paire de clés générée. À FAIRE : copier cles/coffre_cle_privee hors ligne (clé USB au
coffre de la mairie, gestionnaire de mots de passe). Sans elle, le registre est perdu.
TXT
fi
