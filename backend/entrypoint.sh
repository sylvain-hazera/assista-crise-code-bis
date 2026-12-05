#!/bin/bash

set -e

echo "Applying database migrations..."
python manage.py migrate --noinput

echo "Creating initial superuser from DJANGO_SUPERUSER_EMAIL/DJANGO_SUPERUSER_PASSWORD if provided..."
python manage.py shell <<EOF
import os
from django.contrib.auth import get_user_model
from core.crypto_fields import blind_index
User = get_user_model()

email = os.environ.get('DJANGO_SUPERUSER_EMAIL')
password = os.environ.get('DJANGO_SUPERUSER_PASSWORD')

if not email or not password:
    print("DJANGO_SUPERUSER_EMAIL/DJANGO_SUPERUSER_PASSWORD non fournis : aucun admin "
          "par défaut créé. Utilisez 'manage.py createsuperuser' pour créer le premier "
          "compte administrateur.")
elif User.objects.filter(email_bidx=blind_index(email)).exists():
    print(f"Un compte existe déjà pour {email}, aucune création.")
else:
    User.objects.create_user(
        username=email,
        email=email,
        password=password,
        type='ADMIN',
        enabled=True,
        is_superuser=True,
        is_staff=True
    )
    print(f"Superuser '{email}' created successfully with type ADMIN!")
EOF


echo "Creating default Request Types..."
python manage.py shell <<EOF
from core.models import RequestType, OfferType, InformationType 

# Classement « quoi + pour qui » (27/11/2026) : « Assistance à évacuation » est devenue
# Transport + personnes (migration 0400).
types_demandes = [
    'Hébergement',
    'Nourriture et eau',
    'Transport',
    'Matériel',
    'Soutien psychologique',
    'Autre'
]

types_offres = [
    'Hébergement',
    'Nourriture et eau',
    'Soins médicaux et paramédicaux',
    'Transport',
    'Matériel',
    'Soutien psychologique',
    'Bénévolat',
    'Autre'
]

types_informations = [
    'Information utile',
    'Danger imminent',
    'Départ de feu',
    'Inondation / montée des eaux',
    'Autre'
]

print("Creating RequestType...")
for t in types_demandes:
    RequestType.objects.get_or_create(type=t)
    print(f"  - {t}")

print("Creating OfferType...")
for t in types_offres:
    OfferType.objects.get_or_create(type=t)
    print(f"  - {t}")

print("Creating InformationType...")
for t in types_informations:
    InformationType.objects.get_or_create(type=t)
    print(f"  - {t}")

EOF

# Socle du catalogue des titres, avec leur régime de conservation. Constaté vide en
# production le 13/11/2026 : la liste « Type de document » de la page de dépôt ne proposait
# alors rien, et personne ne pouvait déposer quoi que ce soit. Idempotent, et ne défait jamais
# un reclassement fait à la main.
echo "Creating default qualifications..."
python manage.py initialiser_catalogue_qualifications --silencieux

echo "Collecting static files..."
# En production le conteneur est en lecture seule et l'image porte déjà ses fichiers statiques
# (rassemblés à la construction, voir le Dockerfile) ; ailleurs on les rassemble comme avant.
if [ -w /app/staticfiles ] || { [ ! -e /app/staticfiles ] && [ -w /app ]; }; then
    python manage.py collectstatic --noinput
else
    echo "Système de fichiers en lecture seule : fichiers statiques de l'image."
fi

echo "Starting server..."
exec "$@"
