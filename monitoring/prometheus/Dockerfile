# Prometheus + configuration intégrée. Binaires recompilés (20/12/2026) avec un Go récent et
# golang.org/x/net à jour : ceux de l'image officielle traînaient des CVE de Go (scan Trivy).
# Même version ; l'interface web est l'archive publiée avec la version (pas de construction npm).
ARG VERSION=v3.17.0
FROM golang:1.27-alpine AS construction
RUN apk add --no-cache git curl bash findutils gzip
ARG VERSION
RUN git clone -q --depth 1 -b "${VERSION}" https://github.com/prometheus/prometheus /src
WORKDIR /src
RUN curl -fsSL --retry 5 "https://github.com/prometheus/prometheus/releases/download/${VERSION}/prometheus-web-ui-${VERSION#v}.tar.gz" \
      | tar -xz -C web/ui \
    && scripts/compress_assets.sh \
    && go get golang.org/x/net@latest && go mod tidy \
    && for b in prometheus promtool; do \
         CGO_ENABLED=0 go build -trimpath -tags netgo,builtinassets,stringlabels -ldflags "-s -w \
           -X github.com/prometheus/common/version.Version=${VERSION#v} \
           -X github.com/prometheus/common/version.Revision=recompile-go1.27" -o /sortie/$b ./cmd/$b || exit 1; \
       done

FROM prom/prometheus:${VERSION} AS officielle
COPY --from=construction /sortie/prometheus /sortie/promtool /bin/

# Le 1er étage valide la config et exécute les tests de règles : le build échoue si une règle
# est invalide ou non testée. prometheus.114.yml aussi (22/12/2026) : c'est le seul fichier
# chargé en production, où il est monté depuis le dépôt ; une faute y arrêtait le service sans
# que la construction la voie.
FROM officielle AS test
COPY prometheus.yml prometheus.114.yml alerts.yml alerts_test.yml /etc/prometheus/
WORKDIR /etc/prometheus
RUN promtool check config prometheus.yml \
 && promtool check config prometheus.114.yml \
 && promtool test rules alerts_test.yml

FROM officielle
COPY --from=test /etc/prometheus/prometheus.yml /etc/prometheus/alerts.yml /etc/prometheus/
