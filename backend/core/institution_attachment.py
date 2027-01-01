"""Rattachement automatique d'un utilisateur à une institution (contact + rôle opérationnel).

Ces fonctions ne doivent JAMAIS être appelées avant que la possession de la boîte mail de
l'utilisateur ait été prouvée (clic sur le lien d'activation) : rattacher un compte à une
institution réelle sur la seule foi d'un email non vérifié permettrait à quiconque de se faire
passer pour un employé d'une institution (ex: une mairie, un SDIS) sans jamais recevoir ni
cliquer sur aucun email.
"""
import logging
import unicodedata

from .audit import audit_log, send_mail_logged
from .branding import branding_for_institution, send_branded_mail
from .auth_validation import InstitutionEmailValidator
from .crypto_fields import blind_index
from .heure_locale import heure_pour
from .matrix import MATRIX_SERVER_NAME
from .models import (
    AffectationRoleOperationnel,
    ContactInstitution,
    Environment,
    Institution,
    InstitutionDomaine,
    InstitutionType,
    RoleOperationnel,
    Team,
    User,
    UserRole,
)

logger = logging.getLogger(__name__)
from .permissions import get_active_environment


def get_or_create_institution_team(institution, request=None):
    """Équipe "de tête" de l'institution, nommée d'après elle (Team.name = institution.nom) --
    un seul tenant par institution : recherchée par institution+nom avant toute création,
    jamais dupliquée même si plusieurs membres se rattachent en parallèle. Demande
    utilisateur du 2026-10-08 : tout membre d'une institution doit se retrouver dans une
    équipe à son nom, pas seulement les personnes explicitement ajoutées via l'écran Équipes
    -- voir grant_institution_and_demo_access, qui appelle cette fonction pour CHAQUE
    rattachement."""
    team = Team.objects.filter(institution=institution, name=institution.nom).first()
    if team is not None:
        return team, False
    environment = get_active_environment(request) if request is not None else Environment.PROD
    team = Team.objects.create(name=institution.nom, institution=institution, environment=environment)
    if request is not None:
        audit_log(
            request=request, action_code="CREATION", objet_type="Team", objet_id=team.id,
            commentaire=f"Équipe « {institution.nom} » créée automatiquement pour l'institution",
        )
    return team, True


def _envoyer_email_acces_messagerie_equipe(user, team, request):
    """Email envoyé la première fois qu'un membre rejoint l'équipe de son institution :
    comment accéder à la messagerie de groupe (Element X + connexion SSO Assista-Crise, voir
    core/oidc.py -- aucun mot de passe Matrix séparé à retenir). Element X exige malgré tout de
    connaître l'adresse du serveur AVANT de pouvoir rediriger vers la connexion SSO : sans
    cette indication, un utilisateur qui ouvre l'app pour la première fois ne sait pas quoi
    saisir (constaté le 2026-10-08, demande explicite de l'ajouter). Jamais appelée avec
    request=None (voir grant_institution_and_demo_access) -- send_mail_logged/audit_log en
    ont besoin pour la main courante et la bascule démo.

    Branding (voir core/branding.py) : team.institution est TOUJOURS connue ici (voir
    get_or_create_institution_team, un FK non-nullable) -- seul le nom affiché dans le corps est
    personnalisé, pas l'infrastructure Matrix elle-même (un seul serveur partagé, pas un
    déploiement Matrix par partenaire, voir la mémoire de conception marque blanche)."""
    branding = branding_for_institution(team.institution)
    # Adresse à SAISIR dans Element X : celle du partenaire quand il en a une (voir
    # Institution.matrix_hostname), sinon l'adresse partagée. Ce n'est PAS le `server_name` de
    # Synapse, qui reste unique et continue de former les identifiants de comptes — c'est le
    # point d'entrée, et le proxy sert déjà les deux domaines vers le même serveur.
    adresse_serveur = team.institution.matrix_hostname or MATRIX_SERVER_NAME
    message = (
        f"Bonjour {user.first_name},\n\n"
        f"Vous avez été rattaché à l'équipe « {team.name} » sur {branding.nom_affichage}, qui dispose "
        "d'une messagerie de groupe intégrée.\n\n"
        "Pour y accéder depuis votre téléphone :\n\n"
        "1. Installez l'application Element X :\n"
        "   - Android : https://play.google.com/store/apps/details?id=io.element.android.x\n"
        "   - iPhone : https://apps.apple.com/us/app/element-x-secure-chat-call/id1631335820\n\n"
        "2. Au démarrage, choisissez \"Se connecter\", puis \"Je possède déjà un compte\", et "
        f"indiquez l'adresse de serveur suivante quand elle est demandée :\n{adresse_serveur}\n\n"
        f"3. Vous serez redirigé vers la page de connexion {branding.nom_affichage} : connectez-vous avec "
        "votre compte habituel (les mêmes identifiants que sur la plateforme).\n\n"
        "{signature}"
    )
    try:
        send_branded_mail(
            request, team.institution,
            subject=f"Accès à la messagerie de l'équipe {team.name}",
            message=message,
            recipient_list=[user.email],
            fail_silently=True,
        )
    except Exception:
        pass


