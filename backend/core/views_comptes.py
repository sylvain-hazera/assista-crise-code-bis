# Comptes : utilisateurs, jetons, inscription, activation, mots de passe.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.http import FileResponse
from rest_framework.decorators import action
from rest_framework.views import APIView
from rest_framework import viewsets, status, generics, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from .metrics import EMAILS_FAILED
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from .serializers import MyTokenObtainPairSerializer
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q, Prefetch
from django.utils import timezone
from .auth_validation import InstitutionEmailValidator
from .audit import audit_log, send_mail_logged
from .notifications_admin import filtre_comptes_en_attente, notifier_administrateurs
from .institution_attachment import (
    find_institution_for_pending_user,
    attach_user_with_role,
    attach_secours_user_to_institution,
)
from .perimetre_admin import (
    admin_sans_filtre,
    est_administrateur as _est_administrateur_plateforme,
    institutions_visibles,
)
from .permissions import (
    est_administrateur_reel,
    IsInstitutionalActor,
    IsSelfOrInstitutional,
    INSTITUTIONAL_TYPES,
    get_active_environment,
    get_effective_role,
    mask_email,
    nom_affichable,
)
from .geo_lookup import commune_risques, commune_risques_date_maj
from .views_socle import logger, _zones_des_roles
from .liens_comptes import (
    MOT_DE_PASSE_REFUSE,
    marquer_refus,
    _refus_d_instruire,
    _refus_de_creer_son_institution,
    lever_le_refus,
    build_magic_link,
    mot_de_passe_refuse,
    get_user_from_magic_link,
    envoyer_email_creation_compte,
    _traiter_acceptation_convention,
    _enregistrer_acceptation_convention,
)
from .crypto_fields import blind_index
from .models import (
    Environment,
    UserRole,
    Institution,
    InstitutionType,
    AffectationRoleOperationnel,
    ContactInstitution,
    User,
    Notification,
    StatutQualification,
    CandidatureAssociation,
    PieceIdentiteReserve,
)
from .branding import (
    resolve_institution_branding,
    branding_for_institution,
    send_branded_mail,
    send_branded_mail_env_aware,
    send_modele_mail,
)
from .serializers import (
    MotDePasseChoisiSerializer,
    InstitutionSerializer,
    UserSerializer,
    PieceIdentiteReserveSerializer,
)


def refus_anti_robot(request):
    """La réponse à rendre si la création de compte n'a pas passé le contrôle anti-robot, sinon
    None. Commune aux deux points d'inscription (21/12/2026 : le second ne le faisait pas)."""
    from . import defi_inscription

    verdict = defi_inscription.controler(request)
    if verdict == defi_inscription.TROP_DE_DEMANDES:
        return Response(
            {"code": verdict,
             "detail": "Trop d'inscriptions depuis ce réseau. Réessayez dans une heure."},
            status=status.HTTP_429_TOO_MANY_REQUESTS)
    if verdict == defi_inscription.DEFI_REQUIS:
        # 428 et non 400 : ce n'est pas une erreur de saisie. Le client demande un défi
        # (/api/inscription/defi/), le résout et renvoie le même formulaire.
        return Response(
            {"code": verdict, "detail": "Vérification requise avant la création du compte."},
            status=status.HTTP_428_PRECONDITION_REQUIRED)
    return None


