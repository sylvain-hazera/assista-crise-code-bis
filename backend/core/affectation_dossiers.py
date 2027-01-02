# Affectation des demandes et informations aux équipes, dossiers et courriels aux bénévoles.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.exceptions import PermissionDenied
from django.conf import settings
from django.db.models import F
from django.contrib.gis.db.models.functions import Distance
from .heure_locale import heure_pour
import os
from . import role_crise
import secrets
import uuid
from django.core.files.base import ContentFile
from .audit import audit_log
from .permissions import nom_affichable
from .views_socle import department_code_from_commune_code, _institution_est_publique
from .liens_comptes import build_magic_link, _vue_equipe_link
from .crypto_fields import blind_index
from .models import (
    UserRole,
    ImplicationInstitution,
    TypeImplication,
    StatutImplication,
    User,
    Crisis,
    Request,
    Information,
    Notification,
    DossierParticipant,
    DossierHistorique,
    BesoinCompetence,
    Competence,
    Dossier,
    AffectationCompetence,
    RequestTypeBesoin,
    InformationTypeBesoin,
)
from .branding import send_branded_mail_env_aware


def _comme_dossier(demande=None, information=None):
    """Une demande ou un signalement pas encore (ou déjà) en dossier, vu comme un dossier pour
    core/role_crise.peut_reguler : son dossier s'il existe, sinon un équivalent léger."""
    from types import SimpleNamespace
    existant = Dossier.objects.filter(demande=demande).first() if demande is not None else \
        Dossier.objects.filter(information=information).first()
    if existant is not None:
        return existant
    objet = demande or information
    crise = getattr(objet, 'crisis', None)
    return SimpleNamespace(crise=crise, crise_id=getattr(crise, 'pk', None), demande=demande,
                           information=information, demande_id=getattr(demande, 'pk', None),
                           information_id=getattr(information, 'pk', None), besoin_id=None)


def _exiger_regulation(request, dossier, equipe=None):
    """Affecter, transmettre ou requalifier un dossier : la collectivité qui pilote la crise, ou
    l'association à qui elle a confié la gestion du secteur, vers ses propres équipes
    (core/role_crise.peut_reguler, 15/12/2026)."""
    from . import role_crise
    if not role_crise.peut_reguler(request, dossier, equipe):
        if equipe is not None and role_crise.implications_en_gestion(request, dossier):
            raise PermissionDenied("Dans le secteur qui vous est confié, vous affectez vos propres équipes.")
        raise PermissionDenied("Ce dossier est régulé par la collectivité qui pilote la crise.")

def resolve_or_invite_demandeur(demande, request=None):
    """Résout le compte utilisateur du demandeur d'une aide pour lui permettre de suivre son
    dossier par lien magique : l'auteur de la demande s'il est authentifié, sinon un compte
    existant partageant le même email, sinon un nouveau compte créé à la volée à partir des
    coordonnées saisies dans le formulaire (`email_request`/`first_name_request`/`last_name_request`).
    Contrairement à `resolve_or_invite_responsable`, ce compte n'a besoin d'aucune étape de
    définition de mot de passe : il n'est destiné qu'à recevoir des liens de connexion magique,
    donc `enabled`/`is_active` sont activés directement.

    Retourne (user, created)."""
    if demande.author:
        return demande.author, False

    email = (demande.email_request or '').strip().lower()
    if not email:
        return None, False

    # email chiffré (voir core/crypto_fields.py) -- recherche exacte par index aveugle.
    existing = User.objects.filter(email_bidx=blind_index(email)).first()
    if existing:
        return existing, False

    user = User.objects.create_user(
        username=email,
        email=email,
        password=None,
        type=UserRole.SIMPLE_USER,
        first_name=demande.first_name_request,
        last_name=demande.last_name_request,
        enabled=True,
        is_active=True,
    )
    if request is not None:
        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="User",
            objet_id=user.id,
            commentaire=f"Compte créé pour {email} afin de suivre sa demande d'aide",
        )
    return user, True


def resolve_or_invite_benevole(offer, request=None):
    """Même principe que resolve_or_invite_demandeur, pour recruter un bénévole individuel sur
    un point depuis une offre d'aide (Offer.author si authentifié, sinon coordonnées libres
    first_name_offer/last_name_offer/email_offer). Compte activé directement (pas d'étape de
    mot de passe) : la confirmation se fait par le jeton opaque de l'affectation, pas par un
    lien magique lié au compte.

    Retourne (user, created)."""
    if offer.author:
        return offer.author, False

    email = (offer.email_offer or '').strip().lower()
    if not email:
        return None, False

    # email chiffré (voir core/crypto_fields.py) -- recherche exacte par index aveugle.
    existing = User.objects.filter(email_bidx=blind_index(email)).first()
    if existing:
        return existing, False

    user = User.objects.create_user(
        username=email,
        email=email,
        password=None,
        type=UserRole.SIMPLE_USER,
        first_name=offer.first_name_offer,
        last_name=offer.last_name_offer,
        enabled=True,
        is_active=True,
    )
    if request is not None:
        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="User",
            objet_id=user.id,
            commentaire=f"Compte créé pour {email} afin de le recruter comme bénévole sur un point",
        )
    return user, True