def find_institution_by_known_domain(user):
    """Trouve (sans rattacher personne) l'institution propriétaire du domaine email de
    l'utilisateur, si déjà connu (InstitutionDomaine, alimenté par une précédente confirmation
    de l'annuaire)."""
    from .auth_validation import est_messagerie_publique

    domain = (user.email or '').rsplit('@', 1)[-1].strip().lower()
    # Une boîte @wanadoo.fr ne désigne aucune mairie, même si un domaine public traînait en
    # base (05/12/2026).
    if not domain or est_messagerie_publique(domain):
        return None

    institution_domaine = InstitutionDomaine.objects.filter(
        domaine__iexact=domain, valide=True
    ).select_related('institution').first()
    if not institution_domaine:
        return None

    institution = institution_domaine.institution
    # Backfill : cette institution existait déjà (domaine mis en cache par un premier membre)
    # mais n'avait pas encore de commune renseignée — ce nouveau membre peut la compléter.
    if not institution.commune_code and user.pending_commune_code:
        institution.commune_code = user.pending_commune_code
        institution.commune_nom = user.pending_commune_name or ''
        institution.save(update_fields=['commune_code', 'commune_nom'])

    return institution


def _type_institution_de_lannuaire(annuaire_match):
    """Le InstitutionType correspondant au type annoncé par l'annuaire officiel.

    Réutilise un type existant SANS tenir compte de la casse, et n'en crée un qu'en dernier
    recours, en majuscules. Ce bloc faisait auparavant un `get_or_create(code=type_code)` sur
    un code mis en minuscules, d'où un catalogue où « MAIRIE » et « mairie » cohabitaient
    (4 institutions d'un côté, 5 de l'autre au 27/10/2026), de même pour « CG » et « cg ».
    Les lectures qui gouvernent l'accès aux fonctions PCS normalisent par `.upper()`
    (`Institution.save`, `_institution_est_autorite_locale`), mais pas toutes — la commande
    `backfill_zones_mon_territoire` sautait silencieusement cinq mairies sur neuf. Mieux vaut
    ne pas fabriquer le doublon que compter sur chaque lecteur pour le rattraper.

    Un type trouvé dans l'annuaire officiel des collectivités désigne un service public réel —
    marqué public par défaut, sauf le repli « AUTRE » (annuaire muet sur le type, on ne sait
    pas)."""
    type_code = (annuaire_match.get('type_service_local') or '').strip().upper() or 'AUTRE'
    existant = InstitutionType.objects.filter(code__iexact=type_code).order_by('code').first()
    if existant is not None:
        return existant
    return InstitutionType.objects.create(
        code=type_code, libelle=type_code.replace('_', ' ').title(),
        est_public=type_code != 'AUTRE',
    )


def find_or_create_institution_from_annuaire(user, annuaire_match, request=None):
    """Trouve/crée l'institution confirmée par l'annuaire officiel et met en cache son domaine
    (InstitutionDomaine), sans rattacher personne — l'institution elle-même est réelle et
    indépendante de qui s'y rattache ensuite, contrairement au ContactInstitution/rôle de CET
    utilisateur (voir attach_user_with_role, décidé explicitement après confirmation)."""
    domain = annuaire_match.get('domain')
    nom = annuaire_match.get('nom') or domain or ''
    commune_code = (user.pending_commune_code or '').strip()
    institution_type = _type_institution_de_lannuaire(annuaire_match)

    # Le territoire AVANT le nom, et c'est tout l'enjeu : une même mairie porte des noms
    # différents selon qui l'a enregistrée. Ce bloc faisait auparavant un
    # `get_or_create(nom=nom)`, si bien que la mairie déjà connue sous « Châteauneuf-du-Faou »
    # a été recréée sous « Mairie - Châteauneuf-du-Faou » dès qu'un adjoint s'est inscrit par
    # l'annuaire (27/10/2026). Résultat : deux institutions pour une commune, les deux
    # déclarées acteur sur la même crise, deux équipes jumelles, et un agent dont le compte
    # pointait sur l'une pendant que son plan vivait sur l'autre. Une commune n'a qu'une
    # mairie : le couple (commune, type) l'identifie, son nom non.
    #
    # Volontairement limité aux institutions EN SERVICE : une collectivité délibérément
    # retirée ne doit pas être ressuscitée par l'inscription d'un inconnu. Dans ce cas, créer
    # une nouvelle institution est le comportement juste.
    institution = None
    if commune_code:
        institution = Institution.objects.filter(
            commune_code=commune_code, type__code__iexact=institution_type.code, actif=True,
        ).order_by('date_creation').first()
    retrouvee_par_territoire = institution is not None

    if institution is None:
        # Repli historique sur le nom exact : couvre les institutions sans commune renseignée
        # (associations, services de l'État) que le filtre ci-dessus ne peut pas voir.
        institution = Institution.objects.filter(nom=nom).first()

    institution_created = institution is None
    if institution_created:
        from .commune_obligatoire import refus
        if refus(institution_type, commune_code):
            # Mairie sans commune connue : rien n'est créé. La personne la choisit dans la page de
            # fin d'inscription (UserViewSet.creer_mon_institution) (31/12/2026).
            return None
        institution = Institution.objects.create(
            nom=nom, type=institution_type, email=user.email, actif=True,
            commune_code=commune_code, commune_nom=user.pending_commune_name or '',
        )
    elif retrouvee_par_territoire and request is not None and institution.nom != nom:
        # Trace délibérée : sans elle, « j'ai été rattaché à une institution qui ne porte pas
        # le nom que l'annuaire m'a montré » reste inexplicable à qui lit la main courante.
        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Institution",
            objet_id=institution.id,
            commentaire=f"Rattachement à l'institution existante « {institution.nom} » de la "
                        f"commune {commune_code} ; l'annuaire officiel la nomme « {nom} » "
                        f"(aucune seconde institution créée)",
        )
    if institution_created and request is not None:
        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="Institution",
            objet_id=institution.id,
            commentaire=f"Création institution via annuaire officiel : {institution.nom}",
        )
    # Backfill pour une institution préexistante (créée avant l'ajout de ces champs, ou par un
    # premier membre sans commune déclarée) : les champs de territoire ne sont posés qu'à la
    # création. C'est aussi ce qui permet au recoupement par (commune, type) ci-dessus de
    # fonctionner la fois suivante.
    if not institution_created and not institution.commune_code and user.pending_commune_code:
        institution.commune_code = user.pending_commune_code
        institution.commune_nom = user.pending_commune_name or ''
        institution.save(update_fields=['commune_code', 'commune_nom'])

    from .auth_validation import est_messagerie_publique
    if domain and not est_messagerie_publique(domain):
        institution_domaine, domaine_created = InstitutionDomaine.objects.get_or_create(
            institution=institution,
            domaine=domain,
            defaults={'valide': True},
        )
        if domaine_created and request is not None:
            audit_log(
                request=request,
                action_code="CREATION",
                objet_type="InstitutionDomaine",
                objet_id=institution_domaine.id,
                commentaire=f"Domaine '{domain}' confirmé via l'annuaire pour {institution.nom}",
            )

    return institution


