# Personnes vulnérables, personnes recherchées, déclarations de sécurité, registre de présence.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.http import FileResponse, HttpResponse
from rest_framework.decorators import action
from rest_framework import viewsets, status, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
from . import role_crise
from .acces_limite import AccesParDomaineMixin, Domaine
import uuid
from .audit import audit_log
from .perimetre_admin import admin_sans_filtre, institution_regardee
from .depot_unique import DepotUniqueMixin
from .permissions import (
    administre,
    IsAdministrateurReelOuLecture,
    IsInstitutionalActor,
    IsOwnDeclarationOrInstitutional,
    INSTITUTIONAL_TYPES,
    user_can_view_photo,
    get_active_environment,
    get_effective_role,
    effective_role_or_none,
    nom_affichable,
    _peut_gerer_stock_point,
)
from .geo_lookup import commune_code_from_point, commune_secteur_codes
from .zone_scoping import _institution_commune_or_400, filter_queryset_to_viewer_zone
from .views_socle import TagLikeViewSetMixin, EnvironmentScopedViewSetMixin, _filter_actif, logger
from .views_implications import _notifier_institutions_impliquees_crise
from .pilotage_centres import suivre_occupation
from .models import (
    UserRole,
    DelegationCompetence,
    ContactInstitution,
    PointOperationnel,
    User,
    RegistrePresence,
    TypePersonneAccueillie,
    DeclarationSecurite,
    SituationDeclarant,
    RecherchePersonne,
    RecherchePersonneCommentaire,
    Notification,
    RecherchePersonneCommentairePhoto,
    RecherchePersonneLecture,
    RecherchePersonneLectureHistorique,
    AuditLog,
    RecherchePersonneHistorique,
    RecherchePersonnePhoto,
    TypeVulnerabilite,
    PersonneVulnerable,
    HabilitationRegistreVulnerables,
    QualiteDesignataire,
    VERSION_ENGAGEMENT_SECRET_REGISTRE,
    Commune,
)
from .serializers import (
    RecherchePersonnePhotoSerializer,
    RecherchePersonneSerializer,
    RecherchePersonneProcheSerializer,
    RecherchePersonneCommentaireSerializer,
    RecherchePersonneCommentairePhotoSerializer,
    RegistrePresenceSerializer,
    DeclarationSecuriteSerializer,
    RecherchePersonneHistoriqueSerializer,
    TypeVulnerabiliteSerializer,
    PersonneVulnerableSerializer,
    HabilitationRegistreVulnerablesSerializer,
)


def _commune_consultable_pour_secteurs(request, commune_code) -> bool:
    """La commune est-elle dans le périmètre de l'appelant, ou d'une délégation de gestion où il
    agit ? (Cercles anonymisés des personnes vulnérables.)"""
    from .delegation_gestion import delegations_de, zones_de
    from .geo_lookup import commune_secteur_codes
    from .zone_scoping import viewer_perimetre

    if get_effective_role(request) == UserRole.ADMINISTRATOR:
        return True
    zones = list(viewer_perimetre(request) or [])
    for d in delegations_de(request.user):
        zones.extend(zones_de(d))
    if not zones:
        return False
    secteur = None
    for niveau, code in zones:
        if niveau == "national":
            return True
        if niveau == "commune":
            if code == commune_code:
                return True
            continue
        if secteur is None:
            secteur = commune_secteur_codes(commune_code) or {}
            secteur.setdefault("departement_code", commune_code[:3] if commune_code[:2] in ("97", "98") else commune_code[:2])
        if code and secteur.get(f"{niveau}_code") == code:
            return True
    return False


class TypeVulnerabiliteViewSet(TagLikeViewSetMixin, viewsets.ModelViewSet):
    """Catalogue partagé des catégories de vulnérabilité (voir TypeVulnerabilite.__doc__) --
    même patron que RisqueMajeurTypeViewSet : extensible par tout acteur institutionnel, un item
    non prévu peut être ajouté à la volée, dédoublonné par nom via TagLikeViewSetMixin."""

    queryset = TypeVulnerabilite.objects.all()
    serializer_class = TypeVulnerabiliteSerializer

    def get_permissions(self):
        if self.action == 'create':
            return [IsInstitutionalActor()]
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsAdministrateurReelOuLecture()]
        return [permissions.IsAuthenticated()]


class PersonneVulnerableViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Registre communal des personnes vulnérables (voir PersonneVulnerable.__doc__) -- JAMAIS
    AllowAny (contrairement à HabitationViewSet) : donnée bien plus sensible, aucune lecture
    publique. Tout l'accès (lecture comme écriture) passe par core/vulnerabilites.py : réservé à
    la RCSC/aux RESPONSABLE désignés de la mairie compétente sur la commune, ou à une institution
    tierce avec une délégation de compétence active."""

    queryset = PersonneVulnerable.objects.select_related(
        'institution_declarante', 'zone', 'cree_par'
    ).prefetch_related('categories').all()
    serializer_class = PersonneVulnerableSerializer
    filterset_fields = ['commune_code', 'zone', 'actif']

    def get_permissions(self):
        return [IsInstitutionalActor()]

    def get_serializer(self, *args, **kwargs):
        """Toute fiche rendue est d'abord ouverte au coffre (core/coffre.py), en une demande pour
        la page entière, au nom de l'appelant. Un queryset est figé en liste : sans quoi le
        serializer le relirait en base, et rendrait des fiches restées scellées."""
        if args and not isinstance(args[0], (dict, str)):
            from . import coffre
            donnees = args[0]
            objets = [donnees] if isinstance(donnees, PersonneVulnerable) else list(donnees)
            coffre.ouvrir(objets, self.request, motif=f"Registre des personnes vulnérables : {self.action}")
            if not isinstance(donnees, PersonneVulnerable):
                args = (objets, *args[1:])
        return super().get_serializer(*args, **kwargs)

    def get_queryset(self):
        from .vulnerabilites import filter_personnes_vulnerables_queryset
        qs = super().get_queryset()
        if self.action == 'list':
            qs = _filter_actif(self.request, qs)
        return filter_personnes_vulnerables_queryset(self.request, qs)

    def _refuser_si_administrateur(self):
        """Écrire au registre est un acte de la collectivité, jamais de l'éditeur.

        Posé en tête de garde, et pas laissé au hasard de la chute des conditions : sans ce
        garde explicite, un administrateur sans rattachement se faisait renvoyer « aucune
        institution rattachée à votre compte », ce qui laissait croire à un défaut de
        configuration alors que c'est un refus de principe."""
        if get_effective_role(self.request) == UserRole.ADMINISTRATOR:
            raise PermissionDenied(
                "Le registre des personnes vulnérables est tenu par la collectivité, seule "
                "responsable de traitement : l'article R. 121-7 du CASF en réserve la tenue aux "
                "personnes nommément désignées par le maire. Un administrateur de la plateforme, "
                "sous-traitant au sens du RGPD, y a une lecture d'exploitation journalisée mais "
                "n'y inscrit, ne modifie et ne radie personne."
            )

    def _refuser_si_non_accede(self, commune_code):
        """Garde d'écriture, avec un refus qui dit LEQUEL des deux actes manque.

        Un 403 unique rendrait la page inexplicable : « vous n'êtes pas désigné, demandez-le au
        maire » et « il vous reste à signer votre engagement » appellent deux gestes différents,
        et le second est à un clic de l'utilisateur lui-même."""
        from .vulnerabilites import designation_en_place, engagement_secret_signe

        self._refuser_si_administrateur()
        if not designation_en_place(self.request, commune_code):
            raise PermissionDenied(
                "Vous n'êtes pas désigné pour tenir le registre des personnes vulnérables de "
                "cette commune. L'article R. 121-7 du CASF réserve cette tenue aux personnes "
                "nommément désignées par le maire — demandez votre habilitation à la mairie. "
                "Un administrateur de la plateforme ne peut pas inscrire à votre place : le "
                "registre appartient à la collectivité."
            )
        if not engagement_secret_signe(self.request.user):
            raise PermissionDenied(
                "Vous devez d'abord signer votre engagement au secret professionnel pour "
                "accéder au registre. Rendez-vous sur la page du registre : l'engagement vous "
                "sera présenté."
            )

    def _institution_declarante_or_400(self):
        # Volontairement `request.user.institution` (FK direct, le rattachement AUT_LOCALE/
        # "Vue Ma Collectivité") et PAS _resolve_institution_or_400 (basé sur ContactInstitution,
        # un mécanisme distinct et non synchronisé) -- c'est cette même source que
        # core/vulnerabilites.py utilise pour TOUT le contrôle d'accès (institution_accede_
        # commune), institution déclarante et institution vérifiée pour l'accès doivent être
        # la même, sous peine d'enregistrer une fiche pour une institution différente de celle
        # qui vient d'être validée.
        institution = getattr(self.request.user, 'institution', None)
        if institution is None:
            raise ValidationError(
                {"institution": "Aucune institution rattachée à votre compte."}
            )
        return institution

    def perform_create(self, serializer):
        # Le refus de principe AVANT la resolution de l'institution : un administrateur n'a pas
        # a s'entendre dire qu'il lui manque un rattachement.
        self._refuser_si_administrateur()
        institution = self._institution_declarante_or_400()
        commune_code = serializer.validated_data.get('commune_code') or institution.commune_code
        self._refuser_si_non_accede(commune_code)
        self._verifier_zone(serializer, institution)
        self._verifier_adresse_rattachee(serializer, commune_code)
        personne = serializer.save(
            environment=get_active_environment(self.request),
            institution_declarante=institution,
            commune_code=commune_code,
            cree_par=self.request.user,
        )
        self._rattacher_si_exacte(personne)
        audit_log(
            request=self.request, action_code="CREATION", objet_type="PersonneVulnerable",
            objet_id=personne.id, commentaire="Recensement personne vulnérable",
        )

    @staticmethod
    def _rattacher_si_exacte(personne):
        """À l'écriture, le backend a l'adresse en clair : si elle est mot pour mot une adresse
        du relevé de la commune, la fiche y est rattachée tout de suite. La carte et la
        simulation d'inondation situent ensuite la fiche par ce lien, sans rien ouvrir au coffre."""
        from . import coffre
        from .rattachement_adresses import cle_d_adresse, Releve
        adresse = personne.__dict__.get("adresse")
        if personne.adresse_ban_id or not adresse or isinstance(adresse, coffre.Scelle):
            return
        releve = Releve(personne.commune_code, personne.environment)
        trouvee = releve.par_cle.get(cle_d_adresse(adresse)) if releve.disponible else None
        if trouvee is not None and trouvee.ban_id:
            personne.adresse_ban_id = trouvee.ban_id
            personne.save(update_fields=["adresse_ban_id"])

    def _verifier_adresse_rattachee(self, serializer, commune_code):
        """Un lien vers une adresse ne s'enregistre que s'il désigne une adresse du relevé de la
        commune : on ne garde pas un identifiant qu'on ne saura jamais relire."""
        ban_id = serializer.validated_data.get("adresse_ban_id")
        if not ban_id:
            return
        from .models import AdresseSimuleeInondation
        if not AdresseSimuleeInondation.objects.filter(
                commune_code=commune_code, ban_id=ban_id, environment=get_active_environment(self.request)).exists():
            raise ValidationError({"adresse_ban_id": "Cette adresse n'est pas dans le relevé de la commune."})

    def _commune_demandee(self, request):
        institution = getattr(request.user, "institution", None)
        commune_code = (request.query_params.get("commune_code") or request.data.get("commune_code")
                        or getattr(institution, "commune_code", None) or "").strip()
        if not commune_code:
            raise ValidationError({"commune_code": "Précisez la commune."})
        return commune_code

    @action(detail=False, methods=["get"], url_path="adresses")
    def adresses(self, request):
        """GET /api/personnes-vulnerables/adresses/?q= -- les adresses de la commune qui
        correspondent à ce que l'agent tape, cherchées dans le relevé local (Base Adresse
        Nationale rapatriée par la simulation d'inondation). Rien de ce qui est tapé ici ne
        sort du serveur : c'est l'adresse d'une personne vulnérable."""
        from .rattachement_adresses import Releve

        commune_code = self._commune_demandee(request)
        self._refuser_si_non_accede(commune_code)
        releve = Releve(commune_code, get_active_environment(request))
        return Response({
            "releve_disponible": releve.disponible,
            "adresses": [{"ban_id": a.ban_id, "adresse": a.adresse}
                         for a in releve.chercher(request.query_params.get("q", "")) if a.ban_id],
        })

    @action(detail=False, methods=["post"], url_path="relever-adresses")
    def relever_adresses(self, request):
        """POST /api/personnes-vulnerables/relever-adresses/ -- demande le relevé des adresses de
        la commune auprès de la Base Adresse Nationale, sans simulation d'inondation : pour
        rattacher les fiches là où le risque n'est pas l'eau. En tâche de fond ; seul le code de
        la commune part."""
        from .tasks import relever_adresses_commune_task

        commune_code = self._commune_demandee(request)
        self._refuser_si_non_accede(commune_code)
        relever_adresses_commune_task.delay(commune_code, get_active_environment(request))
        return Response({"demande": True}, status=202)

    @action(detail=False, methods=["get"], url_path="rattachement")
    def rattachement(self, request):
        """GET /api/personnes-vulnerables/rattachement/ -- où en est le rattachement des fiches
        aux adresses de la commune, et ce qu'on propose pour celles qui ne le sont pas."""
        from .rattachement_adresses import Releve, etat_du_rattachement

        commune_code = self._commune_demandee(request)
        self._refuser_si_non_accede(commune_code)
        personnes = list(self.get_queryset().filter(commune_code=commune_code, actif=True))
        environment = get_active_environment(request)
        releve = Releve(commune_code, environment)
        from . import coffre
        from .rattachement_adresses import non_rattachees
        coffre.ouvrir(non_rattachees(personnes, releve), request, motif="Registre : rattachement aux adresses",
                      champs=["nom", "prenom", "adresse"])
        etat = etat_du_rattachement(personnes, releve)
        etat["releve_demande"] = False
        if not releve.disponible:
            from .rattachement_adresses import demander_le_releve
            etat["releve_demande"] = demander_le_releve(commune_code, environment)
        return Response(etat)

    @action(detail=True, methods=["post"], url_path="rattacher")
    def rattacher(self, request, pk=None):
        """POST /api/personnes-vulnerables/<id>/rattacher/ {ban_id} -- rattache la fiche à une
        adresse du relevé de sa commune ; `ban_id` vide la détache. Le texte de l'adresse saisi
        par l'agent n'est pas réécrit : c'est lui qui a parlé à la personne."""
        from .models import AdresseSimuleeInondation

        personne = self.get_object()
        self._refuser_si_non_accede(personne.commune_code)
        ban_id = (request.data.get("ban_id") or "").strip()
        if ban_id and not AdresseSimuleeInondation.objects.filter(
                commune_code=personne.commune_code, ban_id=ban_id, environment=personne.environment).exists():
            raise ValidationError({"ban_id": "Cette adresse n'est pas dans le relevé de la commune."})
        personne.adresse_ban_id = ban_id or None
        personne.save(update_fields=["adresse_ban_id", "date_maj"])
        audit_log(request=request, action_code="MODIFICATION", objet_type="PersonneVulnerable", objet_id=personne.id,
                  commentaire="Fiche rattachée à une adresse de la commune" if ban_id else "Fiche détachée de son adresse")
        return Response(self.get_serializer(personne).data)

    @action(detail=False, methods=["post"], url_path="rattacher-exactes")
    def rattacher_exactes(self, request):
        """POST /api/personnes-vulnerables/rattacher-exactes/ -- rattache d'un coup toutes les
        fiches dont l'adresse est, mot pour mot, une adresse du relevé. Les ressemblances, elles,
        se valident une à une : c'est une personne qu'on situe."""
        from .rattachement_adresses import Releve, etat_du_rattachement

        commune_code = self._commune_demandee(request)
        self._refuser_si_non_accede(commune_code)
        releve = Releve(commune_code, get_active_environment(request))
        personnes = {str(p.id): p for p in self.get_queryset().filter(commune_code=commune_code, actif=True)}
        from . import coffre
        from .rattachement_adresses import non_rattachees
        coffre.ouvrir(non_rattachees(personnes.values(), releve), request,
                      motif="Registre : rattachement des correspondances exactes", champs=["nom", "prenom", "adresse"])
        faites = []
        for fiche in etat_du_rattachement(personnes.values(), releve)["a_rattacher"]:
            if fiche["propositions"] and fiche["propositions"][0]["exacte"]:
                personne = personnes[fiche["id"]]
                personne.adresse_ban_id = fiche["propositions"][0]["ban_id"]
                personne.save(update_fields=["adresse_ban_id", "date_maj"])
                faites.append(personne.id)
        if faites:
            audit_log(request=request, action_code="MODIFICATION", objet_type="PersonneVulnerable", objet_id=None,
                      exposition=AuditLog.Exposition.LISTE_SANS_COORDONNEES, objets_ids=faites,
                      commentaire=f"{len(faites)} fiche(s) rattachée(s) à leur adresse (correspondance exacte), commune {commune_code}")
        # Les fiches déjà en mémoire, déjà ouvertes : relire la base les rendrait scellées.
        return Response(etat_du_rattachement(list(personnes.values()), releve)
                        | {"rattachees_a_l_instant": len(faites)})

    def _verifier_zone(self, serializer, institution):
        """Le quartier d'une fiche est une zone de l'institution qui la déclare (23/12/2026)."""
        zone = serializer.validated_data.get('zone')
        if zone is not None and institution is not None and zone.institution_id != institution.id:
            raise ValidationError({"zone": "Ce quartier n'est pas une zone de votre collectivité."})

    def perform_update(self, serializer):
        self._refuser_si_non_accede(serializer.instance.commune_code)
        # La commune d'une fiche ne change pas par une modification (23/12/2026) : elle passait
        # dans le registre d'une autre commune, que la garde ci-dessus ne regardait pas.
        nouvelle = serializer.validated_data.get('commune_code')
        if nouvelle and nouvelle != serializer.instance.commune_code:
            raise ValidationError({"commune_code": (
                "La commune d'une fiche ne se modifie pas : radiez-la et recensez la personne "
                "dans le registre de sa nouvelle commune.")})
        self._verifier_zone(serializer, serializer.instance.institution_declarante)
        self._verifier_adresse_rattachee(serializer, serializer.instance.commune_code)
        serializer.save()
        if "adresse" in serializer.validated_data and "adresse_ban_id" not in serializer.validated_data:
            serializer.instance.adresse_ban_id = None   # nouvelle adresse : l'ancien lien ne vaut plus
            serializer.instance.save(update_fields=["adresse_ban_id"])
        self._rattacher_si_exacte(serializer.instance)
        audit_log(
            request=self.request, action_code="MODIFICATION", objet_type="PersonneVulnerable",
            objet_id=serializer.instance.id, commentaire="Modification fiche personne vulnérable",
        )

    def perform_destroy(self, instance):
        # Radiation = désactivation, jamais suppression physique d'une donnée sensible (même
        # patron que RisqueCommunal.actif).
        self._refuser_si_non_accede(instance.commune_code)
        instance.actif = False
        instance.save(update_fields=['actif'])
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="PersonneVulnerable",
            objet_id=instance.id, commentaire="Radiation personne vulnérable",
        )


    @action(detail=False, methods=["get"], url_path="exposition")
    def exposition(self, request):
        """GET /api/personnes-vulnerables/exposition/ -- pour chaque fiche de la commune, le
        niveau d'eau qui atteint son adresse d'après la simulation d'inondation. Réservé aux
        personnes habilitées, comme toute lecture nominative du registre. `seuils` : identifiant
        de fiche -> niveau en mètres, ou `null` si l'adresse reste au sec ; une fiche absente
        n'a pas pu être située."""
        from .enjeux_exposes import seuils_du_registre

        institution = getattr(request.user, "institution", None)
        commune_code = (request.query_params.get("commune_code")
                        or getattr(institution, "commune_code", None) or "").strip()
        self._refuser_si_administrateur()
        if not commune_code:
            raise ValidationError({"commune_code": "Précisez la commune."})
        self._refuser_si_non_accede(commune_code)
        personnes = list(self.get_queryset().filter(commune_code=commune_code, actif=True))
        from . import coffre
        from .rattachement_adresses import Releve, degats_constates, non_rattachees
        coffre.ouvrir(non_rattachees(personnes, Releve(commune_code, get_active_environment(request))), request,
                      motif="Registre : exposition à l'inondation", champs=["adresse"])
        seuils = seuils_du_registre(personnes, commune_code, get_active_environment(request))
        degats = degats_constates(personnes, Releve(commune_code, get_active_environment(request)), get_active_environment(request))
        return Response({
            "seuils": {str(identifiant): seuil for identifiant, seuil in seuils.items()},
            # Ce qui a été constaté à l'adresse de la fiche pendant une crise (estimation des dégâts).
            "degats": {str(identifiant): etat for identifiant, etat in degats.items()},
            "non_situees": len(personnes) - len(seuils),
        })

    @action(detail=False, methods=["get"], url_path="secteurs")
    def secteurs(self, request):
        """GET /api/personnes-vulnerables/secteurs/ -- pour la carte : un cercle par personne
        vulnérable, jamais un point (voir core/secteurs_vulnerables.py).

        Ouvert à TOUS les acteurs institutionnels (décision de Sylvain, 16/11/2026) : une équipe
        sur le terrain doit savoir qu'il y a quelqu'un à aller voir par ici, sans être habilitée
        à lire le registre. C'est possible parce que la réponse ne contient rien du registre :
        des cercles sans propriété, décalés du domicile, élargis en habitat isolé, et un libellé
        fixe. Aucune lecture anonyme pour autant (permission de la vue). Le registre lui-même
        -- noms, adresses, besoins -- reste réservé aux personnes désignées par le maire.

        D'où le queryset pris à la source et non `get_queryset()`, qui ne rend les fiches qu'aux
        personnes habilitées. Chaque consultation est inscrite à la main courante, avec les
        identifiants des fiches montrées et rien de leur contenu."""
        from . import secteurs_vulnerables

        institution = getattr(request.user, "institution", None)
        commune_code = (request.query_params.get("commune_code")
                        or getattr(institution, "commune_code", None) or "").strip()
        if not commune_code:
            raise ValidationError({"commune_code": "Précisez la commune."})
        if not _commune_consultable_pour_secteurs(request, commune_code):
            # Le paramètre était libre (21/11/2026) : n'importe quel acteur obtenait les cercles
            # de n'importe quelle commune. Désormais : son périmètre (sa zone, les communes que
            # lui ouvre une crise ou une convention) et les délégations de gestion où il agit.
            raise PermissionDenied("Cette commune n'est pas dans votre périmètre.")

        environment = get_active_environment(request)
        personnes = list(PersonneVulnerable.objects.filter(
            commune_code=commune_code, actif=True, environment=environment))
        resultat = secteurs_vulnerables.secteurs(personnes, commune_code, environment, request)
        fiches = resultat.pop("_fiches")
        # Aucune adresse connue : le relevé simple est demandé ici, pour sa propre commune
        # seulement. Les secteurs ne dépendent pas d'une simulation d'inondation.
        resultat["releve_demande"] = False
        if not resultat["releve_disponible"] and commune_code == getattr(institution, "commune_code", None):
            from .rattachement_adresses import demander_le_releve
            resultat["releve_demande"] = demander_le_releve(commune_code, environment)
        audit_log(
            request=request, action_code="LECTURE", objet_type="PersonneVulnerable", objet_id=None,
            exposition=AuditLog.Exposition.LISTE_SANS_COORDONNEES, objets_ids=fiches,
            commentaire=f"Carte : secteurs des personnes vulnérables, commune {commune_code} : "
                        f"{resultat['situees']} cercle(s), {resultat['non_situees']} fiche(s) non située(s)",
        )
        return Response(resultat)

    @action(detail=False, methods=["get"], url_path="pdf")
    def pdf(self, request):
        """GET /api/personnes-vulnerables/pdf/ -- le registre d'une commune, à imprimer.

        C'est l'annexe nominative du plan communal de sauvegarde. Elle se sort d'ici et de
        nulle part ailleurs, par quelqu'un qui pourrait aussi y inscrire : désigné par le maire
        (ou par délégation de compétence) ET engagé au secret. La garde est celle de l'écriture,
        pas celle de la lecture, pour une raison précise : l'administrateur de la plateforme lit
        le registre pour l'exploiter, mais sortir sur papier la liste des personnes vulnérables
        d'une commune n'est pas un acte d'exploitation -- c'est un acte de la collectivité.

        Rien n'est stocké (voir core/registre_vulnerables_pdf.py). L'édition est inscrite à la
        main courante avec les identifiants des fiches et leur nombre, jamais leur contenu."""
        from .registre_vulnerables_pdf import generer_pdf_registre, lignes_du_registre, nombre_de_fiches

        institution = getattr(request.user, "institution", None)
        commune_code = (request.query_params.get("commune_code")
                        or getattr(institution, "commune_code", None) or "").strip()
        self._refuser_si_administrateur()
        if not commune_code:
            raise ValidationError({"commune_code": "Précisez la commune dont vous éditez le registre."})
        self._refuser_si_non_accede(commune_code)

        personnes = list(self.get_queryset().filter(commune_code=commune_code, actif=True))
        from . import coffre
        coffre.ouvrir(personnes, request, motif="Registre : édition PDF")
        # Le niveau d'eau qui atteint chaque adresse, d'après la simulation (hypothèse) : qui
        # tient le registre doit savoir chez qui aller en premier quand l'eau monte.
        from .enjeux_exposes import seuils_du_registre
        seuils = seuils_du_registre(personnes, commune_code, get_active_environment(request))
        for personne in personnes:
            personne.seuil_inondation = seuils.get(personne.id, "inconnu")
        groupes = lignes_du_registre(personnes)
        commune = Commune.objects.filter(code=commune_code).values_list("nom", flat=True).first()
        libelle = f"{commune} ({commune_code})" if commune else f"commune {commune_code}"
        pdf = generer_pdf_registre(
            groupes, commune=libelle,
            edite_par=nom_affichable(request.user, request) or request.user.username,
        )

        audit_log(
            request=request, action_code="EXPORT", objet_type="PersonneVulnerable", objet_id=None,
            exposition=AuditLog.Exposition.EXPORT, objets_ids=[p.id for p in personnes],
            commentaire=f"Édition PDF du registre des personnes vulnérables, commune {commune_code} : "
                        f"{nombre_de_fiches(groupes)} fiche(s)",
        )

        reponse = HttpResponse(pdf, content_type="application/pdf")
        reponse["Content-Disposition"] = f'attachment; filename="registre-personnes-vulnerables-{commune_code}.pdf"'
        return reponse


class HabilitationRegistreVulnerablesViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Désignations nominatives au registre des personnes vulnérables (art. R. 121-7 du CASF).

    Deux actes y vivent, séparés exprès :

    - **Désigner** (`create`, `retirer`) : acte de la collectivité. Le désignant déclare sa
      qualité — maire, adjoint, ou agent habilité par le maire — et l'atteste sur l'honneur. La
      plateforme ne peut pas vérifier qu'un compte est bien celui du maire ; l'attestation est
      précisément le mécanisme qui fait porter la responsabilité de cette déclaration sur son
      auteur, nommément et horodatée.
    - **S'engager** (`signer-engagement`) : acte personnel du désigné, qui s'oblige au secret
      professionnel. Tant qu'il n'est pas pris, la désignation n'ouvre aucune fiche.

    `mon-etat` est l'unique source de ces informations pour le front : le texte de l'engagement
    et le rappel du bandeau viennent du serveur et non du code de la page, parce qu'un texte
    juridique signé doit avoir une version et une seule origine."""

    queryset = HabilitationRegistreVulnerables.objects.select_related(
        'institution', 'utilisateur', 'accordee_par', 'retiree_par'
    ).all()
    serializer_class = HabilitationRegistreVulnerablesSerializer
    filterset_fields = ['institution', 'utilisateur', 'actif']

    def get_permissions(self):
        return [IsInstitutionalActor()]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if admin_sans_filtre(self.request, self):
            return qs
        institution = institution_regardee(self.request)
        # Chacun voit sa propre désignation ; les membres de la collectivité voient celles de
        # leur collectivité. Savoir qui tient le registre n'est pas une donnée du registre :
        # c'est l'organisation interne de la mairie, et R. 121-2 lui impose déjà d'informer ses
        # habitants de l'existence du dispositif.
        filtre = Q(utilisateur=user)
        if institution is not None:
            filtre |= Q(institution=institution)
        return qs.filter(filtre)

    #: Se désigner soi-même n'est admis qu'au maire et à ses adjoints : eux détiennent la
    #: compétence, et sans cela une commune qui démarre n'aurait personne pour ouvrir le
    #: registre (le premier compte de la mairie est celui du maire ou d'un adjoint). Un agent,
    #: lui, doit avoir été désigné par quelqu'un d'autre — c'est tout l'objet de R. 121-7.
    QUALITES_AUTO_DESIGNATION = {QualiteDesignataire.MAIRE, QualiteDesignataire.ADJOINT}

    VALEURS_VRAIES = {True, 1, "true", "True", "1", "on", "oui"}

    def _collectivite_du_designant(self):
        institution = getattr(self.request.user, 'institution', None)
        if institution is None:
            raise ValidationError(
                {"institution": "Aucune collectivité rattachée à votre compte : impossible de "
                                "désigner pour le registre d'une commune."}
            )
        if get_effective_role(self.request) != UserRole.LOCAL_AUTHORITY:
            raise PermissionDenied(
                "Seule la collectivité détentrice du registre peut désigner qui le tient "
                "(art. R. 121-7 du CASF). Un administrateur de la plateforme, qui n'est que "
                "sous-traitant au sens du RGPD, ne peut pas se substituer au maire."
            )
        from .vulnerabilites import detient_le_registre
        if not detient_le_registre(institution):
            # Avoir son siège dans la commune ne fait pas d'une institution la détentrice de son
            # registre (22/12/2026) : seuls la mairie, son CCAS ou son CIAS désignent.
            raise PermissionDenied(
                "Le registre des personnes vulnérables est tenu par la mairie, son CCAS ou son "
                "CIAS (art. R. 121-7 du CASF) : votre institution ne peut pas désigner qui le tient.")
        from .delegation_gestion import contexte_delegue
        if contexte_delegue(self.request) is not None:
            # Une AASC qui agit pour la mairie n'est pas « la collectivité » au sens de
            # R. 121-7 : elle ne peut ni se désigner ni désigner quelqu'un pour le registre.
            raise PermissionDenied(
                "Le registre des personnes vulnérables n'est pas compris dans la délégation de "
                "gestion : seuls le maire ou les agents qu'il désigne peuvent désigner qui le tient.")
        return institution

    def _qualite_et_attestation(self):
        qualite = (self.request.data.get('qualite_accordant') or '').strip().upper()
        if qualite not in QualiteDesignataire.values:
            raise ValidationError({"qualite_accordant": (
                "Précisez à quel titre vous désignez : maire, adjoint au maire, ou personnel de "
                "mairie habilité par le maire à désigner."
            )})
        if self.request.data.get('attestation_accordant') not in self.VALEURS_VRAIES:
            raise ValidationError({"attestation_accordant": (
                "La désignation suppose que vous certifiiez sur l'honneur votre qualité et "
                "votre droit de désigner pour le registre communal (art. R. 121-7 du CASF)."
            )})
        return qualite

    def perform_create(self, serializer):
        institution = self._collectivite_du_designant()
        qualite = self._qualite_et_attestation()
        designe = serializer.validated_data.get('utilisateur')

        if designe is None:
            raise ValidationError({"utilisateur": "Indiquez la personne que vous désignez."})
        # R. 121-7 ne permet de désigner que des agents de la commune, de son CCAS ou de son
        # CIAS : un compte extérieur passe par une délégation de compétence à son institution,
        # pas par une désignation individuelle.
        # Un rattachement actif à la collectivité, et pas seulement son contexte de travail
        # (23/12/2026) : le cadre d'une association qui gère la commune par délégation bascule
        # son contexte sur la mairie, et passait pour un agent.
        from .delegation_gestion import est_delegue
        if not (ContactInstitution.objects.filter(utilisateur=designe, institution=institution, actif=True).exists()
                or (designe.institution_id == institution.id and not est_delegue(designe, institution))):
            raise ValidationError({"utilisateur": (
                "Cette personne n'est pas rattachée à votre collectivité. Une institution "
                "extérieure accède au registre par une délégation de compétence, pas par une "
                "désignation nominative."
            )})
        if designe.id == self.request.user.id and qualite not in self.QUALITES_AUTO_DESIGNATION:
            raise ValidationError({"utilisateur": (
                "Un agent ne peut pas se désigner lui-même : l'habilitation doit émaner du "
                "maire ou d'un adjoint. Demandez-lui de vous désigner."
            )})
        if HabilitationRegistreVulnerables.objects.filter(
            institution=institution, utilisateur=designe, actif=True,
        ).exists():
            raise ValidationError({"utilisateur": (
                "Cette personne est déjà habilitée pour cette collectivité."
            )})

        habilitation = serializer.save(
            environment=get_active_environment(self.request),
            institution=institution,
            accordee_par=self.request.user,
            qualite_accordant=qualite,
            attestation_accordant=True,
        )
        audit_log(
            request=self.request, action_code="HABILITATION_REGISTRE",
            objet_type="HabilitationRegistreVulnerables", objet_id=habilitation.id,
            commentaire=(
                f"Désignation de {designe.username} au registre des personnes vulnérables, "
                f"attestée sur l'honneur au titre : {habilitation.get_qualite_accordant_display()}"
            ),
        )

    def perform_update(self, serializer):
        # Seuls la fonction et l'échéance se modifient : tout ce qui constate l'acte est en
        # lecture seule côté sérialiseur, et le retrait a son action dédiée.
        self._collectivite_du_designant()
        if serializer.instance.institution_id != getattr(self.request.user, 'institution_id', None):
            raise PermissionDenied("Cette désignation n'est pas celle de votre collectivité.")
        habilitation = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION",
            objet_type="HabilitationRegistreVulnerables", objet_id=habilitation.id,
            commentaire="Modification d'une habilitation au registre des personnes vulnérables",
        )

    def perform_destroy(self, instance):
        raise PermissionDenied(
            "Une habilitation ne se supprime pas : elle se retire, avec son motif, pour qu'on "
            "puisse toujours établir qui avait accès au registre à une date donnée. Utilisez "
            "l'action « retirer »."
        )

    @action(detail=True, methods=['post'], url_path='retirer')
    def retirer(self, request, pk=None):
        """Retrait d'une habilitation — jamais une suppression : la trace de qui a été habilité,
        par qui et jusqu'à quand est ce qui permet de répondre, un an plus tard, à « qui avait
        accès au registre le jour de la canicule ? »."""
        habilitation = self.get_object()
        institution = self._collectivite_du_designant()
        if habilitation.institution_id != institution.id:
            raise PermissionDenied("Cette désignation n'est pas celle de votre collectivité.")
        motif = (request.data.get('motif') or '').strip()
        if not motif:
            return Response(
                {"motif": "Indiquez pourquoi l'habilitation est retirée (départ, changement de "
                          "fonction, fin de mission...)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not habilitation.actif:
            return Response(
                {"detail": "Cette habilitation est déjà retirée."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        habilitation.actif = False
        habilitation.retiree_par = request.user
        habilitation.date_retrait = timezone.now()
        habilitation.motif_retrait = motif
        habilitation.save(update_fields=['actif', 'retiree_par', 'date_retrait', 'motif_retrait'])
        audit_log(
            request=request, action_code="HABILITATION_REGISTRE",
            objet_type="HabilitationRegistreVulnerables", objet_id=habilitation.id,
            commentaire=f"Retrait de l'habilitation de {habilitation.utilisateur.username} : {motif}",
        )
        return Response(self.get_serializer(habilitation).data)

    @action(detail=False, methods=['get'], url_path='candidats')
    def candidats(self, request):
        """Personnes désignables, dans l'ordre où il est utile de les voir.

        **La source est volontairement `User.institution` (la FK) et non ContactInstitution.**
        Les deux mécanismes de rattachement coexistent et ne sont pas synchronisés (voir
        UserViewSet.get_queryset et PersonneVulnerableViewSet._institution_declarante_or_400) ;
        or c'est la FK qui gouverne TOUT le contrôle d'accès au registre. Proposer des candidats
        venus de l'autre relation fabriquerait des habilitations mortes : prononcées, affichées
        comme actives, et n'ouvrant jamais aucune fiche.

        Les membres de la RCSC et les RESPONSABLE remontent en tête : ce sont eux qu'un maire
        cherche en premier, sans que cette appartenance ouvre quoi que ce soit par elle-même."""
        from .vulnerabilites import utilisateur_a_acces_rcsc

        institution = self._collectivite_du_designant()
        deja = set(
            HabilitationRegistreVulnerables.objects
            .filter(institution=institution, actif=True)
            .values_list('utilisateur_id', flat=True)
        )
        lignes = []
        from .recherche_chiffree import trier
        # Les agents rattachés, pas les délégués de gestion basculés sur la mairie (23/12/2026).
        from .delegation_gestion import est_delegue
        membres = set(ContactInstitution.objects.filter(institution=institution, actif=True)
                      .values_list('utilisateur_id', flat=True))
        agents = [u for u in User.objects.filter(Q(pk__in=membres) | Q(institution=institution), is_active=True)
                  if u.pk in membres or not est_delegue(u, institution)]
        for user in trier(agents, 'last_name', 'first_name', 'username'):
            lignes.append({
                "id": str(user.id),
                "nom": nom_affichable(user, request) or user.username,
                "email": user.email,
                "deja_habilite": user.id in deja,
                "rcsc": utilisateur_a_acces_rcsc(user, institution),
            })
        lignes.sort(key=lambda l: (l["deja_habilite"], not l["rcsc"], l["nom"].lower()))
        return Response(lignes)

    @action(detail=False, methods=['get'], url_path='mon-etat')
    def mon_etat(self, request):
        """Tout ce que la page du registre doit savoir avant d'afficher quoi que ce soit :
        suis-je désigné, me reste-t-il à signer, puis-je désigner, et quels textes afficher."""
        from .vulnerabilites import (
            RAPPEL_SECRET_BANDEAU,
            TEXTE_ENGAGEMENT_SECRET,
            engagement_secret_signe,
            habilitation_active,
        )

        user = request.user
        institution = getattr(user, 'institution', None)
        role = get_effective_role(request)
        habilitation = habilitation_active(user, institution, get_active_environment(request))
        signe = engagement_secret_signe(user)

        # Un administrateur n'est jamais désigné : il lit pour l'exploitation et le support, et
        # n'écrit pas (voir core/vulnerabilites.py). On le lui dit explicitement plutôt que de
        # le laisser buter sur un 403 au premier enregistrement.
        administrateur = role == UserRole.ADMINISTRATOR
        a_un_titre = administrateur or habilitation is not None or (
            institution is not None and _delegation_registre_active(institution, get_active_environment(request))
        )

        return Response({
            "institution": str(institution.id) if institution else None,
            "institution_nom": institution.nom if institution else None,
            "habilitation": (
                self.get_serializer(habilitation).data if habilitation else None
            ),
            "a_un_titre": a_un_titre,
            "lecture_seule_administrateur": administrateur,
            "engagement_signe": signe,
            "engagement_a_signer": a_un_titre and not signe,
            "engagement_signe_le": user.engagement_secret_registre_le,
            "engagement_version_signee": user.engagement_secret_registre_version or None,
            "engagement_version_courante": VERSION_ENGAGEMENT_SECRET_REGISTRE,
            "texte_engagement": TEXTE_ENGAGEMENT_SECRET,
            "rappel_bandeau": RAPPEL_SECRET_BANDEAU,
            "peut_designer": role == UserRole.LOCAL_AUTHORITY and institution is not None,
        })

    @action(detail=False, methods=['post'], url_path='signer-engagement')
    def signer_engagement(self, request):
        """Signature de l'engagement au secret professionnel, par le désigné lui-même.

        Refusée à qui n'a aucun titre d'accès : une signature qui n'engage personne sur rien
        encombrerait le journal et laisserait croire à une habilitation."""
        from .vulnerabilites import engagement_secret_signe, habilitation_active

        user = request.user
        institution = getattr(user, 'institution', None)
        administrateur = get_effective_role(request) == UserRole.ADMINISTRATOR
        a_un_titre = administrateur or habilitation_active(user, institution, get_active_environment(request)) is not None or (
            institution is not None and _delegation_registre_active(institution, get_active_environment(request))
        )
        if not a_un_titre:
            raise PermissionDenied(
                "Vous n'avez pas de titre d'accès au registre : il n'y a rien à signer. "
                "Demandez d'abord votre habilitation au maire."
            )
        if request.data.get('accepte') not in self.VALEURS_VRAIES:
            return Response(
                {"accepte": "L'engagement doit être accepté explicitement."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.engagement_secret_registre_le = timezone.now()
        user.engagement_secret_registre_version = VERSION_ENGAGEMENT_SECRET_REGISTRE
        user.save(update_fields=[
            'engagement_secret_registre_le', 'engagement_secret_registre_version',
        ])
        audit_log(
            request=request, action_code="ENGAGEMENT_SECRET", objet_type="User",
            objet_id=user.id,
            commentaire=(
                "Engagement au secret professionnel sur le registre des personnes vulnérables "
                f"(version {VERSION_ENGAGEMENT_SECRET_REGISTRE})"
            ),
        )
        return Response({
            "engagement_signe": engagement_secret_signe(user),
            "engagement_signe_le": user.engagement_secret_registre_le,
            "engagement_version_signee": user.engagement_secret_registre_version,
        })


def _delegation_registre_active(institution, environment=None) -> bool:
    """Une délégation de compétence « Recensement personnes vulnérables » vit-elle sur cette
    institution ? Sans viser une commune : sert seulement à savoir si la personne a un titre
    qui justifie de lui faire signer l'engagement."""
    from .vulnerabilites import NOM_COMPETENCE_VULNERABILITES

    from .vulnerabilites import _dans_la_zone
    return _dans_la_zone(DelegationCompetence.objects.filter(
        institution_cible=institution,
        competence__nom=NOM_COMPETENCE_VULNERABILITES,
        active=True,
    ), environment).filter(Q(date_fin__isnull=True) | Q(date_fin__gt=timezone.now())).exists()