def send_point_volunteer_confirmation_email(request, affectation):
    """Email envoyé à un bénévole recruté individuellement sur un point (voir
    PointOperationnelViewSet.inviter_benevole) — jeton opaque, même idiome que
    Offer.deletion_token, pas besoin de compte/mot de passe pour répondre."""
    base_url = settings.SERVER_URL.rstrip('/')
    lien_oui = f"{base_url}/api/confirmer-affectation-benevole/{affectation.token_confirmation}/oui/"
    lien_non = f"{base_url}/api/confirmer-affectation-benevole/{affectation.token_confirmation}/non/"

    point = affectation.point
    responsable = point.responsable

    lignes = [
        "Bonjour,",
        "",
        f"L'équipe du point « {point.nom} » vous sollicite pour la crise « {point.crise.name} ».",
        f"Merci de confirmer votre disponibilité :",
        "",
        f"- Oui, je confirme : {lien_oui}",
        f"- Non, je ne suis pas disponible : {lien_non}",
        "",
        f"Vous êtes attendu(e) le {heure_pour(affectation.date_attendue, utilisateur=affectation.benevole)}.",
    ]

    if point.adresse:
        lignes.append(f"Adresse : {point.adresse}")

    if affectation.point_transit:
        lignes.append(
            f"Point de transit obligatoire avant de rejoindre le point (route fermée / "
            f"contrôle d'accès) : {affectation.point_transit.nom}"
            + (f" ({affectation.point_transit.adresse})" if affectation.point_transit.adresse else "")
        )

    if responsable:
        contact = responsable.email
        if responsable.phone_number:
            contact += f" / {responsable.phone_number}"
        # nom-reel-assume: corps d'email (send_branded_mail_env_aware ci-dessous)
        lignes.append(f"Responsable du point : {responsable.first_name} {responsable.last_name} ({contact})".strip())

    institution = point.equipe.institution if point.equipe else None
    lignes += ["", "{signature}"]

    send_branded_mail_env_aware(
        request, institution,
        subject=f"Confirmation de disponibilité — {point.nom}",
        message="\n".join(lignes),
        recipient_list=[affectation.benevole.email],
        fail_silently=False,
    )


def _notify_regulateurs_creneau_a_valider(affectation, request):
    """Prévient le(s) régulateur(s) du point (responsable + leader d'équipe, sans doublon)
    qu'un bénévole a répondu « oui » à une sollicitation et attend une validation avant
    confirmation définitive (voir PointOperationnelViewSet.valider_benevole). Silencieux si le
    point n'a ni responsable ni leader d'équipe joignable."""
    point = affectation.point
    destinataires = {u for u in (point.responsable, point.equipe.leader if point.equipe else None) if u}
    if not destinataires:
        return

    institution = point.equipe.institution if point.equipe else None

    def _message(nom_benevole):
        return (
            f"{nom_benevole} a confirmé sa disponibilité pour le point « {point.nom} » — "
            f"validation requise avant confirmation définitive."
        )

    # Deux textes et non un seul : la notification est AFFICHÉE dans la zone active (elle doit
    # donc être pseudonymisée en démonstration), l'email part dans une vraie boîte et doit
    # porter le vrai nom du bénévole -- sinon son destinataire ne sait pas de qui on parle.
    message_affiche = _message(
        nom_affichable(affectation.benevole, request)
        or affectation.benevole.email    # nom-reel-assume: repli sans nom, jamais atteint en DEMO
    )
    message_envoye = _message(
        f"{affectation.benevole.first_name} {affectation.benevole.last_name}".strip()   # nom-reel-assume: corps d'email
        or affectation.benevole.email
    )
    message = message_envoye
    for user in destinataires:
        Notification.objects.create(
            utilisateur=user, titre="Créneau bénévole à valider",
            message=message_affiche, environment=affectation.environment,
        )
        try:
            send_branded_mail_env_aware(
                request, institution,
                subject=f"Créneau à valider — {point.nom}",
                message=f"Bonjour {user.first_name},\n\n{message}\n\n{{signature}}",
                recipient_list=[user.email],
                fail_silently=True,
            )
        except Exception as e:
            print(f"Erreur envoi email validation créneau bénévole : {e}")


def send_benevole_validation_result_email(request, affectation, decision):
    """Email envoyé au bénévole une fois son créneau arbitré par le régulateur (voir
    PointOperationnelViewSet.valider_benevole) — deuxième et dernier email de ce flux, après
    celui de send_point_volunteer_confirmation_email."""
    point = affectation.point
    institution = point.equipe.institution if point.equipe else None
    if decision == "confirmer":
        subject = f"Créneau confirmé — {point.nom}"
        message = (
            f"Bonjour,\n\nVotre créneau sur le point « {point.nom} » du "
            f"{heure_pour(affectation.date_attendue, utilisateur=affectation.benevole)} a été validé par le "
            f"régulateur : votre participation est définitivement confirmée.\n\n"
            "{signature}"
        )
    else:
        subject = f"Créneau non retenu — {point.nom}"
        message = (
            f"Bonjour,\n\nMerci pour votre disponibilité sur le point « {point.nom} ». Le "
            f"régulateur n'a finalement pas retenu ce créneau. N'hésitez pas à consulter "
            f"d'autres opportunités sur la plateforme.\n\n{{signature}}"
        )
    try:
        send_branded_mail_env_aware(
            request, institution, subject=subject, message=message,
            recipient_list=[affectation.benevole.email], fail_silently=True,
        )
    except Exception as e:
        print(f"Erreur envoi email résultat validation créneau bénévole : {e}")


def send_engagement_confirmation_email(request, engagement):
    """Email envoyé quand une offre est affectée comme ressource à une équipe (voir
    TeamViewSet.assigner_ressource) — lien opaque vers une page frontend persistante
    (contrairement à ConfirmerAffectationBenevoleView, à sens unique) : la personne/
    l'entreprise peut y revenir à chaque étape (confirmer, signaler le départ, signaler
    l'arrivée) avec le même lien."""
    offer = engagement.offer
    destinataire = offer.author.email if offer.author_id else offer.email_offer
    if not destinataire:
        return

    base_url = settings.SERVER_URL.rstrip('/')
    lien = f"{base_url}/confirmation-ressource/{engagement.token_confirmation}"

    lignes = [
        f"Bonjour {offer.first_name_offer},",
        "",
        f"Votre offre « {offer.title} » a été affectée à l'équipe {engagement.team.name}"
        + (f" pour la mission « {engagement.team.mission_active.titre} »" if engagement.team.mission_active_id else "")
        + ".",
        "",
        "Merci de confirmer votre disponibilité, puis de signaler votre départ et votre",
        "arrivée depuis la même page, en cliquant sur ce lien à chaque étape :",
        "",
        lien,
        "",
        "{signature}",
    ]

    send_branded_mail_env_aware(
        request, engagement.team.institution,
        subject=f"Confirmez votre disponibilité — {offer.title}",
        message="\n".join(lignes),
        recipient_list=[destinataire],
        fail_silently=False,
    )


