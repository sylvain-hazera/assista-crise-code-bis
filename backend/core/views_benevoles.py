# Bénévoles : qualifications, campagnes de disponibilité, adhésion aux associations.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.http import FileResponse
from rest_framework.decorators import action
from rest_framework import viewsets, status, generics, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from django.db.models import Q
from django.utils import timezone
import datetime
import uuid
from .audit import audit_log
from .une_seule_fois import une_seule_fois
from .perimetre_admin import (
    admin_sans_filtre,
    est_administrateur as _est_administrateur_plateforme,
    institutions_visibles,
)
from .permissions import (
    IsAdministrateurReelOuLecture,
    IsInstitutionalActor,
    IsInstitutionalActorOrBureau,
    DenyInDemo,
    get_active_environment,
    nom_affichable,
)
from .views_socle import (
    logger,
    TagLikeViewSetMixin,
    EnvironmentScopedViewSetMixin,
    _resolve_institution_or_400,
    _institutions_gouvernees,
)
from .models import (
    AffectationRotation,
    CampagneDisponibilite,
    CibleCampagne,
    EtatCible,
    RotationCampagne,
    StatutAffectationRotation,
    StatutCampagne,
    VisibiliteOffre,
    ContactInstitution,
    Offer,
    DisponibiliteOffre,
    Team,
    FicheBenevole,
    StatutQualification,
    CandidatureAssociation,
    InvitationAssociation,
    Qualification,
    QualificationMembre,
)
from .branding import send_branded_mail_env_aware
from .serializers import (
    AffectationRotationSerializer,
    CampagneDisponibiliteSerializer,
    CibleCampagneSerializer,
    RotationCampagneSerializer,
    FicheBenevoleSerializer,
    MesDisponibilitesSerializer,
    CandidatureAssociationSerializer,
    InvitationAssociationSerializer,
    QualificationMembreSerializer,
    QualificationSerializer,
)
from .grille_disponibilites import CRENEAUX_ORDONNES


class QualificationViewSet(TagLikeViewSetMixin, viewsets.ModelViewSet):
    """Catalogue partagé des titres : PSE1, radio, permis, CACES…

    `TagLikeViewSetMixin` comme Competence : n'importe quelle institution en ajoute un,
    réutilisable par les autres, et une entrée créée sous une casse différente est réutilisée
    au lieu de fragmenter le vocabulaire. Pas de suppression dans l'usage courant — une entrée
    retirée se masque (`actif=False`), un titre déjà attribué doit rester lisible (PROTECT sur
    QualificationMembre.qualification le garantit de toute façon)."""

    queryset = Qualification.objects.all()
    serializer_class = QualificationSerializer
    permission_classes = [IsInstitutionalActor]

    def get_permissions(self):
        """Lecture ouverte à tout compte connecté, écriture réservée aux institutionnels.

        Corrigé le 11/11/2026 : un bénévole d'association est `UTIL_SIMPLE`, donc
        `IsInstitutionalActor` lui refusait ce catalogue — et sans lui sa page de dépôt de
        justificatifs n'avait **aucun titre à proposer**, ce qui la rendait inutilisable pour
        exactement les gens à qui elle est destinée.

        Ce n'est pas une donnée personnelle : « PSE1 », « permis C », « CACES » sont un
        vocabulaire partagé, le même pour tout le monde. Ce qui est personnel, c'est de
        DÉTENIR un titre, et cela vit dans `QualificationMembre`, qui garde son propre
        cloisonnement.
        """
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated()]
        # Classer un titre (sa catégorie de conservation) et dire ce qu'il vaut aussi (un PSE2
        # vaut un PSE1), depuis la page Membres : aussi le bureau d'une association
        # (16/12/2026). Créer ou supprimer un titre du catalogue, non.
        # Le catalogue est commun aux deux zones : il ne se modifie pas depuis la formation
        # (un rôle prêté pour un exercice changeait ce qu'un vrai titre vaut, 22/12/2026).
        if self.action == 'partial_update' and set(self.request.data.keys()) <= {'categorie_piece', 'inclut'}:
            return [IsInstitutionalActorOrBureau(), DenyInDemo()]
        if self.action in ('update', 'partial_update', 'destroy'):
            # Renommer, désactiver ou supprimer un titre commun : l'administrateur.
            return [IsAdministrateurReelOuLecture()]
        return [permission() for permission in self.permission_classes] + [DenyInDemo()]


class QualificationMembreViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Titres détenus par les personnes.

    Qui voit quoi, et c'est le cœur de cette classe : chacun ses propres titres, le bureau
    ceux des membres de SON institution, l'administrateur tout. Sans ce cadrage, un titre
    (date d'obtention, organisme) serait lisible par tout compte institutionnel — et une
    qualification dit quelque chose de précis sur le parcours de quelqu'un."""

    queryset = QualificationMembre.objects.select_related(
        "qualification", "utilisateur", "saisie_par", "verifie_par")
    serializer_class = QualificationMembreSerializer
    # `IsAuthenticated` et non `IsInstitutionalActor` depuis le 11/11/2026 : un bénévole est
    # UTIL_SIMPLE (voir importer_benevoles_association), et la garde institutionnelle
    # l'empêchait de déposer SES PROPRES titres — c'est-à-dire de faire la seule chose que
    # cette page lui demande. Ce qui protège n'est pas la permission mais `get_queryset`, qui
    # ne rend jamais toute la table.
    permission_classes = [permissions.IsAuthenticated]
    filterset_fields = ["utilisateur", "qualification", "statut"]

    def get_queryset(self):
        """Chacun ses propres titres ; le bureau et L'ENCADREMENT ceux de leurs membres.

        L'encadrement a été ajouté le 11/11/2026 : la version précédente ne connaissait que le
        bureau, donc un coordinateur départemental ne voyait aucune pièce de ses propres
        bénévoles — et c'est lui qu'on prévient quand une pièce est déposée."""
        qs = super().get_queryset()
        user = self.request.user
        if admin_sans_filtre(self.request, self):
            return qs
        if _est_administrateur_plateforme(self.request):
            # Administrateur regardant une institution : les qualifications de ses membres.
            return qs.filter(
                utilisateur__institutions__institution_id__in=institutions_visibles(self.request),
                utilisateur__institutions__actif=True,
            ).distinct()

        from .visibilite_membres import _equipes_descendantes

        institutions_bureau = ContactInstitution.objects.filter(
            utilisateur=user, membre_bureau=True, actif=True,
        ).values_list("institution_id", flat=True)
        membres_bureau = ContactInstitution.objects.filter(
            institution_id__in=institutions_bureau, actif=True,
        ).values_list("utilisateur_id", flat=True)

        equipes_encadrees = list(
            Team.objects.filter(membres_encadrement=user).values_list('id', flat=True)
        )
        visible = Q(utilisateur=user) | Q(utilisateur_id__in=membres_bureau)
        if equipes_encadrees:
            visible |= Q(utilisateur__teams__id__in=_equipes_descendantes(equipes_encadrees))
        return qs.filter(visible).distinct()

    def perform_update(self, serializer):
        """Un membre ne peut modifier QUE ses propres titres, et jamais leur statut.

        Sans cette garde, quelqu'un pourrait passer sa propre qualification en VERIFIEE par un
        simple PATCH — ce qui viderait de son sens la vérification par l'encadrement. Le statut
        ne bouge que par `verifier`/`refuser`."""
        objet = self.get_object()
        if objet.utilisateur_id != self.request.user.id:
            from .visibilite_membres import peut_voir_justificatifs

            if not peut_voir_justificatifs(self.request.user, objet.utilisateur):
                raise PermissionDenied("Vous ne pouvez pas modifier ce titre.")

        # Un nouveau dépôt remet le titre à instruire : une pièce remplacée après un refus
        # doit être relue, sinon le refus resterait affiché sur un justificatif corrigé.
        ancien_fichier = objet.justificatif.name if objet.justificatif else None
        maj = serializer.save()
        nouveau_fichier = maj.justificatif.name if maj.justificatif else None
        if nouveau_fichier and nouveau_fichier != ancien_fichier:
            self._enregistrer_depot(maj)

    def perform_create(self, serializer):
        # Qui a saisi : une qualification affirmée par le bureau n'a pas le même poids qu'une
        # ligne déclarée par l'intéressé, et il faut pouvoir le distinguer sans fouiller les
        # journaux.
        # Le titulaire par défaut est l'appelant : un membre qui dépose son PSC1 n'a pas à
        # désigner son propre compte, et surtout ne doit pas pouvoir en désigner un autre.
        # Seuls le bureau et l'encadrement peuvent saisir POUR quelqu'un, et seulement pour
        # quelqu'un dont ils ont la charge.
        titulaire = serializer.validated_data.get('utilisateur') or self.request.user
        if titulaire.pk != self.request.user.pk:
            from .visibilite_membres import peut_voir_justificatifs

            if not peut_voir_justificatifs(self.request.user, titulaire):
                raise PermissionDenied(
                    "Vous ne pouvez enregistrer un titre que pour vous-même ou pour un membre "
                    "dont vous avez la charge."
                )

        objet = serializer.save(
            utilisateur=titulaire,
            saisie_par=self.request.user,
            environment=get_active_environment(self.request),
        )
        audit_log(
            request=self.request, action_code="CREATION",
            objet_type="QualificationMembre", objet_id=objet.id,
            commentaire=f"Qualification {objet.qualification} enregistree pour "
                        f"{objet.utilisateur}",
        )
        if objet.justificatif:
            self._enregistrer_depot(objet)

    def _enregistrer_depot(self, objet):
        """Horodate le dépôt, remet le titre à instruire, et prévient l'encadrement.

        Remettre à DECLAREE est délibéré : une pièce déposée après un refus doit être relue,
        sinon le refus resterait affiché sur un justificatif corrigé — et le membre croirait
        avoir fait le nécessaire sans que personne ne le relise."""
        from .visibilite_membres import encadrants_a_prevenir

        objet.justificatif_depose_le = timezone.now()
        objet.statut = StatutQualification.DECLAREE
        objet.verifie_par = None
        objet.verifie_le = None
        objet.motif_refus = ""
        objet.save(update_fields=['justificatif_depose_le', 'statut', 'verifie_par',
                                  'verifie_le', 'motif_refus'])

        destinataires = [u.email for u in encadrants_a_prevenir(objet.utilisateur) if u.email]
        if not destinataires:
            return

        nom = nom_affichable(objet.utilisateur, self.request) or objet.utilisateur.email
        institution = (
            ContactInstitution.objects.filter(utilisateur=objet.utilisateur, actif=True)
            .select_related('institution').first()
        )
        send_branded_mail_env_aware(
            self.request, institution.institution if institution else None,
            subject=f"Justificatif à vérifier — {objet.qualification}",
            message=(
                f"Bonjour,\n\n"
                f"{nom} vient de déposer un justificatif pour « {objet.qualification} ».\n\n"
                "Il est à consulter et à valider depuis la page « Membres de mon association ».\n\n"
                "{signature}"
            ),
            recipient_list=destinataires,
            fail_silently=True,
        )

    def _qualification_ou_403(self, pk):
        """Le titre, si l'appelant a le droit d'en voir la pièce — sinon None.

        Volontairement `peut_voir_justificatifs` et non `get_queryset` : la règle des PIÈCES
        est plus étroite que celle des titres. Un collègue d'une institution sans hiérarchie
        peut voir qu'un titre existe ; voir le diplôme lui-même suppose une responsabilité sur
        la personne."""
        from .visibilite_membres import peut_voir_justificatifs

        objet = QualificationMembre.objects.filter(pk=pk).select_related('utilisateur').first()
        if objet is None:
            return None, Response(status=status.HTTP_404_NOT_FOUND)
        if not peut_voir_justificatifs(self.request.user, objet.utilisateur):
            audit_log(
                request=self.request, action_code="TELECHARGEMENT",
                objet_type="QualificationMembre", objet_id=objet.id,
                commentaire="Acces refuse au justificatif", succes=False,
            )
            return None, Response(status=status.HTTP_403_FORBIDDEN)
        return objet, None

    @action(detail=True, methods=['get'])
    def justificatif(self, request, pk=None):
        """Rend la pièce déchiffrée, après contrôle des droits.

        Jamais une URL /media/ : le fichier est chiffré au repos et son nom est un UUID, mais
        une URL directe contournerait tout contrôle. Chaque téléchargement est journalisé —
        savoir QUI a consulté le diplôme de quelqu'un fait partie de la protection."""
        objet, refus = self._qualification_ou_403(pk)
        if refus is not None:
            return refus
        if not objet.justificatif:
            return Response({"error": "Aucun justificatif déposé."},
                            status=status.HTTP_404_NOT_FOUND)

        audit_log(
            request=request, action_code="TELECHARGEMENT",
            objet_type="QualificationMembre", objet_id=objet.id,
            commentaire=f"Justificatif de « {objet.qualification} » consulté",
        )
        reponse = FileResponse(objet.justificatif.open('rb'))
        # `attachment` et non `inline` : un PDF ouvert dans l'onglet reste dans le cache du
        # navigateur, et ce document n'a pas à y séjourner.
        nom = objet.justificatif_nom or "justificatif"
        reponse['Content-Disposition'] = f'attachment; filename="{nom}"'
        return reponse

    @action(detail=True, methods=['post'])
    def requalifier(self, request, pk=None):
        """Corrige le TITRE sous lequel une pièce a été déposée.

        Demande de Sylvain du 13/11/2026 : « si le bénévole se plante et met permis dans
        diplôme, le management doit pouvoir modifier cela ».

        Ce n'est pas un détail d'affichage, c'est **ce qui décide du sort du fichier** : un
        permis rangé sous « Diplôme » serait conservé cinq ans au lieu d'être détruit à la
        validation. Corriger avant de valider est donc la seule façon d'appliquer la bonne
        règle, et l'écran doit le proposer là où la décision se prend.

        Le statut retombe à DECLAREE : on se prononce sur le titre corrigé, pas sur celui
        qu'on vient de remplacer. Et la pièce déjà vérifiée n'est plus requalifiable — son
        fichier peut avoir été détruit, et la déplacer sous un régime conservateur ferait
        croire à une pièce qu'on n'a plus."""
        objet, refus = self._qualification_ou_403(pk)
        if refus is not None:
            return refus
        if objet.utilisateur_id == request.user.id:
            return Response({"error": "Vous ne pouvez pas instruire votre propre titre."},
                            status=status.HTTP_403_FORBIDDEN)
        if objet.statut == StatutQualification.VERIFIEE:
            return Response(
                {"error": "Ce titre est déjà vérifié. Refusez-le d'abord si la pièce ne "
                          "correspond pas : sa requalification changerait la règle de "
                          "conservation d'un document peut-être déjà détruit."},
                status=status.HTTP_409_CONFLICT,
            )

        cible = Qualification.objects.filter(pk=request.data.get('qualification')).first()
        if cible is None:
            return Response({"error": "Titre inconnu."}, status=status.HTTP_400_BAD_REQUEST)
        if cible.id == objet.qualification_id:
            return Response(self.get_serializer(objet).data)

        # La contrainte d'unicité (utilisateur, qualification, environment) interdit deux
        # lignes du même titre : on le dit plutôt que de rendre une erreur de base de données.
        if QualificationMembre.objects.filter(
                utilisateur=objet.utilisateur, qualification=cible,
                environment=objet.environment).exclude(pk=objet.pk).exists():
            return Response(
                {"error": f"Cette personne a déjà une ligne « {cible.nom} ». Complétez-la "
                          f"plutôt que d'en créer une seconde, puis supprimez celle-ci."},
                status=status.HTTP_409_CONFLICT,
            )

        ancien = objet.qualification
        objet.qualification = cible
        objet.statut = StatutQualification.DECLAREE
        objet.verifie_par = None
        objet.verifie_le = None
        objet.motif_refus = ""
        objet.save(update_fields=['qualification', 'statut', 'verifie_par', 'verifie_le',
                                  'motif_refus'])
        audit_log(
            request=request, action_code="MODIFICATION",
            objet_type="QualificationMembre", objet_id=objet.id,
            commentaire=f"Pièce requalifiée : « {ancien} » → « {cible} ».",
        )
        return Response(self.get_serializer(objet).data)

    @action(detail=True, methods=['post'])
    def verifier(self, request, pk=None):
        """Marque le titre comme vérifié. Réservé à ceux qui peuvent voir la pièce.

        On ne vérifie pas sans avoir pu regarder : c'est pourquoi le droit de valider est le
        même que le droit de consulter, et non un droit à part."""
        objet, refus = self._qualification_ou_403(pk)
        if refus is not None:
            return refus
        if objet.utilisateur_id == request.user.id:
            return Response(
                {"error": "Vous ne pouvez pas vérifier votre propre titre."},
                status=status.HTTP_403_FORBIDDEN,
            )

        objet.statut = StatutQualification.VERIFIEE
        objet.verifie_par = request.user
        objet.verifie_le = timezone.now()
        objet.motif_refus = ""
        objet.save(update_fields=['statut', 'verifie_par', 'verifie_le', 'motif_refus'])

        audit_log(
            request=request, action_code="MODIFICATION",
            objet_type="QualificationMembre", objet_id=objet.id,
            commentaire=f"Titre « {objet.qualification} » vérifié",
        )
        from .pieces_conformite import appliquer_apres_decision

        # LA DESTRUCTION SUIT IMMÉDIATEMENT LA VALIDATION, dans la même requête, pour les
        # pièces qui se vérifient sans se conserver (permis, pièce d'identité) : la différer à
        # une tâche de nuit laisserait une fenêtre pendant laquelle la politique annoncée à
        # l'écran serait fausse. Voir core/pieces_conformite.py.
        appliquer_apres_decision(objet, request=request)
        return Response(self.get_serializer(objet).data)

    @action(detail=True, methods=['post'])
    def refuser(self, request, pk=None):
        """Refuse le titre, avec un motif OBLIGATOIRE.

        Sans motif, le membre voit « refusé » sans savoir quoi corriger, et redéposera la même
        pièce. Le motif est la seule chose qui rende le refus actionnable."""
        objet, refus = self._qualification_ou_403(pk)
        if refus is not None:
            return refus
        if objet.utilisateur_id == request.user.id:
            return Response({"error": "Vous ne pouvez pas instruire votre propre titre."},
                            status=status.HTTP_403_FORBIDDEN)

        motif = (request.data.get('motif') or '').strip()
        if not motif:
            return Response(
                {"error": "Un motif est requis : sans lui, le membre ne saura pas quoi "
                          "corriger et redéposera la même pièce."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        objet.statut = StatutQualification.REFUSEE
        objet.verifie_par = request.user
        objet.verifie_le = timezone.now()
        objet.motif_refus = motif
        objet.save(update_fields=['statut', 'verifie_par', 'verifie_le', 'motif_refus'])

        audit_log(
            request=request, action_code="MODIFICATION",
            objet_type="QualificationMembre", objet_id=objet.id,
            commentaire=f"Titre « {objet.qualification} » refusé : {motif}",
        )
        from .pieces_conformite import appliquer_apres_decision

        # Même règle qu'à la validation : une copie de permis refusée n'a plus rien à prouver,
        # et le membre va en redéposer une autre.
        appliquer_apres_decision(objet, request=request)
        # Le membre est prévenu : un refus qu'il découvrirait par hasard en rouvrant sa page
        # ne serait pas corrigé.
        institution = (
            ContactInstitution.objects.filter(utilisateur=objet.utilisateur, actif=True)
            .select_related('institution').first()
        )
        send_branded_mail_env_aware(
            request, institution.institution if institution else None,
            subject=f"Justificatif à corriger — {objet.qualification}",
            message=(
                "Bonjour,\n\n"
                f"Le justificatif déposé pour « {objet.qualification} » n'a pas pu être "
                f"validé.\n\nMotif : {motif}\n\n"
                "Vous pouvez en déposer un nouveau depuis votre fiche.\n\n"
                "{signature}"
            ),
            recipient_list=[objet.utilisateur.email],
            fail_silently=True,
        )
        return Response(self.get_serializer(objet).data)

    @action(detail=False, methods=['get'], url_path='a-verifier')
    def a_verifier(self, request):
        """Combien de pièces attendent une vérification, et pour qui.

        Sert la pastille de notification de la page « Membres de mon association » : sans un
        compteur, l'encadrement devrait déplier l'arborescence entière pour découvrir qu'une
        pièce attend."""
        en_attente = self.get_queryset().filter(
            statut=StatutQualification.DECLAREE,
        ).exclude(justificatif='').exclude(justificatif=None).exclude(
            utilisateur=request.user,
        ).select_related('utilisateur', 'qualification')

        par_membre = {}
        for titre in en_attente:
            par_membre.setdefault(str(titre.utilisateur_id), []).append(str(titre.qualification))
        return Response({
            "total": sum(len(v) for v in par_membre.values()),
            "par_membre": par_membre,
        })


class CampagneDisponibiliteViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Campagnes de disponibilité d'une association.

    Le cycle est volontairement en trois temps, et pas en un bouton : **composer** (brouillon),
    **vérifier la cible** (`apercu`, qui donne le nombre avant d'écrire à qui que ce soit), puis
    **envoyer**. Écrire à quatre cents personnes au nom d'une association ne doit pas pouvoir se
    faire d'un clic depuis un formulaire qu'on vient de remplir.

    Qui peut lancer : le bureau pour toute l'association, l'encadrement pour SA branche (voir
    `campagnes_disponibilite.peut_lancer_campagne`).
    """

    queryset = CampagneDisponibilite.objects.select_related(
        "institution", "crise", "equipe", "cree_par",
    ).prefetch_related("cibles", "competences", "qualifications")
    serializer_class = CampagneDisponibiliteSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        """Les campagnes que l'appelant peut MENER, et elles seules.

        Pas `IsInstitutionalActor` : un encadrant d'association est `UTIL_SIMPLE` ou `SECOURS`
        selon qu'on l'a déjà promu, et le filtrer sur le type de compte fermerait la page à
        ceux-là même qui lancent les campagnes.

        Jusqu'au 14/11/2026 le critère était « membre actif de l'institution » : n'importe quel
        adhérent lisait donc le texte des campagnes et la liste nominative des réponses. Le
        périmètre de lecture est désormais celui de l'écriture (voir
        `campagnes_disponibilite.perimetre_de_pilotage`).

        `?institution=` restreint à une institution. L'écran le passe toujours ; pour
        l'administrateur c'est ce qui rend son choix d'institution effectif côté serveur."""
        from .campagnes_disponibilite import perimetre_de_pilotage

        qs = super().get_queryset()
        demandee = self.request.query_params.get("institution")
        if demandee:
            try:
                qs = qs.filter(institution_id=uuid.UUID(str(demandee)))
            except (TypeError, ValueError):
                return qs.none()
        if admin_sans_filtre(self.request, self):
            return qs
        if _est_administrateur_plateforme(self.request):
            visibles = institutions_visibles(self.request)
            return qs.filter(Q(institution_id__in=visibles) | Q(equipe__institution_id__in=visibles))
        institutions, equipes = perimetre_de_pilotage(self.request.user)
        return qs.filter(Q(institution_id__in=institutions) | Q(equipe_id__in=equipes))

    @action(detail=False, methods=["get"])
    def institutions(self, request):
        """Où l'appelant peut se placer pour mener une campagne (`?q=` pour l'administrateur)."""
        from .campagnes_disponibilite import institutions_proposees

        return Response(institutions_proposees(
            request.user, recherche=request.query_params.get("q", ""), request=request))

    def _verifier_le_droit(self, institution, equipe):
        from .campagnes_disponibilite import peut_lancer_campagne

        if not peut_lancer_campagne(self.request.user, institution, equipe):
            raise PermissionDenied(
                "Lancer une campagne demande d'être responsable de l'institution (bureau "
                "d'une association, agent ou élu d'une collectivité), ou d'encadrer l'équipe "
                "visée."
            )

    def perform_create(self, serializer):
        institution = serializer.validated_data["institution"]
        self._verifier_le_droit(institution, serializer.validated_data.get("equipe"))
        campagne = serializer.save(
            cree_par=self.request.user,
            environment=get_active_environment(self.request),
        )
        audit_log(
            request=self.request, action_code="CREATION",
            objet_type="CampagneDisponibilite", objet_id=campagne.id,
            commentaire=f"Campagne « {campagne.intitule} » créée "
                        f"({campagne.periode_debut} → {campagne.periode_fin})",
        )

    def perform_update(self, serializer):
        campagne = self.get_object()
        self._verifier_le_droit(campagne.institution, campagne.equipe)
        if campagne.statut != StatutCampagne.BROUILLON:
            # Les critères et la période d'une campagne envoyée ne se modifient pas : les gens
            # ont reçu un message qui annonce une période précise, et changer la période
            # ferait répondre à une question que personne n'a posée.
            raise ValidationError(
                "Une campagne déjà envoyée ne se modifie plus. Clôturez-la et créez-en une "
                "autre."
            )
        serializer.save()

    @action(detail=True, methods=["post"])
    def apercu(self, request, pk=None):
        """Combien de bénévoles les critères retiennent, et un échantillon de noms.

        **Avant tout envoi, et c'est le point** : « 87 bénévoles retenus » est la seule chose
        qui permet de s'apercevoir qu'un critère ne filtre pas ce qu'on croyait. Un ciblage
        qu'on découvre à l'arrivée du premier mail est un ciblage qu'on ne peut plus corriger.
        """
        from .campagnes_disponibilite import constituer_les_cibles
        from .ciblage_benevoles import CritereInapplicable

        campagne = self.get_object()
        self._verifier_le_droit(campagne.institution, campagne.equipe)
        try:
            bilan = constituer_les_cibles(campagne)
        except CritereInapplicable as erreur:
            # Nommé, jamais silencieux : un critère sans effet ÉLARGIT la cible.
            return Response({"error": str(erreur)}, status=status.HTTP_400_BAD_REQUEST)

        cibles = list(
            CibleCampagne.objects.filter(campagne=campagne).select_related("utilisateur"))
        # Le coût est un critère de CHOIX, pas une note de bas de page : écrire à quatre
        # cents bénévoles ne vaut pas la même chose par email et par SMS, et la décision se
        # prend ici — pas en découvrant la facture (voir core/canaux_campagne.py).
        from .canaux_campagne import apercu_des_canaux

        return Response({
            **bilan,
            "cibles": CibleCampagneSerializer(
                cibles[:50], many=True, context={"request": request}).data,
            "tronque": bilan["total"] > 50,
            "canaux": apercu_des_canaux(campagne, cibles),
        })

    @action(detail=True, methods=["post"])
    @une_seule_fois(60)
    def envoyer(self, request, pk=None):
        """Écrit aux cibles restant à contacter.

        Sert aussi de relance : seules les cibles en `A_CONTACTER` reçoivent, donc rappuyer
        n'écrit pas deux fois aux mêmes. Pour relancer les silencieux, voir `relancer`."""
        from .campagnes_disponibilite import constituer_les_cibles, envoyer_campagne
        from .ciblage_benevoles import CritereInapplicable

        campagne = self.get_object()
        self._verifier_le_droit(campagne.institution, campagne.equipe)
        if campagne.statut == StatutCampagne.CLOTUREE:
            return Response({"error": "Cette campagne est clôturée."},
                            status=status.HTTP_400_BAD_REQUEST)

        try:
            constituer_les_cibles(campagne)
        except CritereInapplicable as erreur:
            return Response({"error": str(erreur)}, status=status.HTTP_400_BAD_REQUEST)

        bilan = envoyer_campagne(campagne, request)
        audit_log(
            request=request, action_code="ENVOI_MASSE",
            objet_type="CampagneDisponibilite", objet_id=campagne.id,
            commentaire=f"Campagne « {campagne.intitule} » : {bilan['envoyes']} message(s) "
                        f"envoyé(s), {bilan['echecs']} échec(s)",
        )
        return Response({
            **bilan,
            "campagne": self.get_serializer(campagne).data,
        })

    @action(detail=True, methods=["post"])
    @une_seule_fois(120)
    def relancer(self, request, pk=None):
        """Remet en « à contacter » ceux qui n'ont rien répondu, puis renvoie.

        Ceux qui ont répondu « aucune disponibilité » ne sont PAS relancés : ils ont répondu.
        Les relancer est le meilleur moyen de ne plus être lu."""
        from .campagnes_disponibilite import envoyer_campagne

        campagne = self.get_object()
        self._verifier_le_droit(campagne.institution, campagne.equipe)
        if campagne.statut == StatutCampagne.CLOTUREE:
            return Response({"error": "Cette campagne est clôturée."}, status=status.HTTP_400_BAD_REQUEST)
        remis = CibleCampagne.objects.filter(
            campagne=campagne, etat=EtatCible.CONTACTE,
        ).update(etat=EtatCible.A_CONTACTER)
        bilan = envoyer_campagne(campagne, request)
        audit_log(
            request=request, action_code="ENVOI_MASSE",
            objet_type="CampagneDisponibilite", objet_id=campagne.id,
            commentaire=f"Relance de « {campagne.intitule} » : {remis} silencieux, "
                        f"{bilan['envoyes']} message(s) envoyé(s)",
        )
        return Response({**bilan, "relances": remis})

    @action(detail=True, methods=["get"])
    def cibles(self, request, pk=None):
        campagne = self.get_object()
        from .notifications_application import suivi_par_personne

        cibles = CibleCampagne.objects.filter(campagne=campagne).select_related("utilisateur")
        return Response(CibleCampagneSerializer(
            cibles, many=True,
            context={"request": request, "suivi_application": suivi_par_personne(campagne)},
        ).data)

    @action(detail=True, methods=["get"])
    def couverture(self, request, pk=None):
        """Combien de personnes déclarées par jour et par créneau.

        Le seul chiffre qui dise si la garde est armée : un taux de réponse de 80 % ne dit rien
        si tous les répondants sont disponibles le même jour."""
        from .campagnes_disponibilite import couverture

        return Response(couverture(self.get_object()))

    @action(detail=True, methods=["post", "get"], url_path="rotations")
    def rotations(self, request, pk=None):
        """GET : les tours de garde. POST : les (re)générer.

        La régénération garde les affectations confirmées — sinon chaque recalcul détruirait
        les décisions de l'encadrement."""
        from .rotations_campagne import generer_rotations

        campagne = self.get_object()
        if request.method == "POST":
            self._verifier_le_droit(campagne.institution, campagne.equipe)
            if not campagne.tours_de_garde:
                # Dit, plutôt que de rendre un bilan vide qu'on prendrait pour « aucun
                # volontaire disponible » : ce sont deux situations opposées.
                return Response(
                    {"error": "Les tours de garde ne sont pas activés sur cette campagne."},
                    status=status.HTTP_400_BAD_REQUEST)
            bilan = generer_rotations(campagne)
            audit_log(
                request=request, action_code="MODIFICATION",
                objet_type="CampagneDisponibilite", objet_id=campagne.id,
                commentaire=f"Rotations générées : {bilan['rotations']} tour(s), "
                            f"{bilan['proposees']} proposition(s), "
                            f"{len(bilan['manques'])} créneau(x) en sous-effectif",
            )
        else:
            bilan = None

        rotations = RotationCampagne.objects.filter(campagne=campagne).prefetch_related(
            "affectations__utilisateur")
        return Response({
            "bilan": bilan,
            "rotations": RotationCampagneSerializer(
                rotations, many=True, context={"request": request}).data,
        })

    @action(detail=True, methods=["post"], url_path="confirmer-affectation")
    def confirmer_affectation(self, request, pk=None):
        """L'encadrement tranche sur une proposition : confirmer ou retirer.

        C'est le geste qui manquait pour que la génération automatique soit acceptable : une
        affectation calculée et présentée comme acquise ferait partir une garde sur un calcul
        que personne n'a relu."""
        campagne = self.get_object()
        self._verifier_le_droit(campagne.institution, campagne.equipe)

        affectation = AffectationRotation.objects.filter(
            pk=request.data.get("affectation"), rotation__campagne=campagne,
        ).first()
        if affectation is None:
            return Response({"error": "Affectation inconnue pour cette campagne."},
                            status=status.HTTP_404_NOT_FOUND)

        decision = (request.data.get("decision") or "").upper()
        if decision not in (StatutAffectationRotation.CONFIRMEE,
                            StatutAffectationRotation.RETIREE):
            return Response({"error": "Décision attendue : CONFIRMEE ou RETIREE."},
                            status=status.HTTP_400_BAD_REQUEST)

        affectation.statut = decision
        affectation.save(update_fields=["statut"])
        audit_log(
            request=request, action_code="MODIFICATION",
            objet_type="AffectationRotation", objet_id=affectation.id,
            commentaire=f"Affectation {decision.lower()} sur la rotation "
                        f"{affectation.rotation.numero} ({affectation.creneau})",
        )
        return Response(AffectationRotationSerializer(
            affectation, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def cloturer(self, request, pk=None):
        campagne = self.get_object()
        self._verifier_le_droit(campagne.institution, campagne.equipe)
        campagne.statut = StatutCampagne.CLOTUREE
        campagne.date_cloture = timezone.now()
        campagne.save(update_fields=["statut", "date_cloture"])
        return Response(self.get_serializer(campagne).data)


class InvitationAssociationViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Liens d'invitation d'une association — réservés à son bureau.

    Le jeton est fabriqué par le serveur et jamais accepté en entrée : un lien choisi par son
    créateur serait devinable, et ce lien est la porte du circuit de recrutement."""

    queryset = InvitationAssociation.objects.select_related("institution", "cree_par")
    serializer_class = InvitationAssociationSerializer
    permission_classes = [IsInstitutionalActorOrBureau]   # le bureau, quel que soit son compte (16/12/2026)

    def get_queryset(self):
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        if _est_administrateur_plateforme(self.request):
            return qs.filter(institution_id__in=institutions_visibles(self.request))
        return qs.filter(institution_id__in=_institutions_gouvernees(self.request.user))

    def perform_create(self, serializer):
        from .recrutement_association import peut_instruire

        institution = _resolve_institution_or_400(self.request)
        if not peut_instruire(self.request.user, institution):
            raise PermissionDenied(
                "Seul un membre du bureau de cette association peut créer un lien "
                "d'invitation."
            )
        invitation = serializer.save(
            institution=institution, cree_par=self.request.user,
            environment=get_active_environment(self.request),
        )
        audit_log(
            request=self.request, action_code="CREATION",
            objet_type="InvitationAssociation", objet_id=invitation.id,
            commentaire=f"Lien d'invitation cree pour {institution.nom}"
                        f"{f' ({invitation.libelle})' if invitation.libelle else ''}",
        )


class CandidatureAssociationViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Candidatures à une association, et leur instruction par le bureau.

    Les étapes ne se franchissent QUE par les actions dédiées ci-dessous, jamais par un PATCH
    sur `etape` (read_only dans le serializer) : ce sont elles qui portent les règles du
    circuit — qui a le droit, dans quel sens il avance, et ce qu'une acceptation déclenche.
    Un PATCH libre contournerait tout cela en silence, et notamment poserait une candidature
    « acceptée » sans rattacher personne."""

    queryset = CandidatureAssociation.objects.select_related(
        "institution", "utilisateur", "pris_en_charge_par", "invitation")
    serializer_class = CandidatureAssociationSerializer
    permission_classes = [permissions.IsAuthenticated]
    filterset_fields = ["institution", "etape"]

    def get_queryset(self):
        """Le bureau voit les candidatures de son association, chacun voit la sienne.

        Un candidat doit pouvoir suivre son dossier : ne rien lui montrer le laisserait sans
        nouvelle après avoir demandé à rejoindre, ce qui est la meilleure façon de le perdre."""
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        if _est_administrateur_plateforme(self.request):
            return qs.filter(institution_id__in=institutions_visibles(self.request))
        return qs.filter(
            Q(utilisateur=self.request.user)
            | Q(institution_id__in=_institutions_gouvernees(self.request.user))
        )

    def perform_create(self, serializer):
        """Demander à rejoindre une association, sans lien d'invitation (candidature
        spontanée). N'accorde rien : pose un dossier que le bureau instruira."""
        from .recrutement_association import demander_a_rejoindre

        institution = serializer.validated_data.get("institution")
        if institution is None or not institution.actif:
            raise ValidationError({"institution": "Association inconnue ou hors service."})
        candidature, creee = demander_a_rejoindre(
            institution, self.request.user,
            message=serializer.validated_data.get("message_candidat"),
        )
        serializer.instance = candidature
        if creee:
            audit_log(
                request=self.request, action_code="CREATION",
                objet_type="CandidatureAssociation", objet_id=candidature.id,
                commentaire=f"Demande de rattachement a {institution.nom}",
            )
            from .recrutement_association import prevenir_bureau
            prevenir_bureau(candidature, request=self.request)

    def _instruire(self, pk, geste, **extra):
        """Enveloppe commune aux quatre actions : traduit les refus du domaine en réponses HTTP.

        `PermissionError` et `ValueError` sont levées par recrutement_association plutôt que
        rendues en booléen, pour qu'un appel invalide ne passe pas inaperçu — ici on les
        retraduit en 403 et 400, avec le message du domaine, qui est écrit pour être lu par
        l'agent et pas par un développeur."""
        candidature = self.get_object()
        try:
            geste(candidature, self.request.user, request=self.request, **extra)
        except PermissionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(candidature).data)

    @action(detail=True, methods=["post"], url_path="prendre-en-charge")
    def prendre_en_charge(self, request, pk=None):
        from .recrutement_association import prendre_en_charge

        return self._instruire(pk, prendre_en_charge)

    @action(detail=True, methods=["post"], url_path="verifier")
    def verifier(self, request, pk=None):
        from .recrutement_association import marquer_verifiee

        return self._instruire(pk, marquer_verifiee)

    @action(detail=True, methods=["post"], url_path="accepter")
    def accepter(self, request, pk=None):
        from .recrutement_association import accepter

        return self._instruire(pk, accepter)

    @action(detail=True, methods=["post"], url_path="refuser")
    def refuser(self, request, pk=None):
        from .recrutement_association import refuser

        return self._instruire(pk, refuser, motif=request.data.get("motif"))

    @action(detail=False, methods=["post"], url_path="rejoindre")
    def rejoindre(self, request):
        """Déposer une candidature depuis un lien d'invitation.

        Le jeton ne dit rien de lui-même : il désigne l'association, et la réponse est la même
        qu'une demande spontanée — une candidature à instruire. Message volontairement unique
        en cas d'échec : distinguer « jeton inconnu » de « jeton expiré » aiderait à en
        deviner."""
        from .recrutement_association import candidature_depuis_invitation

        candidature, creee = candidature_depuis_invitation(
            (request.data.get("jeton") or "").strip(), request.user,
            message=request.data.get("message"),
        )
        if candidature is None:
            return Response(
                {"error": "Ce lien d'invitation n'est pas (ou plus) valide. Demandez-en un "
                          "nouveau à l'association."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if creee:
            audit_log(
                request=request, action_code="CREATION",
                objet_type="CandidatureAssociation", objet_id=candidature.id,
                commentaire=f"Demande de rattachement a {candidature.institution.nom} "
                            f"via lien d'invitation",
            )
            from .recrutement_association import prevenir_bureau
            prevenir_bureau(candidature, request=request)
        return Response(self.get_serializer(candidature).data,
                        status=status.HTTP_201_CREATED if creee else status.HTTP_200_OK)


class MaFicheBenevoleView(generics.GenericAPIView):
    """La fiche du compte connecté : la lire, la compléter, et choisir un mot de passe.

    Point 2 et 3 du déroulé d'enrôlement (11/11/2026) : après avoir cliqué son lien
    d'activation, le bénévole arrive ici pour relire ce que l'import a saisi, le corriger, et
    se donner un mot de passe.

    **Pourquoi une vue dédiée plutôt que `UserMeView`** : cette page écrit dans deux modèles
    (`User` pour le mot de passe, `FicheBenevole` pour le reste) et elle doit regéocoder
    l'adresse quand celle-ci change — ce qui peut faire changer d'équipe départementale. Le
    faire dans le sérialiseur d'un autre modèle cacherait ces effets.

    **Le mot de passe est FACULTATIF et complémentaire** (décision de Sylvain) : le lien
    magique continue de fonctionner. Quelqu'un qui n'en veut pas se connecte par son mail ;
    quelqu'un qui en pose un a les deux. On n'en impose donc pas à l'activation — c'est une
    friction de plus au pire moment, juste après le premier clic.
    """

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = FicheBenevoleSerializer

    def _fiche(self, request):
        fiche, _ = FicheBenevole.objects.get_or_create(
            utilisateur=request.user,
            defaults={"environment": get_active_environment(request)},
        )
        return fiche

    def get(self, request):
        fiche = self._fiche(request)
        donnees = FicheBenevoleSerializer(fiche, context={'request': request}).data
        # L'interface a besoin de savoir s'il y a déjà un mot de passe : le libellé du
        # formulaire change (« choisir » ou « modifier »), et on ne peut pas le deviner côté
        # navigateur.
        donnees['mot_de_passe_defini'] = request.user.has_usable_password()
        return Response(donnees)

    def patch(self, request):
        from .fiches_benevoles import geolocaliser_fiche

        fiche = self._fiche(request)
        serializer = FicheBenevoleSerializer(fiche, data=request.data, partial=True,
                                             context={'request': request})
        serializer.is_valid(raise_exception=True)

        adresse_avant = (fiche.adresse, fiche.code_postal, fiche.ville)
        serializer.save()
        fiche.refresh_from_db()

        # Regéocodage seulement si l'adresse a bougé : c'est un appel réseau, et le refaire à
        # chaque enregistrement d'un numéro de téléphone serait du gaspillage — et une panne de
        # la BAN empêcherait alors de corriger une faute de frappe sans rapport.
        avertissement = ""
        if (fiche.adresse, fiche.code_postal, fiche.ville) != adresse_avant:
            ok, motif = geolocaliser_fiche(fiche)
            fiche.save()
            if not ok:
                avertissement = motif
            else:
                self._replacer_dans_son_equipe(request, fiche)
        # La ressource suit la fiche, à chaque enregistrement et non au seul géocodage :
        # l'identité et le titre en viennent aussi. Sans ça, un bénévole qui corrige son nom
        # resterait cherchable sous l'ancien.
        self._mettre_a_jour_ses_ressources(fiche)

        fiche.completee_le = timezone.now()
        fiche.save(update_fields=['completee_le', 'date_modification'])

        audit_log(
            request=request, action_code="MODIFICATION", objet_type="FicheBenevole",
            objet_id=fiche.id, commentaire="Fiche de bénévole complétée par son titulaire.",
        )

        donnees = FicheBenevoleSerializer(fiche, context={'request': request}).data
        donnees['mot_de_passe_defini'] = request.user.has_usable_password()
        if avertissement:
            donnees['avertissement'] = avertissement
        return Response(donnees)

    def _mettre_a_jour_ses_ressources(self, fiche):
        """Aligne l'offre « Bénévolat » interne de chaque association dont la personne est
        membre.

        Une par institution, et non une seule : quelqu'un peut être adhérent de deux
        associations, et chacune doit voir sa propre ressource — en partager une seule
        reviendrait à ce que l'une voie les créneaux déclarés pour l'autre.

        Best-effort, tracé mais jamais bloquant : la fiche est déjà enregistrée à ce stade, et
        un échec de la ressource ne doit pas transformer une correction d'adresse réussie en
        erreur à l'écran."""
        from .fiches_benevoles import ressource_du_benevole
        from .institution_attachment import filtre_associatif

        rattachements = ContactInstitution.objects.filter(
            filtre_associatif(), utilisateur=fiche.utilisateur, actif=True,
            institution__actif=True,
        ).select_related('institution')
        for rattachement in rattachements:
            try:
                ressource_du_benevole(fiche, rattachement.institution)
            except Exception:
                logger.exception(
                    "Mise a jour de la ressource benevole impossible (fiche %s, institution "
                    "%s)", fiche.id, rattachement.institution_id,
                )

    def _replacer_dans_son_equipe(self, request, fiche):
        """Déplace le bénévole vers la section départementale de sa nouvelle adresse.

        Il est RETIRÉ de son ancienne section au passage : quelqu'un qui déménage de Gironde
        en Savoie ne doit pas rester mobilisable en Gironde, ni figurer dans deux salons
        Matrix départementaux. Seules les équipes à échelon DÉPARTEMENTAL sont touchées — ses
        autres équipes (opérationnelles, missions) ne regardent pas son adresse.

        La logique vit dans `core/rattachement_departemental.py` depuis le 13/11/2026 : elle
        sert aussi à l'adhésion, où le même rattachement doit avoir lieu sans attendre un
        changement d'adresse."""
        from .rattachement_departemental import rattacher

        rattacher(fiche.utilisateur, request=request, retirer_les_autres=True)


class MesDisponibilitesView(generics.GenericAPIView):
    """Mes créneaux de disponibilité — écrits dans le SEUL moteur du projet.

    `DisponibiliteOffre` : une ligne par `(offre, date, créneau)` avec quatre créneaux par jour
    (matin, midi, soir, nuit), et **pas de ligne = indisponible**. C'est ce que lit
    `/admin/teams` pour constituer une équipe, et c'est aussi ce que remplit le formulaire
    public « proposer mon aide » depuis l'origine.

    **Correction du 11/11/2026.** La première version de cette vue écrivait dans
    `DisponibiliteOperationnelle` : une déclaration à la journée, accrochée à
    `AffectationRoleOperationnel`, que seule la grille de l'association lisait. C'était un
    second moteur — exactement ce qu'il ne faut pas : deux sources qui se ressemblent sans
    jamais se parler, et on mobilise alors sur la mauvaise.

    Le créneau est donc l'unité, pas la journée. Un bénévole disponible le matin et pris
    l'après-midi est une situation ordinaire, qu'une déclaration à la journée ne sait pas
    exprimer : elle forcerait à répondre « indisponible » pour toute la journée, et on
    perdrait une demi-journée d'effectif à chaque fois.

    Les créneaux sont portés par la **ressource** de la personne (son offre « Bénévolat »
    interne, voir `fiches_benevoles.ressource_du_benevole`). Cette vue est un guichet : elle
    retrouve cette ressource elle-même, parce que son identifiant n'est servi nulle part à un
    simple membre — l'obliger à le trouver pour cocher une case, c'est garantir une grille
    vide.
    """

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = MesDisponibilitesSerializer

    #: Horizon de la grille, en jours (choix de Sylvain du 11/11/2026 : 15 jours × 4 créneaux).
    #: Les écrans citoyens plus anciens en affichent 8 ; ils ne sont pas touchés.
    JOURS = 15

    def _campagne_demandee(self, request):
        """La campagne passée en paramètre, SI l'appelant en est bien une cible.

        Le contrôle n'est pas cosmétique : sans lui, n'importe qui pourrait lire l'intitulé, le
        motif et le texte d'une campagne — donc une information opérationnelle parfois
        antérieure à sa publication (une vigilance attendue, un dispositif en préparation) —
        en devinant un identifiant."""
        identifiant = request.query_params.get("campagne")
        if not identifiant:
            # En POST, l'écran la passe dans le corps : `?campagne=` n'y est pas forcément
            # recopié, et perdre le rattachement ferait passer la réponse pour spontanée.
            donnees = getattr(request, "data", None) or {}
            identifiant = donnees.get("campagne") if hasattr(donnees, "get") else None
        if not identifiant:
            return None
        # Un identifiant mal formé ne doit pas lever : la déclaration de créneau, elle, est
        # valide et doit aboutir.
        try:
            uuid.UUID(str(identifiant))
        except (TypeError, ValueError):
            return None
        return CampagneDisponibilite.objects.filter(
            pk=identifiant, cibles__utilisateur=request.user,
        ).select_related("institution").first()

    def _mes_ressources(self, request):
        """Les offres « Bénévolat » internes dont l'appelant est l'auteur.

        Plusieurs possibles : on peut être adhérent de deux associations, et chacune a sa
        ressource. Les créneaux sont alors déclarés sur toutes — être disponible pour l'une et
        pas pour l'autre le même créneau n'a pas de sens physique, on ne peut être qu'à un
        endroit."""
        from .fiches_benevoles import TYPE_OFFRE_BENEVOLE

        return list(
            Offer.objects.filter(
                author=request.user,
                offer_type__type=TYPE_OFFRE_BENEVOLE,
                visibilite=VisibiliteOffre.INTERNE,
                environment=get_active_environment(request),
            ).select_related("institution")
        )

    def _ressources_pour_repondre(self, request):
        """Ses ressources ; à défaut, si une campagne dont il est la cible le sollicite, la
        ressource est créée maintenant pour l'institution de la campagne, depuis sa fiche
        (même chemin que l'enregistrement de la fiche : fiches_benevoles.ressource_du_benevole).
        Répondre à une campagne ne doit pas exiger de remplir d'abord une autre page."""
        ressources = self._mes_ressources(request)
        if ressources:
            return ressources
        campagne = self._campagne_demandee(request)
        if campagne is None:
            return []
        from .fiches_benevoles import ressource_du_benevole
        fiche, _ = FicheBenevole.objects.get_or_create(
            utilisateur=request.user, defaults={"environment": get_active_environment(request)})
        ressource_du_benevole(fiche, campagne.institution)
        return self._mes_ressources(request)

    def get(self, request):
        """Les quinze prochains jours, quatre créneaux chacun.

        Un créneau non déclaré est rendu `false` et non `null` : contrairement à la grille de
        l'association, ce moteur n'a pas de troisième état — « pas de ligne = indisponible »
        est sa règle depuis l'origine, et inventer un « non renseigné » ici ferait croire à une
        nuance que le modèle ne sait pas stocker."""
        ressources = self._mes_ressources(request)
        campagne = self._campagne_demandee(request)
        if not ressources and campagne is None:
            # Pas une erreur : quelqu'un qui n'est membre d'aucune association n'a pas de
            # ressource, donc rien à déclarer. L'écran doit pouvoir le dire plutôt que
            # d'afficher une grille vide inexpliquée.
            return Response({"ressources": [], "jours": [], "creneaux": CRENEAUX_ORDONNES})
        # Sollicité par une campagne SANS fiche de ressource (21/11/2026) : la demande
        # restait invisible, remplacée par « complétez d'abord votre fiche » — le membre visé
        # ne voyait pas qu'on lui demandait quelque chose. On affiche la demande et sa période ;
        # la ressource est créée à sa première réponse (voir post et _ressources_pour_repondre).

        # Une campagne impose SA période : c'est la question posée, et le bénévole doit y
        # répondre sans avoir à chercher les bonnes dates. Sans ce paramètre, il arriverait sur
        # ses quinze prochains jours et répondrait à autre chose (voir
        # campagnes_disponibilite.envoyer_campagne, qui pose `?campagne=` dans le lien).
        if campagne is not None:
            jours = [
                campagne.periode_debut + datetime.timedelta(days=i)
                for i in range((campagne.periode_fin - campagne.periode_debut).days + 1)
            ]
            # Bornée comme la grille ordinaire : une campagne de six mois ne s'affiche pas en
            # une page, et un tableau qu'on ne peut pas lire ne se remplit pas.
            jours = jours[:31]
        else:
            try:
                nb_jours = int(request.query_params.get("jours", self.JOURS))
            except (TypeError, ValueError):
                nb_jours = self.JOURS
            nb_jours = max(1, min(nb_jours, 31))
            debut = timezone.localdate()
            jours = [debut + datetime.timedelta(days=i) for i in range(nb_jours)]

        # Une requête pour toute la fenêtre, puis assemblage en mémoire : une requête par jour
        # et par créneau ferait 60 allers-retours pour afficher un écran.
        declares = set(
            DisponibiliteOffre.objects.filter(
                offer__in=ressources, date__gte=jours[0], date__lte=jours[-1],
            ).values_list("date", "creneau")
        ) if ressources else set()

        return Response({
            "ressources": [
                {"offre": o.id,
                 "institution": o.institution_id,
                 "institution_nom": o.institution.nom if o.institution else None}
                for o in ressources
            ],
            # L'écran rappelle POURQUOI on lui demande ça : une grille de dates sans son motif
            # est une corvée, la même grille avec « vigilance orange annoncée » est une
            # demande à laquelle on répond.
            "campagne": None if campagne is None else {
                "id": campagne.id,
                "intitule": campagne.intitule,
                "motif": campagne.motif,
                "motif_libelle": campagne.get_motif_display(),
                "texte": campagne.texte,
                "institution_nom": campagne.institution.nom,
                "periode_debut": campagne.periode_debut,
                "periode_fin": campagne.periode_fin,
                "creneaux": campagne.creneaux_effectifs,
                "duree_rotation_jours": campagne.duree_rotation_jours,
                "repos_min_jours": campagne.repos_min_jours,
            },
            "creneaux": CRENEAUX_ORDONNES,
            "jours": [
                {
                    "date": jour,
                    "creneaux": {
                        creneau: (jour, creneau) in declares
                        for creneau in CRENEAUX_ORDONNES
                    },
                }
                for jour in jours
            ],
        })

    def post(self, request):
        """Coche ou décoche un créneau, ou une journée entière.

        `creneau` omis = **toute la journée** : quatre lignes d'un coup. Soixante cases à
        cocher une par une, personne ne le fait — et une grille que personne ne remplit ne sert
        pas à armer une garde.
        """
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        jour = serializer.validated_data["date"]
        creneau = serializer.validated_data.get("creneau") or None
        disponible = serializer.validated_data["disponible"]

        ressources = self._ressources_pour_repondre(request)
        if not ressources:
            return Response(
                {"error": "Vous n'avez pas de fiche de ressource : il n'y a pas de "
                          "disponibilité à déclarer. Complétez d'abord votre fiche."},
                status=status.HTTP_400_BAD_REQUEST)

        creneaux = [creneau] if creneau else list(CRENEAUX_ORDONNES)
        environnement = get_active_environment(request)

        poses, retires = 0, 0
        for ressource in ressources:
            for valeur in creneaux:
                if disponible:
                    _, cree = DisponibiliteOffre.objects.get_or_create(
                        offer=ressource, date=jour, creneau=valeur,
                        defaults={"environment": environnement},
                    )
                    poses += 1 if cree else 0
                else:
                    # « Pas de ligne = indisponible » : décocher SUPPRIME, il n'y a pas de
                    # ligne « indisponible » à écrire.
                    supprimes, _ = DisponibiliteOffre.objects.filter(
                        offer=ressource, date=jour, creneau=valeur,
                    ).delete()
                    retires += supprimes

        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Offer",
            objet_id=ressources[0].id,
            commentaire=(
                f"Disponibilité déclarée par son titulaire : {jour} "
                f"({creneau or 'journée entière'}) → "
                f"{'disponible' if disponible else 'indisponible'}"
            ),
        )

        # Répondre à une campagne, c'est remplir sa grille : il n'y a pas de bouton
        # « j'ai répondu » à cliquer en plus, et il n'en faut pas — un geste de confirmation
        # oublié ferait relancer quelqu'un qui a déjà fait ce qu'on lui demandait.
        campagne = self._campagne_demandee(request)
        if campagne is not None:
            from .campagnes_disponibilite import enregistrer_la_reponse

            enregistrer_la_reponse(campagne, request.user)

        return Response({
            "date": jour,
            "creneaux": creneaux,
            "disponible": disponible,
            "poses": poses,
            "retires": retires,
        })
