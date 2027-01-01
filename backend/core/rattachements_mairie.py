"""Le second agent d'une mairie déjà inscrite (31/12/2026).

Il lisait « déjà inscrite, demandez une invitation », sans savoir à qui. Il obtient maintenant une
demande en attente, qu'un responsable de cette mairie ou l'administrateur accepte ou refuse.
Rien n'est accordé avant : ni institution, ni rôle. Le demandeur n'apprend jamais qui est inscrit.

La demande tient dans `User.pending_institution_id`, l'institution choisie à l'inscription et pas
encore accordée, comme pour une association. Le bureau d'une association délégataire ne décide
pas : faire entrer quelqu'un à la mairie revient à la mairie."""
import logging

from django.db import transaction

from .audit import audit_log
from .models import AffectationRoleOperationnel, ContactInstitution, Institution, User, UserRole

logger = logging.getLogger(__name__)

ROLES_QUI_DECIDENT = ("DOS", "RAC", "RESPONSABLE")
LIEN = "/admin/rattachements"
MESSAGE_ATTENTE = ("Votre demande de rattachement a été transmise. Vous serez prévenu(e) par courriel "
                   "dès qu'elle aura été examinée.")


class DemandeTraitee(Exception):
    """La demande n'existe pas, ou plus."""


def _mairies():
    return Institution.objects.filter(type__code__iexact="mairie", actif=True).exclude(environment="DEMO")


def _demandeurs():
    return User.objects.filter(type=UserRole.LOCAL_AUTHORITY, is_active=True, pending_institution_id__isnull=False)


def responsables(mairie) -> list:
    """Contact principal, élu ou agent du bureau, et titulaires d'un rôle de direction, à
    condition d'être eux-mêmes membres de la mairie."""
    membres = ContactInstitution.objects.filter(institution=mairie, actif=True, utilisateur__is_active=True)
    dirigeants = set(AffectationRoleOperationnel.objects.filter(
        institution=mairie, actif=True, role__code__in=ROLES_QUI_DECIDENT).values_list("utilisateur_id", flat=True))
    retenus = {c.utilisateur_id: c.utilisateur for c in membres.select_related("utilisateur")
               if c.contact_principal or c.membre_bureau or c.utilisateur_id in dirigeants}
    return list(retenus.values())


def mairies_ou_je_decide(user) -> list:
    siennes = _mairies().filter(pk__in=ContactInstitution.objects.filter(
        utilisateur=user, actif=True).values("institution_id"))
    return [m for m in siennes if any(r.pk == user.pk for r in responsables(m))]


def demande_en_cours(user):
    """La mairie que ce compte demande à rejoindre, ou None."""
    if user.type != UserRole.LOCAL_AUTHORITY or not user.pending_institution_id:
        return None
    return _mairies().filter(pk=user.pending_institution_id).first()


def demander(user, commune_code, request=None):
    """Pose la demande et prévient. Une demande déjà posée reste la même, sans second message."""
    if demande_en_cours(user) is not None:
        return
    mairie = _mairies().filter(commune_code=commune_code).order_by("date_creation").first()
    if mairie is None:
        # Inscrite mais désactivée : seul l'administrateur peut démêler.
        from .notifications_application import prevenir_administrateurs
        from .une_fois import premiere_fois
        if premiere_fois(f"mairie-desactivee:{user.pk}", 24 * 3600):
            prevenir_administrateurs("Rattachement à une mairie désactivée",
                                     f"Un compte demande à rejoindre la mairie de la commune {commune_code}, désactivée.",
                                     lien="/admin/institutions")
        return
    user.pending_institution_id = mairie.pk
    user.save(update_fields=["pending_institution_id"])
    audit_log(request=request, action_code="CREATION", objet_type="Rattachement", objet_id=user.pk,
              commentaire=f"{user.email} demande à rejoindre {mairie.nom}")
    _prevenir_ceux_qui_decident(mairie, request)