def find_institution_for_pending_user(user, request=None):
    """Cherche l'institution correspondant aux informations déclarées à l'inscription
    (user.pending_institution_*) — cache de domaines connus, puis annuaire officiel si besoin.
    Ne rattache PAS l'utilisateur (aucun ContactInstitution/rôle créé ici) : c'est la personne,
    via un choix explicite après activation, qui confirme (voir attach_user_with_role) ou crée
    sa propre institution si rien n'est trouvé ici (voir UserViewSet.creer_mon_institution).
    Peut renvoyer None sans qu'aucune erreur ne se soit produite : signifie simplement "aucune
    correspondance", pas un échec de la recherche elle-même."""
    institution = find_institution_by_known_domain(user)

    if institution is None and user.pending_institution_name:
        valid, _message, details = InstitutionEmailValidator.validate_institution_account(
            email=user.email,
            institution_name=user.pending_institution_name or '',
            institution_type=user.pending_institution_type or '',
            commune_name=user.pending_commune_name or '',
            commune_code=user.pending_commune_code or '',
        )
        annuaire_match = (details or {}).get('annuaire') if valid else None
        if annuaire_match and annuaire_match.get('matched'):
            institution = find_or_create_institution_from_annuaire(user, annuaire_match, request)

    return institution


def grant_institution_and_demo_access(user, institution, request=None):
    """Pose User.institution (si pas déjà défini — ne bascule jamais le contexte "Vue Ma
    Collectivité" d'un compte déjà rattaché ailleurs, ex: un profil multi-institutions membre
    de plusieurs mairies) et accorde automatiquement le même rôle en zone DEMO (si aucun accès
    démo n'a déjà été réglé — manuellement ou par un rattachement précédent). Un compte
    institutionnel réel doit pouvoir essayer la démo sans dépendre d'un octroi manuel séparé par
    un administrateur (voir AuthService.canAccessDemo côté frontend).

    Ajoute aussi `user` à l'équipe "de tête" de l'institution (voir
    get_or_create_institution_team) et lui envoie, la toute première fois seulement, l'email
    d'accès à la messagerie d'équipe -- à appeler par TOUS les chemins de rattachement
    (attach_user_with_role, attach_secours_user_to_institution, resolve_or_invite_responsable,
    import CSV personnel communal, ContactInstitutionViewSet), pour qu'aucun membre
    d'institution n'y échappe.

    Ce commentaire affirmait que c'était déjà le cas : c'était faux, et c'est ce qui a rendu le
    trou invisible pendant des semaines. `ContactInstitutionViewSet.perform_create` -- le
    chemin « ajouter un contact » de l'administration, donc le plus utilisé -- créait la ligne
    sans passer ici. Toute nouvelle façon de rattacher quelqu'un doit appeler cette fonction ;
    une affirmation dans un commentaire ne remplace pas un test (voir
    tests/institutions/test_contact_institution_rattachement.py). `request` volontairement optionnel (certains appelants
    historiques n'en avaient pas besoin) mais SANS request l'email n'est pas envoyé
    (send_mail_logged/audit_log en ont besoin) -- en pratique tous les appelants réels en
    disposent (actions de vue authentifiées ou import, jamais un script sans contexte)."""
    update_fields = []
    # Réserve communale (23/11/2026, voir core/rcsc.py) : le réserviste travaille pour la mairie
    # mère, avec ses droits. Son institution de travail est donc la mairie, et son compte
    # « autorité locale » -- sauf s'il travaille déjà pour une autre institution (un membre
    # d'AASC qui rejoint aussi la réserve garde son rattachement et son rôle).
    from .rcsc import est_rcsc, mairie_d_exercice
    exercice = mairie_d_exercice(institution)
    if user.institution_id is None:
        user.institution = exercice
        update_fields.append('institution')
    if est_rcsc(institution) and exercice is not institution and user.institution_id == exercice.id \
            and user.type not in (UserRole.ADMINISTRATOR, UserRole.LOCAL_AUTHORITY):
        user.type = UserRole.LOCAL_AUTHORITY
        update_fields.append('type')
        if user.demo_role and user.demo_role != UserRole.ADMINISTRATOR:
            user.demo_role = UserRole.LOCAL_AUTHORITY
            update_fields.append('demo_role')
    if not user.demo_role:
        user.demo_role = user.type
        update_fields.append('demo_role')
    if update_fields:
        user.save(update_fields=list(dict.fromkeys(update_fields)))

    team, _ = get_or_create_institution_team(institution, request)
    if not team.members.filter(pk=user.pk).exists():
        team.members.add(user)
        if request is not None:
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Team", objet_id=team.id,
                commentaire=f"{user.email} ajouté à l'équipe « {team.name} » (rattachement institution)",
            )
            # Plus de courriel « installez Element X » : Matrix est arrêté depuis le 24/11/2026, la
            # messagerie d'équipe est dans l'application et sur le site.

    # SECTION DÉPARTEMENTALE (13/11/2026). Posée ici parce que cette fonction est le passage
    # obligé de TOUS les chemins de rattachement : la poser dans l'un d'eux reproduirait le
    # trou décrit ci-dessus, où « ajouter un contact » ne passait pas par ici.
    #
    # Best-effort et silencieux quand il n'y a pas de section, ou quand la fiche n'est pas
    # encore géocodée : l'adhésion doit aboutir, et le rattachement se rejoue au premier
    # enregistrement de la fiche.
    from .rattachement_departemental import rattacher_sans_echouer

    rattacher_sans_echouer(user, institution_ids=[institution.id], request=request)


