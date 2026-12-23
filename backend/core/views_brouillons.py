# Brouillons d'envoi et modèles de message.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.decorators import action
from rest_framework import viewsets, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from django.utils import timezone
from .audit import audit_log
from .permissions import est_administrateur_reel, get_active_environment
from .views_socle import EnvironmentScopedViewSetMixin
from .models import Institution, ContactInstitution, BrouillonEnvoi, ModeleMessage
from .serializers import BrouillonEnvoiSerializer, ModeleMessageSerializer


class BrouillonEnvoiViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Messages retenus pour relecture avant envoi (voir core/brouillons_envoi.py).

    Lecture seule par le routeur : un brouillon se crée en déclenchant l'action qui l'a produit,
    jamais à la main. Il se traite par `envoyer` ou `abandonner`.

    **Visible par qui ?** Les membres actifs de l'institution concernée, et l'administrateur de
    la plateforme. Pas seulement l'auteur : la relecture est un geste d'équipe — celui qui a
    validé un compte à 18 h ne doit pas être le seul à pouvoir faire partir le message.

    Le corps servi porte `[LIEN_1]`, `[LIEN_2]`… et jamais les vraies URL ; voir
    BrouillonEnvoiSerializer."""

    queryset = BrouillonEnvoi.objects.select_related('institution', 'cree_par').all()
    serializer_class = BrouillonEnvoiSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        # Administrateur placé dans une institution : la sienne seulement (19/11/2026 : il voyait
        # les messages de toute la plateforme). Pour les autres, leurs rattachements actifs.
        from .perimetre_admin import admin_sans_filtre, institutions_visibles
        if not admin_sans_filtre(self.request, self):
            qs = qs.filter(institution_id__in=institutions_visibles(self.request))
        statut = self.request.query_params.get('statut')
        if statut:
            qs = qs.filter(statut=statut)
        return qs

    def _accessible(self, brouillon):
        return self.get_queryset().filter(pk=brouillon.pk).exists()

    @action(detail=False, methods=['get'], url_path='lots-a-relire')
    def lots_a_relire(self, request):
        """Ce qu'il y a à relire, REGROUPÉ par lot : un représentant par texte.

        Un import de deux cents bénévoles produit deux cents messages identiques à un nom près.
        Les lister un par un transformerait la relecture en corvée que personne ne ferait — et
        une relecture que personne ne fait est pire qu'une absence de relecture, parce qu'elle
        donne l'illusion d'un contrôle.

        On rend donc un représentant par lot, son effectif, et la liste des destinataires du
        lot entier : valider le représentant envoie tout (voir `envoyer_lot`)."""
        en_attente = self.get_queryset().filter(
            statut=BrouillonEnvoi.Statut.A_RELIRE,
        ).order_by('date_creation')

        lots, isoles = {}, []
        for brouillon in en_attente:
            if brouillon.lot is None:
                isoles.append(brouillon)
                continue
            lots.setdefault(str(brouillon.lot), []).append(brouillon)

        resultat = []
        for identifiant, membres in lots.items():
            representant = membres[0]
            donnees = self.get_serializer(representant).data
            donnees['lot'] = identifiant
            donnees['effectif'] = len(membres)
            # Tous les destinataires du lot, pas seulement ceux du représentant : c'est à ça
            # qu'on juge l'ampleur de ce qu'on valide.
            donnees['destinataires_du_lot'] = sorted(
                adresse for m in membres for adresse in (m.destinataires or [])
            )
            resultat.append(donnees)

        for brouillon in isoles:
            donnees = self.get_serializer(brouillon).data
            donnees['effectif'] = 1
            donnees['destinataires_du_lot'] = brouillon.destinataires or []
            resultat.append(donnees)

        return Response(resultat)

    @action(detail=True, methods=['post'], url_path='envoyer-lot')
    def envoyer_lot(self, request, pk=None):
        """Envoie TOUT le lot du brouillon désigné, avec le texte relu une seule fois.

        Si le brouillon n'appartient à aucun lot, n'envoie que lui : l'appelant n'a pas à
        distinguer les deux cas."""
        from .brouillons_envoi import envoyer_lot as expedier_lot

        brouillon = self.get_object()
        if not self._accessible(brouillon):
            return Response({"error": "Brouillon inaccessible."},
                            status=status.HTTP_403_FORBIDDEN)

        sujet = request.data.get('sujet')
        corps = request.data.get('corps')
        if corps is not None and not str(corps).strip():
            return Response({"error": "Le corps du message ne peut pas être vide."},
                            status=status.HTTP_400_BAD_REQUEST)

        if brouillon.lot is None:
            membres = [brouillon]
        else:
            # Le lot est repris depuis le QUERYSET CLOISONNÉ : sans cela, valider un lot
            # enverrait aussi les messages d'une institution qu'on n'a pas le droit de voir.
            membres = list(self.get_queryset().filter(
                lot=brouillon.lot, statut=BrouillonEnvoi.Statut.A_RELIRE,
            ))

        envoyes, echecs = expedier_lot(request, membres, sujet=sujet, corps=corps)

        audit_log(
            request=request, action_code="ENVOI_EMAIL", objet_type="BrouillonEnvoi",
            objet_id=brouillon.id,
            commentaire=f"Lot relu et envoyé : {envoyes} message(s), {len(echecs)} échec(s).",
            succes=not echecs,
        )
        return Response({
            "envoyes": envoyes,
            # Nommés, jamais comptés seulement : un lot « partiellement envoyé » qu'on croirait
            # complet serait pire qu'un échec franc.
            "echecs": [
                {"destinataires": b.destinataires, "motif": motif} for b, motif in echecs
            ],
        })

    @action(detail=True, methods=['post'])
    def envoyer(self, request, pk=None):
        """Envoie le brouillon, éventuellement réécrit.

        `sujet` et `corps` sont optionnels : absents, le texte capturé part tel quel. Les vrais
        liens sont restaurés ici et nulle part ailleurs."""
        from .brouillons_envoi import envoyer_brouillon

        brouillon = self.get_object()
        if not self._accessible(brouillon):
            return Response({"error": "Brouillon inaccessible."},
                            status=status.HTTP_403_FORBIDDEN)

        sujet = request.data.get('sujet')
        corps = request.data.get('corps')
        if corps is not None and not str(corps).strip():
            return Response({"error": "Le corps du message ne peut pas être vide."},
                            status=status.HTTP_400_BAD_REQUEST)

        ok, motif = envoyer_brouillon(request, brouillon, sujet=sujet, corps=corps)
        if not ok:
            return Response({"error": motif}, status=status.HTTP_400_BAD_REQUEST)

        audit_log(
            request=request, action_code="ENVOI_EMAIL", objet_type="BrouillonEnvoi",
            objet_id=brouillon.id,
            commentaire=f'Brouillon relu et envoyé'
                        f'{" (texte modifié)" if brouillon.modifie_par_relecteur else ""}.',
            succes=True,
        )
        return Response(self.get_serializer(brouillon).data)

    @action(detail=True, methods=['post'])
    def abandonner(self, request, pk=None):
        """N'envoie pas ce message.

        L'action qui l'a produit a DÉJÀ eu lieu — le compte est validé, le dossier est clôturé.
        Abandonner le message ne la défait pas : c'est pourquoi le motif est demandé et
        journalisé, pour qu'on sache plus tard pourquoi personne n'a été prévenu."""
        brouillon = self.get_object()
        if not self._accessible(brouillon):
            return Response({"error": "Brouillon inaccessible."},
                            status=status.HTTP_403_FORBIDDEN)
        if brouillon.statut != BrouillonEnvoi.Statut.A_RELIRE:
            return Response({"error": "Ce brouillon est déjà traité."},
                            status=status.HTTP_400_BAD_REQUEST)

        motif = (request.data.get('motif') or '').strip()
        if not motif:
            return Response({"error": "Un motif est requis : l'action qui a produit ce message "
                                      "a déjà eu lieu, et personne ne sera prévenu."},
                            status=status.HTTP_400_BAD_REQUEST)

        brouillon.statut = BrouillonEnvoi.Statut.ABANDONNE
        brouillon.date_traitement = timezone.now()
        brouillon.traite_par = request.user
        brouillon.erreur = ""
        brouillon.save(update_fields=['statut', 'date_traitement', 'traite_par', 'erreur'])

        audit_log(
            request=request, action_code="SUPPRESSION", objet_type="BrouillonEnvoi",
            objet_id=brouillon.id,
            commentaire=f"Message abandonné sans être envoyé : {motif}",
        )
        return Response(self.get_serializer(brouillon).data)


class ModeleMessageViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Textes réécrits par une institution (voir core/modeles_messages.py).

    **Réservé au bureau** de l'institution, comme les identifiants d'envoi : réécrire ce qui
    part au nom de l'association est du même ordre que décider par quel compte ça part.

    `catalogue` sert la liste des messages personnalisables avec leurs placeholders et leur
    texte par défaut — c'est ce qui permet à l'écran de montrer ce qu'on réécrit, et de revenir
    au défaut."""

    queryset = ModeleMessage.objects.select_related('institution').all()
    serializer_class = ModeleMessageSerializer

    def _institutions_du_bureau(self):
        if est_administrateur_reel(self.request):
            return None  # aucune restriction
        return list(ContactInstitution.objects.filter(
            utilisateur=self.request.user, membre_bureau=True, actif=True,
        ).values_list('institution_id', flat=True))

    def get_queryset(self):
        qs = super().get_queryset()
        institutions = self._institutions_du_bureau()
        if institutions is not None:
            qs = qs.filter(institution_id__in=institutions)
        institution = self.request.query_params.get('institution')
        if institution:
            qs = qs.filter(institution_id=institution)
        return qs

    def perform_create(self, serializer):
        institution_id = self.request.data.get('institution')
        institutions = self._institutions_du_bureau()
        if institutions is not None and str(institution_id) not in {str(i) for i in institutions}:
            raise PermissionDenied(
                "Seul le bureau d'une institution peut réécrire ses messages.")
        institution = Institution.objects.filter(pk=institution_id).first()
        if institution is None:
            raise ValidationError({"institution": "Institution attendue."})
        # Les messages d'une institution s'écrivent dans SA zone (23/12/2026) : une institution
        # réelle est montrée aussi en formation, et le texte qu'on y écrivait pour s'exercer
        # partait ensuite dans ses vrais courriels (un seul modèle par institution et par message).
        if institution.environment != get_active_environment(self.request):
            raise ValidationError({"institution": "Les messages de cette institution ne se réécrivent pas depuis "
                                                  "cette zone."})
        # `institution` est en lecture seule dans le sérialiseur : sans la poser ici, la
        # création échouait en erreur 500 (22/12/2026).
        modele = serializer.save(institution_id=institution_id, modifie_par=self.request.user,
                                 environment=institution.environment)
        audit_log(
            request=self.request, action_code="CREATION", objet_type="ModeleMessage",
            objet_id=modele.id,
            commentaire=f"Message « {modele.cle} » réécrit pour « {modele.institution.nom} ».",
        )

    def perform_update(self, serializer):
        modele = serializer.save(modifie_par=self.request.user)
        audit_log(
            request=self.request, action_code="MODIFICATION", objet_type="ModeleMessage",
            objet_id=modele.id,
            commentaire=f"Message « {modele.cle} » modifié pour « {modele.institution.nom} ».",
        )

    @action(detail=False, methods=['get'])
    def catalogue(self, request):
        """Les messages personnalisables : texte par défaut, champs disponibles, et quand ils
        partent.

        `quand` est servi parce qu'une institution qui réécrit un texte doit savoir à quel
        moment il est envoyé et à qui — sinon elle réécrit à l'aveugle."""
        from .modeles_messages import est_secret, modeles_personnalisables

        return Response([
            {
                "cle": m.cle,
                "libelle": m.libelle,
                "quand": m.quand,
                "canal": m.canal,
                "relisible": m.relisible,
                "sujet_defaut": m.sujet,
                "corps_defaut": m.corps,
                "placeholders": [
                    {"nom": nom, "lien": est_secret(nom)} for nom in m.placeholders
                ],
            }
            for m in modeles_personnalisables()
        ])