def _notifier_lecteurs_et_createur_recherche(request, recherche, titre, message):
    """Notifie toute personne ayant consulté la fiche (RecherchePersonneLecture), sauf l'auteur de
    l'action et le proche, prévenu à part et sans détail (_prevenir_le_proche)."""
    destinataires_ids = set(
        RecherchePersonneLecture.objects.filter(recherche=recherche)
        .values_list('utilisateur_id', flat=True)
    )
    destinataires_ids -= {request.user.id, recherche.createur_id}
    for user_id in destinataires_ids:
        Notification.objects.create(
            utilisateur_id=user_id, titre=titre, message=message, environment=recherche.environment,
        )


def _prevenir_le_proche(request, recherche, titre, corps, courriel=False):
    """Le proche qui a déposé la fiche, ou pour qui une structure l'a déposée : cloche et
    application, puis courriel si demandé (31/12/2026). Ni nom, ni lieu, ni état de santé : la
    suite se dit de vive voix. Ne lève jamais."""
    from .alerte_population import MARQUE_EXERCICE
    from .notifications_application import prevenir

    essai = bool(recherche.crise_id and recherche.crise.essai)
    if essai:
        titre = f"{MARQUE_EXERCICE} {titre}"
    createur = recherche.createur
    pour_autrui = bool(recherche.enregistre_pour_autrui_par_id)
    page = f"/recherches-personnes/{recherche.pk}"
    if createur is not None and createur.pk != request.user.pk:
        prevenir(createur, titre, corps, urgent=courriel and not essai, lien=page, crise=recherche.crise,
                 environment=recherche.environment)
    if not courriel:
        return
    # Saisie par une structure : le proche n'a pas de compte, son adresse est sur la fiche. Un
    # essai n'écrit jamais à quelqu'un d'extérieur.
    adresse = recherche.contact_email if pour_autrui else getattr(createur, "email", "")
    if not adresse or (essai and pour_autrui) or (not pour_autrui and createur.pk == request.user.pk):
        return
    try:
        from django.conf import settings

        from .branding import send_branded_mail_env_aware
        suite = "" if pour_autrui else (
            f"\n\nVotre fiche reste consultable, une fois connecté :\n{settings.SERVER_URL.rstrip('/')}{page}")
        send_branded_mail_env_aware(
            request, getattr(request.user, "institution", None), subject=titre,
            message=f"Bonjour,\n\n{corps}{suite}\n\n{{signature}}",
            recipient_list=[adresse], fail_silently=True)
    except Exception:
        logger.exception("Proche non prévenu par courriel (recherche %s).", recherche.pk)


