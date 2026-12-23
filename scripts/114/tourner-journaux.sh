#!/bin/sh
# Rotation des journaux écrits en fichiers dans des volumes : WAF (accès, erreurs, audit
# ModSecurity), proxy, fail2ban. Lancé par le service rotation-journaux de docker-compose.114.yml
# (conteneur ac_rotation_journaux, shell d'Alpine : pas de bash ici).
#
# 22/12/2026. Ces fichiers n'étaient tournés par rien : ils grossissaient depuis septembre, sans
# durée de conservation (l'audit du WAF garde le détail des requêtes refusées) ni taille bornée,
# sur le disque de la seule machine (la base s'arrête quand il est plein).
#
# Méthode : copie compressée puis troncature du fichier d'origine. nginx, ModSecurity et fail2ban
# ouvrent leurs journaux en ajout, ils continuent donc d'écrire dans le même fichier, reparti de
# zéro, sans signal ni rechargement ; Alloy et fail2ban, qui les lisent, repartent du début
# d'eux-mêmes. Les quelques lignes écrites entre la fin de la copie et la troncature sont perdues.
#
# Quand : une fois par jour à HEURE_UTC, et à tout moment dès qu'un journal dépasse
# TAILLE_MAX_MO. Les archives vont dans un sous-dossier « archives » à côté du journal (aucune
# prison fail2ban ni Alloy ne lit ce dossier), lisibles par root seul.
# Durées : JOURS_AUDIT pour l'audit ModSecurity, JOURS_ACCES pour le reste. ARCHIVES_MAX_MO
# plafonne en plus les archives de chaque journal : sous un flot, les plus vieilles partent.
# Si l'archive ne peut pas s'écrire (disque plein) et que le journal dépasse la taille, il est
# tronqué quand même : perdre un journal vaut mieux que d'arrêter la base.
set -u
umask 077

JOURS_ACCES="${JOURS_ACCES:-14}"
JOURS_AUDIT="${JOURS_AUDIT:-7}"
TAILLE_MAX_MO="${TAILLE_MAX_MO:-300}"
ARCHIVES_MAX_MO="${ARCHIVES_MAX_MO:-1500}"
HEURE_UTC="${HEURE_UTC:-03}"
INTERVALLE_S="${INTERVALLE_S:-600}"
RACINE="${RACINE:-/journaux}"

# Un journal par ligne : chemin sous RACINE, puis nombre de jours gardés.
JOURNAUX="
waf/access.log $JOURS_ACCES
waf/error.log $JOURS_ACCES
waf-modsec/audit/audit.log $JOURS_AUDIT
proxy/access.log $JOURS_ACCES
proxy/error.log $JOURS_ACCES
fail2ban/fail2ban.log $JOURS_ACCES
"

note() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*"; }

taille_mo() {
    if [ -f "$1" ]; then echo $(( $(stat -c %s "$1") / 1048576 )); else echo 0; fi
}

# Archive un journal puis le tronque. $1 : le journal, $2 : pourquoi (pour la trace).
archiver() {
    journal="$1"
    dossier="$(dirname "$journal")/archives"
    archive="$dossier/$(basename "$journal").$(date -u +%Y%m%d-%H%M%S).gz"
    mkdir -p "$dossier" 2>/dev/null
    if nice -n 19 gzip -c < "$journal" > "$archive.tmp" 2>/dev/null; then
        : > "$journal"
        mv "$archive.tmp" "$archive"
        note "$journal archivé ($2) : $(taille_mo "$archive") Mo compressés"
    else
        rm -f "$archive.tmp"
        if [ "$(taille_mo "$journal")" -ge "$TAILLE_MAX_MO" ]; then
            : > "$journal"
            note "ERREUR : archive impossible pour $journal (disque plein ?), journal TRONQUÉ SANS ARCHIVE"
        else
            note "ERREUR : archive impossible pour $journal, journal laissé tel quel"
        fi
    fi
}

# Supprime les archives trop vieilles, puis les plus vieilles tant que le total dépasse le plafond.
purger() {
    journal="$1"
    jours="$2"
    dossier="$(dirname "$journal")/archives"
    nom="$(basename "$journal")"
    [ -d "$dossier" ] || return 0
    find "$dossier" -maxdepth 1 -type f -name "$nom.*.gz" -mtime "+$jours" -exec rm -f {} + 2>/dev/null
    find "$dossier" -maxdepth 1 -type f -name "$nom.*.tmp" -mmin +120 -exec rm -f {} + 2>/dev/null
    while :; do
        total="$(find "$dossier" -maxdepth 1 -type f -name "$nom.*.gz" -exec du -k {} + 2>/dev/null | awk '{s += $1} END {print int(s / 1024)}')"
        [ "${total:-0}" -gt "$ARCHIVES_MAX_MO" ] || break
        # La dernière archive reste toujours, même plus grosse que le plafond à elle seule.
        [ "$(find "$dossier" -maxdepth 1 -type f -name "$nom.*.gz" | wc -l)" -gt 1 ] || break
        # Les noms portent la date : le premier dans l'ordre alphabétique est le plus vieux.
        plus_vieille="$(find "$dossier" -maxdepth 1 -type f -name "$nom.*.gz" | sort | head -n 1)"
        [ -n "$plus_vieille" ] || break
        rm -f "$plus_vieille"
        note "plafond des archives atteint pour $journal : $plus_vieille supprimée"
    done
}

passe() {
    echo "$JOURNAUX" | while read -r chemin jours; do
        [ -n "$chemin" ] || continue
        journal="$RACINE/$chemin"
        [ -s "$journal" ] || continue
        dossier="$(dirname "$journal")/archives"
        if [ "$(taille_mo "$journal")" -ge "$TAILLE_MAX_MO" ]; then
            archiver "$journal" "plus de $TAILLE_MAX_MO Mo"
        elif [ "$(date -u +%H)" = "$HEURE_UTC" ] \
             && [ -z "$(find "$dossier" -maxdepth 1 -type f -name "$(basename "$journal").*.gz" -mmin -720 2>/dev/null | head -n 1)" ]; then
            archiver "$journal" "rotation du jour"
        fi
        purger "$journal" "$jours"
    done
}

# Une seule passe, pour un essai ou un lancement à la main.
if [ "${1:-}" = "--une-fois" ]; then
    passe
    exit 0
fi

trap 'exit 0' TERM INT
note "rotation des journaux : $JOURS_ACCES j (accès, erreurs, fail2ban), $JOURS_AUDIT j (audit), archivage au-delà de $TAILLE_MAX_MO Mo"
while :; do
    passe
    sleep "$INTERVALLE_S" &
    wait $!
done