def team_zone_specificity(team, demande):
    """Score de spécificité de la couverture géographique d'une équipe pour une demande :
    plus le nombre est élevé, plus la correspondance est précise. `None` si l'équipe a
    déclaré une zone (ou retombe sur celle de la crise, voir ci-dessous) qui ne couvre pas
    la demande — dans ce cas l'équipe est exclue du matching.

    Une équipe n'ayant déclaré AUCUNE zone (departements/communes/zone_precise) retombe sur
    la zone de la crise elle-même : elle ne matche que les demandes situées dans
    `crise.zone_secteurs`, pas n'importe où en France. Avant ce correctif, l'absence de zone
    valait "disponible partout" sans distinction — trop large, une équipe non zonée
    n'intervient en pratique que sur la crise à laquelle elle est rattachée. Si la crise
    elle-même n'a pas de géométrie exploitable (zone_secteurs vide) ou que la demande n'a
    pas de coordonnées, on retombe sur l'ancien comportement (disponible) plutôt que
    d'exclure silencieusement faute de données."""
    if not (team.departements or team.communes or team.zone_precise):
        crise = demande.crisis
        commune = (demande.commune_code or '').strip()
        if crise and crise.zone_departements and team.institution_id and commune:
            # Crise départementale ou plus (02/01/2027) : chez elle, pas partout dans le pays.
            from .adhesion_association import commune_dans_etendue, soumise_a_l_etendue
            from .habitations import _institution_couvre_commune
            couvre = commune_dans_etendue if soumise_a_l_etendue(team.institution) else _institution_couvre_commune
            return 0 if couvre(team.institution, commune) else None
        if crise and demande.location:
            from . import zones_crise
            emprise = zones_crise.dessinee(crise)
            if emprise is not None:
                return 0 if emprise.contains(demande.location) else None
        return 0

    if team.zone_precise and demande.location and team.zone_precise.contains(demande.location):
        return 3

    commune_code = (demande.commune_code or '').strip()

    if team.communes and commune_code in team.communes:
        return 2

    if team.departements:
        departement = department_code_from_commune_code(commune_code)
        if departement and departement in team.departements:
            return 1

    return None


def annotate_distance_from_crisis(queryset):
    """Distance (annotée en mètres par GeoDjango) entre `location` de chaque ligne et la
    `location` de sa propre crise liée — même fonction Distance que
    PointOperationnelViewSet.candidats_benevoles, mais la référence varie par ligne (F() sur
    la jointure crisis__location) au lieu d'être un point fixe. NULL naturellement (donc
    distance_from_crisis=None) si location ou crisis absent, la jointure crisis étant déjà
    nullable côté FK — pas de traitement particulier requis ici."""
    return queryset.annotate(distance_from_crisis=Distance('location', F('crisis__location')))


STATUTS_DOSSIER_EN_ATTENTE = (Dossier.Statut.EN_ATTENTE_AFFECTATION, Dossier.Statut.EN_ATTENTE_DISTRIBUTION)


def resuggerer_dossiers(crise_id, competence_id):
    """Recalcule l'équipe SUGGÉRÉE des dossiers encore en attente de `crise` / `competence`
    (equipe posée sur un dossier en attente = simple suggestion, voir RequestViewSet.
    perform_create ; une affectation confirmée le fait passer à AFFECTE). Appelé quand les
    affectations de compétence de la crise changent : sans ça, la suggestion n'était calculée
    qu'à la création du dossier, et une équipe affectée ensuite ne profitait jamais aux dossiers
    déjà en file (22/10/2026). Renvoie le nombre de dossiers dont la suggestion a changé."""
    crise = Crisis.objects.filter(pk=crise_id).first()
    competence = Competence.objects.filter(pk=competence_id).first()
    if crise is None or competence is None:
        return 0
    modifies = 0
    dossiers = Dossier.objects.filter(
        crise=crise, competence=competence, statut__in=STATUTS_DOSSIER_EN_ATTENTE,
    ).select_related('demande', 'information')
    for dossier in dossiers:
        objet = dossier.demande or dossier.information
        if objet is None:
            continue
        equipe = meilleure_equipe_pour_competence(crise, competence, objet)
        if (equipe.id if equipe else None) != dossier.equipe_id:
            dossier.equipe = equipe
            dossier.save(update_fields=['equipe'])
            modifies += 1
    # Une équipe spécialisée arrive (« Évacuation d'équidés ») : les demandes en attente sous une
    # compétence plus générale de la même cascade lui reviennent (27/11/2026).
    from .classement import choisir, competences_pour_demande
    precises = Dossier.objects.filter(
        crise=crise, statut__in=STATUTS_DOSSIER_EN_ATTENTE, demande__isnull=False,
        demande__beneficiaire__isnull=False, competence__isnull=False,
    ).exclude(competence=competence).select_related('demande__request_type')
    for dossier in precises:
        cascade = competences_pour_demande(dossier.demande)
        if competence not in cascade or dossier.competence not in cascade:
            continue
        if cascade.index(competence) > cascade.index(dossier.competence):
            continue
        nouvelle, equipe = choisir(crise, cascade, dossier.demande)
        if equipe is not None and (nouvelle.id, equipe.id) != (dossier.competence_id, dossier.equipe_id):
            dossier.competence, dossier.equipe = nouvelle, equipe
            dossier.save(update_fields=['competence', 'equipe'])
            modifies += 1
    return modifies


