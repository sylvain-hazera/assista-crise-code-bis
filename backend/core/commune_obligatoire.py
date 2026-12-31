"""Une mairie a toujours le code INSEE de sa commune (31/12/2026).

Son périmètre (commune, intercommunalité, département) se calcule depuis ce code. Une mairie créée
avec le seul nom de sa commune paraissait complète à l'écran, sans rien surveiller : ses alertes
automatiques restaient muettes. `Institution.save` refuse désormais d'en créer une ; les points
d'entrée (formulaires, import, inscription) refusent avant lui, avec le message ci-dessous."""

SANS_COMMUNE = "Choisissez la commune de la mairie dans la liste : sans elle, la mairie n'a aucun périmètre."
COMMUNE_INCONNUE = "Ce code ne correspond à aucune commune du référentiel. Indiquez le code INSEE, pas le code postal."

#: La France compte près de 35 000 communes : en dessous, le référentiel n'est pas chargé en entier.
REFERENTIEL_COMPLET = 30_000

#: Coupé dans les essais, dont beaucoup créent une mairie sans s'occuper de sa commune
#: (backend/conftest.py) ; ceux de cette règle le rallument.
VERROU = True


def est_une_mairie(type_institution) -> bool:
    return (getattr(type_institution, "code", "") or "").strip().upper() == "MAIRIE"


def commune_inconnue(code) -> bool:
    """Vrai si le référentiel, chargé en entier, n'a pas cette commune. Un référentiel partiel
    (satellite, qui y ajoute les communes au fil de l'eau) ne permet de refuser aucun code."""
    from .models import Commune
    return not Commune.objects.filter(code=code).exists() and Commune.objects.count() >= REFERENTIEL_COMPLET


def refus(type_institution, commune_code):
    """Pourquoi cette institution ne peut pas être enregistrée ainsi, ou None."""
    if not est_une_mairie(type_institution):
        return None
    code = (commune_code or "").strip()
    if not code:
        return SANS_COMMUNE
    return COMMUNE_INCONNUE if commune_inconnue(code) else None


def verrouiller(institution):
    """Dernier rempart, quel que soit le chemin : aucune mairie ne naît sans code commune."""
    if VERROU and institution._state.adding and institution.type_id \
            and est_une_mairie(institution.type) and not (institution.commune_code or "").strip():
        from django.core.exceptions import ValidationError
        raise ValidationError({"commune_code": SANS_COMMUNE})
