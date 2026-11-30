"""Le jeton d'accès du compte de service d'un satellite auprès du central, gardé en mémoire.

Jusqu'au 30/11/2026, chaque passage des synchronisations du satellite (`synchroniser_mesh` toutes
les 30 s, `synchroniser_entrant` et `synchroniser_sortant` toutes les 300 s) commençait par une
connexion (`POST /api/token/`) : environ 1 700 connexions par satellite en 12 h, autant de
passages par le pare-feu applicatif et de vérifications de mot de passe pour rien, le jeton
d'accès vivant une heure. Les commandes tournent désormais en boucle dans un même processus
(`--boucle`) et réutilisent le jeton ici, renouvelé avant son expiration ou dès un refus 401.

Le jeton ne quitte jamais la mémoire du processus : rien n'est écrit sur disque.
"""
import time

import requests

# Le jeton d'accès vit une heure côté central (SIMPLE_JWT) : on le renouvelle avant.
DUREE_DE_VIE_S = 50 * 60

_jetons = {}


class JetonCentral:
    def __init__(self, central_url, email, mot_de_passe, horloge=time.monotonic):
        self.central_url = central_url.rstrip("/")
        self._email = email
        self._mot_de_passe = mot_de_passe
        self._horloge = horloge
        self._jeton = None
        self._obtenu = 0.0

    def jeton(self):
        """Le jeton en cours, ou un nouveau. Lève requests.RequestException si le central refuse
        ou ne répond pas."""
        if self._jeton is None or self._horloge() - self._obtenu >= DUREE_DE_VIE_S:
            reponse = requests.post(
                f"{self.central_url}/api/token/",
                json={"email": self._email, "password": self._mot_de_passe}, timeout=15,
            )
            reponse.raise_for_status()
            self._jeton = reponse.json()["access"]
            self._obtenu = self._horloge()
        return self._jeton

    def invalider(self):
        self._jeton = None

    def oublier_si_refuse(self, exc):
        """Après un échec : un 401 veut dire jeton périmé ou révoqué, le prochain passage en
        redemandera un."""
        if getattr(getattr(exc, "response", None), "status_code", None) == 401:
            self.invalider()


def pour(central_url, email, mot_de_passe):
    """Le même objet pour le même compte tout au long du processus."""
    cle = (central_url.rstrip("/"), email)
    courant = _jetons.get(cle)
    if courant is None or courant._mot_de_passe != mot_de_passe:
        courant = _jetons[cle] = JetonCentral(central_url, email, mot_de_passe)
    return courant


class CommandeEnBoucle:
    """Mélange pour une commande de synchronisation du satellite : `--boucle SECONDES` la fait
    tourner indéfiniment dans le même processus (le jeton est alors réutilisé), un passage en
    échec n'arrêtant pas les suivants. Sans l'option, un seul passage, comme avant."""

    def add_arguments(self, parser):
        parser.add_argument("--boucle", type=int, default=0, metavar="SECONDES",
                            help="Recommencer toutes les SECONDES secondes, sans fin.")

    def handle(self, *args, **options):
        intervalle = options.get("boucle") or 0
        if intervalle <= 0:
            return self.un_passage(*args, **options)
        import logging

        from django.db import close_old_connections
        journal = logging.getLogger(self.__module__)
        while True:
            close_old_connections()
            try:
                self.un_passage(*args, **options)
            except Exception:  # un passage en échec ne doit pas arrêter la boucle
                journal.exception("Passage de synchronisation en échec — retenté au prochain.")
            time.sleep(intervalle)
