# Grafana Alloy recompilé avec un Go récent et golang.org/x/net à jour (CVE de Go dans le binaire
# officiel, 20/12/2026), + correctifs Ubuntu de l'image (voir ../README.md).
# Sans interface web intégrée ni Beyla (eBPF) : ni l'une ni l'autre ne servent ici (l'Alloy du
# site ne fait que lire des journaux et les envoyer à Loki, monitoring/alloy/config.alloy).
ARG BASE=grafana/alloy:v1.23.0
FROM golang:1.27 AS construction
ARG VERSION=v1.23.0
RUN git clone -q --depth 1 -b "${VERSION}" https://github.com/grafana/alloy /src
# Le programme principal est dans le sous-module collector (Makefile d'Alloy, cible alloy).
WORKDIR /src/collector
RUN go get golang.org/x/net@latest && go mod tidy \
    && CGO_ENABLED=0 go build -mod=mod -trimpath -tags "netgo gore2regex" -ldflags "-s -w \
         -X github.com/grafana/alloy/internal/build.Version=${VERSION} \
         -X github.com/grafana/alloy/syntax/internal/stdlib.Version=${VERSION} \
         -X github.com/grafana/alloy/internal/build.Revision=recompile-go1.27" -o /alloy .

FROM ${BASE}
USER root
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/*
COPY --from=construction /alloy /bin/alloy
