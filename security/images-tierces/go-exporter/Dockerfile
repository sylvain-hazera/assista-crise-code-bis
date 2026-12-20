# Exportateur Go recompilé avec un Go récent (voir ../README.md).
#   BASE    : image d'origine, dont on garde tout sauf le binaire
#   DEPOT   : dépôt git, VERSION : étiquette git (même version que BASE)
#   DOSSIER : dossier du module Go dans le dépôt (cAdvisor : cmd)
#   PAQUET  : paquet main à compiler (. ou ./cmd/xxx), BINAIRE : chemin du binaire dans BASE
#   MODULES : modules Go à monter à leur dernière version (signalés par Trivy)
ARG BASE
FROM golang:1.27-alpine AS construction
RUN apk add --no-cache git
ARG DEPOT
ARG VERSION
ARG DOSSIER=.
ARG PAQUET=.
ARG MODULES="golang.org/x/net golang.org/x/crypto golang.org/x/text"
RUN git clone -q --depth 1 -b "${VERSION}" "${DEPOT}" /src
WORKDIR /src
RUN cd "${DOSSIER}" && for m in ${MODULES}; do go get "${m}@latest"; done \
    && go mod tidy \
    && CGO_ENABLED=0 go build -trimpath -ldflags "-s -w \
         -X github.com/prometheus/common/version.Version=${VERSION#v} \
         -X github.com/prometheus/common/version.Revision=recompile-go1.27" \
         -o /sortie/binaire "${PAQUET}"

FROM ${BASE}
ARG BINAIRE
COPY --from=construction /sortie/binaire ${BINAIRE}
