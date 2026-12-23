#!/bin/bash
# Témoin de réussite d'une tâche planifiée, pour la supervision (22/12/2026).
#
#   temoin-tache.sh <nom> <période attendue en secondes>
#
# Les tâches lancées par cron (purge RGPD, clôture des crises proposées, alertes de stock...)
# n'avaient aucun témoin : cron arrêté, conteneur absent ou commande en échec, rien ne le disait
# et la purge pouvait cesser des semaines. Chaque script appelle celui-ci en dernière ligne, donc
# seulement après une réussite (set -e), et il écrit l'heure et la période dans un fichier que
# node-exporter lit (collecteur textfile). L'alerte ScheduledTaskStale sonne quand deux périodes
# ont passé sans réussite (monitoring/prometheus/alerts.yml, groupe scheduled-tasks).
#
# À copier dans ~/scripts avec les scripts que cron y lance. Ne fait jamais échouer l'appelant.
set -u

nom="${1:-}"
periode="${2:-}"
case "$nom" in ''|*[!a-z0-9-]*) echo "temoin-tache.sh : nom de tâche invalide" >&2; exit 0 ;; esac
case "$periode" in ''|*[!0-9]*) echo "temoin-tache.sh : période invalide" >&2; exit 0 ;; esac

dossier="${SUPERVISION_TEXTFILE_DIR:-/home/sylvain/supervision-textfile}"
[ -d "$dossier" ] || exit 0

tmp="$(mktemp "$dossier/.tache-$nom.XXXXXX" 2>/dev/null)" || exit 0
{
    # Mêmes lignes HELP dans tous les fichiers : node-exporter refuse deux textes différents
    # pour une même métrique.
    echo "# HELP assista_tache_planifiee_derniere_reussite_secondes Last successful run of a scheduled task"
    echo "# TYPE assista_tache_planifiee_derniere_reussite_secondes gauge"
    echo "assista_tache_planifiee_derniere_reussite_secondes{tache=\"$nom\"} $(date +%s)"
    echo "# HELP assista_tache_planifiee_periode_secondes Expected period of a scheduled task"
    echo "# TYPE assista_tache_planifiee_periode_secondes gauge"
    echo "assista_tache_planifiee_periode_secondes{tache=\"$nom\"} $periode"
} > "$tmp"
# Remplacement atomique : node-exporter ne lit jamais un fichier à moitié écrit.
chmod 644 "$tmp" && mv "$tmp" "$dossier/tache-$nom.prom"
exit 0