class UserViewSet(viewsets.ModelViewSet):
    # select_related('institution') : UserSerializer.get_ma_zone lit obj.institution sur
    # CHAQUE utilisateur sérialisé (list compris), sans ce select_related ce serait une requête
    # par utilisateur listé.
    queryset = User.objects.select_related('institution').all()
    serializer_class = UserSerializer

    def get_queryset(self):
        # ?institution=<uuid> (répétable : ?institution=<uuid1>&institution=<uuid2>) restreint
        # la liste aux membres actifs d'une de ces institutions (via ContactInstitution, la
        # relation faisant autorité pour "qui appartient à cette institution" — User.institution
        # n'est pas posé de façon fiable par tous les chemins d'inscription/rattachement) —
        # utilisé par le sélecteur de membres d'une équipe pour ne proposer que les gens de
        # l'institution responsable ET, le cas échéant, de l'institution délégataire, jamais
        # tous les comptes de la plateforme.
        queryset = super().get_queryset()

        # CLOISONNEMENT (11/11/2026). Avant, cette vue servait `User.objects.all()` à tout
        # acteur institutionnel : le filtre `?institution=` existait mais était FACULTATIF, et
        # huit écrans appelaient la liste sans lui. Une mairie quelconque voyait donc tous les
        # comptes de la plateforme, bénévoles d'associations compris.
        #
        # Appliqué à `list` ET à `retrieve` : restreindre la liste en laissant la fiche
        # accessible par son identifiant ne cloisonnerait rien — l'identifiant se devine dans
        # n'importe quelle réponse qui mentionne un utilisateur.
        from .visibilite_membres import filtre_utilisateurs_visibles

        if self.action in ('list', 'retrieve'):
            if admin_sans_filtre(self.request, self):
                visible = None
            elif _est_administrateur_plateforme(self.request):
                # Administrateur regardant une institution : ses membres actifs.
                visible = Q(institutions__institution_id__in=institutions_visibles(self.request),
                            institutions__actif=True)
            else:
                visible = filtre_utilisateurs_visibles(self.request.user)
            if visible is not None:
                queryset = queryset.filter(visible).distinct()
        elif self.action in ('update', 'partial_update', 'destroy', 'reactiver', 'renvoyer_activation') \
                and not est_administrateur_reel(self.request):
            # Écrire suit la même règle que lire (21/12/2026) : tout compte institutionnel
            # modifiait ou désactivait n'importe quel compte dont il connaissait l'identifiant.
            # Le rôle de démonstration ne compte pas : `User` est commun aux deux zones.
            queryset = queryset.filter(filtre_utilisateurs_visibles(self.request.user)).distinct()

        if self.action == 'list':
            institution_ids = [v for v in self.request.query_params.getlist('institution') if v]
            if institution_ids:
                queryset = queryset.filter(
                    institutions__institution_id__in=institution_ids,
                    institutions__actif=True,
                ).distinct()
            # Rattachement actif de chaque utilisateur en une requête pour toute la liste (voir
            # UserSerializer._active_contact) plutôt qu'une par utilisateur.
            queryset = queryset.prefetch_related(Prefetch(
                'institutions',
                queryset=ContactInstitution.objects.filter(actif=True)
                    .select_related('institution__type').order_by('pk'),
                to_attr='contacts_actifs_prefetch',
            ))
        return queryset

    def get_permissions(self):
        # get_permissions() étant surchargé, chaque @action avec son propre permission_classes
        # doit être explicitement listée ici, sinon elle retombe sur le cas général ci-dessous
        # (gotcha connue de ce fichier). AVANT ce correctif, list/retrieve n'avaient AUCUNE
        # restriction (n'importe quel compte authentifié pouvait lister tous les utilisateurs,
        # emails/téléphones compris) et update/partial_update/destroy non plus (n'importe quel
        # compte pouvait modifier ou supprimer le compte de n'importe qui d'autre — vérifié en
        # le reproduisant, y compris une élévation de privilège via `type`/`demo_role`/
        # `enabled`, voir UserSerializer.update()).
        if self.action == 'register':
            return [AllowAny()]
        if self.action in ('list', 'retrieve'):
            return [IsInstitutionalActor()]
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsSelfOrInstitutional()]
        if self.action in ('reactiver', 'actualiser_risques', 'verifier_reserve', 'renvoyer_activation'):
            return [IsInstitutionalActor()]
        if self.action == 'preview':
            return [permissions.IsAuthenticated()]
        return [permissions.IsAuthenticated()]

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        """Photo de profil, jamais servie en clair (voir UserSerializer.photo_url) : soi-même,
        ou un acteur institutionnel — jamais un compte tiers quelconque."""
        user = self.get_object()
        if not user.photo:
            return Response(status=404)
        if not (request.user.id == user.id or get_effective_role(request) in INSTITUTIONAL_TYPES):
            return Response(status=403)
        return FileResponse(open(user.photo.path, "rb"))

    @action(detail=False, methods=["post"], url_path="actualiser-risques")
    def actualiser_risques(self, request):
        """Force le rafraîchissement des risques du territoire de l'institution de
        l'utilisateur appelant (ignore le cache et le cooldown, contrairement à la lecture
        normale via UserSerializer.get_ma_zone) — bouton "Actualiser" de la Vue Ma
        Collectivité."""
        institution = getattr(request.user, 'institution', None)
        if institution is None or not institution.commune_code:
            return Response(
                {"error": "Aucune commune associée à votre institution."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        risques = commune_risques(institution.commune_code, force=True)
        return Response({
            "risques": risques,
            "risques_date_maj": commune_risques_date_maj(institution.commune_code),
        })

    @action(detail=True, methods=["post"], url_path="verifier-reserve")
    def verifier_reserve(self, request, pk=None):
        """Marque une candidature à la réserve comme traitée (voir User.reserve_verifiee,
        UserSerializer.get_reserve_a_verifier) -- réservé au rôle RESPONSABLE de LA RÉSERVE
        CONCERNÉE précisément (pas n'importe quel acteur institutionnel de n'importe quelle
        institution, IsInstitutionalActor ci-dessus ne garantit que le TYPE de compte, pas le
        rattachement) : même type de garde-fou que _resolve_institution_or_400 ailleurs dans ce
        fichier -- vérifier l'appartenance réelle, jamais seulement le rôle générique."""
        candidat = self.get_object()
        if candidat.reserve_institution_id is None:
            return Response({"error": "Cet utilisateur n'a candidaté à aucune réserve."}, status=status.HTTP_400_BAD_REQUEST)

        est_responsable = AffectationRoleOperationnel.objects.filter(
            utilisateur=request.user, institution_id=candidat.reserve_institution_id,
            role__code="RESPONSABLE", actif=True, environment__in=_zones_des_roles(request),
        ).exists()
        if not est_responsable:
            return Response({"error": "Réservé au responsable de cette réserve."}, status=status.HTTP_403_FORBIDDEN)

        candidat.reserve_verifiee = True
        candidat.save(update_fields=["reserve_verifiee"])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="User", objet_id=candidat.id,
            commentaire=f"Candidature réserve vérifiée : {candidat.email}",
        )
        return Response(UserSerializer(candidat, context={"request": request}).data)

    def perform_destroy(self, instance):
        # Même effet que reject_account (is_active=False, voir le commentaire "Désactiver le
        # compte (ou le supprimer)" ci-dessus) : jamais de suppression réelle d'un compte,
        # cohérent avec la politique de désactivation appliquée à Offer/Request/Information/
        # Team. `enabled` n'est pas touché ici : un compte déjà approuvé le reste, il suffit de
        # reposer is_active=True pour le réactiver (voir reactiver ci-dessous).
        instance.is_active = False
        if not instance.enabled:
            marquer_refus(instance)   # jamais activé : son lien l'ouvrirait encore
        instance.save(update_fields=['is_active', 'password'])
        audit_log(
            request=self.request,
            action_code="DESACTIVATION",
            objet_type="User",
            objet_id=instance.id,
            commentaire=f"Désactivation compte : {instance.email}",
        )

    @action(detail=True, methods=["post"], url_path="renvoyer-activation",
            permission_classes=[IsInstitutionalActor])
    def renvoyer_activation(self, request, pk=None):
        """Renvoie le lien d'activation à un compte qui ne l'a jamais reçu (demande du
        25/10/2026, après des comptes créés muets — voir envoyer_email_creation_compte).

        Le lien est régénéré à l'envoi : un lien de plus de 7 jours est expiré, le renvoyer à
        l'identique ne servirait à rien. Refusé pour un compte déjà activé, pour que le bouton
        ne serve jamais à envoyer un lien d'activation à quelqu'un qui n'en a plus besoin."""
        utilisateur = self.get_object()
        if utilisateur.enabled:
            return Response(
                {"error": "Ce compte est déjà activé : aucun lien d'activation à renvoyer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if utilisateur.type != UserRole.LOCAL_AUTHORITY:
            return Response(
                {"error": "Ce type de compte n'est pas activé par email : il est validé par un "
                          "administrateur depuis la page Validations de comptes."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Un compte refusé ne se rouvre que par un administrateur (22/12/2026) : ce bouton, ouvert
        # à tout compte connecté, levait le refus et renvoyait un lien neuf.
        if (utilisateur.password or "").startswith(MOT_DE_PASSE_REFUSE):
            if not est_administrateur_reel(request):
                return Response(
                    {"error": "Ce compte a été refusé : seul un administrateur peut le rouvrir."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            lever_le_refus(utilisateur)
            utilisateur.save(update_fields=['password'])
        envoye = envoyer_email_creation_compte(request, utilisateur)
        if not envoye:
            return Response(
                {"error": "L'envoi a échoué. Le détail figure dans la main courante."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="User", objet_id=utilisateur.id,
            commentaire=f"Lien d'activation renvoyé à {utilisateur.email}",
        )
        return Response({"message": f"Lien d'activation renvoyé à {utilisateur.email}."})

    @action(detail=True, methods=["post"])
    def reactiver(self, request, pk=None):
        """Réactive un compte désactivé (voir perform_destroy) — réservé aux acteurs
        institutionnels, comme approve_account/reject_account."""
        user_to_reactivate = self.get_object()
        # Un compte refusé ne se rouvre que par l'administrateur (22/12/2026), comme pour le
        # renvoi du lien d'activation : sinon le refus se levait par cette porte voisine.
        if (user_to_reactivate.password or "").startswith(MOT_DE_PASSE_REFUSE) \
                and not est_administrateur_reel(request):
            raise PermissionDenied("Ce compte a été refusé : seul l'administrateur peut le rouvrir.")
        user_to_reactivate.is_active = True
        lever_le_refus(user_to_reactivate)
        user_to_reactivate.save(update_fields=['is_active', 'password'])
        audit_log(
            request=request,
            action_code="REACTIVATION",
            objet_type="User",
            objet_id=user_to_reactivate.id,
            commentaire=f"Réactivation compte : {user_to_reactivate.email}",
        )
        return Response(UserSerializer(user_to_reactivate, context={'request': request}).data)

    @action(detail=False, methods=['post'], permission_classes=[AllowAny])
    def register(self, request):
        """Inscription d'un nouvel utilisateur"""
        refus = refus_anti_robot(request)
        if refus is not None:
            return refus
        serializer = self.get_serializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()

            audit_log(
                request=request,
                action_code="CREATION",
                objet_type="User",
                objet_id=user.id,
                commentaire=f"Inscription compte : {user.email}",
            )

            if getattr(user, 'type', None) == UserRole.ORGANIZED_RESCUE:
                # Association choisie dans l'annuaire, ou lien d'invitation (15/12/2026) : une
                # candidature que son bureau instruit, et dont il est prévenu.
                from .recrutement_association import candidature_a_l_inscription
                candidature_inscription = candidature_a_l_inscription(
                    user, (request.data.get('invitation') or '').strip() or None, request)
            else:
                candidature_inscription = None

            if getattr(user, 'type', None) == UserRole.LOCAL_AUTHORITY:
                # Compte créé mais désactivé (enabled=False, posé par UserSerializer.create) tant
                # que l'email n'est pas confirmé : pas de token ici. Le rattachement à une
                # institution n'a lieu qu'après le clic sur le lien d'activation
                # (AccountActivationView) — jamais sur la seule foi d'un email non vérifié.
                envoyer_email_creation_compte(request, user)

                return Response({
                    'user': UserSerializer(user, context={'request': request}).data,
                    'message': "Votre compte a été créé. Vérifiez votre boîte mail et cliquez sur le lien d'activation pour finaliser votre inscription.",
                    'requires_validation': False,
                    'requires_email_confirmation': True,
                }, status=status.HTTP_201_CREATED)

            # Si le compte nécessite validation (Secours, Admin)
            if not user.enabled:
                envoyer_email_creation_compte(request, user)

                # Notifier les administrateurs (voir core/notifications_admin.py -- hors
                # adresses factices des comptes démo, jamais d'exception propagée). Pas pour une
                # candidature à une association : son bureau est prévenu et décide (15/12/2026).
                if candidature_inscription is None:
                    notifier_administrateurs(
                        f"Compte en attente de validation - {user.get_type_display()}",
                        (
                            f"Un nouveau compte nécessite votre validation :\n\n"
                            f"- Nom : {user.first_name} {user.last_name}\n"
                            f"- Email : {user.email}\n"
                            f"- Type : {user.get_type_display()}\n"
                            f"- Institution déclarée : {user.pending_institution_name or 'non renseignée'}"
                            f" ({user.pending_institution_type or 'type non renseigné'})\n"
                            f"- Commune : {user.pending_commune_name or 'non renseignée'}\n"
                            f"- Code postal : {user.postal_code or 'Non renseigné'}\n\n"
                            f"Valider ou rejeter ce compte : {settings.SERVER_URL.rstrip('/')}/admin/validations-comptes"
                        ),
                        request=request,
                    )

                if getattr(user, 'type', None) in {'AUT_LOCALE', 'SECOURS', 'ADMIN'} and candidature_inscription is None:
                    try:
                        send_mail_logged(
                            request,
                            subject="Nouvelle création de compte institutionnel",
                            message=(
                                f"Bonjour,\n\n"
                                f"Un nouveau compte institutionnel a été créé sur Assista-Crise.\n\n"
                                f"- Nom : {user.first_name} {user.last_name}\n"
                                f"- Email : {user.email}\n"
                                f"- Type : {user.get_type_display()}\n"
                                f"- Code postal : {user.postal_code or 'Non renseigné'}\n\n"
                                "Une validation est nécessaire avant activation."
                            ),
                            from_email=None,
                            recipient_list=['contact@assista-crise.fr'],
                            fail_silently=False,
                        )
                    except Exception as e:
                        print(f"Erreur envoi email contact institutionnel : {e}")
                
                # NE PAS retourner de token si le compte nécessite validation
                return Response({
                    'user': UserSerializer(user, context={'request': request}).data,
                    'message': 'Votre demande a été soumise et transmise à l’équipe. Un administrateur la validra prochainement.',
                    'requires_validation': True
                }, status=status.HTTP_201_CREATED)
            
            # Le compte est validé, retourner le token
            refresh = RefreshToken.for_user(user)
            return Response({
                'user': UserSerializer(user, context={'request': request}).data,
                'token': str(refresh.access_token),
                'refresh': str(refresh),
                'message': 'Utilisateur créé avec succès'
            }, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'])
    def institution_suggestion(self, request):
        """Institution retrouvée pour l'utilisateur connecté à partir de ce qu'il a déclaré à
        l'inscription (voir find_institution_for_pending_user) — sans rien rattacher, appelable
        plusieurs fois sans effet de bord. Alimente l'écran "Finalisez votre inscription" affiché
        après activation pour un compte Autorité locale. 400 si rien à résoudre (compte déjà
        rattaché, ou pas de ce type)."""
        user = request.user
        if not user.pending_institution_name:
            return Response(
                {"error": "Aucune institution en attente de rattachement pour ce compte."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        from .rattachements_mairie import demande_en_cours
        en_attente = demande_en_cours(user) is not None
        institution = None if en_attente else find_institution_for_pending_user(user, request)
        from .convention_sous_traitance import institution_necessite_convention
        return Response({
            "institution": InstitutionSerializer(institution, context=self.get_serializer_context()).data if institution else None,
            # True si cette institution doit encore accepter la convention de sous-traitance
            # RGPD (voir _traiter_acceptation_convention) — permet au frontend de n'afficher la
            # case à cocher que quand elle est réellement requise (jamais si déjà acceptée par
            # un membre précédent de la même institution).
            "convention_requise": institution_necessite_convention(institution),
            # Demande déjà posée auprès de sa mairie, pas encore examinée (31/12/2026).
            "rattachement_en_attente": en_attente,
            # Pour préremplir le formulaire de création si rien n'est trouvé (voir
            # creer_mon_institution) — ces champs sont write_only sur UserSerializer, donc pas
            # récupérables autrement par le frontend une fois soumis à l'inscription.
            "pending_institution_name": user.pending_institution_name,
            "pending_commune_name": user.pending_commune_name,
            "pending_commune_code": user.pending_commune_code,
        })

    @action(detail=False, methods=['post'], url_path='accepter-convention')
    def accepter_convention(self, request):
        """Accepte la version en vigueur de la convention au nom d'une collectivité qui en avait
        accepté une version antérieure (bandeau de rappel, 14/12/2026)."""
        from .convention_sous_traitance import conventions_a_renouveler

        if request.data.get('convention_acceptee') is not True:
            return Response({"error": "Cochez l'acceptation de la convention."},
                            status=status.HTTP_400_BAD_REQUEST)
        institution_id = str(request.data.get('institution_id') or '')
        institution = next((i for i in conventions_a_renouveler(request.user)
                            if str(i.pk) == institution_id), None)
        if institution is None:
            return Response({"error": "Aucune convention à renouveler pour cette collectivité."},
                            status=status.HTTP_400_BAD_REQUEST)
        _enregistrer_acceptation_convention(request, institution, request.user)
        return Response(UserSerializer(request.user, context=self.get_serializer_context()).data)

    @action(detail=False, methods=['post'], url_path='confirmer-institution')
    def confirmer_institution(self, request):
        """Confirme le rattachement à l'institution retrouvée par institution_suggestion, avec
        le rôle choisi par l'utilisateur — au lieu du rôle deviné automatiquement comme avant ce
        correctif."""
        user = request.user
        if not user.pending_institution_name:
            return Response(
                {"error": "Aucune institution en attente de rattachement pour ce compte."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        role_code = request.data.get('role_code')
        if not role_code:
            return Response({"error": "role_code est requis."}, status=status.HTTP_400_BAD_REQUEST)

        institution = find_institution_for_pending_user(user, request)
        if institution is None:
            return Response(
                {"error": "Aucune institution trouvée — utilisez creer_mon_institution pour la créer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        _traiter_acceptation_convention(request, institution, user)
        try:
            attach_user_with_role(user, institution, role_code, request)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(UserSerializer(user, context=self.get_serializer_context()).data)

    @action(detail=False, methods=['post'], url_path='creer-mon-institution')
    def creer_mon_institution(self, request):
        """Quand institution_suggestion ne renvoie rien : la personne crée elle-même son
        institution (mêmes champs que le formulaire admin, voir InstitutionSerializer/
        InstitutionViewSet) et s'y rattache directement avec le rôle choisi, comme créatrice."""
        user = request.user
        if not user.pending_institution_name:
            return Response(
                {"error": "Aucune institution en attente de rattachement pour ce compte."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        role_code = request.data.get('role_code')
        if not role_code:
            return Response({"error": "role_code est requis."}, status=status.HTTP_400_BAD_REQUEST)

        # Avant la validation du formulaire : le nom de la mairie, déjà pris, y serait refusé.
        from . import rattachements_mairie
        from .liens_comptes import MAIRIE_DEJA_INSCRITE
        commune_code = str(request.data.get('commune_code') or '').strip()
        type_mairie = InstitutionType.objects.filter(code__iexact='mairie').values_list('pk', flat=True)
        if str(request.data.get('type') or '') in {str(pk) for pk in type_mairie} and (
                rattachements_mairie.demande_en_cours(user) is not None
                or _refus_de_creer_son_institution(user, InstitutionType.objects.get(pk=request.data['type']),
                                                   commune_code, str(request.data.get('nom') or ''))
                == MAIRIE_DEJA_INSCRITE):
            rattachements_mairie.demander(user, commune_code, request)
            return Response({"rattachement_en_attente": True, "message": rattachements_mairie.MESSAGE_ATTENTE},
                            status=status.HTTP_202_ACCEPTED)

        # transaction.atomic() : si la convention de sous-traitance est refusée (ValidationError
        # levée par _traiter_acceptation_convention) ou que le rattachement échoue, la création
        # de l'institution ci-dessous est annulée elle aussi — jamais d'institution "orpheline"
        # créée (nom unique déjà "consommé") sans qu'aucun membre n'ait pu s'y rattacher.
        try:
            with transaction.atomic():
                institution_serializer = InstitutionSerializer(data=request.data, context=self.get_serializer_context())
                institution_serializer.is_valid(raise_exception=True)
                refus = _refus_de_creer_son_institution(
                    user, institution_serializer.validated_data.get("type"),
                    institution_serializer.validated_data.get("commune_code") or "",
                    institution_serializer.validated_data.get("nom") or "")
                if refus:
                    raise ValidationError({"type": refus})
                # Ni mère, ni portée élargie : elles se décident ailleurs (22/12/2026).
                institution_serializer.validated_data.pop("secteur_override", None)
                institution = institution_serializer.save(
                    environment=get_active_environment(request), institution_parente=None)
                audit_log(
                    request=request,
                    action_code="CREATION",
                    objet_type="Institution",
                    objet_id=institution.id,
                    commentaire=f"Création institution par {user.email} lors de la finalisation d'inscription : {institution.nom}",
                )

                _traiter_acceptation_convention(request, institution, user)

                attach_user_with_role(
                    user, institution, role_code, request,
                    fonction='Créateur', contact_principal=True,
                )
            # Une personne vient de se créer une institution : un humain le sait.
            from .notifications_application import prevenir_administrateurs
            prevenir_administrateurs("Nouvelle institution créée à l'inscription",
                                     f"{institution.nom}, créée par {user.email}. À vérifier.",
                                     lien="/admin/institutions", environment=institution.environment)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            UserSerializer(user, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=['post'])
    def logout(self, request):
        """Déconnexion (côté client, le token sera supprimé)"""
        return Response({'message': 'Déconnexion réussie'}, status=status.HTTP_200_OK)
    
    @action(detail=False, methods=['get'])
    def pending_validations(self, request):
        """Liste des comptes en attente de validation"""
        user = request.user

        # Seuls les administrateurs et les collectivités voient les validations : rôle RÉEL, les
        # comptes étant communs aux deux zones (22/12/2026).
        if not est_administrateur_reel(request) and user.type != UserRole.LOCAL_AUTHORITY:
            return Response(
                {'error': 'Permissions insuffisantes'},
                status=status.HTTP_403_FORBIDDEN
            )

        en_attente = filtre_comptes_en_attente()
        # L'administrateur voit tout ; une collectivité, les comptes qu'elle peut instruire.
        if est_administrateur_reel(request):
            pending_users = User.objects.filter(en_attente)
        else:
            pending_users = [u for u in User.objects.filter(en_attente, type=UserRole.ORGANIZED_RESCUE)
                             if _refus_d_instruire(request, u) is None]
        
        serializer = self.get_serializer(pending_users, many=True)
        return Response(serializer.data)
    
    @action(detail=True, methods=['post'])
    def approve_account(self, request, pk=None):
        """Approuver un compte en attente"""
        user_to_approve = self.get_object()
        validator = request.user

        refus = _refus_d_instruire(request, user_to_approve)
        if refus:
            return Response({'error': refus}, status=status.HTTP_403_FORBIDDEN)

        # Activer le compte (is_active est le champ réellement vérifié par /api/token/ ;
        # enabled seul ne suffit pas à bloquer la connexion)
        user_to_approve.enabled = True
        user_to_approve.is_active = True
        lever_le_refus(user_to_approve)
        user_to_approve.save()

        # Rattachement institution pour les comptes SECOURS (AASC/RCSC) : pas de lien magique
        # d'activation pour ce type (voir register()), donc c'est ICI — au moment où un humain
        # de confiance (admin ou mairie) approuve réellement le compte — que ça doit se jouer,
        # jamais avant. Capturé avant l'appel : attach_secours_user_to_institution efface les
        # pending_* en sortie, donc plus moyen de savoir après coup si c'était une RCSC.
        pending_type_secours = (user_to_approve.pending_institution_type or '').strip().lower()
        # Institution résolue UNIQUEMENT pour la branche SECOURS (seul cas où une Institution
        # réelle -- pas juste pending_institution_name, du texte libre -- est connue à ce
        # stade : voir attach_secours_user_to_institution). Reste None pour les autres types
        # (ex: LOCAL_AUTHORITY), dont l'institution n'est rattachée qu'au clic sur le lien
        # d'activation (voir send_institution_account_email) -- jamais ici.
        matched_institution = None
        if user_to_approve.type == UserRole.ORGANIZED_RESCUE:
            matched_institution = attach_secours_user_to_institution(user_to_approve, request)
            if matched_institution is not None:
                # Validé ici plutôt que dans l'onglet Candidatures : le dossier du bureau se
                # ferme aussi, sinon il resterait à instruire une personne déjà membre.
                CandidatureAssociation.objects.filter(
                    utilisateur=user_to_approve, institution=matched_institution,
                ).exclude(etape__in=[CandidatureAssociation.Etape.ACCEPTE, CandidatureAssociation.Etape.REFUSE]).update(
                    etape=CandidatureAssociation.Etape.ACCEPTE, date_decision=timezone.now(), pris_en_charge_par=validator)
            if pending_type_secours == 'rcsc' and matched_institution is None:
                try:
                    send_mail_logged(
                        request,
                        subject="Compte RCSC validé sans mairie rattachée",
                        message=(
                            f"Bonjour,\n\n"
                            f"Un compte réserviste RCSC a été approuvé mais aucune mairie "
                            f"n'est enregistrée pour sa commune ({user_to_approve.pending_commune_name or 'non renseignée'}).\n\n"
                            f"- Nom : {user_to_approve.first_name} {user_to_approve.last_name}\n"
                            f"- Email : {user_to_approve.email}\n\n"
                            "Un rattachement manuel à la bonne mairie est nécessaire dès qu'elle "
                            "sera enregistrée sur la plateforme."
                        ),
                        from_email=None,
                        recipient_list=['contact@assista-crise.fr'],
                        fail_silently=False,
                    )
                except Exception as e:
                    print(f"Erreur envoi email rattachement RCSC manuel : {e}")
            elif pending_type_secours == 'aasc' and matched_institution is None:
                # 14/12/2026 (compte de l'Ordre de Malte 42) : association inconnue et aucune fiche
                # déposée. La personne voit un bandeau qui l'invite à remplir la fiche de son
                # association ; l'administrateur est prévenu pour ne pas la laisser sans réponse.
                from .models import DemandeAdhesionAssociation
                if not DemandeAdhesionAssociation.objects.filter(demandeur=user_to_approve).exists():
                    try:
                        from .notifications_admin import notifier_administrateurs
                        notifier_administrateurs(
                            "Compte AASC validé, association inconnue",
                            # nom-reel-assume: alerte à l'administrateur, qui doit savoir qui relancer.
                            f"{user_to_approve.first_name} {user_to_approve.last_name} a déclaré "
                            f"« {user_to_approve.pending_institution_name or '?'} », absente de l'annuaire. "
                            "Un bandeau lui demande de remplir la fiche de l'association.")
                    except Exception:
                        logger.exception("Notification AASC inconnue")

        # Envoyer email de confirmation (branding : voir matched_institution ci-dessus --
        # None hors branche SECOURS, retombe alors sur Assista-Crise par défaut)
        try:
            # Passe par le catalogue de modèles (core/modeles_messages.py) : l'institution
            # peut réécrire ce texte, et le défaut est le texte d'origine mot pour mot.
            send_modele_mail(
                request, matched_institution, "COMPTE_VALIDE",
                {
                # nom-reel-assume: le message est adressé au TITULAIRE du compte. Un
                # pseudonyme lui enverrait un courrier au nom de quelqu'un d'autre.
                    "PRENOM": user_to_approve.first_name,
                    "NOM": user_to_approve.last_name,
                    "TYPE_COMPTE": user_to_approve.get_type_display(),
                },
                recipient_list=[user_to_approve.email],
                fail_silently=False,
            )
        except Exception:
            logger.exception("Validation email failed for user %s", user_to_approve.pk)
            EMAILS_FAILED.labels(kind="account_validated").inc()
        
        return Response({
            'message': 'Compte validé avec succès',
            'user': UserSerializer(user_to_approve, context={'request': request}).data
        })
    
    @action(detail=True, methods=['post'])
    def reject_account(self, request, pk=None):
        """Rejeter un compte en attente"""
        user_to_reject = self.get_object()
        validator = request.user
        reason = request.data.get('reason', 'Non spécifiée')

        refus = _refus_d_instruire(request, user_to_reject)
        if refus:
            return Response({'error': refus}, status=status.HTTP_403_FORBIDDEN)
        
        # Envoyer email de rejet
        #
        # MARQUE BLANCHE (corrigé le 11/11/2026, même défaut que l'accusé de compte en
        # attente) : signé « L'équipe Assista-Crise » en dur. L'institution est prise sur le
        # compte refusé quand elle est connue, sinon sur le Host de la requête — le refus est
        # prononcé depuis l'interface de l'institution qui refuse.
        institution_rejet = (
            getattr(user_to_reject, 'institution', None) or resolve_institution_branding(request)
        )
        try:
            send_modele_mail(
                request, institution_rejet, "COMPTE_REFUSE",
                {
                # nom-reel-assume: le message est adressé au TITULAIRE du compte. Un
                # pseudonyme lui enverrait un courrier au nom de quelqu'un d'autre.
                    "PRENOM": user_to_reject.first_name,
                    "NOM": user_to_reject.last_name,
                    "TYPE_COMPTE": user_to_reject.get_type_display(),
                    "MOTIF": reason,
                },
                recipient_list=[user_to_reject.email],
                fail_silently=False,
            )
        except Exception:
            logger.exception("Rejection email failed for user %s", user_to_reject.pk)
            EMAILS_FAILED.labels(kind="account_rejected").inc()
        
        # Désactiver le compte (ou le supprimer). Demande d'institution effacée : marque le
        # compte comme traité, sinon un compte "Secours organisés" rejeté resterait listé dans
        # pending_validations (même état enabled/is_active qu'un compte encore en attente).
        user_to_reject.is_active = False
        # Le lien d'activation reçu à l'inscription rouvrait un compte refusé (22/12/2026).
        marquer_refus(user_to_reject)
        user_to_reject.pending_institution_name = None
        user_to_reject.pending_institution_type = None
        user_to_reject.pending_commune_name = None
        user_to_reject.pending_commune_code = None
        user_to_reject.pending_institution_id = None
        user_to_reject.save()
        # Le dossier du bureau se ferme aussi (15/12/2026), avec le motif donné ici.
        for ouverte in CandidatureAssociation.objects.filter(utilisateur=user_to_reject).exclude(
                etape__in=[CandidatureAssociation.Etape.ACCEPTE, CandidatureAssociation.Etape.REFUSE]):
            ouverte.etape, ouverte.motif_refus = CandidatureAssociation.Etape.REFUSE, str(reason)[:500]
            ouverte.date_decision, ouverte.pris_en_charge_par = timezone.now(), validator
            ouverte.save(update_fields=["etape", "motif_refus", "date_decision", "pris_en_charge_par", "modifie_le"])
        return Response({
            'message': 'Compte rejeté',
            'user': UserSerializer(user_to_reject, context={'request': request}).data
        })

    @action(detail=True, methods=['post'], url_path='reinitialiser-second-facteur')
    def reinitialiser_second_facteur(self, request, pk=None):
        """Retire le second facteur d'un compte dont le titulaire a perdu son téléphone ET ses
        codes de secours. Réservé aux administrateurs, tracé, et le titulaire en est prévenu
        par e-mail : c'est exactement ce que demanderait quelqu'un qui se fait passer pour lui.

        Le compte ne redevient pas ouvert pour quinze jours : à sa prochaine connexion, le
        titulaire doit activer un nouveau second facteur avant d'entrer."""
        from . import second_facteur

        if get_effective_role(request) != UserRole.ADMINISTRATOR:
            return Response({'error': 'Permissions insuffisantes'}, status=status.HTTP_403_FORBIDDEN)
        if get_active_environment(request) == Environment.DEMO:
            return Response({'error': 'Indisponible depuis la zone de démonstration.'},
                            status=status.HTTP_403_FORBIDDEN)

        cible = self.get_object()
        if not second_facteur.retirer(cible, exiger_tout_de_suite=True):
            return Response({'error': "Ce compte n'a pas de second facteur actif."},
                            status=status.HTTP_400_BAD_REQUEST)
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="User", objet_id=cible.id,
            commentaire=f"Second facteur de connexion réinitialisé par un administrateur : {cible.email}",
        )
        try:
            send_mail_logged(
                request,
                subject="Le code de sécurité de votre compte a été réinitialisé",
                message=(
                    f"Bonjour {cible.first_name},\n\n"
                    "Un administrateur vient de retirer le code de sécurité (application "
                    "d'authentification) de votre compte, à votre demande.\n\n"
                    "À votre prochaine connexion, le site vous demandera d'en activer un "
                    "nouveau.\n\n"
                    "Si vous n'avez rien demandé, prévenez tout de suite un administrateur et "
                    "changez votre mot de passe."
                ),
                from_email=None, recipient_list=[cible.email], fail_silently=True,
            )
        except Exception:  # prévenir ne doit pas faire échouer la réinitialisation, déjà faite
            pass
        return Response({'user': UserSerializer(cible, context={'request': request}).data})

    @action(detail=True, methods=['post'])
    def send_password_reset(self, request, pk=None):
        """Envoie à l'utilisateur ciblé un lien lui permettant de définir un nouveau mot de
        passe sans connaître l'ancien (contrairement à ChangePasswordView) — déclenché depuis
        la page d'administration des utilisateurs, jamais en libre-service : réservé aux
        administrateurs, même garde-fou que le reste de la page (sysAdminGuard côté front)."""
        if not est_administrateur_reel(request):
            return Response(
                {'error': 'Permissions insuffisantes'},
                status=status.HTTP_403_FORBIDDEN
            )

        target_user = self.get_object()
        reset_link = build_magic_link(request, target_user, "reset-password")
        # target_user.institution : FK réelle déjà rattachée (compte actif), pas du texte
        # libre pending_* -- contrairement à approve_account, pas de résolution spéculative
        # ici.
        branding = branding_for_institution(target_user.institution)

        message = (
            f"Bonjour {target_user.first_name} {target_user.last_name},\n\n"
            f"Un administrateur de {branding.nom_affichage} a demandé la réinitialisation du mot de passe "
            "de votre compte.\n\n"
            f"Pour choisir un nouveau mot de passe, cliquez sur le lien suivant :\n{reset_link}\n\n"
            "Ce lien est valable 7 jours et ne peut être utilisé qu'une seule fois. Si vous "
            "n'êtes pas à l'origine de cette demande, vous pouvez ignorer cet email : votre mot "
            "de passe actuel reste valable.\n\n"
            "{signature}"
        )

        send_branded_mail_env_aware(
            request, target_user.institution,
            subject=f"Réinitialisation de votre mot de passe {branding.nom_affichage}",
            message=message,
            recipient_list=[target_user.email],
            fail_silently=False,
        )

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="User",
            objet_id=target_user.id,
            commentaire=f"Envoi d'un lien de réinitialisation de mot de passe à {target_user.email}",
        )

        return Response({'message': f"Email de réinitialisation envoyé à {target_user.email}"})


def _notifier_responsable_reserve(candidat, institution, request):
    """Prévient le responsable d'une institution "réserve" (voir Institution.reserve_active,
    User.souhaite_rejoindre_reserve) qu'une nouvelle candidature vient d'être déposée --
    contrairement à _notify_institution_referent_of_team (qui cible le contact principal),
    cible spécifiquement le rôle RESPONSABLE (AffectationRoleOperationnel), avec repli sur le
    contact principal puis n'importe quel contact actif si aucun RESPONSABLE n'est encore
    affecté (institution toute juste créée). Silencieux si l'institution n'a encore personne à
    notifier : ne bloque jamais l'inscription elle-même."""
    affectation_responsable = AffectationRoleOperationnel.objects.filter(
        institution=institution, role__code="RESPONSABLE", actif=True,
    ).select_related("utilisateur").first()
    responsable = (
        affectation_responsable.utilisateur if affectation_responsable
        else getattr(
            ContactInstitution.objects.filter(institution=institution, actif=True, contact_principal=True).first()
            or ContactInstitution.objects.filter(institution=institution, actif=True).first(),
            "utilisateur", None,
        )
    )
    if responsable is None:
        return

    def _message(identite):
        return (
            f"{identite} souhaite rejoindre la réserve "
            f"« {institution.nom_affichage or institution.nom} »."
        )

    # Même partage que _notifier_creneau_a_valider : la notification est affichée dans la zone
    # active, l'email part à une vraie personne. En démonstration, ni le nom ni l'adresse du
    # candidat n'ont à apparaître à l'écran.
    message_affiche = _message(nom_affichable(candidat, request) or mask_email(candidat.email))
    message = _message(
        f"{candidat.first_name} {candidat.last_name} ({candidat.email})"   # nom-reel-assume: corps d'email
    )
    Notification.objects.create(
        utilisateur=responsable, titre="Nouvelle candidature à la réserve",
        message=message_affiche, environment=get_active_environment(request),
    )
    try:
        send_branded_mail(
            request, institution,
            subject=f"Nouvelle candidature à la réserve {institution.nom_affichage or institution.nom}",
            message=(
                f"Bonjour {responsable.first_name},\n\n{message}\n\n"
                "Vous pouvez examiner cette candidature depuis la page Utilisateurs.\n\n"
                "{signature}"
            ),
            recipient_list=[responsable.email],
            fail_silently=True,
        )
    except Exception as e:
        print(f"Erreur envoi email responsable réserve : {e}")


    #  --------------------------- add by Laura ------------------------------------

class MyTokenObtainPairView(TokenObtainPairView):
    serializer_class = MyTokenObtainPairSerializer
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

class MyTokenRefreshView(TokenRefreshView):
    """Rafraîchir un token ne nécessite qu'un refresh token valide, pas une session déjà authentifiée.

    Une exception depuis le 15/11/2026 : un compte à pouvoir qui n'a pas activé son second
    facteur dans les quinze jours ne renouvelle plus sa session. Sans cela, une session ouverte
    avant l'échéance durerait indéfiniment (le jeton se renouvelle tant qu'il sert), et
    l'obligation ne s'appliquerait jamais à qui ne se déconnecte pas."""
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request, *args, **kwargs):
        from rest_framework_simplejwt.exceptions import TokenError
        from rest_framework_simplejwt.settings import api_settings as reglages_jwt
        from . import connexion

        try:
            identifiant = RefreshToken(request.data.get('refresh') or '')[reglages_jwt.USER_ID_CLAIM]
            utilisateur = User.objects.filter(pk=identifiant, is_active=True).first()
        except (TokenError, KeyError, ValueError, DjangoValidationError):
            utilisateur = None  # jeton invalide : la vue d'origine le refusera proprement
        if utilisateur is not None and not connexion.session_encore_permise(utilisateur):
            return Response(
                {'code': connexion.A_ACTIVER,
                 'detail': "Votre compte doit être protégé par un code de sécurité. Reconnectez-vous."},
                status=status.HTTP_401_UNAUTHORIZED)
        return super().post(request, *args, **kwargs)


class ConservationPiecesView(APIView):
    """La politique de conservation des pièces justificatives, servie à l'interface.

    Demande du 13/11/2026 : afficher le tableau, le texte de loi applicable et le pourquoi
    **sur la page de dépôt et sur la page de validation**. Servie depuis le serveur et non
    recopiée dans deux gabarits Angular, pour une raison de fond : c'est la MÊME table qui
    décide de la destruction du fichier (core/pieces_conformite.py). Deux copies finiraient
    par diverger, et c'est l'écran qui aurait tort — il promettrait une destruction qui
    n'aurait pas lieu.

    Ouverte à tout compte connecté : la politique de conservation n'est pas un secret, c'est
    une information que l'on doit à celui à qui l'on demande une pièce."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from django.conf import settings

        from .conservation_pieces import table

        # `instance_satellite` : sur un satellite, les fichiers sont chiffrés avec une clé
        # LOCALE (voir satellite/installer.sh) et ne remontent pas au central. L'écran de
        # dépôt le dit à celui qui dépose — découvrir après coup que sa pièce n'est visible
        # que sur place, c'est la déposer deux fois.
        return Response({**table(),
                         "instance_satellite": settings.INSTANCE_SATELLITE_LOCALE})


class PieceIdentiteReserveViewSet(viewsets.ModelViewSet):
    """Photos recto/verso de pièce d'identité pour une candidature réserve (voir
    PieceIdentiteReserve) -- chiffrées au repos (core/file_crypto.py), jamais exposées comme URL
    /media/ directe (voir PieceIdentiteReserveSerializer, write_only). Un candidat ne voit/gère
    QUE sa propre pièce ; le responsable de SA réserve peut uniquement la télécharger
    (recto/verso), jamais la lister/modifier celle d'un autre candidat au hasard."""
    queryset = PieceIdentiteReserve.objects.all()
    serializer_class = PieceIdentiteReserveSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        # Jamais toute la table : chacun ne voit que la sienne. Un responsable de réserve
        # télécharge via les actions dédiées ci-dessous (vérification faite là, pas ici) plutôt
        # que par une liste — pas de vue d'ensemble de toutes les pièces d'identité nécessaire
        # pour l'instant (voir le plan, "UI minimale").
        return PieceIdentiteReserve.objects.filter(utilisateur=self.request.user)

    def perform_create(self, serializer):
        # Jamais l'utilisateur fourni par le client -- même garde-fou que RisqueCommunal plus
        # tôt dans ce projet (ne jamais faire confiance à un id de propriétaire envoyé par le
        # client), ici d'autant plus sensible (pièce d'identité).
        serializer.save(utilisateur=self.request.user)

    def _peut_telecharger(self, request, piece):
        if piece.utilisateur_id == request.user.id:
            return True
        if piece.utilisateur.reserve_institution_id is None:
            return False
        return AffectationRoleOperationnel.objects.filter(
            utilisateur=request.user, institution_id=piece.utilisateur.reserve_institution_id,
            role__code="RESPONSABLE", actif=True, environment__in=_zones_des_roles(request),
        ).exists()

    def _telecharger_champ(self, request, pk, champ):
        piece = PieceIdentiteReserve.objects.filter(pk=pk).select_related("utilisateur").first()
        if piece is None:
            return Response(status=404)
        if not self._peut_telecharger(request, piece):
            audit_log(
                request=request, action_code="TELECHARGEMENT", objet_type="PieceIdentiteReserve",
                objet_id=piece.id, commentaire="Accès refusé", succes=False,
            )
            return Response(status=403)
        fichier = getattr(piece, champ)
        if not fichier:
            return Response(status=404)
        audit_log(
            request=request, action_code="TELECHARGEMENT", objet_type="PieceIdentiteReserve",
            objet_id=piece.id, commentaire=champ,
        )
        # .open("rb") (PAS fichier.path/open() direct, voir le docstring d'EncryptedFileSystemStorage) :
        # c'est ce qui passe par le storage et déchiffre à la volée. Scellé pour le coffre
        # (core/coffre.py) : le coffre ne rend la clé du fichier que dans ce contexte, au nom de
        # l'appelant et sous son plafond de fichiers.
        from . import coffre
        with coffre.contexte(request, f"Pièce d'identité : {champ}", piece.id):
            return FileResponse(fichier.open("rb"))

    @action(detail=True, methods=["get"], url_path="telecharger-recto")
    def telecharger_recto(self, request, pk=None):
        return self._telecharger_champ(request, pk, "permis_recto")

    @action(detail=True, methods=["get"], url_path="telecharger-verso")
    def telecharger_verso(self, request, pk=None):
        return self._telecharger_champ(request, pk, "permis_verso")

    # ── Vérifier, consigner, détruire (13/11/2026) ─────────────────────────────────────
    #
    # Jusqu'ici ce modèle n'avait aucune décision : la pièce arrivait, et restait. Le
    # responsable de réserve pouvait la télécharger sans jamais pouvoir dire « c'est bon ».
    # Conséquence : la seule issue possible pour un permis déposé était d'être conservé
    # indéfiniment, exactement l'inverse de la politique annoncée (régime « vérifier puis
    # détruire », core/conservation_pieces.py).

    def _piece_a_instruire(self, request, pk):
        """La pièce et le droit de l'instruire, ou une réponse d'erreur.

        Le droit d'instruire est le même que le droit de consulter : on ne valide pas une
        pièce qu'on n'a pas pu regarder. Et jamais la sienne."""
        piece = (PieceIdentiteReserve.objects.filter(pk=pk)
                 .select_related("utilisateur").first())
        if piece is None:
            return None, Response(status=404)
        if not self._peut_telecharger(request, piece):
            return None, Response(status=403)
        if piece.utilisateur_id == request.user.id:
            return None, Response(
                {"error": "Vous ne pouvez pas valider votre propre pièce."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return piece, None

    @action(detail=True, methods=["post"])
    def verifier(self, request, pk=None):
        """Consigne le contrôle, puis DÉTRUIT les images.

        `valable_jusqu_au` est relevé sur la pièce au moment du contrôle : c'est ce qui permet
        de redemander un document à jour plus tard sans en avoir gardé la copie. C'est
        d'ailleurs toute l'idée — la trace remplace la photocopie, elle ne la complète pas."""
        from .pieces_conformite import supprimer_fichier

        piece, refus = self._piece_a_instruire(request, pk)
        if refus is not None:
            return refus

        piece.statut = StatutQualification.VERIFIEE
        piece.verifie_par = request.user
        piece.verifie_le = timezone.now()
        piece.motif_refus = ""
        echeance = request.data.get("valable_jusqu_au")
        if echeance:
            piece.valable_jusqu_au = echeance
        piece.save(update_fields=["statut", "verifie_par", "verifie_le", "motif_refus",
                                  "valable_jusqu_au"])
        audit_log(
            request=request, action_code="MODIFICATION",
            objet_type="PieceIdentiteReserve", objet_id=piece.id,
            commentaire="Pièce vérifiée ; images détruites dans la foulée.",
        )
        for champ in ("permis_recto", "permis_verso"):
            supprimer_fichier(piece, champ)
        piece.refresh_from_db()
        return Response(self.get_serializer(piece).data)

    @action(detail=True, methods=["post"])
    def refuser(self, request, pk=None):
        """Refuse la pièce avec un motif obligatoire, et détruit les images.

        Le motif est la seule chose qui rende le refus actionnable : sans lui, la personne
        redéposera la même photo floue."""
        from .pieces_conformite import supprimer_fichier

        piece, refus = self._piece_a_instruire(request, pk)
        if refus is not None:
            return refus

        motif = (request.data.get("motif") or "").strip()
        if not motif:
            return Response(
                {"error": "Un motif est requis : sans lui, la personne ne saura pas quoi "
                          "corriger et redéposera la même pièce."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        piece.statut = StatutQualification.REFUSEE
        piece.verifie_par = request.user
        piece.verifie_le = timezone.now()
        piece.motif_refus = motif
        piece.save(update_fields=["statut", "verifie_par", "verifie_le", "motif_refus"])
        audit_log(
            request=request, action_code="MODIFICATION",
            objet_type="PieceIdentiteReserve", objet_id=piece.id,
            commentaire=f"Pièce refusée : {motif}",
        )
        for champ in ("permis_recto", "permis_verso"):
            supprimer_fichier(piece, champ)
        piece.refresh_from_db()
        return Response(self.get_serializer(piece).data)

    @action(detail=False, methods=["get"], url_path="a-instruire")
    def a_instruire(self, request):
        """Les pièces en attente de décision dans la réserve dont j'ai la charge.

        Sans cette liste, la validation était inatteignable : le responsable aurait dû
        connaître l'identifiant de la pièce pour la télécharger. Une politique de destruction
        qui dépend d'une validation que personne ne peut déclencher ne s'applique jamais."""
        institutions = AffectationRoleOperationnel.objects.filter(
            utilisateur=request.user, role__code="RESPONSABLE", actif=True,
            environment__in=_zones_des_roles(request),
        ).values_list("institution_id", flat=True)
        if not institutions:
            return Response([])
        pieces = (PieceIdentiteReserve.objects
                  .filter(utilisateur__reserve_institution_id__in=list(institutions),
                          statut=StatutQualification.DECLAREE)
                  .select_related("utilisateur", "verifie_par")
                  .order_by("date_depot"))
        return Response(self.get_serializer(pieces, many=True).data)


class DefiInscriptionView(APIView):
    """GET /api/inscription/defi/ -- le calcul que le navigateur (ou l'application) doit faire
    avant de créer un compte. Voir core/defi_inscription.py : rien à lire ni à résoudre pour
    la personne, et un niveau qui monte avec les signaux d'un robot."""
    permission_classes = [AllowAny]

    def get(self, request):
        from . import defi_inscription

        if defi_inscription.plafond_atteint(request):
            return Response(
                {"code": defi_inscription.TROP_DE_DEMANDES,
                 "detail": "Trop d'inscriptions depuis ce réseau. Réessayez dans une heure."},
                status=status.HTTP_429_TOO_MANY_REQUESTS)
        return Response(defi_inscription.emettre(request))


class RegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = UserSerializer # Ajoute la logique de mot de passe dans le serializer
    permission_classes = [permissions.AllowAny]

    def create(self, request, *args, **kwargs):
        """Le contrôle anti-robot passe AVANT toute validation : un robot ne doit ni apprendre
        qu'une adresse est déjà inscrite, ni faire partir un e-mail, sans avoir payé le calcul."""
        refus = refus_anti_robot(request)
        if refus is not None:
            return refus
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        user = serializer.save()
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="User",
            objet_id=user.id,
            commentaire=f"Création de compte : {user.email}",
        )

        # Case "Je souhaite rejoindre la réserve" (voir User.souhaite_rejoindre_reserve,
        # Institution.reserve_active) -- résolu depuis le Host de CETTE requête d'inscription,
        # pas depuis une institution déjà connue de l'utilisateur (il n'en a pas encore). Exige
        # reserve_active=True : cocher la case sur le site généraliste assista-crise.fr (qui ne
        # résout aucune institution) ne fait jamais rien, la case n'y est de toute façon pas
        # affichée côté frontend (voir register.component.ts).
        #
        # TRAITÉ AVANT L'EMAIL, et c'est l'ordre qui compte : l'email de bienvenue mentionne la
        # candidature quand il y en a une (voir envoyer_email_creation_compte). Dans l'ordre
        # inverse — celui d'avant le 28/10/2026 — reserve_institution n'était pas encore posée
        # au moment de l'envoi, et la personne recevait un accusé muet sur le seul point qui
        # l'intéressait.
        if user.souhaite_rejoindre_reserve:
            institution = resolve_institution_branding(self.request)
            if institution is not None and institution.reserve_active:
                user.reserve_institution = institution
                user.save(update_fields=["reserve_institution"])
                # Une vraie candidature (15/12/2026) : le bureau la trouve dans Membres ›
                # Candidatures, où il accepte ou refuse. Avant, seul un message renvoyait vers
                # « la page Utilisateurs », où rien ne permettait de la traiter.
                from .institution_attachment import filtre_associatif
                from .recrutement_association import demander_a_rejoindre, prevenir_bureau
                if Institution.objects.filter(filtre_associatif("type__code"), pk=institution.pk).exists():
                    candidature, creee = demander_a_rejoindre(institution, user)
                    if creee:
                        prevenir_bureau(candidature, request=self.request)
                else:
                    _notifier_responsable_reserve(user, institution, self.request)

        # Le lien d'activation part d'ici -- c'est CE chemin que le formulaire public appelle
        # (voir envoyer_email_creation_compte pour l'historique des deux inscriptions divergentes).
        envoyer_email_creation_compte(self.request, user)

class InstitutionValidationView(generics.GenericAPIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request, *args, **kwargs):
        email = request.data.get("email", "")
        institution_name = request.data.get("institution_name", "")
        institution_type = request.data.get("institution_type", "")
        commune_name = request.data.get("commune_name", "")
        commune_code = request.data.get("commune_code", "")

        valid, message, details = InstitutionEmailValidator.validate_institution_account(
            email=email,
            institution_name=institution_name,
            institution_type=institution_type,
            commune_name=commune_name,
            commune_code=commune_code,
        )

        return Response({
            "valid": valid,
            "message": message,
            "details": details,
        }, status=status.HTTP_200_OK if valid else status.HTTP_400_BAD_REQUEST)

class AccountActivationView(generics.GenericAPIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get(self, request, uidb64, token, *args, **kwargs):
        user = get_user_from_magic_link(uidb64, token, "activate-account")
        if not user:
            return Response({'error': 'Lien invalide ou expiré'}, status=status.HTTP_400_BAD_REQUEST)

        already_enabled = user.enabled

        user.enabled = True
        user.is_active = True
        user.save(update_fields=['enabled', 'is_active'])

        # La RECHERCHE d'institution (domaine connu, puis annuaire officiel) se fait ici, une
        # fois la possession de la boîte mail prouvée par ce clic — jamais à la simple
        # inscription. Le RATTACHEMENT effectif (ContactInstitution + rôle), lui, n'a plus lieu
        # automatiquement : l'utilisateur le confirme explicitement ensuite (voir
        # UserViewSet.institution_suggestion/confirmer_institution/creer_mon_institution),
        # avec le rôle de son choix plutôt qu'un rôle deviné. Idempotent (find_... ne modifie
        # rien côté utilisateur) : un second clic ne duplique rien.
        # Compte déjà rattaché à la création (invitation, lien d'un message d'activation de PCS) :
        # rien à chercher, et pas d'alerte « sans institution » (05/12/2026).
        if not already_enabled and getattr(user, 'type', None) == UserRole.LOCAL_AUTHORITY and not user.institution_id:
            matched_institution = find_institution_for_pending_user(user, request)
            audit_log(
                request=request,
                action_code="CONNEXION",
                objet_type="User",
                objet_id=user.id,
                commentaire=f"Activation de compte confirmée par email : {user.email}",
            )
            # Le compte est activé dans tous les cas (la possession de la boîte mail est
            # prouvée). S'il n'a pu être rapproché d'aucune institution automatiquement (ni
            # domaine déjà connu, ni correspondance dans l'annuaire officiel), la personne se
            # verra proposer de créer elle-même son institution (voir creer_mon_institution) —
            # mais contact@ est notifié dans tous les cas, en filet de sécurité si elle
            # n'achève jamais cette étape.
            if matched_institution is None:
                try:
                    send_mail_logged(
                        request,
                        subject="Compte mairie activé sans institution rattachée",
                        message=(
                            f"Bonjour,\n\n"
                            f"Un compte mairie a confirmé son email mais n'a pu être rattaché "
                            f"automatiquement à aucune institution (ni domaine connu, ni "
                            f"correspondance dans l'annuaire officiel).\n\n"
                            f"- Nom : {user.first_name} {user.last_name}\n"
                            f"- Email : {user.email}\n\n"
                            "Un rattachement manuel à l'institution correcte est nécessaire."
                        ),
                        from_email=None,
                        recipient_list=['contact@assista-crise.fr'],
                        fail_silently=False,
                    )
                except Exception as e:
                    print(f"Erreur envoi email rattachement manuel : {e}")

        return _session_par_lien(request, user, 'Compte activé avec succès')

    # POST : le même lien, accompagné du code de sécurité d'un compte protégé. Un lien
    # d'activation reste valable sept jours et rouvre une session à chaque clic : c'est un
    # lien magique sous un autre nom, il suit la même règle.
    post = get


def _session_par_lien(request, user, message):
    """Réponse d'une connexion par lien reçu par e-mail (lien magique, lien d'activation).

    Passe par `core/connexion.py`, seul endroit qui délivre une session : si le compte est
    protégé par un second facteur, le lien ne suffit pas, il faut aussi le code (401
    `CODE_REQUIS`, puis le même lien en POST avec `code`). Avant le 15/11/2026 ces deux liens
    fabriquaient leurs jetons eux-mêmes : lire la boîte aux lettres de quelqu'un suffisait."""
    from . import connexion

    session = connexion.ouvrir_session_par_lien(
        request, user,
        code=str(request.data.get('code') or '') if request.method == 'POST' else '',
        appareil=str(request.data.get('appareil') or '') if request.method == 'POST' else '',
        mot_de_passe=str(request.data.get('mot_de_passe') or '') if request.method == 'POST' else '',
    )
    # Le lien a servi : la dernière connexion change, il ne servira plus (23/12/2026).
    from django.contrib.auth.models import update_last_login
    update_last_login(None, user)
    return Response({
        'user': session['user'],
        'token': session['access'],
        'refresh': session['refresh'],
        'appareil': session['appareil'],
        'message': message,
    }, status=status.HTTP_200_OK)


class MagicLoginView(generics.GenericAPIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get(self, request, uidb64, token, *args, **kwargs):
        user = get_user_from_magic_link(uidb64, token, "magic-login")
        if not user or not user.enabled:
            return Response({'error': 'Lien invalide ou expiré'}, status=status.HTTP_400_BAD_REQUEST)

        user.enabled = True
        user.is_active = True
        user.save(update_fields=['enabled', 'is_active'])

        return _session_par_lien(request, user, 'Connexion réussie sans mot de passe')

    # POST : le même lien, accompagné du code de sécurité d'un compte protégé.
    post = get


class UserMeView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        return self.request.user


class InstitutionActiveView(APIView):
    """Pour quelle institution je travaille en ce moment, et comment en changer.

    Demande de Sylvain du 13/11/2026 : « un utilisateur peut être membre de plusieurs
    institutions. Une mairie et une asso. » L'appartenance vit dans `ContactInstitution` (une
    ligne par institution) ; `User.institution` n'est qu'un **contexte**, et il était posé au
    PREMIER rattachement sans jamais pouvoir changer. Un agent de mairie également adhérent
    d'une association voyait donc son périmètre territorial dépendre de l'ordre de ses
    inscriptions — un ordre que personne ne connaît et que rien n'affiche.

    GET rend les institutions où l'on est membre actif et celle qui est active.
    POST bascule, APRÈS vérification de l'appartenance : ce champ décide d'un périmètre
    territorial (voir core/zone_scoping.py), donc accepter un identifiant sans contrôle
    reviendrait à laisser quiconque s'attribuer la zone de n'importe quelle institution.
    """

    permission_classes = [permissions.IsAuthenticated]

    def _etat(self, request):
        from .institution_courante import institutions_de

        from .delegation_gestion import (
            contexte_delegue, delegation_pour, utilisateur_en_export_seul,
        )

        institutions = institutions_de(request.user)
        membre_de = set(ContactInstitution.objects.filter(utilisateur=request.user, actif=True)
                        .values_list("institution_id", flat=True))
        en_cours = contexte_delegue(request)

        def par_delegation(i):
            if i.id in membre_de:
                return None
            d = delegation_pour(request.user, i)
            return {"aasc": d.aasc.nom_affichage or d.aasc.nom} if d else None

        return {
            "active": str(request.user.institution_id) if request.user.institution_id else None,
            "institutions": [
                {"id": str(i.id), "nom": i.nom,
                 "nom_affichage": i.nom_affichage or i.nom,
                 "type_libelle": i.type.libelle if i.type_id else "",
                 # Agir pour cette collectivité par délégation de gestion (21/11/2026).
                 "par_delegation": par_delegation(i)}
                for i in institutions
            ],
            # Bandeau permanent de l'administration : « vous agissez pour la mairie de X, par
            # délégation à <AASC> », et page unique d'export quand la convention est rompue.
            "delegation_en_cours": None if en_cours is None else {
                "id": str(en_cours.id),
                "collectivite": en_cours.collectivite.nom,
                "aasc": en_cours.aasc.nom_affichage or en_cours.aasc.nom,
            },
            "export_seul": utilisateur_en_export_seul(request.user),
        }

    def get(self, request):
        return Response(self._etat(request))

    def post(self, request):
        from .institution_courante import definir_institution_active

        institution, erreur = definir_institution_active(
            request.user, request.data.get("institution"))
        if erreur:
            return Response({"error": erreur}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="User",
            objet_id=request.user.id,
            commentaire=f"Contexte de travail basculé sur « {institution.nom} ».",
        )
        return Response(self._etat(request))

class PerimetreAdminView(APIView):
    """GET /api/me/perimetre/ : ce que l'appelant regarde, et pour un administrateur ce qu'il
    peut choisir de regarder -- alimente le sélecteur de la barre du haut (voir
    core/perimetre_admin.py). Le choix lui-même ne s'enregistre nulle part : le navigateur le
    transmet à chaque requête dans l'en-tête `X-Perimetre`.

    La liste des institutions n'est rendue qu'à un administrateur, et toujours entière : c'est
    le seul endroit où le périmètre choisi ne doit pas s'appliquer, sans quoi on ne pourrait
    plus en sortir. `?q=` la restreint par le nom."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from . import perimetre_admin

        try:
            etat = perimetre_admin.etat(request)
        except ValidationError:
            # Le choix gardé par le navigateur ne désigne plus rien (institution supprimée) :
            # on le DIT, pour que l'écran revienne à « mon institution » au lieu de rester
            # bloqué sur une erreur à chaque page.
            etat = {"administrateur": True, "mode": "INVALIDE", "institution": None}
        mienne = getattr(request.user, "institution", None)
        etat["mienne"] = ({"id": str(mienne.id), "nom": mienne.nom_affichage or mienne.nom}
                          if mienne is not None else None)
        etat["institutions"] = []
        if etat["administrateur"]:
            # 23/11/2026 : la liste entière était coupée à 500 (plus de 550 institutions après
            # l'amorçage de la Gironde) -- les dernières par ordre alphabétique n'y figuraient
            # jamais. Le sélecteur cherche désormais : quelques lettres du nom, de la commune ou
            # du code postal, et 50 résultats au plus. Sans recherche, rien n'est envoyé.
            recherche = (request.query_params.get("q") or "").strip()
            if len(recherche) >= 2:
                institutions = Institution.objects.filter(actif=True, environment=get_active_environment(request)).filter(
                    Q(nom__icontains=recherche) | Q(nom_affichage__icontains=recherche)
                    | Q(commune_nom__icontains=recherche) | Q(commune_code_postal__startswith=recherche))
                etat["institutions"] = [
                    {"id": str(i.id), "nom": i.nom_affichage or i.nom,
                     "type_libelle": i.type.libelle if i.type_id else "",
                     "code_postal": i.commune_code_postal or "", "commune": i.commune_nom or ""}
                    for i in institutions.select_related("type").order_by("nom")[:50]
                ]
        institution = etat.get("institution")
        if institution:
            regardee = Institution.objects.filter(pk=institution["id"]).first()
            if regardee is not None:
                institution["code_postal"] = regardee.commune_code_postal or ""
        return Response(etat)


class ChangePasswordView(generics.UpdateAPIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        user = request.user
        old_password = request.data.get("old_password")
        new_password = request.data.get("new_password")
        if not user.check_password(old_password):
            return Response({"error": "Ancien mot de passe incorrect"}, status=status.HTTP_400_BAD_REQUEST)
        erreur = mot_de_passe_refuse(new_password, user)
        if erreur:
            return Response({"error": erreur}, status=status.HTTP_400_BAD_REQUEST)
        user.set_password(new_password)
        user.save()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordResetRequestView(generics.GenericAPIView):
    """Libre-service : un utilisateur qui a oublié son mot de passe saisit son email et reçoit
    un lien (même mécanique que UserViewSet.send_password_reset, jusque-là réservée aux
    administrateurs). Complète ce mécanisme sans le remplacer -- un admin peut toujours
    déclencher un envoi depuis la page de gestion des utilisateurs.

    Réponse strictement identique que l'email corresponde à un compte ou non : ne jamais
    révéler par ce endpoint si une adresse est inscrite (énumération de comptes), y compris en
    cas de compte désactivé -- indiscernable ici d'une adresse inconnue."""

    permission_classes = [permissions.AllowAny]

    GENERIC_RESPONSE = {
        'message': "Si un compte existe avec cette adresse, un email de réinitialisation vient d'être envoyé."
    }

    def post(self, request, *args, **kwargs):
        email = (request.data.get('email') or '').strip()
        if not email:
            return Response({'error': "L'adresse email est requise."}, status=status.HTTP_400_BAD_REQUEST)

        # Cinq demandes par jour et par adresse, puis un délai croissant — en silence, avec la
        # même réponse : le proxy ne limitait pas ce point d'entrée, et rien n'empêchait
        # d'inonder la boîte de quelqu'un de liens de réinitialisation.
        from . import frein_connexion as frein
        compteur = frein.cle("reinitialisation", email)
        if frein.attente(compteur):
            return Response(self.GENERIC_RESPONSE, status=status.HTTP_200_OK)
        frein.echec(compteur)

        user = User.objects.filter(email_bidx=blind_index(email), is_active=True).first()
        if user:
            reset_link = build_magic_link(request, user, "reset-password")
            # Même raisonnement que UserViewSet.send_password_reset : user.institution est une
            # FK réelle déjà rattachée, pas de résolution spéculative.
            #
            # `send_modele_mail` et non sa variante `_env_aware` : ce message est un email de
            # CYCLE DE VIE de compte, hors du périmètre du redirect DEMO (voir la docstring de
            # send_mail_env_aware) — rediriger un lien de réinitialisation vers le compte qui
            # consulte la démonstration le priverait de son propre lien.
            send_modele_mail(
                request, user.institution, "MOT_DE_PASSE_OUBLIE",
                {
                # nom-reel-assume: le message est adressé au TITULAIRE du compte. Un
                # pseudonyme lui enverrait un courrier au nom de quelqu'un d'autre.
                    "PRENOM": user.first_name,
                    "NOM": user.last_name,
                    "LIEN_REINITIALISATION": reset_link,
                },
                recipient_list=[user.email],
                fail_silently=False,
            )
            audit_log(
                request=request,
                action_code="MODIFICATION",
                objet_type="User",
                objet_id=user.id,
                commentaire=f"Lien de réinitialisation de mot de passe demandé en libre-service : {user.email}",
            )

        return Response(self.GENERIC_RESPONSE, status=status.HTTP_200_OK)


class PasswordResetConfirmView(generics.GenericAPIView):
    """Consomme le lien envoyé par UserViewSet.send_password_reset : contrairement à
    ChangePasswordView, ne requiert pas de connaître l'ancien mot de passe — la preuve de
    possession de la boîte mail (via le token signé) en tient lieu."""

    permission_classes = [permissions.AllowAny]

    def post(self, request, uidb64, token, *args, **kwargs):
        user = get_user_from_magic_link(uidb64, token, "reset-password")
        if not user:
            return Response({'error': 'Lien invalide ou expiré'}, status=status.HTTP_400_BAD_REQUEST)

        new_password = request.data.get('new_password')
        erreur = mot_de_passe_refuse(new_password, user)
        if erreur:
            return Response({'error': erreur}, status=status.HTTP_400_BAD_REQUEST)

        user.set_password(new_password)
        user.save(update_fields=['password'])
        # On réinitialise souvent parce qu'on craint un accès : les sessions ouvertes s'arrêtent.
        from .views_application import _revoquer_sessions
        _revoquer_sessions(user)

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="User",
            objet_id=user.id,
            commentaire=f"Mot de passe réinitialisé via lien email : {user.email}",
        )

        return Response(status=status.HTTP_204_NO_CONTENT)


class DefinirMonMotDePasseView(generics.GenericAPIView):
    """Choisir ou changer son mot de passe sans connaître l'ancien.

    **Distinct de `ChangePasswordView`**, qui exige l'ancien mot de passe : un compte créé par
    import n'en a aucun (`create_user(password=None)` pose un mot de passe inutilisable), et
    cette vue-là lui est donc inaccessible — il ne pourrait jamais s'en donner un.

    Pas une faille : l'appelant est déjà authentifié. Il l'est par son lien magique, dont la
    possession prouve l'accès à la boîte mail — exactement ce que prouverait « mot de passe
    oublié ». Exiger un ancien mot de passe qui n'existe pas ne protégerait personne et
    bloquerait tout le monde.

    **Le mot de passe est complémentaire du lien magique**, jamais un remplacement : en poser
    un n'empêche pas de continuer à se connecter par email (décision de Sylvain)."""

    permission_classes = [permissions.IsAuthenticated]
    # Sérialiseur vide : cette vue lit un seul champ du corps et n'a rien à rendre en écriture.
    # Déclaré quand même parce que drf-spectacular en a besoin pour documenter l'endpoint.
    serializer_class = MotDePasseChoisiSerializer

    def post(self, request):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError

        nouveau = request.data.get('nouveau_mot_de_passe') or ''
        if not nouveau:
            return Response({"error": "Le mot de passe est requis."},
                            status=status.HTTP_400_BAD_REQUEST)

        # Les messages de Django sont déjà traduits et disent QUOI corriger (« trop court »,
        # « trop courant ») : les remplacer par « mot de passe invalide » ferait perdre la
        # seule information utile.
        erreur = mot_de_passe_refuse(nouveau, request.user)
        if erreur:
            return Response({"error": erreur}, status=status.HTTP_400_BAD_REQUEST)

        avait_un_mot_de_passe = request.user.has_usable_password()
        request.user.set_password(nouveau)
        request.user.save(update_fields=['password'])

        audit_log(
            request=request, action_code="MODIFICATION", objet_type="User",
            objet_id=request.user.id,
            commentaire=("Mot de passe modifié par son titulaire."
                         if avait_un_mot_de_passe
                         else "Mot de passe choisi pour la première fois par son titulaire."),
        )
        return Response({
            "message": "Mot de passe enregistré. Vous pouvez désormais vous connecter avec "
                       "votre email et ce mot de passe, ou continuer à utiliser le lien reçu "
                       "par email.",
        })
