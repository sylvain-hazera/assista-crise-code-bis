# Images tierces corrigées sur place (20/12/2026)

Le scan Trivy nocturne (~/supervision-ha/trivy-nuit.sh) relevait des CVE corrigeables dans des
images tierces déjà à leur dernière version publiée. Plutôt que d'attendre l'éditeur :

- `maj-alpine/`, `maj-debian/` : l'image d'origine (argument `BASE`) + `apk upgrade` / `apt-get
  upgrade`. Les correctifs du système arrivent à chaque reconstruction (`deployer.sh <service>`).
- `go-exporter/` : petits exportateurs Go recompilés depuis leurs sources, à la même version,
  avec un Go récent et les modules signalés (`MODULES`) montés à leur dernière version. Le
  binaire remplace celui de l'image d'origine, le reste de l'image (utilisateur, entrée) est
  inchangé.

Pour monter de version : changer `BASE` / `VERSION` dans docker-compose.114.yml, reconstruire,
vérifier la cible dans Prometheus (up=1) puis relancer le scan.
