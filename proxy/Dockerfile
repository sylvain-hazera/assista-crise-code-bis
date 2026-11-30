FROM nginx:alpine@sha256:fb4658584bd9a916ffb6f6e365f97c25cfdb2923801f551ea08356e695f14ff7


RUN rm /etc/nginx/conf.d/default.conf


COPY nginx.conf /etc/nginx/conf.d/default.conf

# Limites de connexions relevées pour la sonnette (voir nginx-principal.conf).
COPY nginx-principal.conf /etc/nginx/nginx.conf

EXPOSE 80