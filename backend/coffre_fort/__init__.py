"""Le coffre (05/12/2026) : seul détenteur de la clé qui ouvre les données les plus sensibles,
le registre des personnes vulnérables et les pièces d'identité. Voir noyau.py.

Ce paquet n'importe jamais Django : il tourne seul dans le conteneur ac_coffre (serveur.py),
et le backend s'en sert pour sceller (clé publique) et, hors production, pour ouvrir sur place.
"""
