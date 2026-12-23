#!/usr/bin/env bash
# Sonde de sécurité de l'hôte (05/12/2026, après l'attaque de Gironde Numérique), lancée chaque
# minute par le minuteur systemd de l'utilisateur (scripts/114/systemd/sonde-securite.timer).
# Écrit securite.prom pour le collecteur textfile de node-exporter, qui ne voit pas lui-même le
# réseau de l'hôte (il tourne dans son propre espace réseau) :
#
# - assista_hote_octets_emis_total : octets envoyés par l'interface de sortie de la machine.
#   Alerte HoteTraficSortantInhabituel : un vol de données se voit d'abord là.
# - assista_conteneur_processus_suspects{name} : shells et outils réseau (sh, bash, nc, curl...)
#   vivants dans les conteneurs exposés. Ces conteneurs n'en lancent jamais d'eux-mêmes : un shell
#   y est soit quelqu'un de l'équipe (docker exec), soit un intrus. Alerte ShellDansUnConteneur.
#   ac_db n'y est pas : PostgreSQL lance sh pour archiver chaque WAL. ac_waf non plus : la sonde
#   de santé de son image lance un shell toutes les 30 secondes.
# - assista_conteneur_sain{name} (22/12/2026) : ce que répond la sonde de santé du conteneur
#   (healthcheck du compose ou de l'image), 1 ou 0. Docker la calcule mais ne prévient personne ;
#   un worker Celery qui ne répond plus ou un serveur figé restait « Up ». Alerte
#   ContainerUnhealthy. Les conteneurs sans sonde de santé n'ont pas de série.
set -uo pipefail

DOSSIER="${SUPERVISION_TEXTFILE_DIR:-/home/sylvain/supervision-textfile}"
CONTENEURS=(ac_backend ac_sonnette ac_celery_worker ac_celery_worker_lourd ac_observateurs_meshcore
            ac_orages ac_blitzortung ac_frontend ac_platexco ac_proxy ac_redis ac_coffre_fort)
SUSPECTS='^(sh|bash|dash|ash|zsh|busybox|nc|ncat|netcat|socat|curl|wget|perl|php|nmap|ssh|scp|telnet)$'

interface="$(ip -o route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "dev") print $(i + 1)}')"
tmp="$(mktemp "$DOSSIER/.securite.XXXXXX")"
{
    if [ -n "$interface" ] && [ -r "/sys/class/net/$interface/statistics/tx_bytes" ]; then
        echo "# HELP assista_hote_octets_emis_total Bytes sent by the host's outbound interface"
        echo "# TYPE assista_hote_octets_emis_total counter"
        echo "assista_hote_octets_emis_total{device=\"$interface\"} $(cat "/sys/class/net/$interface/statistics/tx_bytes")"
    fi
    echo "# HELP assista_conteneur_processus_suspects Shells or network tools running in an exposed container"
    echo "# TYPE assista_conteneur_processus_suspects gauge"
    for c in "${CONTENEURS[@]}"; do
        liste="$(docker top "$c" -o pid,comm 2>/dev/null | awk 'NR > 1 {print $2}')" || continue   # conteneur arrêté : rien
        n="$(printf '%s\n' "$liste" | grep -cE "$SUSPECTS")"
        echo "assista_conteneur_processus_suspects{name=\"$c\"} $n"
    done
    echo "# HELP assista_conteneur_sain 1 if Docker reports the container healthy or starting, 0 if unhealthy"
    echo "# TYPE assista_conteneur_sain gauge"
    # Les conteneurs d'essai (base des tests, conteneurs jetables) ne sont pas la production.
    docker ps -a --filter 'name=^ac_' --format '{{.Names}}|{{.Status}}' 2>/dev/null | sort | while IFS='|' read -r nom statut; do
        case "$nom" in ac_mig_db|ac_test_*) continue ;; esac
        case "$statut" in
            *"(unhealthy)"*) echo "assista_conteneur_sain{name=\"$nom\"} 0" ;;
            *"(healthy)"*|*"(health: starting)"*) echo "assista_conteneur_sain{name=\"$nom\"} 1" ;;
        esac
    done
    echo "# HELP assista_sonde_securite_derniere_execution_secondes Last run of the host security probe"
    echo "# TYPE assista_sonde_securite_derniere_execution_secondes gauge"
    echo "assista_sonde_securite_derniere_execution_secondes $(date +%s)"
} > "$tmp"
chmod 644 "$tmp"
mv "$tmp" "$DOSSIER/securite.prom"
