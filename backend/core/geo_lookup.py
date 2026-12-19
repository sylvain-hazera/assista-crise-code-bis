import json
import threading
import time
import urllib.parse
import urllib.request

from django.utils import timezone

# Un code/point sans correspondance (coordonnées de test imprécises, zone sans adresse
# répertoriée...) n'est retenté qu'après ce délai, jamais à chaque lecture — mesuré en direct :
# sans cooldown, 119 points DEMO non résolus sur 225 suffisaient à ajouter ~15-20s à
# /api/demandes/ (un appel externe par point non résolu, à CHAQUE requête). Assez court pour
# qu'une adresse nouvellement répertoriée finisse par se résoudre, assez long pour ne jamais
# dominer le temps de réponse d'une liste.
RETRY_COOLDOWN = timezone.timedelta(hours=6)

# Le cooldown ci-dessus borne la fréquence de RE-tentative d'une commune/point déjà vu, mais
# rien ne bornait combien de communes/points JAMAIS vus une seule requête pouvait résoudre —
# trouvé en direct le 14/09 : importer 6747 offres nationales (donc autant de nouvelles
# communes jamais résolues) a fait enchaîner /api/offres/vue_secteur/ sur des milliers
# d'appels HTTP synchrones (jusqu'à 5s de timeout chacun), dépassant le timeout du worker
# gunicorn et faisant planter tout endpoint qui en dépend. Budget posé une fois par requête
# HTTP (voir GeoResolutionBudgetMiddleware) : au-delà, une commune/point reste simplement non
# résolu pour CETTE requête (sans déclencher le cooldown, donc retenté dès la prochaine) —
# jamais d'erreur, juste un `commune` à None le temps que ça se résorbe sur plusieurs requêtes.
# Illimité hors contexte requête (management command, shell), le budget n'étant alors jamais
# posé. Valeur choisie en fonction du timeout gunicorn (30s par défaut, jamais surchargé ici,
# voir backend/Dockerfile) : à 5s de timeout par appel externe (_fetch_json), 5 appels
# représentent au pire 25s — la requête reste sous le timeout worker même si TOUS échouent
# (panne de geo.api.gouv.fr par exemple), avec de la marge pour le reste du traitement.
_budget = threading.local()
DEFAULT_RESOLUTION_BUDGET = 5


def reset_resolution_budget(n: int = DEFAULT_RESOLUTION_BUDGET) -> None:
    _budget.remaining = n


def _consume_budget() -> bool:
    remaining = getattr(_budget, "remaining", None)
    if remaining is None:
        return True
    if remaining <= 0:
        return False
    _budget.remaining = remaining - 1
    return True


def _fetch_json(url: str):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None


def _should_attempt(derniere_tentative) -> bool:
    if derniere_tentative is None:
        return True
    return timezone.now() - derniere_tentative > RETRY_COOLDOWN


def completer_depuis_referentiel_local(commune) -> bool:
    """Communes que geo.api.gouv.fr ne sert pas (Nouvelle-Calédonie, 19/12/2026) : remplies
    depuis core/territoires.py, sans appel réseau. Vrai si la commune relève d'un tel
    référentiel (remplie ou déjà complète), faux sinon."""
    from .territoires import COMMUNES_PAR_TERRITOIRE, departement_de_commune

    dep = departement_de_commune(commune.code)
    lignes = COMMUNES_PAR_TERRITOIRE.get(dep)
    if lignes is None:
        return False
    ligne = next((l for l in lignes if l[0] == commune.code), None)
    if ligne is None:
        return True  # code inconnu du territoire : rien à demander à geo.api.gouv.fr
    _, nom, niveau, aire, lat, lon = ligne
    from .territoires import POPULATION_PAR_COMMUNE
    valeurs = {"nom": nom, "departement_code": dep, "region_code": dep, "epci_code": niveau,
               "aire_coutumiere": aire, "centre_latitude": lat, "centre_longitude": lon,
               "population": POPULATION_PAR_COMMUNE.get(commune.code)}
    a_changer = {k: v for k, v in valeurs.items() if getattr(commune, k) in (None, "")}
    if a_changer:
        for k, v in a_changer.items():
            setattr(commune, k, v)
        if commune.pk and type(commune).objects.filter(pk=commune.pk).exists():
            commune.save(update_fields=[*a_changer, "date_maj"])
        else:
            commune.save()
    return True


