# Référentiels : besoins, compétences, types de demande, d'offre et d'information.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.db.models import Case, IntegerField, When
from rest_framework import viewsets, status, generics, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from .audit import audit_log
from .catalogue_commun import CatalogueCommunMixin, origine as origine_catalogue
from .permissions import (
    administre,
    IsAdministrateurReelOuLecture,
    IsInstitutionalActor,
    get_active_environment,
)
from .views_socle import TagLikeViewSetMixin, EnvironmentScopedViewSetMixin, _appartient_a_equipe
from .affectation_dossiers import resuggerer_dossiers, requalifier_dossiers_en_attente
from .models import (
    Crisis,
    Besoin,
    BesoinCompetence,
    BesoinMateriel,
    Competence,
    AffectationCompetence,
    RequestType,
    RequestTypeBesoin,
    OfferType,
    InformationType,
    OfferTypeBesoin,
    InformationTypeBesoin,
)
from .serializers import (
    RequestTypeBesoinSerializer,
    OfferTypeBesoinSerializer,
    InformationTypeBesoinSerializer,
    RequestTypeSerializer,
    OfferTypeSerializer,
    InformationTypeSerializer,
    CompetenceSerializer,
    AffectationCompetenceSerializer,
    BesoinSerializer,
    BesoinCompetenceSerializer,
    BesoinMaterielSerializer,
)


class BesoinViewSet(TagLikeViewSetMixin, viewsets.ModelViewSet):
    # TagLikeViewSetMixin : recherche par mots-clés (?q=) et dédoublonnage insensible à la
    # casse à la création — même mécanisme que CompetenceViewSet (voir TagLikeViewSetMixin),
    # utilisé par l'admin Besoins (app-tag-search-input) pour créer/rattacher un nouveau
    # thème sans dupliquer une entrée déjà proche sous une casse différente. Contrairement à
    # CompetenceViewSet, reste authentifié uniquement (pas d'AllowAny) : Besoin n'est consommé
    # que côté formulaire de déclaration de crise, déjà réservé aux acteurs institutionnels,
    # jamais depuis un formulaire public anonyme.
    queryset = Besoin.objects.all()
    serializer_class = BesoinSerializer

    def get_permissions(self):
        # Une institution peut proposer un thème ; le modifier ou le supprimer (ses
        # correspondances partent avec) revient à l'administrateur (22/12/2026).
        if self.action == 'create':
            return [IsInstitutionalActor()]
        return [IsAdministrateurReelOuLecture()]

    def perform_create(self, serializer):
        besoin = serializer.save()
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Besoin",
            objet_id=besoin.id,
            commentaire=f"Création besoin : {besoin}",
        )

class CorrespondanceViewSetMixin:
    """Correspondances du référentiel (type -> besoin -> compétence / matériel), communes à PROD
    et DEMO : lecture pour tout compte connecté, modification réservée aux administrateurs
    (22/10/2026 -- jusqu'ici n'importe quel compte connecté pouvait les changer). Une
    correspondance ajoutée requalifie aussitôt les dossiers en attente qu'elle concerne (voir
    requalifier_dossiers_en_attente)."""

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [permissions.IsAuthenticated()]
        # Le rôle réel : ces correspondances sont communes aux deux zones (22/12/2026).
        return [IsAdministrateurReelOuLecture()]

    def perform_create(self, serializer):
        correspondance = serializer.save()
        audit_log(
            request=self.request, action_code="CREATION", objet_type=correspondance.__class__.__name__,
            objet_id=correspondance.id, commentaire=f"Correspondance ajoutée : {correspondance}",
        )
        requalifier_dossiers_en_attente()

    def perform_destroy(self, instance):
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type=instance.__class__.__name__,
            objet_id=instance.id, commentaire=f"Correspondance supprimée : {instance}",
        )
        instance.delete()


class BesoinCompetenceViewSet(CorrespondanceViewSetMixin, viewsets.ModelViewSet):
    queryset = BesoinCompetence.objects.select_related('besoin', 'competence').all()
    serializer_class = BesoinCompetenceSerializer

class BesoinMaterielViewSet(CorrespondanceViewSetMixin, viewsets.ModelViewSet):
    queryset = BesoinMateriel.objects.select_related('besoin', 'materiel').all()
    serializer_class = BesoinMaterielSerializer

