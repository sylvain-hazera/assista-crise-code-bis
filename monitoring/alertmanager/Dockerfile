# Alertmanager + configuration de production (choisie par --config.file dans docker-compose.prod.yml).
# En dev, alertmanager.yml est monté sur le chemin par défaut. Aucun secret : lus dans /run/secrets.
# Binaires recompilés (20/12/2026) avec un Go récent et golang.org/x/net à jour (CVE de Go dans
# l'image officielle) ; interface web : l'archive publiée avec la version.
ARG VERSION=v0.35.1
FROM golang:1.27-alpine AS construction
RUN apk add --no-cache git curl
ARG VERSION
RUN git clone -q --depth 1 -b "${VERSION}" https://github.com/prometheus/alertmanager /src
WORKDIR /src
RUN curl -fsSL --retry 5 "https://github.com/prometheus/alertmanager/releases/download/${VERSION}/alertmanager-web-ui-${VERSION#v}.tar.gz" \
      | tar -xz -C ui/app \
    && go get golang.org/x/net@latest && go mod tidy \
    && for b in alertmanager amtool; do \
         CGO_ENABLED=0 go build -trimpath -tags netgo,builtinassets -ldflags "-s -w \
           -X github.com/prometheus/common/version.Version=${VERSION#v} \
           -X github.com/prometheus/common/version.Revision=recompile-go1.27" -o /sortie/$b ./cmd/$b || exit 1; \
       done

FROM prom/alertmanager:${VERSION}
COPY --from=construction /sortie/alertmanager /sortie/amtool /bin/
COPY alertmanager.prod.yml /etc/alertmanager/
RUN amtool check-config /etc/alertmanager/alertmanager.prod.yml
