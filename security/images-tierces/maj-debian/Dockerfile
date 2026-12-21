# Image tierce Debian/Ubuntu + correctifs du système parus depuis sa publication (voir ../README.md).
ARG BASE
FROM ${BASE}
ARG RETOUR_USER=root
USER root
# RETRAITS : paquets de base sans usage dans le conteneur, retirés même « essentiels » (util-linux,
# login... : failles hautes sans correctif publié, 21/12/2026). apt-get check garantit un état des
# paquets cohérent ; à choisir image par image, après essai (voir ../README.md).
ARG RETRAITS=""
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y \
    && if [ -n "${RETRAITS}" ]; then \
         dpkg --purge --force-remove-essential --force-remove-protected --force-depends ${RETRAITS} \
         && apt-get check; fi \
    && rm -rf /var/lib/apt/lists/*
USER ${RETOUR_USER}
