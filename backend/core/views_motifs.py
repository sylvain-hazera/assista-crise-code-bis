# Motif d'une demande corrigé par la collectivité, et tableau des demandes et signalements en CSV
# ou PDF (02/01/2027).
#
# Règle des modules de vues : ne jamais importer core.views au premier niveau (import circulaire).
import uuid

from django.http import HttpResponse
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import classement, export_signalements
from .acces_limite import AccesParDomaineMixin, Domaine
from .audit import audit_log
from .models import AuditLog, RequestType
from .permissions import IsInstitutionalActor, institution_agit_sur

MAX_FICHES = 500
MAX_EXPORT = 3000


class ChangerMotifMixin:
    """La collectivité corrige le motif d'une ou de plusieurs demandes. Le droit se déclare dans le
    `get_permissions` de la vue, qui remplace celui d'un mixin."""

    @action(detail=False, methods=["post"], url_path="changer-motif")
    def changer_motif(self, request):
        """{ids: [...], request_type: uuid}. Une fiche hors du périmètre de l'appelant fait tout
        refuser : rien n'est modifié à moitié."""
        ids = request.data.get("ids")
        if not isinstance(ids, list) or not ids or len(ids) > MAX_FICHES:
            raise ValidationError({"ids": f"De 1 à {MAX_FICHES} fiches."})
        try:
            ids = {uuid.UUID(str(i)) for i in ids}
            motif = RequestType.objects.select_related("parent").filter(pk=uuid.UUID(str(request.data.get("request_type"))), actif=True).first()
        except ValueError:
            raise ValidationError({"error": "Identifiant invalide."})
        if motif is None:
            raise ValidationError({"request_type": "Motif inconnu."})
        fiches = list(self.get_queryset().filter(pk__in=ids))
        if len(fiches) != len(ids):
            return Response({"error": "Une des fiches n'existe plus."}, status=status.HTTP_404_NOT_FOUND)
        if not all(institution_agit_sur(request, f) for f in fiches):
            raise PermissionDenied("Une de ces fiches ne relève ni de votre zone ni d'une crise où vous intervenez.")
        admis = classement.beneficiaires_admis(motif, "demande")
        modifiees = [f for f in fiches if f.request_type_id != motif.id]
        for fiche in modifiees:
            avant = str(fiche.request_type)
            champs = {"request_type": motif}
            if fiche.beneficiaire not in admis:
                champs.update(beneficiaire=admis[0] if admis else None, categorie_animaux=None, nombre_animaux=None)
            self.queryset.model.objects.filter(pk=fiche.pk).update(**champs)
            audit_log(request=request, action_code="MODIFICATION", objet_type="Request", objet_id=fiche.id, crise=fiche.crisis,
                      commentaire=f"Motif de la demande : « {avant} » devient « {motif.type} »")
        return Response({"modifiees": len(modifiees)})


class ExportSignalementsView(AccesParDomaineMixin, APIView):
    """GET /api/signalements/export/?sortie=csv|pdf&genres=Request,Information plus les filtres de la
    page Signalements (scope, echelle, actif, search, status, motif_demande, ids, crisis), `commune` (nom) et
    `tri`/`sens`. Toutes les fiches retenues, pas seulement la page affichée."""
    permission_classes = [IsInstitutionalActor]
    domaine_acces = Domaine.DEMANDES

    def get(self, request):
        from .views_soumissions import InformationViewSet, RequestViewSet

        sortie = request.query_params.get("sortie") or "csv"
        if sortie not in ("csv", "pdf"):
            raise ValidationError({"sortie": "csv ou pdf."})
        vues = {"Request": RequestViewSet, "Information": InformationViewSet}
        genres = [g for g in (request.query_params.get("genres") or "Request,Information").split(",") if g]
        if not genres or any(g not in vues for g in genres):
            raise ValidationError({"genres": "Request et/ou Information."})
        commune = export_signalements._cle((request.query_params.get("commune") or "").strip())

        retenues = []
        for genre in dict.fromkeys(genres):
            vue = vues[genre](request=request, args=(), kwargs={}, format_kwarg=None, action="list")
            qs = vue.filter_queryset(vue.get_queryset())
            if qs.count() > MAX_EXPORT:
                raise ValidationError({"error": f"Plus de {MAX_EXPORT} fiches : resserrez les filtres avant d'exporter."})
            serialiseur = vue.serializer_class(context={"request": request})
            for fiche in qs:
                if not serialiseur._location_visible(fiche):
                    continue   # hors de la zone : ni nom ni contact, donc rien à exporter
                donnees = serialiseur.to_representation(fiche)
                if commune and commune not in export_signalements._cle(donnees.get("commune")):
                    continue
                retenues.append((fiche, export_signalements.ligne(fiche, donnees, genre)))

        lignes = export_signalements.trier([l for _, l in retenues], request.query_params.get("tri") or "date",
                                           request.query_params.get("sens") == "asc")
        crises = {f.crisis_id: f.crisis for f, _ in retenues}
        # Les filtres ont déjà vérifié l'identifiant.
        voulu = request.query_params.get("motif_demande") if genres == ["Request"] else None
        motif = RequestType.objects.filter(pk=voulu).first() if voulu else None
        libelle = motif.type if motif else ""
        for genre in dict.fromkeys(genres):
            ids = [f.id for f, _ in retenues if type(f).__name__ == genre]
            if ids:
                audit_log(request=request, action_code="EXPORT", objet_type=genre, objet_id=None,
                          crise=next(iter(crises.values())) if len(crises) == 1 else None,
                          exposition=AuditLog.Exposition.EXPORT, objets_ids=ids,
                          commentaire=f"Export {sortie.upper()} avec coordonnées : {len(ids)} fiche(s)"
                                      + (f", motif « {libelle} »" if libelle else ""))

        nom = f"{slugify(libelle) or 'signalements'}-{timezone.localdate():%Y%m%d}"
        if sortie == "csv":
            reponse = HttpResponse(export_signalements.en_csv(lignes), content_type="text/csv; charset=utf-8")
            reponse["Content-Disposition"] = f'attachment; filename="{nom}.csv"'
            return reponse
        from .views_socle import _nommer_pour, _reponse_pdf
        from .zone_scoping import _institution_regardee
        institution = _institution_regardee(request)
        return _reponse_pdf(export_signalements.en_pdf(
            lignes, titre=("Demandes et signalements" if len(set(genres)) == 2 else "Demandes d'aide" if genres[0] == "Request" else "Signalements")
            + (f" — {libelle}" if libelle else ""),
            institution=(institution.nom_affichage or institution.nom) if institution else "",
            edite_par=_nommer_pour(request)(request.user)), nom)
