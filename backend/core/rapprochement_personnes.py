"""Une personne recherchée qui s'est déclarée en sécurité (31/12/2026).

À chaque fiche de recherche et à chaque « je suis en sécurité », nom et prénom sont comparés dans
la même crise : sans accents, sans casse, dans un ordre ou dans l'autre. Une homonymie reste
possible : la mairie est prévenue d'une correspondance À VÉRIFIER, la fiche l'affiche, et rien
d'autre ne bouge. Ni le statut de la recherche, ni le proche, qui n'en sait rien.

Les noms sont chiffrés : la comparaison se fait en Python, jamais en SQL."""
import logging
import re

logger = logging.getLogger(__name__)

TITRE = "Correspondance possible à vérifier"


def cle(prenom, nom):
    """Les mots du prénom et du nom, réduits et triés ; None si l'un des deux manque."""
    from .institution_attachment import nom_comparable

    mots = [re.sub(r"[^a-z0-9]+", " ", nom_comparable(v)).split() for v in (prenom, nom)]
    if not all(mots):
        return None
    return tuple(sorted(mots[0] + mots[1]))


def declarations_correspondantes(recherche):
    """Les déclarations de sécurité de la même crise au même nom."""
    from .models import DeclarationSecurite

    attendue = cle(recherche.prenom, recherche.nom)
    if attendue is None or not recherche.crise_id:
        return []
    return [d for d in DeclarationSecurite.objects.filter(
                crise_id=recherche.crise_id, environment=recherche.environment).select_related("centre_accueil")
            if cle(d.prenom_referent, d.nom_referent) == attendue]


def recherches_correspondantes(declaration):
    """Les recherches encore ouvertes de la même crise au même nom."""
    from .models import RecherchePersonne

    attendue = cle(declaration.prenom_referent, declaration.nom_referent)
    if attendue is None or not declaration.crise_id:
        return []
    return [r for r in RecherchePersonne.objects.filter(
                crise_id=declaration.crise_id, environment=declaration.environment,
                statut=RecherchePersonne.Statut.RECHERCHE)
            if cle(r.prenom, r.nom) == attendue]


def _mairies_competentes(recherche, declarations):
    """Les mairies de la crise dont relève la personne : par la ville de la fiche, ou par la commune
    d'une déclaration. Commune inconnue ou hors de la crise : toutes les mairies de la crise. Sans
    mairie, les autres institutions actrices, sauf celles à accès limité."""
    from .acces_limite import est_limitee
    from .models import Commune, ImplicationInstitution, StatutImplication, TypeImplication

    implications = list(ImplicationInstitution.objects.filter(
        crise_id=recherche.crise_id, actif=True, statut=StatutImplication.VALIDEE,
        institution__environment=recherche.environment,
    ).select_related("institution__type"))
    mairies = {i.institution_id: i.institution for i in implications
               if (getattr(i.institution.type, "code", "") or "").upper() == "MAIRIE"}
    if not mairies:
        return list({i.institution_id: i.institution for i in implications
                     if i.type_implication == TypeImplication.ACTEUR and not est_limitee(i.institution)}.values())
    ville = (recherche.ville or "").strip()
    communes = {d.commune_code for d in declarations if d.commune_code}
    if ville:
        communes |= set(Commune.objects.filter(nom__iexact=ville).values_list("code", flat=True)[:50])
    concernees = [m for m in mairies.values() if m.commune_code in communes]
    return concernees or list(mairies.values())


def signaler(recherche, declarations):
    """Prévient la mairie compétente, sans nommer personne. Ne lève jamais."""
    if not declarations:
        return 0
    try:
        from .circuit_eau import MARQUE_ESSAI
        from .models import ContactInstitution
        from .notifications_application import prevenir

        crise = recherche.crise
        titre = f"{MARQUE_ESSAI} {TITRE}" if crise.essai else TITRE
        corps = (f"Crise « {crise.name} » : une personne recherchée et une personne déclarée en sécurité portent "
                 "le même nom. Il peut s'agir d'homonymes : vérifiez avant de clore la recherche. "
                 "Le proche n'a pas été prévenu.")
        contacts = ContactInstitution.objects.filter(
            institution__in=_mairies_competentes(recherche, declarations), actif=True,
            utilisateur__is_active=True).select_related("utilisateur", "institution")
        destinataires = {c.utilisateur_id: c for c in contacts}
        for contact in destinataires.values():
            prevenir(contact.utilisateur, titre, corps, urgent=not crise.essai, institution=contact.institution,
                     crise=crise, lien=f"/admin/recherches-personnes/{recherche.pk}")
        return len(destinataires)
    except Exception:
        logger.exception("Correspondance non signalée (recherche %s).", recherche.pk)
        return 0


def apres_recherche(recherche):
    try:
        trouvees = declarations_correspondantes(recherche) if recherche.statut == "RECHERCHE" else []
    except Exception:
        logger.exception("Rapprochement impossible (recherche %s).", recherche.pk)
        return 0
    return signaler(recherche, trouvees)


def apres_declaration(declaration):
    try:
        trouvees = recherches_correspondantes(declaration)
    except Exception:
        logger.exception("Rapprochement impossible (déclaration %s).", declaration.pk)
        return 0
    return sum(signaler(recherche, [declaration]) for recherche in trouvees)
