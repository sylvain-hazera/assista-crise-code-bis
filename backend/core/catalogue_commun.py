"""Le catalogue commun de compétences et de matériels, complété pendant une crise (31/12/2026).

Décision de Sylvain : une entrée ajoutée à la volée sert **immédiatement**, mais reste à la crise
et à l'institution qui l'ont ajoutée (`a_valider`) ; l'administrateur la garde ensuite pour tous, la
fond dans une entrée existante, ou la retire. Jusque-là, une faute de frappe saisie dans une
commune entrait dans les listes de toute la France, dans les deux zones.
"""
from django.core.exceptions import ValidationError as IdentifiantInvalide
from django.db import IntegrityError, transaction
from django.db.models import Q
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from .audit import audit_log
from .permissions import est_administrateur_reel


def _champ_actif(modele) -> str:
    return "active" if any(f.name == "active" for f in modele._meta.concrete_fields) else "actif"


def visibles(request, modele):
    """Le catalogue vu par l'appelant : ce qui est validé, plus ce que son institution ou une crise
    qu'il suit a ajouté. L'administrateur voit tout."""
    tout = modele.objects.all()
    if est_administrateur_reel(request):
        return tout
    utilisateur = getattr(request, "user", None)
    if not getattr(utilisateur, "is_authenticated", False):
        return tout.filter(a_valider=False)
    from .role_crise import crises_suivies

    crises = list(tout.filter(a_valider=True, crise_origine__isnull=False).values_list("crise_origine", flat=True).distinct())
    vu = Q(a_valider=False) | Q(crise_origine__in=crises_suivies(request, crises) if crises else [])
    if getattr(utilisateur, "institution_id", None):
        vu |= Q(institution_origine=utilisateur.institution_id)
    return tout.filter(vu)


def origine(request) -> dict:
    """Ce qu'on retient d'un ajout : à valider, et d'où il vient. Un administrateur ajoute pour tous."""
    if est_administrateur_reel(request):
        return {"a_valider": False}
    from .models import Crisis
    from .role_crise import est_membre

    crise = None
    if getattr(request.user, "is_authenticated", False) and request.data.get("crise"):
        try:
            crise = Crisis.objects.filter(pk=request.data["crise"]).first()
        except (ValueError, TypeError, IdentifiantInvalide):
            pass   # identifiant mal formé : l'ajout reste valable, sans crise
        if crise is not None and not est_membre(request, crise):
            crise = None
    return {"a_valider": True, "crise_origine": crise, "institution_origine": getattr(request.user, "institution", None)}


def usages(entree) -> int:
    """Combien de lignes citent cette entrée, toutes tables confondues."""
    total = 0
    for lien in entree._meta.related_objects:
        if lien.many_to_many:
            total += lien.through._default_manager.filter(**{lien.field.m2m_reverse_field_name(): entree.pk}).count()
        else:
            total += lien.related_model._default_manager.filter(**{lien.field.name: entree.pk}).count()
    return total


def fondre(source, cible) -> int:
    """Reporte sur `cible` tout ce qui cite `source`, puis supprime `source`. Tout ou rien."""
    if source.pk == cible.pk:
        raise ValidationError({"error": "Choisissez une autre entrée que celle-ci."})
    if cible.a_valider:
        raise ValidationError({"error": f"« {cible.nom} » est elle-même à valider : gardez-la d'abord."})
    reportees = 0
    with transaction.atomic():
        for lien in source._meta.related_objects:
            plusieurs = lien.many_to_many
            modele = lien.through if plusieurs else lien.related_model
            champ = lien.field.m2m_reverse_field_name() if plusieurs else lien.field.name
            lignes = modele._default_manager.filter(**{champ: source.pk})
            if modele is type(source):
                lignes = lignes.exclude(pk=cible.pk)
            for pk in list(lignes.values_list("pk", flat=True)):
                try:
                    with transaction.atomic():
                        modele._default_manager.filter(pk=pk).update(**{champ: cible})
                    reportees += 1
                except IntegrityError:
                    if plusieurs:   # la même fiche cite déjà les deux : une seule mention suffit
                        modele._default_manager.filter(pk=pk).delete()
                        continue
                    raise ValidationError({"error": f"« {source.nom} » et « {cible.nom} » sont déjà utilisées ensemble au même "
                                                    "endroit (un même centre, par exemple). Gardez l'entrée, ou retirez-la."})
        source.delete()
    return reportees


