# Dossiers, documents, biens sinistrés, commentaires et historique.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.http import FileResponse
from rest_framework.decorators import action
from rest_framework import viewsets, status, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404 as drf_get_object_or_404
from rest_framework.response import Response
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
from . import role_crise
from .acces_limite import AccesParDomaineMixin, Domaine
import hashlib
from .audit import audit_log
from .visibilite_offres import offres_visibles
from .perimetre_admin import institutions_visibles
from .depot_unique import DepotUniqueMixin
from .permissions import (
    administre,
    institution_agit_sur,
    IsInstitutionalActor,
    INSTITUTIONAL_TYPES,
    get_active_environment,
    get_effective_role,
    nom_affichable,
)
from .geo_lookup import commune_code_from_point
from .zone_scoping import (
    SECTEUR_CHAMP_PAR_NIVEAU,
    _institution_commune_or_400,
    filter_queryset_to_viewer_zone,
)
from .views_socle import (
    extract_exif_metadata,
    EnvironmentScopedViewSetMixin,
    _nommer_pour,
    _garder_le_rapport,
    _reponse_pdf,
    _information_zone_resolver,
    _institution_est_publique,
)
from .affectation_dossiers import (
    _exiger_regulation,
    STATUTS_DOSSIER_EN_ATTENTE,
    apprendre_affectation,
    resolve_besoin_for_request,
    _regulateurs_pour_dossier,
    populate_dossier_participants_and_notify,
)
from .models import (
    UserRole,
    Institution,
    AffectationRoleOperationnel,
    ImplicationInstitution,
    StatutImplication,
    Crisis,
    Request,
    Offer,
    Information,
    Notification,
    DossierParticipant,
    Document,
    DossierCommentaire,
    DossierHistorique,
    Dossier,
    Status,
    RequestType,
    Team,
    BienSinistre,
    Habitation,
    RattachementHabitation,
    StatutRattachementHabitation,
    StatutEvaluationHabitation,
)
from .branding import send_branded_mail_env_aware
from .serializers import (
    DocumentSerializer,
    DossierCommentaireSerializer,
    DossierHistoriqueSerializer,
    DossierSerializer,
    BienSinistreSerializer,
)
from django.shortcuts import get_object_or_404


def _notify_dossier_closure(dossier, request):
    """Prévient la personne à l'origine du dossier (demandeur ou signalant) que son dossier
    vient d'être résolu ou clôturé — jusqu'ici la seule notification qu'elle recevait était la
    prise en charge initiale (_assign_request_to_team/_assign_information_to_team), plus rien
    ensuite : elle n'apprenait jamais que sa situation avait été traitée. Silencieux si le
    dossier n'a pas d'origine identifiable (créé manuellement, sans demande/signalement) ou pas
    d'email exploitable."""
    if dossier.demande is not None:
        destinataire = dossier.demande.email_request
        prenom = dossier.demande.first_name_request
        nature = "demande"
        titre = dossier.demande.title
    elif dossier.information is not None:
        destinataire = dossier.information.email_information
        prenom = dossier.information.first_name_information
        nature = "signalement"
        titre = dossier.information.title
    else:
        return

    if not destinataire:
        return

    verbe = "résolue" if dossier.statut == Dossier.Statut.RESOLU else "clôturée"
    # Institution qui traite CE dossier (via l'équipe assignée, voir Team.institution) -- None
    # si pas encore d'équipe assignée, auquel cas send_branded_mail_env_aware retombe sur le
    # branding Assista-Crise par défaut (voir core/branding.py).
    institution = dossier.equipe.institution if dossier.equipe else None
    try:
        send_branded_mail_env_aware(
            request, institution,
            subject=f"Votre {nature} « {titre} » a été {verbe}",
            message=(
                f"Bonjour {prenom},\n\n"
                f"Nous vous informons que votre {nature} « {titre} » (dossier {dossier.numero}) "
                f"a été {verbe} par l'équipe {dossier.equipe.name if dossier.equipe else 'en charge'}.\n\n"
                "Merci pour votre confiance,\n"
                "{signature}"
            ),
            recipient_list=[destinataire],
            fail_silently=True,
        )
    except Exception as e:
        print(f"Erreur envoi email clôture dossier : {e}")


