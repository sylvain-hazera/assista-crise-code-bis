# Grafana + datasource et dashboards provisionnés. Une modification faite dans l'interface n'est
# pas conservée : modifier le JSON dans git.
FROM grafana/grafana:13.3.3
COPY provisioning /etc/grafana/provisioning
COPY dashboards /etc/grafana/dashboards
# Correctifs Alpine parus depuis l'image de base (scan Trivy nocturne, 20/12/2026).
USER root
RUN apk upgrade --no-cache
USER 472