def attach_user_with_role(user, institution, role_code, request=None, fonction='Membre', contact_principal=False,
                          accepte_par=None):
    """Rattache explicitement l'utilisateur à `institution` avec le rôle qu'il a choisi — appelé
    une fois qu'il a confirmé lui-même la correspondance proposée par
    find_institution_for_pending_user (UserViewSet.confirmer_institution), ou juste après avoir
    créé sa propre institution (UserViewSet.creer_mon_institution — `fonction`/`contact_principal`
    ajustés dans ce cas pour refléter qu'il en est le créateur). Nettoie les pending_* dans tous
    les cas. `accepte_par` : un responsable a accepté la demande et choisi le rôle
    (core/rattachements_mairie.py) ; les membres ne sont alors pas alertés d'une arrivée
    spontanée. Lève ValueError si `role_code` ne correspond à aucun RoleOperationnel connu (à
    l'appelant de traduire ça en 400)."""
    role = RoleOperationnel.objects.filter(code=role_code).first()
    if not role:
        raise ValueError(f"Rôle inconnu : {role_code}")

    contact, contact_created = _get_or_create_contact_institution(institution, user, fonction, contact_principal)
    if contact_created and request is not None:
        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="ContactInstitution",
            objet_id=contact.id,
            commentaire=f"Rattachement de {user.email} à l'institution {institution.nom} "
                        f"({'accepté par un responsable' if accepte_par else 'confirmé par l’utilisateur'})",
        )
    grant_institution_and_demo_access(user, institution, request)

    affectation, affectation_created = AffectationRoleOperationnel.objects.get_or_create(
        utilisateur=user, institution=institution, competence=None, role=role,
        defaults={'actif': True},
    )
    if affectation_created and request is not None:
        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="AffectationRoleOperationnel",
            objet_id=affectation.id,
            commentaire=f"Rôle {role.libelle} attribué à {user.email} pour {institution.nom} "
                        f"({'choisi par un responsable' if accepte_par else 'choisi par l’utilisateur'})",
        )

    _clear_pending_institution_fields(user)
    if accepte_par is None and (contact_created or affectation_created):
        _prevenir_les_membres(user, institution, role, request)
    return contact


#: Rôles dont les titulaires sont prévenus en premier qu'une personne a rejoint la collectivité.
ROLES_A_PREVENIR = ("DOS", "RAC", "RESPONSABLE", "REFERENT")