class DossierViewSet(AccesParDomaineMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    domaine_acces = Domaine.DOSSIERS   # accès limité : core/acces_limite.py
    # DossierSerializer déréférence crise/competence/equipe/mission/information/demande (FK)
    # pour chaque dossier — sans select_related, ~6 requêtes SQL par dossier rien que pour ça
    # (372 requêtes mesurées pour 76 dossiers DEMO, avant même unread_count, voir sa
    # dé-duplication ci-dessus). Le reste du coût restant (get_regulateurs) est une recherche
    # légitime par dossier (compétence/équipe), pas un N+1 à corriger.
    queryset = Dossier.objects.select_related('crise', 'competence', 'equipe', 'mission', 'information', 'demande',
                                              'besoin', 'poste_transmis_par').prefetch_related('besoins_moyens')
    serializer_class = DossierSerializer

    def get_permissions(self):
        # La lecture reste ouverte à tout utilisateur authentifié concerné (filtrée par
        # get_queryset : participant du dossier, ou compte institutionnel). Modifier ou
        # supprimer un dossier restait jusqu'ici possible à n'importe quel participant
        # (ex: un simple demandeur) faute de restriction dédiée — désormais réservé aux
        # comptes institutionnels, comme pour les autres écritures sensibles de l'app. La
        # création directe (sans passer par TeamViewSet.creer_dossier, seul chemin qui peuple
        # DossierParticipant/DossierHistorique correctement) était jusqu'ici ouverte à
        # n'importe quel compte authentifié — resserrée pour la même raison.
        if self.action in ("create", "update", "partial_update", "destroy", "vue_mairie"):
            return [IsInstitutionalActor()]
        return super().get_permissions()

    @action(detail=True, methods=["get"], url_path="rapport")
    def rapport(self, request, pk=None):
        """GET /api/dossiers/<id>/rapport/ -- le rapport du dossier en PDF (core/rapports_pdf.py) :
        demande d'origine, bien et dégâts relevés, chronologie, photos en annexe. Ouvert à qui
        voit déjà le dossier (get_queryset) : la personne concernée peut le joindre à sa
        déclaration de sinistre. Construit à la demande, jamais stocké, inscrit à la main courante."""
        from . import rapports_pdf

        dossier = self.get_object()
        resume = rapports_pdf.dossier_resume(dossier, _nommer_pour(request))
        pdf = rapports_pdf.generer("dossier", resume, edite_par=_nommer_pour(request)(request.user),
                                   toutes_les_photos=request.query_params.get("photos") == "toutes")
        _garder_le_rapport(request, "dossier", dossier.id, pdf, crise=dossier.crise)
        audit_log(request=request, action_code="EXPORT", objet_type="Dossier", objet_id=dossier.id,
                  commentaire=f"Rapport du dossier {dossier.numero} édité ({len(resume['photos'])} photo(s) en annexe)")
        return _reponse_pdf(pdf, f"rapport-dossier-{dossier.numero}")

    @action(detail=False, methods=["get"])
    def vue_mairie(self, request):
        """Dossiers dont la demande, le signalement, ou l'équipe rattachée relève de la
        commune de l'institution de l'utilisateur appelant — même garde que les autres
        actions vue_mairie de ce fichier."""
        commune_code = _institution_commune_or_400(request)
        if isinstance(commune_code, Response):
            return commune_code
        # Les équipes de SES institutions, pas celles de toute institution domiciliée dans la
        # commune (22/12/2026) : le siège d'une association départementale y faisait entrer ses
        # dossiers de tout le département, avec le nom et le téléphone des demandeurs.
        from . import role_crise
        miennes = role_crise.institutions_de(request)
        queryset = Dossier.objects.filter(
            Q(demande__commune_code=commune_code)
            | Q(information__commune_code=commune_code)
            | Q(equipe__institution_id__in=miennes) | Q(equipe__institution_delegataire_id__in=miennes),
            environment=get_active_environment(request),
        ).distinct()
        return Response(self.get_serializer(queryset, many=True).data)

    def get_queryset(self):
        qs = self._queryset_visible()
        if self.action != 'list':
            return qs
        # Filtres de la page Cellule de crise (29/11/2026) : elle chargeait TOUS les dossiers de
        # la zone, plusieurs fois, pour n'en garder que ceux d'une crise en attente. Colonnes en
        # clair seulement ; le cloisonnement ci-dessus reste appliqué.
        params = self.request.query_params
        if params.get('crise'):
            qs = qs.filter(crise_id=params['crise'])
        statuts = [x for x in (params.get('statut') or '').split(',') if x in Dossier.Statut.values]
        if statuts:
            qs = qs.filter(statut__in=statuts)
        if params.get('equipe'):
            qs = qs.filter(equipe_id=params['equipe'])
        return qs

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def transmettre(self, request, pk=None):
        """Passe le dossier à un autre poste de la cellule (Soutien, Logistique, Coordination),
        avec qui et quand -- tracé à l'audit et à la main courante (29/11/2026)."""
        from .main_courante_cellule import ecrire as ecrire_main_courante
        from .models import PosteCellule
        dossier = self.get_object()
        _exiger_regulation(request, dossier)
        poste = request.data.get('poste')
        if poste not in PosteCellule.values:
            return Response({"error": "Poste inconnu."}, status=status.HTTP_400_BAD_REQUEST)
        dossier.poste_cellule, dossier.poste_transmis_par, dossier.poste_transmis_le = poste, request.user, timezone.now()
        dossier.save(update_fields=['poste_cellule', 'poste_transmis_par', 'poste_transmis_le', 'modifie_le'])
        libelle = PosteCellule(poste).label
        audit_log(request=request, action_code="MODIFICATION", objet_type="Dossier", objet_id=dossier.id,
                  crise=dossier.crise, commentaire=f"Dossier transmis au poste {libelle} de la cellule")
        institution = getattr(request.user, 'institution', None)
        if institution is not None and dossier.crise_id:
            motif = (request.data.get('motif') or '').strip()[:300]
            ecrire_main_courante(institution, dossier.crise, request.user,
                                 f"Dossier {dossier.numero} transmis au poste {libelle}" + (f" : {motif}" if motif else "") + ".",
                                 categorie="ACTION", origine=nom_affichable(request.user, request) or request.user.username,
                                 lien=dossier, environment=get_active_environment(request))
        return Response(self.get_serializer(dossier).data)

    def _dans_la_zone(self, environment):
        """Les dossiers de la zone de l'appelant : même union que vue_mairie (demande,
        signalement, équipe rattachée), à tous les niveaux de secteur."""
        from . import role_crise
        # Voir vue_mairie : les équipes de ses institutions, pas le siège dans sa zone.
        miennes = role_crise.institutions_de(self.request)
        from .mobilisations import dossiers_rendus_pour
        rendus = dossiers_rendus_pour(self.request.user, miennes)

        def dossier_zone_resolver(niveau, code):
            champ = SECTEUR_CHAMP_PAR_NIVEAU[niveau]
            # Information n'a, contrairement à Request/Team.institution, que
            # commune_code (pas epci_code/departement_code/region_code dénormalisés) —
            # un filtre direct information__{champ} lève une FieldError dès que niveau
            # != "commune" (reproduit avec un compte scopé à la région : Mairie de
            # Tests, secteur_override="region" — la liste des DOSSIERS plante alors que
            # la liste des SIGNALEMENTS elle-même fonctionne, déjà protégée par
            # _information_zone_resolver). Même résolution via le référentiel Commune
            # que cette fonction, appliquée ici au sous-queryset Information joint.
            return (
                Q(**{f"demande__{champ}": code})
                | Q(information__in=Information.objects.filter(_information_zone_resolver(niveau, code)))
                | ((Q(equipe__institution_id__in=miennes) | Q(equipe__institution_delegataire_id__in=miennes))
                   & ~Q(pk__in=rendus.values('pk')))
            )
        from .requetes import sans_doublons_de
        qs = self.queryset.filter(environment=environment)
        return sans_doublons_de(qs, filter_queryset_to_viewer_zone(
            self.request, Dossier._base_manager.filter(environment=environment),
            resolver=dossier_zone_resolver,
        ))

    def get_object(self):
        """Ouvrir un dossier par son identifiant (15/12/2026) : n'importe quel compte
        institutionnel le pouvait, et l'affecter. Désormais seulement qui y a un rôle
        (core/role_crise.peut_voir_dossier)."""
        dossier = super().get_object()
        if get_effective_role(self.request) in INSTITUTIONAL_TYPES:
            from . import role_crise
            environment = get_active_environment(self.request)
            if not role_crise.peut_voir_dossier(
                    self.request, dossier,
                    lambda: self._dans_la_zone(environment).filter(pk=dossier.pk).exists()):
                raise PermissionDenied("Ce dossier ne relève ni de votre zone ni d'une crise où vous intervenez.")
        return dossier

    def _peut_faire_avancer(self, dossier) -> bool:
        """Statut intermédiaire, priorité, ordre (22/12/2026) : le chef ou le régulateur de l'équipe
        affectée, qui régule le dossier, ou l'institution de l'équipe. Tout compte institutionnel
        qui pouvait seulement VOIR le dossier (acteur accepté sur la commune) le faisait jusque-là."""
        from . import role_crise
        equipe, user = dossier.equipe, self.request.user
        if equipe is not None and user.id in (equipe.leader_id, equipe.regulateur_id):
            return True
        if get_effective_role(self.request) not in INSTITUTIONAL_TYPES:
            return False
        if role_crise.peut_reguler(self.request, dossier):
            return True
        return equipe is not None and bool(
            {equipe.institution_id, equipe.institution_delegataire_id} & set(role_crise.institutions_de(self.request)))

    def _peut_cloturer(self, dossier) -> bool:
        """Le régulateur du dossier, la collectivité qui pilote la crise, ou le responsable désigné
        d'une institution dont l'implication est VALIDÉE (22/12/2026 : celui d'une déclaration en
        attente ou refusée clôturait, et un agent de la collectivité gestionnaire était refusé)."""
        from . import role_crise
        user = self.request.user
        if administre(self.request, dossier):
            return True
        if dossier.participants.filter(utilisateur=user, role=DossierParticipant.Role.REGULATION).exists():
            return True
        if dossier.crise_id is None:
            return False
        if role_crise.est_gestionnaire(self.request, dossier.crise) and not role_crise.releve_d_une_autre(
                self.request, dossier.crise, role_crise._commune_et_point(dossier)[0]):
            return True
        return dossier.crise.implications.filter(responsable=user, actif=True,
                                                 statut=StatutImplication.VALIDEE).exists()

    #: Ce que le PATCH ordinaire ne change jamais (22/12/2026) : chacun a son geste, qui écrit
    #: l'historique, prévient les intéressés et vérifie le droit de régulation ou de clôture.
    CHAMPS_A_GESTE = {
        "equipe": "L'équipe se change par l'affectation du dossier.",
        "statut": "Le statut se change par « definir-statut », ou par la clôture.",
        "crise": "Un dossier ne change pas de crise.",
        "demande": "Un dossier ne change pas de demande d'origine.",
        "information": "Un dossier ne change pas de signalement d'origine.",
        "competence": "La compétence se change par la requalification du dossier.",
    }

    def perform_update(self, serializer):
        dossier, donnees = serializer.instance, serializer.validated_data
        refus = {champ: message for champ, message in self.CHAMPS_A_GESTE.items()
                 if champ in donnees and donnees[champ] != getattr(dossier, champ)}
        if refus:
            raise ValidationError(refus)
        if not self._peut_faire_avancer(dossier):
            raise PermissionDenied("Ce dossier est suivi par une autre structure.")
        self._exiger_origine_accessible(donnees, dossier)
        serializer.save()
        audit_log(request=self.request, action_code="MODIFICATION", objet_type="Dossier", objet_id=dossier.id,
                  crise=dossier.crise, commentaire=f"Dossier {dossier.numero} modifié ({', '.join(sorted(donnees)) or 'rien'}).")

    def perform_destroy(self, instance):
        # Effacer un dossier emporte son fil, ses commentaires et son historique : l'administrateur
        # seul, et c'est tracé (22/12/2026 : tout compte institutionnel qui le voyait le supprimait).
        if not administre(self.request, instance):
            raise PermissionDenied("Un dossier ne se supprime pas : clôturez-le.")
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="Dossier", objet_id=instance.id,
                  crise=instance.crise, commentaire=f"Suppression du dossier {instance.numero}.")
        instance.delete()

    def _queryset_visible(self):
        # Reconstruit depuis self.queryset (pas Dossier.objects.* directement) pour conserver
        # le select_related de la classe — sinon chaque branche ci-dessous repart d'un
        # queryset "nu" et le redéréférence à chaque objet en sérialisation.
        base = self.queryset
        user = self.request.user
        environment = get_active_environment(self.request)
        if not user.is_authenticated:
            return base.none()
        if get_effective_role(self.request) in INSTITUTIONAL_TYPES:
            # AVANT ce correctif, cette branche renvoyait TOUS les dossiers de l'environnement
            # actif, sans aucun filtre géographique — n'importe quel acteur institutionnel
            # voyait les dossiers de n'importe quelle institution tierce. Même union que
            # vue_mairie (demande/information/équipe rattachée), généralisée à tous les
            # niveaux de secteur via filter_queryset_to_viewer_zone — mais seulement sur la
            # liste par défaut : retrieve/update/destroy/cloturer restent ouverts à tout acteur
            # institutionnel indépendamment de sa zone, pour ne pas interférer avec le contrôle
            # d'accès déjà en place (régulateur/responsable de crise = 200, institutionnel
            # non-lié = 403) — "mon institution doit être ACTEUR sur la crise", hors scope ici.
            qs = base.filter(environment=environment)
            if self.action == 'list':
                return self._dans_la_zone(environment)
            return qs
        # Un chef d'équipe de terrain (leader/régulateur d'une équipe) doit voir TOUS les
        # dossiers de cette équipe, pas seulement ceux où il est lui-même participant — sinon
        # aucune vue d'ensemble possible pour coordonner plusieurs équipes à la fois.
        # Son équipe rentrée de mission, il n'en lit plus les dossiers (31/12/2026).
        from .mobilisations import dossiers_rendus_pour
        from .requetes import sans_doublons
        menees = Team.objects.filter(Q(leader=user) | Q(regulateur=user)).values_list('institution_id', flat=True)
        siennes = Q(equipe__leader=user) | Q(equipe__regulateur=user)
        if self.action == 'declarer_besoin':   # tout membre, même arrivé après l'affectation
            siennes |= Q(equipe__members=user)
        return sans_doublons(
            base.filter(environment=environment),
            Q(participants__utilisateur=user) | (
                siennes
                & ~Q(pk__in=dossiers_rendus_pour(user, menees).values('pk'))),
        )

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["request"] = self.request
        return context

    def _exiger_origine_accessible(self, donnees, instance=None):
        """Un dossier ne se rattache qu'à une demande, un signalement ou une habitation que
        l'appelant peut traiter, et dans la zone active (22/12/2026) : la réponse rend les
        coordonnées de la personne, que la liste des demandes, elle, cache hors de sa zone."""
        zone = get_active_environment(self.request)
        for champ in ("demande", "information", "habitation", "crise"):
            objet = donnees.get(champ)
            if objet is None or (instance is not None and getattr(instance, f"{champ}_id", None) == objet.pk):
                continue
            hors_zone = getattr(objet, "environment", zone) != zone
            if hors_zone or (champ != "crise" and not institution_agit_sur(self.request, objet)):
                raise PermissionDenied(
                    "Ce dossier ne peut pas être rattaché à un élément que votre institution ne traite pas.")

    def perform_create(self, serializer):
        self._exiger_origine_accessible(serializer.validated_data)
        dossier = serializer.save(environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Dossier",
            objet_id=dossier.id,
            commentaire=f"Création dossier : {dossier}",
        )

    @action(
        detail=True,
        methods=["post"]
    )
    def mark_viewed(self, request, pk=None):

        dossier = self.get_object()

        participant = dossier.participants.filter(
            utilisateur=request.user
        ).first()

        if participant:

            participant.date_derniere_vue = (
                timezone.now()
            )

            participant.save()

        return Response(
            {"status": "ok"}
        )

    @action(detail=True, methods=["post"], url_path="definir-priorite")
    def definir_priorite(self, request, pk=None):
        """Réservé au chef d'équipe de terrain (leader/régulateur de l'équipe affectée) ou à un
        acteur institutionnel : contrairement à update/partial_update (réservés institutionnel),
        cette action ne touche jamais qu'à `priorite`/`ordre`, pour permettre à un chef qui
        pilote plusieurs équipes de trier/prioriser sa tournée sans lui ouvrir toute l'édition
        du dossier."""
        dossier = self.get_object()
        user = request.user

        if not self._peut_faire_avancer(dossier):
            return Response(
                {"error": "Seul le chef ou le régulateur de l'équipe affectée peut modifier la priorité/l'ordre."},
                status=status.HTTP_403_FORBIDDEN,
            )

        priorite = request.data.get("priorite")
        if priorite is not None:
            if priorite not in Dossier.Priorite.values:
                return Response({"error": "Priorité invalide."}, status=status.HTTP_400_BAD_REQUEST)
            dossier.priorite = priorite

        ordre = request.data.get("ordre")
        if ordre is not None:
            try:
                dossier.ordre = int(ordre)
            except (TypeError, ValueError):
                return Response({"error": "L'ordre doit être un nombre entier."}, status=status.HTTP_400_BAD_REQUEST)

        dossier.save(update_fields=["priorite", "ordre"])
        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"], url_path="marquer-important")
    def marquer_important(self, request, pk=None):
        """Signale une urgence sur ce dossier — accessible à tout participant (pas réservé aux
        institutionnels, contrairement à update/partial_update) : un bénévole terrain doit
        pouvoir alerter le régulateur lui-même, sans attendre un point de situation. get_object()
        (via get_queryset()) garantit déjà que l'appelant est participant, chef/régulateur de
        l'équipe affectée, ou institutionnel — même garde que DossierCommentaireViewSet.
        perform_create. Bascule le flag (un second appel désactive) ; notifie les régulateurs
        uniquement au passage à True, jamais à la désactivation."""
        dossier = self.get_object()
        dossier.important = not dossier.important
        dossier.date_signalement_important = timezone.now() if dossier.important else None
        dossier.save(update_fields=["important", "date_signalement_important"])

        if dossier.important:
            regulateurs = _regulateurs_pour_dossier(dossier, dossier.equipe)
            institution = dossier.equipe.institution if dossier.equipe else None
            for regulateur in regulateurs:
                Notification.objects.create(
                    utilisateur=regulateur,
                    dossier=dossier,
                    titre="Dossier marqué important",
                    message=f"Le dossier {dossier.numero} ({dossier.titre}) a été signalé important par {request.user.email}.",
                    environment=dossier.environment,
                )
                try:
                    send_branded_mail_env_aware(
                        request, institution,
                        subject=f"Urgent : dossier {dossier.numero} marqué important",
                        message=(
                            f"Bonjour,\n\n"
                            f"Le dossier {dossier.numero} ({dossier.titre}) a été signalé "
                            f"comme important par {request.user.email}.\n\n"
                            "Connectez-vous pour plus de détails.\n\n"
                            "{signature}"
                        ),
                        recipient_list=[regulateur.email],
                        fail_silently=True,
                    )
                except Exception as e:
                    print(f"Erreur envoi email dossier important : {e}")
            audit_log(
                request=request,
                action_code="MODIFICATION",
                objet_type="Dossier",
                objet_id=dossier.id,
                crise=dossier.crise,
                commentaire=f"Dossier {dossier.numero} marqué important par {request.user.email}",
            )

        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)

    @action(detail=False, methods=["get"])
    def ma_file(self, request):
        """Dossiers en attente d'affectation sur les compétences (thèmes) du régulateur
        connecté — contrairement à la liste générale (tous les dossiers pour un compte
        institutionnel), ici filtrée à ce qui concerne réellement l'utilisateur."""
        user = request.user
        if not user.is_authenticated:
            return Response([])

        # Dans la zone active, et seulement ce que régule l'institution qui l'a nommé
        # (22/12/2026) : la file servait les dossiers du thème pour tout le pays.
        zone = get_active_environment(request)
        affectations = list(AffectationRoleOperationnel.objects.filter(
            utilisateur=user, role__code="REGULATEUR", actif=True, competence__isnull=False,
            environment=zone,
        ).select_related("institution__type"))

        en_attente = Dossier.objects.filter(
            statut__in=[Dossier.Statut.EN_ATTENTE_DISTRIBUTION, Dossier.Statut.EN_ATTENTE_AFFECTATION],
            competence_id__in={a.competence_id for a in affectations}, environment=zone,
        ).select_related("crise", "demande", "information").distinct()
        queryset = [
            d for d in en_attente
            if any(a.competence_id == d.competence_id and a.institution is not None
                   and role_crise.institution_regule(a.institution, d) for a in affectations)
        ]

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    def _affecter_equipe_un_dossier(self, dossier, team, request, reprendre=False):
        """Corps partagé par affecter_equipe (un dossier) et affecter_equipe_masse (plusieurs) :
        affecte l'équipe, fait passer le statut à AFFECTE s'il n'était qu'en attente (sert aussi
        de validation d'une affectation auto-suggérée, voir RequestViewSet/InformationViewSet
        .perform_create), historise, notifie, journalise. `reprendre` : ce qui manquait est trouvé,
        le dossier quitte aussi l'attente de moyens."""
        _exiger_regulation(request, dossier, team)
        ancien_statut = dossier.statut
        dossier.equipe = team
        if dossier.statut in (
            Dossier.Statut.NOUVEAU, Dossier.Statut.EN_ATTENTE_AFFECTATION,
            Dossier.Statut.EN_ATTENTE_DISTRIBUTION,
        ) or (reprendre and dossier.statut == Dossier.Statut.EN_ATTENTE_MOYENS):
            dossier.statut = Dossier.Statut.AFFECTE
        dossier.save(update_fields=['equipe', 'statut'])

        DossierHistorique.objects.create(
            dossier=dossier, auteur=request.user,
            evenement=f"Équipe affectée : {team.name}", environment=dossier.environment,
        )
        regulateurs = populate_dossier_participants_and_notify(
            dossier, equipe=team,
            notification_titre="Dossier affecté à votre équipe",
            notification_message=f"Le dossier {dossier.numero} ({dossier.titre}) a été affecté à l'équipe {team.name}.",
        )
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Dossier",
            objet_id=dossier.id, crise=dossier.crise,
            ancien_etat=ancien_statut, nouvel_etat=dossier.statut,
            commentaire=f"Équipe affectée au dossier {dossier.numero} : {team.name}",
        )
        self._prevenir_equipe(dossier, team, request, {u.pk for u in regulateurs})
        return dossier

    @staticmethod
    def _prevenir_equipe(dossier, team, request, deja_prevenus):
        """Le chef et les membres, au téléphone comme sur le site : jusqu'au 31/12/2026 ils ne le
        découvraient qu'en ouvrant l'écran. Le numéro et le titre, rien sur l'habitant."""
        from .notifications_application import prevenir
        personnes = {u.pk: u for u in team.members.filter(is_active=True)}
        if team.leader_id:
            personnes[team.leader_id] = team.leader
        personnes.pop(request.user.pk, None)
        for pk, personne in personnes.items():
            if pk not in deja_prevenus:
                prevenir(personne, "Nouveau dossier pour votre équipe",
                         f"Dossier {dossier.numero} confié à l'équipe {team.name}.",
                         lien="/terrain/dossiers", institution=team.institution,
                         crise=dossier.crise, environment=dossier.environment)

    @action(detail=True, methods=["post"], url_path="affecter-equipe", permission_classes=[IsInstitutionalActor])
    def affecter_equipe(self, request, pk=None):
        """Affecte (ou réaffecte) une équipe à ce dossier directement depuis la vue régulateur.
        Jusqu'ici, seule la création via assign_team/creer_dossier peuplait correctement
        DossierParticipant et notifiait les régulateurs — un dossier déjà existant sans équipe
        (ou à réaffecter) n'avait aucun chemin dédié, seulement le PATCH générique qui ne fait
        ni l'un ni l'autre. Fait passer le statut à AFFECTE s'il n'était qu'en attente."""
        dossier = self.get_object()
        team_id = request.data.get('equipe')
        if not team_id:
            return Response({"error": "Équipe requise."}, status=status.HTTP_400_BAD_REQUEST)
        team = get_object_or_404(Team, pk=team_id)
        dossier = self._affecter_equipe_un_dossier(dossier, team, request)
        data = dict(DossierSerializer(dossier, context=self.get_serializer_context()).data)
        # `apprendre` : voir apprendre_affectation (cellule de crise).
        if request.data.get('apprendre'):
            appris = apprendre_affectation(dossier, team, request)
            data["apprentissages"] = [appris] if appris else []
        return Response(data)

    @action(detail=True, methods=["post"], url_path="requalifier", permission_classes=[IsInstitutionalActor])
    def requalifier(self, request, pk=None):
        """Requalifie la demande d'un dossier : famille, pour qui, catégorie d'animaux
        (classement « quoi + pour qui », 27/11/2026). Un besoin relevé par radio arrive souvent
        approximatif ; un dépôt ancien a reçu un pour qui déduit. Encore en attente, le dossier
        est rapproché à nouveau, du plus précis au plus général ; affecté, il garde son équipe."""
        from .classement import choisir, competences_pour_demande, normaliser

        dossier = self.get_object()
        _exiger_regulation(request, dossier)
        demande = dossier.demande
        if demande is None:
            return Response({"error": "Ce dossier ne vient pas d'une demande."}, status=status.HTTP_400_BAD_REQUEST)
        attrs = {}
        if request.data.get('request_type'):
            attrs['request_type'] = get_object_or_404(RequestType, pk=request.data['request_type'])
        if 'beneficiaire' in request.data:
            attrs['beneficiaire'] = request.data.get('beneficiaire') or None
        if 'categorie_animaux' in request.data:
            attrs['categorie_animaux'] = request.data.get('categorie_animaux') or None
        if 'nombre_animaux' in request.data:
            n = request.data.get('nombre_animaux')
            attrs['nombre_animaux'] = int(n) if str(n or '').isdigit() else None
        erreurs = normaliser(attrs, "demande", demande)
        if erreurs:
            return Response(erreurs, status=status.HTTP_400_BAD_REQUEST)
        for champ, valeur in attrs.items():
            setattr(demande, champ, valeur)
        demande.save(update_fields=list(attrs.keys()))
        champs = []
        besoin = resolve_besoin_for_request(demande)
        if besoin is not None and besoin.id != dossier.besoin_id:
            dossier.besoin = besoin
            champs.append('besoin')
        if dossier.statut in STATUTS_DOSSIER_EN_ATTENTE:
            competence, equipe = choisir(dossier.crise, competences_pour_demande(demande), demande)
            if competence is not None:
                dossier.competence, dossier.equipe = competence, equipe
                champs += ['competence', 'equipe']
        if champs:
            dossier.save(update_fields=champs)
        from .classement import COURT
        libelle = f"{demande.request_type}" + (f" · {COURT[demande.beneficiaire]}" if demande.beneficiaire in COURT else "")
        DossierHistorique.objects.create(dossier=dossier, evenement=f"Requalifié : {libelle}", environment=dossier.environment)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Dossier", objet_id=dossier.id,
                  crise=dossier.crise, commentaire=f"Dossier {dossier.numero} requalifié : {libelle}")
        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)

    @action(detail=False, methods=["post"], url_path="affecter-equipe-masse", permission_classes=[IsInstitutionalActor])
    def affecter_equipe_masse(self, request):
        """Réaffecte plusieurs dossiers à une même équipe en une fois (ex: transférer toute la
        file d'une équipe indisponible vers une autre) -- même effet que affecter_equipe appelé
        un par un, juste groupé pour éviter de le faire dossier par dossier depuis l'UI."""
        dossier_ids = request.data.get('dossiers') or []
        team_id = request.data.get('equipe')
        if not dossier_ids:
            return Response({"error": "Aucun dossier sélectionné."}, status=status.HTTP_400_BAD_REQUEST)
        if not team_id:
            return Response({"error": "Équipe requise."}, status=status.HTTP_400_BAD_REQUEST)
        team = get_object_or_404(Team, pk=team_id)

        dossiers = list(self.get_queryset().filter(pk__in=dossier_ids))
        for dossier in dossiers:  # tout ou rien : vérifié avant la première affectation
            _exiger_regulation(request, dossier, team)
        apprentissages = []
        for dossier in dossiers:
            self._affecter_equipe_un_dossier(dossier, team, request)
            if request.data.get('apprendre'):
                appris = apprendre_affectation(dossier, team, request)
                if appris:
                    apprentissages.append(appris)

        return Response({
            "affectes": len(dossiers),
            "dossiers": DossierSerializer(dossiers, many=True, context=self.get_serializer_context()).data,
            "apprentissages": apprentissages,
        })

    @action(detail=True, methods=["post"], url_path="definir-statut", permission_classes=[permissions.IsAuthenticated])
    def definir_statut(self, request, pk=None):
        """Change le statut du dossier directement depuis la vue régulateur — ou depuis "Mes
        interventions" pour le chef/régulateur de l'équipe affectée (même garde que
        definir_priorite/marquer_important ci-dessus : un chef d'équipe non-institutionnel doit
        pouvoir faire évoluer le statut de ses propres dossiers sans attendre un institutionnel).
        Pour les statuts intermédiaires (avant clôture) uniquement. CLOTURE/RESOLU restent
        exclusivement gérés par cloturer(), qui a sa propre garde plus stricte (régulateur du
        dossier ou responsable de la crise, pas n'importe quel institutionnel) — jamais
        dupliquée ici."""
        dossier = self.get_object()
        if not self._peut_faire_avancer(dossier):
            return Response(
                {"error": "Seul le chef ou le régulateur de l'équipe affectée peut changer le statut."},
                status=status.HTTP_403_FORBIDDEN,
            )

        nouveau_statut = request.data.get('statut')
        statuts_autorises = (
            Dossier.Statut.NOUVEAU, Dossier.Statut.EN_ATTENTE_DISTRIBUTION,
            Dossier.Statut.EN_ATTENTE_AFFECTATION, Dossier.Statut.AFFECTE, Dossier.Statut.EN_COURS,
        )
        if nouveau_statut not in statuts_autorises:
            return Response(
                {"error": "Statut invalide pour cette action (utilisez plutôt cloturer pour clôturer/résoudre)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ancien_statut = dossier.statut
        if ancien_statut in (Dossier.Statut.CLOTURE, Dossier.Statut.RESOLU) \
                and not role_crise.peut_reguler(request, dossier):
            return Response(
                {"error": "Ce dossier est clos : la régulation seule peut le rouvrir."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if nouveau_statut == ancien_statut:   # double appui : ni trace ni notification en double
            return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)
        dossier.statut = nouveau_statut
        dossier.save(update_fields=['statut'])

        DossierHistorique.objects.create(
            dossier=dossier, auteur=request.user,
            evenement=f"Statut changé : {dossier.get_statut_display()}", environment=dossier.environment,
        )
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Dossier",
            objet_id=dossier.id, crise=dossier.crise,
            ancien_etat=ancien_statut, nouvel_etat=nouveau_statut,
            commentaire=f"Statut du dossier {dossier.numero} changé : {ancien_statut} → {nouveau_statut}",
        )
        # Angle mort relevé en audit : un changement de statut intermédiaire ne notifiait
        # personne, contrairement à marquer_important/cloturer sur le même ViewSet — même
        # motif que DossierCommentaireViewSet.perform_create (tous les participants, sauf
        # l'auteur du changement).
        prevenus = {request.user.id}
        for participant in dossier.participants.select_related('utilisateur'):
            if participant.utilisateur_id in prevenus:
                continue
            prevenus.add(participant.utilisateur_id)
            Notification.objects.create(
                utilisateur=participant.utilisateur,
                dossier=dossier,
                titre="Statut du dossier modifié",
                message=f"Le dossier {dossier.numero} ({dossier.titre}) est passé au statut « {dossier.get_statut_display()} ».",
                environment=dossier.environment,
            )
        if nouveau_statut == Dossier.Statut.EN_COURS:
            # La collectivité, même quand personne chez elle ne participe au dossier (31/12/2026).
            from .suivi_demandeur import prevenir_la_regulation
            prevenir_la_regulation(
                dossier, f"Dossier {dossier.numero} en cours",
                "L'équipe est à l'œuvre sur ce dossier"
                + (f" ({dossier.equipe.name})." if dossier.equipe_id else "."), sauf=prevenus)
        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"], url_path="terminer-terrain", permission_classes=[permissions.IsAuthenticated])
    def terminer_terrain(self, request, pk=None):
        """« Terminé sur le terrain » (31/12/2026) : le chef de l'équipe le signale, le dossier passe
        « résolu », en attente de clôture, et la collectivité est prévenue. Elle garde la clôture ;
        l'habitant n'est averti qu'à ce moment-là."""
        dossier = self.get_object()
        if not self._peut_faire_avancer(dossier):
            return Response({"error": "Seul le chef ou le régulateur de l'équipe affectée peut le signaler."},
                            status=status.HTTP_403_FORBIDDEN)
        if dossier.statut == Dossier.Statut.RESOLU:   # rejeu
            return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)
        if dossier.equipe_id is None or dossier.statut not in (Dossier.Statut.AFFECTE, Dossier.Statut.EN_COURS):
            return Response({"error": "Ce dossier n'est pas en cours d'intervention."},
                            status=status.HTTP_400_BAD_REQUEST)
        ancien_statut = dossier.statut
        from . import besoins_moyens
        if besoins_moyens.apres_terrain(dossier, request.user):
            # Une partie est faite, il manque encore quelque chose : le dossier attend, il n'est pas fini.
            return self._retour_en_attente_de_moyens(request, dossier, ancien_statut)
        dossier.statut, dossier.date_resolution = Dossier.Statut.RESOLU, timezone.now()
        dossier.save(update_fields=['statut', 'date_resolution'])
        DossierHistorique.objects.create(
            dossier=dossier, auteur=request.user, evenement="Terminé sur le terrain, en attente de clôture",
            commentaire=(request.data.get("commentaire") or "").strip() or None, environment=dossier.environment)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Dossier", objet_id=dossier.id,
                  crise=dossier.crise, ancien_etat=ancien_statut, nouvel_etat=dossier.statut,
                  commentaire=f"Dossier {dossier.numero} signalé terminé sur le terrain")
        from .suivi_demandeur import prevenir_la_regulation
        from .suivi_elevage import dossier_termine_sur_le_terrain
        dossier_termine_sur_le_terrain(dossier)
        prevenir_la_regulation(
            dossier, f"Dossier {dossier.numero} terminé sur le terrain",
            f"L'équipe {dossier.equipe.name} a fini son intervention. Vérifiez, puis clôturez le dossier.",
            sauf={request.user.id})
        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)

    def _retour_en_attente_de_moyens(self, request, dossier, ancien_statut):
        dossier.statut = Dossier.Statut.EN_ATTENTE_MOYENS
        dossier.save(update_fields=['statut'])
        DossierHistorique.objects.create(
            dossier=dossier, auteur=request.user, evenement="Passage terminé, il manque encore des moyens",
            commentaire=(request.data.get("commentaire") or "").strip() or None, environment=dossier.environment)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Dossier", objet_id=dossier.id,
                  crise=dossier.crise, ancien_etat=ancien_statut, nouvel_etat=dossier.statut,
                  commentaire=f"Dossier {dossier.numero} : passage terminé, en attente de moyens")
        return Response(DossierSerializer(dossier, context=self.get_serializer_context()).data)

    def _est_de_l_equipe(self, dossier) -> bool:
        from .mobilisations import equipe_rentree
        equipe, user = dossier.equipe, self.request.user
        return equipe is not None and not equipe_rentree(dossier) and (
            user.id in (equipe.leader_id, equipe.regulateur_id) or equipe.members.filter(id=user.id).exists())

    @action(detail=True, methods=["post"], url_path="besoins", permission_classes=[permissions.IsAuthenticated])
    def declarer_besoin(self, request, pk=None):
        """« Il manque quelque chose » (01/01/2027) : tout membre de l'équipe, pas seulement son chef,
        déclare ce qu'il faut pour finir. Rejouable : `identifiant_client` ne crée qu'un besoin."""
        import uuid

        from . import besoins_moyens
        dossier = self.get_object()
        if not self._est_de_l_equipe(dossier) and not self._peut_faire_avancer(dossier):
            raise PermissionDenied("Seuls l'équipe de ce dossier et la régulation peuvent déclarer un besoin.")
        libelle = " ".join(str(request.data.get("libelle") or "").split())[:80]
        genre = request.data.get("genre") or "MATERIEL"
        try:
            quantite = int(request.data.get("quantite") or 1)
        except (TypeError, ValueError):
            raise ValidationError({"error": "Quantité illisible."})
        identifiant = str(request.data.get("identifiant_client") or "")[:200] or None
        if identifiant:
            try:
                identifiant = uuid.UUID(identifiant)
            except ValueError:   # Android numérote ses gestes autrement : le même texte donne le même besoin
                identifiant = uuid.uuid5(dossier.pk, f"{request.user.pk}:{identifiant}")
        if not besoins_moyens.cle_de(libelle):
            raise ValidationError({"error": "Indiquez ce qui manque."})
        if genre not in ("MATERIEL", "RENFORT") or not 1 <= quantite <= 100000:
            raise ValidationError({"error": "Indiquez une quantité entre 1 et 100 000."})
        ancien = dossier.statut
        try:
            besoin, cree = besoins_moyens.declarer(
                dossier, request.user, libelle=libelle, genre=genre, quantite=quantite,
                urgent=request.data.get("urgent") in (True, "true", 1, "1"),
                precision=str(request.data.get("precision") or "").strip()[:500], identifiant=identifiant)
        except ValueError as erreur:
            raise ValidationError({"error": str(erreur)})
        if cree:
            audit_log(request=request, action_code="CREATION", objet_type="BesoinDossier", objet_id=besoin.pk, crise=dossier.crise,
                      ancien_etat=ancien, nouvel_etat="EN_ATTENTE_MOYENS",
                      commentaire=f"Dossier {dossier.numero} : besoin déclaré, {besoin.libelle} × {besoin.quantite}")
        return Response(DossierSerializer(self.get_object(), context=self.get_serializer_context()).data,
                        status=status.HTTP_201_CREATED if cree else status.HTTP_200_OK)

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def cloturer(self, request, pk=None):
        """Clôture un dossier (ou le marque résolu, via {"statut": "RESOLU"} dans le corps
        de la requête). Réservé au régulateur affecté à ce dossier précis (DossierParticipant
        role=REGULATION), au responsable désigné de l'institution impliquée sur la crise
        (ImplicationInstitution.responsable), ou à un administrateur — pas open-bar à tout
        compte institutionnel comme le PATCH générique."""
        dossier = self.get_object()
        user = request.user

        if not self._peut_cloturer(dossier):
            return Response(
                {"error": "Seul le régulateur affecté à ce dossier ou le responsable de la crise peut le clôturer."},
                status=status.HTTP_403_FORBIDDEN,
            )

        nouveau_statut = request.data.get("statut", Dossier.Statut.CLOTURE)
        if nouveau_statut not in (Dossier.Statut.CLOTURE, Dossier.Statut.RESOLU):
            return Response({"error": "Statut de clôture invalide."}, status=status.HTTP_400_BAD_REQUEST)

        ancien_statut = dossier.statut
        if ancien_statut == nouveau_statut:   # double appui : l'habitant n'est pas prévenu deux fois
            return Response({"status": "ok", "statut": dossier.statut})
        from .besoins_moyens import avant_cloture
        avant_cloture(dossier, user)
        dossier.statut = nouveau_statut
        if nouveau_statut == Dossier.Statut.CLOTURE:
            dossier.date_cloture = timezone.now()
        else:
            dossier.date_resolution = timezone.now()
        dossier.save()

        DossierHistorique.objects.create(
            dossier=dossier, auteur=user,
            evenement=f"Dossier {dossier.get_statut_display().lower()}",
            commentaire=request.data.get("commentaire"),
            environment=dossier.environment,
        )

        audit_log(
            request=request,
            action_code="CLOTURE",
            objet_type="Dossier",
            objet_id=dossier.id,
            crise=dossier.crise,
            ancien_etat=ancien_statut,
            nouvel_etat=nouveau_statut,
            commentaire=f"Dossier {dossier.numero} {dossier.get_statut_display().lower()} par {user.email}",
        )

        from .suivi_demandeur import poser_statut, prevenir_de_la_cloture
        poser_statut(dossier.demande, Status.PROCESSED)
        _notify_dossier_closure(dossier, request)
        prevenir_de_la_cloture(dossier, user)

        return Response({"status": "ok", "statut": dossier.statut})