def rebrasser(crise):
    """Recalcule la suggestion de tous les dossiers en attente de la crise (15/12/2026) : quand
    une mairie accepte une association, règle ses thèmes ou son secteur, ou la retire. Rien n'est
    affecté : la mairie confirme dans la cellule de crise. Rend le nombre de suggestions changées."""
    if crise is None:
        return 0
    competences = set(Dossier.objects.filter(
        crise=crise, statut__in=STATUTS_DOSSIER_EN_ATTENTE, competence__isnull=False,
    ).values_list('competence_id', flat=True))
    return sum(resuggerer_dossiers(crise.id, c) for c in competences)


def requalifier_dossiers_en_attente():
    """Dossiers encore en attente SANS compétence (créés quand leur type de demande ou de
    signalement n'était relié à aucune compétence) : compétence et besoin recalculés d'après les
    correspondances actuelles, puis équipe suggérée. Appelé quand un administrateur ajoute une
    correspondance (CorrespondanceViewSetMixin) : sans ça, seuls les dossiers créés APRÈS en
    profitaient. Renvoie le nombre de dossiers requalifiés."""
    requalifies = 0
    a_resuggerer = set()
    dossiers = Dossier.objects.filter(
        statut__in=STATUTS_DOSSIER_EN_ATTENTE, competence__isnull=True,
    ).select_related('demande', 'information')
    for dossier in dossiers:
        if dossier.demande_id:
            competence = resolve_competence_for_request(dossier.demande)
            besoin = resolve_besoin_for_request(dossier.demande)
        elif dossier.information_id:
            competence = resolve_competence_for_information(dossier.information)
            besoin = resolve_besoin_for_information(dossier.information)
        else:
            continue
        champs = []
        if competence is not None:
            dossier.competence = competence
            champs.append('competence')
        if besoin is not None and dossier.besoin_id != besoin.id:
            dossier.besoin = besoin
            champs.append('besoin')
        if champs:
            dossier.save(update_fields=champs)
            requalifies += 1
        if competence is not None:
            a_resuggerer.add((dossier.crise_id, competence.id))
    for crise_id, competence_id in a_resuggerer:
        resuggerer_dossiers(crise_id, competence_id)
    return requalifies


def apprendre_affectation(dossier, equipe, request):
    """« Le site apprend » (demande du 22/10/2026) : affecter depuis la cellule de crise un
    dossier d'une compétence à une équipe enregistre que cette équipe prend cette compétence sur
    la crise (AffectationCompetence), comme si l'utilisateur l'avait déclaré sur la page
    Affectations -- les dossiers suivants de cette compétence lui sont alors suggérés. Rien si
    le dossier n'a pas de compétence (rien à apprendre) ou si l'affectation existe déjà active.
    Renvoie {id, cree, competence_nom, equipe_nom, dossiers_resuggeres} ou None."""
    if not (dossier.competence_id and dossier.crise_id):
        return None
    affectation = AffectationCompetence.objects.filter(
        crise_id=dossier.crise_id, competence_id=dossier.competence_id, equipe=equipe,
    ).first()
    if affectation is not None and affectation.active:
        return None
    cree = affectation is None
    if cree:
        affectation = AffectationCompetence.objects.create(
            crise_id=dossier.crise_id, competence_id=dossier.competence_id, equipe=equipe,
            active=True, environment=dossier.environment,
            commentaire="Appris d'une affectation faite depuis la cellule de crise.",
        )
    else:
        affectation.active = True
        affectation.save(update_fields=['active'])
    audit_log(
        request=request, action_code="AFFECTATION", objet_type="AffectationCompetence",
        objet_id=affectation.id, crise=dossier.crise,
        commentaire=(
            f"Équipe {equipe.name} affectée à la compétence {dossier.competence.nom} sur la crise "
            f"{dossier.crise.name} (apprise du dossier {dossier.numero})"
        ),
    )
    return {
        "id": str(affectation.id), "cree": cree,
        "competence_nom": dossier.competence.nom, "equipe_nom": equipe.name,
        "dossiers_resuggeres": resuggerer_dossiers(dossier.crise_id, dossier.competence_id),
    }


def affecter_competences_aux_crises(team, request=None):
    """Tient l'invariant « une équipe a ses spécialités sur les crises où elle intervient » :
    pour chaque compétence de la fiche équipe et chaque crise à laquelle elle est affectée, crée
    l'AffectationCompetence correspondante si elle manque (24/10/2026).

    Pourquoi : `Team.competences` ne sert QU'À l'affichage de la fiche ; seule une
    AffectationCompetence est lue par meilleure_equipe_pour_competence. Cocher une spécialité sur
    la page Équipes ne produisait donc aucune suggestion, exactement comme dans le wizard avant
    correction. Centralisé ici pour couvrir d'un coup la page Équipes, le wizard et tout autre
    appelant de l'API.

    **Strictement additif.** Retirer une compétence de la fiche ne supprime JAMAIS l'affectation :
    elle a pu être posée à la main depuis la page Affectations, ou apprise d'une affectation faite
    en cellule de crise (voir apprendre_affectation) — ces deux-là ne se reflètent pas dans
    `Team.competences` et seraient perdues. La suppression reste le geste explicite de la page
    Affectations.

    Renvoie le nombre d'affectations créées."""
    crises = list(team.assigned_crises.all())
    competences = list(team.competences.all())
    if not crises or not competences:
        return 0

    creees = 0
    for crise in crises:
        for competence in competences:
            affectation, cree = AffectationCompetence.objects.get_or_create(
                crise=crise, competence=competence, equipe=team,
                defaults={"active": True, "environment": team.environment,
                          "commentaire": "Créée depuis les spécialités de la fiche équipe."},
            )
            if cree:
                creees += 1
                if request is not None:
                    audit_log(
                        request=request, action_code="AFFECTATION", objet_type="AffectationCompetence",
                        objet_id=affectation.id, crise=crise,
                        commentaire=(
                            f"Équipe {team.name} affectée à la compétence {competence.nom} sur la "
                            f"crise {crise.name} (spécialité de la fiche équipe)"
                        ),
                    )
            resuggerer_dossiers(crise.id, competence.id)
    return creees


