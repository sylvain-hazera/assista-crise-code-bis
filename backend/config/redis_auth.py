"""Mot de passe de Redis (05/12/2026).

Redis n'avait pas de mot de passe : seul le réseau Docker `back` le protégeait, et le proxy nginx
est sur ce réseau. Le mot de passe arrive par un secret Docker (REDIS_PASSWORD_FILE), ou par
REDIS_PASSWORD. Les adresses redis:// restent écrites sans lui, dans le compose comme dans le
code : url_redis() l'ajoute au moment de se connecter. Sans mot de passe configuré (satellites,
poste de développement, tests), l'adresse est rendue telle quelle.

Aucun import de Django : sonnette_asgi.py s'en sert aussi.
"""
import os
from urllib.parse import quote, urlsplit, urlunsplit


def mot_de_passe():
    chemin = os.environ.get("REDIS_PASSWORD_FILE")
    if chemin:
        with open(chemin) as f:
            return f.read().strip()
    return os.environ.get("REDIS_PASSWORD") or ""


def url_redis(url):
    mdp = mot_de_passe()
    if not url or not mdp:
        return url
    morceaux = urlsplit(url)
    if "@" in morceaux.netloc:   # l'adresse porte déjà ses identifiants
        return url
    return urlunsplit(morceaux._replace(netloc=f":{quote(mdp, safe='')}@{morceaux.netloc}"))
