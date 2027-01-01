"""GET /api/territoire/ (19/12/2026) : le territoire de l'instance (fuseau, indicatif, centre
des cartes, radio, sources couvertes) et les communes des territoires que geo.api.gouv.fr ne
sert pas. Public : l'interface le lit avant toute connexion (formulaires publics, carte)."""
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .une_seule_fois import une_seule_fois
from .territoires import (
    CODES_POSTAUX_PAR_COMMUNE, COMMUNES_PAR_TERRITOIRE, DEPARTEMENTS_OUTRE_MER, POPULATION_PAR_COMMUNE,
    TERRITOIRES, en_dict, territoire_affichage, territoire_instance,
)


def _utilisateur_si_connecte(request):
    """L'utilisateur du jeton, s'il y en a un valide ; None sinon, sans jamais refuser : la
    page est publique, un jeton périmé ne doit pas la casser."""
    from rest_framework_simplejwt.authentication import JWTAuthentication

    try:
        resultat = JWTAuthentication().authenticate(request)
    except Exception:
        return None
    return resultat[0] if resultat else None


def territoire_affiche(request):
    """Le territoire de la structure de l'utilisateur connecté, s'il en a un (sur le central,
    une mairie calédonienne voit la Nouvelle-Calédonie) ; celui de l'instance sinon."""
    utilisateur = _utilisateur_si_connecte(request)
    institution = getattr(utilisateur, "institution", None) if utilisateur is not None else None
    return territoire_affichage(getattr(institution, "departement_code", "")) or territoire_instance()