def _contribue_au_dossier(user, dossier) -> bool:
    """Qui peut commenter un dossier et y verser une photo : ses participants, et les membres
    ACTUELS de l'équipe qui en a la charge.

    Jusqu'au 14/11/2026 seuls les participants le pouvaient, et la liste des participants est
    figée à l'affectation du dossier (`populate_dossier_participants_and_notify`). Un
    intervenant entré dans l'équipe le lendemain pouvait donc LIRE les photos du dossier
    (`check_document_access` regarde l'équipe) mais ni en ajouter ni commenter : sur le
    terrain, c'est celui qui est devant la maison qui doit pouvoir photographier."""
    if dossier is None or not user.is_authenticated:
        return False
    from .mobilisations import equipe_rentree
    equipe = dossier.equipe if not equipe_rentree(dossier) else None
    if equipe is not None and (
        user.id in (equipe.leader_id, equipe.regulateur_id)
        or equipe.members.filter(id=user.id).exists()
    ):
        return True
    return dossier.participants.filter(utilisateur=user).exists()


def _exiger_auteur(request, auteur_id):
    """Un commentaire ou une photo ne se modifie ou ne s'efface que par son auteur, ou par
    l'autorité locale et l'administrateur à qui le dossier est visible (22/12/2026)."""
    if auteur_id == request.user.id or get_effective_role(request) in (
            UserRole.ADMINISTRATOR, UserRole.LOCAL_AUTHORITY):
        return
    raise PermissionDenied("Seul son auteur, ou la collectivité, peut le modifier ou le supprimer.")


