# Missions, créneaux d'équipe, confirmations publiques, positions.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.http import HttpResponse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import action
from rest_framework.views import APIView
from rest_framework import viewsets, status, generics, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
import datetime
import uuid
from .audit import audit_log
from .perimetre_admin import admin_sans_filtre, institution_regardee, institutions_visibles
from .permissions import (
    administre,
    IsInstitutionalActor,
    INSTITUTIONAL_TYPES,
    get_active_environment,
    get_effective_role,
)
from .zone_scoping import filter_queryset_to_viewer_zone
from django.contrib.gis.geos import Point
from .views_socle import (
    EnvironmentScopedViewSetMixin,
    _nommer_pour,
    _garder_le_rapport,
    _reponse_pdf,
    _crisis_zone_resolver,
    _appartient_a_institution,
    _peut_operer_equipe,
)
from .affectation_dossiers import (
    _notify_regulateurs_creneau_a_valider,
    populate_dossier_participants_and_notify,
)
from .views_equipes_outils import (
    _creneaux_choisis,
    _rattacher_equipe_a_crise,
    _exiger_equipe_admise,
    _assurer_implication_impliquee,
)
from .crypto_fields import empreinte_jeton
from .models import (
    PointOperationnel,
    Crisis,
    CreneauEquipe,
    StatutCreneauEquipe,
    AffectationPointBenevole,
    StatutAffectation,
    DossierHistorique,
    Dossier,
    Mission,
    Team,
    EngagementRessource,
    StatutEngagementRessource,
    DernierePositionUtilisateur,
)
from .serializers import (
    CreneauEquipeSerializer,
    validate_crisis_open,
    DossierSerializer,
    MissionSerializer,
    DernierePositionUtilisateurSerializer,
)
from django.views import View
from django.shortcuts import get_object_or_404


class MissionViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    queryset = (Mission.objects.select_related('crise', 'institution', 'salon_matrix')
                .prefetch_related('equipes', 'dossiers', 'activations_point_eau').all())
    serializer_class = MissionSerializer

    def get_permissions(self):
        # Écriture réservée aux institutionnels, comme avant. Lecture ouverte à tout
        # authentifié (voir get_queryset) : un bénévole doit pouvoir consulter les missions
        # de sa propre équipe depuis sa "vue équipe", pas seulement un acteur institutionnel.
        # `partial_update` passe aussi : « Je commence » / « Terminé » viennent du terrain, souvent
        # d'un compte simple. `perform_update` tranche (31/12/2026).
        if self.action in ('create', 'update', 'destroy', 'ouvrir_dossier'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    @action(detail=True, methods=["get"], url_path="rapport")
    def rapport(self, request, pk=None):
        """GET /api/missions/<id>/rapport/ -- le rapport de la mission en PDF : objectif, équipes,
        dossiers traités, et en annexe le rapport de chaque dossier et leurs photos. Réservé aux
        acteurs institutionnels qui voient la mission (get_queryset) et au chef (ou régulateur)
        d'une équipe de la mission (décision de Sylvain du 17/11/2026) : les dossiers en annexe
        portent des constats que tout membre d'équipe n'a pas à emporter."""
        from . import rapports_pdf

        mission = self.get_object()
        if get_effective_role(request) not in INSTITUTIONAL_TYPES and not mission.equipes.filter(
                Q(leader=request.user) | Q(regulateur=request.user)).exists():
            raise PermissionDenied("Le rapport de mission est réservé à la collectivité et au chef de l'équipe.")
        self._exiger_lecture(mission)
        resume = rapports_pdf.mission_resume(mission, _nommer_pour(request))
        pdf = rapports_pdf.generer("mission", resume, edite_par=_nommer_pour(request)(request.user),
                                   toutes_les_photos=request.query_params.get("photos") == "toutes")
        _garder_le_rapport(request, "mission", mission.id, pdf, crise=mission.crise)
        audit_log(request=request, action_code="EXPORT", objet_type="Mission", objet_id=mission.id,
                  commentaire=f"Rapport de la mission « {mission.titre} » édité ({len(resume['dossiers'])} dossier(s) en annexe)")
        return _reponse_pdf(pdf, "rapport-mission")

    def get_queryset(self):
        qs = super().get_queryset()
        if get_effective_role(self.request) not in INSTITUTIONAL_TYPES:
            # Le chef et le régulateur ne sont pas toujours inscrits parmi les membres.
            from .requetes import sans_doublons
            return sans_doublons(qs, Q(equipes__members=self.request.user) | Q(equipes__leader=self.request.user)
                                 | Q(equipes__regulateur=self.request.user))
        # AVANT le 16/11/2026, tout acteur institutionnel listait TOUTES les missions de la
        # plateforme : une mairie voyait celles des équipes de n'importe quelle institution,
        # partout en France (signalé par Sylvain : « je vois des institutions qui ne sont pas
        # les miennes, pas mon secteur »). La liste est désormais réduite à ce qui concerne
        # l'appelant ; l'accès à UNE mission par son identifiant reste ouvert, comme pour une
        # équipe -- une mission se partage par son adresse.
        if self.action != 'list' or admin_sans_filtre(self.request, self):
            return qs
        visibles = institutions_visibles(self.request)
        # Trois façons d'être concerné : c'est une de mes équipes (ou une équipe qu'on m'a
        # déléguée) ; la mission porte sur une crise de mon territoire, quelle que soit
        # l'institution qui y a envoyé l'équipe ; ou la mission n'a encore ni équipe ni crise
        # (elle vient d'être créée) -- sans ce dernier cas, elle disparaîtrait de la liste de
        # celui qui vient de l'écrire.
        crises_du_territoire = filter_queryset_to_viewer_zone(
            self.request, Crisis.objects.all(), resolver=_crisis_zone_resolver)
        from .requetes import sans_doublons
        return sans_doublons(
            qs,
            Q(institution_id__in=visibles)
            | Q(equipes__institution_id__in=visibles)
            | Q(equipes__institution_delegataire_id__in=visibles)
            | Q(crise__in=crises_du_territoire.values('pk'))
            # Missions d'avant le 16/11/2026, sans institution, sans équipe et sans crise :
            # rien ne dit à qui elles sont, on ne les fait pas disparaître.
            | Q(institution__isnull=True, equipes__isnull=True, crise__isnull=True)
        )

    def _synchroniser_equipes(self, mission):
        """Même correctif que TeamViewSet.definir_mission/assigner_crise/lier_point (doublon
        structurel relevé en audit) — mais manquait ici, sur le chemin de création/édition
        générique de la page Missions, qui contourne entièrement ces actions. Sans ça, une
        mission créée ou éditée directement ici pouvait avoir une crise et des équipes sans
        que Team.assigned_crises ne le reflète jamais."""
        if not mission.crise_id:
            return
        for team in mission.equipes.all():
            _rattacher_equipe_a_crise(team, mission.crise, exiger=False)
            _assurer_implication_impliquee(self.request, team.institution_id, mission.crise)

    def _institution_qui_commande(self, proposee=None):
        """L'institution au nom de laquelle la mission est créée : celle que le client propose
        s'il y a droit, sinon celle dont l'appelant adopte le point de vue. None si rien ne la
        désigne (administrateur sans institution regardant toute la plateforme) : la mission
        est alors créée sans, comme avant."""
        if proposee is not None and _appartient_a_institution(self.request, proposee):
            return proposee
        return institution_regardee(self.request)

    def _exiger_lecture(self, mission):
        """La fiche et le rapport d'une mission ne s'ouvrent plus sur son seul identifiant
        (22/12/2026) : le rapport emporte les constats et les photos de chaque dossier."""
        from . import role_crise
        if get_effective_role(self.request) not in INSTITUTIONAL_TYPES:
            return   # déjà réduit à ses équipes par get_queryset
        if not role_crise.peut_lire_mission(self.request, mission):
            raise PermissionDenied("Cette mission relève d'une autre structure.")

    def retrieve(self, request, *args, **kwargs):
        mission = self.get_object()
        self._exiger_lecture(mission)
        return Response(self.get_serializer(mission).data)

    def _exiger_droit(self, mission):
        """Sa structure, l'une de ses équipes, ou la crise qu'elle pilote (22/12/2026 : tout compte
        institutionnel modifiait et supprimait la mission d'une autre)."""
        from . import role_crise
        if not role_crise.peut_modifier_mission(self.request, mission):
            raise PermissionDenied("Cette mission relève d'une autre structure.")

    @staticmethod
    def _verifier_equipes(crise, equipes):
        for equipe in equipes or []:
            _exiger_equipe_admise(equipe, crise)

    def perform_destroy(self, instance):
        self._exiger_droit(instance)
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="Mission", objet_id=instance.id,
                  crise=instance.crise, commentaire=f"Suppression mission : {instance.titre}")
        instance.delete()

    def perform_create(self, serializer):
        self._verifier_equipes(serializer.validated_data.get('crise'), serializer.validated_data.get('equipes'))
        mission = serializer.save(
            environment=get_active_environment(self.request),
            institution=self._institution_qui_commande(serializer.validated_data.get('institution')),
        )
        self._synchroniser_equipes(mission)

    @action(detail=True, methods=['post'], url_path='ouvrir-dossier')
    def ouvrir_dossier(self, request, pk=None):
        """Ouvre un dossier GÉNÉRIQUE pour une mission d'intérêt général.

        Une garde du feu, une ronde, la surveillance d'un site : personne n'a appelé à l'aide,
        c'est l'institution qui demande. Il faut pourtant un dossier, parce que c'est lui qui
        porte le chat, les photos et la traçabilité de l'intervention. À la demande, et autant
        qu'il en faut -- un par jour de garde, par exemple (décision du 16/11/2026).

        Corps : `description` (obligatoire), `titre` (à défaut, l'intitulé de la mission),
        `equipe_id` (une des équipes de la mission ; inutile si elle n'en a qu'une),
        `crise_id` (seulement si la mission n'est pas rattachée à une crise), `priorite`.

        Limite connue : un dossier appartient toujours à une crise. Une mission d'intérêt
        général menée hors de toute crise doit en désigner une à l'ouverture du dossier."""
        mission = self.get_object()
        if not mission.interet_general:
            return Response(
                {"error": "Un dossier générique ne s'ouvre que pour une mission d'intérêt général. "
                          "Pour une demande d'aide, le dossier naît de la demande."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if mission.statut == Mission.Statut.TERMINEE:
            return Response({"error": "Cette mission est terminée."}, status=status.HTTP_400_BAD_REQUEST)

        equipes = list(mission.equipes.filter(actif=True))
        # Qui peut ouvrir : l'institution qui commande la mission, ou celle d'une de ses équipes.
        autorise = (mission.institution is not None and _appartient_a_institution(request, mission.institution)) \
            or any(_peut_operer_equipe(request, equipe) for equipe in equipes)
        if not autorise:
            return Response(
                {"error": "Seule l'institution qui commande cette mission, ou celle d'une de ses "
                          "équipes, peut y ouvrir un dossier."},
                status=status.HTTP_403_FORBIDDEN,
            )

        description = (request.data.get('description') or '').strip()
        if not description:
            return Response({"error": "Décrivez ce que couvre ce dossier."}, status=status.HTTP_400_BAD_REQUEST)
        titre = (request.data.get('titre') or '').strip() or mission.titre

        equipe = None
        equipe_id = request.data.get('equipe_id')
        if equipe_id:
            equipe = next((e for e in equipes if str(e.id) == str(equipe_id)), None)
            if equipe is None:
                return Response({"error": "Cette équipe n'est pas affectée à la mission."},
                                status=status.HTTP_400_BAD_REQUEST)
        elif len(equipes) == 1:
            equipe = equipes[0]

        crise = mission.crise
        if crise is None:
            try:
                crise = Crisis.objects.get(id=request.data.get('crise_id'))
            except (Crisis.DoesNotExist, ValueError, TypeError, ValidationError, DjangoValidationError):
                return Response(
                    {"error": "Cette mission n'est rattachée à aucune crise : indiquez celle à "
                              "laquelle rattacher le dossier.", "choix_requis": "crise"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        validate_crisis_open(crise, field_name="crise_id")

        priorite = request.data.get('priorite') or Dossier.Priorite.NORMALE
        if priorite not in Dossier.Priorite.values:
            return Response({"error": "Priorité invalide."}, status=status.HTTP_400_BAD_REQUEST)

        dossier = Dossier.objects.create(
            numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
            crise=crise, equipe=equipe, mission=mission,
            generique=True, institution_demandeuse=mission.institution,
            titre=titre, description=description, priorite=priorite,
            statut=Dossier.Statut.AFFECTE if equipe else Dossier.Statut.EN_ATTENTE_AFFECTATION,
            environment=get_active_environment(request),
        )
        populate_dossier_participants_and_notify(dossier, equipe=equipe)
        demandeuse = (mission.institution.nom_affichage or mission.institution.nom) if mission.institution else "l'institution"
        DossierHistorique.objects.create(
            dossier=dossier, auteur=request.user, evenement="Création",
            commentaire=f"Dossier générique ouvert à la demande de {demandeuse}, pour la mission « {mission.titre} »",
            environment=dossier.environment,
        )
        audit_log(
            request=request, action_code="CREATION", objet_type="Dossier", objet_id=dossier.id,
            crise=crise, commentaire=f"Ouverture d'un dossier générique (mission « {mission.titre} ») : {dossier}",
        )
        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data,
                        status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        instance, valeurs = serializer.instance, serializer.validated_data
        # « Je commence » / « Terminé » depuis le terrain : le membre d'une équipe de la mission
        # change son statut, et rien d'autre, même venu en renfort d'une autre structure (le
        # resserrement du 22/12/2026 le lui refusait).
        moi = self.request.user
        du_terrain = set(valeurs) <= {'statut'} and instance.equipes.filter(
            Q(members=moi) | Q(leader=moi) | Q(regulateur=moi)).exists()
        if not du_terrain:
            if not IsInstitutionalActor().has_permission(self.request, self):
                raise PermissionDenied("Vous pouvez seulement faire avancer le statut des missions de votre équipe.")
            self._exiger_droit(instance)
        if 'crise' in valeurs or 'equipes' in valeurs:
            deja = set(instance.equipes.values_list('pk', flat=True)) if valeurs.get('crise', instance.crise) == instance.crise else set()
            self._verifier_equipes(valeurs.get('crise', instance.crise),
                                   [e for e in valeurs.get('equipes', instance.equipes.all()) if e.pk not in deja])
        mission = serializer.save()
        self._synchroniser_equipes(mission)

def _page_par_lien(titre, corps_html="", statut=200):
    """Page autonome rendue derrière un lien de courriel. Tout texte venu d'un formulaire y passe
    par `escape` (22/12/2026 : le titre libre d'une demande était rendu tel quel en HTML sur le
    domaine de l'application), et la page ne charge ni script ni ressource extérieure."""
    from django.utils.html import escape
    reponse = HttpResponse(
        "<!doctype html><html lang='fr'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<meta name='robots' content='noindex'>"
        f"<title>{escape(titre)}</title></head>"
        "<body style='font-family:system-ui,sans-serif;max-width:36rem;margin:3rem auto;padding:0 1rem;line-height:1.5'>"
        f"<h1 style='font-size:1.4rem'>{escape(titre)}</h1>{corps_html}</body></html>",
        status=statut,
    )
    reponse["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'"
    reponse["Referrer-Policy"] = "no-referrer"
    reponse["Cache-Control"] = "no-store"
    return reponse


def _demander_confirmation_par_lien(titre, question, bouton):
    """Ouvrir le lien ne fait rien : il faut appuyer (22/12/2026). Les messageries qui visitent
    les liens d'un courriel pour l'analyser désactivaient la demande d'aide à sa réception."""
    from django.utils.html import escape
    return _page_par_lien(titre, (
        f"<p>{escape(question)}</p><form method='post'>"
        "<button type='submit' style='font-size:1rem;padding:.7rem 1.2rem;cursor:pointer'>"
        f"{escape(bouton)}</button></form>"))


def _paragraphe(texte):
    from django.utils.html import escape
    return f"<p>{escape(texte)}</p>"


@method_decorator(csrf_exempt, name="dispatch")
class ConfirmerAffectationBenevoleView(View):
    """Confirmation par lien (oui/non) de l'affectation d'un bénévole individuel sur un point
    — pas de compte requis, jeton opaque comme les autres liens de désinscription anonymes.
    GET montre la question, POST enregistre la réponse (22/12/2026) : une messagerie qui visite
    les deux liens du courriel répondait à la place du bénévole, et le premier lien gagnait."""

    def _affectation(self, token, reponse):
        affectation = get_object_or_404(AffectationPointBenevole, token_confirmation_empreinte=empreinte_jeton(token))
        if reponse not in ("oui", "non"):
            return affectation, _page_par_lien("Lien invalide", statut=400)
        if affectation.date_reponse is not None:
            return affectation, _page_par_lien("Réponse déjà enregistrée", _paragraphe(
                f"Vous aviez déjà répondu « {affectation.get_statut_display()} » à cette sollicitation."))
        return affectation, None

    def get(self, request, token, reponse):
        affectation, refus = self._affectation(token, reponse)
        if refus:
            return refus
        if reponse == "oui":
            return _demander_confirmation_par_lien(
                "Vous êtes disponible ?", f"Vous confirmez être disponible pour « {affectation.point.nom} ».",
                "Oui, je suis disponible")
        return _demander_confirmation_par_lien(
            "Vous n'êtes pas disponible ?", f"Vous déclinez la sollicitation pour « {affectation.point.nom} ».",
            "Je ne suis pas disponible")

    def post(self, request, token, reponse):
        affectation, refus = self._affectation(token, reponse)
        if refus:
            return refus

        # Un "oui" n'engage plus directement le bénévole : il passe par une validation du
        # régulateur avant confirmation définitive (retour terrain — jusqu'ici la réponse du
        # bénévole valait confirmation immédiate et sans arbitrage possible). Un "non" reste en
        # revanche définitif et immédiat, rien à valider dans ce sens.
        affectation.statut = StatutAffectation.EN_VALIDATION if reponse == "oui" else StatutAffectation.DECLINE
        affectation.date_reponse = timezone.now()
        affectation.save()

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="AffectationPointBenevole",
            objet_id=affectation.id,
            crise=affectation.point.crise,
            commentaire=f"{affectation.benevole.email} a répondu « {affectation.get_statut_display()} » pour le point {affectation.point.nom}",
        )

        if reponse == "non":
            # Les créneaux liés à une affectation déclinée n'ont plus lieu d'être : on les
            # retire du planning plutôt que de laisser un "confirmé" fantôme visible.
            affectation.creneaux.all().delete()
            return _page_par_lien("Indisponibilité enregistrée", _paragraphe("Merci de nous avoir prévenus."))
        _notify_regulateurs_creneau_a_valider(affectation, request)
        return _page_par_lien("Disponibilité enregistrée", _paragraphe(
            "Merci ! Elle est en attente de validation par le régulateur, qui vous confirmera votre créneau."))


class EngagementRessourcePublicView(APIView):
    """Page de suivi/confirmation publique d'une ressource affectée à une équipe — jeton
    opaque, pas de compte requis. Contrairement à ConfirmerAffectationBenevoleView (lien à
    sens unique, HTML brut), cette page reste consultable et actionnable à chaque étape avec
    le même lien : GET renvoie l'état courant, POST fait avancer d'une étape (séquence stricte,
    contrairement à TeamViewSet.definir_statut_ressource côté équipe qui peut sauter des
    étapes)."""
    permission_classes = [AllowAny]

    ACTIONS_PAR_STATUT = {
        StatutEngagementRessource.EN_ATTENTE: ["confirmer", "decliner"],
        StatutEngagementRessource.CONFIRME: ["transit"],
        # « Je rentre » se déclare aussi sans être passé par « arrivé » : on ne perd pas un
        # retour parce qu'une étape intermédiaire a été oubliée sur le terrain.
        StatutEngagementRessource.EN_TRANSIT: ["arrivee", "retour"],
        StatutEngagementRessource.DECLINE: [],
        StatutEngagementRessource.ARRIVE: ["retour"],
        StatutEngagementRessource.RENTRE: [],
    }

    def _serialize(self, engagement):
        return {
            "offer_title": engagement.offer.title,
            "team_nom": engagement.team.name,
            "mission_titre": engagement.team.mission_active.titre if engagement.team.mission_active_id else None,
            "statut": engagement.statut,
            "statut_libelle": engagement.get_statut_display(),
            "actions_possibles": self.ACTIONS_PAR_STATUT.get(engagement.statut, []),
        }

    def get(self, request, token):
        engagement = get_object_or_404(EngagementRessource, token_confirmation_empreinte=empreinte_jeton(token))
        return Response(self._serialize(engagement))

    def post(self, request, token):
        engagement = get_object_or_404(EngagementRessource, token_confirmation_empreinte=empreinte_jeton(token))
        action_demandee = request.data.get('action')
        if action_demandee not in self.ACTIONS_PAR_STATUT.get(engagement.statut, []):
            return Response(
                {"error": "Cette action n'est plus disponible pour cette étape."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        if action_demandee == "confirmer":
            engagement.statut = StatutEngagementRessource.CONFIRME
            engagement.date_confirmation = now
        elif action_demandee == "decliner":
            engagement.statut = StatutEngagementRessource.DECLINE
        elif action_demandee == "transit":
            engagement.statut = StatutEngagementRessource.EN_TRANSIT
            engagement.date_transit = now
        elif action_demandee == "arrivee":
            engagement.statut = StatutEngagementRessource.ARRIVE
            engagement.date_arrivee = now
        elif action_demandee == "retour":
            engagement.statut = StatutEngagementRessource.RENTRE
            engagement.date_retour = now
        engagement.save()
        if action_demandee in ("confirmer", "decliner"):
            from .views_equipes_outils import repondre_a_l_affectation
            repondre_a_l_affectation(engagement, accepte=action_demandee == "confirmer")

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Team",
            objet_id=engagement.team_id,
            commentaire=f"Ressource « {engagement.offer.title} » — statut (auto-confirmation) : {engagement.get_statut_display()}",
        )

        return Response(self._serialize(engagement))


class MaPositionView(generics.GenericAPIView):
    """Auto-déclaration de position par l'utilisateur connecté : jamais un traçage forcé en
    tâche de fond — c'est au frontend de décider quand appeler ce endpoint, seulement lorsqu'il
    a déjà obtenu la position pour une autre raison (carte, adresse...). Voir
    DernierePositionUtilisateur pour la sémantique exacte (un seul enregistrement par
    utilisateur et par environnement, écrasé à chaque capture)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        try:
            latitude = float(request.data.get('latitude'))
            longitude = float(request.data.get('longitude'))
        except (TypeError, ValueError):
            return Response(
                {'error': 'latitude et longitude sont requis et doivent être numériques'},
                status=status.HTTP_400_BAD_REQUEST
            )

        position, _ = DernierePositionUtilisateur.objects.update_or_create(
            utilisateur=request.user,
            environment=get_active_environment(request),
            defaults={'location': Point(longitude, latitude, srid=4326)},
        )
        return Response(DernierePositionUtilisateurSerializer(position, context={'request': request}).data, status=status.HTTP_200_OK)


class PositionsEquipesView(generics.ListAPIView):
    """Dernières positions connues des membres d'équipe (intervenants terrain), pour
    affichage sur la carte admin ou sur la "vue équipe" d'un bénévole — un acteur
    institutionnel voit celles de son territoire de responsabilité, un simple membre d'équipe ne voit que les positions
    des membres de SES propres équipes (jamais celles d'une équipe à laquelle il n'appartient
    pas, même logique que la localisation précise des demandes/offres).

    Une position n'est capturée qu'à l'occasion d'une autre action (jamais de traçage en tâche
    de fond, voir DernierePositionUtilisateur) : au-delà de POSITION_TTL, elle ne reflète plus
    fiablement où se trouve la personne — on ne l'affiche plus plutôt que de laisser croire
    qu'elle est toujours là."""

    POSITION_TTL = datetime.timedelta(hours=3)

    serializer_class = DernierePositionUtilisateurSerializer
    permission_classes = [permissions.IsAuthenticated]

    def _equipes_de_mon_territoire(self, env):
        """Sur une crise départementale ou plus (02/01/2027) : les équipes des structures de son
        territoire qui y sont engagées, pas celles de tout le pays."""
        from . import role_crise
        from .habitations import _institution_couvre_commune
        from .models import Crisis, Institution, Team

        etendues = role_crise.crises_etendues(self.request, Crisis.objects.filter(
            environment=env, end_date__isnull=True).values('pk'))
        if not etendues:
            return Q(pk__in=[])
        miennes = list(Institution.objects.filter(pk__in=role_crise.institutions_de(self.request)))
        engagees = Team.objects.filter(Q(assigned_crises__in=etendues) | Q(missions__crise_id__in=etendues))
        voisines = Institution.objects.filter(pk__in=engagees.values('institution_id')).exclude(commune_code=None)
        retenues = [v.pk for v in voisines if any(_institution_couvre_commune(m, v.commune_code) for m in miennes)]
        return Q(pk__in=engagees.values('pk'), institution_id__in=retenues)

    def get_queryset(self):
        # Élargi le 26/11/2026 (décision de Sylvain : « tous les intervenants de la même crise
        # ou de la même manifestation se voient ») : en plus de mes équipes, les membres des
        # équipes engagées sur les missions en cours de mes crises, et les bénévoles pointés
        # présents sur une manifestation du jour où je suis inscrit.
        from . import manifestations as mf
        from .models import InscriptionPoste, Mission, StatutInscriptionPoste

        env = get_active_environment(self.request)
        moi = self.request.user
        maintenant = timezone.now()
        qs = DernierePositionUtilisateur.objects.filter(
            environment=env, horodatage__gte=maintenant - self.POSITION_TTL,
        ).select_related('utilisateur')
        du_jour = dict(poste__manifestation__environment=env,
                       poste__manifestation__debut__lte=maintenant + datetime.timedelta(hours=12),
                       poste__manifestation__fin__gte=maintenant - datetime.timedelta(hours=6))
        # Une structure à accès limité ne suit que ses propres équipes et ses crises, comme un
        # intervenant : l'emplacement nominatif des secours ne va pas à qui n'est pas vérifié.
        from .acces_limite import Domaine, ferme_pour
        if get_effective_role(self.request) in INSTITUTIONAL_TYPES and not ferme_pour(self.request, Domaine.DOSSIERS):
            presents = InscriptionPoste.objects.filter(statut=StatutInscriptionPoste.PRESENT, **du_jour).values('utilisateur_id')
            from . import role_crise
            from .models import Crisis, Institution, Team, UserRole
            if get_effective_role(self.request) == UserRole.ADMINISTRATOR:
                return qs.filter(Q(utilisateur__teams__isnull=False) | Q(utilisateur_id__in=presents)).distinct()
            # Son territoire de responsabilité (31/12/2026) : ses équipes, celles des crises qu'il
            # suit, et les bénévoles présents sur ses manifestations ou celles de sa commune.
            miennes = role_crise.institutions_de(self.request)
            suivies = role_crise.crises_suivies(self.request, Crisis.objects.filter(
                environment=env, end_date__isnull=True).values('pk'))
            equipes = Team.objects.filter(
                Q(institution_id__in=miennes) | Q(members=moi) | Q(leader=moi) | Q(regulateur=moi)
                | Q(assigned_crises__in=suivies) | Q(missions__crise_id__in=suivies)
                | self._equipes_de_mon_territoire(env)).values('pk')
            communes = [c for c in Institution.objects.filter(pk__in=miennes).values_list('commune_code', flat=True) if c]
            presents = presents.filter(Q(poste__manifestation__institution_id__in=miennes)
                                       | Q(poste__manifestation__commune_code__in=communes))
            return qs.filter(Q(utilisateur__teams__in=equipes) | Q(utilisateur_id__in=presents)).distinct()
        en_cours = Mission.objects.filter(statut=Mission.Statut.EN_COURS, crise__isnull=False)
        mes_crises = en_cours.filter(Q(equipes__members=moi) | Q(equipes__leader=moi) | Q(equipes__regulateur=moi)).values('crise_id')
        equipes_de_mes_crises = en_cours.filter(crise_id__in=mes_crises).values('equipes')
        mes_manifestations = InscriptionPoste.objects.filter(utilisateur=moi, statut__in=mf.ACTIVES, **du_jour).values('poste__manifestation_id')
        presents = InscriptionPoste.objects.filter(
            poste__manifestation_id__in=mes_manifestations, statut=StatutInscriptionPoste.PRESENT).values('utilisateur_id')
        return qs.filter(
            Q(utilisateur__teams__members=moi) | Q(utilisateur__teams__in=equipes_de_mes_crises) | Q(utilisateur_id__in=presents)
        ).distinct()


class CreneauEquipeViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Planning d'une équipe : qui tient quel créneau, quel jour.

    Demande de Sylvain du 12/11/2026, après le constat qu'aucune table ne savait dire « cette
    équipe tient le soir du 14 » : les créneaux pointés à la main n'avaient de destination que
    dans les tours de garde d'une campagne. Le raisonnement — pourquoi une quatrième table qui
    parle de créneaux, et ce qui est signalé plutôt que refusé — est dans
    `core/planning_equipe.py`.

    L'écriture est réservée à qui gère l'équipe (`_appartient_a_equipe`) : un planning est un
    ordre de service, pas une suggestion.
    """

    queryset = CreneauEquipe.objects.select_related(
        "equipe", "utilisateur", "point", "mission",
    ).all()
    serializer_class = CreneauEquipeSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = super().get_queryset()
        equipe_id = self.request.query_params.get("equipe")
        if equipe_id:
            qs = qs.filter(equipe_id=equipe_id)
        crise_id = self.request.query_params.get("crise")
        if crise_id:
            qs = qs.filter(crise_id=crise_id)
        debut = self.request.query_params.get("debut")
        fin = self.request.query_params.get("fin")
        for valeur, champ in ((debut, "date__gte"), (fin, "date__lte")):
            if valeur:
                try:
                    qs = qs.filter(**{champ: datetime.date.fromisoformat(valeur)})
                except (TypeError, ValueError):
                    pass
        if admin_sans_filtre(self.request, self):
            return qs
        # Les équipes de mes institutions, PLUS celles dont je suis membre : un équipier doit
        # pouvoir lire le planning où il figure, même sans être rattaché à l'institution qui
        # la porte (une équipe déléguée, un renfort).
        institutions = list(institutions_visibles(self.request))
        return qs.filter(
            Q(equipe__institution_id__in=institutions)
            | Q(equipe__institution_delegataire_id__in=institutions)
            | Q(equipe__members=self.request.user)
        ).distinct()

    def _equipe_geree(self, equipe):
        return _peut_operer_equipe(self.request, equipe) or \
            administre(self.request, equipe)

    def perform_create(self, serializer):
        equipe = serializer.validated_data["equipe"]
        if not self._equipe_geree(equipe):
            raise PermissionDenied(
                "Vous ne pouvez composer le planning que des équipes de votre institution."
            )
        serializer.save(cree_par=self.request.user,
                        environment=get_active_environment(self.request))

    def perform_update(self, serializer):
        if not self._equipe_geree(serializer.instance.equipe):
            raise PermissionDenied(
                "Vous ne pouvez modifier que le planning des équipes de votre institution."
            )
        ligne = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION", objet_type="CreneauEquipe",
            objet_id=ligne.id, crise=ligne.crise,
            commentaire=(f"Créneau {ligne.date} {ligne.creneau} de l'équipe "
                         f"« {ligne.equipe.name} » : {ligne.get_statut_display()}"),
        )

    def perform_destroy(self, instance):
        if not self._equipe_geree(instance.equipe):
            raise PermissionDenied(
                "Vous ne pouvez retirer un créneau que du planning des équipes de votre "
                "institution."
            )
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="CreneauEquipe",
            objet_id=instance.id, crise=instance.crise,
            commentaire=(f"Créneau {instance.date} {instance.creneau} retiré du planning de "
                         f"l'équipe « {instance.equipe.name} »"),
        )
        instance.delete()

    @action(detail=False, methods=["post"], url_path="pointer")
    def pointer(self, request):
        """Pose (ou met à jour) plusieurs créneaux d'un coup — le geste de la grille.

        **Idempotent par construction** : la clé est `(équipe, personne, jour, créneau)`, et
        repointer la même case ne crée pas de doublon, elle met le statut à jour. Sans cela,
        deux clics feraient compter deux présents là où il n'y en a qu'un.

        Rend ce qui a été écrit ET ce qui cloche : doubles engagements et créneaux hors
        disponibilité déclarée. Aucun des deux n'est bloquant (voir
        `core/planning_equipe.py`), mais aucun n'est tu non plus."""
        from .planning_equipe import doubles_engagements, hors_disponibilite

        equipe_id = request.data.get("equipe")
        equipe = Team.objects.filter(pk=equipe_id).first() if equipe_id else None
        if equipe is None:
            return Response({"error": "Équipe inconnue."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not self._equipe_geree(equipe):
            return Response(
                {"error": "Vous ne pouvez composer le planning que des équipes de votre "
                          "institution."},
                status=status.HTTP_403_FORBIDDEN,
            )

        creneaux, ignores = _creneaux_choisis(
            request.data.get("creneaux"),
            [str(u) for u in equipe.members.values_list("id", flat=True)],
        )
        # Le motif rendu par `_creneaux_choisis` parle d'affectation : ici, le refus tient à
        # l'appartenance à l'équipe, et le dire autrement ferait chercher au mauvais endroit.
        for ignore in ignores:
            if ignore["motif"].startswith("Personne non affectée"):
                ignore["motif"] = "N'est pas membre de cette équipe."
        if not creneaux:
            return Response(
                {"error": "Aucun créneau exploitable.", "ignores": ignores},
                status=status.HTTP_400_BAD_REQUEST,
            )

        statut = request.data.get("statut") or StatutCreneauEquipe.PREVU
        if statut not in StatutCreneauEquipe.values:
            return Response({"error": "Statut inconnu."},
                            status=status.HTTP_400_BAD_REQUEST)

        point = None
        point_id = request.data.get("point")
        if point_id:
            point = PointOperationnel.objects.filter(pk=point_id).first()
            if point is None:
                return Response({"error": "Point opérationnel inconnu."},
                                status=status.HTTP_400_BAD_REQUEST)

        crise = None
        crise_id = request.data.get("crise")
        if crise_id:
            crise = Crisis.objects.filter(pk=crise_id).first()
            if crise is None:
                return Response({"error": "Crise inconnue."},
                                status=status.HTTP_400_BAD_REQUEST)
        elif equipe.mission_active_id and equipe.mission_active.crise_id:
            crise = equipe.mission_active.crise

        role = (request.data.get("role") or "").strip()
        environnement = get_active_environment(request)

        conflits = doubles_engagements(equipe, creneaux, request)
        ecarts = hors_disponibilite(
            equipe.institution, creneaux, environnement, request)

        crees = modifies = 0
        for utilisateur_id, jour, creneau in creneaux:
            ligne, cree = CreneauEquipe.objects.update_or_create(
                equipe=equipe, utilisateur_id=utilisateur_id, date=jour, creneau=creneau,
                defaults={
                    "statut": statut, "role": role, "point": point, "crise": crise,
                    "mission": equipe.mission_active, "cree_par": request.user,
                    "environment": environnement,
                },
            )
            if cree:
                crees += 1
            else:
                modifies += 1

        audit_log(
            request=request, action_code="AFFECTATION", objet_type="Team",
            objet_id=equipe.id, crise=crise,
            objets_ids=sorted({str(u) for u, _, _ in creneaux}),
            commentaire=(f"Planning de l'équipe « {equipe.name} » : {crees} créneau(x) posé(s)"
                         + (f", {modifies} mis à jour" if modifies else "")
                         + (f", {len(conflits)} double(s) engagement(s)" if conflits else "")),
        )

        return Response({
            "poses": crees,
            "mis_a_jour": modifies,
            "ignores": ignores,
            # Jamais tus : « 3 conflits » sans dire lesquels n'a jamais permis de décider.
            "conflits": conflits,
            "hors_disponibilite": ecarts,
        }, status=status.HTTP_201_CREATED if crees else status.HTTP_200_OK)

    @action(detail=False, methods=["get"], url_path="planning")
    def planning(self, request):
        """Le planning d'une équipe, jours en colonnes et personnes en lignes.

        `effectif_cible` (optionnel) fait rendre en plus la liste des créneaux sous-armés :
        la chercher à l'œil dans une grille de quatorze colonnes est exactement ce qu'un écran
        doit éviter de faire faire."""
        from .planning_equipe import creneaux_non_couverts, planning as construire_planning

        equipe_id = request.query_params.get("equipe")
        equipe = Team.objects.filter(pk=equipe_id).first() if equipe_id else None
        if equipe is None:
            return Response({"error": "Paramètre `equipe` requis."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not self._peut_lire(equipe):
            raise PermissionDenied("Vous n'avez pas accès au planning de cette équipe.")

        debut = None
        brut = request.query_params.get("debut")
        if brut:
            try:
                debut = datetime.date.fromisoformat(brut)
            except (TypeError, ValueError):
                debut = None

        donnees = construire_planning(
            equipe, debut=debut, jours=request.query_params.get("jours"),
            environnement=get_active_environment(request), request=request,
        )
        try:
            cible = int(request.query_params.get("effectif_cible") or 0)
        except (TypeError, ValueError):
            cible = 0
        donnees["effectif_cible"] = cible
        donnees["non_couverts"] = creneaux_non_couverts(donnees, cible)
        return Response(donnees)

    def _peut_lire(self, equipe):
        if administre(self.request, equipe):
            return True
        if equipe.members.filter(pk=self.request.user.pk).exists():
            return True
        return _peut_operer_equipe(self.request, equipe)
