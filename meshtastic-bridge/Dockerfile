FROM python:3.12-slim
# Lien lent ou instable (satellite de BURDIGALA, 18/12/2026) : attendre et réessayer.
ENV PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bridge.py crypto.py proxy.py admin_meshtastic.py .

CMD ["python", "-u", "bridge.py"]
