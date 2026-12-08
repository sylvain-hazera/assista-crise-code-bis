"""Qui entre sur Platexco, au nom de quelle collectivite, et qui valide.

- Entrent les comptes rattaches (ContactInstitution actif) a une COLLECTIVITE : mairie, EPCI,
  syndicat, conseil departemental ou regional, SDIS, CCAS/CIAS. Ni association, ni entreprise,
  ni particulier.
- On agit au nom de l'institution active du compte (User.institution), seulement si on en est
  membre : jamais d'apres ce seul champ (voir son commentaire dans core/models.py).
- Un administrateur de la plateforme qui se place dans une collectivite la regarde, mais ne
  publie ni ne valide en son nom.
- Valide un echange : un referent designe ; tant qu'il n'y en a aucun, le contact principal.
"""
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from core.models import ContactInstitution, Environment, Institution, UserRole
from core.perimetre_admin import est_administrateur, institution_regardee
from core.permissions import get_active_environment

from .models import Referent

#: Codes de type (en minuscules) des collectivites admises.
TYPES_COLLECTIVITE = {"mairie", "epci", "syndicat", "cg", "cr", "sdis", "ccas", "cias"}

MESSAGE_HORS_COLLECTIVITE = (
    "Platexco est réservé aux collectivités : rattachez votre compte à votre mairie, "
    "intercommunalité, syndicat, département, région ou SDIS.")


def est_collectivite(institution: Institution | None) -> bool:
    if institution is None:
        return False
    code = (institution.type.code or "").lower()
    return code in TYPES_COLLECTIVITE or code.startswith("mairie")


def est_membre(user, institution) -> bool:
    return ContactInstitution.objects.filter(
        utilisateur=user, institution=institution, actif=True).exists()


def demo_seulement(user) -> bool:
    """Compte de demonstration : aucun droit en production (simple utilisateur), un role en
    zone de demonstration. Il n'entre sur Platexco qu'en demonstration et n'y voit que les
    donnees fictives ; les vraies collectivites ne le voient jamais."""
    return bool(getattr(user, "demo_role", None)) and getattr(user, "type", None) == UserRole.SIMPLE_USER


def collectivite_de(request) -> Institution | None:
    """La collectivite au nom de laquelle la requete agit ou regarde, ou None."""
    if demo_seulement(request.user) and get_active_environment(request) != Environment.DEMO:
        return None
    institution = institution_regardee(request)
    if not est_collectivite(institution):
        return None
    if est_administrateur(request) or est_membre(request.user, institution):
        return institution
    return None


def collectivite_ou_refus(request) -> Institution:
    institution = collectivite_de(request)
    if institution is None:
        raise PermissionDenied(MESSAGE_HORS_COLLECTIVITE)
    return institution


def peut_agir(request, institution) -> bool:
    """Publier, proposer : un membre, pas un administrateur qui ne fait que regarder."""
    return est_membre(request.user, institution)


def exiger_agir(request, institution):
    if not peut_agir(request, institution):
        raise PermissionDenied(
            "Seuls les agents de la collectivité agissent en son nom : un administrateur de la "
            "plateforme la regarde sans publier ni valider.")


def referents(institution, environment):
    """Les comptes qui valident pour la collectivite."""
    designes = list(Referent.objects.filter(institution=institution, environment=environment)
                    .select_related("utilisateur").values_list("utilisateur_id", flat=True))
    if designes:
        return designes
    return list(ContactInstitution.objects.filter(
        institution=institution, contact_principal=True, actif=True).values_list("utilisateur_id", flat=True))


def est_referent(user, institution, environment) -> bool:
    return user.pk in referents(institution, environment) and est_membre(user, institution)


def peut_designer(request, institution) -> bool:
    """Le contact principal de la collectivite, ou un administrateur de la plateforme."""
    if est_administrateur(request):
        return True
    return ContactInstitution.objects.filter(
        utilisateur=request.user, institution=institution, contact_principal=True, actif=True).exists()


class EstAgentCollectivite(BasePermission):
    message = MESSAGE_HORS_COLLECTIVITE

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and collectivite_de(request))
