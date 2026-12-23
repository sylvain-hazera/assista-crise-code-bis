# Image certbot du projet -- jusqu'au 22/10/2026 elle était construite à la main, sans
# Dockerfile nulle part (reconstituée ici depuis `docker history assista-certbot-ionos`).
#
# Deux greffons DNS, parce que deux zones chez deux hébergeurs différents :
#   - IONOS : zone assista-crise.fr (certificat principal, DNS-01) ;
#   - OVH   : zone reserve-resilience.org (marque blanche). Le partenaire est chez OVH, et
#     HTTP-01 est inutilisable ici -- le port 443 est restreint aux IP françaises et Let's
#     Encrypt valide depuis plusieurs points du globe, dont les adresses ne sont ni publiées
#     ni stables (voir README, « Le port 80 doit être joignable »).
#
# Construction :
#   docker build -t assista-certbot-ionos:latest proxy/certbot/
# Le nom d'image reste `assista-certbot-ionos` : il est câblé dans ~/scripts/renew-certs.sh et
# dans la procédure du README. Le renommer demanderait de toucher ces deux-là en même temps.
#
# Épinglée le 22/12/2026 sur ce que contient l'image en service (certbot 5.10.0, greffons
# ci-dessous) : avec `latest` et des greffons sans version, une reconstruction pouvait changer
# de version de certbot la veille d'un renouvellement. Monter de version : changer l'étiquette,
# reprendre l'empreinte (docker buildx imagetools inspect certbot/certbot:<étiquette>), aligner
# certbot-dns-ovh sur la même version, reconstruire, puis essayer un renouvellement à blanc
# (--dry-run) avant la nuit.
FROM certbot/certbot:v5.10.0@sha256:c5698da859429ccee0fcc299a8000368198222d1f9e789ab6e388b491e8ce06d

RUN pip install --no-cache-dir \
      certbot-dns-ionos==2024.11.9 \
      certbot-dns-ovh==5.10.0
