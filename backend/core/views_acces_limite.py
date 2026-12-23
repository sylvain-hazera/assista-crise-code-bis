"""API de l'accès institutionnel limité (22/12/2026) : la matrice, et les ouvertures qu'un
administrateur ou le responsable d'une collectivité accorde. Règles : core/acces_limite.py."""
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import acces_limite, revue_droits
from .acces_limite import Domaine, Famille, Niveau
from .audit import audit_log
from .models import Institution, OuvertureAcces, PointOperationnel
from .permissions import (
    IsInstitutionalActorOrBureau, est_administrateur_reel, get_active_environment, nom_affichable,
)
from .pilotage_centres import institutions_du_point
from .role_crise import institutions_de


def _collectivites_dont_je_reponds(request) -> list:
    """Les institutions publiques de l'appelant dont il est un responsable (bureau, contact
    principal, ou rôle de responsable) : ce sont elles qui peuvent ouvrir un point."""
    siennes = Institution.objects.filter(pk__in=institutions_de(request)).select_related("type")
    return [i for i in siennes
            if acces_limite.famille_de(i) == Famille.PUBLIQUE and revue_droits.peut_revoir(request.user, i, get_active_environment(request))]


def _collectivite_qui_tient(request, point):
    """Celle des collectivités de l'appelant qui tient ce point, ou None."""
    tenu_par = institutions_du_point(point)
    for institution in _collectivites_dont_je_reponds(request):
        if institution.id in tenu_par:
            return institution
    if point.crise_id:
        from . import role_crise
        if role_crise.est_gestionnaire(request, point.crise):
            miennes = _collectivites_dont_je_reponds(request)
            return miennes[0] if miennes else None
    return None


def _ligne(o, request):
    return {
        "id": str(o.id), "institution": str(o.institution_id), "institution_nom": o.institution.nom,
        "domaine": o.domaine, "domaine_libelle": Domaine(o.domaine).label if o.domaine in Domaine.values else o.domaine,
        "point": str(o.point_id) if o.point_id else None, "point_nom": o.point.nom if o.point_id else "",
        "motif": o.motif, "date_fin": o.date_fin.isoformat() if o.date_fin else None, "active": o.active,
        "accordee_par": nom_affichable(o.accordee_par, request) if o.accordee_par_id else "",
        "accordee_au_nom_de": o.institution_accordante.nom if o.institution_accordante_id else "Administrateur de la plateforme",
        "date_creation": o.date_creation.isoformat(),
        "echue": bool(o.date_fin and o.date_fin < timezone.localdate()),
    }


