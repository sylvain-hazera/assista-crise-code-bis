"""Donner à un compte d'essai un rôle légitime sur une crise (15/12/2026 : droits resserrés,
voir core/role_crise.py).

Avant, tout compte institutionnel modifiait, clôturait, exportait une crise, affectait ses
dossiers ou modifiait ses points. Désormais il faut être gestionnaire de la crise : membre
d'une collectivité publique dont l'implication est validée (hors renfort)."""
from core.models import (
    ContactInstitution, ImplicationInstitution, Institution, InstitutionType, StatutImplication,
    TypeImplication,
)


def type_public(code="COLLECTIVITE_ESSAI_DROITS", libelle="Collectivité (essai)"):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": libelle})
    if not t.est_public:
        t.est_public = True
        t.save(update_fields=["est_public"])
    return t


def rattacher(user, institution):
    ContactInstitution.objects.get_or_create(institution=institution, utilisateur=user,
                                             defaults={"actif": True})


def impliquer(institution, crise, user=None, type_implication=TypeImplication.IMPLIQUE):
    impl, _ = ImplicationInstitution.objects.get_or_create(
        crise=crise, institution=institution, type_implication=type_implication,
        defaults={"statut": StatutImplication.VALIDEE, "actif": True, "utilisateur": user})
    return impl


def rendre_gestionnaire(user, crise, institution=None, nom="Mairie pilote (essai)"):
    """`user` devient gestionnaire de `crise` : membre d'une collectivité publique impliquée et
    validée sur la crise. Rend l'institution."""
    if institution is None:
        institution = Institution.objects.create(nom=nom, type=type_public())
    elif not getattr(institution.type, "est_public", False):
        institution.type.est_public = True
        institution.type.save(update_fields=["est_public"])
    rattacher(user, institution)
    impliquer(institution, crise, user)
    return institution


def rendre_acteur(user, crise, nom="Association acceptée (essai)"):
    """`user` devient membre (acteur accepté) de `crise` sans la piloter : membre d'une
    association dont la proposition est acceptée. Rend l'institution."""
    t, _ = InstitutionType.objects.get_or_create(code="ASSOCIATION_ESSAI_DROITS",
                                                 defaults={"libelle": "Association (essai)"})
    institution = Institution.objects.create(nom=nom, type=t)
    rattacher(user, institution)
    impliquer(institution, crise, user, type_implication=TypeImplication.ACTEUR)
    return institution


def connue(institution, personne):
    """Rend `personne` connue de `institution` : membre d'une de ses équipes. Depuis le
    22/12/2026, une structure ne mobilise ni ne loge quelqu'un qu'elle ne voit pas déjà."""
    from core.models import Team

    equipe, _ = Team.objects.get_or_create(name=f"Équipe de {institution.nom}"[:100], institution=institution,
                                           environment=institution.environment)
    equipe.members.add(personne)
    return personne