def _resolve_commune(commune) -> None:
    """Complète commune.nom/centre_latitude/centre_longitude/departement_code/epci_code/
    region_code/population en un seul appel externe si l'un des champs manque encore et que le
    cooldown le permet — évite plusieurs appels séparés qui se marcheraient sinon dessus via le
    même derniere_tentative."""
    if completer_depuis_referentiel_local(commune):
        return
    has_nom = commune.nom is not None
    has_centre = commune.centre_latitude is not None or commune.centre_longitude is not None
    has_secteur = commune.departement_code is not None and commune.region_code is not None
    if (has_nom and has_centre and has_secteur) or not _should_attempt(commune.derniere_tentative):
        return
    if not _consume_budget():
        return
    url = (
        f"https://geo.api.gouv.fr/communes/{urllib.parse.quote(commune.code)}"
        "?fields=nom,centre,codeDepartement,codeEpci,codeRegion,population"
    )
    data = _fetch_json(url)
    commune.derniere_tentative = timezone.now()
    if isinstance(data, dict):
        nom = data.get("nom")
        if nom:
            commune.nom = nom
        coordinates = (data.get("centre") or {}).get("coordinates")
        if isinstance(coordinates, list) and len(coordinates) == 2:
            commune.centre_longitude, commune.centre_latitude = coordinates
        departement_code = data.get("codeDepartement")
        if departement_code:
            commune.departement_code = departement_code
        epci_code = data.get("codeEpci")
        if epci_code:
            commune.epci_code = epci_code
        region_code = data.get("codeRegion")
        if region_code:
            commune.region_code = region_code
        population = data.get("population")
        if population is not None:
            commune.population = population
    commune.save(update_fields=[
        "nom", "centre_latitude", "centre_longitude", "departement_code", "epci_code",
        "region_code", "population", "derniere_tentative", "date_maj",
    ])


def commune_from_code(commune_code: str) -> str | None:
    """Résout un code commune INSEE en nom via geo.api.gouv.fr. Stocké durablement en base
    (Commune) : le mapping code -> nom ne change pratiquement jamais."""
    from core.models import Commune

    if not commune_code:
        return None
    commune, _ = Commune.objects.get_or_create(code=commune_code)
    _resolve_commune(commune)
    return commune.nom


# Mémo en mémoire (par processus) pour les variantes *_cached : sans lui, une liste de 500
# demandes faisait 500 requêtes SQL identiques ou presque (mesuré le 20/10/2026 sur
# /api/demandes/ : 365 lectures de core_commune). Un nom trouvé est gardé (le nom d'une commune
# ne change pas) ; une absence seulement _MEMO_ABSENCE_S secondes, le temps qu'une résolution
# (retrieve, tâche de fond) la comble. Plafonné : vidé d'un coup au-delà de _MEMO_MAX entrées.
_MEMO_MAX = 50_000
_MEMO_ABSENCE_S = 600
_memo_nom_par_code: dict = {}
_memo_nom_par_point: dict = {}


def _lire_memo(memo: dict, cle):
    """(trouvé, valeur) : une absence mémorisée expire après _MEMO_ABSENCE_S."""
    entree = memo.get(cle)
    if entree is None:
        return False, None
    valeur, expire = entree
    if expire is not None and time.monotonic() > expire:
        return False, None
    return True, valeur


def _memoriser(memo: dict, cle, valeur):
    if len(memo) >= _MEMO_MAX:
        memo.clear()
    memo[cle] = (valeur, None if valeur else time.monotonic() + _MEMO_ABSENCE_S)
    return valeur


def commune_from_code_cached(commune_code: str) -> str | None:
    """Comme commune_from_code, mais jamais de résolution réseau ni d'écriture -- une simple
    lecture de ce qui est déjà en cache (ou None). Pour les contextes où déclencher un appel
    externe serait inacceptable (liste de centaines/milliers de lignes, voir
    CrisisSerializer/RequestSerializer/OfferSerializer/InformationSerializer.get_commune) :
    mieux vaut un `commune` absent que jusqu'à 5x5s de latence par page (voir
    GeoResolutionBudgetMiddleware/_consume_budget)."""
    from core.models import Commune

    if not commune_code:
        return None
    trouve, valeur = _lire_memo(_memo_nom_par_code, commune_code)
    if trouve:
        return valeur
    return _memoriser(
        _memo_nom_par_code, commune_code,
        Commune.objects.filter(code=commune_code).values_list("nom", flat=True).first(),
    )