class _InstitutionOuAuteurDeLaFiche(IsInstitutionalActor):
    """Le proche relit la fiche qu'il a déposée, elle seule (31/12/2026)."""

    def has_permission(self, request, view):
        if super().has_permission(request, view):
            return True
        if not request.user.is_authenticated or not request.user.enabled:
            return False
        try:
            return RecherchePersonne.objects.filter(pk=view.kwargs.get("pk"), createur=request.user).exists()
        except (DjangoValidationError, ValueError):
            return False


def recherches_visibles(request, fiches):
    """Les fiches du territoire de responsabilité (décision de Sylvain du 31/12/2026) : celles des
    crises que l'appelant suit, celles qu'il a déposées ou que sa structure a enregistrées. Une
    fiche SANS crise se rattache par sa ville ; ville introuvable (faute de frappe), elle va aux
    préfectures, SDIS et autres niveaux départementaux et plus : jamais visible de personne."""
    from .habitations import _institution_couvre_commune
    from .models import Commune, Institution

    if get_effective_role(request) == UserRole.ADMINISTRATOR:
        return fiches
    miennes = role_crise.institutions_de(request)
    suivies = role_crise.crises_suivies(request, fiches.exclude(crise=None).values("crise_id"))
    # `ville` est chiffrée : comparée ici, jamais en SQL.
    sans_crise = []
    mes_institutions = list(Institution.objects.filter(pk__in=miennes))
    # Crise départementale ou plus (02/01/2027) : comme sans crise, par la ville de la personne.
    etendues = role_crise.crises_etendues(request, fiches.exclude(crise=None).values("crise_id"))
    for pk, ville in fiches.filter(Q(crise=None) | Q(crise_id__in=etendues)).values_list("pk", "ville"):
        communes = list(Commune.objects.filter(nom__iexact=(ville or "").strip()).values_list("code", flat=True)[:50])
        larges = any(i.secteur_niveau_effectif in ("departement", "region", "national") for i in mes_institutions)
        if (larges and not communes) or any(_institution_couvre_commune(i, c) for i in mes_institutions for c in communes):
            sans_crise.append(pk)
    return fiches.filter(Q(crise_id__in=suivies) | Q(createur=request.user)
                         | Q(enregistre_pour_autrui_par_id__in=miennes) | Q(pk__in=sans_crise))


class _DeRechercheVisible:
    """Commentaires, historique et photos suivent la visibilité de leur fiche."""

    chemin_recherche = "recherche"

    def get_queryset(self):
        fiches = RecherchePersonne.objects.filter(environment=get_active_environment(self.request))
        return super().get_queryset().filter(
            **{f"{self.chemin_recherche}__in": recherches_visibles(self.request, fiches).values("pk")})


