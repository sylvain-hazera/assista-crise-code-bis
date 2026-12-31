# Journaux, notifications, sonde et habillage.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.http import StreamingHttpResponse
from rest_framework.decorators import action
from rest_framework.views import APIView
from rest_framework import viewsets, status, mixins
from rest_framework.exceptions import MethodNotAllowed, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django.db.models import Q, F, Func, IntegerField, Count, Max
from django.db import transaction
from django.utils import timezone
from .heure_locale import fuseau_pour, libelle
import csv
import io
import json
import uuid
from .audit import audit_log
from .permissions import (
    IsInstitutionalActor,
    get_active_environment,
    get_effective_role,
    nom_affichable,
)
from .pagination import MainCourantePagination
from .main_courante import (
    TYPES_FICHES,
    appliquer_filtres,
    libelles as libelles_fiches,
    rechercher_fiches,
)
from .views_socle import EnvironmentScopedViewSetMixin, _peut_operer_equipe
from .models import (
    UserRole,
    ImplicationInstitution,
    TypeImplication,
    StatutImplication,
    Satellite,
    Notification,
    AuditLog,
    Team,
    JournalCollectivite,
)
from .branding import resolve_institution_branding, branding_for_institution
from .serializers import (
    AuditLogSerializer,
    AuditLogAdminSerializer,
    JournalCollectiviteSerializer,
    commentaire_de_main_courante,
    NotificationSerializer,
)


class _CsvSansFormule:
    """Un `csv.writer` dont aucune cellule texte ne devient une formule à l'ouverture
    (23/12/2026, core/cellules_csv.py) : adresses, commentaires, noms saisis par d'autres."""

    def __init__(self, sortie, **options):
        self._ecrivain = csv.writer(sortie, **options)

    def writerow(self, valeurs):
        from .cellules_csv import ligne_sans_formule
        return self._ecrivain.writerow(ligne_sans_formule(valeurs))

    def writerows(self, lignes):
        for valeurs in lignes:
            self.writerow(valeurs)