class RequestTypeBesoinViewSet(CorrespondanceViewSetMixin, viewsets.ModelViewSet):
    queryset = RequestTypeBesoin.objects.select_related('request_type', 'besoin').all()
    serializer_class = RequestTypeBesoinSerializer

class OfferTypeBesoinViewSet(CorrespondanceViewSetMixin, viewsets.ModelViewSet):
    queryset = OfferTypeBesoin.objects.select_related('offer_type', 'besoin').all()
    serializer_class = OfferTypeBesoinSerializer

class InformationTypeBesoinViewSet(CorrespondanceViewSetMixin, viewsets.ModelViewSet):
    queryset = InformationTypeBesoin.objects.select_related('information_type', 'besoin').all()
    serializer_class = InformationTypeBesoinSerializer


_PONT_BESOIN_PAR_AXE = {
    "request": (RequestTypeBesoin, "request_type_id"),
    "offer": (OfferTypeBesoin, "offer_type_id"),
    "information": (InformationTypeBesoin, "information_type_id"),
}

# Catalogue complet par axe, servi en repli quand le filtrage par thèmes ne laisse rien (voir
# TypesALecouteView) : InformationType n'a pas de drapeau `actif`, les deux autres si.
_CATALOGUE_TYPE_PAR_AXE = {
    "request": RequestType,
    "offer": OfferType,
    "information": InformationType,
}


class TypesALecouteView(generics.GenericAPIView):
    """Filtre le sélecteur de type des formulaires publics (Request/Offer/Information) aux
    seuls thèmes qu'au moins une institution a déclarés "à l'écoute" pour la crise choisie --
    voir besoins_ecoute.besoins_a_lecoute. AllowAny : consultée AVANT tout dépôt, par un visiteur
    qui n'a pas forcément de compte (même logique que HabitationViewSet en lecture, ou
    RattachementHabitationViewSet.create). `commune_code` restreint en plus à la zone de la
    crise pour "request"/"information" (un demandeur ou un signalement sont naturellement dans
    ou près de la zone) -- PAS pour "offer" (un offreur peut être n'importe où, voir plus bas)."""

    permission_classes = [AllowAny]

    def get(self, request):
        from .besoins_ecoute import besoins_a_lecoute

        crise_id = request.query_params.get('crise')
        commune_code = request.query_params.get('commune_code')
        axe = request.query_params.get('axe')

        if axe not in _PONT_BESOIN_PAR_AXE:
            return Response({"error": "axe doit être request, offer ou information."}, status=status.HTTP_400_BAD_REQUEST)
        # commune_code non requis pour "offer" -- voir besoins_a_lecoute, pas de restriction
        # géographique pour une proposition d'aide.
        if not crise_id or (axe != 'offer' and not commune_code):
            return Response({"error": "crise est obligatoire (commune_code aussi, sauf pour axe=offer)."}, status=status.HTTP_400_BAD_REQUEST)

        crise = Crisis.objects.filter(pk=crise_id).first()
        if crise is None:
            return Response({"error": "Crise introuvable."}, status=status.HTTP_400_BAD_REQUEST)

        # "offer" (proposer de l'aide) : pas de restriction géographique -- un offreur peut être
        # n'importe où (logement à 50km, trajet depuis une autre ville...), contrairement à un
        # demandeur/signalement, naturellement dans ou près de la zone -- décision explicite de
        # l'utilisateur (25/09), voir besoins_ecoute.besoins_a_lecoute.
        besoins = besoins_a_lecoute(crise, None if axe == 'offer' else commune_code)
        pont_model, champ_type_id = _PONT_BESOIN_PAR_AXE[axe]
        type_ids = list(
            pont_model.objects.filter(besoin__in=besoins)
            .values_list(champ_type_id, flat=True).distinct()
        )

        # Repli : aucun type à proposer, soit parce qu'aucune institution n'a déclaré de thème
        # (une implication ACTEUR créée automatiquement — déclaration de crise, point confié à
        # une équipe — n'en a aucun, la validation « au moins un thème » ne couvrant que la
        # déclaration manuelle), soit parce que les thèmes déclarés ne correspondent à aucun
        # type de ce formulaire. Jusqu'ici le visiteur se heurtait à « Aucun thème à l'écoute »
        # et ne pouvait RIEN déposer : ni demander de l'aide, ni en proposer, ni signaler un
        # danger. Mieux vaut recueillir un dépôt mal rangé que de laisser quelqu'un sans voix
        # un jour de crise — le formulaire le dit explicitement au visiteur (`repli`).
        repli = not type_ids
        if repli:
            catalogue = _CATALOGUE_TYPE_PAR_AXE[axe].objects.all()
            if axe != 'information':  # InformationType n'a pas de drapeau `actif`
                catalogue = catalogue.filter(actif=True)
            type_ids = list(catalogue.values_list('id', flat=True))

        # Classement « quoi + pour qui » (27/11/2026) : pour chaque type, les « pour qui » admis
        # ET écoutés, et les catégories d'animaux écoutées (absentes : toutes).
        beneficiaires_par_type, categories_par_type = {}, {}
        if axe != 'information':
            from .besoins_ecoute import restrictions_par_besoin
            from .classement import beneficiaires_admis

            restrictions = {} if repli else restrictions_par_besoin(crise, None if axe == 'offer' else commune_code)
            catalogue = _CATALOGUE_TYPE_PAR_AXE[axe].objects.filter(id__in=type_ids)
            if axe == 'request':
                catalogue = catalogue.select_related('parent')
            ponts = {}
            for type_id, besoin_id in pont_model.objects.filter(**{f"{champ_type_id}__in": type_ids}).values_list(champ_type_id, 'besoin_id'):
                ponts.setdefault(type_id, []).append(besoin_id)
            for t in catalogue:
                admis = beneficiaires_admis(t, 'demande' if axe == 'request' else 'offre')
                if not admis:
                    continue
                ecoutes, cats = set(), set()
                for besoin_id in ponts.get(t.id, []):
                    if repli or besoin_id not in restrictions:
                        continue
                    b, c = restrictions[besoin_id]
                    ecoutes = None if (b is None or ecoutes is None) else ecoutes | b
                    cats = None if (c is None or cats is None) else cats | c
                if repli or not ponts.get(t.id):
                    ecoutes, cats = None, None
                beneficiaires_par_type[str(t.id)] = [x for x in admis if ecoutes is None or x in ecoutes] or admis
                if cats is not None and cats:
                    categories_par_type[str(t.id)] = sorted(cats)

        return Response({
            "besoins": BesoinSerializer(besoins, many=True).data,
            "type_ids": [str(i) for i in type_ids],
            "repli": repli,
            "beneficiaires_par_type": beneficiaires_par_type,
            "categories_animaux_par_type": categories_par_type,
        })


