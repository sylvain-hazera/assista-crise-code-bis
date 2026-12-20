# cAdvisor + correctifs Alpine + binaire recompilé avec un Go récent et ses modules signalés
# par Trivy montés à leur dernière version (voir ../README.md).
ARG BASE
FROM golang:1.27-alpine AS construction
RUN apk add --no-cache git
ARG VERSION
RUN git clone -q --depth 1 -b "${VERSION}" https://github.com/google/cadvisor /src
WORKDIR /src/cmd
RUN for m in golang.org/x/net golang.org/x/crypto golang.org/x/text github.com/klauspost/compress google.golang.org/grpc; do \
      go get "${m}@latest"; done \
    && go mod tidy \
    && CGO_ENABLED=0 go build -trimpath -ldflags "-s -w \
         -X github.com/google/cadvisor/version.Version=${VERSION}" -o /cadvisor .

FROM ${BASE}
RUN apk upgrade --no-cache
COPY --from=construction /cadvisor /usr/bin/cadvisor
