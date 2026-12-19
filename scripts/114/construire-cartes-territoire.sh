#!/bin/bash
# Cartes hors ligne d'un territoire hors metropole (19/12/2026, Nouvelle-Caledonie) : le fond
# vectoriel Protomaps (OpenStreetMap) du territoire entier, plus les polices et icones, que
# l'appli telecharge d'un bloc (backend/core/cartes_territoire.py). Le Plan IGN ne couvre pas
# ces territoires et le serveur public d'OpenStreetMap interdit le telechargement en masse.
#
#   scripts/114/construire-cartes-territoire.sh 988
#
# Chaque dimanche apres les cartes d'itineraire (crontab de sylvain) :
#   30 6 * * 0 /home/sylvain/assista-crise-code-bis/scripts/114/construire-cartes-territoire.sh 988 >> /home/sylvain/itineraire/cartes.log 2>&1
#
# Meme image que le satellite (satellite/Dockerfile.tuiles, pmtiles extract) ; ~24 Mo pour la
# Nouvelle-Caledonie au zoom 15. Bascule d'un coup (courante.json), garde deux versions.
set -euo pipefail

TERRITOIRE="${1:?code du territoire, ex. 988}"
[[ "$TERRITOIRE" =~ ^9[78][0-9]$ ]] || { echo "territoire invalide : $TERRITOIRE"; exit 2; }
HOTE="${ITINERAIRE_HOTE:-/home/sylvain/itineraire}/cartes/$TERRITOIRE"
DEPOT="$(cd "$(dirname "$0")/../.." && pwd)"
IMAGE="assista-crise-tuiles:local"
ZOOM_MAX="${CARTES_ZOOM_MAX:-15}"
VERSION="$(date +%Y%m%d)"
TRAVAIL="$HOTE/$VERSION.travail"

mkdir -p "$HOTE"
exec 9>"$HOTE/.verrou"
flock -n 9 || { echo ">>> une construction est deja en cours"; exit 1; }

echo "=== $(date -Is) cartes $TERRITOIRE version $VERSION"
nice -n 15 docker build -q -f "$DEPOT/satellite/Dockerfile.tuiles" -t "$IMAGE" "$DEPOT/satellite" >/dev/null
rm -rf "$TRAVAIL"; mkdir -p "$TRAVAIL"
nice -n 15 docker run --rm --user "$(id -u):$(id -g)" --memory 1g -v "$TRAVAIL":/data "$IMAGE" \
  "$TERRITOIRE" --sortie /data/tuiles.pmtiles --maxzoom "$ZOOM_MAX" --forcer

# Polices et icones : seulement ce que le style utilise (3 polices, alphabets latins), pas
# toute l'archive basemaps-assets.
( cd "$TRAVAIL/assets"
  liste=()
  for police in "Noto Sans Regular" "Noto Sans Medium" "Noto Sans Italic"; do
    for plage in 0-255 256-511 512-767 7680-7935 8192-8447; do
      [ -f "fonts/$police/$plage.pbf" ] && liste+=("fonts/$police/$plage.pbf")
    done
  done
  for f in sprites/v4/light.json sprites/v4/light.png sprites/v4/light@2x.json sprites/v4/light@2x.png; do
    [ -f "$f" ] && liste+=("$f")
  done
  [ "${#liste[@]}" -ge 10 ] || { echo "!!! polices ou icones manquantes"; exit 1; }
  python3 - "$TRAVAIL/assets.zip" "${liste[@]}" <<'EOP'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w", zipfile.ZIP_DEFLATED) as z:
    for chemin in sys.argv[2:]:
        z.write(chemin)
EOP
)
rm -rf "$TRAVAIL/assets"

taille=$(stat -c %s "$TRAVAIL/tuiles.pmtiles")
[ "$taille" -gt 1000000 ] || { echo "!!! fichier de tuiles trop petit ($taille octets)"; exit 1; }

rm -rf "$HOTE/$VERSION"; mv "$TRAVAIL" "$HOTE/$VERSION"
python3 - "$HOTE" "$VERSION" <<'EOP'
import hashlib, json, os, sys
hote, version = sys.argv[1], sys.argv[2]
fichiers = {}
for nom in ("tuiles.pmtiles", "assets.zip"):
    chemin = os.path.join(hote, version, nom)
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    fichiers[nom] = {"octets": os.path.getsize(chemin), "sha256": h.hexdigest()}
temp = os.path.join(hote, "courante.json.tmp")
with open(temp, "w") as f:
    json.dump({"version": version, "fichiers": fichiers}, f)
os.replace(temp, os.path.join(hote, "courante.json"))
print(json.dumps(fichiers))
EOP

# Deux versions gardees : un telephone en cours de telechargement finit sur l'ancienne.
ls -1d "$HOTE"/[0-9]*[0-9] 2>/dev/null | sort | head -n -2 | xargs -r rm -rf
echo "=== $(date -Is) termine"