def _prevenir_les_membres(user, institution, role, request=None):
    """Une personne s'est rattachée elle-même à une collectivité, avec le rôle qu'elle a
    choisi : les membres déjà en place en sont prévenus, par email et dans l'application
    (05/12/2026). Le choix reste libre -- personne n'attend de validation -- mais une arrivée
    qui n'a rien à faire là se voit et se retire. Prévenus d'abord : les titulaires de rôles
    de direction (DOS, RAC, responsable, référent) ; s'il n'y en a pas, tous les membres.
    Ne lève jamais : un message raté ne défait pas un rattachement."""
    from django.utils import timezone

    from .models import ContactInstitution
    from .notifications_application import notifier

    try:
        affectations = AffectationRoleOperationnel.objects.filter(
            institution=institution, actif=True).exclude(utilisateur=user).select_related('utilisateur', 'role')
        dirigeants = {a.utilisateur for a in affectations if a.role and a.role.code in ROLES_A_PREVENIR}
        destinataires = dirigeants or {a.utilisateur for a in affectations} | {
            c.utilisateur for c in ContactInstitution.objects.filter(institution=institution)
            .exclude(utilisateur=user).exclude(utilisateur__isnull=True).select_related('utilisateur')}
        destinataires = [d for d in destinataires if d.is_active and d.email]
        if not destinataires:
            return 0
        qui = f"{user.first_name} {user.last_name}".strip() or user.email
        quand = heure_pour(timezone.now(), "%d/%m/%Y à %Hh%M", institution=institution)
        titre = f"{qui} a rejoint {institution.nom}"
        corps = f"{qui} ({user.email}) s'est rattaché(e) le {quand} avec le rôle « {role.libelle} »."
        for d in destinataires:
            message = (
                f"Bonjour {d.first_name},\n\n{corps}\n\n"
                "Ce rôle a été choisi par la personne elle-même lors de son inscription. Si vous ne "
                "la connaissez pas, ou si ce rôle ne lui revient pas, retirez-la ou changez son rôle "
                "depuis la liste des membres de votre collectivité, ou répondez à ce message.\n\n"
                "{signature}"
            )
            try:
                send_branded_mail(request, institution, subject=titre, message=message,
                                  recipient_list=[d.email], fail_silently=True)
            except Exception:  # noqa: BLE001
                logger.warning("Email d'arrivée non envoyé à %s", d.pk, exc_info=True)
            try:
                notifier(d, "INFORMATION", titre, corps, institution=institution)
            except Exception:  # noqa: BLE001
                logger.warning("Notification d'arrivée non déposée pour %s", d.pk, exc_info=True)
        if request is not None:
            audit_log(request=request, action_code="ENVOI_EMAIL", objet_type="Institution", objet_id=institution.id,
                      commentaire=f"Arrivée de {user.email} ({role.libelle}) signalée à "
                                  f"{len(destinataires)} membre(s) de {institution.nom}")
        return len(destinataires)
    except Exception:  # noqa: BLE001
        logger.warning("Membres de %s non prévenus d'une arrivée", institution.pk, exc_info=True)
        return 0


def _clear_pending_institution_fields(user):
    if (user.pending_institution_name or user.pending_institution_type or user.pending_commune_name
            or user.pending_commune_code or getattr(user, 'pending_institution_id', None)):
        user.pending_institution_id = None
        user.pending_institution_name = None
        user.pending_institution_type = None
        user.pending_commune_name = None
        user.pending_commune_code = None
        user.save(update_fields=[
            'pending_institution_name', 'pending_institution_type',
            'pending_commune_name', 'pending_commune_code', 'pending_institution_id',
        ])


def assign_default_institution_role(user, institution=None):
    """Affecte l'utilisateur à un rôle opérationnel par défaut au sein de l'institution
    (RESPONSABLE si elle n'a encore aucune affectation, REGULATEUR sinon), sans thème/compétence
    assigné — le choix d'une compétence arbitraire (le premier objet de la table) induisait en
    erreur silencieusement. Les thèmes réels sont précisés ensuite via l'écran dédié
    (AffectationRoleOperationnelViewSet), qui peut compléter ou dupliquer cette affectation avec
    une vraie compétence. À défaut d'institution déjà résolue, retombe sur l'ancienne heuristique
    par nom (moins fiable, conservée pour ne pas régresser les cas non couverts par l'annuaire)."""
    if institution is None:
        institution_name = (user.last_name or '').strip() or user.email

        institution_type = InstitutionType.objects.filter(code__iexact='autre').first()
        if not institution_type:
            institution_type = InstitutionType.objects.create(code='autre', libelle='Autre')

        institution, institution_created = Institution.objects.get_or_create(
            nom=institution_name,
            defaults={
                'type': institution_type, 'email': user.email, 'actif': True,
                'commune_code': user.pending_commune_code or '',
                'commune_nom': user.pending_commune_name or '',
            }
        )
        if not institution_created and not institution.commune_code and user.pending_commune_code:
            institution.commune_code = user.pending_commune_code
            institution.commune_nom = user.pending_commune_name or ''
            institution.save(update_fields=['commune_code', 'commune_nom'])

    role_code = 'RESPONSABLE' if not institution.affectations_roles.exists() else 'REGULATEUR'
    role = RoleOperationnel.objects.filter(code=role_code).first()
    if not role:
        role = RoleOperationnel.objects.create(code=role_code, libelle=role_code.title())

    AffectationRoleOperationnel.objects.get_or_create(
        utilisateur=user,
        institution=institution,
        competence=None,
        role=role,
        defaults={'actif': True}
    )


