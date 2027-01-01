"""Qui prévenir à la mairie d'une commune (31/12/2026)."""


def contacts_de_la_mairie(commune_code, environment="PROD", sauf=None) -> list:
    """Les couples (utilisateur, mairie) des membres actifs de la mairie de cette commune, une
    seule fois par personne. Une fiche réelle ne part jamais vers une mairie de la zone de
    formation."""
    from .models import ContactInstitution, Environment, Institution

    if not commune_code:
        return []
    mairies = Institution.objects.filter(type__code__iexact="mairie", commune_code=commune_code, actif=True)
    if environment != Environment.DEMO:
        mairies = mairies.exclude(environment=Environment.DEMO)
    vus, resultat = {getattr(sauf, "pk", None)}, []
    for contact in (ContactInstitution.objects.filter(institution__in=mairies, actif=True, utilisateur__is_active=True)
                    .select_related("utilisateur", "institution")):
        if contact.utilisateur_id not in vus:
            vus.add(contact.utilisateur_id)
            resultat.append((contact.utilisateur, contact.institution))
    return resultat
