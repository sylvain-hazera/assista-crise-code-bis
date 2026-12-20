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
# Préfixe des variables de version du projet (défaut : celui des projets Prometheus).
ARG VPREFIX=github.com/prometheus/common/version
ARG PAQUET=.
ARG MODULES="golang.org/x/net golang.org/x/crypto golang.org/x/text"
RUN git clone -q --depth 1 -b "${VERSION}" "${DEPOT}" /src
WORKDIR /src
# -mod=mod : certains dépôts livrent un vendor/ (Loki), qui ne suit pas les modules mis à jour.
RUN cd "${DOSSIER}" && for m in ${MODULES}; do go get "${m}@latest"; done \
    && go mod tidy \
    && CGO_ENABLED=0 go build -mod=mod -trimpath -ldflags "-s -w \
         -X ${VPREFIX}.Version=${VERSION#v} \
         -X ${VPREFIX}.Revision=recompile-go1.27" \
         -o /sortie/binaire "${PAQUET}"

FROM ${BASE}
ARG BINAIRE
COPY --from=construction /sortie/binaire ${BINAIRE}
