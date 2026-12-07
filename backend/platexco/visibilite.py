"""Ou porte le regard d'une collectivite : par defaut son departement, plus les collectivites
des departements voisins a quelques kilometres (decision du 06/12/2026). Elargissable a la
region ou a toute la France.

Les distances se calculent entre centres de communes (core.Commune), en Python : pas de
jointure geographique, et jamais de filtre SQL sur une colonne chiffree.
"""
import math

from django.conf import settings

from core.models import Commune

PORTEE_DEFAUT = "defaut"
PORTEE_REGION = "region"
PORTEE_FRANCE = "france"
PORTEES = (PORTEE_DEFAUT, PORTEE_REGION, PORTEE_FRANCE)


def rayon_limitrophe_km() -> float:
    return float(getattr(settings, "PLATEXCO_RAYON_LIMITROPHE_KM", 15))


def distance_km(a, b) -> float:
    """Distance a vol d'oiseau entre deux points (lat, lon)."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def centres(codes) -> dict:
    """{code commune: (lat, lon)} pour les codes connus du referentiel."""
    return {c: (lat, lon) for c, lat, lon in Commune.objects.filter(
        code__in=[c for c in set(codes) if c], centre_latitude__isnull=False,
        centre_longitude__isnull=False).values_list("code", "centre_latitude", "centre_longitude")}


def communes_proches(centre, rayon_km) -> set:
    """Codes des communes dont le centre est a moins de rayon_km du point."""
    if centre is None:
        return set()
    lat, lon = centre
    dlat = rayon_km / 111.0
    dlon = rayon_km / (111.0 * max(math.cos(math.radians(lat)), 0.01))
    candidates = Commune.objects.filter(
        centre_latitude__range=(lat - dlat, lat + dlat),
        centre_longitude__range=(lon - dlon, lon + dlon),
    ).values_list("code", "centre_latitude", "centre_longitude")
    return {code for code, la, lo in candidates if distance_km(centre, (la, lo)) <= rayon_km}


def centre_de(institution):
    if not institution.commune_code:
        return None
    return centres([institution.commune_code]).get(institution.commune_code)


def filtrer(queryset, regard, portee=PORTEE_DEFAUT, champ="institution"):
    """Restreint un queryset (Annonce par defaut) a ce que la collectivite `regard` voit."""
    if portee == PORTEE_FRANCE:
        return queryset
    if portee == PORTEE_REGION and regard.region_code:
        return queryset.filter(**{f"{champ}__region_code": regard.region_code})
    from django.db.models import Q
    condition = Q(**{f"{champ}": regard})
    if regard.departement_code:
        condition |= Q(**{f"{champ}__departement_code": regard.departement_code})
    proches = communes_proches(centre_de(regard), rayon_limitrophe_km())
    if proches:
        condition |= Q(**{f"{champ}__commune_code__in": proches})
    return queryset.filter(condition)


def distances(regard, institutions) -> dict:
    """{institution.id: km arrondi} depuis la collectivite qui regarde ; absent si inconnu."""
    depart = centre_de(regard)
    if depart is None:
        return {}
    connus = centres(i.commune_code for i in institutions)
    return {i.id: round(distance_km(depart, connus[i.commune_code]), 1)
            for i in institutions if i.commune_code in connus}
