# Institutions, contacts, rôles opérationnels, délégations, disponibilités.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.decorators import action
from rest_framework import viewsets, status, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django_filters import rest_framework as filters
from rest_framework.filters import OrderingFilter, SearchFilter
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from . import role_crise
from .audit import audit_log
from .institution_attachment import (
    grant_institution_and_demo_access,
    _get_or_create_contact_institution,
)
from .perimetre_admin import (
    admin_sans_filtre,
    est_administrateur as _est_administrateur_plateforme,
    institution_regardee,
    institutions_visibles,
)
from .permissions import (
    administre,
    est_administrateur_reel,
    IsAdministrateurReelOuLecture,
    IsInstitutionalActor,
    IsInstitutionalActorOrBureau,
    IsInstitutionMemberOrAdministrator,
    INSTITUTIONAL_TYPES,
    DenyInDemo,
    get_active_environment,
    get_effective_role,
    nom_affichable,
)
from .pagination import OptionalPageNumberPagination, InstitutionPagination
from .zone_scoping import SECTEUR_CHAMP_PAR_NIVEAU, viewer_zone_code
from .views_socle import (
    _sans_matrix,
    EnvironmentScopedViewSetMixin,
    _appartient_a_institution,
    _institution_est_autorite_locale,
)
from .liens_comptes import MOT_DE_PASSE_REFUSE, send_institution_account_email
from .crypto_fields import blind_index
from .models import (
    CampagneDisponibilite,
    Environment,
    UserRole,
    InstitutionType,
    Institution,
    RoleOperationnel,
    InstitutionCompetence,
    AffectationRoleOperationnel,
    DelegationCompetence,
    DisponibiliteOperationnelle,
    ContactInstitution,
    InstitutionDomaine,
    User,
    Team,
    ConfigurationEnvoiInstitution,
    SalonMatrixInstitution,
    TypeSalonInstitution,
)
from .serializers import (
    ConfigurationEnvoiInstitutionSerializer,
    InstitutionTypeSerializer,
    InstitutionSerializer,
    RoleOperationnelSerializer,
    InstitutionCompetenceSerializer,
    AffectationRoleOperationnelSerializer,
    DelegationCompetenceSerializer,
    DisponibiliteOperationnelleSerializer,
    ContactInstitutionSerializer,
    InstitutionDomaineSerializer,
    SalonMatrixInstitutionSerializer,
)


#: Invitations d'institution qu'un compte peut envoyer par jour (un courriel chacune).
INVITATIONS_INSTITUTION_PAR_JOUR = 20


def _ce_qui_partirait_avec(instance, sans=()):
    """Ce qu'une suppression emporterait en cascade (23/12/2026) : `{libellé du modèle: nombre}`,
    hors l'objet lui-même et les modèles de `sans`. Une clé protégée compte aussi : mieux vaut
    un refus qui dit quoi qu'une erreur 500. Ne comptent jamais : la trace d'audit (elle reste,
    détachée) et le salon Matrix, créés d'office avec l'objet."""
    from collections import Counter
    from django.db import router
    from django.db.models.deletion import Collector, ProtectedError, RestrictedError
    from .models import AuditLog, SalonMatrixInstitution

    sans = tuple(sans) + (AuditLog, SalonMatrixInstitution)
    compte = Counter()
    collecteur = Collector(using=router.db_for_write(type(instance)))
    try:
        collecteur.collect([instance])
    except (ProtectedError, RestrictedError) as retenu:
        for objet in getattr(retenu, "protected_objects", None) or getattr(retenu, "restricted_objects", None) or []:
            compte[type(objet)._meta.verbose_name_plural] += 1
        return dict(compte) or {"éléments protégés": 1}
    for modele, objets in collecteur.data.items():
        if modele in sans:
            continue
        nombre = len([o for o in objets if not (modele is type(instance) and o.pk == instance.pk)])
        if nombre:
            compte[modele._meta.verbose_name_plural] += nombre
    for lot in collecteur.fast_deletes:
        if lot.model in sans:
            continue
        nombre = lot.count()
        if nombre:
            compte[lot.model._meta.verbose_name_plural] += nombre
    # Ce qui ne partirait pas mais resterait orphelin (clé remise à vide) : un dossier sans sa
    # crise, une trace sans son institution.
    for (champ, _valeur), lots in getattr(collecteur, "field_updates", {}).items():
        if champ.model in sans:
            continue
        for lot in lots:
            nombre = lot.count() if hasattr(lot, "count") and not isinstance(lot, (list, tuple, set)) else len(lot)
            if nombre:
                compte[champ.model._meta.verbose_name_plural] += nombre
    return dict(compte)


def _dire_ce_qui_reste(reste) -> str:
    principaux = sorted(reste.items(), key=lambda paire: -paire[1])[:6]
    return ", ".join(f"{nombre} {libelle}" for libelle, nombre in principaux)



class InstitutionTypeViewSet(
    viewsets.ModelViewSet
):

    queryset = (
        InstitutionType.objects.all()
    )

    serializer_class = (
        InstitutionTypeSerializer
    )

    def get_permissions(self):
        # list/retrieve doivent rester accessibles sans compte : le formulaire d'inscription
        # public (register.component) en a besoin pour peupler son sélecteur de type
        # d'institution avant même que le visiteur ait un compte — comme InformationTypeViewSet
        # pour les formulaires publics équivalents. Écriture inchangée (défaut IsAuthenticated).
        if self.action in ('list', 'retrieve'):
            return [AllowAny()]
        # Référentiel commun à toute la plateforme et aux deux zones : jusqu'au 22/12/2026 tout
        # compte connecté pouvait le modifier (vider les formulaires publics, par exemple).
        return [IsAdministrateurReelOuLecture()]

    def perform_create(self, serializer):
        institution_type = serializer.save()
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="InstitutionType",
            objet_id=institution_type.id,
            commentaire=f"Création type d'institution : {institution_type.libelle}",
        )

    def perform_destroy(self, instance):
        # Institution.type est en PROTECT : la suppression d'un type encore utilisé
        # lève ProtectedError (erreur 500 non gérée) au lieu d'un message exploitable.
        # On renvoie plutôt un 400 indiquant combien d'institutions le référencent
        # encore, pour guider une réaffectation avant suppression.
        nb_institutions = instance.institutions.count()
        if nb_institutions:
            raise ValidationError(
                f"Impossible de supprimer le type « {instance.libelle} » : "
                f"{nb_institutions} institution(s) l'utilisent encore. "
                "Réaffectez-les à un autre type avant de le supprimer."
            )
        instance.delete()

def _est_membre_bureau(utilisateur, institution):
    """Membre du bureau de CETTE institution. Un administrateur de la plateforme l'est aussi :
    c'est le recours documenté quand un bureau a perdu ses accès (voir visibilite_membres)."""
    if getattr(utilisateur, "type", None) == UserRole.ADMINISTRATOR:
        return True
    return ContactInstitution.objects.filter(
        utilisateur=utilisateur, institution=institution, actif=True, membre_bureau=True,
    ).exists()


class InstitutionViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):

    # InstitutionSerializer déréférence type (FK) pour chaque institution. order_by('nom') :
    # requis pour une pagination stable (désormais toujours active, voir InstitutionPagination)
    # — sans ordre explicite, DRF pagine sur un ordre de résultats non garanti par Postgres, ce
    # qui peut dupliquer ou sauter des lignes d'une page à l'autre.
    queryset = (
        Institution.objects.select_related('type').prefetch_related('salons_matrix').order_by('nom')
    )

    serializer_class = (
        InstitutionSerializer
    )

    pagination_class = InstitutionPagination

    def get_permissions(self):
        # Avant ce correctif, update/partial_update/destroy n'avaient aucune restriction
        # (n'importe quel compte authentifié pouvait modifier ou supprimer l'institution de
        # n'importe qui d'autre) — vérifié en le reproduisant.
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsInstitutionMemberOrAdministrator()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        """Règle à sens unique (voir plan zone de démo) : les vraies institutions (PROD)
        restent visibles en DEMO pour permettre de s'appuyer sur les vraies mairies/
        associations dans une démonstration, mais une institution créée en DEMO ne doit
        jamais apparaître en PROD."""
        # Depuis self.queryset (pas Institution.objects.* directement) pour conserver le
        # select_related de la classe.
        base = self.queryset
        environment = get_active_environment(self.request)
        if environment == Environment.DEMO:
            qs = base.filter(environment__in=[Environment.PROD, Environment.DEMO])
        else:
            qs = base.filter(environment=Environment.PROD)

        if self.action != 'list':
            # retrieve reste ouvert (même patron que Team/Dossier/PointOperationnel) : accéder
            # à une institution précise déjà connue (ex: profil affiché dans le cadre d'une
            # crise partagée) n'est pas un vecteur de découverte, contrairement à la liste.
            return qs
        if admin_sans_filtre(self.request, self):
            return qs
        if environment == Environment.DEMO:
            # Bac à sable : la restriction "chez moi + ma zone" ci-dessous protège la
            # confidentialité des VRAIES institutions les unes envers les autres en PROD — enjeu
            # qui disparaît en DEMO dès lors que les champs identifiants (email/téléphone) sont
            # masqués à l'affichage (voir InstitutionSerializer.to_representation). Explorer
            # librement les vraies institutions fait partie de l'usage prévu d'une démonstration
            # (voir aussi ContactInstitutionViewSet, même règle pour les contacts rattachés).
            return qs

        # AVANT ce correctif, list ne filtrait QUE par environnement : n'importe quel compte
        # authentifié listait TOUTES les institutions de la plateforme. Désormais "chez moi"
        # (ma propre institution, même si sa zone n'est pas résolvable) + "ma zone" — jamais la
        # liste complète, sauf ADMIN. Comparaison directe (pas filter_queryset_to_viewer_zone,
        # dont le .none() par défaut masquerait aussi "chez moi" quand la zone n'est pas
        # résolvable) pour ne jamais comparer un champ de secteur à None (Q(champ=None)
        # matcherait toute institution où ce champ est NULL en base, une fuite, pas juste "moi").
        # « Chez moi » : la sienne, ou pour un administrateur celle qu'il regarde.
        regardee = institution_regardee(self.request)
        own_institution_id = regardee.id if regardee is not None else None
        condition = Q(pk=own_institution_id) if own_institution_id else Q(pk=None)
        # Plus celles où il est membre actif (16/12/2026) : un bureau d'association dont le
        # compte est rattaché ailleurs retrouve la sienne sur la page Membres.
        condition |= Q(pk__in=ContactInstitution.objects.filter(
            utilisateur=self.request.user, actif=True).values('institution_id'))
        zone = viewer_zone_code(self.request)
        if zone is not None:
            niveau, code = zone
            if niveau == "national":
                return qs
            champ = SECTEUR_CHAMP_PAR_NIVEAU.get(niveau)
            if champ and code:
                condition = condition | Q(**{champ: code})
        return qs.filter(condition)

    def perform_create(self, serializer):
        """Crée l'institution SOUS celle du compte appelant.

        Règle du 12/11/2026 (voir `core/creation_institution.py`) : une collectivité crée ses
        satellites — CCAS, médiathèque, régie — et une association ses échelons, mais personne
        d'autre qu'un administrateur ne crée une institution de plein exercice. La mère est
        posée d'office et n'est pas demandée : l'appelant n'a pas le choix de la mettre
        ailleurs."""
        from .creation_institution import (
            CreationRefusee, creer_equipe_fille, institution_mere, verifier_creation,
        )

        est_admin = est_administrateur_reel(self.request)
        mere = institution_mere(self.request.user)
        try:
            verifier_creation(self.request.user, est_admin,
                              serializer.validated_data.get("type"), mere)
        except CreationRefusee as refus:
            raise ValidationError({"error": str(refus)})

        # Un administrateur peut rattacher explicitement, ou laisser l'institution autonome.
        parente = serializer.validated_data.get("institution_parente") if est_admin else mere
        # Réserve communale (23/11/2026, core/rcsc.py) : une par mairie, toujours sous elle.
        from . import rcsc
        type_demande = serializer.validated_data.get("type")
        est_une_rcsc = (getattr(type_demande, "code", "") or "").lower() == rcsc.CODE_TYPE
        if est_une_rcsc:
            try:
                rcsc.verifier_creation_rcsc(parente)
            except ValueError as refus:
                raise ValidationError({"error": str(refus)})
        institution = serializer.save(
            environment=get_active_environment(self.request), institution_parente=parente,
        )
        # L'équipe naît avec l'institution fille, sous celle de la mère : une institution
        # est une entité administrative, c'est l'ÉQUIPE qui reçoit les campagnes, porte les
        # missions et entre dans la constitution d'équipe. Les créer séparément obligeait à y
        # penser le jour où l'on en a besoin (demande du 12/11/2026).
        equipe = None
        if parente is not None:
            equipe = creer_equipe_fille(
                institution, parente, self.request.user,
                get_active_environment(self.request))

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Institution",
            objet_id=institution.id,
            commentaire=(f"Création institution : {institution.nom}"
                         + (f" (rattachée à {parente.nom})" if parente else "")
                         + (f", équipe « {equipe.name} » créée" if equipe else "")),
        )
        if est_une_rcsc:
            rcsc.completer(institution)
            if equipe is not None:
                equipe.refresh_from_db()
        # Rendue avec la réponse (voir InstitutionSerializer.get_equipe_creee) : l'écran
        # enchaîne en proposant d'y entrer ou d'y inviter du monde.
        institution._equipe_creee = equipe

        if self.request.user.is_authenticated:
            contact, created = ContactInstitution.objects.get_or_create(
                institution=institution,
                utilisateur=self.request.user,
                defaults={
                    "fonction": "Créateur",
                    "contact_principal": True,
                    "actif": True,
                    "environment": institution.environment,
                    # Une réserve communale se gère comme une association : celui qui la crée
                    # pour la mairie en tient d'abord le bureau (23/11/2026), et pourra
                    # désigner le chef de réserve.
                    "membre_bureau": est_une_rcsc,
                },
            )
            if created:
                audit_log(
                    request=self.request,
                    action_code="CREATION",
                    objet_type="ContactInstitution",
                    objet_id=contact.id,
                    commentaire=f"Rattachement automatique du créateur à l'institution {institution.nom}",
                )

    def perform_update(self, serializer):
        """Le rattachement à une institution mère ne se déplace pas depuis le formulaire.

        Il dit QUI RÉPOND de cette institution : le laisser modifier permettrait de sortir une
        fille de sa mère, ou de l'accrocher à une autre, sans que personne ne l'ait décidé.
        Seul un administrateur de la plateforme peut le changer."""
        if "institution_parente" in serializer.validated_data \
                and not est_administrateur_reel(self.request):
            ancienne = serializer.instance.institution_parente_id
            demandee = serializer.validated_data["institution_parente"]
            if (demandee.pk if demandee else None) != ancienne:
                raise ValidationError({
                    "institution_parente":
                        "Le rattachement d'une institution à sa structure mère ne peut être "
                        "modifié que par un administrateur de la plateforme.",
                })
        # Le type et la commune décident du territoire et des droits de l'institution, `actif` de
        # son existence : un membre pouvait passer sa mairie en préfecture (22/12/2026).
        if not est_administrateur_reel(self.request):
            instance = serializer.instance
            for champ in ("type", "commune_code", "epci_code", "departement_code", "region_code", "actif"):
                if champ in serializer.validated_data and serializer.validated_data[champ] != getattr(instance, champ):
                    raise ValidationError({champ: "Seul un administrateur de la plateforme peut changer le "
                                                  "type, la commune ou l'état d'une institution."})
        serializer.save()

    def perform_destroy(self, instance):
        # Zone.institution, Team.institution et Plan.institution sont en PROTECT : supprimer
        # une institution encore rattachée à l'un de ces éléments lève ProtectedError (500 non
        # géré) au lieu d'un message exploitable.
        # Une institution ne se supprime plus, elle se désactive (23/12/2026) : cent clés la
        # suivaient en cascade -- main courante, décisions de cellule, stock, habilitations au
        # registre. La suppression réelle reste à l'administrateur réel, pour une institution
        # créée par erreur à laquelle rien ne tient encore.
        if est_administrateur_reel(self.request):
            reste = _ce_qui_partirait_avec(instance, sans=(ContactInstitution, User))
            if reste:
                raise ValidationError(
                    f"Impossible de supprimer l'institution « {instance.nom} » : {_dire_ce_qui_reste(reste)} "
                    "y sont rattachés. Désactivez-la plutôt.")
            audit_log(request=self.request, action_code="SUPPRESSION", objet_type="Institution", objet_id=instance.id,
                      commentaire=f"Suppression de l'institution « {instance.nom} »")
            instance.delete()
            return
        instance.actif = False
        instance.save(update_fields=["actif"])
        audit_log(request=self.request, action_code="DESACTIVATION", objet_type="Institution", objet_id=instance.id,
                  commentaire=f"Désactivation de l'institution « {instance.nom} »")

    @action(detail=False, methods=['get'], url_path='catalogue-atouts',
            permission_classes=[permissions.IsAuthenticated])
    def catalogue_atouts(self, request):
        """Les questions « avez-vous… ? » et l'idée que chacune ouvre (`core/atouts.py`)."""
        from .atouts import CATALOGUE

        return Response(CATALOGUE)

    @action(detail=False, methods=['post'], url_path='inviter',
            permission_classes=[IsInstitutionalActor])
    def inviter(self, request):
        """Invite une institution à se créer elle-même, par email.

        **C'était le seul des trois gestes qui n'existait nulle part.** On pouvait importer un
        fichier d'institutions ou en créer une à la main, mais pas écrire à une mairie voisine
        pour qu'elle vienne. Résultat : l'institution était saisie PAR un tiers, qui ne connaît
        ni son adresse exacte, ni son type, ni qui en est le référent — et c'est ce qui
        fabriquait des doublons (voir le chantier de fusion de Châteauneuf-du-Faou).

        Aucun modèle ni jeton nouveau : on crée le compte inactif avec
        `pending_institution_name`/`pending_institution_type` et on envoie l'email d'activation
        habituel. Le destinataire active, retrouve le nom et le type préremplis, complète ce que
        lui seul sait, et devient le premier contact de son institution — tout cela par le
        chemin d'inscription existant (`creer_mon_institution`, qui le pose
        `contact_principal=True`). Un jeton de plus aurait été un second chemin d'inscription à
        maintenir, pour exactement le même résultat.

        Ce qui est refusé, et pourquoi :
        - une institution de ce nom existe déjà : il n'y a personne à inviter, il faut inviter
          un CONTACT dans cette institution (voir ContactInstitutionViewSet.inviter) ;
        - l'adresse appartient à un compte déjà rattaché : même raison.
        """
        email = (request.data.get('email') or '').strip().lower()
        nom = (request.data.get('nom') or '').strip()
        type_libelle = (request.data.get('type') or '').strip()

        if not email or not nom:
            return Response(
                {"error": "L'adresse email et le nom de l'institution sont obligatoires."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Inviter une institution engage la sienne : pas depuis un accès limité, et pas en
        # nombre (chaque invitation fait partir un courriel vers une adresse choisie).
        from . import acces_limite
        if not est_administrateur_reel(request):
            if acces_limite.institutions_limitees_de(request) or not role_crise.institutions_de(request):
                return Response(
                    {"error": "Seule une institution reconnue peut en inviter une autre."},
                    status=status.HTTP_403_FORBIDDEN)
            from django.core.cache import cache
            cle = f"inviter-institution:{request.user.pk}:{timezone.localdate().isoformat()}"
            cache.add(cle, 0, 86400)
            if cache.incr(cle) > INVITATIONS_INSTITUTION_PAR_JOUR:
                return Response(
                    {"error": f"Pas plus de {INVITATIONS_INSTITUTION_PAR_JOUR} invitations d'institution par jour."},
                    status=status.HTTP_429_TOO_MANY_REQUESTS)

        existante = Institution.objects.filter(nom__iexact=nom).first()
        if existante is not None:
            return Response(
                {"error": f"« {existante.nom} » existe déjà sur la plateforme. Pour y ajouter "
                          f"quelqu'un, invitez un contact dans cette institution plutôt que "
                          f"l'institution elle-même."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Le type est résolu contre les InstitutionType existants, par libellé et jamais par
        # code — même règle que importer_institutions : une mairie ne connaît pas les codes
        # internes, et un type ne se crée pas à la volée (il structure les permissions et le
        # niveau de secteur).
        type_institution = None
        if type_libelle:
            type_institution = InstitutionType.objects.filter(libelle__iexact=type_libelle).first()
            if type_institution is None:
                return Response(
                    {"error": f"Type d'institution inconnu : « {type_libelle} ». Choisissez-en "
                              f"un dans la liste, ou laissez le champ vide — le destinataire le "
                              f"renseignera lui-même."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        user = User.objects.filter(email_bidx=blind_index(email)).first()
        if user is not None and user.institution_id is not None:
            return Response(
                {"error": "Cette adresse est déjà rattachée à une institution sur la "
                          "plateforme."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if user is None:
            user = User.objects.create_user(
                username=email, email=email, password=None,
                type=UserRole.LOCAL_AUTHORITY, enabled=False, is_active=False,
                pending_institution_name=nom,
                pending_institution_type=type_institution.libelle if type_institution else type_libelle or None,
            )
        else:
            # Un compte refusé, ou qui attend la décision d'un administrateur, ne s'active pas
            # par cette porte : le lien d'activation vaudrait validation (22/12/2026).
            en_attente = not (user.is_active and user.enabled)
            if (user.password or "").startswith(MOT_DE_PASSE_REFUSE) or (
                    en_attente and user.type != UserRole.LOCAL_AUTHORITY):
                return Response(
                    {"error": "Cette adresse ne peut pas être invitée pour l'instant : son compte "
                              "attend une décision de l'administrateur."},
                    status=status.HTTP_400_BAD_REQUEST)
            # Compte existant mais sans institution : on ne le recrée pas, on lui pose le
            # prérempli et on relance l'email d'activation.
            user.pending_institution_name = nom
            user.pending_institution_type = (
                type_institution.libelle if type_institution else type_libelle or None
            )
            user.save(update_fields=['pending_institution_name', 'pending_institution_type'])

        send_institution_account_email(request, user)
        audit_log(
            request=request, action_code="ENVOI_EMAIL", objet_type="Institution",
            commentaire=f"Invitation de l'institution « {nom} » envoyée à {email}",
        )
        return Response(
            {"detail": f"Invitation envoyée à {email}. La personne créera elle-même "
                       f"« {nom} » et en deviendra le contact principal."},
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['get', 'put', 'patch'], url_path='configuration-envoi')
    def configuration_envoi(self, request, pk=None):
        """Identifiants d'envoi de l'institution — onglet « Envois » de sa fiche.

        **Réservé au bureau de l'institution** (`ContactInstitution.membre_bureau`) ou à un
        administrateur de la plateforme, et non à tout contact actif : confier une clé qui
        permet d'envoyer des emails AU NOM de l'association est un acte de gouvernance, du même
        ordre que d'administrer ses membres — ce que `membre_bureau` porte déjà.

        Les clés sont en écriture seule ; la lecture ne rend que « configurée / non
        configurée » (voir le sérialiseur). `GET` crée la ligne au premier appel plutôt que de
        rendre 404 : l'onglet doit s'ouvrir sur un formulaire vide, pas sur une erreur."""
        institution = self.get_object()

        # Les identifiants d'envoi d'une vraie institution : son bureau ou l'administrateur
        # réel, jamais un rôle d'administrateur prêté pour la formation (22/12/2026).
        est_admin = administre(request, institution)
        au_bureau = ContactInstitution.objects.filter(
            institution=institution, utilisateur=request.user, membre_bureau=True, actif=True,
        ).exists()
        if not (est_admin or au_bureau):
            return Response(
                {"error": "Seul le bureau de cette institution peut consulter ou modifier ses "
                          "identifiants d'envoi."},
                status=status.HTTP_403_FORBIDDEN,
            )

        config, _ = ConfigurationEnvoiInstitution.objects.get_or_create(
            institution=institution,
            defaults={"environment": institution.environment},
        )

        if request.method == 'GET':
            # Relevé opportuniste, espacé (voir credits_brevo.INTERVALLE_RELEVE) : ouvrir
            # l'écran rafraîchit les crédits sans qu'on ait à cliquer, mais sans appeler
            # Brevo à chaque affichage. `?rafraichir=1` force, pour qui veut le chiffre exact.
            if config.brevo_cle_api:
                from .credits_brevo import relever

                relever(config, force=request.query_params.get('rafraichir') == '1',
                        request=request)
            return Response(ConfigurationEnvoiInstitutionSerializer(
                config, context={'request': request}).data)

        serializer = ConfigurationEnvoiInstitutionSerializer(
            config, data=request.data, partial=True, context={'request': request},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()

        # Journalisé SANS la valeur des clés, évidemment — mais le fait qu'elles ont changé,
        # oui : c'est la trace qui permet de comprendre pourquoi les envois d'une institution
        # se sont mis à échouer, ou à partir d'une autre adresse.
        modifies = sorted(k for k in request.data.keys() if k in {
            'brevo_actif', 'brevo_cle_api', 'brevo_expediteur_email', 'brevo_expediteur_nom',
            'fournisseur_sms', 'sms_cle_api', 'sms_expediteur', 'intramuros_cle_api',
        })
        audit_log(
            request=request, action_code="MODIFICATION",
            objet_type="ConfigurationEnvoiInstitution", objet_id=config.id,
            commentaire=f"Identifiants d'envoi de « {institution.nom} » modifiés : "
                        f"{', '.join(modifies) or 'aucun champ reconnu'}.",
        )
        return Response(ConfigurationEnvoiInstitutionSerializer(
            config, context={'request': request}).data)

    @action(detail=True, methods=['post'], url_path='provisionner-salons-matrix')
    @_sans_matrix
    def provisionner_salons_matrix(self, request, pk=None):
        """Active les deux salons Matrix généraux de l'institution (voir SalonMatrixInstitution)
        -- permanents et bénévoles mobilisés. Idempotent, même logique que
        TeamViewSet.provisionner_salon_matrix (get_or_create, room_id posé par le pont)."""
        institution = self.get_object()
        if not _appartient_a_institution(request, institution):
            return Response(
                {"error": "Vous ne pouvez provisionner les salons Matrix que de votre propre institution."},
                status=status.HTTP_403_FORBIDDEN,
            )

        resultats = []
        for type_salon in TypeSalonInstitution.values:
            salon, cree = SalonMatrixInstitution.objects.get_or_create(
                institution=institution, type=type_salon,
                defaults={"environment": get_active_environment(request)},
            )
            audit_log(
                request=request,
                action_code="CREATION" if cree else "MODIFICATION",
                objet_type="SalonMatrixInstitution",
                objet_id=salon.id,
                commentaire=f"Salon Matrix {salon.get_type_display()} {'provisionné' if cree else 'déjà actif'} pour « {institution.nom} ».",
            )
            resultats.append(salon)

        return Response(SalonMatrixInstitutionSerializer(resultats, many=True, context={'request': request}).data)

    @action(
        detail=True, methods=['get', 'post'],
        url_path=r'salon-matrix-messages/(?P<type_salon>PERMANENTS|BENEVOLES|ANNONCES)',
    )
    @_sans_matrix
    def salon_matrix_messages(self, request, pk=None, type_salon=None):
        """Chat intégré des salons généraux d'institution -- même relais côté bot que
        TeamViewSet.salon_matrix_messages (voir cette docstring pour le pourquoi). Accès au
        salon PERMANENTS réservé au personnel institutionnel ; accès au salon BENEVOLES ouvert
        à quiconque en fait partie (voir SalonMatrixInstitutionSerializer.get_membres) OU est
        un acteur institutionnel de l'institution."""
        from .matrix import envoyer_message_salon, lister_messages_salon

        institution = self.get_object()
        est_acteur = _appartient_a_institution(request, institution)
        salon = SalonMatrixInstitution.objects.filter(institution=institution, type=type_salon).first()
        if salon is None or not salon.room_id:
            return Response(
                {"error": "Ce salon Matrix n'est pas encore provisionné."},
                status=status.HTTP_409_CONFLICT,
            )

        membres_ids = {m['id'] for m in SalonMatrixInstitutionSerializer(salon, context={'request': request}).data['membres']}
        est_membre = str(request.user.id) in membres_ids
        if type_salon == TypeSalonInstitution.PERMANENTS and not est_acteur:
            return Response(
                {"error": "Salon réservé au personnel institutionnel."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if not est_membre and not est_acteur:
            return Response(
                {"error": "Vous ne faites pas partie de ce salon."},
                status=status.HTTP_403_FORBIDDEN,
            )

        nom = nom_affichable(request.user, request) or request.user.email

        if request.method == 'POST':
            # ANNONCES est une DIFFUSION : tout le monde la reçoit, seul le bureau y publie.
            # Le contrôle est aussi posé dans Matrix lui-même (niveaux de pouvoir appliqués
            # par le pont) ; il est répété ici parce que ce relais écrit AVEC le compte du bot,
            # qui est administrateur du salon — sans ce garde-fou, passer par l'interface web
            # contournerait la restriction que l'on vient d'appliquer dans Element.
            if type_salon == TypeSalonInstitution.ANNONCES and not _est_membre_bureau(
                    request.user, institution):
                return Response(
                    {"error": "Les annonces de l'association sont réservées au bureau. Vous "
                              "pouvez écrire dans le salon « Bénévoles mobilisés »."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            texte = (request.data.get('texte') or '').strip()
            if not texte:
                return Response({"error": "texte requis."}, status=status.HTTP_400_BAD_REQUEST)
            envoyer_message_salon(salon.room_id, request.user, nom, texte)

        noms = {m['id']: m['nom'] for m in SalonMatrixInstitutionSerializer(salon, context={'request': request}).data['membres']}
        noms[str(request.user.id)] = nom
        messages = lister_messages_salon(salon.room_id)
        for m in messages:
            m['expediteur_nom'] = noms.get(m['expediteur_id'], 'Compte externe')
            m['moi'] = m['expediteur_id'] == str(request.user.id)

        return Response({"messages": messages})


class RoleOperationnelViewSet(
    viewsets.ModelViewSet
):

    queryset = (
        RoleOperationnel.objects.all()
    )

    serializer_class = (
        RoleOperationnelSerializer
    )
    # Référentiel de la plateforme : tout compte connecté pouvait l'écrire (22/12/2026).
    permission_classes = [IsAdministrateurReelOuLecture]

    def perform_create(self, serializer):
        role = serializer.save()
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="RoleOperationnel",
            objet_id=role.id,
            commentaire=f"Création rôle opérationnel : {role.libelle}",
        )

    def perform_destroy(self, instance):
        # Affectation.role est en PROTECT : supprimer un rôle encore affecté lève
        # ProtectedError (500 non géré) au lieu d'un message exploitable.
        nb = instance.affectations.count()
        if nb:
            raise ValidationError(
                f"Impossible de supprimer le rôle « {instance.libelle} » : "
                f"{nb} affectation(s) l'utilisent encore."
            )
        instance.delete()
class InstitutionCompetenceViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):

    queryset = (
        InstitutionCompetence.objects.all()
    )

    serializer_class = (
        InstitutionCompetenceSerializer
    )
    # Référentiel de la plateforme : tout compte connecté pouvait l'écrire (22/12/2026).
    permission_classes = [IsAdministrateurReelOuLecture]
class AffectationRoleOperationnelViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):

    queryset = (
        AffectationRoleOperationnel.objects.all()
    )

    serializer_class = (
        AffectationRoleOperationnelSerializer
    )

    # Filtrable par institution depuis le 13/11/2026 : la fiche d'une institution chargeait
    # sinon les affectations de TOUTES les institutions pour n'en afficher qu'une. À l'échelle
    # visée (des milliers d'institutions), c'est la table entière envoyée au navigateur.
    filterset_fields = ["institution", "role", "actif"]

    def get_permissions(self):
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        """Qui tient quel rôle : visible des acteurs institutionnels et des bureaux (c'est
        l'annuaire dont on se sert pour joindre le responsable d'à côté) ; un compte simple
        ne voit que ses propres rôles (22/12/2026)."""
        queryset = super().get_queryset()
        if administre(self.request) or IsInstitutionalActorOrBureau().has_permission(self.request, self):
            return queryset
        return queryset.filter(utilisateur=self.request.user)

    def _check_own_institution(self, institution):
        """Donner, changer ou retirer un rôle : le responsable en place, le bureau, le contact
        principal (de l'institution ou de sa mère), ou l'administrateur. Un simple membre se
        nommait lui-même RESPONSABLE (22/12/2026)."""
        from . import revue_droits

        if institution is None:
            raise PermissionDenied("Institution inconnue.")
        if administre(self.request, institution):
            return
        if not revue_droits.peut_revoir(self.request.user, institution, get_active_environment(self.request)):
            raise PermissionDenied(
                "Les rôles d'une institution sont donnés par son responsable, son bureau ou son "
                "contact principal."
            )

    def perform_create(self, serializer):
        institution = serializer.validated_data.get("institution")
        self._check_own_institution(institution)

        affectation = serializer.save(environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="AFFECTATION",
            objet_type="AffectationRoleOperationnel",
            objet_id=affectation.id,
            commentaire=(
                f"Affectation de {affectation.utilisateur.email} en tant que "
                f"{affectation.role.libelle} pour {institution.nom}"
                + (f" sur le thème {affectation.competence.nom}" if affectation.competence else "")
            ),
        )

    def perform_destroy(self, instance):
        self._check_own_institution(instance.institution)
        audit_log(
            request=self.request,
            action_code="SUPPRESSION",
            objet_type="AffectationRoleOperationnel",
            objet_id=instance.id,
            commentaire=f"Suppression affectation rôle opérationnel : {instance}",
        )
        instance.delete()

    def perform_update(self, serializer):
        institution = serializer.instance.institution
        self._check_own_institution(institution)
        # La nouvelle institution aussi : on transférait sa responsabilité chez une autre.
        nouvelle = serializer.validated_data.get("institution", institution)
        if nouvelle != institution:
            self._check_own_institution(nouvelle)

        affectation = serializer.save()
        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="AffectationRoleOperationnel",
            objet_id=affectation.id,
            commentaire=f"Modification affectation rôle opérationnel : {affectation}",
        )

    @action(
        detail=False,
        methods=["get"]
    )
    def par_competence(
        self,
        request
    ):

        competence_id = request.GET.get(
            "competence"
        )

        queryset = (
            AffectationRoleOperationnel.objects
            .filter(
                competence_id=competence_id,
                role__code="REGULATEUR",
                actif=True,
                disponibilites__disponible=True,
                disponibilites__date_fin__isnull=True
            )
            .distinct()
        )

        serializer = self.get_serializer(
            queryset,
            many=True
        )

        return Response(
            serializer.data
        )


    @action(
        detail=False,
        methods=["get"]
    )
    def regulateurs_disponibles(
        self,
        request
    ):

        queryset = (
            AffectationRoleOperationnel.objects
            .filter(
                role__code="REGULATEUR",
                disponibilites__disponible=True,
                disponibilites__date_fin__isnull=True
            )
            .distinct()
        )

        serializer = self.get_serializer(
            queryset,
            many=True
        )

        return Response(
            serializer.data
        )

class DelegationCompetenceViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):
    """Délégations de compétence : sur une crise, ou « convention » de longue durée (sans crise).

    Durci le 21/11/2026. Seul le rôle était vérifié : tout compte d'institution pouvait créer une
    délégation au nom de n'importe quelle mairie vers sa propre institution, sans crise et sans
    secteur — avec la compétence « Recensement personnes vulnérables », il lisait le registre de
    toutes les communes. La liste entière était lisible par tout compte connecté, et n'importe
    quelle délégation modifiable ou supprimable. Règles désormais :
      - on ne voit que les délégations dont son institution est la source ou la cible ;
      - on ne délègue qu'au nom d'une institution dont on est membre ;
      - on ne délègue que son propre territoire (« je ne donne pas les droits sur une commune sur
        laquelle je n'ai pas les droits ») ; hors crise, les communes ou départements sont
        obligatoires ;
      - le registre des personnes vulnérables ne se délègue que par la collectivité de la
        commune, par un compte d'autorité locale — l'administrateur n'est pas exempté, il n'est
        pas responsable de traitement."""

    queryset = (
        DelegationCompetence.objects.all()
    )

    serializer_class = (
        DelegationCompetenceSerializer
    )

    filterset_fields = ["crise"]

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = super().get_queryset().select_related("institution_source", "institution_cible", "competence")
        if admin_sans_filtre(self.request, self):
            return qs
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(
            Q(institution_source_id__in=mes_institutions) | Q(institution_cible_id__in=mes_institutions)
        )

    def _verifier(self, source, competence, crise, communes, departements, zone_precise, cible=None):
        from .habitations import _institution_couvre_commune, _institution_couvre_departement
        from .vulnerabilites import NOM_COMPETENCE_VULNERABILITES

        request = self.request
        role = get_effective_role(request)
        est_admin = role == UserRole.ADMINISTRATOR
        registre = competence is not None and competence.nom == NOM_COMPETENCE_VULNERABILITES

        if registre:
            if role != UserRole.LOCAL_AUTHORITY or not _appartient_a_institution(request, source) or est_admin:
                raise PermissionDenied(
                    "Le registre des personnes vulnérables ne se délègue que par la collectivité "
                    "de la commune, depuis un compte d'autorité locale.")
            if not _institution_est_autorite_locale(source):
                raise ValidationError({"institution_source": (
                    "Seule une collectivité (mairie, intercommunalité) peut déléguer son registre.")})
            # 22/12/2026. Trois portes restaient ouvertes : l'association qui gère la plateforme
            # pour la mairie passait pour « membre » de celle-ci et se déléguait le registre ;
            # une intercommunalité déléguait celui de ses communes, qu'elle ne tient pas ; et la
            # cible pouvait être le gestionnaire délégué lui-même.
            from .delegation_gestion import contexte_delegue
            from .vulnerabilites import detient_le_registre, gere_par_delegation
            en_propre = ContactInstitution.objects.filter(
                institution=source, utilisateur=request.user, actif=True).exists() \
                or getattr(request.user, "institution_id", None) == source.pk
            if contexte_delegue(request) is not None or not en_propre:
                raise PermissionDenied(
                    "Le registre des personnes vulnérables ne se délègue que par un agent de la "
                    "collectivité elle-même, jamais par l'association qui gère la plateforme pour elle.")
            if not detient_le_registre(source):
                raise ValidationError({"institution_source": (
                    "Seule la mairie, son CCAS ou son CIAS délèguent le registre de la commune.")})
            demandees = [c for c in (communes or []) if c]
            if (departements or []) or any(c != source.commune_code for c in demandees):
                raise ValidationError({"communes": (
                    "Le registre ne se délègue que pour la commune de la collectivité qui le tient.")})
            if cible is not None and gere_par_delegation(cible, source):
                raise ValidationError({"institution_cible": (
                    "L'association qui gère la plateforme pour cette collectivité ne reçoit pas "
                    "son registre : elle n'en voit que la présence, sans détail.")})
        elif not est_admin and not _appartient_a_institution(request, source):
            raise PermissionDenied(
                "Vous ne pouvez déléguer qu'au nom d'une institution dont vous êtes membre.")

        communes = [c for c in (communes or []) if c]
        departements = [d for d in (departements or []) if d]
        if crise is None and not communes and not departements:
            raise ValidationError({"communes": (
                "Hors crise, précisez les communes ou les départements délégués.")})
        hors = [c for c in communes if not _institution_couvre_commune(source, c)]
        hors += [d for d in departements if not _institution_couvre_departement(source, d)]
        if hors:
            raise ValidationError({"communes": (
                "Hors du territoire de l'institution qui délègue : " + ", ".join(hors)
                + ". On ne délègue que son propre territoire.")})
        if crise is not None and not communes and not departements and zone_precise is None:
            non_couvertes = [c for c in (crise.zone_communes or []) if not _institution_couvre_commune(source, c)]
            if non_couvertes or (crise.zone_departements or []):
                raise ValidationError({"communes": (
                    "La crise déborde du territoire de l'institution qui délègue : précisez les "
                    "communes déléguées.")})

    def perform_create(self, serializer):
        d = serializer.validated_data
        self._verifier(d.get("institution_source"), d.get("competence"), d.get("crise"),
                       d.get("communes"), d.get("departements"), d.get("zone_precise"),
                       cible=d.get("institution_cible"))
        delegation = serializer.save(environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="DELEGATION_COMPETENCE",
            objet_type="DelegationCompetence",
            objet_id=delegation.id,
            crise=delegation.crise,
            commentaire=(
                f"{delegation.institution_source}"
                f" -> "
                f"{delegation.institution_cible}"
            )
        )

    def perform_update(self, serializer):
        instance = serializer.instance
        # On doit pouvoir gérer la délégation telle qu'elle est ET telle qu'elle deviendra.
        self._verifier(instance.institution_source, instance.competence, instance.crise,
                       instance.communes, instance.departements, instance.zone_precise)
        d = serializer.validated_data
        def valeur(champ):
            return d[champ] if champ in d else getattr(instance, champ)
        self._verifier(valeur("institution_source"), valeur("competence"), valeur("crise"),
                       valeur("communes"), valeur("departements"), valeur("zone_precise"),
                       cible=valeur("institution_cible"))
        delegation = serializer.save()
        audit_log(
            request=self.request,
            action_code="DELEGATION_COMPETENCE",
            objet_type="DelegationCompetence",
            objet_id=delegation.id,
            crise=delegation.crise,
            commentaire=(
                f"Modification délégation {delegation.institution_source} -> {delegation.institution_cible}"
                f" ({delegation.competence})"
            )
        )

    def perform_destroy(self, instance):
        self._verifier(instance.institution_source, instance.competence, instance.crise,
                       instance.communes, instance.departements, instance.zone_precise)
        audit_log(
            request=self.request,
            action_code="DELEGATION_COMPETENCE",
            objet_type="DelegationCompetence",
            objet_id=instance.id,
            crise=instance.crise,
            commentaire=(
                f"Suppression délégation {instance.institution_source} -> {instance.institution_cible}"
                f" ({instance.competence})"
            )
        )
        instance.delete()


def _disponibilite_du_jour(declarations, jour):
    """Disponible, indisponible, ou None quand rien n'a été déclaré pour ce jour.

    **Plus appelée par la grille de l'association depuis le 11/11/2026** : celle-ci lit
    désormais le moteur à créneaux (`DisponibiliteOffre`), le même que la constitution
    d'équipe. Conservée parce que `DisponibiliteOperationnelle` reste exposé et que ses lignes,
    elles, sont bien des périodes à la journée — la fonction reste la bonne lecture de CE
    modèle. La supprimer obligerait à la réécrire au premier écran qui l'affiche.

    None n'est PAS « indisponible » : c'est un silence, et le distinguer est ce qui évite de
    lancer une mobilisation sur un effectif imaginaire. La déclaration la plus récente
    l'emporte en cas de recouvrement — quelqu'un qui se dédit a changé d'avis, et c'est son
    dernier mot qui vaut."""
    retenue = None
    for declaration in declarations:
        debut = declaration.date_debut.date() if declaration.date_debut else None
        fin = declaration.date_fin.date() if declaration.date_fin else None
        if debut is not None and jour < debut:
            continue
        if fin is not None and jour > fin:
            continue
        if retenue is None or (declaration.date_debut or 0) > (retenue.date_debut or 0):
            retenue = declaration
    return None if retenue is None else retenue.disponible


class DisponibiliteOperationnelleViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):
    """Déclarations de disponibilité — **le seul moteur de disponibilité du projet**.

    C'est celui que lit la grille de mobilisation et donc la constitution d'équipe. Rien
    d'autre ne doit répondre à « qui est disponible le 5 novembre » : une seconde source se
    désynchronise, et on mobilise alors sur la mauvaise (voir `FrequenceEngagement`, qui porte
    un volume annuel et n'est jamais consultée ici).

    **Cloisonnement ajouté le 11/11/2026.** Cette classe servait `objects.all()` sans
    `permission_classes` ni filtrage : tout compte connecté pouvait lire les disponibilités de
    toute la plateforme, et surtout **écrire celles de n'importe qui** — `prendre_permanence`
    et `quitter_permanence` appellent `get_object()` sur une table non filtrée. On pouvait donc
    déclarer un inconnu indisponible la veille d'une garde. Ouvrir la déclaration aux bénévoles
    sans corriger cela aurait transformé une dette en vraie porte."""

    queryset = (
        DisponibiliteOperationnelle.objects.select_related(
            "affectation", "affectation__utilisateur", "affectation__institution")
    )

    serializer_class = (
        DisponibiliteOperationnelleSerializer
    )

    def get_queryset(self):
        """Les siennes, et celles des gens dont on a la charge.

        Trois cercles, du plus large au plus étroit — mêmes règles que la visibilité des
        comptes (`core/visibilite_membres.py`), parce qu'une disponibilité est une information
        sur quelqu'un : l'administrateur, le bureau d'une institution pour ses membres,
        l'encadrement d'une équipe pour cette équipe et toutes celles en dessous. Et toujours
        les siennes."""
        from .visibilite_membres import filtre_utilisateurs_visibles

        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        if _est_administrateur_plateforme(self.request):
            # Administrateur regardant une institution : les disponibilités qui lui sont déclarées.
            return qs.filter(affectation__institution_id__in=institutions_visibles(self.request))

        filtre = filtre_utilisateurs_visibles(self.request.user)
        if filtre is None:
            # Aucun périmètre : les siennes seulement. Jamais toute la table — c'était
            # précisément le défaut.
            return qs.filter(affectation__utilisateur=self.request.user)
        # Le filtre est écrit pour `User` : on le transpose sur le porteur de l'affectation.
        visibles = User.objects.filter(filtre).values_list("id", flat=True)
        return qs.filter(
            Q(affectation__utilisateur=self.request.user)
            | Q(affectation__utilisateur_id__in=visibles)
        )

    def _verifier_droit_d_ecriture(self, affectation):
        """Écrire une disponibilité est un acte plus étroit que la lire.

        Le titulaire, le bureau de son institution, ou l'encadrement d'une de ses équipes. Un
        simple collègue voit la grille mais ne coche pas pour les autres : une case posée par
        quelqu'un d'autre a la même apparence qu'une case posée par l'intéressé, et c'est sur
        ces cases qu'on part en intervention."""
        from .visibilite_membres import peut_voir_justificatifs

        if affectation.utilisateur_id == self.request.user.id:
            return
        if administre(self.request, affectation):
            return
        # Même critère que l'accès aux pièces : une responsabilité sur la personne, pas un
        # simple partage d'institution.
        if peut_voir_justificatifs(self.request.user, affectation.utilisateur):
            return
        raise PermissionDenied(
            "Vous ne pouvez déclarer une disponibilité que pour vous-même, ou pour un membre "
            "dont vous avez la charge."
        )

    def perform_create(self, serializer):
        self._verifier_droit_d_ecriture(serializer.validated_data["affectation"])
        serializer.save()

    def perform_update(self, serializer):
        self._verifier_droit_d_ecriture(serializer.instance.affectation)
        nouvelle = serializer.validated_data.get("affectation")
        if nouvelle is not None:
            # Sinon on déplacerait sa propre déclaration sur l'affectation d'un autre.
            self._verifier_droit_d_ecriture(nouvelle)
        serializer.save()

    def perform_destroy(self, instance):
        self._verifier_droit_d_ecriture(instance.affectation)
        instance.delete()

    @action(detail=False, methods=["get"], url_path="grille")
    def grille(self, request):
        """Qui est disponible, **créneau par créneau** — et sur quelle période.

        Deux fenêtres, et c'est tout l'objet de l'écran :

        - **par défaut, les quinze prochains jours** (paramètre `jours`, plafonné à trente et
          un). C'est l'horizon sur lequel une association se projette pour armer une garde.
        - **ou la période d'une campagne** (paramètre `campagne`). Une campagne interroge une
          période nommée — « du 12 au 26 janvier » — souvent hors de la fenêtre courante : ses
          réponses étaient écrites en base, lues par le planificateur de tours de garde, et
          invisibles sur l'écran qui sert à mobiliser. Demande de Sylvain du 12/11/2026.

        La construction est dans `core/grille_disponibilites.py`, qui porte le raisonnement :
        le moteur unique, ce que les campagnes changent, et pourquoi un membre non ciblé n'est
        pas un silencieux.

        Contrôle d'accès porté par l'action elle-même : le ViewSet qui l'héberge n'a pas de
        cadrage par institution (dette constatée le 28/10/2026, voir § 5.12 ter pour le même
        problème sur les contacts), et il ne faut pas qu'une nouvelle action en hérite. On
        exige donc d'être membre actif de l'institution interrogée, ou administrateur."""
        from .grille_disponibilites import grille as construire_grille

        institution_id = request.query_params.get("institution")
        if not institution_id:
            return Response({"error": "Paramètre `institution` requis."},
                            status=status.HTTP_400_BAD_REQUEST)
        institution = Institution.objects.filter(pk=institution_id).first()
        if institution is None:
            return Response({"error": "Institution inconnue."},
                            status=status.HTTP_404_NOT_FOUND)

        est_admin = administre(request, institution)
        if not est_admin and not ContactInstitution.objects.filter(
                institution=institution, utilisateur=request.user, actif=True).exists():
            raise PermissionDenied(
                "Vous devez être membre de cette institution pour consulter les "
                "disponibilités de ses membres."
            )

        campagne = None
        campagne_id = request.query_params.get("campagne")
        if campagne_id:
            # Cadrée sur l'institution interrogée : sans ce filtre, l'identifiant d'une
            # campagne d'une AUTRE association ouvrirait sa période et le détail de ses
            # cibles à qui est membre de celle-ci.
            campagne = CampagneDisponibilite.objects.filter(
                pk=campagne_id, institution=institution,
                environment=get_active_environment(request),
            ).first()
            if campagne is None:
                return Response({"error": "Campagne inconnue pour cette association."},
                                status=status.HTTP_404_NOT_FOUND)

        return Response(construire_grille(
            institution, request,
            jours=request.query_params.get("jours"),
            campagne=campagne,
        ))

    @action(
        detail=True,
        methods=["post"]
    )
    def prendre_permanence(
        self,
        request,
        pk=None
    ):

        disponibilite = self.get_object()

        self._verifier_droit_d_ecriture(disponibilite.affectation)

        disponibilite.disponible = True

        disponibilite.date_fin = None

        disponibilite.save()

        audit_log(
            request=request,
            action_code="PRISE_PERMANENCE",
            objet_type="DisponibiliteOperationnelle",
            objet_id=disponibilite.id,
            commentaire="Prise de permanence"
        )

        return Response(
            {
                "status": "ok",
                "disponible": True
            }
        )

    @action(
        detail=True,
        methods=["post"]
    )
    def quitter_permanence(
        self,
        request,
        pk=None
    ):

        disponibilite = self.get_object()

        self._verifier_droit_d_ecriture(disponibilite.affectation)

        disponibilite.disponible = False

        disponibilite.date_fin = timezone.now()

        disponibilite.save()

        audit_log(
            request=request,
            action_code="FIN_PERMANENCE",
            objet_type="DisponibiliteOperationnelle",
            objet_id=disponibilite.id,
            commentaire="Fin de permanence"
        )

        return Response(
            {
                "status": "ok",
                "disponible": False
            }
        )

    @action(
        detail=False,
        methods=["get"]
    )
    def actives(
        self,
        request
    ):

        # `get_queryset()` et non `objects` : cette action rendait les permanences ouvertes de
        # TOUTE la plateforme, cloisonnement compris (corrigé le 11/11/2026 avec le reste de la
        # classe).
        queryset = (
            self.get_queryset()
            .filter(
                disponible=True,
                date_fin__isnull=True
            )
        )

        serializer = self.get_serializer(
            queryset,
            many=True
        )

        return Response(
            serializer.data
        )

class ContactInstitutionViewSet(
    viewsets.ModelViewSet
):

    # utilisateur_nom/utilisateur_email déréférencent utilisateur (FK).
    queryset = (
        ContactInstitution.objects.select_related('institution', 'utilisateur')
    )

    serializer_class = (
        ContactInstitutionSerializer
    )

    # `institution` et `utilisateur` sont filtrables : c'est ce qui permet à une page de
    # demander les contacts d'UNE institution au lieu de tout tirer puis de jeter (voir
    # get_queryset).
    filterset_fields = ["institution", "utilisateur", "actif"]

    # PAGINATION OPT-IN et RECHERCHE SERVEUR (13/11/2026) — « fais gaffe, car à terme je
    # pourrais avoir des milliers d'institutions ».
    #
    # `OptionalPageNumberPagination` ne s'active que si l'appelant passe `?page=` : les cinq
    # pages existantes qui attendent un tableau brut ne changent pas de contrat, et la
    # nouvelle page des rattachements demande explicitement sa pagination. Sans cela, afficher
    # les rattachements de mille institutions reviendrait à rapatrier la table entière dans le
    # navigateur.
    #
    # La recherche porte sur le NOM et l'EMAIL de la personne et sur le nom de l'institution :
    # c'est exactement ce qu'on tape quand on cherche « qui est membre de quoi ». Elle traverse
    # une FK, donc elle reste côté base — filtrer après coup dans le navigateur supposerait
    # d'avoir déjà tout chargé, ce qu'on cherche précisément à éviter.
    pagination_class = OptionalPageNumberPagination
    filter_backends = [filters.DjangoFilterBackend, SearchFilter, OrderingFilter]
    #
    # Nom, adresse de la personne et fonction sont chiffrés (18/11/2026) : la recherche passe
    # par `filter_queryset` ci-dessous, en Python pour eux, en base pour le nom d'institution.
    # (`utilisateur__email` était déjà chiffré : cette recherche ne trouvait rien depuis.)
    filter_backends = [filters.DjangoFilterBackend, OrderingFilter]
    ordering_fields = ["institution__nom", "date_creation"]
    ordering = ["institution__nom", "date_creation"]

    def filter_queryset(self, queryset):
        from .recherche_chiffree import filtrer
        queryset = super().filter_queryset(queryset)
        return filtrer(queryset, self.request.query_params.get("search"),
                       ("utilisateur__last_name", "utilisateur__first_name", "utilisateur__email", "fonction"),
                       chemins_sql=("institution__nom",))

    def get_queryset(self):
        """Qui voit quels contacts.

        Jusqu'au 28/10/2026 : aucune `permission_classes` (donc le défaut `IsAuthenticated`) et
        un filtre d'environnement seulement. N'importe quel compte authentifié — y compris un
        citoyen venu déclarer un dégât — pouvait donc lister les contacts de TOUTES les
        institutions de la plateforme : noms, emails, fonctions. Les cinq pages qui consomment
        cet endpoint tiraient d'ailleurs la table entière pour n'en afficher qu'une institution.

        Trois cercles, du plus large au plus étroit :

        1. **Administrateur** : tout, comme avant — il arbitre les rattachements et doit voir
           les institutions dont le bureau a perdu ses accès.
        2. **Rôle institutionnel AVEC un filtre `?institution=` explicite** : les contacts de
           cette institution-là. C'est le besoin réel et ponctuel du métier — désigner le
           responsable d'une institution qu'on déclare actrice sur une crise, ce qui suppose de
           voir ses contacts sans en être membre. Une question ciblée reste donc permise ; c'est
           la LISTE EN VRAC qui disparaît, et c'est elle qui était le problème.
        3. **Tout le monde** : ses propres rattachements, et ceux des institutions où il a un
           rattachement actif. Un citoyen sans institution ne voit donc que ses propres lignes,
           c'est-à-dire rien.

        Même règle à sens unique que InstitutionViewSet.get_queryset par ailleurs (pas
        d'anonymisation : un contact réel reste visible en DEMO, email masqué à l'affichage par
        le serializer) : les contacts créés en PROD restent visibles en DEMO, jamais l'inverse.
        """
        qs = self.queryset
        if get_active_environment(self.request) == Environment.DEMO:
            qs = qs.filter(environment__in=[Environment.PROD, Environment.DEMO])
        else:
            qs = qs.filter(environment=Environment.PROD)

        utilisateur = self.request.user
        role = get_effective_role(self.request)
        if admin_sans_filtre(self.request, self):
            return qs
        if role == UserRole.ADMINISTRATOR:
            # Administrateur regardant une institution : ses rattachements, et eux seuls.
            return qs.filter(institution_id__in=institutions_visibles(self.request))

        # En DEMO, l'appartenance est levée — exactement comme InstitutionViewSet lève la
        # restriction de zone (voir TestInstitutionAndContactVisibleAcrossEnvironmentsInDemo) :
        # une vraie institution doit rester utilisable pour une démonstration même hors du
        # périmètre du compte, et ses contacts avec elle. Trois raisons de l'accepter ici :
        # le serializer masque déjà les coordonnées en DEMO, la zone de démonstration n'est
        # accessible qu'aux comptes institutionnels (demo_role, jamais posé sur un compte
        # citoyen), et c'est une exigence écrite du projet, pas un oubli. La fuite réelle était
        # en PROD, et c'est là qu'elle se ferme.
        if get_active_environment(self.request) == Environment.DEMO \
                and role in INSTITUTIONAL_TYPES:
            return qs

        # Une question ciblée sur une institution : permise à un rôle institutionnel, parce que
        # désigner un homologue fait partie du métier. Le filtre lui-même est appliqué par
        # DjangoFilterBackend ; on ne fait ici qu'autoriser la portée.
        institution_demandee = self.request.query_params.get("institution")
        if institution_demandee and role in INSTITUTIONAL_TYPES:
            return qs

        miennes = ContactInstitution.objects.filter(
            utilisateur=utilisateur, actif=True,
        ).values_list("institution_id", flat=True)
        return qs.filter(Q(utilisateur=utilisateur) | Q(institution_id__in=miennes))

    def _liberer_contact_principal(self, serializer):
        """Un seul contact principal par institution (index unique partiel, migration 0060) :
        en désigner un nouveau retire le drapeau à l'ancien, qui reste contact de
        l'institution -- jamais un refus (demande utilisateur du 19/10)."""
        if not serializer.validated_data.get('contact_principal'):
            return
        institution = serializer.validated_data.get('institution') or getattr(serializer.instance, 'institution', None)
        if institution is None:
            return
        anciens = ContactInstitution.objects.filter(institution=institution, contact_principal=True)
        if serializer.instance is not None:
            anciens = anciens.exclude(pk=serializer.instance.pk)
        anciens.update(contact_principal=False)

    def _enregistrer(self, serializer, **kwargs):
        # Savepoint dédié : sans lui, une IntegrityError (deux désignations simultanées)
        # laisse la transaction de la requête (ATOMIC_REQUESTS) dans un état cassé.
        try:
            with transaction.atomic():
                self._liberer_contact_principal(serializer)
                return serializer.save(**kwargs)
        except IntegrityError:
            raise ValidationError(
                {"contact_principal": "Le contact principal vient d'être modifié par ailleurs : rechargez la page et réessayez."}
            )

    def _ouvrir_les_droits(self, contact):
        """Rattache réellement la personne, et pas seulement sur le papier.

        Ce chemin-ci créait la ligne de contact et s'arrêtait là : ni `User.institution`, ni
        l'appartenance à l'équipe de l'institution, ni l'accès à la zone de démonstration, ni
        l'email d'accès à la messagerie d'équipe. Comme `User.institution` est ce que lisent
        les vues territoriales (`zone_scoping._institution_commune_or_400`), la personne
        utilisait normalement l'application SAUF les sept vues `*-vue-mairie` /
        `*-vue-secteur`, qui lui répondaient « Aucune commune associée à votre institution :
        contactez un administrateur ». Message doublement cruel : l'administrateur, c'est
        celui qui venait de la rattacher.

        Mesuré en production le 27/10/2026 : 4 comptes actifs dans cet état, dont un agent qui
        a accumulé 75 échecs sur quatre sessions avant de cesser de revenir.

        `grant_institution_and_demo_access` est idempotente (elle ne pose `User.institution`
        que s'il est vide, donc ne détourne jamais un profil multi-institutions) : on peut
        l'appeler à la création comme à la mise à jour. Un contact inactif n'ouvre rien."""
        if contact.actif:
            grant_institution_and_demo_access(contact.utilisateur, contact.institution,
                                              self.request)

    # Champs de gouvernance : qui est au bureau, et le suivi d'adhésion. Ils décident de qui
    # administre l'association (annuaire complet, candidatures, clés d'envoi, modèles de
    # messages) : seuls le bureau de l'institution et l'administrateur les écrivent.
    CHAMPS_GOUVERNANCE = ("membre_bureau", "statut", "date_adhesion",
                          "adhesion_valide_jusquau", "aptitude_valide_jusquau")

    def _est_admin(self, institution=None):
        # Un administrateur de démonstration n'écrit que sur les institutions de démonstration :
        # les vraies sont montrées dans les deux zones (22/12/2026).
        if institution is not None and institution.environment == Environment.PROD:
            return est_administrateur_reel(self.request)
        return get_effective_role(self.request) == UserRole.ADMINISTRATOR

    def _bureau_de(self, institution):
        return ContactInstitution.objects.filter(
            institution=institution, utilisateur=self.request.user, actif=True, membre_bureau=True,
        ).exists()

    def _verifier_ecriture(self, institution, valeurs, instance=None):
        """Contrôle d'écriture d'un rattachement (21/11/2026).

        Jusque-là, aucun : la vue n'avait que le défaut « connecté ». Un simple bénévole
        rattaché à son association pouvait se cocher « Bureau », et désactiver ou supprimer le
        rattachement de n'importe quel autre membre — y compris du bureau.

        - administrateur : tout ;
        - bureau de l'institution : tout, sur ses rattachements ;
        - autre compte institutionnel actif dans l'institution (agent de mairie, encadrant) :
          ajouter ou modifier un collègue, mais ni les champs de gouvernance, ni le
          rattachement d'un membre du bureau. Exception : une institution qui n'a encore
          aucun bureau peut s'en désigner un, sinon elle ne pourrait jamais en avoir ;
        - la personne elle-même : seulement quitter (se désactiver).
        """
        if self._est_admin(institution):
            return
        if self._bureau_de(institution):
            return
        user = self.request.user
        if instance is not None and instance.utilisateur_id == user.id \
                and set(valeurs) <= {"actif"} and valeurs.get("actif") is False:
            return
        actif_ici = ContactInstitution.objects.filter(
            institution=institution, utilisateur=user, actif=True,
        ).exists()
        if user.type not in INSTITUTIONAL_TYPES or not actif_ici:
            raise PermissionDenied("Seuls le bureau de l'institution, ses agents et "
                                   "l'administrateur peuvent modifier ses rattachements.")
        if instance is not None and instance.membre_bureau:
            raise PermissionDenied("Le rattachement d'un membre du bureau ne se modifie que "
                                   "par le bureau ou l'administrateur.")
        touches = {c for c in self.CHAMPS_GOUVERNANCE if c in valeurs
                   and (instance is None or getattr(instance, c) != valeurs[c])}
        if not touches:
            return
        sans_bureau = not ContactInstitution.objects.filter(
            institution=institution, actif=True, membre_bureau=True,
        ).exists()
        if touches == {"membre_bureau"} and sans_bureau:
            return
        raise PermissionDenied("Le bureau et le suivi d'adhésion ne se modifient que par le "
                               "bureau de l'institution ou l'administrateur.")

    def perform_update(self, serializer):
        instance = serializer.instance
        institution = serializer.validated_data.get('institution', instance.institution)
        self._verifier_ecriture(instance.institution, serializer.validated_data, instance)
        if institution != instance.institution:
            self._verifier_ecriture(institution, serializer.validated_data)
        # Aussi à la mise à jour : réactiver un contact (actif False → True) est un
        # rattachement comme un autre, et laissait le même trou.
        self._ouvrir_les_droits(self._enregistrer(serializer))

    def perform_destroy(self, instance):
        if not (instance.utilisateur_id == self.request.user.id):
            self._verifier_ecriture(instance.institution, {"supprimer": True}, instance)
        instance.delete()

    def perform_create(self, serializer):
        self._verifier_ecriture(serializer.validated_data['institution'], serializer.validated_data)
        contact = self._enregistrer(serializer, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="ContactInstitution",
            objet_id=contact.id,
            commentaire=f"Création contact institution : {contact.utilisateur} pour {contact.institution.nom}",
        )
        self._ouvrir_les_droits(contact)

    @action(detail=False, methods=['get'], url_path='annuaire-association')
    def annuaire_association(self, request):
        """L'effectif d'une association, enrichi pour l'arborescence des équipes.

        Pourquoi une action plutôt que la liste ordinaire des contacts : l'écran a besoin, pour
        CHAQUE membre, de choses qui vivent dans quatre tables (le rattachement, le compte, la
        fiche bénévole, la ressource qui porte les compétences) et d'une cinquième pour savoir
        qui a déclaré ses créneaux. Les assembler côté navigateur demandait quatre listes
        complètes et autant d'occasions de les voir diverger ; les assembler ici coûte cinq
        requêtes, quel que soit l'effectif.

        Contrôle d'accès porté par l'action, comme pour la grille de disponibilités : le
        ViewSet qui l'héberge autorise une question ciblée sur une institution à tout rôle
        institutionnel (voir `get_queryset`), et il ne faut pas qu'une action qui sert des
        coordonnées en hérite. On exige donc d'être membre actif de l'association interrogée,
        ou administrateur -- et le module `annuaire_association` réserve en plus les
        coordonnées au bureau."""
        from .annuaire_association import annuaire

        institution_id = request.query_params.get("institution")
        if not institution_id:
            return Response({"error": "Paramètre `institution` requis."},
                            status=status.HTTP_400_BAD_REQUEST)
        institution = Institution.objects.filter(pk=institution_id).first()
        if institution is None:
            return Response({"error": "Institution inconnue."},
                            status=status.HTTP_404_NOT_FOUND)

        est_admin = administre(request, institution)
        if not est_admin and not ContactInstitution.objects.filter(
                institution=institution, utilisateur=request.user, actif=True).exists():
            raise PermissionDenied(
                "Vous devez être membre de cette association pour consulter son annuaire."
            )

        return Response(annuaire(institution, request))

    # Possible depuis la zone de formation (décision de Sylvain, 23/12/2026) : l'invitation crée
    # ou promeut un vrai compte (`User` est commun aux deux zones) et envoie un vrai courriel,
    # donc le courriel dit qu'il part d'une formation (`send_institution_account_email`) et le
    # site prévient avant l'envoi. Les droits restent ceux du compte réel, jamais du rôle prêté.
    @action(detail=False, methods=['post'], url_path='inviter',
            permission_classes=[IsInstitutionalActorOrBureau])
    def inviter(self, request):
        """Invite une personne à rejoindre l'annuaire d'une institution, par son seul email.

        Troisième geste du triptyque d'ajout (`+` à la main, import de fichier, invitation),
        qui n'existait jusqu'ici que pour une équipe (TeamViewSet.inviter_membre) et pour un
        bénévole sur un point. L'annuaire d'une institution, lui, ne pouvait se remplir qu'en
        saisissant les gens À LEUR PLACE — c'est-à-dire en devinant l'orthographe de leur nom et
        leur fonction, et sans qu'ils sachent qu'ils ont un compte.

        Même mécanique que l'invitation d'équipe, dont on reprend les deux règles acquises :
        - un compte existant n'est jamais recréé ; un simple utilisateur est PROMU acteur
          institutionnel, parce que c'est l'institution elle-même qui se porte garante de lui
          (beaucoup d'élus s'inscrivent avec une adresse personnelle) ;
        - jamais de rétrogradation : un compte déjà ADMIN/SECOURS/AUT_LOCALE/REGULATEUR garde
          son type.

        Prénom et nom sont facultatifs ici, contrairement à l'invitation d'équipe : on invite
        souvent depuis une adresse seule (`dgs@mairie-x.fr`), et exiger un nom qu'on ne connaît
        pas conduit à inventer « DGS DGS ». La personne complétera son identité à l'activation,
        qui est le seul endroit où elle est sûre.
        """
        institution_id = request.data.get('institution')
        institution = Institution.objects.filter(pk=institution_id).first() if institution_id else None
        if institution is None:
            return Response({"error": "Institution introuvable."}, status=status.HTTP_400_BAD_REQUEST)

        # On n'invite que chez soi : la même limite que pour une équipe. Un administrateur
        # arbitre les rattachements et n'est pas concerné.
        # ...ou chez une institution FILLE de la sienne : la mairie qui a créé la médiathèque
        # y invite ses membres, sinon son équipe naîtrait vide (voir creation_institution).
        from .creation_institution import gere_institution
        from .institution_attachment import est_type_associatif
        from .recrutement_association import peut_instruire
        if not IsInstitutionalActor().has_permission(request, self) and not peut_instruire(request.user, institution):
            return Response({"error": "Seul le bureau de l'association peut y inviter."},
                            status=status.HTTP_403_FORBIDDEN)
        # Un bénévole d'association reste un compte simple (règle du 11/11/2026, voir
        # imports.importer_benevoles_association) : l'appartenance vit dans ContactInstitution.
        associatif = est_type_associatif(getattr(institution.type, 'code', None))
        if not gere_institution(request.user, institution, est_administrateur_reel(request)):
            return Response(
                {"error": "Vous ne pouvez inviter que dans une institution dont vous êtes "
                          "membre, ou qui dépend de la vôtre."},
                status=status.HTTP_403_FORBIDDEN,
            )

        equipe = None
        equipe_id = request.data.get('equipe')
        if equipe_id:
            equipe = Team.objects.filter(pk=equipe_id, institution=institution).first()
            if equipe is None:
                return Response({"error": "Équipe inconnue pour cette institution."},
                                status=status.HTTP_400_BAD_REQUEST)

        email = (request.data.get('email') or '').strip().lower()
        if not email:
            return Response({"error": "L'adresse email est obligatoire."},
                            status=status.HTTP_400_BAD_REQUEST)
        fonction = (request.data.get('fonction') or '').strip()
        first_name = (request.data.get('first_name') or '').strip()
        last_name = (request.data.get('last_name') or '').strip()

        user = User.objects.filter(email_bidx=blind_index(email)).first()
        invite = False
        if user is None:
            user = User.objects.create_user(
                username=email, email=email, password=None,
                first_name=first_name, last_name=last_name,
                type=UserRole.SIMPLE_USER if associatif else UserRole.LOCAL_AUTHORITY,
                institution=institution, enabled=False, is_active=False,
            )
            invite = True
        elif user.type == UserRole.SIMPLE_USER and not associatif:
            user.type = UserRole.LOCAL_AUTHORITY
            user.save(update_fields=['type'])

        contact, cree = _get_or_create_contact_institution(
            institution, user, fonction or 'Membre')
        deja_dans_l_equipe = bool(equipe) and equipe.members.filter(pk=user.pk).exists()
        if not cree and not invite and (equipe is None or deja_dans_l_equipe):
            return Response(
                {"error": f"{email} figure déjà dans l'annuaire de {institution.nom}."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if equipe is not None:
            equipe.members.add(user)

        if invite:
            send_institution_account_email(request, user)
        audit_log(
            request=request, action_code="ENVOI_EMAIL", objet_type="ContactInstitution",
            objet_id=contact.id,
            commentaire=f"Invitation de {email} dans l'annuaire de {institution.nom}",
        )
        return Response(
            ContactInstitutionSerializer(contact, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )


class InstitutionDomaineViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):

    queryset = (
        InstitutionDomaine.objects.all()
    )

    serializer_class = (
        InstitutionDomaineSerializer
    )
    # Un domaine vaut preuve d'appartenance à l'inscription : tout compte connecté pouvait en
    # déclarer un pour la mairie de son choix (21/12/2026).
    permission_classes = [IsAdministrateurReelOuLecture]

    def perform_create(self, serializer):
        domaine = serializer.save(environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="InstitutionDomaine",
            objet_id=domaine.id,
            commentaire=f"Création domaine institution : {domaine.domaine} pour {domaine.institution.nom}",
        )