def _dossiers_consultables(request):
    """Les dossiers dont un compte institutionnel lit les commentaires, photos et chronologie :
    ceux de sa zone, ceux de ses équipes, ceux des crises que sa collectivité pilote. Le même
    périmètre que l'ouverture d'un dossier (role_crise.peut_voir_dossier), en requête."""
    from . import role_crise
    environment = get_active_environment(request)
    base = Dossier._base_manager.filter(environment=environment)
    if get_effective_role(request) == UserRole.ADMINISTRATOR:
        return base
    vue = DossierViewSet(request=request, action='list')
    miennes = role_crise.institutions_de(request)
    # En une requête : les crises qu'il a ouvertes, ou qu'une de ses collectivités pilote.
    publiques = [i.pk for i in Institution.objects.filter(pk__in=miennes).select_related('type')
                 if _institution_est_publique(i)]
    crises = Crisis.objects.filter(environment=environment).filter(
        Q(author=request.user)
        | Q(pk__in=ImplicationInstitution.objects.filter(
            institution_id__in=publiques, actif=True, renfort=False,
            statut=StatutImplication.VALIDEE).values('crise_id'))).values('pk')
    from .mobilisations import dossiers_rendus_pour
    return base.filter(
        Q(pk__in=vue._dans_la_zone(environment).values('pk'))
        | ((Q(equipe__institution_id__in=miennes) | Q(equipe__institution_delegataire_id__in=miennes))
           & ~Q(pk__in=dossiers_rendus_pour(request.user, miennes).values('pk')))
        | Q(crise_id__in=crises))


