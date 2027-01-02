# Implication des institutions sur une crise, demandes de mobilisation.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.http import HttpResponse
from rest_framework.decorators import action
from rest_framework.views import APIView
from rest_framework import viewsets, status, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .heure_locale import heure_pour
import io
from . import role_crise
import secrets
import uuid
from .audit import audit_log
from .institution_attachment import resolve_or_invite_responsable
from .perimetre_admin import admin_sans_filtre, institutions_visibles
from .permissions import (
    administre,
    institution_agit_sur,
    IsInstitutionalActor,
    get_active_environment,
    get_effective_role,
    nom_affichable,
    send_mail_env_aware,
    is_regulateur_aut_locale_de_la_crise,
)
from .views_socle import (
    _zones_des_roles,
    EnvironmentScopedViewSetMixin,
    _peut_voir_intervenant,
    _institution_est_publique,
)
from .liens_comptes import send_crisis_regulateur_invite_email
from .views_journaux import _CsvSansFormule
from .affectation_dossiers import rebrasser, affecter_competences_aux_crises
from .views_equipes_outils import _notifier_membres_equipe, _rattacher_equipe_a_crise
from .crypto_fields import empreinte_jeton
from .models import (
    Environment,
    UserRole,
    AffectationRoleOperationnel,
    ContactInstitution,
    ImplicationInstitution,
    DemandeMobilisation,
    StatutDemandeMobilisation,
    TypeImplication,
    StatutImplication,
    User,
    Crisis,
    Besoin,
    Notification,
    AuditLog,
    Team,
    Zone,
)
from .serializers import ImplicationInstitutionSerializer, DemandeMobilisationSerializer


def _peut_emettre_demande_mobilisation(request, institution) -> bool:
    """Restreint aux rôles responsable/régulateur de l'institution émettrice (décision du
    2026-09-19, plus étroit que IsInstitutionalActor seul) — une demande formelle adressée à
    une autre personne/institution n'est pas un geste anodin, contrairement à la plupart des
    actions courantes de ce projet."""
    if administre(request, institution):
        return True
    if institution is None:
        return False
    return AffectationRoleOperationnel.objects.filter(
        utilisateur=request.user, institution=institution,
        role__code__in=["RESPONSABLE", "REGULATEUR"], actif=True,
        environment__in=_zones_des_roles(request),
    ).exists()


class DemandeMobilisationViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Voir DemandeMobilisation.__doc__. Émission restreinte aux rôles responsable/régulateur de
    l'institution émettrice (_peut_emettre_demande_mobilisation) ; visible par l'institution
    émettrice, l'institution cible, l'utilisateur cible lui-même, ou un administrateur — jamais
    par une institution tierce sans lien avec cette demande."""

    queryset = DemandeMobilisation.objects.select_related(
        'crise', 'institution_emettrice', 'emetteur', 'cible_utilisateur', 'cible_institution',
        'cible_offre', 'point_operationnel',
    ).order_by('-date_creation')
    serializer_class = DemandeMobilisationSerializer
    permission_classes = [IsInstitutionalActor]
    # Ni modification ni suppression (22/12/2026) : l'institution visée pouvait réécrire
    # l'émettrice, et le QR public annonçait « attestation valide » au nom d'une autre autorité.
    # Une demande se révoque (action `revoquer`).
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions_ids = institutions_visibles(self.request)
        return qs.filter(
            Q(institution_emettrice_id__in=mes_institutions_ids)
            | Q(cible_institution_id__in=mes_institutions_ids)
            | Q(cible_utilisateur=self.request.user)
        )

    def perform_create(self, serializer):
        institution = serializer.validated_data.get('institution_emettrice')
        if not _peut_emettre_demande_mobilisation(self.request, institution):
            raise PermissionDenied(
                "Seul un responsable ou un régulateur de l'institution émettrice peut créer "
                "une demande de mobilisation."
            )
        # Une association n'est sollicitée que dans son étendue d'intervention (26/11/2026) : la
        # commune de l'émettrice, ou l'une de celles de la crise, doit y être.
        cible = serializer.validated_data.get('cible_institution')
        if cible is not None:
            from . import adhesion_association
            if adhesion_association.soumise_a_l_etendue(cible) and not (
                    adhesion_association.commune_dans_etendue(cible, getattr(institution, 'commune_code', None))
                    or adhesion_association.crise_dans_etendue(cible, serializer.validated_data.get('crise'))):
                raise ValidationError({"cible": adhesion_association.message_hors_etendue(cible)})
        # On ne mobilise que quelqu'un, ou une offre, que l'on voit déjà (22/12/2026) : la
        # réponse rend le nom et l'adresse de la cible, et lui écrit au nom de l'institution.
        crise_demande = serializer.validated_data.get('crise')
        if crise_demande is not None and crise_demande.environment != get_active_environment(self.request):
            raise ValidationError({"crise": "Cette crise n'appartient pas à la zone où vous travaillez."})
        personne = serializer.validated_data.get('cible_utilisateur')
        if personne is not None and not _peut_voir_intervenant(self.request, personne):
            raise ValidationError({"cible_utilisateur": (
                "Cette personne n'est ni de votre institution, ni de vos équipes, ni engagée sur "
                "une de vos crises.")})
        offre_visee = serializer.validated_data.get('cible_offre')
        if offre_visee is not None and (
                offre_visee.environment != get_active_environment(self.request)
                or not institution_agit_sur(self.request, offre_visee)):
            raise ValidationError({"cible_offre": "Cette offre n'est pas dans votre périmètre."})
        demande = serializer.save(
            emetteur=self.request.user,
            jeton_verification=secrets.token_urlsafe(32),
            environment=get_active_environment(self.request),
        )
        cible_nom = self.get_serializer(demande).data.get('cible_nom') or '(cible non identifiée)'
        audit_log(
            request=self.request, action_code="CREATION", objet_type="DemandeMobilisation",
            objet_id=demande.id, crise=demande.crise,
            commentaire=f"{institution.nom} demande à {cible_nom} de "
                        f"{demande.get_type_demande_display().lower()} (crise : {demande.crise.name}).",
        )
        if demande.cible_utilisateur_id:
            message = f"{institution.nom} vous demande de {demande.get_type_demande_display().lower()}"
            if demande.lieu_texte:
                message += f" — {demande.lieu_texte}"
            if demande.motif:
                message += f" ({demande.motif})"
            Notification.objects.create(
                utilisateur=demande.cible_utilisateur, crise=demande.crise,
                titre="Demande de mobilisation", message=message,
                environment=get_active_environment(self.request),
            )

    @action(detail=True, methods=['post'])
    def revoquer(self, request, pk=None):
        """Une demande révoquée n'est jamais supprimée (trace conservée pour la main courante),
        seul son statut change — idempotent, une révocation répétée ne réécrit pas
        date_revocation."""
        demande = self.get_object()
        if not _peut_emettre_demande_mobilisation(request, demande.institution_emettrice):
            return Response(
                {"error": "Seul un responsable ou un régulateur de l'institution émettrice peut révoquer cette demande."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if demande.statut != StatutDemandeMobilisation.REVOQUEE:
            demande.statut = StatutDemandeMobilisation.REVOQUEE
            demande.date_revocation = timezone.now()
            demande.save(update_fields=['statut', 'date_revocation'])
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="DemandeMobilisation",
                objet_id=demande.id, crise=demande.crise, commentaire="Demande de mobilisation révoquée.",
            )
        return Response(self.get_serializer(demande).data)

    @action(detail=True, methods=['get'])
    def attestation(self, request, pk=None):
        """L'attestation PDF, rendue à l'écran plutôt qu'envoyée par mail.

        Demande de Sylvain du 11/11/2026 : « un bouton preview pour voir le pdf généré ». Il
        n'existait que `envoyer-attestation`, qui l'expédie — donc la seule façon de voir à quoi
        ressemblait le document était de se l'envoyer à soi-même, ou de l'envoyer au
        destinataire pour s'en apercevoir après.

        `Content-Disposition: inline` : le navigateur l'affiche dans son lecteur au lieu de le
        déposer dans les téléchargements. C'est ce qui fait la différence entre une
        prévisualisation et un fichier de plus sur le bureau.

        **Rien n'est stocké.** Le PDF est reconstruit à chaque appel depuis les données
        actuelles, statut inclus : un PDF figé en cache afficherait « active » après une
        révocation.

        `base_url = settings.SERVER_URL` et jamais l'hôte de la requête : le QR doit pointer
        vers la même adresse quel que soit l'endroit d'où l'attestation est émise.
        """
        from .attestation_mobilisation import generer_pdf_demande_mobilisation

        demande = self.get_object()
        pdf = generer_pdf_demande_mobilisation(demande, settings.SERVER_URL)

        # `TELECHARGEMENT` et non un code inventé : la table des actions de main courante est
        # semée par migration, et `audit_log` AVALE un code absent en journalisant une erreur
        # — l'acte aurait donc lieu sans laisser de trace. Savoir qui a sorti l'attestation de
        # quelqu'un fait partie de la traçabilité de la mobilisation.
        audit_log(
            request=request, action_code="TELECHARGEMENT", objet_type="DemandeMobilisation",
            objet_id=demande.id, crise=demande.crise,
            commentaire="Attestation de mobilisation prévisualisée.",
        )

        reponse = HttpResponse(pdf, content_type="application/pdf")
        reponse['Content-Disposition'] = (
            f'inline; filename="attestation-mobilisation-{str(demande.id)[:8]}.pdf"'
        )
        return reponse

    @action(detail=False, methods=['get'])
    def extraction(self, request):
        """Toutes les mobilisations d'une crise pour une institution, en CSV.

        Demande de Sylvain du 11/11/2026 : « un extract de toutes les mobilisations de la crise
        pour l'institution donnée ». C'est le document qu'on sort pour un retour d'expérience,
        un contrôle, ou simplement pour savoir qui a été engagé et où.

        `institution` est **l'institution émettrice**, et le filtre s'applique PAR-DESSUS le
        cloisonnement de `get_queryset` : on ne peut pas extraire les mobilisations d'une
        institution dont on n'est pas membre, même en passant son identifiant.

        Séparateur `;` et nombres à la française : ces fichiers s'ouvrent dans Excel configuré
        en français, où la virgule est un séparateur décimal — un CSV à la virgule y arrive sur
        une seule colonne.
        """
        crise_id = request.query_params.get('crise')
        if not crise_id:
            return Response({"error": "Paramètre `crise` requis."},
                            status=status.HTTP_400_BAD_REQUEST)
        crise = Crisis.objects.filter(pk=crise_id).first()
        if crise is None:
            return Response({"error": "Crise inconnue."}, status=status.HTTP_404_NOT_FOUND)

        lignes = self.get_queryset().filter(crise=crise)
        institution_id = request.query_params.get('institution')
        if institution_id:
            lignes = lignes.filter(institution_emettrice_id=institution_id)
        lignes = list(lignes)

        sortie = io.StringIO()
        ecrivain = _CsvSansFormule(sortie, delimiter=';')
        ecrivain.writerow([
            "Référence", "Émise le", "Autorité émettrice", "Émetteur", "Nature",
            "Destinataire", "Type de destinataire", "Immatriculation", "Point de rendez-vous",
            "Adresse", "Latitude", "Longitude", "Équipe", "Mission", "Motif", "Statut",
            "Révoquée le", "Lien de vérification",
        ])

        from .attestation_mobilisation import (
            immatriculation_cible, nom_cible, url_verification,
        )

        for d in sorted(lignes, key=lambda x: x.date_creation):
            point = d.point_operationnel
            equipe = point.equipe if point is not None else None
            if d.cible_utilisateur_id:
                genre_cible = "Personne"
            elif d.cible_institution_id:
                genre_cible = "Institution"
            elif d.cible_offre_id:
                genre_cible = "Ressource (offre d'aide)"
            else:
                genre_cible = ""
            ecrivain.writerow([
                str(d.id)[:8].upper(),
                timezone.localtime(d.date_creation).strftime('%d/%m/%Y %H:%M'),
                d.institution_emettrice.nom,
                nom_affichable(d.emetteur, request) if d.emetteur_id else '',
                d.get_type_demande_display(),
                nom_cible(d),
                genre_cible,
                immatriculation_cible(d) or '',
                point.nom if point is not None else '',
                (point.adresse or '') if point is not None else (d.lieu_texte or ''),
                f"{point.location.y:.6f}" if point is not None and point.location else '',
                f"{point.location.x:.6f}" if point is not None and point.location else '',
                equipe.name if equipe is not None else '',
                equipe.mission_active.titre
                if equipe is not None and equipe.mission_active_id else '',
                d.motif or '',
                d.get_statut_display(),
                timezone.localtime(d.date_revocation).strftime('%d/%m/%Y %H:%M')
                if d.date_revocation else '',
                # Le lien plutôt que le jeton nu : collé dans un navigateur, il donne le
                # statut à jour — ce qu'un CSV, lui, ne saura jamais dire.
                url_verification(d, settings.SERVER_URL) if d.jeton_verification else '',
            ])

        # `exposition=EXPORT` : la main courante distingue une consultation d'un export, qui
        # sort les données du périmètre de la plateforme.
        audit_log(
            request=request, action_code="EXPORT", objet_type="DemandeMobilisation",
            objet_id=None, crise=crise, exposition=AuditLog.Exposition.EXPORT,
            objets_ids=[d.id for d in lignes],
            commentaire=f"Export CSV des demandes de mobilisation de la crise "
                        f"« {crise.name} » : {len(lignes)} ligne(s)",
        )

        reponse = HttpResponse(sortie.getvalue(), content_type="text/csv; charset=utf-8")
        reponse['Content-Disposition'] = (
            f'attachment; filename="mobilisations-{timezone.localdate():%Y%m%d}.csv"'
        )
        return reponse

    @action(detail=True, methods=['post'], url_path='envoyer-attestation')
    def envoyer_attestation(self, request, pk=None):
        """Génère l'attestation PDF (avec QR code de vérification, voir
        core/attestation_mobilisation.py) et l'envoie par email à l'adresse connue de la cible.
        `base_url` = settings.SERVER_URL (le domaine public assista-crise.fr), jamais l'hôte de
        la requête qui a déclenché l'envoi — demande explicite du 2026-09-21 : le QR doit
        toujours pointer vers la même adresse, quel que soit l'endroit (.113/.114) d'où
        l'attestation est émise, même avant que ce domaine ne résolve publiquement."""
        from .attestation_mobilisation import email_cible, generer_pdf_demande_mobilisation

        demande = self.get_object()
        if not _peut_emettre_demande_mobilisation(request, demande.institution_emettrice):
            return Response(
                {"error": "Seul un responsable ou un régulateur de l'institution émettrice peut envoyer cette attestation."},
                status=status.HTTP_403_FORBIDDEN,
            )

        destinataire = email_cible(demande)
        if not destinataire:
            return Response(
                {"error": "Aucune adresse email connue pour le destinataire de cette demande."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        pdf_bytes = generer_pdf_demande_mobilisation(demande, settings.SERVER_URL)
        message = (
            f"Bonjour,\n\n"
            f"{demande.institution_emettrice.nom} vous adresse une demande de mobilisation "
            f"dans le cadre de la crise « {demande.crise.name} » — voir l'attestation ci-jointe.\n\n"
            f"Cordialement,\n{demande.institution_emettrice.nom}"
        )
        # Par le chemin qui garde les envois de formation chez leur auteur : un exercice
        # écrivait à une vraie personne (22/12/2026).
        send_mail_env_aware(
            request, subject=f"Attestation de mobilisation — {demande.crise.name}", message=message,
            from_email=None, recipient_list=[destinataire],
            pieces_jointes=[("attestation_mobilisation.pdf", pdf_bytes, "application/pdf")],
        )
        if demande.environment == Environment.DEMO:
            destinataire = request.user.email
        return Response({"envoye_a": destinataire})


def verdict_mobilisation(demande, complet: bool) -> dict:
    """Le verdict d'une attestation, en deux niveaux de détail.

    **Une seule fonction pour les deux sorties** (page HTML publique et JSON de l'application) :
    deux listes de champs écrites séparément finiraient par diverger, et celle qui se
    tromperait serait la publique — c'est-à-dire la fuite.

    `complet=False` **retire le nom du destinataire et le lieu de rendez-vous**. Resserrage du
    11/11/2026 : jusque-là la page publique les affichait, donc un QR code ramassé par terre
    disait qui avait été mobilisé et où. L'authenticité, elle, reste vérifiable sans compte —
    c'est la raison d'être de cette page, et une autorité extérieure qui contrôle un document
    n'a pas besoin de savoir le nom de la personne qu'elle a devant elle : elle le lit sur
    l'attestation qu'elle tient.
    """
    from .attestation_mobilisation import nom_cible
    from .models import StatutDemandeMobilisation

    valide = demande.statut == StatutDemandeMobilisation.ACTIVE
    donnees = {
        "valide": valide,
        "connue": True,
        "motif": "Attestation valide." if valide else "Cette attestation a été révoquée.",
        "complet": complet,
        "statut": demande.statut,
        "statut_libelle": demande.get_statut_display(),
        "reference": str(demande.id)[:8].upper(),
        "institution_emettrice": demande.institution_emettrice.nom,
        "crise": demande.crise.name,
        "nature": demande.get_type_demande_display(),
        "date_creation": demande.date_creation,
        "date_revocation": demande.date_revocation,
        # Une attestation née en zone de formation le dit partout où elle se vérifie.
        "exercice": demande.environment == Environment.DEMO,
    }
    if donnees["exercice"]:
        donnees["motif"] = "Exercice : cette attestation n'a aucune valeur réelle."
    if complet:
        donnees["destinataire"] = nom_cible(demande)
        donnees["lieu"] = (demande.point_operationnel.nom
                           if demande.point_operationnel_id
                           else (demande.lieu_texte or ""))
    return donnees


class VerifierDemandeMobilisationView(APIView):
    """Page de vérification publique (pointée par le QR code de l'attestation, voir
    core/attestation_mobilisation.py) — AUCUNE authentification requise, c'est justement le
    point : un gendarme qui scanne le QR n'a pas de compte sur la plateforme. Retourne une page
    HTML minimale plutôt que du JSON brut (lisible directement sur l'écran d'un téléphone après
    scan) et volontairement peu de données (jamais l'email/téléphone de la cible sur une page
    publique sans authentification) — juste de quoi confirmer l'authenticité et le statut à
    jour (une révocation survenue après l'émission du PDF doit être visible ici immédiatement,
    contrairement au PDF lui-même qui reste figé une fois envoyé)."""

    permission_classes = [AllowAny]

    def get(self, request, jeton):
        from .attestation_mobilisation import nom_cible

        demande = DemandeMobilisation.objects.select_related(
            'crise', 'institution_emettrice', 'point_operationnel',
        ).filter(jeton_verification_empreinte=empreinte_jeton(jeton)).first()

        if demande is None:
            html = (
                "<!doctype html><html lang='fr'><meta charset='utf-8'>"
                "<title>Vérification — introuvable</title>"
                "<body style='font-family:sans-serif;max-width:480px;margin:3rem auto;padding:0 1rem'>"
                "<h1 style='color:#b91c1c'>Jeton inconnu</h1>"
                "<p>Aucune attestation ne correspond à ce QR code.</p>"
                "</body></html>"
            )
            return HttpResponse(html, content_type="text/html; charset=utf-8", status=404)

        # Verdict RÉDUIT, toujours : cette page est servie par Django, qui ne voit pas le jeton
        # d'authentification de l'application (gardé côté navigateur). Elle ne peut donc pas
        # savoir si le lecteur est un membre connecté — et dans le doute, elle en dit le
        # moins. Le détail complet passe par la page de l'application, vers laquelle le lien
        # ci-dessous emmène en un geste.
        from django.utils.html import escape

        verdict = verdict_mobilisation(demande, complet=False)
        couleur = "#15803d" if verdict["valide"] else "#b91c1c"
        libelle_statut = ("ATTESTATION VALIDE" if verdict["valide"]
                          else "ATTESTATION RÉVOQUÉE")
        if verdict["exercice"]:
            couleur, libelle_statut = "#b45309", "EXERCICE — SANS VALEUR RÉELLE"
        # Le nom d'une institution ou d'une crise est un texte saisi : jamais tel quel dans la page.
        verdict["institution_emettrice"] = escape(verdict["institution_emettrice"])
        verdict["crise"] = escape(verdict["crise"])
        verdict["nature"] = escape(verdict["nature"])
        lien_application = (
            f"{settings.SERVER_URL.rstrip('/')}/verifier-mobilisation/"
            f"{demande.jeton_verification}"
        )

        html = f"""<!doctype html><html lang='fr'><meta charset='utf-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<title>Vérification d'attestation</title>
<body style='font-family:sans-serif;max-width:480px;margin:2rem auto;padding:0 1rem;color:#1f2937'>
  <h1 style='color:{couleur};font-size:1.3rem'>{libelle_statut}</h1>
  <table style='width:100%;border-collapse:collapse;font-size:.95rem'>
    <tr><td style='padding:.4rem 0;color:#6b7280'>Référence</td><td><strong>{verdict["reference"]}</strong></td></tr>
    <tr><td style='padding:.4rem 0;color:#6b7280'>Autorité émettrice</td><td><strong>{verdict["institution_emettrice"]}</strong></td></tr>
    <tr><td style='padding:.4rem 0;color:#6b7280'>Crise</td><td>{verdict["crise"]}</td></tr>
    <tr><td style='padding:.4rem 0;color:#6b7280'>Nature</td><td>{verdict["nature"]}</td></tr>
    <tr><td style='padding:.4rem 0;color:#6b7280'>Émise le</td><td>{heure_pour(demande.date_creation, institution=demande.institution_emettrice)}</td></tr>
  </table>
  <p style='font-size:.85rem;margin-top:1.5rem'>
    <a href='{lien_application}' style='color:#0d9488'>Vous êtes membre de la plateforme ?
    Ouvrir le détail dans l'application &rarr;</a>
  </p>
  <p style='color:#9ca3af;font-size:.78rem;margin-top:1.5rem'>
    Cette page confirme l'authenticité et le statut du document. Le nom du destinataire et le
    lieu de rendez-vous ne sont pas affichés ici : ils figurent sur l'attestation que vous
    avez entre les mains.
  </p>
  <p style='color:#9ca3af;font-size:.78rem'>
    Ceci n'est pas une réquisition légale au sens strict (article L. 2215-1 du CGCT) — une
    demande formelle tracée sur la plateforme Assista Crise.
  </p>
</body></html>"""
        reponse = HttpResponse(html, content_type="text/html; charset=utf-8")
        reponse["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
        return reponse


class VerifierDemandeMobilisationJsonView(APIView):
    """Le même verdict que la page publique, en JSON — pour le scanner intégré à l'application.

    Demande de Sylvain du 11/11/2026 : « un bouton pour ouvrir l'appareil photo d'un téléphone,
    scanner un qrcode d'une demande de mobilisation, et que ça dise si la demande est validée ou
    non ». Le QR pointe vers la page HTML, qui est faite pour un gendarme sans compte ; un écran
    de l'application, lui, a besoin des mêmes faits sous forme de données pour les afficher
    dans son propre langage visuel.

    **Deux niveaux de détail, selon que l'appelant est connecté ou non** (voir
    `verdict_mobilisation`). Resserrage du 11/11/2026, à la demande de Sylvain : « plutôt que la
    page soit publique, on peut le rendre authentifié obligatoire ».

    - **connecté** : tout, destinataire et lieu de rendez-vous compris ;
    - **anonyme** : l'authenticité et le statut, sans le nom de la personne ni le lieu. Jusque-là
      la page publique les affichait, donc un QR ramassé par terre disait qui avait été mobilisé
      et où.

    L'endpoint reste `AllowAny` et non fermé, et c'est volontaire : une autorité extérieure qui
    contrôle un document doit pouvoir vérifier qu'il n'est pas faux. Elle n'a pas besoin du nom
    — elle le lit sur l'attestation qu'elle tient. Le fermer entièrement obligerait à réécrire
    le texte légal du PDF, qui annonce un document « vérifiable via le QR code ».

    Jamais le téléphone ni l'email de la cible, dans aucun des deux niveaux : ce sont des
    données de contact, et le jeton n'est pas une autorisation de les lire.

    **Jamais 404 sur un jeton inconnu, mais 200 avec `valide: false`.** Le scanner doit pouvoir
    distinguer « ce QR n'est pas des nôtres » d'une panne réseau, et un 404 se confond avec une
    erreur de route côté client. Le motif est explicite pour que l'écran puisse le dire.
    """

    permission_classes = [AllowAny]

    def get(self, request, jeton):
        from .attestation_mobilisation import nom_cible

        demande = DemandeMobilisation.objects.select_related(
            'crise', 'institution_emettrice', 'point_operationnel',
        ).filter(jeton_verification_empreinte=empreinte_jeton(jeton)).first()

        if demande is None:
            return Response({
                "valide": False,
                "connue": False,
                "motif": "Aucune attestation ne correspond à ce QR code.",
            })

        # Le détail complet pour un compte connecté, le verdict réduit sinon (voir
        # `verdict_mobilisation`). C'est le mécanisme demandé par Sylvain le 11/11/2026 :
        # l'appareil photo de l'iPhone ouvre l'URL, l'application réutilise la session en
        # place, et le contrôleur voit tout. Qui n'est pas connecté vérifie l'authenticité sans
        # apprendre qui a été mobilisé.
        connecte = bool(getattr(request.user, "is_authenticated", False))
        return Response(verdict_mobilisation(demande, complet=connecte))


def _accueillir_collectivite(request, implication):
    """Une collectivité rejoint une crise déjà ouverte (02/01/2027). Elle y trouve la même liste
    d'alerte PCS que si elle l'avait déclarée (rien ne part sans son clic), et une clôture
    proposée avant son arrivée tombe : l'événement continue chez elle."""
    from . import cloture_crise
    from .alertes_pcs import preparer_checklist_pcs
    from .models import NotificationAlertePCS

    crise, institution = implication.crise, implication.institution
    if not NotificationAlertePCS.objects.filter(crise=crise, institution=institution).exists():
        preparer_checklist_pcs(crise, institution)
    if crise.fermeture_proposee_le is not None and crise.end_date is None:
        cloture_crise.annuler(crise)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id, crise=crise,
                  commentaire=f"Proposition de clôture retirée : {institution.nom} rejoint la crise {crise.name}")
        _notifier_institutions_impliquees_crise(
            request, crise, f"La crise continue : {crise.name}",
            f"{institution.nom} vient de la rejoindre : la clôture proposée est retirée.")


def _notifier_institutions_impliquees_crise(request, crise, titre, message):
    """Angle mort relevé en audit : clôture/réouverture d'une crise ne notifiait personne
    (seul un audit_log était écrit) — les équipes/institutions impliquées l'apprenaient en
    rouvrant l'écran. Notifie chaque contact actif de chaque institution ayant une
    implication VALIDÉE (IMPLIQUE ou ACTEUR) sur cette crise : une institution dont la
    proposition attend encore, ou a été refusée, ne reçoit pas ce qui s'y passe (22/12/2026)."""
    institution_ids = ImplicationInstitution.objects.filter(
        crise=crise, actif=True, statut=StatutImplication.VALIDEE,
    ).values_list('institution_id', flat=True).distinct()
    contacts = ContactInstitution.objects.filter(institution_id__in=institution_ids, actif=True)
    for contact in contacts:
        if contact.utilisateur_id == request.user.id:
            continue
        Notification.objects.create(
            utilisateur=contact.utilisateur, titre=titre, message=message,
            environment=crise.environment, crise=crise,
        )


def _regulateurs_aut_locale_de_la_crise(crise):
    """Comptes AUT_LOCALE rattachés (ContactInstitution actif) à une institution elle-même
    impliquée (validée, active) sur `crise` — destinataires de la notification de demande de
    validation d'une déclaration ACTEUR non-AUT_LOCALE, et seuls comptes ensuite autorisés à la
    valider/refuser (voir is_regulateur_aut_locale_de_la_crise, core/permissions.py)."""
    institution_ids = ImplicationInstitution.objects.filter(
        crise=crise, statut=StatutImplication.VALIDEE, actif=True,
    ).values_list('institution_id', flat=True)
    user_ids = ContactInstitution.objects.filter(
        institution_id__in=institution_ids, actif=True,
    ).values_list('utilisateur_id', flat=True)
    return User.objects.filter(id__in=user_ids, type=UserRole.LOCAL_AUTHORITY)


def _notifier_demande_validation_implication(request, implication):
    """Prévient les régulateurs de la collectivité qu'une institution propose son renfort.

    Notification dans l'application ET email, à chaque régulateur AUT_LOCALE de la crise.

    **Les deux cas sont notifiés, et c'est le changement du 12/11/2026.** Une déclaration
    d'association reste en attente et appelle une décision ; celle d'une collectivité est
    acquise d'emblée. On ne prévenait que la première — personne n'apprenait donc qu'une
    mairie voisine venait d'engager ses moyens, ce qui est pourtant l'information la plus
    utile de la journée.

    La notification porte une **fiche** (`details`) : qui propose, quand, sur quoi, et ce
    qu'on attend du lecteur. Le résumé seul obligeait à retrouver dans la crise de quoi on
    lui parlait."""
    en_attente = implication.statut == StatutImplication.EN_ATTENTE
    institution = implication.institution
    themes = ", ".join(t.nom for t in implication.themes.all()) or "non précisé"

    if en_attente:
        titre = f"Renfort proposé par {institution.nom} — à valider"
        message = (
            f"{institution.nom} propose son renfort sur la crise « {implication.crise.name} » "
            "et attend votre accord pour intervenir."
        )
        attendu = "Votre accord est nécessaire avant toute intervention de leur part."
    else:
        titre = f"{institution.nom} intervient sur « {implication.crise.name} »"
        message = (
            f"{institution.nom} s'est déclarée acteur sur la crise "
            f"« {implication.crise.name} ». Aucune validation n'est requise."
        )
        attendu = "Aucune action attendue : cette déclaration est acquise."

    details = [
        {"libelle": "Qui", "valeur": institution.nom},
        {"libelle": "Type d'organisation",
         "valeur": getattr(institution.type, "libelle", "—")},
        {"libelle": "Quand",
         "valeur": timezone.localtime(implication.date_creation).strftime("%d/%m/%Y à %H:%M")},
        {"libelle": "Crise", "valeur": implication.crise.name},
        {"libelle": "Sur quels besoins", "valeur": themes},
        {"libelle": "Comment les joindre",
         "valeur": " · ".join(filter(None, [institution.telephone, institution.email]))
                   or "Aucune coordonnée renseignée"},
        {"libelle": "Ce qui est attendu de vous", "valeur": attendu},
    ]
    # Venue hors de son périmètre d'intervention, à titre exceptionnel (16/12/2026).
    from .models import Mobilisation, STATUTS_MOBILISATION_OUVERTS
    exceptionnelle = Mobilisation.objects.filter(
        institution=institution, crise=implication.crise, statut__in=STATUTS_MOBILISATION_OUVERTS,
        hors_perimetre=True).first()
    if exceptionnelle is not None:
        details.insert(1, {"libelle": "Hors de son périmètre habituel",
                           "valeur": f"À titre exceptionnel. Motif : {exceptionnelle.motif_hors_perimetre}"})
    if implication.commentaire:
        details.insert(5, {"libelle": "Ce qu'ils proposent", "valeur": implication.commentaire})
    if implication.aides_proposees:
        from .aides_renfort import libelles
        details.insert(5, {"libelle": "Ce qu'ils mettent à disposition",
                           "valeur": " · ".join(libelles(implication.aides_proposees))})

    for user in _regulateurs_aut_locale_de_la_crise(implication.crise):
        Notification.objects.create(
            utilisateur=user, titre=titre, message=message, environment=implication.environment,
            crise=implication.crise, details=details,
            lien=f"/admin/crises?id={implication.crise_id}",
            lien_libelle="Ouvrir la crise",
        )
        if user.email:
            try:
                send_mail_env_aware(
                    request, subject=titre, message=message, from_email=None,
                    recipient_list=[user.email], fail_silently=True,
                )
            except Exception as e:
                print(f"Erreur envoi email validation implication : {e}")


def _nommer_communes(codes) -> list:
    """[{code, nom}] pour des codes INSEE — un code nu n'est pas lisible dans une trace."""
    from .zone_scoping import _nommer
    return _nommer(set(codes)) if codes else []


def _notifier_verdict_implication(request, implication, valide: bool, resume: str = ""):
    """Angle mort relevé en audit : l'institution déclarante était notifiée à la soumission
    (_notifier_demande_validation_implication) mais jamais du verdict — elle devait revenir
    vérifier elle-même. Notifie chaque contact actif de l'institution déclarante."""
    verbe = "validée" if valide else "refusée"
    titre = f"Votre déclaration acteur sur « {implication.crise.name} » a été {verbe}"
    message = (
        f"La déclaration acteur opérationnel de {implication.institution.nom} sur la crise "
        f"« {implication.crise.name} » a été {verbe} par un régulateur."
    )
    if resume:
        # Commune par commune : « validée » ne dit plus où, et c'est la seule chose utile.
        message = (
            f"Déclaration de {implication.institution.nom} sur la crise "
            f"« {implication.crise.name} » : {resume}."
        )
    contacts = ContactInstitution.objects.filter(institution=implication.institution, actif=True)
    # Dans une association, le bureau seul : c'est lui qui valide le départ. Annoncer l'accord à
    # tous les membres les ferait partir avant l'ordre (31/12/2026).
    if not _institution_est_publique(implication.institution) and contacts.filter(membre_bureau=True).exists():
        contacts = contacts.filter(membre_bureau=True)
    destinataires = User.objects.filter(id__in=contacts.values_list('utilisateur_id', flat=True))
    for user in destinataires:
        Notification.objects.create(
            utilisateur=user, titre=titre, message=message, environment=implication.environment,
            crise=implication.crise,
        )
        if user.email:
            try:
                send_mail_env_aware(
                    request, subject=titre, message=message, from_email=None,
                    recipient_list=[user.email], fail_silently=True,
                )
            except Exception as e:
                print(f"Erreur envoi email verdict implication : {e}")


def _etendre_zone_crise_pour_implication(implication, partielle=False):
    """Décision utilisateur du 2026-09-18 : une commune/EPCI qui se raccroche à une crise
    (IMPLIQUE ou ACTEUR, quel que soit le sens du changement — se déclarer directement, ou
    passer d'ACTEUR à IMPLIQUE) doit voir la zone de la crise s'étirer automatiquement sur son
    propre territoire, sans geste manuel supplémentaire côté régulateur.

    Ne fait qu'étendre `Crisis.zone_communes` (le champ réellement utilisé par le scoping zone
    ailleurs dans l'app, ex. SatelliteViewSet.supervision) — ne recalcule PAS `zone_secteurs`
    (le polygone affiché sur la carte, composé côté frontend depuis les contours officiels
    geo.api.gouv.fr, voir la docstring de Crisis.zone_departements) : porter ce calcul
    géométrique en Python aurait dupliqué une logique déjà éprouvée côté client pour un gain
    incertain. Le prochain geste de recalcul de zone côté frontend (crises.component.ts)
    reprendra automatiquement ce commune_code, déjà présent dans la liste. Idempotent — appelée
    depuis perform_create/valider/perform_update, ne fait rien si déjà à jour."""
    if implication.statut != StatutImplication.VALIDEE:
        return
    # En renfort, la collectivité vient aider AILLEURS : sa propre commune n'est pas touchée,
    # et l'ajouter à la zone de la crise la déclarerait sinistrée (17/11/2026).
    if implication.renfort:
        return
    # Une association acceptée vient aider : le siège de l'association n'est pas sinistré pour
    # autant (15/12/2026). Seules les collectivités publiques étendent la zone.
    if not _institution_est_publique(implication.institution):
        return
    commune_code = implication.institution.commune_code
    if not commune_code:
        return

    # `partielle` : la commune a choisi de n'entrer que par une zone qu'elle dessinera. Son
    # code est inscrit quand même (il porte les droits), sans son contour entier. Le premier
    # contributeur fait foi : une commune déjà présente n'est pas réattribuée.
    from . import zones_crise
    zones_crise.marquer_commune(
        implication.crise, commune_code, implication.institution, implication.environment,
        partielle=partielle,
    )


def _resume_reglage(implication, code) -> str:
    """« thèmes : Évacuation, Hébergement ; gestion déléguée ; secteur : Bourg »."""
    from . import accords_communes
    acceptes = accords_communes.themes_acceptes(implication, code)
    noms = sorted(Besoin.objects.filter(id__in=acceptes).values_list("nom", flat=True)) if acceptes else []
    morceaux = [f"thèmes : {', '.join(noms)}" if noms else ""]
    if accords_communes.mode(implication, code) == accords_communes.GESTION:
        morceaux.append("gestion du secteur déléguée")
    secteur = accords_communes.zone(implication, code)
    if secteur is not None:
        morceaux.append(f"secteur : {secteur.nom}")
    return " ; ".join(m for m in morceaux if m)


def _reprendre_accord(request, implication, data, *, contexte, apres):
    """La relève (31/12/2026) : l'association rentrée revient sous l'accord que les communes lui
    ont donné. Rien ne s'élargit : un besoin nouveau attend le oui de chaque mairie, une commune
    qui a refusé ou n'a pas répondu garde sa position, les secteurs ne changent pas."""
    from . import accords_communes, aides_renfort, mobilisations
    from .notifications_application import prevenir, titre_de_crise

    try:
        aides = aides_renfort.nettoyer(data.get("aides"))
    except ValueError as erreur:
        return Response({"error": str(erreur)}, status=status.HTTP_400_BAD_REQUEST)
    accords_communes.figer_themes(implication)
    implication.themes.set(Besoin.objects.filter(pk__in=data.get("themes") or []))
    champs = []
    if aides:
        implication.aides_proposees = aides
        champs.append("aides_proposees")
    if (data.get("message") or "").strip():
        implication.commentaire = data["message"].strip()
        champs.append("commentaire")
    if champs:
        implication.save(update_fields=champs)
    apres(implication)

    crise, institution = implication.crise, implication.institution
    codes = ["*"] if accords_communes.toute_la_crise(implication) else list(implication.communes or [])
    en_attente = {t for c in codes for t in accords_communes.themes_en_attente(implication, c)}
    nouveaux = sorted(Besoin.objects.filter(pk__in=en_attente).values_list("nom", flat=True))
    ou = "toute la crise" if codes == ["*"] else ", ".join(c["nom"] for c in _nommer_communes(codes))
    corps = f"{institution.nom} prépare une relève, sous l'accord déjà donné ({ou})."
    corps += (f" Besoins nouveaux, qui attendent votre accord : {', '.join(nouveaux)}." if nouveaux
              else " Rien à valider de votre part.")
    audit_log(request=request, action_code="MODIFICATION", objet_type="ImplicationInstitution",
              objet_id=implication.id, crise=crise,
              commentaire=f"Relève de {institution.nom} sous l'accord existant ({ou})"
                          + (f" ; besoins à valider : {', '.join(nouveaux)}" if nouveaux else ""))
    destinataires = list(_regulateurs_aut_locale_de_la_crise(crise).exclude(pk=request.user.pk))

    def prevenir_les_mairies():
        for user in destinataires:
            prevenir(user, titre_de_crise(f"Relève de {institution.nom} — {crise.name}", crise), corps,
                     lien=f"/admin/crises?id={crise.pk}", institution=institution, crise=crise,
                     environment=implication.environment)
    transaction.on_commit(prevenir_les_mairies, robust=True)
    return Response(
        ImplicationInstitutionSerializer(implication, context=contexte or {"request": request}).data,
        status=status.HTTP_200_OK,
    )


def proposer_aide_pour(request, crise, institution, data, *, contexte=None, apres=None):
    """« Nous proposons notre aide sur cette crise », une fois l'appelant reconnu (droits et
    étendue vérifiés par l'appelant). Partagé par `CrisisViewSet.proposer_aide` et la
    mobilisation d'une association (core/views_mobilisations.py), qui passe ses équipes et son
    matériel dans `data` et se rattache la proposition par `apres`."""
    existante = ImplicationInstitution.objects.filter(
        crise=crise, institution=institution, actif=True,
        type_implication=TypeImplication.ACTEUR,
    ).first()
    from . import mobilisations
    if existante is not None and apres is not None and mobilisations.accord_reutilisable(existante):
        return _reprendre_accord(request, existante, data, contexte=contexte, apres=apres)
    if existante is not None:
        etats = {
            StatutImplication.EN_ATTENTE: "Votre proposition a déjà été transmise et "
                                          "attend la réponse de la collectivité.",
            StatutImplication.VALIDEE: "Votre institution est déjà acteur sur cette crise.",
            StatutImplication.REFUSEE: "Une proposition précédente a été refusée pour "
                                       "cette crise. Prenez contact avec la collectivité "
                                       "avant d'en déposer une nouvelle.",
        }
        return Response({"error": etats.get(existante.statut, "Proposition déjà déposée."),
                         "statut": existante.statut},
                        status=status.HTTP_409_CONFLICT)

    from . import aides_renfort
    try:
        aides = aides_renfort.nettoyer(data.get("aides"))
    except ValueError as erreur:
        return Response({"error": str(erreur)}, status=status.HTTP_400_BAD_REQUEST)

    try:
        materiel = aides_renfort.nettoyer_materiel(data.get("materiel"))
    except ValueError as erreur:
        return Response({"error": str(erreur)}, status=status.HTTP_400_BAD_REQUEST)
    # Les équipes que l'association engage : rattachées à la crise quand une mairie l'accepte.
    equipes = list(Team.objects.filter(pk__in=[e for e in (data.get("equipes") or []) if e])
                   .filter(Q(institution=institution) | Q(institution_delegataire=institution)))
    if len(equipes) != len(set(e for e in (data.get("equipes") or []) if e)):
        return Response({"error": "Seules les équipes de votre institution peuvent être engagées."},
                        status=status.HTTP_400_BAD_REQUEST)

    themes = data.get("themes") or []
    if not themes and not aides:
        return Response(
            {"error": "Indiquez au moins un besoin sur lequel vous pouvez intervenir : "
                      "c'est ce qui permet à la collectivité de savoir ce que vous "
                      "apportez."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    statut = (StatutImplication.VALIDEE if _institution_est_publique(institution)
              else StatutImplication.EN_ATTENTE)
    # Une commune qui dit AVEC QUOI elle aide vient en renfort (17/11/2026) : elle n'est
    # pas sinistrée, sa commune n'entre pas dans la zone, et chaque commune d'accueil donne
    # son accord. Sans aides nommées, l'ancien geste garde son sens d'origine.
    type_code = (getattr(institution.type, "code", "") or "").upper()
    renfort = bool(aides) and type_code in ("MAIRIE", "EPCI")
    # Une collectivité sans rapport de territoire avec la crise vient toujours en renfort
    # (22/12/2026), qu'elle ait nommé ses aides ou non.
    if _institution_est_publique(institution) and role_crise.loin_de_la_crise(crise, institution):
        renfort = True
    communes = []
    if renfort:
        statut = StatutImplication.EN_ATTENTE
        if institution.commune_code and institution.commune_code in (crise.zone_communes or []):
            statut, communes = StatutImplication.VALIDEE, [institution.commune_code]
    implication = ImplicationInstitution.objects.create(
        crise=crise, institution=institution, utilisateur=request.user,
        type_implication=TypeImplication.ACTEUR, statut=statut,
        commentaire=(data.get("message") or "").strip() or None,
        environment=get_active_environment(request),
        renfort=renfort, communes=communes, aides_proposees=aides, materiel_engage=materiel,
    )
    implication.themes.set(Besoin.objects.filter(pk__in=themes))
    implication.equipes_engagees.set(equipes)
    _etendre_zone_crise_pour_implication(implication)
    # Dans les deux cas : une collectivité qui engage ses moyens est l'information la
    # plus utile de la journée pour celles qui pilotent, même si aucune validation n'est
    # requise (demande du 12/11/2026).
    _notifier_demande_validation_implication(request, implication)

    audit_log(
        request=request, action_code="CREATION",
        objet_type="ImplicationInstitution", objet_id=implication.id, crise=crise,
        commentaire=(f"{institution.nom} propose son aide sur « {crise.name} »"
                     + (" (en attente de validation)"
                        if statut == StatutImplication.EN_ATTENTE else "")),
    )
    if apres is not None:
        apres(implication)
    return Response(
        ImplicationInstitutionSerializer(implication, context=contexte or {"request": request}).data,
        status=status.HTTP_201_CREATED,
    )


def _engager_equipes(request, implication):
    """Une fois l'association acceptée, ses équipes engagées sont rattachées à la crise, avec
    leurs spécialités (AffectationCompetence) : c'est ce qui les fait suggérer sur les dossiers."""
    if implication.statut != StatutImplication.VALIDEE:
        return 0
    # Issue d'une mobilisation : rien ne part avant la validation par le bureau (15/12/2026).
    from .mobilisations import doit_attendre_le_bureau
    if doit_attendre_le_bureau(implication):
        return 0
    crise = implication.crise
    rattachees = 0
    for team in implication.equipes_engagees.all():
        if implication.institution_id not in (team.institution_id, team.institution_delegataire_id):
            continue
        if team.assigned_crises.filter(pk=crise.pk).exists():
            continue
        _rattacher_equipe_a_crise(team, crise, exiger=False)
        if not team.assigned_crises.filter(pk=crise.pk).exists():
            continue   # implication d'avant le 15/12, jamais acceptée par une mairie
        affecter_competences_aux_crises(team, request)
        _notifier_membres_equipe(
            request, team, "Équipe engagée sur une crise",
            f"Votre association a été acceptée sur la crise « {crise.name} » : votre équipe y est rattachée.",
        )
        rattachees += 1
    return rattachees


class ImplicationInstitutionViewSet(
    EnvironmentScopedViewSetMixin, viewsets.ModelViewSet
):
    """Rattachement d'une institution à une crise : impliquée et/ou acteur opérationnel."""

    # responsable_nom/themes_libelles déréférencent responsable (FK) et themes (M2M), absents
    # du select_related/prefetch_related existant.
    queryset = ImplicationInstitution.objects.select_related(
        "institution", "crise", "utilisateur", "responsable"
    ).prefetch_related("themes").all()
    serializer_class = ImplicationInstitutionSerializer
    filterset_fields = ["crise", "institution", "type_implication", "actif"]

    def get_permissions(self):
        if self.action in ("create", "valider", "refuser", "decider", "regler"):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        """15/12/2026 : toutes les implications de toutes les crises étaient lisibles par tout
        compte connecté (responsables, commentaires, aides). On voit désormais celles de ses
        institutions, et toutes celles d'une crise dont on est membre (core/role_crise.py)."""
        from . import role_crise
        qs = super().get_queryset()
        if get_effective_role(self.request) == UserRole.ADMINISTRATOR:
            return qs
        miennes = role_crise.institutions_de(self.request)
        filtre = Q(institution_id__in=miennes)
        # Une déclaration précise (valider, refuser, décider, régler…) : lisible par tout membre
        # de sa crise, dont la mairie touchée qui ne s'est pas déclarée (règle du 17/11/2026 :
        # elle décide chez elle sans s'être déclarée). Chaque action vérifie ensuite ses droits.
        pk = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
        if pk:
            try:
                objet = ImplicationInstitution.objects.select_related("crise").filter(pk=uuid.UUID(str(pk))).first()
            except ValueError:
                objet = None
            if objet is not None and role_crise.est_membre(self.request, objet.crise):
                return qs
        crise_id = self.request.query_params.get("crise")
        if crise_id:
            try:
                crise = Crisis.objects.filter(pk=uuid.UUID(str(crise_id))).first()
            except ValueError:
                crise = None
            if crise is not None and role_crise.est_membre(self.request, crise):
                return qs
        else:
            crises = set(ImplicationInstitution.objects.filter(
                institution_id__in=miennes, actif=True, statut=StatutImplication.VALIDEE,
            ).values_list("crise_id", flat=True)) | set(Crisis.objects.filter(
                author=self.request.user).values_list("id", flat=True))
            filtre |= Q(crise_id__in=crises)
        return qs.filter(filtre)

    def perform_create(self, serializer):
        institution = serializer.validated_data.get("institution")

        is_own_institution = ContactInstitution.objects.filter(
            utilisateur=self.request.user, institution=institution, actif=True
        ).exists()
        if not is_own_institution and not administre(self.request, institution):
            raise PermissionDenied(
                "Vous ne pouvez déclarer une implication que pour une institution à laquelle vous êtes rattaché."
            )
        # Une crise n'existe que dans sa zone : on ne déclare pas depuis la formation une
        # institution sur une vraie crise, ni l'inverse (22/12/2026).
        crise_declaree = serializer.validated_data.get("crise")
        if crise_declaree is not None and crise_declaree.environment != get_active_environment(self.request):
            raise ValidationError({"crise": "Cette crise n'appartient pas à la zone où vous travaillez."})

        responsable_email = serializer.validated_data.pop("responsable_email", "")
        responsable = serializer.validated_data.get("responsable")
        responsable_id = responsable.pk if responsable else None

        # Une institution privée n'est jamais « impliquée » d'office (15/12/2026) : c'était la
        # porte d'une implication validée sans l'accord de personne, qui donnait ensuite la main
        # sur la crise. Elle propose son aide, et les mairies acceptent.
        if serializer.validated_data.get("type_implication") == TypeImplication.IMPLIQUE \
                and not _institution_est_publique(institution):
            raise ValidationError({"type_implication": (
                "Une association ou une entreprise n'est pas « impliquée » sur une crise : "
                "proposez votre aide, et chaque commune concernée l'acceptera.")})

        # Une institution privée (association, entreprise, AASC — voir InstitutionType.est_public)
        # qui se déclare acteur opérationnel reste en attente jusqu'à validation par un
        # régulateur AUT_LOCALE de la crise : c'est le mandat légal exigé d'une association
        # n'intervenant pas sur délégation d'une collectivité. IMPLIQUE et ACTEUR déclaré par une
        # institution publique restent auto-validés (statut VALIDEE, valeur par défaut du modèle).
        type_implication = serializer.validated_data.get("type_implication")
        if type_implication == TypeImplication.ACTEUR and not serializer.validated_data.get("themes"):
            raise ValidationError({"themes": "Déclarez au moins un thème à l'écoute pour devenir acteur opérationnel sur cette crise."})

        territoire_partiel = bool(serializer.validated_data.pop("territoire_partiel", False))
        statut = StatutImplication.VALIDEE
        renfort = bool(serializer.validated_data.get("renfort")) and type_implication == TypeImplication.ACTEUR
        communes = []
        # Une collectivité sans rapport de territoire avec la crise (ni chez elle, ni son
        # département, ni un département voisin) ne s'y déclare pas d'office (22/12/2026) :
        # elle n'est pas sinistrée, elle vient en renfort, avec l'accord des communes.
        crise_visee = serializer.validated_data.get("crise")
        loin = bool(crise_visee and _institution_est_publique(institution)
                    and role_crise.loin_de_la_crise(crise_visee, institution))
        if loin and type_implication != TypeImplication.ACTEUR:
            raise ValidationError({"type_implication": (
                "Cette crise n'est ni sur votre territoire ni dans un département voisin : votre "
                "collectivité n'y est pas sinistrée. Proposez votre aide en renfort ; les communes "
                "concernées vous répondront.")})
        if loin:
            renfort = True
        if type_implication == TypeImplication.ACTEUR and (
            renfort or not _institution_est_publique(institution)
        ):
            statut = StatutImplication.EN_ATTENTE
            # Une collectivité en renfort n'a pas à s'accepter elle-même là où elle est chez
            # elle : si sa commune fait déjà partie de la crise, elle y est acquise.
            crise = serializer.validated_data.get("crise")
            chez_elle = institution.commune_code if renfort else None
            if chez_elle and chez_elle in (crise.zone_communes or []):
                statut, communes = StatutImplication.VALIDEE, [chez_elle]

        # Le responsable n'est désigné que pour une déclaration acquise : nommé sur une
        # proposition en attente, il recevait des droits avant l'accord des mairies.
        resolved_responsable, invited = None, False
        if statut == StatutImplication.VALIDEE and (responsable_id or responsable_email):
            resolved_responsable, invited = resolve_or_invite_responsable(
                responsable_id, responsable_email, institution, self.request
            )

        implication = serializer.save(
            utilisateur=self.request.user, responsable=resolved_responsable,
            environment=get_active_environment(self.request), statut=statut,
            renfort=renfort, communes=communes, communes_refusees=[],
        )
        _etendre_zone_crise_pour_implication(implication, partielle=territoire_partiel)
        if statut == StatutImplication.VALIDEE and type_implication == TypeImplication.ACTEUR and not renfort \
                and _institution_est_publique(institution):
            _accueillir_collectivite(self.request, implication)

        if invited:
            send_crisis_regulateur_invite_email(self.request, resolved_responsable, implication.crise, institution)

        if type_implication == TypeImplication.ACTEUR:
            # Notifiée qu'elle soit en attente ou acquise : voir
            # _notifier_demande_validation_implication.
            _notifier_demande_validation_implication(self.request, implication)

        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="ImplicationInstitution",
            objet_id=implication.id,
            crise=implication.crise,
            commentaire=(
                f"{implication.institution.nom} déclarée "
                f"{implication.get_type_implication_display().lower()} sur la crise {implication.crise.name}"
                + (" (en attente de validation)" if statut == StatutImplication.EN_ATTENTE else "")
            ),
        )

    @action(detail=True, methods=['get'], url_path='zone-delegable')
    def zone_delegable(self, request, pk=None):
        """Les communes de la crise que l'appelant peut accorder, pour alimenter les cases à
        cocher de l'acceptation.

        Servi par le serveur et jamais déduit côté écran : la liste EST la règle d'accès, et un
        navigateur qui la recalculerait pourrait proposer de donner ce qu'on ne détient pas."""
        from .vulnerabilites import NOM_COMPETENCE_VULNERABILITES  # noqa: F401  (lisibilité)
        from .zone_scoping import communes_delegables

        from . import accords_communes

        implication = self.get_object()
        communes = communes_delegables(request, implication.crise)
        mien = accords_communes.a_decider_par(request, implication)
        return Response({
            # Commune par commune, ce qu'il en est déjà : la fenêtre montre à une mairie sa
            # propre réponse, pas celle de ses voisines.
            "en_attente": mien["en_attente"],
            "refusees": mien["refusees"],
            "communes": communes,
            # « Toute la crise » n'est proposable qu'à qui la couvre entièrement — un conseil
            # départemental, typiquement. Une commune ne verra donc pas ce raccourci.
            "couvre_toute_la_crise": self._decide_pour_toute_la_crise(request, implication.crise) and (
                len(communes) == len([c for c in (implication.crise.zone_communes or []) if c])
                and len(communes) > 0
            ),
            "deja_accordees": mien["acceptees"],
        })

    @staticmethod
    def _decide_pour_toute_la_crise(request, crise) -> bool:
        """Accorder « toute la crise » vaut aussi pour les communes qui la rejoindront : sur une crise
        départementale ou plus, il faut en couvrir tous les départements (02/01/2027)."""
        from .territoire_crise import couvre_toute_la_crise
        return not crise.zone_departements or couvre_toute_la_crise(request, crise)

    def _autorite_sur(self, request, implication):
        """Les communes de la crise sur lesquelles l'appelant décide, ou PermissionDenied.

        Deux portes : être régulateur d'une collectivité déjà impliquée sur la crise (la règle
        d'origine), ou être une autorité locale dont le territoire est dans la zone — une
        mairie touchée n'a pas à s'être déclarée pour dire qui intervient chez elle."""
        from .zone_scoping import communes_delegables

        siennes = [c["code"] for c in communes_delegables(request, implication.crise)]
        regulateur = is_regulateur_aut_locale_de_la_crise(request, implication.crise)
        chez_elle = bool(siennes) and get_effective_role(request) == UserRole.LOCAL_AUTHORITY
        if not (regulateur or chez_elle):
            raise PermissionDenied(
                "Seul un régulateur d'une autorité locale concernée par cette crise peut "
                "accepter ou refuser cette déclaration."
            )
        return siennes

    def _lire_communes(self, request, cle, siennes):
        """Liste de codes envoyée sous `cle`, vérifiée contre l'autorité de l'appelant."""
        brutes = request.data.get(cle)
        if brutes is None:
            return None
        if not isinstance(brutes, list):
            raise ValidationError({cle: "Liste de codes commune attendue."})
        codes = sorted({str(c).strip() for c in brutes if str(c).strip()})
        hors = sorted(set(codes) - set(siennes))
        if hors:
            raise PermissionDenied(
                "Vous ne pouvez pas décider pour " + ", ".join(hors)
                + " : votre collectivité n'a pas de droits sur cette ou ces communes."
            )
        return codes

    def _decider(self, request, implication, acceptees, refusees):
        """Applique la décision d'une collectivité, la trace et prévient l'institution."""
        from . import accords_communes

        if not accords_communes.soumise_a_accord(implication):
            raise ValidationError({"statut": "Cette déclaration n'est pas en attente de validation."})
        siennes = self._autorite_sur(request, implication)
        de_la_crise = accords_communes.communes_de_la_crise(implication.crise)

        tout = False
        if acceptees is None and refusees is None:
            raise ValidationError({"communes": "Aucune décision transmise."})
        if acceptees == "miennes":
            # Accepter sans nommer de commune. Qui couvre la crise entière l'accorde en bloc ;
            # une crise sans commune nommée (déclarée au département) aussi, comme avant.
            # Une commune, elle, n'accorde qu'elle-même : avant le 17/11/2026 ce chemin lui
            # faisait accorder TOUTE la crise, voisines comprises.
            entiere = self._decide_pour_toute_la_crise(request, implication.crise)
            if not entiere and not siennes:
                raise PermissionDenied(
                    "Cette crise dépasse votre territoire : chaque commune qui la rejoint accepte l'association chez elle.")
            tout = entiere and (not de_la_crise or set(siennes) >= set(de_la_crise) or (
                not siennes and administre(request, implication)
            ))
            acceptees = siennes
        if refusees == "miennes":
            refusees = siennes if de_la_crise else []
            if not refusees and de_la_crise:
                raise PermissionDenied(
                    "Votre collectivité n'a de droits sur aucune commune de cette crise : "
                    "c'est à la collectivité concernée de répondre."
                )
        if not tout and not acceptees and not refusees and de_la_crise:
            raise PermissionDenied(
                "Votre collectivité n'a de droits sur aucune commune de cette crise : "
                "c'est à la collectivité concernée de répondre."
            )

        if not de_la_crise and not tout:
            if not self._decide_pour_toute_la_crise(request, implication.crise):
                raise PermissionDenied("Cette crise dépasse votre territoire : vous ne pouvez pas refuser pour les autres.")
            # Refus d'une crise sans commune nommée : il ne peut être qu'entier.
            if implication.statut != StatutImplication.EN_ATTENTE:
                raise ValidationError({"statut": "Cette déclaration n'est pas en attente de validation."})
            implication.statut = StatutImplication.REFUSEE
            implication.save(update_fields=["statut"])
            effet = {"acceptees": [], "retirees": [], "refus": ["toute la crise"], "tout": False}
        else:
            etait_tout = accords_communes.toute_la_crise(implication)
            effet = accords_communes.decider(
                implication, acceptees=acceptees or [], refusees=refusees or [], tout=tout,
            )
            if not (effet["acceptees"] or effet["retirees"] or effet.get("refus")) and (
                not tout or etait_tout
            ):
                raise ValidationError({"statut": "Cette déclaration a déjà reçu cette réponse."})

        # Réglages de la mairie sur ce qu'elle accepte (15/12/2026) : thèmes, mode, secteur.
        reglage = self._lire_reglage(request)
        nouvelles = ["*"] if effet["tout"] else list(effet["acceptees"])
        if nouvelles:
            accords_communes.regler(implication, nouvelles, par=request.user, **reglage)
        accords_communes.oublier(implication, list(effet["retirees"]) + list(effet.get("refus") or []))
        _engager_equipes(request, implication)
        from . import mobilisations
        if not mobilisations.doit_attendre_le_bureau(implication):
            rebrasser(implication.crise)
        mobilisations.apres_decision(request, implication, (["*"] if effet["tout"] else [])
                                     + list(effet["acceptees"]))

        _etendre_zone_crise_pour_implication(implication)
        noms = {c["code"]: c["nom"] for c in _nommer_communes(
            set(effet["acceptees"]) | set(effet["retirees"]) | set(effet.get("refus") or [])
        )}
        lisible = lambda codes: ", ".join(noms.get(c, c) for c in codes)  # noqa: E731
        morceaux = []
        if effet["tout"]:
            morceaux.append("acceptée sur toute la zone de la crise")
        elif effet["acceptees"]:
            morceaux.append(f"acceptée sur {lisible(effet['acceptees'])}")
        if effet["retirees"]:
            morceaux.append(f"accord retiré sur {lisible(effet['retirees'])}")
        if effet.get("refus"):
            morceaux.append(f"refusée sur {lisible(effet['refus'])}")
        if nouvelles:
            morceaux.append(_resume_reglage(implication, nouvelles[0]))
        resume = " ; ".join(m for m in morceaux if m)
        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="ImplicationInstitution",
            objet_id=implication.id,
            crise=implication.crise,
            # La zone dans la trace : « qui a donné quoi, sur quel territoire » est la
            # question qu'on se pose après coup, pas « qui a validé ».
            commentaire=(
                f"Déclaration acteur de {implication.institution.nom} {resume} "
                f"par {request.user.email}."
            ),
        )
        _notifier_verdict_implication(
            request, implication, valide=bool(effet["tout"] or effet["acceptees"]), resume=resume,
        )
        return Response(self.get_serializer(implication).data)

    def _lire_reglage(self, request) -> dict:
        """Thèmes acceptés, mode et secteur envoyés avec une décision. Rien d'envoyé : tous les
        thèmes proposés, la mairie régule, toute la commune."""
        from . import accords_communes, role_crise
        reglage = {}
        themes = request.data.get("themes")
        if themes is not None:
            if not isinstance(themes, list):
                raise ValidationError({"themes": "Liste de thèmes attendue."})
            reglage["themes"] = [str(t) for t in themes]
        mode = request.data.get("mode")
        if mode is not None:
            if mode not in accords_communes.MODES:
                raise ValidationError({"mode": "AFFECTATION ou GESTION."})
            reglage["mode_choisi"] = mode
        if "zone" in request.data:
            zone_id = request.data.get("zone") or None
            if zone_id and not Zone.objects.filter(
                    pk=zone_id, institution_id__in=role_crise.institutions_de(request)).exists():
                raise ValidationError({"zone": "Ce secteur n'est pas une zone de votre collectivité."})
            reglage["zone_id"] = zone_id
        return reglage

    @action(detail=True, methods=['post'])
    def regler(self, request, pk=None):
        """Change, après coup, ce que la mairie accorde sur ses communes déjà acceptées : thèmes
        (dont les thèmes que l'association a ajoutés depuis), mode (« nous régulons » ou
        « gestion déléguée ») et secteur. `communes` facultatif : toutes les siennes acceptées."""
        from . import accords_communes

        implication = self.get_object()
        siennes = self._autorite_sur(request, implication)
        demandees = self._lire_communes(request, 'communes', siennes)
        codes = [c for c in (demandees if demandees is not None else siennes)
                 if accords_communes.commune_acceptee(implication, c)]
        if accords_communes.toute_la_crise(implication) and "*" in (implication.accords or {}) and (
                (self._decide_pour_toute_la_crise(request, implication.crise)
                 and set(siennes) >= set(accords_communes.communes_de_la_crise(implication.crise)))
                or administre(request, implication)):
            codes = ["*"]
        if not codes:
            raise ValidationError({"communes": "Aucune de vos communes n'a accepté cette association."})
        accords_communes.regler(implication, codes, par=request.user, **self._lire_reglage(request))
        rebrasser(implication.crise)
        # Une relève qui n'attendait que l'accord de cette mairie sur ses nouveaux besoins.
        from . import mobilisations
        from .models import StatutMobilisation
        attendue = getattr(implication, "mobilisation", None)
        if attendue is not None and attendue.statut == StatutMobilisation.PROPOSEE:
            mobilisations.apres_decision(request, implication, codes)
        resume = _resume_reglage(implication, codes[0])
        audit_log(request=request, action_code="MODIFICATION", objet_type="ImplicationInstitution",
                  objet_id=implication.id, crise=implication.crise,
                  commentaire=f"Accord de {implication.institution.nom} réglé ({', '.join(codes)}) : {resume}.")
        _notifier_verdict_implication(request, implication, valide=True, resume=resume)
        return Response(self.get_serializer(implication).data)

    @action(detail=True, methods=['post'])
    def valider(self, request, pk=None):
        """Accepte une institution comme acteur, **sur les communes de l'appelant**.

        `communes` (facultatif) en choisit une partie. Chaque code est vérifié contre
        `communes_delegables` : on ne donne pas de droits sur une commune dont on n'a pas
        soi-même les droits. Sans `communes`, l'acceptation vaut pour tout ce que l'appelant
        peut accorder — la crise entière s'il la couvre, sa seule commune sinon.

        Une autre mairie de la crise peut accepter à son tour, même après la première
        (17/11/2026) : les accords s'ajoutent."""
        implication = self.get_object()
        siennes = self._autorite_sur(request, implication)
        acceptees = self._lire_communes(request, 'communes', siennes)
        return self._decider(request, implication, "miennes" if acceptees is None else acceptees, None)

    @action(detail=True, methods=['post'])
    def refuser(self, request, pk=None):
        """Refuse l'institution **sur les communes de l'appelant** — ou sur celles nommées dans
        `communes`. Retire aussi un accord déjà donné : une mairie reste maîtresse chez elle
        pendant toute la crise. Le refus d'une mairie ne ferme rien chez ses voisines."""
        implication = self.get_object()
        siennes = self._autorite_sur(request, implication)
        refusees = self._lire_communes(request, 'communes', siennes)
        return self._decider(request, implication, None, "miennes" if refusees is None else refusees)

    @action(detail=True, methods=['post'])
    def decider(self, request, pk=None):
        """Les deux à la fois, pour la fenêtre d'acceptation : `acceptees` et `refusees`."""
        implication = self.get_object()
        siennes = self._autorite_sur(request, implication)
        acceptees = self._lire_communes(request, 'acceptees', siennes) or []
        refusees = self._lire_communes(request, 'refusees', siennes) or []
        if not acceptees and not refusees:
            raise ValidationError({"communes": "Aucune décision transmise."})
        return self._decider(request, implication, acceptees, refusees)

    def perform_destroy(self, instance):
        if not self._can_manage(instance):
            raise PermissionDenied("Seul l'auteur de cette déclaration, un contact de l'institution ou un administrateur peut la retirer.")
        crise, institution, identifiant = instance.crise, instance.institution, instance.pk
        etait_acteur = instance.actif and instance.statut == StatutImplication.VALIDEE \
            and instance.type_implication == TypeImplication.ACTEUR
        instance.delete()
        rebrasser(crise)
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="ImplicationInstitution",
                  objet_id=identifiant, crise=crise,
                  commentaire=f"{institution.nom} retirée de la crise {crise.name}")
        if etait_acteur:
            from .notifications_application import prevenir
            restants = User.objects.filter(pk__in=crise.implications.filter(
                actif=True, statut=StatutImplication.VALIDEE, responsable__isnull=False,
            ).values("responsable_id")).exclude(pk=self.request.user.pk)
            for responsable in restants:
                prevenir(responsable, f"Renfort retiré : {crise.name}",
                         f"{institution.nom} n'intervient plus sur cette crise.",
                         lien=f"/admin/crises?id={crise.id}", crise=crise)

    def perform_update(self, serializer):
        # Avant ce correctif, seul `create` était restreint : n'importe quel compte
        # authentifié pouvait modifier (thèmes, commentaire, responsable...) l'implication
        # déclarée par une institution tierce.
        if not self._can_manage(serializer.instance):
            raise PermissionDenied("Seul l'auteur de cette déclaration, un contact de l'institution ou un administrateur peut la modifier.")

        # Dit à la déclaration, jamais après : c'est ce qui décide si l'accord des communes
        # est requis.
        serializer.validated_data.pop("renfort", None)
        serializer.validated_data.pop("territoire_partiel", None)
        # Figés après la déclaration (15/12/2026) : changer le type d'une implication validée
        # d'office en « acteur » donnait un mandat sur toute la crise sans accord, et changer la
        # crise ou l'institution la déplaçait ailleurs.
        for champ in ("type_implication", "crise", "institution"):
            valeur = serializer.validated_data.get(champ)
            if valeur is not None and valeur != getattr(serializer.instance, champ):
                raise ValidationError({champ: "Ne se modifie pas : retirez cette déclaration et faites-en une nouvelle."})
            serializer.validated_data.pop(champ, None)
        if serializer.instance.statut != StatutImplication.VALIDEE and serializer.validated_data.get("responsable"):
            raise ValidationError({"responsable": "Un responsable se désigne une fois la déclaration acceptée."})

        nouveau = serializer.validated_data.get("responsable")
        if nouveau is not None and nouveau.pk != serializer.instance.responsable_id and not (
                administre(self.request, serializer.instance) or ContactInstitution.objects.filter(
                    utilisateur=nouveau, institution=serializer.instance.institution, actif=True).exists()):
            raise ValidationError({"responsable": "Le responsable doit être rattaché à l'institution."})

        type_implication = serializer.instance.type_implication
        if type_implication == TypeImplication.ACTEUR:
            themes = serializer.validated_data.get("themes")
            a_des_themes = bool(themes) if themes is not None else serializer.instance.themes.exists()
            if not a_des_themes:
                raise ValidationError({"themes": "Déclarez au moins un thème à l'écoute pour rester acteur opérationnel sur cette crise."})

        from . import accords_communes
        en_attente_avant = {c: set(accords_communes.themes_en_attente(serializer.instance, c))
                            for c in (serializer.instance.accords or {})}
        implication = serializer.save()
        _etendre_zone_crise_pour_implication(implication)
        # Thèmes, équipes ou matériel changés par l'association (15/12/2026) : ses nouvelles
        # équipes rejoignent la crise si elle est acceptée, et les suggestions se recalculent.
        # Un thème ajouté reste en attente chez chaque mairie qui l'avait acceptée : elle est
        # prévenue.
        _engager_equipes(self.request, implication)
        rebrasser(implication.crise)
        nouveaux = {c for c in (implication.accords or {})
                    if set(accords_communes.themes_en_attente(implication, c)) - en_attente_avant.get(c, set())}
        if nouveaux:
            _notifier_demande_validation_implication(self.request, implication)
        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="ImplicationInstitution",
            objet_id=implication.id,
            crise=implication.crise,
            commentaire=f"Modification implication {implication.institution.nom} sur la crise {implication.crise.name}",
        )

    def _can_manage(self, instance: ImplicationInstitution) -> bool:
        user = self.request.user
        if administre(self.request, instance):
            return True
        # Qui engage l'institution, pas n'importe lequel de ses membres (31/12/2026) : un simple
        # adhérent changeait le responsable ou retirait l'association de la crise.
        from .campagnes_disponibilite import _pilote_toute_l_institution
        if instance.responsable_id == user.id or _pilote_toute_l_institution(user, instance.institution):
            return True
        return instance.utilisateur_id == user.id and ContactInstitution.objects.filter(
            utilisateur=user, institution=instance.institution, actif=True).exists()
