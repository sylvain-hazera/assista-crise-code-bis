# Image tierce Alpine + correctifs du système parus depuis sa publication (voir ../README.md).
ARG BASE
FROM ${BASE}
ARG RETOUR_USER=root
USER root
RUN apk upgrade --no-cache
USER ${RETOUR_USER}
