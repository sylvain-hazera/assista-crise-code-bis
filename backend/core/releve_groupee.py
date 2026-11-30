"""Relève groupée (30/11/2026) : plusieurs lectures en une seule requête.

Le pare-feu applicatif (WAF) est le facteur limitant : ses règles OWASP coûtent environ 1 ms de
processeur PAR REQUÊTE, même vide (mesuré sur une copie isolée du WAF). Le plafond dépend donc
du nombre de requêtes, et l'application Android en envoyait une vingtaine à chaque relève (toutes
les 60 s), le pilotage huit toutes les 30 s.

POST /api/releve-groupee/  {"chemins": ["me/", "missions/", "points-eau/?lat=…", …]}
  -> {"reponses": [{"chemin": …, "statut": 200, "corps": <la réponse telle quelle>}, …]}

Chaque chemin est REJOUÉ dans toute la pile Django comme une vraie requête GET, avec le même
environnement WSGI (même jeton, même zone de travail X-Environment) : permissions, cloisonnement,
filtres et sérialiseurs sont exactement ceux de la lecture directe, aucun code de vue n'est
recopié ici. La main courante non plus ne change pas : AuditTraceMiddleware écrit pour chaque
sous-requête la même ligne de consultation qu'en direct (la requête englobante, elle, n'en écrit
pas, voir EXCLUDED_PREFIXES), avec « — relève groupée » dans le commentaire.

Le WAF lit le corps JSON de la requête englobante : un chemin piégé est inspecté comme il
l'aurait été dans l'adresse.
"""
import io
import json
import re

from django.core.handlers.wsgi import WSGIHandler, WSGIRequest
from django.db import transaction
from django.http import HttpResponse
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

MAX_CHEMINS = 40
# Posé dans l'environnement des sous-requêtes : AuditTraceMiddleware le mentionne dans la ligne.
REPERE = "assista.releve_groupee"

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
# Les lectures de la relève de l'application et du pilotage, et rien d'autre : ni écriture, ni
# fichier, ni administration. Un chemin absent est refusé pour lui seul (statut 400), le client
# le lit alors directement.
CHEMINS_ADMIS = re.compile(r"^(?:" + "|".join([
    # Application Android (ModeleApplication.synchroniser) et sa veille
    r"me/", r"missions/", r"teams/mes-equipes/", rf"teams/{_UUID}/messagerie-unifiee/",
    r"carte-terrain/perimetre/", r"carte-terrain/veille/", r"marqueurs-terrain/",
    r"manifestations/", rf"manifestations/{_UUID}/", r"crises/",
    r"types-demande/", r"types-information/", r"types-offre/", r"informations/",
    r"points-operationnels/", r"points-eau/", r"points-eau/signalements/",
    r"dossiers/", r"mes-mobilisations/", r"satellites/acces-local/", r"mes-notifications/",
    r"mon-engagement/", r"positions-equipes/",
    # Pilotage (PilotageService.rafraichirTerrain)
    r"pilotage/centres/", r"points-eau/couverture/", r"conversations/a-trier/", r"cellule/etat/",
    r"cellule/points/", r"messages-terrain/crise/", r"circuit-eau/",
]) + r")$")
# Paramètres : identifiants, nombres, coordonnées. Pas d'espace, de « # » ni de remontée « .. ».
_PARAMETRES = re.compile(r"^[A-Za-z0-9_.,;:%=&+\-]*$")

# Ce qu'on ne recopie pas dans une sous-requête : elle n'a pas de corps.
_SANS_CORPS = ("wsgi.input", "CONTENT_LENGTH", "CONTENT_TYPE", "HTTP_CONTENT_TYPE", "HTTP_CONTENT_LENGTH",
               "HTTP_X_HTTP_METHOD_OVERRIDE")

_gestionnaire = None


def _pile():
    """La pile Django complète (intergiciels compris), chargée une fois par processus."""
    global _gestionnaire
    if _gestionnaire is None:
        _gestionnaire = WSGIHandler()
    return _gestionnaire