def _dossier_de_l_objet(vue):
    """Le dossier du commentaire ou de la photo désigné par l'URL, pour les routes de détail."""
    pk = vue.kwargs.get('pk') if getattr(vue, 'kwargs', None) else None
    if not pk:
        return None
    try:
        return vue.queryset.model.objects.filter(pk=pk).values_list('dossier_id', flat=True).first()
    except (DjangoValidationError, ValueError):
        return None


def _q_contenu_des_dossiers(request, prefixe="dossier", dossier_vise=None):
    """Commentaires, photos et chronologie visibles par l'appelant. Un dossier précis (`?dossier=`,
    ou celui de l'objet ouvert) est vérifié avec la règle exacte d'ouverture d'un dossier."""
    visible = _q_dossiers_ou_je_contribue(request.user, f"{prefixe}__")
    if get_effective_role(request) not in INSTITUTIONAL_TYPES:
        return visible
    visible |= Q(**{f"{prefixe}__in": _dossiers_consultables(request).values('pk')})
    demande = dossier_vise or (request.query_params.get('dossier') if hasattr(request, 'query_params') else None)
    if demande:
        try:
            dossier = Dossier.objects.filter(pk=demande, environment=get_active_environment(request)).first()
        except (DjangoValidationError, ValueError):
            dossier = None
        if dossier is not None and _voit_le_dossier(request, dossier):
            visible |= Q(**{prefixe: dossier})
    return visible


