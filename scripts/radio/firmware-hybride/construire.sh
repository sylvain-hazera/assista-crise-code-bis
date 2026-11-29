#!/bin/bash
# Firmware hybride Heltec V3 (29/11/2026) : compagnon USB officiel MeshCore (MIT) qui sert de
# passerelle a la plateforme, d'observateur (le proxy publie les paquets 0x88 vers CoreScope) et
# de repeteur sur la frequence du reseau. Deux ecarts au code officiel, rien d'autre :
#  - la repetition est permise sur 869,618 MHz (le code officiel la limite a 433 / 869,495 / 918) ;
#  - elle est active par defaut, et CR8 comme nos autres noeuds (869,618 / 62,5 / SF8 / CR8 / 22 dBm).
# Deux variantes : USB seul, et Wi-Fi + USB (identifiants Wi-Fi reglees apres coup par l'USB).
# Compile dans un conteneur jetable, sortie dans ./sortie.
#   scripts/radio/firmware-hybride/construire.sh
set -euo pipefail
ICI="$(cd "$(dirname "$0")" && pwd)"
COMMIT="${MESHCORE_COMMIT:-75b04ef}"
TRAVAIL="${FIRMWARE_TRAVAIL:-$HOME/firmware-hybride-travail}"
mkdir -p "$TRAVAIL" "$ICI/sortie"
if [ ! -d "$TRAVAIL/MeshCore/.git" ]; then git clone -q https://github.com/meshcore-dev/MeshCore.git "$TRAVAIL/MeshCore"; fi
cd "$TRAVAIL/MeshCore"
git fetch -q origin && git checkout -q -f "$COMMIT" && git clean -qfdx -e .pio
git apply "$ICI/hybride.patch"
nice -n 15 docker run --rm --name firmware-hybride --memory 3g --cpus 2 --user "$(id -u):$(id -g)" \
  -e HOME=/travail -v "$TRAVAIL":/travail -w /travail/MeshCore python:3.12 sh -c '
    export PATH=/travail/.local/bin:$PATH
    command -v pio >/dev/null || pip install -q --user --disable-pip-version-check platformio==6.1.18
    pio run -e Heltec_v3_companion_radio_usb_hybride -e Heltec_v3_companion_radio_wifi_usb_hybride 2>&1 | tail -15'
for e in usb wifi_usb; do
  B=.pio/build/Heltec_v3_companion_radio_${e}_hybride
  cp "$B/firmware.bin" "$ICI/sortie/heltec_v3_${e}_hybride-$COMMIT.bin"
  cp "$B/bootloader.bin" "$B/partitions.bin" "$ICI/sortie/"
done
ls -l "$ICI/sortie"; sha256sum "$ICI"/sortie/*.bin