def nom_comparable(valeur):
    """Nom réduit à ce qui l'identifie : sans casse, sans accents, espaces normalisés.

    « Réserve Résilience - Casques Jaunes » et « reserve resilience -  casques jaunes » sont la
    même association ; les comparer brutalement en créait deux.

    Publique depuis le 11/11/2026 : `creer_arborescence_coordination` en a le même besoin, pour
    qu'on puisse désigner une institution sans taper ses accents (voir sa docstring)."""
    texte = unicodedata.normalize('NFD', (valeur or '').strip())
    texte = ''.join(c for c in texte if unicodedata.category(c) != 'Mn')
    return ' '.join(texte.lower().split())


#: Code de l'InstitutionType des associations agréées de sécurité civile. Comparé en
#: insensible à la casse partout : les lignes de catalogue existent en « AASC » comme en
#: « aasc » selon la façon dont elles ont été créées.
CODE_TYPE_AASC = "aasc"
#: Les institutions qui gèrent des MEMBRES comme une association (annuaire, recrutement,
#: bureau, qualifications, campagnes, fiche bénévole) : les AASC, et depuis le 23/11/2026 la
#: réserve communale (« une RCSC est une association fille d'une mairie, elle doit pouvoir
#: gérer ses membres comme les Casques jaunes gèrent les leurs », voir core/rcsc.py).
#: `trouver_aasc` et l'inscription « aasc » restent, eux, propres aux AASC.
#: Depuis le 26/11/2026, aussi les associations non agréées qui rejoignent le réseau (FCBA 33,
#: signaleurs radio) : elles gèrent leurs membres, leurs manifestations et leur bénévolat de même.
TYPES_ASSOCIATIFS = (CODE_TYPE_AASC, "rcsc", "association")


def est_type_associatif(code) -> bool:
    return (code or "").lower() in TYPES_ASSOCIATIFS


def filtre_associatif(prefixe="institution__type__code"):
    """Q() : le type de l'institution est associatif (insensible à la casse, comme ailleurs)."""
    from django.db.models import Q
    q = Q()
    for code in TYPES_ASSOCIATIFS:
        q |= Q(**{f"{prefixe}__iexact": code})
    return q


def trouver_aasc(nom_declare):
    """L'AASC déjà enregistrée qui correspond au nom déclaré, ou None.

    Volontairement SANS création (voir attach_secours_user_to_institution). La comparaison
    normalisée rattrape les variantes de casse, d'accents et d'espaces — pas un nom réellement
    différent : c'est au lien d'invitation et à la liste des associations de faire CHOISIR
    l'AASC plutôt que de la faire saisir."""
    cible = nom_comparable(nom_declare)
    if not cible:
        return None
    for institution in Institution.objects.filter(type__code__iexact=CODE_TYPE_AASC, actif=True):
        if nom_comparable(institution.nom) == cible:
            return institution
    return None


def _affecter_role(user, institution, role_code):
    """Affecte un rôle opérationnel PRÉCIS, sans l'heuristique « RESPONSABLE si personne
    d'autre, REGULATEUR sinon » d'assign_default_institution_role : pour un membre
    d'association qui vient d'être accepté, ce niveau se décide, il ne se déduit pas du hasard
    de l'ordre d'inscription."""
    role, _ = RoleOperationnel.objects.get_or_create(
        code=role_code, defaults={'libelle': role_code.title()})
    AffectationRoleOperationnel.objects.get_or_create(
        utilisateur=user, institution=institution, role=role, competence=None,
    )