class RecherchePersonneViewSet(DepotUniqueMixin, AccesParDomaineMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    domaine_acces = Domaine.PERSONNES   # accès limité : core/acces_limite.py

    # crise_nom déréférence crise (FK) ; dernier_commentaire/nb_photos_dernier_commentaire/
    # date_dernier_commentaire/etat_utilisateur touchent tous commentaires (reverse FK), voir
    # RecherchePersonneSerializer._dernier_commentaire (dédupliqué à 1 requête/fiche).
    queryset = (
        RecherchePersonne.objects
        .select_related('crise')
        .order_by("-date_creation")
    )

    serializer_class = (
        RecherchePersonneSerializer
    )

    # Historique : IsInstitutionalActor pour TOUT (y compris le dépôt), posé le 2026-09-18 pour
    # coller à la page RGPD ("réservé aux comptes institutionnels"). Revu le 08/10 : le DÉPÔT
    # d'une fiche (create) doit rester ouvert à tout compte authentifié -- un citoyen dont un
    # proche a disparu pendant une crise n'a aucune raison d'être rattaché à une institution
    # pour signaler sa disparition, c'est structurellement la même logique que Request/Offer/
    # Information (dépôt public). Seules la CONSULTATION du registre et sa gestion (liste,
    # détail, archiver, retrouver...) restent réservées aux acteurs institutionnels : c'est là
    # qu'est la donnée sensible sur un tiers (photo, description physique) qui a motivé le
    # correctif RGPD initial, pas le fait de signaler sa propre recherche.
    def get_permissions(self):
        if self.action in ('create', 'mes_recherches'):
            return [permissions.IsAuthenticated()]
        if self.action in ('retrieve', 'preview'):
            return [_InstitutionOuAuteurDeLaFiche()]
        return [IsInstitutionalActor()]

    def get_serializer_class(self):
        # Le proche ne lit que ce qu'il a déposé et où en est la recherche : ni commentaires des
        # équipes, ni circonstances.
        if self.action in ('retrieve', 'mes_recherches') \
                and effective_role_or_none(self.request) not in INSTITUTIONAL_TYPES:
            return RecherchePersonneProcheSerializer
        return super().get_serializer_class()

    @action(detail=False, methods=["get"], url_path="mes-recherches")
    def mes_recherches(self, request):
        """Les fiches que l'appelant a déposées, quel que soit son compte."""
        fiches = self.queryset.filter(environment=get_active_environment(request), createur=request.user)
        return Response(RecherchePersonneProcheSerializer(
            fiches, many=True, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["get"])
    def correspondances(self, request, pk=None):
        """Les déclarations « en sécurité » de la même crise au même nom : à vérifier, jamais une
        conclusion. Hors du territoire de l'appelant, on en donne seulement le nombre."""
        from .rapprochement_personnes import declarations_correspondantes

        trouvees = declarations_correspondantes(self.get_object())
        visibles = set(filter_queryset_to_viewer_zone(
            request, DeclarationSecurite.objects.filter(pk__in=[d.pk for d in trouvees])).values_list("pk", flat=True))
        return Response({
            "correspondances": [{
                "id": str(d.pk), "date_declaration": d.date_declaration, "situation_libelle": d.get_situation_display(),
                "centre_accueil_nom": d.centre_accueil.nom if d.centre_accueil_id else None,
            } for d in trouvees if d.pk in visibles],
            "hors_territoire": sum(1 for d in trouvees if d.pk not in visibles),
        })

    def _exiger_la_main(self, fiche, supprimer=False):
        """Réécrire ou supprimer une fiche : celui qui l'a créée, une institution de la crise
        (son gestionnaire pour supprimer), l'administrateur. « Retrouvée » et « archiver »
        restent ouverts à tout acteur institutionnel : c'est le centre où la personne se
        présente qui la signale (22/12/2026)."""
        requete = self.request
        if administre(requete, fiche) or fiche.createur_id == requete.user.id \
                or fiche.enregistre_pour_autrui_par_id == requete.user.id:
            return
        if fiche.crise_id and (role_crise.est_gestionnaire(requete, fiche.crise)
                               or (not supprimer and role_crise.est_membre(requete, fiche.crise))):
            return
        raise PermissionDenied(
            "Cette fiche se modifie par qui l'a créée ou par une institution de la crise ; pour "
            "signaler la personne retrouvée, utilisez « Retrouvée ».")

    def perform_update(self, serializer):
        from .rapprochement_personnes import apres_recherche, cle

        self._exiger_la_main(serializer.instance)
        avant = (serializer.instance.crise_id, cle(serializer.instance.prenom, serializer.instance.nom))
        recherche = serializer.save()
        if (recherche.crise_id, cle(recherche.prenom, recherche.nom)) != avant:
            apres_recherche(recherche)

    def perform_destroy(self, instance):
        self._exiger_la_main(instance, supprimer=True)
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="RecherchePersonne",
                  objet_id=instance.id, crise=instance.crise,
                  commentaire="Fiche de personne recherchée supprimée")
        instance.delete()

    def get_queryset(self):
        # Depuis self.queryset (pas RecherchePersonne.objects.* directement) pour conserver le
        # select_related de la classe.
        base = self.queryset
        if not self.request.user.is_authenticated:
            return base.none()
        if not self.request.user.enabled:
            return base.none()
        return recherches_visibles(self.request, base.filter(
            environment=get_active_environment(self.request)
        )).order_by("-date_creation")

    def perform_create(self, serializer):

        if not self.request.user.enabled:
            raise PermissionDenied(
                "Compte non validé"
            )

        recherche = serializer.save(
            createur=self.request.user,
            environment=get_active_environment(self.request),
        )
        # Saisie par le standard pour quelqu'un qui téléphone : la trace de l'appel y renvoie.
        from .standard_crise import rattacher_saisie
        rattacher_saisie(self.request, recherche)


        RecherchePersonneHistorique.objects.create(
            recherche=recherche,
            auteur=self.request.user,
            evenement="Recherche créée",
            commentaire="Création de la fiche de recherche.",
            environment=recherche.environment,
        )

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="RecherchePersonne",
            objet_id=recherche.id,
            crise=getattr(recherche, "crise", None),
            commentaire="Création de la fiche de recherche.",
        )
        if recherche.crise_id:
            # Sans le nom : le détail se lit dans l'écran, avec ses droits.
            _notifier_institutions_impliquees_crise(
                self.request, recherche.crise, "Nouvelle personne recherchée",
                f"Une fiche de recherche vient d'être déposée sur la crise « {recherche.crise.name} ».")
            from .rapprochement_personnes import apres_recherche
            apres_recherche(recherche)

    @action(detail=True, methods=["post"])
    def archiver(self, request, pk=None):

        recherche = self.get_object()
        ancien_statut = recherche.statut
        recherche.statut = "ARCHIVEE"
        recherche.save()

        RecherchePersonneHistorique.objects.create(
            recherche=recherche,
            auteur=request.user,
            evenement="Recherche archivée",
            commentaire="Recherche masquée.",
            environment=recherche.environment,
        )
        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="RecherchePersonne",
            objet_id=recherche.id,
            ancien_etat=ancien_statut, nouvel_etat="ARCHIVEE",
            commentaire="Fiche de recherche archivée"
        )
        _notifier_lecteurs_et_createur_recherche(
            request, recherche, f"Recherche archivée : {recherche.prenom} {recherche.nom}",
            f"La fiche de recherche concernant {recherche.prenom} {recherche.nom} a été archivée.",
        )
        if ancien_statut != "ARCHIVEE":
            _prevenir_le_proche(request, recherche, "Votre fiche de recherche a été archivée",
                                "La fiche de recherche que vous avez déposée a été archivée. Pour toute question, "
                                "adressez-vous à la mairie ou à la cellule de crise.")
        return Response({"status": "ok"})

    @action(
        detail=True,
        methods=["post"]
    )
    def retrouver(
        self,
        request,
        pk=None
    ):


        recherche = self.get_object()

        ancien_statut = recherche.statut

        recherche.statut = (
            RecherchePersonne
            .Statut
            .RETROUVEE
        )
        recherche.date_retrouvee = recherche.date_retrouvee or timezone.now()

        recherche.save()

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="RecherchePersonne",
            objet_id=recherche.id,
            ancien_etat={
                "statut": ancien_statut
            },
            nouvel_etat={
                "statut": recherche.statut
            },
            commentaire="Personne déclarée retrouvée"
        )

        RecherchePersonneHistorique.objects.create(
            recherche=recherche,
            auteur=request.user,
            evenement="Personne retrouvée",
            commentaire="La personne a été déclarée retrouvée",
            environment=recherche.environment,
        )

        # Angle mort relevé en audit : jusqu'ici, ni le créateur de la fiche ni les
        # intervenants qui l'ont consultée n'apprenaient le dénouement autrement qu'en
        # rouvrant l'écran — sur le module le plus sensible humainement du site.
        _notifier_lecteurs_et_createur_recherche(
            request, recherche, f"{recherche.prenom} {recherche.nom} a été retrouvé(e)",
            f"La recherche concernant {recherche.prenom} {recherche.nom} est close : la personne a été retrouvée.",
        )
        if ancien_statut != RecherchePersonne.Statut.RETROUVEE:
            _prevenir_le_proche(
                request, recherche, "Une réponse à votre recherche de personne",
                "La personne que vous recherchez a été signalée retrouvée. Ce message ne donne aucun autre "
                "renseignement : la mairie ou la cellule de crise vous dira la suite.", courriel=True)

        return Response(
            {"status": "ok"}
        )

    @action(
        detail=True,
        methods=["post"]
    )
    def lecture(
        self,
        request,
        pk=None
    ):
    
        recherche = self.get_object()

        lecture, _ = (
            RecherchePersonneLecture.objects
            .get_or_create(
                recherche=recherche,
                utilisateur=request.user,
                defaults={"environment": recherche.environment},
            )
        )

        lecture.date_derniere_lecture = (
            timezone.now()
        )

        lecture.save()

        RecherchePersonneLectureHistorique.objects.create(
            recherche=recherche,
            utilisateur=request.user,
            action=(
                RecherchePersonneLectureHistorique
                .ActionLecture
                .LECTURE
            ),
            environment=recherche.environment,
        )

        audit_log(
            request=request,
            action_code="LECTURE",
            objet_type="RecherchePersonne",
            objet_id=recherche.id,
            commentaire=(
                f"Consultation recherche "
                f"{recherche.prenom} "
                f"{recherche.nom}"
            )
        )


        return Response(
            {"status": "ok"}
        )


    @action(
        detail=True,
        methods=["post"]
    )
    def acquitter(
        self,
        request,
        pk=None
    ):

        recherche = self.get_object()

        lecture, _ = (
            RecherchePersonneLecture.objects
            .get_or_create(
                recherche=recherche,
                utilisateur=request.user,
                defaults={"environment": recherche.environment},
            )
        )

        lecture.date_dernier_acquittement = (
            timezone.now()
        )

        lecture.save()

        RecherchePersonneLectureHistorique.objects.create(
            recherche=recherche,
            utilisateur=request.user,
            action=(
                RecherchePersonneLectureHistorique
                .ActionLecture
                .ACQUITTEMENT
            ),
            environment=recherche.environment,
        )

        audit_log(
            request=request,
            action_code="ACQUITTEMENT",
            objet_type="RecherchePersonne",
            objet_id=recherche.id,
            commentaire="Recherche acquittée"
        )


        return Response(
            {"status": "ok"}
        )

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        recherche = self.get_object()
        if not recherche.photo or not user_can_view_photo(
            request, recherche, author_field='createur'
        ):
            return Response(status=403)
        return FileResponse(open(recherche.photo.path, "rb"))