def _voit_le_dossier(request, dossier) -> bool:
    from . import role_crise
    vue = DossierViewSet(request=request, action='list')
    return role_crise.peut_voir_dossier(
        request, dossier, lambda: vue._dans_la_zone(dossier.environment).filter(pk=dossier.pk).exists())


def _peut_contribuer_au_dossier(request, dossier) -> bool:
    if _contribue_au_dossier(request.user, dossier):
        return True
    return get_effective_role(request) in INSTITUTIONAL_TYPES and _voit_le_dossier(request, dossier)


def _habitations_de_ma_zone(request):
    # Habitation ne porte que sa commune : même traduction que les signalements.
    return filter_queryset_to_viewer_zone(
        request, Habitation.objects.filter(environment=get_active_environment(request)),
        resolver=_information_zone_resolver).values('pk')


def _peut_joindre_un_document(request, objet, modele) -> bool:
    """Joindre une pièce à une demande ou à une offre : son auteur, une équipe qui s'en occupe,
    une structure qui la suit dans sa zone."""
    user = request.user
    environment = get_active_environment(request)
    if objet.environment != environment:
        return False
    if objet.author_id == user.id or administre(request, objet):
        return True
    if modele.objects.filter(pk=objet.pk).filter(
            Q(assigned_teams__members=user) | Q(assigned_teams__leader=user)).exists():
        return True
    if get_effective_role(request) not in INSTITUTIONAL_TYPES:
        return False
    if modele is Request:
        suivies = filter_queryset_to_viewer_zone(request, Request.objects.filter(environment=environment))
    else:
        suivies = filter_queryset_to_viewer_zone(
            request, offres_visibles(request, Offer.objects.filter(environment=environment)))
    return suivies.filter(pk=objet.pk).exists()


def _q_documents_de_ma_zone(request, environment):
    from . import role_crise
    return (
        Q(habitation__in=_habitations_de_ma_zone(request))
        | Q(demande__in=filter_queryset_to_viewer_zone(
            request, Request.objects.filter(environment=environment)).values('pk'))
        | Q(offre__in=filter_queryset_to_viewer_zone(
            request, offres_visibles(request, Offer.objects.filter(environment=environment))).values('pk'))
        | Q(offre__assigned_teams__institution_id__in=role_crise.institutions_de(request))
        | Q(bien__in=_biens_visibles(request, BienSinistre.objects.filter(environment=environment)).values('pk'))
    )


def _q_dossiers_ou_je_contribue(user, prefixe="dossier__"):
    """Le même périmètre que `_contribue_au_dossier`, en filtre de requête."""
    return (
        Q(**{f"{prefixe}participants__utilisateur": user})
        | Q(**{f"{prefixe}equipe__members": user})
        | Q(**{f"{prefixe}equipe__leader": user})
        | Q(**{f"{prefixe}equipe__regulateur": user})
    )


def _biens_visibles(request, queryset):
    """Les biens sinistrés que l'appelant gère : ceux que sa collectivité a relevés, et ceux de
    sa commune. L'administrateur voit ceux de l'institution qu'il regarde, ou tous."""
    from .perimetre_admin import institutions_visibles

    visibles = institutions_visibles(request)
    if visibles is None:
        return queryset
    communes = [c for c in Institution.objects.filter(pk__in=visibles).values_list("commune_code", flat=True) if c]
    return queryset.filter(Q(institution_id__in=visibles) | Q(commune_code__in=communes))


def _voit_le_bien(request, bien) -> bool:
    if get_effective_role(request) not in INSTITUTIONAL_TYPES:
        return False
    return _biens_visibles(request, BienSinistre.objects.filter(pk=bien.pk)).exists()


class BienSinistreViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Biens sinistrés autres que les habitations (voir BienSinistre.__doc__) : véhicules,
    bateaux, hangars, matériel. Réservé aux acteurs institutionnels -- on y trouve des
    immatriculations et des coordonnées de propriétaires. Chacun gère ceux de sa collectivité
    et de sa commune."""

    queryset = BienSinistre.objects.select_related("crise", "institution", "cree_par").all()
    serializer_class = BienSinistreSerializer
    permission_classes = [IsInstitutionalActor]
    filterset_fields = ["crise", "type_bien", "statut_evaluation"]

    def get_queryset(self):
        return _biens_visibles(self.request, super().get_queryset())

    def perform_create(self, serializer):
        from .perimetre_admin import institution_regardee

        crise = serializer.validated_data.get("crise")
        if crise is not None and crise.end_date is not None:
            raise ValidationError({"crise": "Cette crise est close : on n'y ajoute plus de bien sinistré."})
        institution = institution_regardee(self.request)
        bien = serializer.save(environment=get_active_environment(self.request), institution=institution, cree_par=self.request.user)
        # La commune : celle du point relevé, à défaut celle de la collectivité qui relève.
        commune = commune_code_from_point(bien.location) if bien.location else None
        bien.commune_code = commune or getattr(institution, "commune_code", None)
        if bien.statut_evaluation in StatutEvaluationHabitation.avec_degats() and not bien.nature_degats:
            from .models import NatureDegatsHabitation
            bien.nature_degats = NatureDegatsHabitation.pour_la_crise(bien.crise)
        bien.save(update_fields=["commune_code", "nature_degats"])
        audit_log(request=self.request, action_code="CREATION", objet_type="BienSinistre", objet_id=bien.id, crise=bien.crise,
                  commentaire=f"Bien sinistré relevé : {bien.get_type_bien_display()} — {bien.designation}")

    def perform_update(self, serializer):
        bien = serializer.save()
        audit_log(request=self.request, action_code="MODIFICATION", objet_type="BienSinistre", objet_id=bien.id, crise=bien.crise,
                  commentaire=f"Bien sinistré modifié : {bien.designation}")

    def perform_destroy(self, instance):
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="BienSinistre", objet_id=instance.id, crise=instance.crise,
                  commentaire=f"Bien sinistré supprimé : {instance.designation}")
        for document in instance.documents.all():      # les fichiers, pas seulement les lignes
            document.fichier.delete(save=False)
        instance.delete()

    def _rapport(self, request, bien):
        from . import rapports_pdf

        resume = rapports_pdf.bien_resume(bien, _nommer_pour(request))
        pdf = rapports_pdf.generer("bien", resume, edite_par=_nommer_pour(request)(request.user),
                                   toutes_les_photos=request.query_params.get("photos") == "toutes")
        _garder_le_rapport(request, "bien", bien.id, pdf, crise=bien.crise)
        return pdf, resume

    @action(detail=True, methods=["get"], url_path="rapport")
    def rapport(self, request, pk=None):
        """GET /api/biens-sinistres/<id>/rapport/ -- le dossier du bien en PDF, à remettre à son
        propriétaire : ce que c'est, où il était, la cause et l'état du dommage, les photos."""
        bien = self.get_object()
        pdf, resume = self._rapport(request, bien)
        audit_log(request=request, action_code="EXPORT", objet_type="BienSinistre", objet_id=bien.id, crise=bien.crise,
                  commentaire=f"Rapport du bien sinistré « {bien.designation} » édité ({len(resume['photos'])} photo(s))")
        return _reponse_pdf(pdf, "rapport-bien-sinistre")

    @action(detail=True, methods=["post"], url_path="envoyer-au-proprietaire")
    def envoyer_au_proprietaire(self, request, pk=None):
        """POST /api/biens-sinistres/<id>/envoyer-au-proprietaire/ -- envoie le rapport du bien,
        en pièce jointe, à l'adresse du propriétaire enregistrée sur la fiche (et à aucune autre)."""
        from . import cloture_crise
        from .audit import send_mail_with_attachment_logged

        bien = self.get_object()
        adresse = (bien.proprietaire_email or "").strip()
        if not adresse:
            return Response({"error": "Renseignez d'abord le courriel du propriétaire sur la fiche."}, status=status.HTTP_400_BAD_REQUEST)
        pdf, _resume = self._rapport(request, bien)
        collectivite = bien.institution.nom if bien.institution_id else "la collectivité"
        send_mail_with_attachment_logged(
            request, f"Rapport de constat — {bien.designation}",
            f"Bonjour,\n\nVous trouverez en pièce jointe le rapport établi par {collectivite} sur votre bien "
            f"({bien.get_type_bien_display().lower()} : {bien.designation}), à la suite de « {bien.crise.name} ».\n\n"
            "Il reprend ce qui a été constaté et les photos : vous pouvez le joindre à votre déclaration de sinistre. "
            "Il ne vaut pas expertise.\n",
            None, [adresse], "rapport-bien-sinistre.pdf", pdf, "application/pdf")
        bien.rapport_envoye_le = timezone.now()
        bien.save(update_fields=["rapport_envoye_le"])
        return Response({**self.get_serializer(bien).data, "envoye_a": cloture_crise.masquer(adresse)})


class DocumentViewSet(DepotUniqueMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):

    queryset = Document.objects.all()
    serializer_class = DocumentSerializer
    filterset_fields = ['dossier', 'habitation', 'demande', 'offre', 'bien', 'pret', 'moment_pret']

    def get_queryset(self):

        user = self.request.user
        environment = get_active_environment(self.request)

        if not user.is_authenticated:
            return Document.objects.none()

        if get_effective_role(self.request) == UserRole.ADMINISTRATOR:
            return Document.objects.filter(environment=environment)

        habitations_rattachees = RattachementHabitation.objects.filter(
            utilisateur=user, statut=StatutRattachementHabitation.ACCEPTE,
        ).values_list('habitation_id', flat=True)

        # Les photos d'un prêt de matériel se voient dans l'institution qui tient le prêt.
        mes_prets = Q(pk__in=[])
        if get_effective_role(self.request) in INSTITUTIONAL_TYPES:
            mes_prets = Q(pret__institution_id__in=institutions_visibles(self.request) or [])
            # Demandes, offres, biens et habitations de ma zone (22/12/2026) : une autorité locale
            # voyait jusque-là tous les documents de la plateforme.
            mes_prets |= _q_documents_de_ma_zone(self.request, environment)

        return Document.objects.filter(
            Q(auteur=user)
            | _q_contenu_des_dossiers(self.request, dossier_vise=_dossier_de_l_objet(self))
            | Q(habitation_id__in=habitations_rattachees)
            | mes_prets,
            environment=environment,
        ).distinct()

    def perform_create(self, serializer):

        user = self.request.user
        dossier = serializer.validated_data.get('dossier')
        if dossier and not _peut_contribuer_au_dossier(self.request, dossier):
            raise PermissionDenied("Vous n'êtes pas participant de ce dossier.")

        habitation = serializer.validated_data.get('habitation')
        if habitation:
            from .habitations import institution_accede_commune
            accede = institution_accede_commune(self.request, habitation.commune_code) or (
                RattachementHabitation.objects.filter(
                    habitation=habitation, utilisateur=user, statut=StatutRattachementHabitation.ACCEPTE,
                ).exists()
            )
            if not accede:
                raise PermissionDenied("Vous n'avez pas accès à cette habitation.")

        bien = serializer.validated_data.get('bien')
        if bien and not _voit_le_bien(self.request, bien):
            raise PermissionDenied("Vous n'avez pas accès à ce bien sinistré.")

        # Une demande ou une offre ne reçoit de pièce que de son auteur, d'une équipe qui s'en
        # occupe ou d'une structure qui la suit (22/12/2026 : tout compte glissait une « photo »
        # dans la fiche d'autrui, lue ensuite par la mairie).
        for champ, modele in (('demande', Request), ('offre', Offer)):
            objet = serializer.validated_data.get(champ)
            if objet is not None and not _peut_joindre_un_document(self.request, objet, modele):
                raise PermissionDenied(f"Vous ne pouvez pas joindre de document à cette {champ}.")

        pret = serializer.validated_data.get('pret')
        if pret:
            visibles = institutions_visibles(self.request)
            if get_effective_role(self.request) not in INSTITUTIONAL_TYPES or (visibles is not None and pret.institution_id not in visibles):
                raise PermissionDenied("Vous n'avez pas accès à ce prêt.")
            if serializer.validated_data.get('moment_pret') not in ("DEPART", "RETOUR"):
                raise ValidationError({"moment_pret": "Indiquez si la photo montre l'état au départ (DEPART) ou au retour (RETOUR)."})

        document = serializer.save(auteur=user, environment=get_active_environment(self.request))

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Document",
            objet_id=document.id,
            crise=(
                document.dossier.crise
                if document.dossier
                else None
            ),
            commentaire="Création document"
        )

        try:

            with open(document.fichier.path, "rb") as f:

                sha256 = hashlib.sha256(
                    f.read()
                ).hexdigest()

            document.sha256 = sha256

            document.metadata_publiques, document.metadata_privees = (
                extract_exif_metadata(
                    document.fichier.path
                )
            )

            document.save()

        except Exception as e:
            print("DOCUMENT ERROR:", e)

        if document.dossier:

            DossierHistorique.objects.create(
                dossier=document.dossier,
                auteur=document.auteur,
                evenement="Document ajouté",
                commentaire=document.commentaire or "",
                environment=document.environment,
            )

        if document.dossier:

            participants = (
                document.dossier
                .participants
                .all()
            )

            for participant in participants:

                if (
                    participant.utilisateur_id ==
                    document.auteur_id
                ):
                    continue

                Notification.objects.create(
                    utilisateur=participant.utilisateur,
                    dossier=document.dossier,
                    titre="Nouvelle photo",
                    message=f"Dossier {document.dossier.numero}"
                            + (f" : {document.commentaire}" if document.commentaire else ""),
                    environment=document.environment,
                )

    def check_document_access(
        self,
        request,
        document
    ):

        user = request.user

        if not user.is_authenticated:
            return False
        # Les mêmes règles que la liste, en un seul endroit (22/12/2026).
        return self.get_queryset().filter(pk=document.pk).exists()

    def perform_update(self, serializer):
        _exiger_auteur(self.request, serializer.instance.auteur_id)
        instance = serializer.instance
        # Le rattachement est contrôlé à la création : il ne se déplace pas ensuite.
        serializer.save(**{c: getattr(instance, c) for c in
                           ('dossier', 'habitation', 'demande', 'offre', 'bien', 'pret')})

    def perform_destroy(self, instance):
        _exiger_auteur(self.request, instance.auteur_id)
        instance.delete()

    @action(
        detail=True,
        methods=["get"]
    )
    def download(self, request, pk=None):

        document = drf_get_object_or_404(
            Document, pk=pk, environment=get_active_environment(request))

        if not self.check_document_access(
            request,
            document
        ):

            audit_log(
                request=request,
                action_code="TELECHARGEMENT",
                objet_type="Document",
                objet_id=document.id,
                commentaire="Accès refusé",
                succes=False
            )

            return Response(
                status=403
            )

        audit_log(
            request=request,
            action_code="TELECHARGEMENT",
            objet_type="Document",
            objet_id=document.id,
            crise=(
                document.dossier.crise
                if document.dossier
                else None
            ),
            commentaire=(
                f"Téléchargement document "
                f"{document.id}"
            )
        )

        return FileResponse(
            open(
                document.fichier.path,
                "rb"
            ),
            as_attachment=True
        )

    @action(
        detail=True,
        methods=["get"]
    )
    def preview(self, request, pk=None):

        document = drf_get_object_or_404(
            Document, pk=pk, environment=get_active_environment(request))

        if not self.check_document_access(
            request,
            document
        ):
            return Response(
                status=403
            )

        return FileResponse(
            open(document.fichier.path, "rb")
        )