def attach_secours_user_to_institution(user, request=None):
    """Rattache un compte SECOURS (Secours organisés) selon la sous-catégorie déclarée à
    l'inscription (`user.pending_institution_type`, posé par UserSerializer.create pour
    ORGANIZED_RESCUE) — à appeler uniquement à l'approbation du compte (approve_account),
    seule étape de confiance pour ce type (pas de lien magique d'activation, voir register()).

    - "aasc" : l'AASC est elle-même une institution — get-or-create par nom, comme
      assign_default_institution_role le fait déjà pour LOCAL_AUTHORITY quand aucune
      institution n'a pu être résolue, mais avec le VRAI nom déclaré (pending_institution_name)
      plutôt que le nom de famille de l'utilisateur.
    - "rcsc" : la réserve n'est pas sa propre institution, elle est rattachée à la Mairie déjà
      existante de la commune déclarée (recherche par commune_code) — jamais créée à la volée
      (une RCSC sans mairie enregistrée ne doit pas produire une fausse mairie).
    - tout autre type (ex: un agent de SDIS qui a choisi "Secours organisés" plutôt
      qu'"Institution" à l'inscription) : même résolution que le parcours Institution (domaine
      déjà connu, puis annuaire officiel, voir find_institution_for_pending_user) --
      l'approbation par un humain de confiance tient lieu ici de la confirmation explicite que
      l'utilisateur fait lui-même sur l'autre parcours. Avant ce correctif (préparation du POC
      SDIS 40, 20/10) : rien n'était rattaché ET les pending_* étaient effacés juste après --
      compte actif sans institution ni accès démo, sans plus aucune trace de ce qu'il avait
      déclaré. Sans correspondance, les pending_* sont désormais conservés pour un
      rattachement manuel.

    Retourne l'institution rattachée, ou None (aucune correspondance trouvée -- à l'appelant de
    décider quoi faire, ex: notifier pour un rattachement manuel)."""
    pending_type = (user.pending_institution_type or '').strip().lower()
    matched_institution = None

    choisie = None
    if getattr(user, 'pending_institution_id', None):
        # Choisie dans l'annuaire à l'inscription (14/12/2026) : rattachement exact.
        choisie = Institution.objects.filter(
            filtre_associatif("type__code"), pk=user.pending_institution_id, actif=True).first()

    if pending_type == 'aasc' and choisie is None:
        from .models import DemandeAdhesionAssociation, StatutAdhesionAssociation
        if DemandeAdhesionAssociation.objects.filter(
                demandeur=user, statut=StatutAdhesionAssociation.EN_ATTENTE).exists():
            # La personne inscrit SON association (fiche déposée à l'inscription) : c'est la
            # validation de la fiche par l'administrateur qui la crée et en fait le bureau
            # (adhesion_association.accepter). Rien à rattacher d'ici là.
            return None

    if pending_type == 'aasc' or choisie is not None:
        # Une AASC n'est PAS créée par la personne qui demande à la rejoindre. Ce bloc faisait
        # un `get_or_create` sur le nom saisi à l'inscription : un bénévole tapant « Casques
        # jaunes » au lieu de « Réserve Résilience - Casques Jaunes » fabriquait une seconde
        # association, s'y retrouvait « Créateur », contact principal ET responsable. Or une
        # AASC est une association AGRÉÉE de sécurité civile : son existence sur la plateforme
        # est un acte administratif, jamais l'effet d'une faute de frappe.
        #
        # Sans correspondance : on ne rattache rien et on rend None. L'appelant conserve alors
        # les `pending_*` pour un rattachement manuel (voir approve_account), exactement comme
        # pour une RCSC dont la mairie n'est pas encore enregistrée.
        matched_institution = choisie or trouver_aasc(user.pending_institution_name)
        if matched_institution is None:
            logger.warning(
                "Compte AASC approuvé sans association correspondante (%r) : rattachement "
                "manuel nécessaire", user.pending_institution_name,
            )
            return None

        contact, contact_created = _get_or_create_contact_institution(
            matched_institution, user, 'Membre',
        )
        if contact_created and request is not None:
            audit_log(
                request=request,
                action_code="CREATION",
                objet_type="ContactInstitution",
                objet_id=contact.id,
                commentaire=f"Rattachement AASC de {user.email} à {matched_institution.nom}",
            )
        grant_institution_and_demo_access(user, matched_institution, request)
        # « Intervenant » et non le défaut REGULATEUR : quelqu'un qui vient d'être accepté
        # comme membre n'est pas régulateur de crise. C'est au bureau d'élever ce niveau quand
        # la personne est formée (voir ContactInstitution.membre_bureau).
        _affecter_role(user, matched_institution, 'INTERVENANT')

    elif pending_type == 'rcsc':
        if user.pending_commune_code:
            matched_institution = Institution.objects.filter(
                type__code__iexact='mairie', commune_code=user.pending_commune_code, actif=True,
            ).exclude(environment="DEMO").first()
        if matched_institution:
            # 23/11/2026 : la RCSC est une institution fille de la mairie (core/rcsc.py). Le
            # réserviste y est rattaché ; il travaille pour la mairie, avec ses droits.
            from .rcsc import FONCTION_RESERVISTE, creer_pour
            matched_institution = creer_pour(matched_institution)
            contact, contact_created = _get_or_create_contact_institution(matched_institution, user, FONCTION_RESERVISTE)
            if contact_created and request is not None:
                audit_log(
                    request=request,
                    action_code="CREATION",
                    objet_type="ContactInstitution",
                    objet_id=contact.id,
                    commentaire=f"Rattachement RCSC de {user.email} à {matched_institution.nom}",
                )
            grant_institution_and_demo_access(user, matched_institution, request)

    else:
        matched_institution = find_institution_for_pending_user(user, request)
        if matched_institution is None:
            return None
        contact, contact_created = _get_or_create_contact_institution(matched_institution, user, 'Membre')
        if contact_created and request is not None:
            audit_log(
                request=request,
                action_code="CREATION",
                objet_type="ContactInstitution",
                objet_id=contact.id,
                commentaire=f"Rattachement de {user.email} à {matched_institution.nom} (approbation compte Secours organisés)",
            )
        grant_institution_and_demo_access(user, matched_institution, request)
        assign_default_institution_role(user, matched_institution)

    _clear_pending_institution_fields(user)
    return matched_institution


