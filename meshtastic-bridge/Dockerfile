# Alpine (21/12/2026) : la base Debian portait une quinzaine de failles hautes sans correctif
# publié (util-linux, login, ncurses, perl...), dont le pont n'a pas l'usage.
FROM python:3.12-alpine
# Lien lent ou instable (satellite de BURDIGALA, 18/12/2026) : attendre et réessayer.
ENV PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10

WORKDIR /app

# Correctifs de sécurité parus depuis l'image de base (scan Trivy nocturne, 20/12/2026).
RUN apk upgrade --no-cache

COPY requirements.txt .
# pip retiré une fois les dépendances installées : inutile à l'exécution, et porteur de failles.
RUN pip install --no-cache-dir -r requirements.txt && pip uninstall -y -q pip

COPY bridge.py crypto.py proxy.py admin_meshtastic.py stockage_local.py .

CMD ["python", "-u", "bridge.py"]