def commune_center_from_code(commune_code: str) -> dict:
    """Centroïde d'une commune (lat/lon) résolu via geo.api.gouv.fr — sens inverse de
    commune_code_from_point (point -> commune), utilisé pour centrer une minimap sur une
    commune quand on n'a qu'un code INSEE et aucun point réel (ex: zone d'intervention d'une
    équipe). Stocké durablement en base (Commune), comme commune_from_code."""
    from core.models import Commune

    if not commune_code:
        return {"latitude": None, "longitude": None}
    commune, _ = Commune.objects.get_or_create(code=commune_code)
    _resolve_commune(commune)
    return {"latitude": commune.centre_latitude, "longitude": commune.centre_longitude}


def _resolve_risques(commune, force: bool = False) -> None:
    """Peuple commune.risques_territoire depuis l'API Géorisques (gaspar/risques) — publique,
    sans authentification, un seul appel par commune (voir _should_attempt/RETRY_COOLDOWN,
    cooldown dédié derniere_tentative_risques, indépendant de celui de geo.api.gouv.fr).
    `force=True` (bouton "Actualiser" de la Vue Ma Collectivité) ignore le cache déjà posé ET
    le cooldown — un rafraîchissement demandé explicitement par l'utilisateur ne doit jamais
    être silencieusement ignoré."""
    if not force and (commune.risques_territoire or not _should_attempt(commune.derniere_tentative_risques)):
        return
    from .territoires import TERRITOIRES, departement_de_commune
    if departement_de_commune(commune.code) in TERRITOIRES:
        return  # Géorisques ne couvre pas la Nouvelle-Calédonie (19/12/2026)
    if not force and not _consume_budget():
        return
    url = f"https://georisques.gouv.fr/api/v1/gaspar/risques?code_insee={urllib.parse.quote(commune.code)}&page_size=50"
    data = _fetch_json(url)
    commune.derniere_tentative_risques = timezone.now()
    resultats = (data or {}).get("data") or []
    if resultats:
        detail = resultats[0].get("risques_detail") or []
        commune.risques_territoire = [
            {"num_risque": r.get("num_risque"), "libelle_risque_long": r.get("libelle_risque_long")}
            for r in detail
        ]
    commune.save(update_fields=["risques_territoire", "derniere_tentative_risques", "date_maj"])


def commune_risques(commune_code: str, force: bool = False) -> list:
    """Aléas naturels/technologiques recensés sur une commune (API Géorisques) — voir
    Commune.risques_territoire. Utilisé pour la section "diagnostic des risques" de la Vue Ma
    Collectivité, dénormalisé comme le reste des champs Commune (jamais recalculé en lecture
    une fois résolu, sauf `force=True` explicite)."""
    from core.models import Commune

    if not commune_code:
        return []
    commune, _ = Commune.objects.get_or_create(code=commune_code)
    _resolve_risques(commune, force=force)
    return commune.risques_territoire


def commune_risques_date_maj(commune_code: str):
    """Date de dernière écriture de Commune.risques_territoire (succès ou échec de tentative,
    voir _resolve_risques) — affichée à côté du bouton "Actualiser" de la Vue Ma Collectivité.
    None si la commune n'a jamais été résolue (aucune ligne Commune, ou champ jamais écrit)."""
    from core.models import Commune

    if not commune_code:
        return None
    commune = Commune.objects.filter(code=commune_code).first()
    return commune.date_maj if commune else None


def epci_nom_from_code(epci_code: str) -> str | None:
    """Nom d'un EPCI (communauté de communes/métropole) — résolu à la demande, sans mise en
    cache en base contrairement à Commune : appelé uniquement depuis Institution.save(), sur
    un événement bien plus rare (modification d'institution) qu'un reverse-géocodage de point."""
    if not epci_code:
        return None
    from .territoires import nom_niveau_intermediaire
    local = nom_niveau_intermediaire(epci_code)
    if local:
        return local
    url = f"https://geo.api.gouv.fr/epcis/{urllib.parse.quote(epci_code)}?fields=nom"
    data = _fetch_json(url)
    return data.get("nom") if isinstance(data, dict) else None


