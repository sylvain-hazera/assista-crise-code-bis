"""L'APK « Pilotage » (01/12/2026) : application Android de la cellule de crise, avec passerelle
radio Meshtastic et MeshCore, et mode dégradé hors connexion.

Contrairement à l'APK des intervenants (servie publiquement sous /mobile/), elle n'est JAMAIS
publique : elle ne se télécharge que depuis l'administration, par un acteur institutionnel. Les
fichiers ne sont pas dans le dépôt (public sur GitHub) : `scripts/publier-mobile.sh` les dépose
dans un dossier de l'hôte, monté en lecture seule dans le backend (APK_PILOTAGE_DOSSIER, pour lire
`version.json`) et dans le proxy, qui les envoie après le contrôle d'accès (X-Accel-Redirect vers
la location interne /apk-pilotage-interne/), même patron que views_itineraire.

`version.json` :
    {"version": "0.1.0", "code": 1, "date": "...",
     "applications": {"assista-crise": {"fichier": "...apk", "taille": 123, "sha256": "..."},
                      "reserve-resilience": {...}}}
La marque suit le domaine visité, comme l'APK publique (home.component.ts, lienDeLApplication).
"""
import json
import os
from pathlib import Path

from django.http import Http404, HttpResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit import audit_log
from .permissions import IsInstitutionalActor, IsInstitutionalActorOrBureau

DOSSIER = Path(os.environ.get("APK_PILOTAGE_DOSSIER", "/srv/apk-pilotage"))
LOCATION_INTERNE = "/apk-pilotage-interne/"


def marque_de(request) -> str:
    hote = (request.get_host() or "").split(":")[0].lower()
    return "reserve-resilience" if hote.endswith("reserve-resilience.org") else "assista-crise"


def publication(request):
    """(version.json, entrée de la marque) ou Http404 si rien n'est publié pour cette marque."""
    try:
        donnees = json.loads((DOSSIER / "version.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Http404("L'application de pilotage n'est pas encore publiée.")
    entree = (donnees.get("applications") or {}).get(marque_de(request))
    fichier = (entree or {}).get("fichier") or ""
    # Un nom de fichier simple, présent dans le dossier : jamais un chemin venu d'ailleurs.
    if not fichier or Path(fichier).name != fichier or not (DOSSIER / fichier).is_file():
        raise Http404("L'application de pilotage n'est pas encore publiée pour ce site.")
    return donnees, entree


class VersionApplicationPilotageView(APIView):
    """GET applications/pilotage/ : version publiée (page d'administration, et l'APK elle-même
    pour proposer sa mise à jour)."""
    permission_classes = [IsInstitutionalActorOrBureau]   # le bureau d une association aussi (16/12/2026)

    def get(self, request):
        donnees, entree = publication(request)
        return Response({
            "version": donnees.get("version"), "code": donnees.get("code"), "date": donnees.get("date"),
            "taille": entree.get("taille"), "sha256": entree.get("sha256"), "marque": marque_de(request),
        })


class TelechargerApplicationPilotageView(APIView):
    """GET applications/pilotage/telecharger/ : l'APK de la marque, envoyée par le proxy."""
    permission_classes = [IsInstitutionalActorOrBureau]   # le bureau d une association aussi (16/12/2026)

    def get(self, request):
        donnees, entree = publication(request)
        fichier = entree["fichier"]
        reponse = HttpResponse(content_type="application/vnd.android.package-archive")
        reponse["X-Accel-Redirect"] = f"{LOCATION_INTERNE}{fichier}"
        reponse["Content-Disposition"] = f'attachment; filename="{fichier}"'
        reponse["Cache-Control"] = "private, no-store"
        audit_log(request=request, action_code="LECTURE", objet_type="ApplicationPilotage",
                  commentaire=f"Téléchargement de l'APK pilotage {donnees.get('version')} ({marque_de(request)})")
        return reponse