class CompetenceViewSet(CatalogueCommunMixin, TagLikeViewSetMixin, viewsets.ModelViewSet):
    # AllowAny, comme InformationTypeViewSet : recherchée/créée depuis des formulaires publics
    # (propose-help-form) où le visiteur n'a pas forcément de compte — sans ça, le widget de
    # recherche de compétences échoue silencieusement (401 avalé par le catchError du
    # composant), symptôme remonté par un bêta-testeur ("le champ compétence ne fonctionne
    # pas").
    queryset = Competence.objects.all()
    serializer_class = CompetenceSerializer

    def get_permissions(self):
        # AllowAny restreint à list/retrieve/create (voir commentaire de classe) : update/
        # destroy doivent rester réservés aux comptes authentifiés, contrairement à avant où
        # permission_classes=[AllowAny] s'appliquait à toute la classe et permettait à
        # n'importe qui, sans compte, de modifier/supprimer une compétence.
        if self.action in ('list', 'retrieve', 'create'):
            return [AllowAny()]
        # Référentiel commun à toute la plateforme et aux deux zones : jusqu'au 22/12/2026 tout
        # compte connecté pouvait le modifier (vider les formulaires publics, par exemple).
        return [IsAdministrateurReelOuLecture()]

    def get_search_queryset(self, queryset, query):
        # Élargit la recherche par mots-clés aux compétences reliées à un Besoin dont le nom
        # matche (ex: chercher "animaux" doit aussi remonter une compétence rattachée à un
        # besoin "Sauvetage animalier", même si "animaux" n'apparaît pas dans son propre nom).
        base = super().get_search_queryset(queryset, query)
        tokens = [t for t in query.strip().split() if t]
        via_besoin = queryset   # déjà limité à ce que l'appelant peut voir
        for token in tokens:
            via_besoin = via_besoin.filter(besoins__besoin__nom__icontains=token)
        return (base | via_besoin).distinct()

    def perform_create(self, serializer):
        competence = serializer.save(**origine_catalogue(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Competence",
            objet_id=competence.id,
            commentaire=f"Création thème/compétence : {competence.nom}",
        )

    def perform_destroy(self, instance):
        # BesoinCompetence.competence et Dossier.competence sont en PROTECT : supprimer une
        # compétence encore utilisée lève ProtectedError (500 non géré) au lieu d'un message
        # exploitable.
        nb = instance.besoins.count() + instance.dossiers.count()
        if nb:
            raise ValidationError(
                f"Impossible de supprimer la compétence « {instance.nom} » : "
                f"{nb} élément(s) (besoins/dossiers) l'utilisent encore."
            )
        instance.delete()

class AffectationCompetenceViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    queryset = AffectationCompetence.objects.select_related('crise', 'competence', 'equipe')
    serializer_class = AffectationCompetenceSerializer

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def _exiger_droit(self, equipe, crise):
        """Son équipe, ou une crise que sa collectivité pilote (22/12/2026)."""
        from . import role_crise
        if (administre(self.request, crise or equipe) and (equipe is None or administre(self.request, equipe))) \
                or (equipe is not None and _appartient_a_equipe(self.request, equipe)) \
                or (crise is not None and role_crise.est_gestionnaire(self.request, crise)):
            return
        raise PermissionDenied("Cette équipe et cette crise relèvent d'autres structures.")

    def perform_create(self, serializer):
        self._exiger_droit(serializer.validated_data.get('equipe'), serializer.validated_data.get('crise'))
        # Idempotent (24/10/2026) : le wizard de démarrage de crise crée une affectation par
        # compétence cochée, et peut être rejoué (retour en arrière, double clic, reprise d'une
        # crise déjà démarrée). Sans ce get_or_create, chaque passage empilait des doublons —
        # rien ne l'interdit en base, et la page Affectations devenait illisible. Une affectation
        # existante mais désactivée est réactivée : c'est l'intention de l'appelant.
        donnees = serializer.validated_data
        existante = AffectationCompetence.objects.filter(
            crise=donnees.get('crise'), competence=donnees.get('competence'), equipe=donnees.get('equipe'),
        ).first()
        if existante is not None:
            if not existante.active:
                existante.active = True
                existante.save(update_fields=['active'])
            serializer.instance = existante
            resuggerer_dossiers(existante.crise_id, existante.competence_id)
            return

        affectation = serializer.save(environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="AFFECTATION",
            objet_type="AffectationCompetence",
            objet_id=affectation.id,
            commentaire=(
                f"Équipe {affectation.equipe.name} affectée à la compétence "
                f"{affectation.competence.nom} sur la crise {affectation.crise.name}"
            ),
        )
        resuggerer_dossiers(affectation.crise_id, affectation.competence_id)

    def perform_update(self, serializer):
        ancienne = AffectationCompetence.objects.get(pk=serializer.instance.pk)
        self._exiger_droit(ancienne.equipe, ancienne.crise)
        self._exiger_droit(serializer.validated_data.get('equipe', ancienne.equipe),
                           serializer.validated_data.get('crise', ancienne.crise))
        affectation = serializer.save()
        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="AffectationCompetence",
            objet_id=affectation.id,
            commentaire=f"Modification affectation compétence : {affectation}",
        )
        # Suggestions des dossiers en attente à jour, y compris pour l'ancienne compétence/crise.
        resuggerer_dossiers(affectation.crise_id, affectation.competence_id)
        if (ancienne.crise_id, ancienne.competence_id) != (affectation.crise_id, affectation.competence_id):
            resuggerer_dossiers(ancienne.crise_id, ancienne.competence_id)

    def perform_destroy(self, instance):
        self._exiger_droit(instance.equipe, instance.crise)
        crise_id, competence_id = instance.crise_id, instance.competence_id
        audit_log(
            request=self.request,
            action_code="SUPPRESSION",
            objet_type="AffectationCompetence",
            objet_id=instance.id,
            commentaire=f"Suppression affectation compétence : {instance}",
        )
        instance.delete()
        resuggerer_dossiers(crise_id, competence_id)

