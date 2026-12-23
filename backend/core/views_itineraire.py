"""Navigateur hors ligne (28/11/2026) : couverture à télécharger, tuiles, fermetures, mode
véhicule de secours. Voir core/itineraire.py."""
from django.http import Http404, HttpResponse
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import itineraire as it
from .audit import audit_log
from .permissions import get_active_environment


def _nombre(valeur, nom, borne):
    try:
        v = float(valeur)
    except (TypeError, ValueError):
        raise ValidationError({"detail": f"{nom} manquante ou illisible."})
    if not -borne <= v <= borne:
        raise ValidationError({"detail": f"{nom} hors limites."})
    return v


class CouvertureItineraireView(APIView):
    """GET itineraire/couverture/?lat=&lon= : les tuiles à télécharger. La position n'est pas
    gardée ; arrondie par le téléphone à une centaine de mètres."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        lat = _nombre(request.query_params.get("lat"), "Latitude", 90)
        lon = _nombre(request.query_params.get("lon"), "Longitude", 180)
        env = get_active_environment(request)
        c = it.couverture(request.user, env, lat, lon)
        if c is None:
            return Response({"detail": "Les cartes d'itinéraire ne sont pas encore construites sur le serveur."}, status=503)
        c["secours"] = [{"id": str(cr.id), "nom": cr.name} for cr in it.crises_en_secours(request.user, env)]
        return Response(c)


class TuileItineraireView(APIView):
    """GET itineraire/tuile/<version>/<chemin> : une tuile compressée. L'API vérifie l'accès,
    le proxy envoie le fichier (X-Accel-Redirect vers /itineraire-interne/, location internal)."""
    permission_classes = [IsAuthenticated]

    def get(self, request, version, chemin):
        if not it.tuile_existe(version, chemin):
            raise Http404("Tuile inconnue.")
        reponse = HttpResponse(content_type="application/octet-stream")
        reponse["X-Accel-Redirect"] = f"/itineraire-interne/{version}/{chemin}"
        reponse["Cache-Control"] = "private, max-age=604800"
        return reponse


class FermeturesItineraireView(APIView):
    """GET itineraire/fermetures/?cadre=ouest,sud,est,nord : les fermetures à appliquer au calcul."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            ouest, sud, est, nord = (float(x) for x in str(request.query_params.get("cadre", "")).split(","))
        except ValueError:
            raise ValidationError({"detail": "Cadre attendu : ouest,sud,est,nord."})
        if not (-180 <= ouest < est <= 180 and -90 <= sud < nord <= 90):
            raise ValidationError({"detail": "Cadre invalide."})
        if est - ouest > 2 * it.CADRE_MAX_DEGRES or nord - sud > 2 * it.CADRE_MAX_DEGRES:
            raise ValidationError({"detail": "Cadre trop grand."})
        from django.utils import timezone
        return Response({"releve_le": timezone.now().isoformat(),
                         "fermetures": it.fermetures(request.user, get_active_environment(request), (ouest, sud, est, nord),
                                                     request=request)})


class SecoursItineraireView(APIView):
    """POST itineraire/secours/ : trace un trajet calculé en mode véhicule de secours (chef
    d'une équipe engagée seulement). Le téléphone l'envoie dès qu'il a du réseau."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        env = get_active_environment(request)
        crises = it.crises_en_secours(request.user, env)
        if not crises:
            raise PermissionDenied("Le mode véhicule de secours est réservé aux chefs d'une équipe engagée sur une crise en cours.")
        d = request.data
        options = [o for o in (d.get("options") or []) if o in ("fermetures", "acces", "sens_uniques")]
        crise = next((c for c in crises if str(c.id) == str(d.get("crise") or "")), crises[0])
        audit_log(request, "ITINERAIRE_SECOURS", "Itineraire", crise=crise,
                  commentaire=f"Trajet secours vers « {str(d.get('destination') or '')[:120]} » : "
                              f"{', '.join(options) or 'aucune option'} (calculé le {str(d.get('calcule_le') or '')[:32]})")
        return Response({"ok": True})
