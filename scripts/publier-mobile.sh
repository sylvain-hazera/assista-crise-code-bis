#!/bin/bash
# Construit l'APK de la marque et le depose la ou le site le sert :
#   https://<domaine de la marque>/mobile/reserve-resilience.apk
# Il part ensuite avec le site, au prochain deploiement du frontend.
#
# L'APK publie couvre les telephones 64 bits et 32 bits ; pas l'emulateur.
#
# version.json dit aux applications installees qu'une version plus recente existe (elles le
# lisent au demarrage et au retour du reseau) :
#   code    : le versionCode publie (mobile/androidApp/build.gradle.kts) ;
#   minimum : le plus petit versionCode encore accepte. Au-dessous, l'application dit
#             « doit etre mise a jour » (sans jamais se bloquer). Par defaut 0 :
#             VERSION_MINIMUM=14 scripts/publier-mobile.sh pour l'exiger.
set -euo pipefail
racine="$(cd "$(dirname "$0")/.." && pwd)"
"$racine/scripts/tester-mobile.sh" -Pabis=arm64-v8a,armeabi-v7a

version=$(grep -o 'versionName = "[^"]*"' "$racine/mobile/androidApp/build.gradle.kts" | cut -d'"' -f2)
code=$(grep -o 'versionCode = [0-9]*' "$racine/mobile/androidApp/build.gradle.kts" | grep -o '[0-9]*$')
minimum="${VERSION_MINIMUM:-0}"
cible="$racine/frontend/public/mobile"
mkdir -p "$cible"
# Une application par marque. Le site propose l'une ou l'autre selon le domaine visite
# (frontend/src/app/public/home/home.component.ts, lienDeLApplication).
apk() {  # marque, poste
  echo "$racine/mobile/androidApp/build/outputs/apk/$1${2^}/debug/androidApp-$1-$2-debug.apk"
}
publier() {  # marque, nom du fichier servi
  cp "$(apk "$1" intervenant)" "$cible/$2"
  echo "Publie : $cible/$2 (version $version, $(du -h "$cible/$2" | cut -f1))"
}
publier reserveResilience reserve-resilience.apk
publier assistaCrise assista-crise.apk
# `fichier` reste celui de Reserve Resilience : c'est ce que lisaient les versions precedentes.
printf '{"version": "%s", "code": %s, "minimum": %s, "fichier": "reserve-resilience.apk", "applications": {"reserve-resilience": "reserve-resilience.apk", "assista-crise": "assista-crise.apk"}}\n' "$version" "$code" "$minimum" > "$cible/version.json"
echo "version.json : $(cat "$cible/version.json")"

# APK "Pilotage" (01/12/2026) : JAMAIS publique, jamais dans le depot (public sur GitHub).
# Deposee dans un dossier de l'hote, servi par le proxy apres le controle d'acces de l'API
# (core/views_applications.py, location interne /apk-pilotage-interne/).
prive="${APK_PILOTAGE_HOTE:-$HOME/apk-pilotage}"
case "$(realpath -m "$prive")/" in
  "$racine"/*) echo "APK_PILOTAGE_HOTE ($prive) est dans le depot : refus." >&2; exit 1 ;;
esac
mkdir -p "$prive"
chmod 755 "$prive"
entree() {  # marque, nom de fichier
  cp "$(apk "$1" pilotage)" "$prive/$2"
  chmod 644 "$prive/$2"
  printf '"%s": {"fichier": "%s", "taille": %s, "sha256": "%s"}' "$3" "$2" "$(stat -c %s "$prive/$2")" "$(sha256sum "$prive/$2" | cut -d' ' -f1)"
}
rr=$(entree reserveResilience reserve-resilience-pilotage.apk reserve-resilience)
ac=$(entree assistaCrise assista-crise-pilotage.apk assista-crise)
printf '{"version": "%s", "code": %s, "date": "%s", "applications": {%s, %s}}\n' \
  "$version" "$code" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$rr" "$ac" > "$prive/version.json.tmp"
mv "$prive/version.json.tmp" "$prive/version.json"
chmod 644 "$prive/version.json"
echo "Pilotage (prive) : $prive"
cat "$prive/version.json"