def resolve_competence_for_request(demande, equipe=None):
    """Compétence déduite du type de demande (RequestType -> Besoin -> Competence),
    utilisée aussi bien pour le matching automatique (perform_create) que pour fiabiliser
    le rattachement d'un dossier créé manuellement (assign_team).

    Classement « quoi + pour qui » (27/11/2026) : les compétences vont de la plus précise à la
    plus générale (classement.competences_pour_demande). Avec `equipe` (affectation à la main),
    la plus précise que l'équipe tient sur la crise ; sinon la plus générale, celle que les
    régulateurs suivent."""
    from .classement import competences_pour_demande

    competences = competences_pour_demande(demande)
    if not competences:
        return None
    if equipe is not None and demande.crisis_id:
        tenues = set(AffectationCompetence.objects.filter(
            crise_id=demande.crisis_id, equipe=equipe, active=True).values_list('competence_id', flat=True))
        for competence in competences:
            if competence.id in tenues:
                return competence
    return competences[-1]


def resolve_competence_for_information(signalement):
    """Compétence déduite du type de signalement (InformationType -> Besoin -> Competence),
    mirror exact de resolve_competence_for_request -- voir InformationTypeBesoin (pont ajouté
    le 25/09 pour les thèmes à l'écoute des formulaires publics, réutilisé ici)."""
    mapping_besoin = InformationTypeBesoin.objects.filter(information_type=signalement.information_type).first()
    if not mapping_besoin:
        return None
    mapping_competence = BesoinCompetence.objects.filter(besoin=mapping_besoin.besoin).first()
    return mapping_competence.competence if mapping_competence else None


def resolve_besoin_for_request(demande):
    """Le Besoin précis (pas seulement la Competence qui en dérive, voir
    resolve_competence_for_request) -- capturé sur Dossier.besoin à la création pour classer un
    dossier ressource/matériel (Besoin.nature) sans jamais avoir à remonter depuis Competence
    (ambigu : une compétence peut être partagée par plusieurs Besoin, voir BesoinCompetence)."""
    mapping_besoin = RequestTypeBesoin.objects.filter(request_type=demande.request_type).first()
    return mapping_besoin.besoin if mapping_besoin else None


def resolve_besoin_for_information(signalement):
    """Mirror de resolve_besoin_for_request pour un signalement."""
    mapping_besoin = InformationTypeBesoin.objects.filter(information_type=signalement.information_type).first()
    return mapping_besoin.besoin if mapping_besoin else None


# Statuts d'un Dossier considérés comme "en charge active" d'une équipe -- sert à départager
# plusieurs équipes à égalité de score de zone (voir meilleure_equipe_pour_competence), pas de
# sens de compter RESOLU/CLOTURE (déjà traités) ni EN_ATTENTE_DISTRIBUTION (pas encore pris en
# charge par personne).
STATUTS_DOSSIER_CHARGE_ACTIVE = [Dossier.Statut.NOUVEAU, Dossier.Statut.AFFECTE, Dossier.Statut.EN_COURS]


def _equipe_acceptee_pour(crise, objet_localise):
    """Rend un test « cette équipe peut-elle être suggérée sur cet objet ? » (15/12/2026).

    Une équipe d'association n'est suggérée que là où une mairie a accepté son association :
    commune acceptée, thème accepté (le besoin de la demande ou du signalement) et point dans le
    secteur choisi (core/accords_communes.couvre). Avant, le routage ignorait l'acceptation : une
    équipe d'une association refusée par le maire pouvait être suggérée chez lui. Les équipes
    des collectivités publiques ne sont pas concernées."""
    from . import accords_communes

    commune = (getattr(objet_localise, 'commune_code', None) or '').strip()
    point = getattr(objet_localise, 'location', None)
    if isinstance(objet_localise, Request):
        besoin = resolve_besoin_for_request(objet_localise)
    elif isinstance(objet_localise, Information):
        besoin = resolve_besoin_for_information(objet_localise)
    else:
        besoin = None
    besoin_id = besoin.id if besoin else None
    implications = {}
    for implication in ImplicationInstitution.objects.filter(
            crise=crise, actif=True, statut=StatutImplication.VALIDEE,
            type_implication=TypeImplication.ACTEUR).select_related('institution__type'):
        implications.setdefault(implication.institution_id, []).append(implication)
    publiques = {}

    def est_publique(institution):
        if institution.pk not in publiques:
            publiques[institution.pk] = _institution_est_publique(institution)
        return publiques[institution.pk]

    def acceptee(team):
        institutions = [i for i in (team.institution, team.institution_delegataire) if i is not None]
        if not institutions or any(est_publique(i) for i in institutions):
            return True
        return any(accords_communes.couvre(impl, commune, besoin_id, point)
                   for i in institutions for impl in implications.get(i.pk, []))
    return acceptee


def meilleure_equipe_pour_competence(crise, competence, objet_localise):
    """Équipe la mieux placée pour prendre en charge `objet_localise` (Request ou Information --
    doit exposer .crisis/.location/.commune_code, voir team_zone_specificity) parmi les équipes
    affectées à `competence` sur `crise` (AffectationCompetence active). Meilleur score de zone
    (team_zone_specificity : zone précise > commune > département > secteur de la crise) ;
    parmi les équipes à égalité de score, la moins chargée (dossiers NOUVEAU/AFFECTE/EN_COURS)
    l'emporte. Si toujours à égalité (zone ET charge identiques) : None -- décision utilisateur
    du 26/09, ne jamais trancher arbitrairement, laisser le régulateur choisir à la main."""
    affectations = (
        AffectationCompetence.objects.filter(crise=crise, competence=competence, active=True)
        .select_related('equipe__institution__type', 'equipe__institution_delegataire__type')
    )

    candidats_par_score: dict = {}
    acceptee = _equipe_acceptee_pour(crise, objet_localise)
    for affectation in affectations:
        if not acceptee(affectation.equipe):
            continue
        score = team_zone_specificity(affectation.equipe, objet_localise)
        if score is not None:
            candidats_par_score.setdefault(score, []).append(affectation.equipe)

    if not candidats_par_score:
        return None

    candidats = candidats_par_score[max(candidats_par_score)]
    if len(candidats) == 1:
        return candidats[0]

    charges = {
        team.id: team.dossiers.filter(statut__in=STATUTS_DOSSIER_CHARGE_ACTIVE).count()
        for team in candidats
    }
    charge_min = min(charges.values())
    moins_charges = [t for t in candidats if charges[t.id] == charge_min]
    return moins_charges[0] if len(moins_charges) == 1 else None