def commune_secteur_codes(commune_code: str) -> dict:
    """(epci_code, departement_code, region_code) d'une commune — utilisé pour dénormaliser le
    secteur d'une institution (Institution.save()) ou d'une offre (OfferViewSet.perform_create)
    à partir de son seul commune_code, une seule fois, plutôt que de rejoindre Commune à chaque
    lecture (voir OfferViewSet.vue_secteur)."""
    from core.models import Commune

    if not commune_code:
        return {"epci_code": None, "departement_code": None, "region_code": None}
    commune, _ = Commune.objects.get_or_create(code=commune_code)
    _resolve_commune(commune)
    return {
        "epci_code": commune.epci_code,
        "departement_code": commune.departement_code,
        "region_code": commune.region_code,
    }


def commune_contenant(lon, lat) -> str | None:
    """Code de la commune dont le CONTOUR contient le point (geo.api.gouv.fr, 19/12/2026).
    Exact, et valable partout, Nouvelle-Calédonie comprise : sert quand le géocodage inverse
    ne rend pas de commune (aucune adresse de la BAN à proximité, en brousse ou dans les îles)."""
    data = _fetch_json(f"https://geo.api.gouv.fr/communes?lat={lat}&lon={lon}&fields=code")
    if isinstance(data, list) and data:
        return data[0].get("code")
    return None


def _reverse_geocode_point(point) -> dict:
    """Reverse-géocode un point (lon/lat) via api-adresse.data.gouv.fr — même API que
    GeolocationService.reverseGeocode côté frontend (modal détail), déplacée côté serveur pour
    être appelable en liste sans multiplier les appels client. Clé arrondie à 4 décimales
    (~11m) : suffisant pour identifier une commune, réduit le taux de requête manquante par
    rapport aux coordonnées brutes. Résultat stocké durablement en base (PointCommune +
    Commune) plutôt qu'en cache : cette correspondance ne change jamais, et un cache qui expire
    ou se vide à chaque redémarrage provoquait plusieurs secondes de latence sur les listes
    d'offres/demandes (jusqu'à 5s de timeout par appel externe non résolu). Un point sans
    correspondance n'est retenté qu'après RETRY_COOLDOWN, jamais à chaque lecture."""
    from core.models import Commune, PointCommune

    if point is None:
        return {"nom": None, "citycode": None}
    lat, lon = round(point.y, 4), round(point.x, 4)
    point_commune, _ = PointCommune.objects.select_related("commune").get_or_create(lat=lat, lon=lon)
    if point_commune.commune_id is None and _should_attempt(point_commune.derniere_tentative) and _consume_budget():
        # Par la Géoplateforme, comme tout le géocodage (core/adresses.py).
        from .adresses import url_inverse
        data = _fetch_json(url_inverse(lon, lat))
        point_commune.derniere_tentative = timezone.now()
        nom, citycode = None, None
        if isinstance(data, dict):
            features = data.get("features") or []
            if features:
                props = features[0].get("properties", {})
                nom = props.get("city") or props.get("label")
                citycode = props.get("citycode")
        if not citycode and not (isinstance(data, dict) and data.get("features")):
            # Aucune adresse autour (brousse, îles, montagne) : la commune par son contour.
            citycode = commune_contenant(lon, lat)
        if citycode:
            commune, _ = Commune.objects.get_or_create(code=citycode)
            if nom and not commune.nom:
                commune.nom = nom
                commune.save(update_fields=["nom", "date_maj"])
            point_commune.commune = commune
        point_commune.save(update_fields=["commune", "derniere_tentative", "date_maj"])
    if point_commune.commune_id:
        return {"nom": point_commune.commune.nom, "citycode": point_commune.commune_id}
    return {"nom": None, "citycode": None}


def commune_from_point(point) -> str | None:
    """Nom de commune résolu par reverse-géocodage — voir _reverse_geocode_point."""
    return _reverse_geocode_point(point)["nom"]


