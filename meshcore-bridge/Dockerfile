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

# Les modules sont listés un à un, pas un `COPY . .` : l'image ne doit pas embarquer les
# fichiers de test ni les caches. Conséquence à ne pas oublier -- un module AJOUTÉ ici doit
# être ajouté à cette ligne, sinon le pont plante au démarrage sur son import, et seulement
# une fois déployé.
COPY bridge.py proxy.py admin_meshcore.py observateur_mqtt.py superviseur.py stockage_local.py .

CMD ["python", "-u", "bridge.py"]
