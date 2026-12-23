#!/usr/bin/env bash
# Vérifie la configuration de la supervision AVANT de déployer prometheus, alertmanager ou alloy
# (22/12/2026). Ne touche à rien de ce qui tourne : chaque outil est lancé dans un conteneur
# jetable de l'image déjà en service, sans réseau, fichiers montés en lecture seule.
#
# Pourquoi : prometheus.114.yml et config.alloy sont montés depuis le dépôt, et
# alertmanager.114.yml vit hors dépôt (vraies adresses) ; aucune construction d'image ne les
# validait. Une faute dans l'un d'eux arrête le service au redémarrage suivant, et c'est
# justement le service qui devrait prévenir.
#
#   scripts/114/verifier-supervision.sh        # code de sortie 0 si tout est bon
#
# Variable : ALERTMANAGER_LOCAL (défaut ~/.config/assista-crise/monitoring/alertmanager.114.yml).
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")/../.."

ALERTMANAGER_LOCAL="${ALERTMANAGER_LOCAL:-$HOME/.config/assista-crise/monitoring/alertmanager.114.yml}"
echecs=0

etape() {   # etape "<titre>" commande...
    local titre="$1"; shift
    local sortie
    if sortie="$("$@" 2>&1)"; then
        echo "  ok     $titre"
    else
        echo "  ECHEC  $titre"
        printf '%s\n' "$sortie" | sed 's/^/           /'
        echecs=$((echecs + 1))
    fi
}

jetable() {   # jetable <image> <outil> <dossier monté sur /m> arguments...
    local image="$1" outil="$2" dossier="$3"; shift 3
    docker run --rm --network none -v "$dossier:/m:ro" -w /m --entrypoint "$outil" "$image" "$@"
}

# La liste nommée de l'alerte ContainerDown doit suivre les conteneurs du compose : un service
# ajouté sans y figurer n'est couvert que six heures, un service retiré sans en sortir sonne sans fin.
liste_conteneurs() {
    local compose alerte
    compose="$(grep -E '^[[:space:]]+container_name:' docker-compose.114.yml | awk '{print $2}' | sort)"
    alerte="$(grep -oE 'absent\(container_last_seen\{name="[^"]+"\}\)' monitoring/prometheus/alerts.yml \
              | sed -E 's/.*name="([^"]+)".*/\1/' | sort)"
    if [ "$compose" != "$alerte" ]; then
        echo "Dans le compose mais pas dans ContainerDown (alerts.yml) :"
        comm -23 <(printf '%s\n' "$compose") <(printf '%s\n' "$alerte") | sed 's/^/  /'
        echo "Dans ContainerDown mais plus dans le compose :"
        comm -13 <(printf '%s\n' "$compose") <(printf '%s\n' "$alerte") | sed 's/^/  /'
        return 1
    fi
}

echo "Supervision : vérification de la configuration"
etape "docker-compose.114.yml" docker compose -f docker-compose.114.yml config -q
etape "prometheus.114.yml et règles (promtool check config)" \
    jetable assista-crise-prometheus:prod promtool "$PWD/monitoring/prometheus" check config prometheus.114.yml
etape "tests des règles (promtool test rules)" \
    jetable assista-crise-prometheus:prod promtool "$PWD/monitoring/prometheus" test rules alerts_test.yml
etape "alertmanager.prod.yml du dépôt (amtool check-config)" \
    jetable assista-crise-alertmanager:prod amtool "$PWD/monitoring/alertmanager" check-config alertmanager.prod.yml
if [ -r "$ALERTMANAGER_LOCAL" ]; then
    etape "alertmanager.114.yml de la machine (amtool check-config)" \
        jetable assista-crise-alertmanager:prod amtool "$(dirname "$ALERTMANAGER_LOCAL")" check-config "$(basename "$ALERTMANAGER_LOCAL")"
else
    echo "  --     alertmanager.114.yml absent ($ALERTMANAGER_LOCAL) : non vérifié"
fi
etape "config.alloy (alloy validate)" \
    jetable assista-crise-alloy:prod alloy "$PWD/monitoring/alloy" validate config.alloy
etape "liste des conteneurs de l'alerte ContainerDown" liste_conteneurs

if [ "$echecs" -gt 0 ]; then
    echo "$echecs vérification(s) en échec : ne pas déployer la supervision en l'état."
    exit 1
fi
echo "Tout est bon."