class TerritoireView(APIView):
    """Public (lu avant toute connexion). Avec un jeton valide, le territoire est celui de la
    structure de l'utilisateur (19/12/2026), ce que l'appli Android lit au démarrage."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        donnees = en_dict(territoire_affiche(request))
        donnees["instance"] = territoire_instance().code
        # Collectivités et départements d'outre-mer (affichage), pour le choix du visiteur.
        donnees["territoires"] = {code: en_dict(t) for code, t in {**DEPARTEMENTS_OUTRE_MER, **TERRITOIRES}.items()}
        donnees["communes"] = [
            {"code": code, "nom": nom, "codeDepartement": dep, "niveau": niveau,
             "nom_niveau": TERRITOIRES[dep].niveaux_intermediaires.get(niveau, ""),
             "aire_coutumiere": aire, "latitude": lat, "longitude": lon,
             "codesPostaux": CODES_POSTAUX_PAR_COMMUNE.get(code, []),
             "population": POPULATION_PAR_COMMUNE.get(code)}
            for dep, lignes in COMMUNES_PAR_TERRITOIRE.items()
            for code, nom, niveau, aire, lat, lon in lignes
        ]
        return Response(donnees)


class AlertesTerritoireView(APIView):
    """Les alertes déclarées par l'autorité du territoire (phases cycloniques, tsunami).

    GET ?territoire=988 : celles en cours et les vingt dernières levées, les phases du
    territoire (elles changent d'un bassin à l'autre), ses communes, et si le compte peut
    déclarer. POST {territoire, nature, niveau, nom?, communes?, message?, alerte?} : déclare,
    change de phase (alerte = id) ou lève (niveau = LEVEE). Réservé à la sécurité civile et au
    haut-commissariat du territoire (et aux administrateurs)."""
    permission_classes = [IsAuthenticated]

    def _territoire(self, request, valeur):
        inst = getattr(request.user, "institution", None)
        return str(valeur or getattr(inst, "departement_code", "") or "")

    def get(self, request):
        from . import alertes_territoire
        from .models import AlerteTerritoriale, Commune
        from .permissions import get_active_environment

        territoire = self._territoire(request, request.query_params.get("territoire"))
        env = get_active_environment(request)
        en_cours = alertes_territoire.en_cours(territoire, env)
        levees = AlerteTerritoriale.objects.filter(territoire=territoire, environment=env,
                                                   levee_le__isnull=False)[:20]
        return Response({
            "territoire": territoire,
            "peut_declarer": alertes_territoire.peut_declarer(request.user, territoire),
            "niveaux": {n: [{"code": c, "libelle": l, "rang": r} for c, (l, r) in niv.items()]
                        for n, niv in alertes_territoire.niveaux_de(territoire).items()},
            "communes": [{"code": c, "nom": nom} for c, nom in Commune.objects.filter(
                departement_code=territoire).order_by("nom").values_list("code", "nom")],
            # Les territoires d'outre-mer, pour le choix d'un administrateur de la plateforme.
            "territoires": [{"code": c, "nom": (territoire_affichage(c).nom if territoire_affichage(c) else c)}
                            for c in alertes_territoire.TERRITOIRES_DECLARANTS],
            "en_cours": [alertes_territoire.en_dict(a) for a in en_cours],
            "levees": [alertes_territoire.en_dict(a) for a in levees],
        })

    @une_seule_fois(30)
    def post(self, request):
        from . import alertes_territoire
        from .audit import audit_log
        from .models import AlerteTerritoriale
        from .permissions import get_active_environment

        territoire = self._territoire(request, request.data.get("territoire"))
        env = get_active_environment(request)
        alerte = None
        if request.data.get("alerte"):
            alerte = AlerteTerritoriale.objects.filter(pk=request.data["alerte"], territoire=territoire,
                                                       environment=env).first()
            if alerte is None:
                return Response({"error": "Alerte introuvable."}, status=404)
        try:
            alerte = alertes_territoire.declarer(
                request.user, territoire, str(request.data.get("nature") or (alerte.nature if alerte else "")),
                str(request.data.get("niveau") or ""), nom=request.data.get("nom") or "",
                communes=request.data.get("communes") or [], message=request.data.get("message") or "",
                alerte=alerte, environment=env)
        except alertes_territoire.DeclarationRefusee as exc:
            return Response({"error": str(exc)}, status=403 if "Réservé" in str(exc) else 400)
        audit_log(request=request, action_code="MODIFICATION", objet_type="AlerteTerritoriale",
                  commentaire=f"{alertes_territoire.titre_de(alerte)} ({territoire})",
                  institution=getattr(request.user, "institution", None))
        return Response(alertes_territoire.en_dict(alerte), status=201)


class CartesTerritoireView(APIView):
    """GET /api/territoire/cartes/[?territoire=988] : l'inventaire des cartes hors ligne du
    territoire de ma structure (ou celui demandé), avec les adresses de téléchargement. 404
    tant qu'elles ne sont pas construites (core/cartes_territoire.py)."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from . import cartes_territoire

        institution = getattr(request.user, "institution", None)
        code = request.query_params.get("territoire") or getattr(institution, "departement_code", "") \
            or territoire_instance().code
        m = cartes_territoire.manifeste(str(code))
        if m is None:
            return Response({"detail": "Pas de cartes hors ligne pour ce territoire."}, status=404)
        m["adresses"] = {nom: f"territoire/cartes/{m['territoire']}/{m['version']}/{nom}" for nom in m["fichiers"]}
        return Response(m)


class FichierCartesTerritoireView(APIView):
    """GET /api/territoire/cartes/<territoire>/<version>/<fichier> : envoyé par le proxy."""
    permission_classes = [IsAuthenticated]

    def get(self, request, territoire, version, fichier):
        from django.http import HttpResponse

        from . import cartes_territoire

        interne = cartes_territoire.fichier_servi(territoire, version, fichier)
        if interne is None:
            return Response({"detail": "Cette carte n'est plus disponible : relancez le téléchargement."},
                            status=404)
        reponse = HttpResponse()
        reponse["X-Accel-Redirect"] = interne
        reponse["Content-Type"] = "application/octet-stream"
        return reponse
