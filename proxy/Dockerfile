FROM nginx:alpine@sha256:25a0ee122bb000ec1286aa01f6dd34c8e01fb1a2c730e723398c513093cdc2c8
# Correctifs Alpine parus depuis l image de base (scan Trivy nocturne, 20/12/2026).
RUN apk upgrade --no-cache


RUN rm /etc/nginx/conf.d/default.conf


COPY nginx.conf /etc/nginx/conf.d/default.conf

# Limites de connexions relevées pour la sonnette (voir nginx-principal.conf).
COPY nginx-principal.conf /etc/nginx/nginx.conf

EXPOSE 80