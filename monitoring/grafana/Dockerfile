# Grafana + datasource et dashboards provisionnés. Une modification faite dans l'interface n'est
# pas conservée : modifier le JSON dans git.
#
# 20/12/2026, CVE du scan Trivy : le programme Grafana et les plugins livrés avec lui étaient
# compilés avec des modules Go vulnérables (x/net, openfga) et un Go antérieur au correctif.
#  - grafana : recompilé depuis les sources de la même version, modules signalés à jour ;
#  - plugins Prometheus et Loki (les seuls utilisés, provisioning/datasources) : recompilés depuis
#    leurs dépôts, au commit de la version livrée (catalogue grafana.com) ; leur MANIFEST signé ne
#    correspond plus au binaire, il est retiré et ces deux plugins autorisés nommément ;
#  - les 13 autres plugins livrés (MySQL, Elasticsearch, CloudWatch…) : retirés.
ARG GRAFANA_VERSION=13.3.3

FROM golang:1.27-alpine AS grafana
RUN apk add --no-cache make git build-base bash
ARG GRAFANA_VERSION
RUN git clone -q --depth 1 -b "v${GRAFANA_VERSION}" https://github.com/grafana/grafana /src
WORKDIR /src
# -p 4 : la compilation de Grafana se fait sur la machine de production, mémoire bornée.
ENV GOFLAGS=-p=4
# Ajustements de compilation propres à la montée des modules (voir chaque fichier).
COPY correctifs/zanzana-logger-level.go pkg/services/authz/zanzana/logger/
RUN go get golang.org/x/net@latest github.com/openfga/openfga@v1.23.0 \
    && go work sync \
    && make build-go GO_BUILD_TAGS=oss WIRE_TAGS=oss \
    && ./bin/grafana --version

FROM golang:1.27-alpine AS plugins
RUN apk add --no-cache git
ARG PROMETHEUS_DS_COMMIT=6448787d9fd564f5b8c7b257185d68b5a16bb846
ARG LOKI_DS_COMMIT=1f717058817bc8f1e959135d08980ed31540fc77
RUN set -e; for p in "prometheus grafana-prometheus-datasource ${PROMETHEUS_DS_COMMIT}" \
                     "loki grafana-loki-datasource ${LOKI_DS_COMMIT}"; do \
      set -- $p; \
      mkdir -p /src/$1 && cd /src/$1 && git init -q \
      && git fetch -q --depth 1 https://github.com/grafana/$2 "$3" && git checkout -q FETCH_HEAD \
      && go get golang.org/x/net@latest && go mod tidy \
      && CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /sortie/$1 ./pkg; \
    done

FROM grafana/grafana:${GRAFANA_VERSION}
USER root
RUN apk upgrade --no-cache
COPY --from=grafana /src/bin/grafana /usr/share/grafana/bin/grafana
RUN cd /usr/share/grafana/data/plugins-bundled \
    && for d in *; do case "$d" in prometheus|loki|canvas) ;; *) rm -rf "$d" ;; esac; done \
    && rm -f prometheus/MANIFEST.txt loki/MANIFEST.txt
COPY --from=plugins /sortie/prometheus /usr/share/grafana/data/plugins-bundled/prometheus/gpx_grafana-prometheus-datasource_linux_amd64
COPY --from=plugins /sortie/loki /usr/share/grafana/data/plugins-bundled/loki/gpx_grafana-loki-datasource_linux_amd64
ENV GF_PLUGINS_ALLOW_LOADING_UNSIGNED_PLUGINS=prometheus,loki
# Pas d'installation automatique de plugins dans le volume (/var/lib/grafana/plugins) : Grafana y
# avait déposé 12 plugins de sources de données inutilisées, vulnérables et hors du scan des
# images (retirés à la main le 20/12/2026).
ENV GF_PLUGINS_PREINSTALL_DISABLED=true
COPY provisioning /etc/grafana/provisioning
COPY dashboards /etc/grafana/dashboards
USER 472