class CatalogueCommunMixin:
    """À poser devant `TagLikeViewSetMixin` : visibilité, origine des ajouts, tri par l'administrateur."""

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        if self.action == "list":
            queryset = queryset.filter(pk__in=visibles(self.request, queryset.model).values("pk"))
        return queryset

    def _entree_a_trier(self):
        if not est_administrateur_reel(self.request):
            raise PermissionDenied("Cette action est réservée aux administrateurs.")
        entree = self.get_object()
        if not entree.a_valider:
            raise ValidationError({"error": f"« {entree.nom} » n'est plus à valider."})
        return entree

    def _tracer(self, entree_id, quoi):
        audit_log(request=self.request, action_code="MODIFICATION", objet_type=self.queryset.model.__name__,
                  objet_id=entree_id, commentaire=quoi)

    @action(detail=False, methods=["get"], url_path="a-valider")
    def a_valider(self, request):
        """Les ajouts en attente, avec leur origine et ce qui s'en sert déjà."""
        if not est_administrateur_reel(request):
            raise PermissionDenied("Cette action est réservée aux administrateurs.")
        attente = self.queryset.model.objects.filter(a_valider=True).select_related("institution_origine", "crise_origine")
        return Response([{
            "id": str(e.pk), "nom": e.nom, "usages": usages(e),
            "institution": e.institution_origine.nom if e.institution_origine_id else None,
            "crise": e.crise_origine.name if e.crise_origine_id else None,
            "crise_en_cours": bool(e.crise_origine_id and e.crise_origine.end_date is None),
        } for e in attente.order_by("nom")])

    @action(detail=True, methods=["post"])
    def garder(self, request, pk=None):
        """L'entrée rejoint le catalogue de tous."""
        entree = self._entree_a_trier()
        entree.a_valider = False
        entree.save(update_fields=["a_valider"])
        self._tracer(entree.pk, f"Catalogue commun : « {entree.nom} » gardée pour tous")
        return Response(self.get_serializer(entree).data)

    @action(detail=True, methods=["post"])
    def fusionner(self, request, pk=None):
        """L'entrée est fondue dans une autre, qui reprend tout ce qui la citait."""
        entree = self._entree_a_trier()
        try:
            cible = self.queryset.model.objects.filter(pk=request.data.get("vers") or None).first()
        except (ValueError, TypeError, IdentifiantInvalide):
            cible = None
        if cible is None:
            raise ValidationError({"error": "Choisissez l'entrée à conserver."})
        identifiant, nom = entree.pk, entree.nom
        reportees = fondre(entree, cible)
        self._tracer(identifiant, f"Catalogue commun : « {nom} » fondue dans « {cible.nom} » ({reportees} reprise(s))")
        return Response(self.get_serializer(cible).data)

    @action(detail=True, methods=["post"])
    def retirer(self, request, pk=None):
        """Supprimée si rien ne la cite ; sinon désactivée, pour ne rien effacer d'un dossier."""
        entree = self._entree_a_trier()
        identifiant, nom, utilisee = entree.pk, entree.nom, usages(entree) > 0
        if utilisee:
            champ = _champ_actif(type(entree))
            setattr(entree, champ, False)
            entree.a_valider = False
            entree.save(update_fields=[champ, "a_valider"])
        else:
            entree.delete()
        self._tracer(identifiant, f"Catalogue commun : « {nom} » {'désactivée' if utilisee else 'supprimée'}")
        return Response({"supprimee": not utilisee})
