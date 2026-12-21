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

`maj-debian/` accepte aussi `RETRAITS` (21/12/2026) : paquets de base retirés de l'image, même
« essentiels », quand ils portent des failles sans correctif et que le service n'en a pas l'usage
(util-linux, mount, login... pour le WAF). À valider image par image : aucune bibliothèque
manquante (`ldd`), `apt-get check` propre, service démarré et testé. Pas pour PostgreSQL :
postgresql-15 dépend de libuuid1, qui porte les mêmes failles que le reste de util-linux.