def _priorite_initiale(champ_fk: str, objet) -> str:
    """Un « Danger imminent » naît urgent (décision de Sylvain du 31/12/2026)."""
    type_ = getattr(objet, "information_type", None) if champ_fk == "information" else None
    if type_ is not None and (type_.type or "").strip().lower() == "danger imminent":
        return Dossier.Priorite.URGENTE
    return Dossier.Priorite.NORMALE


def _dossier_pour_soumission(champ_fk: str, objet, crise, competence, equipe, titre, description, besoin=None):
    """Get-or-update du Dossier lié à `objet` (Request via champ_fk='demande', Information via
    'information') -- évite de créer un doublon quand une équipe est affectée explicitement
    APRÈS que perform_create ait déjà auto-créé un dossier (voir _assign_request_to_team/
    _assign_information_to_team). Retourne (dossier, cree: bool)."""
    dossier = Dossier.objects.filter(**{champ_fk: objet}).first()
    if dossier is None:
        return Dossier.objects.create(
            numero=f"DOS-{uuid.uuid4().hex[:8].upper()}",
            crise=crise, competence=competence, besoin=besoin, equipe=equipe,
            **{champ_fk: objet},
            titre=titre, description=description,
            priorite=_priorite_initiale(champ_fk, objet),
            statut=Dossier.Statut.AFFECTE if equipe else Dossier.Statut.EN_ATTENTE_AFFECTATION,
            environment=objet.environment,
        ), True

    dossier.equipe = equipe
    if not dossier.competence and competence:
        dossier.competence = competence
    if not dossier.besoin_id and besoin:
        dossier.besoin = besoin
    if equipe:
        dossier.statut = Dossier.Statut.AFFECTE
    dossier.save(update_fields=['equipe', 'competence', 'besoin', 'statut'])
    return dossier, False


def _assign_request_to_team(demande, team, request, mission=None):
    """Corps partagé par RequestViewSet.assign_team (une demande) et .bulk_assign_mission
    (plusieurs) : crée le dossier de suivi, notifie le·s régulateur·s, informe le demandeur
    par email, journalise. Retourne (outcome, dossier, regulateurs) où outcome vaut
    "already_assigned" (no-op, dossier=None), "no_crisis" (dossier=None) ou "created"."""
    _exiger_regulation(request, _comme_dossier(demande=demande), team)
    if team.assigned_requests.filter(pk=demande.pk).exists():
        return "already_assigned", None, None

    if not demande.crisis:
        return "no_crisis", None, None

    team.assigned_requests.add(demande)

    # Get-or-update plutôt que création systématique : RequestViewSet.perform_create a déjà pu
    # auto-créer ce dossier (compétence résolue, équipe éventuellement auto-suggérée) --
    # affecter explicitement une équipe ici confirme/corrige ce dossier existant au lieu d'en
    # créer un second en doublon (bug repéré le 26/09).
    dossier, cree = _dossier_pour_soumission(
        'demande', demande, demande.crisis, resolve_competence_for_request(demande, team), team,
        titre=demande.title,
        description=f"Demande affectée à l'équipe {team.name} : {demande.title}",
        besoin=resolve_besoin_for_request(demande),
    )
    if mission:
        dossier.mission = mission
        dossier.save(update_fields=['mission'])
    if not cree:
        DossierHistorique.objects.create(
            dossier=dossier, evenement=f"Équipe affectée : {team.name}", environment=dossier.environment,
        )

    demandeur, _ = resolve_or_invite_demandeur(demande, request=request)

    # Régulateur·s à notifier : ceux affectés à la compétence du dossier si elle a pu
    # être déduite, sinon (à défaut) les membres de l'équipe ayant un rôle opérationnel
    # REGULATEUR actif pour l'une des compétences de l'équipe — pour ne pas notifier
    # personne juste parce que le mapping RequestType->Besoin est absent.
    regulateurs = populate_dossier_participants_and_notify(
        dossier, demandeur=demandeur, equipe=team,
        notification_titre="Nouvelle demande affectée à votre équipe",
        notification_message=f"La demande « {demande.title} » a été affectée à l'équipe {team.name} (dossier {dossier.numero}).",
    )

    try:
        suivi_paragraph = ""
        if demandeur:
            suivi_link = build_magic_link(
                request, demandeur, "magic-login", next_url=f"/dossier-suivi/{dossier.id}",
                destinataire=demande.email_request,
            )
            suivi_paragraph = (
                f"\nVous pouvez suivre l'avancement de votre dossier, ajouter des "
                f"commentaires et des photos ici :\n{suivi_link}\n"
            )
        send_branded_mail_env_aware(
            request, team.institution,
            subject=f"Votre demande « {demande.title} » a été prise en charge",
            message=(
                f"Bonjour {demande.first_name_request},\n\n"
                f"Votre demande d'aide « {demande.title} » a été affectée à l'équipe {team.name}, "
                f"qui va la traiter (dossier {dossier.numero}).\n"
                f"{suivi_paragraph}\n"
                "{signature}"
            ),
            recipient_list=[demande.email_request],
            fail_silently=True,
        )
    except Exception as e:
        print(f"Erreur envoi email affectation demande : {e}")

    audit_log(
        request=request,
        action_code="CREATION" if cree else "MODIFICATION",
        objet_type="Dossier",
        objet_id=dossier.id,
        crise=demande.crisis,
        commentaire=(
            f"Dossier {dossier.numero} créé suite à l'affectation de la demande à {team.name}" if cree
            else f"Dossier {dossier.numero} : équipe affectée/confirmée ({team.name}) suite à l'affectation de la demande"
        ),
    )

    return "created", dossier, regulateurs