# --- VIEWSETS SIMPLES POUR LES TYPES ---
class RequestTypeViewSet(viewsets.ModelViewSet):
    # AllowAny : le formulaire public "demander de l'aide" (request-help-form) n'a pas de
    # garde d'authentification — sans ça, un visiteur anonyme recevait un 401 en listant les
    # types, d'où le menu "Choisissez votre besoin" vide (même bug que déjà corrigé sur
    # InformationTypeViewSet pour le signalement, et déjà bon sur OfferTypeViewSet).
    queryset = RequestType.objects.all()
    serializer_class = RequestTypeSerializer

    def get_permissions(self):
        # AllowAny restreint à list/retrieve (voir commentaire de classe) : create/update/
        # destroy doivent rester réservés aux comptes authentifiés, contrairement à avant où
        # permission_classes=[AllowAny] s'appliquait à toute la classe et permettait à
        # n'importe qui, sans compte, de créer/modifier/supprimer un type de demande.
        if self.action in ('list', 'retrieve'):
            return [AllowAny()]
        # Référentiel commun à toute la plateforme et aux deux zones : jusqu'au 22/12/2026 tout
        # compte connecté pouvait le modifier (vider les formulaires publics, par exemple).
        return [IsAdministrateurReelOuLecture()]

    def get_queryset(self):
        # « Maison inondée » en tête, « Autre » à la fin : le formulaire public et l'application
        # montrent la liste dans cet ordre.
        rang = Case(When(code="INOND", then=0), When(code="AUTRE", then=2), default=1, output_field=IntegerField())
        return RequestType.objects.filter(actif=True).order_by(rang, "type")

    def perform_destroy(self, instance):
        # Request.request_type est en PROTECT : supprimer un type encore utilisé lève
        # ProtectedError (500 non géré) au lieu d'un message exploitable.
        nb = instance.requests.count()
        if nb:
            raise ValidationError(
                f"Impossible de supprimer le type « {instance.type} » : "
                f"{nb} demande(s) l'utilisent encore. Désactivez-le plutôt (champ « actif »)."
            )
        instance.delete()