class AuteurSeulModifieMixin:
    """Un commentaire ou une photo se modifie et se supprime par son auteur, ou par
    l'administrateur (22/12/2026) : tout acteur institutionnel réécrivait ceux des autres."""

    def _exiger_l_auteur(self, objet):
        if getattr(objet, "auteur_id", None) != self.request.user.id and not administre(self.request, objet):
            raise PermissionDenied("Seul son auteur peut modifier ou supprimer cet élément.")

    def perform_update(self, serializer):
        self._exiger_l_auteur(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self._exiger_l_auteur(instance)
        instance.delete()


class RecherchePersonneCommentaireViewSet(
    _DeRechercheVisible, AuteurSeulModifieMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):

    queryset = (
        RecherchePersonneCommentaire
        .objects
        .all()
    )

    serializer_class = (
        RecherchePersonneCommentaireSerializer
    )

    # Voir la même correction sur RecherchePersonneViewSet (2026-09-18) : retombait sinon sur
    # IsAuthenticated (défaut global), pas cohérent avec "réservé aux comptes institutionnels".
    permission_classes = [
        IsInstitutionalActor
    ]

    def get_queryset(self):
        # `?recherche=<id>` (22/12/2026) : la fiche chargeait les commentaires de TOUTES les
        # recherches pour n'afficher que les siens.
        qs = super().get_queryset()
        recherche = self.request.query_params.get("recherche")
        if recherche:
            try:
                qs = qs.filter(recherche_id=uuid.UUID(str(recherche)))
            except ValueError:
                return qs.none()
        return qs

    def perform_create(self, serializer):

        commentaire = serializer.save(
            auteur=self.request.user,
            environment=get_active_environment(self.request),
        )

        recherche = commentaire.recherche

        if (
            recherche.createur
            != commentaire.auteur
        ):

            Notification.objects.create(
                utilisateur=
                    recherche.createur,

                dossier=None,

                titre=
                    "Nouveau commentaire",

                message=(
                    f"Un commentaire a été "
                    f"ajouté sur la "
                    f"recherche de "
                    f"{recherche.prenom}"
                ),
                environment=commentaire.environment,
            )

        RecherchePersonneHistorique.objects.create(
            recherche=commentaire.recherche,
            auteur=self.request.user,
            evenement="Commentaire ajouté",
            commentaire=commentaire.commentaire,
            environment=commentaire.environment,
        )

class RecherchePersonneHistoriqueViewSet(
    _DeRechercheVisible, EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet
):
    # Lecture seule (22/12/2026) : l'historique s'écrit par les gestes sur la fiche, il ne se
    # réécrit ni ne s'efface par cette route.

    # auteur_nom déréférence auteur (FK).
    queryset = (
        RecherchePersonneHistorique
        .objects
        .select_related('auteur')
        .order_by('-date_creation')
    )

    serializer_class = (
        RecherchePersonneHistoriqueSerializer
    )

    # Voir la même correction sur RecherchePersonneViewSet (2026-09-18).
    permission_classes = [
        IsInstitutionalActor
    ]

class RecherchePersonnePhotoViewSet(
    _DeRechercheVisible, AuteurSeulModifieMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):

    queryset = (
        RecherchePersonnePhoto
        .objects
        .all()
    )

    serializer_class = (
        RecherchePersonnePhotoSerializer
    )

    # Voir la même correction sur RecherchePersonneViewSet (2026-09-18).
    permission_classes = [
        IsInstitutionalActor
    ]

    def perform_create(
        self,
        serializer
    ):

        serializer.save(
            auteur=self.request.user,
            environment=get_active_environment(self.request),
        )

    @action(
        detail=True,
        methods=["get"]
    )
    def preview(
        self,
        request,
        pk=None
    ):

        photo = self.get_object()

        # Avant ce correctif : "authentifié" seul (déjà garanti par permission_classes,
        # donc sans filtrage réel) — n'importe quel compte de la plateforme pouvait
        # consulter les photos de galerie de n'importe quelle personne recherchée. Même
        # règle que la photo principale (RecherchePersonneViewSet.preview) : créateur ou
        # acteur institutionnel.
        if not user_can_view_photo(request, photo.recherche, author_field='createur'):
            return Response(status=403)

        return FileResponse(
            open(photo.fichier.path, "rb")
        )

class RecherchePersonneCommentairePhotoViewSet(
    _DeRechercheVisible, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):
    chemin_recherche = "commentaire__recherche"

    queryset = (
        RecherchePersonneCommentairePhoto
        .objects
        .all()
    )

    serializer_class = (
        RecherchePersonneCommentairePhotoSerializer
    )

    # Voir la même correction sur RecherchePersonneViewSet (2026-09-18).
    permission_classes = [
        IsInstitutionalActor
    ]

    def get_queryset(self):
        # `?recherche=<id>` (22/12/2026), comme les commentaires.
        qs = super().get_queryset()
        recherche = self.request.query_params.get("recherche")
        if recherche:
            try:
                qs = qs.filter(commentaire__recherche_id=uuid.UUID(str(recherche)))
            except ValueError:
                return qs.none()
        return qs

    @action(
        detail=True,
        methods=["get"]
    )
    def preview(
        self,
        request,
        pk=None
    ):

        photo = self.get_object()

        # Même correctif que RecherchePersonnePhotoViewSet.preview ci-dessus.
        if not user_can_view_photo(request, photo.commentaire.recherche, author_field='createur'):
            return Response(status=403)

        return FileResponse(
            open(photo.fichier.path, "rb")
        )


class RegistrePresenceViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Registre de présence ("secrétariat") d'un point opérationnel."""

    queryset = RegistrePresence.objects.select_related("point", "enregistre_par", "declaration_securite").all()
    serializer_class = RegistrePresenceSerializer
    filterset_fields = ["point", "type_personne"]

    def get_queryset(self):
        """Noms et commentaires des personnes accueillies : l'équipe du point, ou une institution
        membre de la crise (22/12/2026 : tout compte connecté les lisait, partout)."""
        from . import role_crise
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        # Le point demandé d'abord : la liste sert surtout à l'écran d'un centre.
        concernes = qs.values('point_id')
        if self.kwargs.get('pk'):
            concernes = qs.filter(pk=self.kwargs['pk']).values('point_id')
        elif self.request.query_params.get('point'):
            concernes = [self.request.query_params['point']]
        points = [p.pk for p in PointOperationnel.objects.filter(
                      pk__in=concernes).select_related('crise', 'equipe')
                  if _peut_gerer_stock_point(self.request, p)
                  or (get_effective_role(self.request) in INSTITUTIONAL_TYPES
                      and role_crise.suit_le_point(self.request, p))]
        return qs.filter(point_id__in=points)

    def _can_manage(self, request, point):
        return _peut_gerer_stock_point(request, point)

    def perform_create(self, serializer):
        point = serializer.validated_data.get('point')
        if not self._can_manage(self.request, point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut enregistrer une arrivée."
            )
        entree = serializer.save(enregistre_par=self.request.user, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="RegistrePresence",
            objet_id=entree.id,
            crise=entree.point.crise,
            commentaire=f"Arrivée « {entree.get_type_personne_display()} » ({entree.nombre}) sur le point {entree.point.nom}",
        )
        suivre_occupation(entree.point, arrivee=True)

    def perform_update(self, serializer):
        if not self._can_manage(self.request, serializer.instance.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier le registre."
            )
        ancien_point = serializer.instance.point
        entree = serializer.save()
        suivre_occupation(entree.point)
        if ancien_point.pk != entree.point_id:
            suivre_occupation(ancien_point)

    def perform_destroy(self, instance):
        if not self._can_manage(self.request, instance.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut modifier le registre."
            )
        point = instance.point
        instance.delete()
        suivre_occupation(point)

    @action(detail=True, methods=["post"])
    def sortie(self, request, pk=None):
        """Marque une sortie (date_depart=maintenant) — ne retire pas la ligne, garde la trace
        du passage."""
        entree = self.get_object()
        if not self._can_manage(request, entree.point):
            raise PermissionDenied(
                "Seul le responsable, un membre de l'équipe du point, ou un administrateur "
                "peut enregistrer une sortie."
            )
        if entree.date_depart is not None:
            return Response({"error": "Cette sortie est déjà enregistrée."}, status=status.HTTP_400_BAD_REQUEST)

        entree.date_depart = timezone.now()
        entree.save()
        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="RegistrePresence",
            objet_id=entree.id,
            crise=entree.point.crise,
            commentaire=f"Sortie « {entree.get_type_personne_display()} » du point {entree.point.nom}",
        )
        suivre_occupation(entree.point)
        return Response(RegistrePresenceSerializer(entree, context={'request': request}).data)