def _assign_information_to_team(signalement, team, request):
    """Corps de InformationViewSet.bulk_assign_team : crée le dossier de suivi, notifie les
    régulateurs de l'équipe et le signalant lui-même — symétrique à _assign_request_to_team.
    Pas de participant DEMANDEUR (rôle qui ne correspond pas à un simple signalement). Le mail
    au signalant peut échouer silencieusement (souvent une adresse de repli/anonyme, voir
    other-declaration-form) : ce n'est jamais bloquant. Retourne (outcome, dossier) où outcome
    vaut "already_assigned" (no-op), "no_crisis" ou "created"."""
    _exiger_regulation(request, _comme_dossier(information=signalement), team)
    if team.assigned_informations.filter(pk=signalement.pk).exists():
        return "already_assigned", None

    if not signalement.crisis:
        return "no_crisis", None

    team.assigned_informations.add(signalement)
    nouveau_membre = False
    if signalement.author_id and not team.members.filter(pk=signalement.author_id).exists():
        team.members.add(signalement.author)
        nouveau_membre = True

    # Get-or-update : InformationViewSet.perform_create a déjà pu auto-créer ce dossier (voir
    # RequestViewSet.perform_create pour le même principe côté demande) -- évite un doublon.
    dossier, cree = _dossier_pour_soumission(
        'information', signalement, signalement.crisis, resolve_competence_for_information(signalement), team,
        titre=signalement.title,
        description=f"Signalement affecté à l'équipe {team.name} : {signalement.title}",
        besoin=resolve_besoin_for_information(signalement),
    )
    if not cree:
        DossierHistorique.objects.create(
            dossier=dossier, evenement=f"Équipe affectée : {team.name}", environment=dossier.environment,
        )

    populate_dossier_participants_and_notify(
        dossier, equipe=team,
        notification_titre="Nouveau signalement affecté à votre équipe",
        notification_message=f"Le signalement « {signalement.title} » a été affecté à l'équipe {team.name} (dossier {dossier.numero}).",
    )

    audit_log(
        request=request,
        action_code="CREATION" if cree else "MODIFICATION",
        objet_type="Dossier",
        objet_id=dossier.id,
        crise=signalement.crisis,
        commentaire=(
            f"Dossier {dossier.numero} créé suite à l'affectation du signalement à {team.name}" if cree
            else f"Dossier {dossier.numero} : équipe affectée/confirmée ({team.name}) suite à l'affectation du signalement"
        ),
    )

    if signalement.email_information:
        equipe_paragraph = ""
        if nouveau_membre:
            equipe_paragraph = (
                "\nVous avez été associé(e) à l'équipe : vous pouvez consulter à tout moment "
                "sa zone, ses membres, ses missions et ses dossiers ici :\n"
                f"{_vue_equipe_link(request, team, signalement.author, signalement.email_information)}\n"
            )
        try:
            send_branded_mail_env_aware(
                request, team.institution,
                subject=f"Votre signalement « {signalement.title} » a été pris en charge",
                message=(
                    f"Bonjour {signalement.first_name_information},\n\n"
                    f"Votre signalement « {signalement.title} » a été affecté à l'équipe "
                    f"{team.name}, qui va s'en charger (dossier {dossier.numero}).\n{equipe_paragraph}\n"
                    "Merci pour votre vigilance,\n"
                    "{signature}"
                ),
                recipient_list=[signalement.email_information],
                fail_silently=True,
            )
        except Exception as e:
            print(f"Erreur envoi email prise en charge signalement : {e}")

    return "created", dossier


def _regulateurs_pour_dossier(dossier, equipe=None):
    """Régulateur·s réellement concerné·s par ce dossier (voir role_crise.regulateurs_de) : ceux
    du thème du dossier dans les institutions qui le régulent, dans sa zone ; à défaut de thème,
    les régulateurs parmi les membres de l'équipe affectée."""
    regulateurs = role_crise.regulateurs_de(dossier, equipe)
    # Personne au standard de régulation sur ce thème : le responsable de la crise est prévenu.
    return regulateurs if regulateurs.exists() else role_crise.responsables_de(dossier)