class MatriceAccesView(APIView):
    """La matrice, la famille de mes institutions, et ce que je peux ouvrir."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        siennes = Institution.objects.filter(pk__in=institutions_de(request)).select_related("type")
        return Response({
            "matrice": acces_limite.matrice(),
            "familles": [{"code": f.value, "libelle": f.label} for f in Famille],
            "mes_institutions": [{"id": str(i.id), "nom": i.nom, "famille": acces_limite.famille_de(i)}
                                 for i in siennes],
            "domaines_fermes": acces_limite.domaines_fermes(request),
            "peut_ouvrir_un_domaine": est_administrateur_reel(request),
            "peut_ouvrir_un_point": est_administrateur_reel(request) or bool(_collectivites_dont_je_reponds(request)),
        })


class ChoixOuvertureView(APIView):
    """De quoi remplir le formulaire d'ouverture : les structures à accès limité, et les points
    que l'appelant peut ouvrir (tous pour l'administrateur, ceux de ses collectivités sinon)."""

    permission_classes = [IsInstitutionalActorOrBureau]

    def get(self, request):
        from django.db.models import Q

        admin = est_administrateur_reel(request)
        miennes = [i.id for i in _collectivites_dont_je_reponds(request)]
        if not admin and not miennes:
            return Response({"structures": [], "points": []})
        environment = get_active_environment(request)
        structures = [{"id": str(i.id), "nom": i.nom, "type": i.type.libelle if i.type_id else ""}
                      for i in Institution.objects.filter(actif=True).select_related("type", "institution_parente__type")
                      .filter(type__code__iregex="^(" + "|".join(sorted(acces_limite.TYPES_LIMITES)) + ")$").order_by("nom")
                      if acces_limite.est_limitee(i)]
        points = PointOperationnel.objects.filter(environment=environment).select_related("crise")
        if not admin:
            points = points.filter(Q(equipe__institution_id__in=miennes) | Q(responsable__institution_id__in=miennes)
                                   | Q(equipes_gestion__institution_id__in=miennes)).distinct()
        points = points.filter(Q(crise__isnull=True) | Q(crise__end_date__isnull=True)).order_by("nom")[:300]
        return Response({
            "structures": structures,
            "points": [{"id": str(p.id), "nom": p.nom, "crise": p.crise.name if p.crise_id else ""} for p in points],
        })


class OuverturesAccesView(APIView):
    """Liste et création des ouvertures. L'administrateur voit tout ; une collectivité, ce
    qu'elle a accordé ; une structure à accès limité, ce qu'on lui a ouvert."""

    permission_classes = [IsInstitutionalActorOrBureau]

    def _visibles(self, request):
        qs = (OuvertureAcces.objects.filter(environment=get_active_environment(request))
              .select_related("institution", "point", "accordee_par", "institution_accordante"))
        if est_administrateur_reel(request):
            return qs
        miennes = institutions_de(request)
        return qs.filter(institution_id__in=miennes) | qs.filter(institution_accordante_id__in=miennes)

    def get(self, request):
        return Response([_ligne(o, request) for o in self._visibles(request).distinct()])

    def post(self, request):
        environment = get_active_environment(request)
        domaine = (request.data.get("domaine") or "").strip()
        if domaine not in Domaine.values or acces_limite.LIMITES[Domaine(domaine)][0] != Niveau.ACCORD:
            raise ValidationError({"domaine": "Ce domaine ne s'ouvre pas sur accord."})
        motif = (request.data.get("motif") or "").strip()
        if len(motif) < 10:
            raise ValidationError({"motif": "Dites en une phrase pourquoi ce droit est ouvert (prestation, "
                                            "marché, convention)."})
        institution = Institution.objects.filter(pk=request.data.get("institution")).select_related("type").first()
        if institution is None:
            raise ValidationError({"institution": "Structure introuvable."})
        if not acces_limite.est_limitee(institution):
            raise ValidationError({"institution": "Cette structure n'est pas à accès limité : elle n'a pas "
                                                  "besoin d'une ouverture."})
        point = None
        if request.data.get("point"):
            point = PointOperationnel.objects.filter(pk=request.data.get("point"), environment=environment).first()
            if point is None:
                raise ValidationError({"point": "Point introuvable."})
        if (domaine == Domaine.POINT) != (point is not None):
            raise ValidationError({"point": "Un point est attendu pour « tenir un point précis », et pour lui seul."})

        accordante = None
        if not est_administrateur_reel(request):
            # Le responsable d'une collectivité n'ouvre que les points qu'elle tient.
            if point is None:
                raise PermissionDenied("Ouvrir un domaine entier relève de l'administrateur de la plateforme. "
                                       "Vous pouvez ouvrir un point précis que votre collectivité tient.")
            accordante = _collectivite_qui_tient(request, point)
            if accordante is None:
                raise PermissionDenied("Ce point n'est pas tenu par une collectivité dont vous êtes responsable.")

        date_fin = request.data.get("date_fin") or None
        if date_fin:
            from django.utils.dateparse import parse_date
            date_fin = parse_date(str(date_fin))
            if date_fin is None or date_fin < timezone.localdate():
                raise ValidationError({"date_fin": "Date de fin invalide ou passée."})
        ouverture = OuvertureAcces.objects.create(
            environment=environment, institution=institution, domaine=domaine, point=point, motif=motif,
            date_fin=date_fin, accordee_par=request.user, institution_accordante=accordante)
        audit_log(request=request, action_code="CREATION", objet_type="OuvertureAcces", objet_id=ouverture.id,
                  commentaire=f"Accès ouvert à {institution.nom} : {Domaine(domaine).label}"
                              + (f" (point {point.nom})" if point else "") + f". Motif : {motif}")
        return Response(_ligne(ouverture, request), status=status.HTTP_201_CREATED)


class OuvertureAccesRetraitView(APIView):
    """Retirer une ouverture : l'administrateur, ou un responsable de la collectivité qui l'a accordée."""

    permission_classes = [IsInstitutionalActorOrBureau]

    def post(self, request, pk):
        ouverture = (OuvertureAcces.objects.filter(pk=pk, environment=get_active_environment(request))
                     .select_related("institution", "point", "accordee_par", "institution_accordante").first())
        if ouverture is None:
            return Response({"error": "Ouverture introuvable."}, status=status.HTTP_404_NOT_FOUND)
        if not est_administrateur_reel(request) and not (
                ouverture.institution_accordante_id
                and revue_droits.peut_revoir(request.user, ouverture.institution_accordante, get_active_environment(request))):
            raise PermissionDenied("Seul celui qui a ouvert ce droit, ou l'administrateur, peut le retirer.")
        if ouverture.active:
            ouverture.active = False
            ouverture.retiree_par = request.user
            ouverture.date_retrait = timezone.now()
            ouverture.save(update_fields=["active", "retiree_par", "date_retrait"])
            audit_log(request=request, action_code="MODIFICATION", objet_type="OuvertureAcces", objet_id=ouverture.id,
                      commentaire=f"Accès retiré à {ouverture.institution.nom} : {ouverture.domaine}")
        return Response(_ligne(ouverture, request))