class DeclarationSecuriteViewSet(DepotUniqueMixin, AccesParDomaineMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    domaine_acces = Domaine.PERSONNES   # accès limité : core/acces_limite.py
    """"Je suis en sécurité" : création publique ouverte à tous, avec ou sans centre d'accueil
    — soit une auto-déclaration générique (ex: "je ne suis pas sur place, ne me cherchez pas"),
    soit une entrée en centre d'accueil (déclarée par la personne elle-même depuis le centre,
    ou recensée par un opérateur du secrétariat) : les deux passent par le même formulaire
    public, sans distinction de permission entre les deux à la création. Lecture/modification/
    suppression réservées aux acteurs institutionnels : ce sont des coordonnées personnelles,
    pas un contenu public à lister librement."""

    queryset = DeclarationSecurite.objects.select_related('crise', 'centre_accueil', 'declare_par').all()
    serializer_class = DeclarationSecuriteSerializer

    def get_permissions(self):
        if self.action == 'create':
            return [AllowAny()]
        if self.action == 'mes_declarations':
            return [permissions.IsAuthenticated()]
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsOwnDeclarationOrInstitutional()]
        return [IsInstitutionalActor()]

    def get_queryset(self):
        # Exclusion totale hors zone sur la LISTE par défaut uniquement (pas de résumé,
        # contrairement à Request) : une déclaration "je suis en sécurité" est une coordonnée
        # personnelle. Ne s'applique pas à retrieve/update/destroy/vue_mairie/mes_declarations :
        # vue_mairie fait déjà son propre filtrage par géocodage inverse (les déclarations
        # rattachées à un centre n'ont pas d'epci/departement/region_code propres) ;
        # update/destroy doivent rester visibles pour laisser IsOwnDeclarationOrInstitutional
        # distinguer 403 (trouvé, refusé) de 404 (jamais visible) ; mes_declarations doit
        # retrouver la déclaration de son auteur quelle que soit sa zone.
        qs = super().get_queryset()
        if self.action != 'list':
            return qs
        zone_qs = filter_queryset_to_viewer_zone(self.request, qs)
        user = self.request.user
        if user.is_authenticated:
            return (qs.filter(declare_par=user) | zone_qs).distinct()
        return zone_qs

    PERSONNES_MAX_PAR_DECLARATION = 30
    DECLARATIONS_ANONYMES_PAR_HEURE = 60

    def _enregistrer_arrivee_centre(self, declaration, centre, enregistre_par):
        """Crée l'entrée de registre de présence d'un centre et la rattache à la déclaration
        — factorisé car appelé à la fois à la création et lors d'un changement de situation
        vers EN_CENTRE (arrivée dans un centre, éventuellement après en avoir quitté un autre)."""
        commentaire = declaration.commentaire or ''
        if declaration.regime_alimentaire_specifique:
            avertissement = "⚠ Régime alimentaire spécifique déclaré — se rapprocher du déclarant."
            commentaire = f"{commentaire}\n{avertissement}" if commentaire else avertissement
        registre = RegistrePresence.objects.create(
            point=centre,
            type_personne=TypePersonneAccueillie.EVACUE,
            nom=f"{declaration.prenom_referent} {declaration.nom_referent}".strip(),
            nombre=declaration.nombre_adultes + declaration.nombre_enfants,
            commentaire=commentaire or None,
            enregistre_par=enregistre_par,
            environment=declaration.environment,
        )
        declaration.registre_presence = registre
        declaration.save(update_fields=['registre_presence'])
        suivre_occupation(centre, arrivee=True)

    def perform_create(self, serializer):
        centre = serializer.validated_data.get('centre_accueil')
        # Une entrée saisie depuis le secrétariat d'un centre n'envoie pas `crise` (le centre
        # la détermine déjà sans ambiguïté) — contrairement au formulaire public "je suis en
        # sécurité", qui la fait choisir explicitement. Sans cette déduction, la création
        # échouait systématiquement en 400 pour toute saisie côté secrétariat (crise absente
        # du payload, champ pourtant obligatoire en base).
        if not serializer.validated_data.get('crise'):
            if centre is None:
                raise ValidationError({"crise": "Ce champ est obligatoire."})
            serializer.validated_data['crise'] = centre.crise
        # Formulaire ouvert à tous, sans compte (22/12/2026) : un seul envoi annonçant 5 000
        # personnes affichait un centre plein sur la carte publique. Le centre est celui de la
        # crise indiquée, et un foyer ne se déclare pas par centaines ; le secrétariat d'un
        # centre, lui, saisit un groupe entier.
        if centre is not None and centre.crise_id and centre.crise_id != serializer.validated_data['crise'].pk:
            raise ValidationError({"centre_accueil": "Ce centre n'appartient pas à cette crise."})
        personnes = (serializer.validated_data.get('nombre_adultes') or 0) \
            + (serializer.validated_data.get('nombre_enfants') or 0)
        if personnes > self.PERSONNES_MAX_PAR_DECLARATION \
                and effective_role_or_none(self.request) not in INSTITUTIONAL_TYPES:
            raise ValidationError({"nombre_adultes": (
                f"Une déclaration couvre au plus {self.PERSONNES_MAX_PAR_DECLARATION} personnes. "
                "Pour un groupe plus nombreux, adressez-vous à l'accueil du centre.")})
        declare_par = self.request.user if self.request.user.is_authenticated else None
        if declare_par is None:
            # Sans compte : un plafond par réseau, assez haut pour un centre d'accueil où tout le
            # monde déclare depuis le même Wi-Fi, assez bas pour arrêter un envoi en boucle (chaque
            # déclaration prévient les contacts de toutes les institutions de la crise).
            from django.core.cache import cache

            from .audit import get_client_ip
            cle = f"declaration-securite-anonyme:{get_client_ip(self.request) or 'inconnue'}"
            cache.add(cle, 0, 3600)
            if cache.incr(cle) > self.DECLARATIONS_ANONYMES_PAR_HEURE:
                from rest_framework.exceptions import Throttled
                raise Throttled(detail="Trop de déclarations depuis ce réseau. Réessayez dans un moment, "
                                       "ou adressez-vous à l'accueil du centre.")
        declaration = serializer.save(
            declare_par=declare_par,
            environment=get_active_environment(self.request),
        )

        # Résout epci_code/departement_code/region_code une seule fois ici — même correctif
        # que RequestViewSet.perform_create (voir son commentaire) : nécessaire pour exclure
        # une déclaration hors zone (object_in_viewer_zone) au-delà du seul niveau commune.
        if declaration.commune_code and not declaration.epci_code:
            secteur = commune_secteur_codes(declaration.commune_code)
            declaration.epci_code = secteur["epci_code"]
            declaration.departement_code = secteur["departement_code"]
            declaration.region_code = secteur["region_code"]
            declaration.save(update_fields=["epci_code", "departement_code", "region_code"])

        if centre is not None:
            self._enregistrer_arrivee_centre(declaration, centre, declare_par)

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="DeclarationSecurite",
            objet_id=declaration.id,
            crise=declaration.crise,
            commentaire=(
                f"Déclaration de sécurité : {declaration.prenom_referent} {declaration.nom_referent}"
                + (f" — centre {centre.nom}" if centre else " — auto-déclaration")
            ),
        )
        from .rapprochement_personnes import apres_declaration
        apres_declaration(declaration)
        _notifier_institutions_impliquees_crise(
            self.request, declaration.crise, "Nouvelle déclaration de sécurité",
            f"{declaration.prenom_referent} {declaration.nom_referent} s'est déclaré(e) en sécurité"
            + (f" au centre {centre.nom}" if centre else "") + ".",
        )

    def perform_update(self, serializer):
        """Permet à l'auteur de faire évoluer sa propre situation (arrivée/départ d'un centre
        d'accueil, relogement, hors zone...) — synchronise le registre de présence du centre
        en conséquence, exactement comme le ferait un opérateur du secrétariat côté centre."""
        declaration_avant = serializer.instance
        ancien_registre = declaration_avant.registre_presence
        ancien_centre_id = declaration_avant.centre_accueil_id
        from .rapprochement_personnes import apres_declaration, cle
        ancien_nom = cle(declaration_avant.prenom_referent, declaration_avant.nom_referent)

        declaration = serializer.save()
        if cle(declaration.prenom_referent, declaration.nom_referent) != ancien_nom:
            apres_declaration(declaration)

        nouveau_centre = declaration.centre_accueil
        quitte_le_centre = (
            ancien_registre is not None
            and ancien_registre.date_depart is None
            and (declaration.situation != SituationDeclarant.EN_CENTRE or declaration.centre_accueil_id != ancien_centre_id)
        )
        if quitte_le_centre:
            ancien_registre.date_depart = timezone.now()
            ancien_registre.save(update_fields=['date_depart'])
            suivre_occupation(ancien_registre.point)

        arrive_en_centre = (
            declaration.situation == SituationDeclarant.EN_CENTRE
            and nouveau_centre is not None
            and (quitte_le_centre or ancien_centre_id != nouveau_centre.id or ancien_registre is None)
        )
        if arrive_en_centre:
            enregistre_par = self.request.user if self.request.user.is_authenticated else declaration.declare_par
            self._enregistrer_arrivee_centre(declaration, nouveau_centre, enregistre_par)

        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="DeclarationSecurite",
            objet_id=declaration.id,
            crise=declaration.crise,
            commentaire=(
                f"Déclaration de sécurité mise à jour : {declaration.prenom_referent} {declaration.nom_referent}"
                f" — {declaration.get_situation_display()}"
            ),
        )
        _notifier_institutions_impliquees_crise(
            self.request, declaration.crise, "Déclaration de sécurité mise à jour",
            f"{declaration.prenom_referent} {declaration.nom_referent} : {declaration.get_situation_display()}.",
        )

    @action(detail=True, methods=["post"], url_path="contact", permission_classes=[permissions.IsAuthenticated])
    def completer_contact(self, request, pk=None):
        """Ajoute après coup l'email ou le téléphone d'une admission enregistrée sans contact
        (24/11/2026). Seul le contact change : pas de passage par perform_update, qui
        recalculerait la présence au centre."""
        declaration = self.get_object()
        centre = declaration.centre_accueil
        autorise = (
            IsInstitutionalActor().has_permission(request, self)
            or declaration.declare_par_id == request.user.id
            or (centre is not None and _peut_gerer_stock_point(request, centre))
        )
        if not autorise:
            return Response({"detail": "Vous ne pouvez pas modifier cette admission."}, status=status.HTTP_403_FORBIDDEN)
        from .serializers import telephone_valide
        contact = str(request.data.get("contact_referent") or "").strip()
        try:
            telephone = telephone_valide(request.data.get("telephone_referent"))
        except ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
        if not contact and not telephone:
            return Response({"contact_referent": "Indiquez un email ou un téléphone."}, status=status.HTTP_400_BAD_REQUEST)
        if len(contact) > 255:
            return Response({"contact_referent": "255 caractères au plus."}, status=status.HTTP_400_BAD_REQUEST)
        if contact:
            from django.core.validators import validate_email
            try:
                validate_email(contact)
            except DjangoValidationError:
                return Response({"contact_referent": "Adresse email invalide."}, status=status.HTTP_400_BAD_REQUEST)
        champs = set()
        ancien = (declaration.contact_referent or "").strip()
        if contact:
            # Un ancien contact sans « @ » est un numéro (champ unique avant le 24/11/2026) : il
            # passe dans le téléphone plutôt que d'être écrasé par l'email.
            if ancien and "@" not in ancien and not telephone and not (declaration.telephone_referent or "").strip():
                declaration.telephone_referent = ancien
                champs.add("telephone_referent")
            declaration.contact_referent = contact
            champs.add("contact_referent")
        if telephone:
            declaration.telephone_referent = telephone
            champs.add("telephone_referent")
        declaration.save(update_fields=sorted(champs))
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="DeclarationSecurite",
            objet_id=declaration.id, crise=declaration.crise,
            commentaire=f"Contact complété : {declaration.prenom_referent} {declaration.nom_referent}",
        )
        return Response({"id": str(declaration.id), "contact_a_completer": False,
                         "email_manquant": "@" not in (declaration.contact_referent or ""),
                         "telephone_manquant": not (declaration.telephone_referent or "").strip()})

    @action(detail=False, methods=["get"], permission_classes=[IsInstitutionalActor])
    def vue_mairie(self, request):
        """Déclarations "je suis en sécurité" liées à un centre d'accueil situé dans la
        commune de l'institution de l'utilisateur appelant — les auto-déclarations sans centre
        (ex: "je ne suis pas sur place") n'ont pas de localisation exploitable et ne peuvent
        pas être rattachées à une commune, elles sont donc exclues ici plutôt que remontées à
        tort. Reverse-géocodage mis en cache (voir geo_lookup), un appel par centre distinct
        au pire, pas par déclaration."""
        commune_code = _institution_commune_or_400(request)
        if isinstance(commune_code, Response):
            return commune_code

        queryset = self.get_queryset().filter(centre_accueil__isnull=False)
        matching_ids = [
            d.id for d in queryset
            if d.centre_accueil.location and commune_code_from_point(d.centre_accueil.location) == commune_code
        ]
        declarations = self.get_queryset().filter(id__in=matching_ids)
        return Response(self.get_serializer(declarations, many=True).data)

    @action(detail=False, methods=["get"], permission_classes=[permissions.IsAuthenticated])
    def mes_declarations(self, request):
        """Déclarations enregistrées par l'utilisateur connecté lui-même — accessible à
        n'importe quel compte authentifié, pas seulement aux acteurs institutionnels
        (symétrique à Offer/Request/Crisis my_requests-like `?auteur_email=`) : quelqu'un qui
        remplit le formulaire public doit pouvoir retrouver sa propre déclaration, même sans
        droits institutionnels pour voir celles des autres."""
        declarations = self.get_queryset().filter(declare_par=request.user)
        return Response(self.get_serializer(declarations, many=True).data)