def commune_from_point_cached(point) -> str | None:
    """Comme commune_from_point, mais jamais de résolution réseau ni d'écriture -- voir
    commune_from_code_cached pour le raisonnement. Même arrondi à 4 décimales que
    _reverse_geocode_point pour retomber sur la même clé PointCommune déjà en cache."""
    from core.models import PointCommune

    if point is None:
        return None
    lat, lon = round(point.y, 4), round(point.x, 4)
    trouve, valeur = _lire_memo(_memo_nom_par_point, (lat, lon))
    if trouve:
        return valeur
    point_commune = PointCommune.objects.filter(lat=lat, lon=lon).select_related("commune").first()
    return _memoriser(
        _memo_nom_par_point, (lat, lon),
        point_commune.commune.nom if point_commune and point_commune.commune_id else None,
    )


def commune_code_from_point(point) -> str | None:
    """Code commune INSEE résolu par reverse-géocodage — voir _reverse_geocode_point. Utilisé
    pour comparer par code exact (ex: filtrage vue mairie) plutôt que par nom, plus fiable
    (accents, casse, doublons de noms de commune)."""
    return _reverse_geocode_point(point)["citycode"]


# --- Sens inverse de commune_secteur_codes : secteur -> liste de communes (voir
# core/models.py::_assurer_zone_mon_territoire) ---------------------------------------------

GEO_API_DECOUPAGE = "https://geo.api.gouv.fr"
_PLURIEL_NIVEAU = {"epci": "epcis", "departement": "departements", "region": "regions"}


def communes_de_secteur(niveau: str, code: str) -> list[str]:
    """Liste des codes commune INSEE sous la compétence d'un secteur EPCI/département/région --
    interroge d'abord la table locale Commune (rapide, pas de réseau), puis, si vide, va
    chercher et upserte le référentiel complet depuis geo.api.gouv.fr (même endpoint/mêmes
    champs que le management command import_communes, voir son docstring -- Commune n'est PAS
    garantie complète en PROD tant que cette commande n'a pas été lancée). Hors budget de
    résolution (_consume_budget ci-dessus, pensé pour des résolutions unitaires enchaînées dans
    une liste) : ici un seul appel groupé, rare (création/édition d'une institution
    territoriale), jamais répété en boucle. `niveau="commune"` n'a pas de sens ici (le code EST
    déjà la commune) -- à filtrer en amont par l'appelant."""
    from .models import Commune

    locales = list(Commune.objects.filter(**{f"{niveau}_code": code}).values_list("code", flat=True))
    if locales:
        return locales

    pluriel = _PLURIEL_NIVEAU.get(niveau)
    if not pluriel:
        return []

    url = (
        f"{GEO_API_DECOUPAGE}/{pluriel}/{urllib.parse.quote(code)}/communes"
        "?fields=nom,code,population,codeDepartement,codeEpci,codeRegion,centre&format=json"
    )
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception:
        return []

    objs = []
    for c in data:
        centre = (c.get("centre") or {}).get("coordinates")
        lon, lat = (centre[0], centre[1]) if isinstance(centre, list) and len(centre) == 2 else (None, None)
        objs.append(Commune(
            code=c["code"], nom=c.get("nom"), population=c.get("population"),
            departement_code=c.get("codeDepartement"), epci_code=c.get("codeEpci"),
            region_code=c.get("codeRegion"), centre_longitude=lon, centre_latitude=lat,
        ))

    Commune.objects.bulk_create(
        objs, update_conflicts=True, unique_fields=["code"],
        update_fields=["nom", "population", "departement_code", "epci_code", "region_code",
                        "centre_longitude", "centre_latitude"],
    )
    return [o.code for o in objs]


def communes_par_departement(region_code: str) -> dict[str, list[str]]:
    """Les communes d'une région, groupées par département — lecture locale, aucun réseau.

    Sert à découper un périmètre régional en tranches départementales (voir
    sites_sensibles.tranches). Rend un dictionnaire vide si la table Commune ne connaît pas
    cette région : l'appelant retombe alors sur le périmètre entier, ce qui marche toujours,
    juste moins bien. `communes_de_secteur` ayant été appelé juste avant pour construire le
    périmètre, la table est en pratique déjà peuplée."""
    from .models import Commune

    groupes: dict[str, list[str]] = {}
    for code, departement in Commune.objects.filter(region_code=region_code).values_list(
            "code", "departement_code"):
        if departement:
            groupes.setdefault(departement, []).append(code)
    return groupes
