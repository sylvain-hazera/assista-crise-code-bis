#!/bin/bash
# Cartes d'itineraire du navigateur hors ligne (28/11/2026) : Valhalla 3.9.2 (la version que
# l'application embarque avec valhalla-mobile 0.6.6), construites depuis OpenStreetMap.
#
# Chaque dimanche a 5 h (crontab de sylvain, ajoutee par deployer-navigateur.sh), apres les
# sauvegardes, la purge et les certificats :
#   0 5 * * 0 /home/sylvain/assista-crise-code-bis/scripts/114/construire-itineraire.sh >> /home/sylvain/itineraire/construction.log 2>&1
#
# Construit dans un dossier a part, compresse chaque tuile (gzip), ecrit l'inventaire, puis
# bascule d'un coup (courante.json) : un telephone ne melange jamais deux versions. Garde les
# deux dernieres versions. Rien n'est touche si la construction echoue.
set -euo pipefail

HOTE="${ITINERAIRE_HOTE:-/home/sylvain/itineraire}"
TRAVAIL="${ITINERAIRE_TRAVAIL:-/home/sylvain/itineraire-travail}"
EXTRAIT_URL="${ITINERAIRE_EXTRAIT:-https://download.geofabrik.de/europe/france-latest.osm.pbf}"
IMAGE="ghcr.io/valhalla/valhalla:3.9.2"
MEMOIRE="${ITINERAIRE_MEMOIRE:-8g}"
VERSION="$(date +%Y%m%d)"

mkdir -p "$HOTE" "$TRAVAIL"
exec 9>"$TRAVAIL/.verrou"
flock -n 9 || { echo ">>> une construction est deja en cours"; exit 1; }

echo "=== $(date -Is) construction $VERSION"
cd "$TRAVAIL"
rm -rf tuiles valhalla.json
curl -sfL -A client-carto -o extrait.osm.pbf.part "$EXTRAIT_URL"
mv extrait.osm.pbf.part extrait.osm.pbf

cat > construire-dans-conteneur.sh <<'EOS'
#!/bin/bash
set -e
cd /data
mkdir -p tuiles
valhalla_build_config --mjolnir-tile-dir /data/tuiles --mjolnir-admin /data/tuiles/admins.sqlite \
  --mjolnir-concurrency 4 > /data/valhalla.json
valhalla_build_admins -c /data/valhalla.json /data/extrait.osm.pbf 2>&1 | grep -v "admin_access.admin_id" | tail -2
valhalla_build_tiles -c /data/valhalla.json /data/extrait.osm.pbf 2>&1 | grep -E "ERROR|Finished" | tail -3
EOS
chmod +x construire-dans-conteneur.sh

# Faible priorite et memoire plafonnee : la production passe avant.
nice -n 15 docker run --rm --name itineraire-construction --user "$(id -u):$(id -g)" \
  --memory "$MEMOIRE" --memory-swap "$MEMOIRE" --cpus 4 \
  -v "$TRAVAIL":/data --entrypoint /bin/bash "$IMAGE" /data/construire-dans-conteneur.sh

nb=$(find tuiles -name '*.gph' | wc -l)
# Un petit territoire (Nouvelle-Calédonie : ITINERAIRE_EXTRAIT=.../australia-oceania/
# new-caledonia-latest.osm.pbf) a bien moins de tuiles que la France : seuil reglable.
[ "$nb" -gt "${ITINERAIRE_TUILES_MIN:-100}" ] || { echo ">>> trop peu de tuiles ($nb) : construction rejetee"; exit 1; }

# Une version : tuiles compressees + inventaire (chemin -> taille compressee).
CIBLE="$HOTE/$VERSION"
rm -rf "$CIBLE.part"
mkdir -p "$CIBLE.part"
( cd tuiles && find . -name '*.gph' -printf '%P\n' ) | while read -r chemin; do
  mkdir -p "$CIBLE.part/$(dirname "$chemin")"
  gzip -6 -c "tuiles/$chemin" > "$CIBLE.part/$chemin.gz"
done
python3 - "$CIBLE.part" "$VERSION" > "$CIBLE.part/inventaire.json" <<'EOP'
import json, os, sys
racine, version = sys.argv[1], sys.argv[2]
tuiles = {}
for dossier, _sous, fichiers in os.walk(racine):
    for f in fichiers:
        if f.endswith(".gph.gz"):
            chemin = os.path.relpath(os.path.join(dossier, f), racine)
            tuiles[chemin] = os.path.getsize(os.path.join(dossier, f))
print(json.dumps({"version": version, "tuiles": tuiles}, separators=(",", ":")))
EOP
rm -rf "$CIBLE"
mv "$CIBLE.part" "$CIBLE"
cp "$CIBLE/inventaire.json" "$HOTE/courante.json.part"
mv "$HOTE/courante.json.part" "$HOTE/courante.json"
chmod -R a+rX "$HOTE"

# Les deux dernieres versions restent (un telephone peut finir son telechargement).
ls -1d "$HOTE"/20[0-9][0-9][0-9][0-9][0-9][0-9]* 2>/dev/null | sort | head -n -2 | xargs -r rm -rf
echo "=== $(date -Is) version $VERSION en service : $nb tuiles, $(du -sh "$CIBLE" | cut -f1)"