def _prevenir_ceux_qui_decident(mairie, request):
    from django.conf import settings

    from .branding import send_branded_mail
    from .notifications_application import prevenir, prevenir_administrateurs

    titre = "Une personne demande à rejoindre votre mairie"
    corps = (f"Une demande de rattachement à {mairie.nom} attend votre décision. Vérifiez que vous "
             "connaissez cette personne avant d'accepter.")
    prevenir_administrateurs("Rattachement à une mairie à valider",
                             f"Une personne demande à rejoindre {mairie.nom}.", lien=LIEN)
    for responsable in responsables(mairie):
        prevenir(responsable, titre, corps, lien=LIEN, institution=mairie)
        if not responsable.email:
            continue
        try:
            send_branded_mail(request, mairie, subject=titre,
                              message=f"Bonjour,\n\n{corps}\n\n{settings.SERVER_URL.rstrip('/')}{LIEN}\n\n{{signature}}",
                              recipient_list=[responsable.email], fail_silently=True)
        except Exception:  # noqa: BLE001 - la notification est déposée
            logger.warning("Courriel de rattachement non envoyé à %s", responsable.pk, exc_info=True)


def en_attente(request) -> list:
    """Les couples (demandeur, mairie) sur lesquels l'appelant peut décider."""
    from .permissions import est_administrateur_reel

    mairies = _mairies() if est_administrateur_reel(request) else mairies_ou_je_decide(request.user)
    par_id = {m.pk: m for m in mairies}
    return [(u, par_id[u.pending_institution_id])
            for u in _demandeurs().filter(pending_institution_id__in=list(par_id)).order_by("date_joined")]


def decider(request, utilisateur_id, accepter, role_code=None):
    """Accepte (avec le rôle choisi par qui décide) ou refuse. DemandeTraitee si la demande n'est
    pas, ou plus, du ressort de l'appelant ; ValueError si le rôle est inconnu."""
    from .institution_attachment import _clear_pending_institution_fields, attach_user_with_role

    mairie = next((m for u, m in en_attente(request) if str(u.pk) == str(utilisateur_id)), None)
    if mairie is None:
        raise DemandeTraitee()
    with transaction.atomic():
        demandeur = _demandeurs().select_for_update(of=("self",)).filter(
            pk=utilisateur_id, pending_institution_id=mairie.pk).first()
        if demandeur is None:
            raise DemandeTraitee()
        if accepter:
            attach_user_with_role(demandeur, mairie, role_code or "", request, accepte_par=request.user)
        else:
            _clear_pending_institution_fields(demandeur)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Rattachement", objet_id=demandeur.pk,
                  commentaire=f"Rattachement de {demandeur.email} à {mairie.nom} {'accepté' if accepter else 'refusé'}")
    _prevenir_le_demandeur(demandeur, mairie, accepter, request)


def _prevenir_le_demandeur(demandeur, mairie, accepte, request):
    from django.conf import settings

    from .branding import send_branded_mail
    from .notifications_application import prevenir

    if accepte:
        titre = "Votre rattachement est accepté"
        corps = f"Vous êtes maintenant rattaché(e) à {mairie.nom}."
    else:
        titre = "Votre rattachement n'a pas été accepté"
        corps = ("Votre demande de rattachement n'a pas été acceptée. Si c'est une erreur, "
                 "rapprochez-vous de votre collectivité.")
    prevenir(demandeur, titre, corps, lien="/accueil", institution=mairie if accepte else None)
    try:
        send_branded_mail(request, mairie if accepte else None, subject=titre,
                          message=f"Bonjour,\n\n{corps}\n\n{settings.SERVER_URL.rstrip('/')}/login\n\n{{signature}}",
                          recipient_list=[demandeur.email], fail_silently=True)
    except Exception:  # noqa: BLE001
        logger.warning("Courriel de décision non envoyé à %s", demandeur.pk, exc_info=True)