class DossierCommentaireViewSet(DepotUniqueMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):

    queryset = DossierCommentaire.objects.all()
    serializer_class = DossierCommentaireSerializer
    # Sans ce filtre, lire le fil d'UN dossier rapatriait les commentaires de tous.
    filterset_fields = ['dossier']

    def get_queryset(self):
        user = self.request.user
        environment = get_active_environment(self.request)
        if not user.is_authenticated:
            return DossierCommentaire.objects.none()
        return DossierCommentaire.objects.filter(
            _q_contenu_des_dossiers(self.request, dossier_vise=_dossier_de_l_objet(self)), environment=environment
        ).distinct()

    def perform_update(self, serializer):
        _exiger_auteur(self.request, serializer.instance.auteur_id)
        serializer.save(dossier=serializer.instance.dossier)

    def perform_destroy(self, instance):
        _exiger_auteur(self.request, instance.auteur_id)
        instance.delete()

    def perform_create(self, serializer):

        user = self.request.user
        dossier = serializer.validated_data.get('dossier')
        if dossier and not _peut_contribuer_au_dossier(self.request, dossier):
            raise PermissionDenied("Vous n'êtes pas participant de ce dossier.")

        commentaire = serializer.save(auteur=user, environment=get_active_environment(self.request))

        DossierHistorique.objects.create(
            dossier=commentaire.dossier,
            auteur=commentaire.auteur,
            evenement="Commentaire ajouté",
            commentaire=commentaire.commentaire,
            environment=commentaire.environment,
        )

        from .suivi_elevage import message_au_dossier
        message_au_dossier(commentaire)

        participants = (
            commentaire.dossier
            .participants
            .all()
        )

        for participant in participants:

            if (
                participant.utilisateur_id ==
                commentaire.auteur_id
            ):
                continue

            Notification.objects.create(
                utilisateur=participant.utilisateur,
                dossier=commentaire.dossier,
                titre="Nouveau commentaire",
                message=commentaire.commentaire[:250],
                environment=commentaire.environment,
            )


class DossierHistoriqueViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """La chronologie d'un dossier, écrite par le serveur seul. Tout compte connecté la lisait, la
    réécrivait et l'effaçait, pour tous les dossiers, jusqu'au 22/12/2026."""
    queryset = DossierHistorique.objects.all()
    serializer_class = DossierHistoriqueSerializer
    filterset_fields = ['dossier', 'dossier__equipe']

    def get_queryset(self):
        return super().get_queryset().filter(_q_contenu_des_dossiers(self.request)).distinct()



class TypeBienViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/types-bien/ -- le catalogue des types de bien évalués (logement, véhicule,
    route…), extensible depuis le terrain (core/evaluation_terrain.type_de_bien)."""
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = None

    def get_queryset(self):
        from .models import TypeBien
        return TypeBien.objects.filter(actif=True)

    def get_serializer_class(self):
        from rest_framework import serializers as drf

        from .models import TypeBien

        class TypeBienSerializer(drf.ModelSerializer):
            class Meta:
                model = TypeBien
                fields = ["id", "nom", "a_une_adresse", "ordre"]
        return TypeBienSerializer


class RapprochementBienViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """GET /api/rapprochements-biens/?crise=[&statut=PROPOSE] -- les biens qui sont peut-être le
    même, pour les communes que l'appelant gère ; `confirmer` (« même bien ») et `refuser`
    (« biens différents »). Rien n'est jamais fusionné d'office (décision du 20/11/2026)."""
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = None

    def get_queryset(self):
        from .habitations import institution_accede_commune
        from .models import RapprochementBien

        qs = RapprochementBien.objects.select_related('bien', 'autre', 'bien__type_bien', 'autre__type_bien')
        qs = qs.filter(environment=get_active_environment(self.request))
        if self.request.query_params.get('crise'):
            qs = qs.filter(crise_id=self.request.query_params['crise'])
        qs = qs.filter(statut=self.request.query_params.get('statut') or 'PROPOSE')
        visibles = [r.id for r in qs if institution_accede_commune(self.request, r.bien.commune_code, crise=r.crise)]
        return qs.filter(id__in=visibles)

    def get_serializer_class(self):
        from rest_framework import serializers as drf

        from .models import RapprochementBien

        class FicheCourte(drf.ModelSerializer):
            latitude = drf.SerializerMethodField()
            longitude = drf.SerializerMethodField()
            type_bien_nom = drf.CharField(source="type_bien.nom", read_only=True, default=None)
            photos = drf.SerializerMethodField()

            class Meta:
                model = Habitation
                fields = ["id", "adresse", "statut_evaluation", "nature_degats", "type_bien_nom", "latitude", "longitude",
                          "date_derniere_evaluation", "photos"]

            def get_latitude(self, obj):
                return obj.location.y if obj.location else None

            def get_longitude(self, obj):
                return obj.location.x if obj.location else None

            def get_photos(self, obj):
                return Document.objects.filter(habitation=obj).count()

        class RapprochementSerializer(drf.ModelSerializer):
            bien = FicheCourte(read_only=True)
            autre = FicheCourte(read_only=True)

            class Meta:
                model = RapprochementBien
                fields = ["id", "statut", "distance_m", "manuel", "propose_le", "decide_le", "bien", "autre"]
        return RapprochementSerializer

    def _trancher(self, request, fonction):
        rapprochement = self.get_object()
        try:
            fonction(rapprochement, request.user)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type="RapprochementBien", objet_id=rapprochement.id,
                  crise=rapprochement.crise, commentaire=f"Rapprochement de biens : {rapprochement.get_statut_display()}")
        return Response(self.get_serializer(rapprochement).data)

    @action(detail=True, methods=['post'])
    def confirmer(self, request, pk=None):
        from . import evaluation_terrain as terrain
        return self._trancher(request, terrain.confirmer)

    @action(detail=True, methods=['post'])
    def refuser(self, request, pk=None):
        from . import evaluation_terrain as terrain
        return self._trancher(request, terrain.refuser)