class OfferTypeViewSet(viewsets.ModelViewSet):
    queryset = OfferType.objects.all()
    serializer_class = OfferTypeSerializer

    def get_permissions(self):
        # AllowAny restreint à list/retrieve, même correctif que RequestTypeViewSet ci-dessus.
        if self.action in ('list', 'retrieve'):
            return [AllowAny()]
        # Référentiel commun à toute la plateforme et aux deux zones : jusqu'au 22/12/2026 tout
        # compte connecté pouvait le modifier (vider les formulaires publics, par exemple).
        return [IsAdministrateurReelOuLecture()]

    def get_queryset(self):
        return OfferType.objects.filter(actif=True)

    def perform_destroy(self, instance):
        # Offer.offer_type est en PROTECT : même garde que RequestTypeViewSet ci-dessus.
        nb = instance.offers.count()
        if nb:
            raise ValidationError(
                f"Impossible de supprimer le type « {instance.type} » : "
                f"{nb} offre(s) l'utilisent encore. Désactivez-le plutôt (champ « actif »)."
            )
        instance.delete()

class InformationTypeViewSet(TagLikeViewSetMixin, viewsets.ModelViewSet):
    # AllowAny : la page de signalement (other-declaration-form) est accessible sans compte,
    # au même titre que les autres formulaires publics (demande/offre/crise) — un passant qui
    # signale un arbre sur la chaussée ne doit pas avoir à se connecter, y compris pour lister
    # les types existants ou en proposer un nouveau.
    queryset = InformationType.objects.all()
    serializer_class = InformationTypeSerializer
    tag_field = "type"

    def get_permissions(self):
        # AllowAny restreint à list/retrieve/create (voir commentaire de classe) : update/
        # destroy doivent rester réservés aux comptes authentifiés, contrairement à avant où
        # permission_classes=[AllowAny] s'appliquait à toute la classe et permettait à
        # n'importe qui, sans compte, de modifier/supprimer un type de signalement.
        if self.action in ('list', 'retrieve', 'create'):
            return [AllowAny()]
        # Référentiel commun à toute la plateforme et aux deux zones : jusqu'au 22/12/2026 tout
        # compte connecté pouvait le modifier (vider les formulaires publics, par exemple).
        return [IsAdministrateurReelOuLecture()]

    def perform_create(self, serializer):
        information_type = serializer.save()
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="InformationType",
            objet_id=information_type.id,
            commentaire=f"Création type de signalement : {information_type.type}",
        )

    def perform_destroy(self, instance):
        # Information.information_type est en PROTECT : même garde que RequestType/OfferType.
        nb = instance.informations.count()
        if nb:
            raise ValidationError(
                f"Impossible de supprimer le type « {instance.type} » : "
                f"{nb} signalement(s) l'utilisent encore."
            )
        instance.delete()