def populate_dossier_participants_and_notify(
    dossier, demandeur=None, equipe=None,
    notification_titre="Nouveau dossier à affecter",
    notification_message=None,
):
    """Peuple les DossierParticipant (demandeur, équipe, régulation) et notifie les
    régulateurs concernés d'un dossier fraîchement créé. Logique partagée entre le chemin
    automatique (perform_create) et le chemin manuel (assign_team), qui divergeaient
    jusqu'ici : l'un ajoutait l'équipe comme participants mais ne notifiait jamais de
    régulateur sur simple base de compétence, l'autre notifiait sans jamais peupler le rôle
    REGULATION ni ajouter l'équipe comme participants."""
    if demandeur:
        DossierParticipant.objects.get_or_create(
            dossier=dossier, utilisateur=demandeur, role=DossierParticipant.Role.DEMANDEUR,
            defaults={"environment": dossier.environment},
        )
        DossierHistorique.objects.create(
            dossier=dossier, auteur=demandeur, evenement="Demandeur ajouté au dossier",
            environment=dossier.environment,
        )

    if equipe:
        DossierHistorique.objects.create(
            dossier=dossier, evenement=f"Équipe affectée : {equipe.name}",
            environment=dossier.environment,
        )
        # Annoncé par radio sur le canal de l'équipe (26/11/2026) : numéro, nature, commune,
        # position — rien sur l'habitant. Voir core/annonces_radio.py.
        from .annonces_radio import annoncer_apres_validation
        annoncer_apres_validation(dossier, equipe)
        for membre in equipe.members.all():
            DossierParticipant.objects.get_or_create(
                dossier=dossier, utilisateur=membre, role=DossierParticipant.Role.EQUIPE,
                defaults={"environment": dossier.environment},
            )
            DossierHistorique.objects.create(
                dossier=dossier, auteur=membre, evenement="Intervenant ajouté au dossier",
                environment=dossier.environment,
            )

    regulateurs = _regulateurs_pour_dossier(dossier, equipe)

    for regulateur in regulateurs:
        DossierParticipant.objects.get_or_create(
            dossier=dossier, utilisateur=regulateur, role=DossierParticipant.Role.REGULATION,
            defaults={"environment": dossier.environment},
        )
        Notification.objects.create(
            utilisateur=regulateur,
            dossier=dossier,
            titre=notification_titre,
            message=notification_message or f"Le dossier {dossier.numero} ({dossier.titre}) nécessite une affectation.",
            environment=dossier.environment,
        )
        DossierHistorique.objects.create(
            dossier=dossier, auteur=regulateur,
            evenement=f"{regulateur.email} notifié en tant que régulateur",
            environment=dossier.environment,
        )

    return regulateurs


# Un régulateur en tri initial se trompe parfois de formulaire (ex: une offre de matériel
# déposée comme demande d'aide) : _transformer_soumission recrée l'objet sous le bon type en
# copiant les champs communs (contact, localisation, description si le type cible en a un,
# crise, auteur, photo), plutôt que d'obliger la personne à ressaisir. Volontairement réservé
# aux soumissions PAS ENCORE affectées (aucune équipe, aucun dossier) : au-delà, la conversion
# devrait migrer des relations (participants, historique...) que ce helper ne gère pas.
_TRANSFORM_SUFFIX = {"REQUEST": "request", "OFFER": "offer", "INFORMATION": "information"}
_TRANSFORM_TYPE_FIELD = {"REQUEST": "request_type", "OFFER": "offer_type", "INFORMATION": "information_type"}


def _transform_deja_affecte(source_kind, obj) -> bool:
    if obj.assigned_teams.exists():
        return True
    if source_kind in ("REQUEST", "INFORMATION") and obj.dossiers.exists():
        return True
    return False


def _transformer_soumission(source_obj, source_kind, target_kind, request):
    from .models import Request as RequestModel, Offer as OfferModel, Information as InformationModel
    from .models import RequestType as RequestTypeModel, OfferType as OfferTypeModel, InformationType as InformationTypeModel

    target_model = {"REQUEST": RequestModel, "OFFER": OfferModel, "INFORMATION": InformationModel}[target_kind]
    target_type_model = {"REQUEST": RequestTypeModel, "OFFER": OfferTypeModel, "INFORMATION": InformationTypeModel}[target_kind]

    source_suffix = _TRANSFORM_SUFFIX[source_kind]
    target_suffix = _TRANSFORM_SUFFIX[target_kind]

    # Type cible déduit par correspondance de libellé (ex: "Matériel" existe dans les 3
    # catalogues) — à défaut, "Autre" ; jamais bloquant si aucun des deux n'existe.
    source_type_obj = getattr(source_obj, _TRANSFORM_TYPE_FIELD[source_kind], None)
    target_type_obj = None
    if source_type_obj and source_type_obj.type:
        target_type_obj = target_type_model.objects.filter(type=source_type_obj.type).first()
    if not target_type_obj:
        target_type_obj = target_type_model.objects.filter(type="Autre").first()

    fields = {
        "title": source_obj.title,
        f"first_name_{target_suffix}": getattr(source_obj, f"first_name_{source_suffix}"),
        f"last_name_{target_suffix}": getattr(source_obj, f"last_name_{source_suffix}"),
        f"email_{target_suffix}": getattr(source_obj, f"email_{source_suffix}"),
        f"phone_{target_suffix}": getattr(source_obj, f"phone_{source_suffix}"),
        "location": source_obj.location,
        "crisis": source_obj.crisis,
        "author": source_obj.author,
        # Pas de report du statut source : NON_TRAITEE/EN_COURS/TRAITEE (demande/signalement)
        # et DISPONIBLE/INDISPONIBLE (offre) sont deux sémantiques différentes du même enum
        # partagé — le nouvel objet part sur le statut par défaut de son propre type.
        "environment": source_obj.environment,
        "deletion_token": secrets.token_urlsafe(32),
        _TRANSFORM_TYPE_FIELD[target_kind]: target_type_obj,
    }
    if hasattr(target_model, "commune_code") and hasattr(source_obj, "commune_code"):
        fields["commune_code"] = source_obj.commune_code
    if hasattr(target_model, "description"):
        fields["description"] = getattr(source_obj, "description", None)

    new_obj = target_model.objects.create(**fields)

    if source_obj.photo:
        source_obj.photo.open("rb")
        new_obj.photo.save(os.path.basename(source_obj.photo.name), ContentFile(source_obj.photo.read()), save=True)
        source_obj.photo.close()

    audit_log(
        request=request,
        action_code="CREATION",
        objet_type=target_kind.capitalize(),
        objet_id=new_obj.id,
        crise=new_obj.crisis,
        commentaire=f"{target_kind.capitalize()} créé(e) par transformation de {source_kind.capitalize()} {source_obj.id} ({source_obj.title})",
    )
    audit_log(
        request=request,
        action_code="SUPPRESSION",
        objet_type=source_kind.capitalize(),
        objet_id=source_obj.id,
        crise=source_obj.crisis,
        commentaire=f"Supprimé(e) suite à transformation en {target_kind.capitalize()} {new_obj.id}",
    )
    source_obj.delete()
    return new_obj
