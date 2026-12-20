# Image tierce Debian/Ubuntu + correctifs du système parus depuis sa publication (voir ../README.md).
ARG BASE
FROM ${BASE}
ARG RETOUR_USER=root
USER root
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/*
USER ${RETOUR_USER}