class SondeView(APIView):
    """GET /api/sonde/ -- vérification de fonctionnement : un automate (sonde de connectivité
    d'un satellite, supervision...) s'assure que le central répond. Public, ne renvoie rien
    d'autre que « ok » ; tracé dans la main courante sous l'action VERIFICATION et comme compte
    système (masqué par défaut), avec la source quand elle se présente par l'en-tête
    X-Sonde-Source (« satellite:<id> »). Avant le 22/10/2026 les satellites sondaient la racine
    /api/ sans s'identifier : 2 900 lignes par jour et par satellite, notées « Consultation
    (api-root) » en échec -- voir aussi AuditTraceMiddleware pour ces anciens satellites."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        source = request.META.get("HTTP_X_SONDE_SOURCE", "")
        satellite = None
        if source.startswith("satellite:"):
            try:
                satellite = Satellite.objects.select_related('institution').filter(
                    pk=uuid.UUID(source.split(":", 1)[1])).first()
            except ValueError:
                satellite = None
        audit_log(
            request=request, action_code="VERIFICATION",
            objet_type="Satellite" if satellite else "sonde",
            objet_id=satellite.id if satellite else None,
            commentaire=(
                f"Vérification de fonctionnement — satellite « {satellite.nom} » ({satellite.institution.nom})"
                if satellite else f"Vérification de fonctionnement — source {source or 'non identifiée'}"
            ),
            compte_systeme=True,
        )
        return Response({"ok": True})


class BrandingView(APIView):
    """GET /api/branding/ -- résout le branding marque blanche depuis le Host de LA requête
    (voir core/branding.py::resolve_institution_branding), public (AllowAny) : nécessaire avant
    toute authentification, c'est justement ce qui habille la page de connexion/inscription.
    Jamais de paramètre client pour le Host -- request.get_host() seul fait foi, voir le
    docstring de resolve_institution_branding."""
    permission_classes = [AllowAny]

    def get(self, request):
        institution = resolve_institution_branding(request)
        branding = branding_for_institution(institution)
        reponse = Response({
            "nom_affichage": branding.nom_affichage,
            "logo_url": request.build_absolute_uri(branding.logo_url) if branding.logo_url else None,
            "couleur_primaire": branding.couleur_primaire,
            "couleur_secondaire": branding.couleur_secondaire,
            "police_titre": branding.police_titre,
            "police_texte": branding.police_texte,
            "reserve_active": branding.reserve_active,
            "email_contact": branding.email_contact,
        })
        # Appelée à CHAQUE ouverture du site, avant tout affichage (19/11/2026, « le site
        # rame ») : le navigateur la garde 5 minutes. Une charte changée dans l'administration
        # apparaît donc au plus tard 5 minutes après. Rien de personnel : public, par nom de
        # domaine (l'adresse de la requête porte déjà le Host, le cache s'y range).
        reponse["Cache-Control"] = "public, max-age=300"
        reponse.cache_public = True     # voir NoCacheApiMiddleware : seule exception au no-store
        return reponse


class BrandingLogoView(APIView):
    """GET /api/branding/logo/ -- renvoie (302) vers le logo de la marque du Host visité.

    C'est l'image de partage du site (`og:image`, posée par frontend/nginx.conf) : ce
    qu'affichent WhatsApp, un SMS ou un réseau social à côté d'un lien. Ces services
    n'exécutent pas le JavaScript et ne peuvent donc pas appeler /api/branding/ pour y lire
    `logo_url` ; il leur faut une adresse fixe, la même pour toutes les marques. Le logo
    changé dans l'administration est ainsi suivi sans rien redéployer.

    Même résolution que BrandingView, pour la même raison : le Host seul fait foi."""
    permission_classes = [AllowAny]

    def get(self, request):
        from django.http import HttpResponseRedirect

        branding = branding_for_institution(resolve_institution_branding(request))
        # /partage.png : l'emblème Assista-Crise au format que demandent les aperçus de lien
        # (1200 x 630), servi par le site (frontend/public). Le petit /logo.png de l'en-tête
        # serait refusé ou affiché en vignette par la plupart des messageries.
        return HttpResponseRedirect(branding.logo_url or "/partage.png")

class AuditLogViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Lecture seule de la main courante. Deux modes :
    - Fiche précise (?objet_type=&objet_id=) : widget d'historique par objet, ouvert à tout
      acteur institutionnel (Team scopé à sa propre institution, tout le reste réservé à un
      admin) — comportement historique, inchangé.
    - Consultation globale (sans objet_type/objet_id) : la main courante GÉNÉRALE (toutes
      institutions confondues) n'est visible que du super-admin Django (`is_superuser`, même
      choix que pour Institution.secteur_override en PROD) ; un acteur institutionnel non
      super-admin ne voit que les actes de SA PROPRE institution (`request.user.institution`),
      jamais ceux d'une institution tierce — voir _browse_queryset_for_user. Filtrable
      (date_debut/date_fin/action/objet_type/utilisateur/succes), paginée (voir
      OptionalPageNumberPagination — ce mode peut légitimement compter des dizaines de milliers
      de lignes depuis AuditTraceMiddleware). Voir aussi l'action `export` pour un CSV, scopé de
      la même façon."""
    queryset = AuditLog.objects.all()
    serializer_class = AuditLogSerializer
    permission_classes = [IsInstitutionalActor]
    # MainCourantePagination et pas OptionalPageNumberPagination : registre à plusieurs millions
    # de lignes, où le comptage exact à chaque page coûtait plus cher que la page elle-même.
    pagination_class = MainCourantePagination

    def get_serializer_class(self):
        if self._is_browse_mode():
            return AuditLogAdminSerializer
        return AuditLogSerializer

    def _is_browse_mode(self):
        params = self.request.query_params
        return not (params.get('objet_type') and params.get('objet_id'))

    def get_queryset(self):
        if self._is_browse_mode():
            return self._browse_queryset_for_user()

        objet_type = self.request.query_params.get('objet_type')
        objet_id = self.request.query_params.get('objet_id')
        queryset = AuditLog.objects.filter(
            objet_type=objet_type, objet_id=objet_id, environment=get_active_environment(self.request),
        ).select_related('utilisateur', 'action').order_by('-date_action')

        if objet_type == 'Team':
            team = Team.objects.filter(id=objet_id).first()
            if not team or not _peut_operer_equipe(self.request, team):
                return AuditLog.objects.none()
            return queryset

        if get_effective_role(self.request) != UserRole.ADMINISTRATOR:
            return AuditLog.objects.none()
        return queryset

    def _browse_queryset_for_user(self):
        """Périmètre de la consultation globale pour l'utilisateur appelant — voir le
        docstring de la classe. Le super-admin voit tout ; un acteur institutionnel ne voit que
        les AuditLog de SA PROPRE institution (`institution`, posée par audit_log() depuis
        request.user.institution au moment de l'écriture) ; sans institution, rien."""
        if self.request.user.is_superuser:
            return self._filtered_browse_queryset()
        institution = getattr(self.request.user, 'institution', None)
        if institution is None:
            return AuditLog.objects.none()
        return self._filtered_browse_queryset().filter(institution=institution)

    def _filtered_browse_queryset(self):
        """Tous les critères de la page Main courante, cumulables, avec inclusion et exclusion
        sur chacun -- voir core/main_courante.py (règle de combinaison, index utilisés).

        Le filtre « Utilisateur » déchiffre les COMPTES (quelques dizaines de lignes), jamais la
        main courante : la version d'avant le 21/10/2026 parcourait tout le registre filtré
        pour lire l'email de chaque ligne (2,5 M de déchiffrements, requête sans fin)."""
        queryset = AuditLog.objects.filter(
            environment=get_active_environment(self.request),
        ).select_related('utilisateur', 'institution', 'action', 'crise').order_by('-date_action')
        # objets_ids peut compter des milliers d'identifiants par ligne (une liste) : jamais
        # rapatrié pour l'affichage, son nombre est calculé en base (voir list) ; les états
        # avant/après ne sont pas affichés par cette page.
        queryset = queryset.defer('objets_ids', 'ancien_etat', 'nouvel_etat')
        return appliquer_filtres(queryset, self.request.query_params)

    def list(self, request, *args, **kwargs):
        if not self._is_browse_mode():
            return super().list(request, *args, **kwargs)
        # Comme ListModelMixin.list, plus les libellés des fiches citées par la page (une
        # requête par type de fiche, pas une par ligne -- voir main_courante.libelles).
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        lignes = page if page is not None else list(queryset)
        contexte = self.get_serializer_context()
        contexte['libelles'] = libelles_fiches((l.objet_type, l.objet_id) for l in lignes)
        contexte['nb_objets'] = dict(
            AuditLog.objects.filter(pk__in=[l.pk for l in lignes])
            .annotate(nb=Func(F('objets_ids'), function='cardinality', output_field=IntegerField()))
            .values_list('pk', 'nb')
        )
        data = AuditLogAdminSerializer(lignes, many=True, context=contexte).data
        return self.get_paginated_response(data) if page is not None else Response(data)

    @action(detail=False, methods=["get"], url_path="fiches")
    def fiches(self, request):
        """GET /api/audit-logs/fiches/?q=<texte ou id>&type=<Offer>... -- retrouver une fiche
        (annonce, personne, crise...) par son libellé, ses coordonnées ou son identifiant, pour
        le critère « Objet » de la main courante. Réservé au super-admin, comme la main courante
        générale : la recherche couvre les fiches de toutes les institutions, coordonnées
        comprises -- ce serait sinon un moyen détourné de les consulter.
        Sans `q` : la liste des types de fiches proposés."""
        if not request.user.is_superuser:
            # Sans `q`, la page demande seulement « cette recherche m'est-elle ouverte ? ». Lui
            # répondre non proprement, et non par un refus : chaque ouverture de la main
            # courante par une mairie y inscrivait sinon une ligne « Échec » (vu le 18/11/2026).
            if not request.query_params.get('q'):
                return Response({'types': [], 'resultats': [], 'disponible': False})
            raise PermissionDenied("Recherche de fiches réservée au super-administrateur.")
        types = [{'type': t, 'libelle': v[0]} for t, v in TYPES_FICHES.items()]
        if not request.query_params.get('q'):
            return Response({'types': types, 'resultats': [], 'disponible': True})
        resultats = rechercher_fiches(
            request.query_params['q'], request.query_params.getlist('type') or None,
            get_active_environment(request),
        )
        return Response({'types': types, 'resultats': resultats})

    @action(detail=False, methods=["post"], url_path="tracer-export")
    def tracer_export(self, request):
        """POST {objet_type, ids, fichier} -- un fichier fabriqué dans le navigateur à partir de
        données déjà chargées (export CSV de « Ressources mobilisées », par exemple) ne passe
        par aucun endpoint d'export : l'écran le signale ici pour qu'il figure dans la main
        courante, fiche par fiche, comme un export serveur. Les données elles-mêmes ont déjà
        été tracées à leur chargement ; cette ligne dit qu'elles sont sorties dans un fichier."""
        objet_type = str(request.data.get('objet_type') or '')[:100]
        fichier = str(request.data.get('fichier') or '')[:200]
        brut = request.data.get('ids') or []
        if not objet_type or not isinstance(brut, list) or len(brut) > 20_000:
            return Response({"error": "objet_type et ids (liste, 20 000 au plus) sont obligatoires."},
                            status=status.HTTP_400_BAD_REQUEST)
        ids = []
        for valeur in brut:
            try:
                ids.append(uuid.UUID(str(valeur)))
            except (ValueError, TypeError):
                return Response({"error": f"Identifiant invalide : {valeur}"}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(
            request=request, action_code="EXPORT", objet_type=objet_type,
            exposition=AuditLog.Exposition.EXPORT, objets_ids=ids,
            commentaire=f"Export « {fichier or 'sans nom'} » généré dans le navigateur : {len(ids)} fiche(s)",
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["get"])
    def export(self, request):
        """Export CSV de la main courante — mêmes filtres et même périmètre que la
        consultation globale (voir _browse_queryset_for_user) : le super-admin exporte tout,
        un acteur institutionnel n'exporte que les actes de sa propre institution. Colonnes en
        clair (pas d'UUID d'action, pas de JSON) pour rester lisible par quelqu'un qui ouvre le
        fichier dans un tableur, pas seulement par un développeur."""
        queryset = self._browse_queryset_for_user()
        total = queryset.count()

        # Heures dans le fuseau de celui qui exporte, nommé dans l'en-tête (20/12/2026).
        fuseau_export = fuseau_pour(utilisateur=request.user)
        def generate():
            buffer = io.StringIO()
            writer = _CsvSansFormule(buffer, delimiter=';')
            writer.writerow([
                "Date", f"Heure ({libelle(fuseau_export)})", "Utilisateur", "Institution", "Adresse IP", "Action",
                "Type d'objet", "ID objet", "Commentaire", "Succès", "Environnement", "Navigateur",
                "Périmètre", "Crise", "Exposition", "Compte système", "Recherche",
            ])
            yield buffer.getvalue()
            buffer.seek(0); buffer.truncate(0)

            for entry in queryset.iterator(chunk_size=500):
                utilisateur = entry.utilisateur
                nom_utilisateur = (
                    (nom_affichable(utilisateur, request) or utilisateur.email)
                    if utilisateur else "Système / anonyme"
                )
                writer.writerow([
                    entry.date_action.astimezone(fuseau_export).strftime("%d/%m/%Y"),
                    entry.date_action.astimezone(fuseau_export).strftime("%H:%M:%S"),
                    nom_utilisateur,
                    entry.institution.nom if entry.institution else "",
                    entry.adresse_ip or "",
                    entry.action.libelle if entry.action else "",
                    entry.objet_type,
                    str(entry.objet_id) if entry.objet_id else "",
                    # Même lecture qu'à l'écran : une écriture au journal de bord donne l'entrée entière.
                    commentaire_de_main_courante(entry),
                    "Oui" if entry.succes else "Non",
                    entry.environment,
                    entry.user_agent or "",
                    entry.get_perimetre_display() if entry.perimetre else "",
                    entry.crise.name if entry.crise else "",
                    entry.get_exposition_display() if entry.exposition else "",
                    "Oui" if entry.compte_systeme else "Non",
                    json.dumps(entry.recherche, ensure_ascii=False) if entry.recherche else "",
                ])
                yield buffer.getvalue()
                buffer.seek(0); buffer.truncate(0)

        audit_log(
            request=request,
            action_code="EXPORT",
            objet_type="AuditLog",
            commentaire=f"Export CSV de la main courante ({total} lignes)",
        )

        horodatage = timezone.now().strftime("%Y-%m-%d_%H%M")
        response = StreamingHttpResponse(generate(), content_type="text/csv; charset=utf-8")
        response['Content-Disposition'] = f'attachment; filename="main-courante-{horodatage}.csv"'
        return response


class JournalCollectiviteViewSet(
    EnvironmentScopedViewSetMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Journal de bord de la Vue Ma Collectivité — texte libre saisi par un membre de
    l'institution (typiquement le secrétaire de mairie). Volontairement PAS un ModelViewSet :
    aucune route update/partial_update/destroy n'existe (ni ici, ni dans le router — voir
    core/urls.py), pour qu'une entrée soit structurellement immuable une fois créée, comme
    demandé ("ne peuvent pas être supprimées ou modifiées")."""

    queryset = JournalCollectivite.objects.select_related('auteur', 'institution', 'crise').all()
    serializer_class = JournalCollectiviteSerializer
    permission_classes = [IsInstitutionalActor]
    filterset_fields = ["crise"]

    def get_queryset(self):
        # Scopé à la SEULE institution de l'utilisateur appelant (User.institution, le FK
        # direct — même source que _institution_commune_or_400/_institution_secteur_or_400
        # utilisées par la Vue Ma Collectivité, pas ContactInstitution) : jamais le journal
        # d'une autre collectivité.
        institution = getattr(self.request.user, 'institution', None)
        if institution is None:
            return JournalCollectivite.objects.none()
        return super().get_queryset().filter(institution=institution)

    def create(self, request, *args, **kwargs):
        # Entrée hors connexion déjà reçue (APK pilotage, 01/12/2026) : on rend la même, 200.
        cle = (request.data.get('cle_client') or '').strip() if hasattr(request, 'data') else ''
        institution = getattr(request.user, 'institution', None)
        if cle and institution is not None:
            deja = JournalCollectivite.objects.filter(institution=institution, cle_client=cle).first()
            if deja is not None:
                return Response(self.get_serializer(deja).data, status=status.HTTP_200_OK)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Chercher le doublon puis écrire, sous le même verrou (core/tri_radio_tablette.py).
        with transaction.atomic():
            rangement = self.perform_create(serializer)
        if rangement == "CANAL":
            return Response({"id": None, "rangement": "CANAL",
                             "detail": "Message d'un canal public : rangé au journal radio."}, status=status.HTTP_200_OK)
        return Response(serializer.data, status=status.HTTP_200_OK if rangement == "DOUBLON" else status.HTTP_201_CREATED)

    def perform_create(self, serializer):
        """Écrit l'entrée ; rend « CANAL » ou « DOUBLON » quand une écoute radio n'en demande pas."""
        institution = getattr(self.request.user, 'institution', None)
        if institution is None:
            raise PermissionDenied("Aucune institution associée à votre compte.")

        # Une institution peut être impliquée sur plusieurs crises actives simultanément — le
        # journal doit être rattaché à une crise précise où elle est effectivement impliquée,
        # jamais une crise arbitraire choisie côté client. Même pattern que
        # DelegationCompetenceSerializer.validate.
        crise = serializer.validated_data.get('crise')
        implique = ImplicationInstitution.objects.filter(
            crise=crise, institution=institution,
            type_implication__in=[TypeImplication.ACTEUR, TypeImplication.IMPLIQUE],
            statut=StatutImplication.VALIDEE,
            actif=True,
        ).exists()
        if not implique:
            raise ValidationError({
                "crise": "Votre institution doit être impliquée sur cette crise pour y ajouter une entrée de journal.",
            })

        # Numérotée comme toute écriture de la cellule (core/main_courante_cellule.py).
        from .main_courante_cellule import ecrire as ecrire_main_courante
        donnees = serializer.validated_data
        if donnees.get('origine') == "radio":
            from .tri_radio_tablette import trier
            rangement, connue = trier(institution, crise, donnees.get('contenu', ''), donnees.get('date_evenement'),
                                      get_active_environment(self.request))
            if rangement != "FIL":
                serializer.instance = connue
                return rangement
        entry = ecrire_main_courante(
            institution, crise, self.request.user, donnees.get('contenu', ''),
            categorie=donnees.get('categorie', 'INFORMATION'), importance=donnees.get('importance', 'NORMALE'),
            origine=donnees.get('origine', ''), environment=get_active_environment(self.request), automatique=False,
            date_evenement=donnees.get('date_evenement'), cle_client=(donnees.get('cle_client') or None),
        )
        serializer.instance = entry
        audit_log(
            request=self.request,
            action_code="JOURNAL_BORD",
            objet_type="JournalCollectivite",
            objet_id=entry.id,
            # Jamais le texte de l'entrée : ce champ n'est pas chiffré. La main courante relit
            # l'entrée entière dans le journal (serializers.commentaire_de_main_courante).
            commentaire=f"Journal de bord ({institution.nom})",
        )

class NotificationViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Notifications de l'utilisateur connecté (ex: régulateur d'équipe averti d'une nouvelle
    affectation). Chacun ne voit et ne modifie que les siennes."""
    serializer_class = NotificationSerializer
    # Écrites par le serveur seul (22/12/2026).
    http_method_names = ['get', 'patch', 'post', 'delete', 'head', 'options']

    def create(self, request, *args, **kwargs):
        raise MethodNotAllowed('POST')

    def get_queryset(self):
        return Notification.objects.filter(
            utilisateur=self.request.user, environment=get_active_environment(self.request)
        ).order_by('-date_creation')

    @action(detail=False, methods=['get'])
    def resume(self, request):
        """Endpoint léger destiné à un polling fréquent (voir shared/utils/polling.util.ts
        côté frontend) : juste de quoi détecter un changement, sans rapatrier toute la liste à
        chaque appel — le frontend ne redemande la liste complète (get_all) que si ce résumé a
        changé depuis le dernier poll."""
        agg = self.get_queryset().aggregate(
            count_non_lues=Count('id', filter=Q(lu=False)),
            derniere_notification_le=Max('date_creation'),
        )
        return Response(agg)

    @action(detail=False, methods=['post'], url_path='tout-lire')
    def tout_lire(self, request):
        """« Tout marquer comme lu » (18/12/2026) : acquitte d'un coup toutes ses notifications."""
        lues = self.get_queryset().filter(lu=False).update(lu=True)
        return Response({'lues': lues})
