"""Mobilisation d'une association sur une crise : les vues (15/12/2026).

Les transitions sont dans core/mobilisations.py. Ici : qui appelle, et la traduction des
refus. Deux publics :

- **le bureau de l'association** (`recrutement_association.peut_instruire`, et non un type de
  compte : un membre du bureau a souvent un compte simple) — appel, composition, proposition,
  validation, retour ;
- **la collectivité qui l'a acceptée chez elle** (`mobilisations.regule`) — le pool : envoyer
  une équipe (mission, point), la rattacher à une des siennes, affecter le matériel mis à
  disposition.
"""
import datetime

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import mobilisations
from .mobilisations import RefusMobilisation
from .une_seule_fois import une_seule_fois
from .models import (
    ArticleStock, ContactInstitution, Crisis, DepotStock, Institution, MaterielMobilise,
    Mobilisation, PointOperationnel, StatutMobilisation, Team, User, Vehicule, VehiculeMobilise,
)
from .permissions import get_active_environment


class MobilisationSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source="institution.nom", read_only=True)
    crise_nom = serializers.CharField(source="crise.name", read_only=True)
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)
    equipes = serializers.SerializerMethodField()
    materiel = serializers.SerializerMethodField()
    vehicules = serializers.SerializerMethodField()
    appareils = serializers.SerializerMethodField()
    campagne_bilan = serializers.SerializerMethodField()
    reponses_communes = serializers.SerializerMethodField()
    implication_statut = serializers.CharField(source="implication.statut", read_only=True, default=None)
    point_rendez_vous_nom = serializers.CharField(source="point_rendez_vous.nom", read_only=True, default=None)

    class Meta:
        model = Mobilisation
        fields = [
            "id", "institution", "institution_nom", "crise", "crise_nom", "statut", "statut_libelle",
            "campagne", "campagne_bilan", "implication", "implication_statut", "reponses_communes",
            "equipes", "materiel", "vehicules", "appareils", "point_rendez_vous", "point_rendez_vous_nom", "lieu_rendez_vous",
            "validee_le", "demobilisee_le", "date_creation", "hors_perimetre", "motif_hors_perimetre",
        ]
        read_only_fields = fields

    def get_appareils(self, obj):
        return mobilisations.appareils(obj)

    def get_equipes(self, obj):
        return [{
            "id": str(e.id), "nom": e.name, "nature": e.nature_mission or "TERRAIN",
            "chef": str(e.leader_id) if e.leader_id else None,
            "chef_nom": (f"{e.leader.first_name} {e.leader.last_name}".strip() if e.leader_id else None),
            "membres": [{"id": str(u.id), "nom": f"{u.first_name} {u.last_name}".strip() or u.username}
                        for u in e.members.all()],
        } for e in obj.equipes.select_related("leader").prefetch_related("members")]

    def get_materiel(self, obj):
        return [{
            "id": str(l.id), "article": str(l.article_id), "designation": l.article.designation,
            "quantite": float(l.quantite), "unite": l.article.unite, "depot": l.depot.nom,
            "equipe": str(l.equipe_id) if l.equipe_id else None,
            "equipe_nom": l.equipe.name if l.equipe_id else None,
            "sorti_le": l.sorti_le, "rendu_le": l.rendu_le,
        } for l in obj.materiel.select_related("article", "depot", "equipe")]

    def get_vehicules(self, obj):
        return mobilisations.vehicules(obj)

    def get_campagne_bilan(self, obj):
        if obj.campagne_id is None:
            return None
        p = mobilisations.presents(obj)
        return {"disponibles": len(p["disponibles"]), "indisponibles": len(p["indisponibles"]),
                "sans_reponse": len(p["sans_reponse"])}

    def get_reponses_communes(self, obj):
        if obj.implication_id is None:
            return {"acceptees": [], "refusees": []}
        from .accords_communes import lisible
        implication = obj.implication
        from .zone_scoping import _nommer
        refusees = [c["nom"] for c in _nommer(set(implication.communes_refusees or []))]
        return {"acceptees": lisible(implication), "refusees": refusees}


def _date(valeur, champ):
    try:
        return datetime.date.fromisoformat(str(valeur))
    except (TypeError, ValueError):
        raise ValidationError({champ: "Date attendue (AAAA-MM-JJ)."})


