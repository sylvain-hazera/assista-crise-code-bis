# postgis/postgis + correctifs Debian + gosu recompilé avec un Go récent (voir ../README.md).
# gosu (passage root -> postgres au démarrage) était compilé en Go 1.24 : 31 CVE de la
# bibliothèque standard Go à lui seul dans le scan Trivy du 20/12/2026.
ARG BASE
FROM golang:1.27-alpine AS gosu
RUN apk add --no-cache git
ARG GOSU_VERSION=1.20
RUN git clone -q --depth 1 -b "${GOSU_VERSION}" https://github.com/tianon/gosu /src \
    && cd /src && for m in golang.org/x/sys; do go get "${m}@latest"; done && go mod tidy \
    && CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /gosu .

FROM ${BASE}
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/*
COPY --from=gosu /gosu /usr/local/bin/gosu
# Contrôle à la construction : gosu doit savoir redescendre vers postgres.
RUN gosu postgres true