def _get_or_create_contact_institution(institution, utilisateur, fonction, contact_principal=False):
    """Équivalent de `ContactInstitution.objects.get_or_create(institution=, utilisateur=,
    defaults={...})`, mais tolérant aux doublons déjà en base (constaté le 2026-10-02 sur
    l'institution "Mairie de Tests." : un même utilisateur peut déjà avoir plusieurs
    ContactInstitution actifs pour la même institution -- pas de contrainte d'unicité sur
    (institution, utilisateur) dans le modèle, voir ContactInstitution). `get_or_create` plante
    avec MultipleObjectsReturned dès qu'un doublon préexiste ; on prend le premier trouvé plutôt
    que de faire échouer toute la déclaration d'implication pour un problème de données
    sans rapport avec la demande de l'utilisateur. `fonction`/`contact_principal` ne s'appliquent
    qu'à la création -- un contact déjà existant n'est jamais modifié ici."""
    contact = ContactInstitution.objects.filter(institution=institution, utilisateur=utilisateur).first()
    if contact is not None:
        return contact, False
    return ContactInstitution.objects.create(
        institution=institution, utilisateur=utilisateur, fonction=fonction,
        contact_principal=contact_principal, actif=True,
    ), True


def resolve_or_invite_responsable(responsable_id, responsable_email, institution, request=None):
    """Résout le responsable/régulateur déclaré pour l'implication d'une institution sur une
    crise : soit un utilisateur déjà existant désigné par id, soit une invitation par email (un
    compte inactif est créé s'il n'existe pas encore). Dans les deux cas, le rattachement à
    `institution` (ContactInstitution) est créé s'il n'existe pas déjà — désigner quelqu'un comme
    responsable pour l'institution en fait de facto un contact de celle-ci, qu'il en était déjà
    membre ou non. L'appelant (perform_create de la vue) est déjà responsable de vérifier que le
    déclarant a le droit d'agir pour `institution` (membre ou administrateur) avant d'appeler
    cette fonction : elle ne revérifie pas cette appartenance.

    Retourne (user, invited) où `invited` indique qu'un nouveau compte vient d'être créé et
    qu'un email d'activation doit être envoyé par l'appelant — ce module ignore volontairement
    `request`/`build_magic_link` (définis dans views.py) pour éviter un import circulaire ; il ne
    s'en sert que pour l'audit, comme le reste du fichier."""
    if responsable_id:
        try:
            user = User.objects.get(pk=responsable_id)
        except User.DoesNotExist:
            return None, False
        if user.type == UserRole.SIMPLE_USER:
            user.type = UserRole.REGULATEUR
            user.save(update_fields=['type'])
        contact, contact_created = _get_or_create_contact_institution(institution, user, 'Régulateur de crise')
        if contact_created and request is not None:
            audit_log(
                request=request,
                action_code="CREATION",
                objet_type="ContactInstitution",
                objet_id=contact.id,
                commentaire=f"Rattachement de {user.email} comme régulateur pour {institution.nom}",
            )
        grant_institution_and_demo_access(user, institution, request)
        return user, False

    email = (responsable_email or '').strip().lower()
    if not email:
        return None, False

    # email chiffré (voir core/crypto_fields.py) -- recherche exacte par index aveugle.
    existing = User.objects.filter(email_bidx=blind_index(email)).first()
    if existing:
        if existing.type == UserRole.SIMPLE_USER:
            existing.type = UserRole.REGULATEUR
            existing.save(update_fields=['type'])
        contact, contact_created = _get_or_create_contact_institution(institution, existing, 'Régulateur de crise')
        if contact_created and request is not None:
            audit_log(
                request=request,
                action_code="CREATION",
                objet_type="ContactInstitution",
                objet_id=contact.id,
                commentaire=f"Rattachement de {existing.email} comme régulateur pour {institution.nom}",
            )
        grant_institution_and_demo_access(existing, institution, request)
        return existing, False

    user = User.objects.create_user(
        username=email,
        email=email,
        password=None,
        type=UserRole.REGULATEUR,
        institution=institution,
        demo_role=UserRole.REGULATEUR,
        enabled=False,
        is_active=False,
    )
    ContactInstitution.objects.create(
        institution=institution, utilisateur=user,
        fonction='Régulateur de crise', actif=True,
    )
    if request is not None:
        audit_log(
            request=request,
            action_code="CREATION",
            objet_type="User",
            objet_id=user.id,
            commentaire=f"Invitation de {email} comme régulateur pour {institution.nom}",
        )
    # institution/demo_role déjà posés par create_user ci-dessus (no-op dans
    # grant_institution_and_demo_access) -- l'appel reste nécessaire pour l'ajout à l'équipe de
    # l'institution et l'email d'accès à la messagerie, comme pour tout autre rattachement.
    grant_institution_and_demo_access(user, institution, request)
    return user, True