def _objet(modele, pk, message, **filtres):
    try:
        obj = modele.objects.filter(pk=pk, **filtres).first() if pk else None
    except (TypeError, ValueError, DjangoValidationError):
        obj = None      # identifiant mal formé : même refus qu'un identifiant inconnu
    if obj is None:
        raise ValidationError({"error": message})
    return obj


class MobilisationViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = MobilisationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = Mobilisation.objects.filter(environment=get_active_environment(self.request)) \
            .select_related("institution", "crise", "implication", "point_rendez_vous")
        user = self.request.user
        if user.type == "ADMIN":
            return qs
        bureaux = ContactInstitution.objects.filter(utilisateur=user, actif=True, membre_bureau=True) \
            .values_list("institution_id", flat=True)
        # Côté collectivité : les mobilisations engagées sur les crises qu'elle pilote ; le
        # contrôle fin (ses communes) est fait action par action (`mobilisations.regule`).
        # Publique et hors renfort, qu'elle se soit déclarée « impliquée » ou « acteur » : même
        # règle que role_crise, le formulaire de déclaration d'une crise pose « acteur ».
        from .models import ImplicationInstitution
        from .role_crise import _publique, institutions_de
        pilotees = [i.crise_id for i in ImplicationInstitution.objects.filter(
            institution_id__in=institutions_de(self.request), statut="VALIDEE", actif=True, renfort=False,
        ).select_related("institution__type") if _publique(i.institution)]
        qs = qs.filter(Q(institution_id__in=bureaux)
                       | Q(crise__in=pilotees, statut__in=[StatutMobilisation.ENGAGEE, StatutMobilisation.ACCEPTEE]))
        crise = self.request.query_params.get("crise")
        if crise:
            qs = qs.filter(crise_id=crise)
        return qs.distinct()

    # ── Côté association ─────────────────────────────────────────────────────────────────

    def _bureau(self, mobilisation):
        if not mobilisations.est_bureau(self.request.user, mobilisation.institution):
            raise PermissionDenied("Seul le bureau de l'association conduit sa mobilisation.")

    def _rendu(self, mobilisation, code=status.HTTP_200_OK, **extra):
        mobilisation.refresh_from_db()
        return Response({**self.get_serializer(mobilisation).data, **extra}, status=code)

    def create(self, request):
        institution = _objet(Institution, request.data.get("institution"), "Association inconnue.")
        if not mobilisations.est_bureau(request.user, institution):
            raise PermissionDenied("Seul le bureau de l'association peut la mobiliser.")
        crise = _objet(Crisis, request.data.get("crise"), "Crise inconnue.",
                       environment=get_active_environment(request))
        try:
            mobilisation, creee = mobilisations.creer(request, institution, crise,
                                                      request.data.get("motif_hors_perimetre") or "")
        except mobilisations.HorsPerimetre as refus:
            return Response({"error": str(refus), "hors_perimetre": True}, status=status.HTTP_400_BAD_REQUEST)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation, status.HTTP_201_CREATED if creee else status.HTTP_200_OK)

    @action(detail=True, methods=["post"])
    def appel(self, request, pk=None):
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        aujourd_hui = datetime.date.today()
        debut = _date(request.data.get("periode_debut") or aujourd_hui.isoformat(), "periode_debut")
        fin = _date(request.data.get("periode_fin") or (debut + datetime.timedelta(days=3)).isoformat(), "periode_fin")
        try:
            bilan = mobilisations.lancer_appel(
                request, mobilisation, texte=request.data.get("texte") or "",
                periode_debut=debut, periode_fin=fin, creneaux=request.data.get("creneaux") or [],
                echelon=request.data.get("echelon") or None,
                territoire_code=request.data.get("territoire_code") or "",
                rayon_km=request.data.get("rayon_km") or None,
                canaux=request.data.get("canaux"),
            )
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as erreur:  # noqa: BLE001 -- critère de ciblage inapplicable
            from .ciblage_benevoles import CritereInapplicable
            if isinstance(erreur, CritereInapplicable):
                return Response({"error": str(erreur)}, status=status.HTTP_400_BAD_REQUEST)
            raise
        return self._rendu(mobilisation, bilan=bilan)

    @action(detail=True, methods=["get"])
    def presents(self, request, pk=None):
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        return Response(mobilisations.presents(mobilisation))

    @action(detail=True, methods=["post"])
    def equipe(self, request, pk=None):
        """Une équipe (déjà composée, par exemple par `teams/creer-avec-membres`) rejoint la
        mobilisation, avec son chef."""
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        equipe = _objet(Team, request.data.get("equipe"), "Équipe inconnue.")
        chef = None
        if request.data.get("chef"):
            chef = _objet(User, request.data.get("chef"), "Chef d'équipe inconnu.")
            if not ContactInstitution.objects.filter(utilisateur=chef, institution=mobilisation.institution,
                                                     actif=True).exists():
                return Response({"error": "Le chef d'équipe doit être membre de l'association."},
                                status=status.HTTP_400_BAD_REQUEST)
        try:
            ajoutee = mobilisations.ajouter_equipe(mobilisation, equipe, chef)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation, avertissement=mobilisations.avertir_indisponibles(
            mobilisation, {str(pk) for pk in ajoutee.members.values_list("pk", flat=True)}))

    @action(detail=True, methods=["post"])
    def composer(self, request, pk=None):
        """Une équipe de mission (16/12/2026) : `{nom, membres[], chef?, depuis?}`. Elle ne
        touche pas aux équipes permanentes ; `depuis` est celle dont le bureau est parti."""
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        ids = request.data.get("membres") or []
        if not isinstance(ids, list):
            return Response({"error": "Liste de membres illisible."}, status=status.HTTP_400_BAD_REQUEST)
        membres = list(User.objects.filter(pk__in=ids))
        chef = _objet(User, request.data.get("chef"), "Chef d'équipe inconnu.") if request.data.get("chef") else None
        depuis = None
        if request.data.get("depuis"):
            depuis = _objet(Team, request.data.get("depuis"), "Équipe inconnue.")
            if mobilisation.institution_id not in (depuis.institution_id, depuis.institution_delegataire_id):
                return Response({"error": "Partez d'une équipe de l'association."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            mobilisations.composer_equipe(mobilisation, nom=request.data.get("nom") or "", membres=membres,
                                          chef=chef, depuis=depuis, nature=request.data.get("nature") or "TERRAIN")
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        choisis = {str(u.pk) for u in membres} | ({str(chef.pk)} if chef else set())
        return self._rendu(mobilisation, avertissement=mobilisations.avertir_indisponibles(mobilisation, choisis))

    @action(detail=True, methods=["post"], url_path="deplacer-membre")
    def deplacer_membre(self, request, pk=None):
        """`{membre, vers}` : la personne passe dans l'équipe `vers` (le PC, une autre équipe)."""
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        membre = _objet(User, request.data.get("membre"), "Personne inconnue.")
        vers = _objet(Team, request.data.get("vers"), "Équipe inconnue.")
        try:
            mobilisations.deplacer_membre(mobilisation, membre, vers)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation)

    @action(detail=True, methods=["post"], url_path="retirer-equipe")
    def retirer_equipe(self, request, pk=None):
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        equipe = _objet(Team, request.data.get("equipe"), "Équipe inconnue.")
        try:
            mobilisations.retirer_equipe(mobilisation, equipe)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation)

    @action(detail=True, methods=["get"])
    def stock(self, request, pk=None):
        """Ce que l'association peut emporter : par article et par dépôt, le libre (stock moins
        réservé). Servi ici plutôt que par /stocks/ : celui-ci exige un compte institutionnel, et
        un membre du bureau a souvent un compte simple."""
        from . import stocks
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        lignes = []
        depots = list(DepotStock.objects.filter(institution=mobilisation.institution).order_by("nom"))
        for article in ArticleStock.objects.filter(institution=mobilisation.institution).order_by("designation"):
            for depot in depots:
                libre = stocks.quantite_en_stock(article, depot) - stocks.quantite_reservee(article, depot)
                if libre > 0:
                    lignes.append({"article": str(article.id), "designation": article.designation,
                                   "unite": article.unite, "depot": str(depot.id), "depot_nom": depot.nom,
                                   "libre": float(libre)})
        return Response(lignes)

    @action(detail=True, methods=["post"])
    def materiel(self, request, pk=None):
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        article = _objet(ArticleStock, request.data.get("article"), "Article inconnu.")
        depot = _objet(DepotStock, request.data.get("depot"), "Dépôt inconnu.")
        equipe = None
        if request.data.get("equipe"):
            equipe = _objet(Team, request.data.get("equipe"), "Équipe inconnue.")
        try:
            mobilisations.ajouter_materiel(mobilisation, article=article, depot=depot,
                                           quantite=request.data.get("quantite") or 0, equipe=equipe,
                                           auteur=request.user)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation)

    @action(detail=True, methods=["post"], url_path="retirer-materiel")
    def retirer_materiel(self, request, pk=None):
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        ligne = _objet(MaterielMobilise, request.data.get("ligne"), "Ligne inconnue.", mobilisation=mobilisation)
        try:
            mobilisations.retirer_materiel(ligne)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation)

    @action(detail=True, methods=["get"], url_path="parc")
    def parc(self, request, pk=None):
        """Les véhicules de l'association, et s'ils sont libres maintenant."""
        from django.utils import timezone
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        maintenant = timezone.now()
        pris = set(VehiculeMobilise.objects.filter(rendu_le__isnull=True).exclude(
            mobilisation__statut__in=[StatutMobilisation.ANNULEE, StatutMobilisation.DEMOBILISEE],
        ).values_list("vehicule_id", flat=True))
        lignes = []
        for v in Vehicule.objects.filter(institution=mobilisation.institution, actif=True,
                                         environment=mobilisation.environment).select_related("modele"):
            indispo = v.indisponibilites.filter(debut__lte=maintenant).filter(
                Q(fin__isnull=True) | Q(fin__gt=maintenant)).first()
            lignes.append({"id": str(v.id), "indicatif": v.indicatif, "modele": v.modele.nom, "genre": v.modele.genre,
                           "prevu": v.id in pris,
                           "indisponible": indispo.get_motif_display() if indispo else None})
        return Response(lignes)

    @action(detail=True, methods=["get"], url_path="appareils-disponibles")
    def appareils_disponibles(self, request, pk=None):
        """Les appareils suivis à l'unité (radios, DSA, bouteilles), et s'ils sont libres."""
        from .models import AppareilStock
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        pris = mobilisations.appareils_pris()
        return Response([{"id": str(a.id), "designation": a.designation, "numero": a.numero,
                          "depot": a.depot.nom if a.depot_id else "", "etat": a.etat, "etat_libelle": a.get_etat_display(),
                          "pris": a.id in pris}
                         for a in AppareilStock.objects.filter(institution=mobilisation.institution,
                                                               environment=mobilisation.environment)
                         .exclude(etat="REFORME").select_related("depot").order_by("designation", "numero")])

    @action(detail=True, methods=["post"], url_path="appareil")
    def appareil(self, request, pk=None):
        from .models import AppareilStock
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        appareil = _objet(AppareilStock, request.data.get("appareil"), "Appareil inconnu.")
        equipe = _objet(Team, request.data.get("equipe"), "Équipe inconnue.") if request.data.get("equipe") else None
        try:
            mobilisations.ajouter_appareil(mobilisation, appareil, equipe)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation)

    @action(detail=True, methods=["post"], url_path="retirer-appareil")
    def retirer_appareil(self, request, pk=None):
        from .models import AppareilMobilise
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        ligne = _objet(AppareilMobilise, request.data.get("ligne"), "Ligne inconnue.", mobilisation=mobilisation)
        try:
            mobilisations.retirer_appareil(ligne)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation)

    @action(detail=True, methods=["post"], url_path="pointer-appareil")
    def pointer_appareil(self, request, pk=None):
        """Au retour : `{ligne, retour: RENDU | HS | MANQUANT}`."""
        from .models import AppareilMobilise
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        ligne = _objet(AppareilMobilise, request.data.get("ligne"), "Ligne inconnue.", mobilisation=mobilisation)
        try:
            mobilisations.pointer_appareil(ligne, request.data.get("retour"), par=request.user)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation)

    @action(detail=True, methods=["post"], url_path="vehicule")
    def vehicule(self, request, pk=None):
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        vehicule = _objet(Vehicule, request.data.get("vehicule"), "Véhicule inconnu.")
        equipe = _objet(Team, request.data.get("equipe"), "Choisissez l'équipe qui part avec le véhicule.")
        try:
            _, manque = mobilisations.ajouter_vehicule(mobilisation, vehicule, equipe)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation, equipage_manquant=manque)

    @action(detail=True, methods=["post"], url_path="retirer-vehicule")
    def retirer_vehicule(self, request, pk=None):
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        ligne = _objet(VehiculeMobilise, request.data.get("ligne"), "Ligne inconnue.", mobilisation=mobilisation)
        try:
            mobilisations.retirer_vehicule(ligne)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation)

    @action(detail=True, methods=["post"])
    def proposer(self, request, pk=None):
        """Se proposer sur la crise avec les équipes et le matériel composés."""
        from .views import proposer_aide_pour

        mobilisation = self.get_object()
        self._bureau(mobilisation)
        with transaction.atomic():
            # Relu sous verrou : un double appui ne dépose qu'une proposition.
            mobilisations._verrouiller(mobilisation)
            if mobilisation.statut != StatutMobilisation.PREPARATION:
                return Response({"error": "L'aide est déjà proposée."}, status=status.HTTP_409_CONFLICT)
            if not mobilisation.equipes.exists():
                return Response({"error": "Composez au moins une équipe avant de vous proposer."},
                                status=status.HTTP_400_BAD_REQUEST)
            donnees = {
                "themes": request.data.get("themes") or [],
                "aides": request.data.get("aides") or [],
                "message": request.data.get("message") or "",
                "equipes": [str(pk) for pk in mobilisation.equipes.values_list("pk", flat=True)],
                "materiel": mobilisations.resume_materiel(mobilisation),
            }
            if not donnees["themes"]:
                return Response({"error": "Dites sur quels besoins vous intervenez : c'est ce qui vous oriente les demandes."},
                                status=status.HTTP_400_BAD_REQUEST)
            reponse = proposer_aide_pour(
                request, mobilisation.crise, mobilisation.institution, donnees,
                apres=lambda implication: mobilisations.rattacher_proposition(mobilisation, implication),
            )
            if reponse.status_code >= 400:
                return reponse
        return self._rendu(mobilisation)

    @action(detail=True, methods=["post"])
    @une_seule_fois(60)
    def valider(self, request, pk=None):
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        point = None
        if request.data.get("point"):
            point = _objet(PointOperationnel, request.data.get("point"), "Point inconnu.")
        try:
            bilan = mobilisations.valider(request, mobilisation, point=point, lieu=request.data.get("lieu") or "")
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation, bilan=bilan)

    @action(detail=True, methods=["post"])
    def demobiliser(self, request, pk=None):
        mobilisation = self.get_object()
        if not (mobilisations.est_bureau(request.user, mobilisation.institution)
                or mobilisations.regule(request, mobilisation)):
            raise PermissionDenied("Seuls le bureau de l'association ou la collectivité qui l'a acceptée la démobilisent.")
        equipe = None
        if request.data.get("equipe"):
            equipe = _objet(Team, request.data.get("equipe"), "Équipe inconnue.")
        try:
            mobilisations.demobiliser(request, mobilisation, equipe)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation)

    @action(detail=True, methods=["post"])
    def annuler(self, request, pk=None):
        mobilisation = self.get_object()
        self._bureau(mobilisation)
        try:
            mobilisations.annuler(mobilisation)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return self._rendu(mobilisation)

    # ── Côté collectivité : le pool ───────────────────────────────────────────────────────

    def _regule(self, mobilisation):
        if not mobilisations.regule(self.request, mobilisation):
            raise PermissionDenied("Seule la collectivité qui a accepté l'association dispose de ses moyens.")

    def _equipe_de(self, mobilisation):
        equipe = _objet(Team, self.request.data.get("equipe"), "Équipe inconnue.")
        if not mobilisation.equipes.filter(pk=equipe.pk).exists():
            raise ValidationError({"error": "Cette équipe ne fait pas partie de la mobilisation."})
        if mobilisation.statut != StatutMobilisation.ENGAGEE:
            raise ValidationError({"error": "Seule une mobilisation engagée est dans vos moyens."})
        return equipe

    @action(detail=True, methods=["post"])
    def rattacher(self, request, pk=None):
        """L'équipe rejoint en renfort une équipe de la collectivité ; son chef reste."""
        from .role_crise import institutions_de
        mobilisation = self.get_object()
        self._regule(mobilisation)
        equipe = self._equipe_de(mobilisation)
        accueil = _objet(Team, request.data.get("accueil"), "Équipe d'accueil inconnue.")
        if accueil.institution_id not in institutions_de(request) and request.user.type != "ADMIN":
            return Response({"error": "Rattachez-la à une équipe de votre collectivité."},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            mobilisations.rattacher(mobilisation, equipe, accueil)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        _prevenir_equipe(request, equipe, f"Votre équipe renforce « {accueil.name} »",
                         f"Sur la crise « {mobilisation.crise.name} », votre équipe rejoint « {accueil.name} ». "
                         f"Votre chef d'équipe reste le vôtre.", crise=mobilisation.crise)
        return Response({"ok": True})

    @action(detail=True, methods=["post"])
    def detacher(self, request, pk=None):
        mobilisation = self.get_object()
        self._regule(mobilisation)
        equipe = self._equipe_de(mobilisation)
        try:
            mobilisations.detacher(mobilisation, equipe)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"ok": True})

    @action(detail=True, methods=["post"])
    def mission(self, request, pk=None):
        """Envoyer une équipe : sa mission, et le point où elle se rend."""
        from .views import _definir_mission, _notifier_membres_equipe
        mobilisation = self.get_object()
        self._regule(mobilisation)
        equipe = self._equipe_de(mobilisation)
        titre = (request.data.get("titre") or "").strip()
        point = None
        if request.data.get("point"):
            point = _objet(PointOperationnel, request.data.get("point"), "Point inconnu.",
                           crise=mobilisation.crise)
        if not titre and point is None:
            return Response({"error": "Donnez une mission ou un point."}, status=status.HTTP_400_BAD_REQUEST)
        if titre:
            _definir_mission(request, equipe, titre, mobilisation.crise)
        if point is not None:
            if point.equipe_id and point.equipe_id != equipe.id:
                return Response({"error": "Ce point est déjà tenu par une autre équipe."},
                                status=status.HTTP_400_BAD_REQUEST)
            point.equipe = equipe
            point.save(update_fields=["equipe"])
            _notifier_membres_equipe(request, equipe, "Point rattaché à votre équipe",
                                     f"Rendez-vous au point « {point.nom} ».", lien="/terrain/missions",
                                     crise=mobilisation.crise)
        return Response({"ok": True})

    @action(detail=True, methods=["post"], url_path="affecter-materiel")
    def affecter_materiel(self, request, pk=None):
        mobilisation = self.get_object()
        self._regule(mobilisation)
        ligne = _objet(MaterielMobilise, request.data.get("ligne"), "Ligne inconnue.", mobilisation=mobilisation)
        equipe = _objet(Team, request.data.get("equipe"), "Équipe inconnue.") if request.data.get("equipe") else None
        point = _objet(PointOperationnel, request.data.get("point"), "Point inconnu.") if request.data.get("point") else None
        try:
            mobilisations.affecter_materiel(ligne, equipe=equipe, point=point)
        except RefusMobilisation as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"ok": True})

    @action(detail=False, methods=["get"])
    def pool(self, request):
        """GET /mobilisations/pool/?crise=<id> — les moyens mis à disposition de l'appelant."""
        crise = _objet(Crisis, request.query_params.get("crise"), "Crise inconnue.",
                       environment=get_active_environment(request))
        engagees = Mobilisation.objects.filter(crise=crise, statut=StatutMobilisation.ENGAGEE,
                                               environment=get_active_environment(request)) \
            .select_related("institution", "implication", "crise")
        visibles = [m for m in engagees if mobilisations.regule(request, m)]
        return Response(mobilisations.pool(visibles))


def _prevenir_equipe(request, equipe, titre, corps, crise=None):
    from .views import _notifier_membres_equipe
    _notifier_membres_equipe(request, equipe, titre, corps, lien="/terrain/missions", crise=crise)