def motif_de_refus(chemin):
    """None si le chemin est admis, sinon la raison (en clair, pour le client)."""
    if not isinstance(chemin, str) or not chemin or len(chemin) > 600:
        return "chemin invalide"
    adresse, _, parametres = chemin.partition("?")
    if ".." in chemin or not CHEMINS_ADMIS.match(adresse):
        return "chemin non admis dans une relève groupée"
    if not _PARAMETRES.match(parametres):
        return "paramètres invalides"
    if re.search(r"(?:^|&)motif=export(?:&|$)", parametres):
        return "un export ne passe pas par une relève groupée"
    return None


def rejouer(requete, chemin):
    """Rejoue `chemin` en GET dans toute la pile Django. Renvoie (statut, corps JSON en octets)."""
    environ = {cle: valeur for cle, valeur in requete.environ.items() if cle not in _SANS_CORPS}
    adresse, _, parametres = chemin.partition("?")
    environ.update({
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/api/" + adresse,
        "QUERY_STRING": parametres,
        "CONTENT_LENGTH": "0",
        "wsgi.input": io.BytesIO(b""),
        REPERE: True,
    })
    # Un point de sauvegarde par lecture : une erreur de base dans l'une n'empoisonne pas les
    # suivantes (et ce qu'elle aurait écrit est annulé, comme pour une requête en échec).
    with transaction.atomic():
        reponse = _pile().get_response(WSGIRequest(environ))
        if reponse.status_code >= 500:
            transaction.set_rollback(True)
    try:
        if getattr(reponse, "streaming", False):
            return status.HTTP_406_NOT_ACCEPTABLE, b"null"
        type_contenu = reponse.get("Content-Type", "") or ""
        corps = reponse.content
        if not corps:
            return reponse.status_code, b"null"
        if "json" not in type_contenu:
            # Une erreur rendue en page HTML garde son statut ; une réponse réussie qui n'est pas
            # du JSON (fichier, PDF) n'a rien à faire dans une relève groupée.
            return (reponse.status_code if reponse.status_code >= 400 else status.HTTP_406_NOT_ACCEPTABLE), b"null"
        return reponse.status_code, corps
    finally:
        # Surtout pas reponse.close() : il envoie request_finished, qui ferme la connexion à la
        # base au milieu de la requête englobante. On ne libère que ses ressources.
        for fermer in getattr(reponse, "_resource_closers", []):
            fermer()


class DebitReleveGroupee(SimpleRateThrottle):
    """Une relève par minute pour l'application, deux pour le pilotage : 30 par minute laissent
    de la marge (relèves forcées, plusieurs onglets) tout en bornant l'effet multiplicateur."""
    scope = "releve_groupee"
    rate = "30/min"

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class ReleveGroupeeView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [DebitReleveGroupee]

    def post(self, request):
        chemins = request.data.get("chemins") if isinstance(request.data, dict) else None
        if not isinstance(chemins, list) or not chemins:
            return Response({"detail": "Donnez la liste des chemins à relire (« chemins »)."},
                            status=status.HTTP_400_BAD_REQUEST)
        if len(chemins) > MAX_CHEMINS:
            return Response({"detail": f"Au plus {MAX_CHEMINS} chemins par relève groupée."},
                            status=status.HTTP_400_BAD_REQUEST)
        entrees = []
        for chemin in chemins:
            motif = motif_de_refus(chemin)
            if motif:
                statut, corps = status.HTTP_400_BAD_REQUEST, json.dumps({"detail": motif}).encode()
            else:
                statut, corps = rejouer(request._request, chemin)
            entrees.append(b'{"chemin":' + json.dumps(chemin if isinstance(chemin, str) else None).encode()
                           + b',"statut":' + str(statut).encode() + b',"corps":' + corps + b"}")
        # Les corps sont recopiés tels quels, sans être relus ni réécrits.
        return HttpResponse(b'{"reponses":[' + b",".join(entrees) + b"]}", content_type="application/json")
