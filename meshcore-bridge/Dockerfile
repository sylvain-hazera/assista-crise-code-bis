FROM python:3.12-slim
# Lien lent ou instable (satellite de BURDIGALA, 18/12/2026) : attendre et réessayer.
ENV PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10

WORKDIR /app

# Correctifs de sécurité Debian parus depuis l'image de base (scan Trivy nocturne, 20/12/2026).
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Les modules sont listés un à un, pas un `COPY . .` : l'image ne doit pas embarquer les
# fichiers de test ni les caches. Conséquence à ne pas oublier -- un module AJOUTÉ ici doit
# être ajouté à cette ligne, sinon le pont plante au démarrage sur son import, et seulement
# une fois déployé.
COPY bridge.py proxy.py admin_meshcore.py observateur_mqtt.py superviseur.py .

CMD ["python", "-u", "bridge.py"]
