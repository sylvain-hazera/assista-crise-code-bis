
# Python 3.12 (20/12/2026) : 3.10 n'a plus de correctifs de sécurité depuis octobre 2026 et
# Pillow 13 (correctifs CVE) ne s'installe plus dessus. Même version que les ponts radio.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
# Lien lent ou instable (satellite de BURDIGALA, 18/12/2026) : attendre et réessayer.
ENV PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10

# Variables d'environnement pour éviter les fichiers .pyc et logs bufférisés
ENV PYTHONDONTWRITEBYTECODE 1
ENV PYTHONUNBUFFERED 1

WORKDIR /app

# --- INSTALLATION DES DÉPENDANCES SYSTÈME (Pour GeoDjango/PostGIS) ---
# `upgrade` : correctifs de sécurité Debian parus depuis l'image de base épinglée (scan Trivy
# nocturne, 20/12/2026).
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
    binutils libproj-dev gdal-bin libgdal-dev \
    python3-gdal gcc python3-dev musl-dev \
    netcat-traditional \
    && rm -rf /var/lib/apt/lists/*

# Installation des dépendances Python. contraintes.txt (22/12/2026) fige la version de chacune,
# dépendances indirectes comprises : voir son en-tête.
COPY requirements.txt contraintes.txt ./
# pip/setuptools à jour d'abord : setuptools embarque wheel et jaraco.context, signalés par Trivy.
# Puis (20/12/2026) les outils de compilation sont retirés de l'image finale : gcc, en-têtes
# (python3-dev, libgdal-dev, libproj-dev, musl-dev, linux-libc-dev : 2 CVE critiques sans
# correctif) et pip lui-même ne servent qu'à installer. Les bibliothèques d'exécution (GDAL,
# PROJ, GEOS) restent, gardées par libgdal marquée « installée à la demande ».
# 21/12/2026 : retirés aussi, faute d'usage, gdal-bin et python3-gdal (ce dernier tirait le
# Python 3.13 de Debian, inutilisable par notre Python 3.12 : 5 CVE hautes), puis util-linux,
# mount, login et leurs bibliothèques (4 CVE hautes sans correctif), paquets « essentiels » dont
# un conteneur n'a pas l'usage. uuid de Python retombe sur sa version sans libuuid. apt-get check
# vérifie que l'état des paquets reste cohérent : l'image météo installe encore par-dessus.
RUN pip install --no-cache-dir -U pip setuptools \
    && pip install --no-cache-dir -r requirements.txt -c contraintes.txt \
    && apt-mark manual $(dpkg-query -W -f='${Package}\n' 'libgdal[0-9]*') >/dev/null \
    && apt-get purge -y --auto-remove gcc python3-dev libgdal-dev libproj-dev musl-dev linux-libc-dev \
      gdal-bin python3-gdal \
    && dpkg --purge --force-remove-essential --force-remove-protected --force-depends \
      login util-linux mount bsdutils liblastlog2-2 libmount1 libblkid1 libsmartcols1 libuuid1 \
    && apt-get check \
    && rm -rf /var/lib/apt/lists/* \
    && pip uninstall -y pip \
    && python -c "import django.contrib.gis.gdal, django.contrib.gis.geos; print('GDAL', django.contrib.gis.gdal.gdal_version())"

COPY . .

# Fichiers statiques rassemblés à la construction (05/12/2026) : en production le conteneur tourne
# en lecture seule (read_only du compose), entrypoint.sh ne peut plus les écrire au démarrage. Les
# valeurs ci-dessous ne servent qu'à charger les réglages, aucune n'atteint l'image finale.
RUN SECRET_KEY=construction DB_PASS=construction DB_USER=construction \
    FIELD_ENCRYPTION_KEY=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA= FIELD_BLIND_INDEX_KEY=construction \
    FILE_ENCRYPTION_KEY=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA= \
    python manage.py collectstatic --noinput -v 0

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Le point de montage /app/media est de toute façon écrasé par le bind mount hôte au
# démarrage : son appartenance ne dépend pas de cette commande, elle doit être gérée
# côté hôte séparément.
# `mkdir -p /app/media` : le dossier n'est PAS dans le dépôt (.gitignore). Sans lui dans
# l'image, un volume nommé monté là est créé en root:root et le serveur ne peut rien y écrire
# (constaté le 17/11/2026 sur un satellite installé depuis un clone).
RUN groupadd -g 10001 appuser \
    && useradd -u 10001 -g appuser -M -s /usr/sbin/nologin appuser \
    && mkdir -p /app/media \
    && chown -R appuser:appuser /app \
    # Dossier partagé avec le conteneur du broker MQTT (settings.MQTT_COMPTES_DIR) : Django y
    # écrit `passwd` et `acl`, le broker les lit. Créé ICI, avec ses droits, parce qu'un volume
    # nommé hérite de ceux du chemin tel qu'il existe dans l'image -- sans ça le volume serait
    # root:root et appuser ne pourrait pas y écrire.
    #
    # Groupe 1883 (mosquitto) + bit setgid (le « 2 » de 2750) : tout fichier créé dans ce dossier
    # hérite du groupe 1883, donc le broker peut le lire en 0640 sans que ces empreintes de mots
    # de passe soient lisibles par tous. Un `group_add` côté broker NE marche pas : Mosquitto
    # appelle setgroups() en basculant vers son propre utilisateur et abandonne les groupes
    # supplémentaires que Docker lui avait donnés (constaté le 06/11/2026 : « Unable to open
    # pwfile », conteneur en boucle de redémarrage). Le gid est écrit en clair, numérique : le
    # groupe mosquitto n'existe pas dans CETTE image.
    && mkdir -p /var/lib/assista/mqtt \
    && chown -R appuser:appuser /var/lib/assista \
    && chown appuser:1883 /var/lib/assista/mqtt \
    && chmod 2750 /var/lib/assista/mqtt
USER appuser

ENTRYPOINT ["/entrypoint.sh"]

# GUNICORN_WORKERS : l'image est partagée entre .113 (dev, machine modeste) et .114 (prod, 12
# coeurs/15 Go) -- un nombre de workers figé dans l'image a fait grimper le temps système à
# 90-96% sur .113 le 24/09 (6 workers taillés pour .114 tournant en même temps qu'un ng build,
# constaté par vmstat). Forme shell (pas exec) pour que ${...} soit interprété au démarrage du
# conteneur, pas gelé au build -- valeur par défaut prudente, à relever explicitement via
# l'env du conteneur sur une machine qui peut l'encaisser (.114 : GUNICORN_WORKERS=6).
#
# PROMETHEUS_MULTIPROC_DIR : sans lui, chaque worker a ses propres compteurs et /metrics renvoie
# ceux d'un worker au hasard. Activé ici par défaut (et pas via ENV, qui s'appliquerait aussi aux
# conteneurs de tests où le dossier n'existe pas) : .114 lance le conteneur par docker run, sans
# le tmpfs de docker-compose.yml. Vidé à chaque démarrage (valeurs d'anciens PID).
# --no-control-socket : gunicorn 26 tente sinon de créer ~/.gunicorn, inexistant pour appuser.
# --preload (26/11/2026) : Django chargé une fois puis partagé par les processus (copie à
# l'écriture) au lieu d'une copie par processus ; --max-requests : chaque processus est remplacé
# après environ 1000 requêtes, la mémoire ne dérive plus.
CMD ["sh", "-c", "export PROMETHEUS_MULTIPROC_DIR=\"${PROMETHEUS_MULTIPROC_DIR:-/tmp/prometheus-multiproc}\" && mkdir -p \"$PROMETHEUS_MULTIPROC_DIR\" && find \"$PROMETHEUS_MULTIPROC_DIR\" -mindepth 1 -delete && exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers ${GUNICORN_WORKERS:-3} --timeout 60 --preload --max-requests 1000 --max-requests-jitter 100 --no-control-socket"]