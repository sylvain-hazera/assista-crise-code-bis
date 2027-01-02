"""Alertes automatiques réglables sur les phénomènes naturels (demande de Sylvain du 24/11/2026).

« Chaque collectivité pour son périmètre ; l'application et l'email toujours, la radio pour les
phénomènes vraiment exceptionnels ; tous les phénomènes, en tableau. »

**Le catalogue.** Une entrée par phénomène : sa source (déjà relevée par `sources_ouvertes`), deux
seuils — *alerte* et *exceptionnel* — avec des valeurs conseillées et des bornes, et un
détecteur qui lit la base et rend les événements du périmètre, chacun avec une **valeur** sur
la même échelle que les seuils. Le moteur compare, une seule fois par événement : de nouveau
seulement s'il devient exceptionnel, ou passé le délai de mémoire du phénomène.

**Le périmètre** est celui de la collectivité : sa commune, ses communes d'interco, son
département (`Institution.secteur_niveau_effectif`). Une distance se mesure au centre de commune
le plus proche.

**Les échelles** (couleurs, indices, paliers) sont celles des modules sources, jamais refaites
ici : les couleurs de vigilance de `meteo_france`, les niveaux de `meteo_forets`, d'`avalanche`,
de `qualite_air`, de `restrictions_eau`, les paliers de `rafales` et d'`orages_de_feu`.

**Prévenir** : `notifications_application.prevenir` (site et application) à chaque fois, urgent
si exceptionnel ; un courriel si la règle le demande ; la radio seulement si
l'événement est exceptionnel, que la règle le permet et que le phénomène s'y prête — en message
DIRECT à la radio de chaque personne prévenue, jamais sur un canal partagé (Fr_EMCOM…). La nuit
(22 h – 7 h), seul l'exceptionnel réveille, si la règle le demande.
"""
import datetime
import logging
import math
import unicodedata
from collections import namedtuple
from dataclasses import dataclass, field

from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger(__name__)

ALERTE, EXCEPTIONNEL = "ALERTE", "EXCEPTIONNEL"
NUIT_DEBUT, NUIT_FIN = 22, 7
LONGUEUR_RADIO = 180
#: Au-delà, une collectivité n'a pas de « périmètre » qu'une alerte locale ait du sens à couvrir.
NIVEAUX_LOCAUX = ("commune", "epci", "departement", "region")
#: Marge minimale d'une emprise : quelques centaines de mètres autour des centres de communes.
MARGE_MIN_KM = 0.5


@dataclass
class Evenement:
    cle: str
    valeur: float
    titre: str
    detail: str = ""
    latitude: float | None = None
    longitude: float | None = None
    #: Pour un événement qu'une seule valeur ne dit pas (grêle sous un orage, feu tout près) :
    #: le niveau est au moins celui-ci.
    au_moins: str | None = None
    #: Heure de l'événement lui-même, quand la source la donne (séisme) : écrite dans le message
    #: radio (04/12/2026), sinon l'heure de détection.
    heure: datetime.datetime | None = None
    #: Ce qui a réellement été relevé, une ligne par fait (18/12/2026) ; et la carte du
    #: phénomène à cet instant (GeoJSON), gardée avec l'alerte.
    declencheurs: list = field(default_factory=list)
    carte: dict | None = None
    #: Le tempo (18/12/2026, « prévu dans 3 h », « détecté à l'instant ») : `observe` (relevé
    #: à `observe_le`), `estime` (notre estimation : relevé à `observe_le`, attendu chez nous
    #: à `attendu_le`) ou `prevu` (prévision de la source, de `attendu_le` à `jusqu_le`).
    nature: str | None = None
    observe_le: datetime.datetime | None = None
    attendu_le: datetime.datetime | None = None
    jusqu_le: datetime.datetime | None = None
    #: Où, en quelques mots, pour la phrase du tempo (« sur Lanton en ce moment »).
    ou: str = ""
    #: Ce qui déclenche, en une phrase avec sa valeur et sa source (le signe de violence s'il y
    #: en a un, sinon la mesure qui franchit le seuil).
    cause: str = ""
    #: Début commun des clés d'un même phénomène (23/12/2026) : la clé porte une date ou une
    #: heure (elle sert aussi d'anti-doublon aux canaux radio, sans limite de temps), mais
    #: l'anti-doublon du moteur compare la souche sur toute la mémoire du phénomène. Sans elle,
    #: une alerte de 23 h (heure de Paris) était redite à 1 h, et la foudre de 14 h 58 à 15 h.
    souche: str | None = None
    #: Communes concernées (codes INSEE), gardées dans le tempo : un orage dont la cellule
    #: change d'identifiant n'est pas réannoncé aux mêmes communes (23/12/2026).
    communes: list = field(default_factory=list)
    #: Clé sans lieu (rafales, neige et verglas, foudre, orage de feu : le pire du périmètre) :
    #: l'anti-doublon se fait par portée (23/12/2026), la règle « département » et la règle
    #: « secteur » ne parlant pas du même endroit. Un événement identifié (séisme, vigilance
    #: d'un département…) reste dit une fois par collectivité.
    par_portee: bool = False
    #: Pour une vigilance (31/12/2026) : ce qu'elle a de commun d'une couleur à l'autre (même
    #: phénomène, même département ou même tronçon). Une nouvelle couleur remplace l'ancienne.
    suite: str | None = None


@dataclass
class Perimetre:
    niveau: str
    code: str
    communes: list = field(default_factory=list)      # [(code, nom, latitude, longitude, departement)]
    #: Les départements voisins ajoutés au secteur (structure départementale qui l'a coché).
    voisins: list = field(default_factory=list)

    @property
    def codes(self):
        return {c[0] for c in self.communes}

    @property
    def departements(self):
        return sorted({c[4] for c in self.communes if c[4]})

    def emprise(self, marge_km=0.0):
        """(ouest, sud, est, nord) en degrés, élargie de `marge_km`."""
        lats = [c[2] for c in self.communes]
        lons = [c[3] for c in self.communes]
        dlat = marge_km / 111.0
        dlon = marge_km / (111.0 * max(0.2, math.cos(math.radians(sum(lats) / len(lats)))))
        return (min(lons) - dlon, min(lats) - dlat, max(lons) + dlon, max(lats) + dlat)

    def polygone(self, marge_km=0.0):
        from django.contrib.gis.geos import Polygon
        # Jamais un rectangle de surface nulle (23/12/2026) : une commune seule sans marge
        # (avalanche, crues réglées à 0 km) donnait un polygone invalide, au résultat incertain.
        return Polygon.from_bbox(self.emprise(max(marge_km or 0.0, MARGE_MIN_KM)))

    def points(self):
        """Les centres des communes, en une géométrie (recherche par les communes elles-mêmes)."""
        from django.contrib.gis.geos import MultiPoint, Point
        return MultiPoint([Point(c[3], c[2], srid=4326) for c in self.communes], srid=4326)

    def distance_km(self, latitude, longitude):
        return min(distance_km(latitude, longitude, c[2], c[3]) for c in self.communes)

    def plus_proche(self, latitude, longitude):
        return min(self.communes, key=lambda c: distance_km(latitude, longitude, c[2], c[3]))


def distance_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def departement_du_code(code):
    """Le département d'un code commune INSEE : 33229 -> 33, 2A004 -> 2A, 97411 -> 974."""
    code = str(code or "")
    return code[:3] if code.startswith("97") or code.startswith("98") else code[:2]


def nom_commune(nom, code=None, departement=None):
    """« Saint-Sauveur (33) » (Sylvain, 18/12/2026 : « je n'ai même pas le numéro du
    département ») : un nom de commune seul est ambigu."""
    dep = departement or departement_du_code(code)
    return f"{nom or code} ({dep})" if dep else (nom or code or "")


def _nom(commune):
    """Le nom d'un tuple de périmètre (code, nom, lat, lon, département)."""
    return nom_commune(commune[1], commune[0], commune[4] if len(commune) > 4 else None)


def _duree(minutes):
    minutes = max(0, round(minutes))
    if minutes < 60:
        return f"{minutes} min"
    heures, reste = divmod(minutes, 60)
    if heures >= 6 or reste < 8:
        return f"{heures + (1 if reste >= 45 else 0)} h"
    return f"{heures} h {reste:02d}"


def _heure(instant, reference):
    local, ref = timezone.localtime(instant), timezone.localtime(reference)
    texte = f"{local:%H}h{local:%M}"
    if local.date() == ref.date():
        return texte
    if local.date() == ref.date() + datetime.timedelta(days=1):
        return f"demain {texte}"
    return f"le {local:%d/%m} {texte}"


def tempo_en_dict(evenement):
    """Gardé avec l'alerte (champ `tempo`) : le tempo, et la cause en une phrase."""
    if not evenement.nature and not evenement.cause and not evenement.communes:
        return {}
    return {"nature": evenement.nature, "ou": evenement.ou or "", "cause": evenement.cause or "",
            **({"communes": sorted(evenement.communes)} if evenement.communes else {}),
            **{cle: getattr(evenement, cle).isoformat() for cle in ("observe_le", "attendu_le", "jusqu_le")
               if getattr(evenement, cle) is not None}}


def fin_de(evenement, maintenant):
    """Jusqu'à quand l'événement est là, à l'émission (18/12/2026) : la fin de la prévision, sinon
    le relevé où on l'a vu ; le suivi (core/suivi_alertes.py) la repousse tant qu'il dure."""
    if evenement.nature == "prevu":
        return evenement.jusqu_le or evenement.attendu_le or maintenant
    return evenement.observe_le or maintenant


#: Après sa fin, une alerte reste « terminée » deux heures, puis devient « ancienne » (grisée sur
#: la carte). Tant que l'événement a été vu il y a moins d'un quart d'heure, elle est « en cours ».
EN_COURS_TOLERANCE = datetime.timedelta(minutes=15)
ANCIENNE_APRES = datetime.timedelta(hours=2)


def etat(alerte, maintenant=None):
    """(« en_cours » | « terminee » | « ancienne », fin, minutes depuis la fin)."""
    maintenant = maintenant or timezone.now()
    remplacee = (alerte.tempo or {}).get("remplacee")
    if remplacee:
        fin = datetime.datetime.fromisoformat(remplacee["le"])
        depuis = max(maintenant - fin, datetime.timedelta(0))
        return ("terminee" if depuis <= ANCIENNE_APRES else "ancienne"), fin, round(depuis.total_seconds() / 60)
    fin = alerte.fin_le
    if fin is None:
        tempo = alerte.tempo or {}
        brut = tempo.get("jusqu_le") or tempo.get("observe_le")
        fin = datetime.datetime.fromisoformat(brut) if brut else alerte.emise_le
    depuis = maintenant - fin
    if depuis <= EN_COURS_TOLERANCE:
        return "en_cours", fin, 0
    minutes = round(depuis.total_seconds() / 60)
    return ("terminee" if depuis <= ANCIENNE_APRES else "ancienne"), fin, minutes


def texte_etat(alerte, maintenant=None):
    """« En cours (suivi au relevé de 14h20) », « Terminée depuis 3 h 10 »."""
    maintenant = maintenant or timezone.now()
    code, fin, minutes = etat(alerte, maintenant)
    if code == "en_cours":
        return f"En cours (relevé de {_heure(fin, maintenant)})" if alerte.suivi_le else "En cours"
    remplacee = (alerte.tempo or {}).get("remplacee")
    if remplacee:
        geste = "Remplacée par la vigilance" if remplacee.get("hausse") else "Vigilance redescendue à"
        return f"{geste} {COULEURS_VIGILANCE.get(remplacee.get('couleur'), 'vert')} ({_heure(fin, maintenant)})"
    return f"Terminée depuis {_duree(minutes)} (dernier relevé {_heure(fin, maintenant)})"


def texte_tempo(tempo, emise_le):
    """Le tempo en une phrase, à l'heure de l'alerte (18/12/2026) : « Détecté à l'instant
    (relevé de 10h40), sur Lanton en ce moment », « Prévu dans 3 h, vers 15h00, jusqu'à 18h00 »,
    « … ; atteindrait Lanton dans ~20 min ». Vide si la source ne dit pas l'heure."""
    if not tempo or not tempo.get("nature"):
        return ""

    def lire(cle):
        return datetime.datetime.fromisoformat(tempo[cle]) if tempo.get(cle) else None

    observe, attendu, jusqu = lire("observe_le"), lire("attendu_le"), lire("jusqu_le")
    ou = f", {tempo['ou']}" if tempo.get("ou") else ""
    if tempo["nature"] == "prevu":
        if attendu is None:
            return f"Prévu{ou}"
        ecart = (attendu - emise_le).total_seconds() / 60
        if ecart <= 10:
            phrase = "En cours ou imminent" + (f", jusqu'à {_heure(jusqu, emise_le)}" if jusqu else "")
        else:
            phrase = f"Prévu dans {_duree(ecart)}, vers {_heure(attendu, emise_le)}"
            if jusqu:
                phrase += f", jusqu'à {_heure(jusqu, emise_le)}"
        return phrase + ou + " (prévision)"
    if observe is None:
        return ""
    age = (emise_le - observe).total_seconds() / 60
    detecte = (f"Détecté à l'instant (relevé de {_heure(observe, emise_le)})" if age <= 12
               else f"Détecté il y a {_duree(age)} (relevé de {_heure(observe, emise_le)})")
    if tempo["nature"] == "estime" and attendu is not None:
        dans = (attendu - emise_le).total_seconds() / 60
        return (f"{detecte} ; atteindrait {tempo.get('ou') or 'le territoire'} "
                + (f"dans ~{_duree(dans)}, vers {_heure(attendu, emise_le)}" if dans > 2 else "d'un instant à l'autre")
                + " (notre estimation, s'il garde sa trajectoire)")
    return detecte + ou


def niveau_de_secteur(institution):
    """Le niveau du secteur surveillé : celui de la structure ; pour une association, son échelon
    d'intervention quand il est plus large que sa commune (18/12/2026 : l'Ordre de Malte 42
    intervient sur la Loire, pas seulement à Saint-Étienne)."""
    from .institution_attachment import est_type_associatif

    niveau = institution.secteur_niveau_effectif or "commune"
    type_ = getattr(institution, "type", None)
    echelon = (getattr(institution, "echelon_intervention", "") or "").lower()
    if type_ and est_type_associatif(type_.code) and echelon in ("epci", "departement"):
        niveau = echelon
    return niveau if niveau in NIVEAUX_LOCAUX else "commune"


def departement_de(institution):
    return institution.departement_code or (departement_du_code(institution.commune_code)
                                            if institution.commune_code else "")


def departements_voisins(code):
    """Les départements limitrophes, lus dans la table de référence Departement."""
    from .models import Departement

    if not code:
        return []
    return sorted(Departement.objects.filter(limitrophes__code=code).values_list("code", flat=True))


def nom_departement(code):
    """« Loire (42) »."""
    from .models import Departement

    nom = Departement.objects.filter(code=code).values_list("nom", flat=True).first()
    return f"{nom} ({code})" if nom else str(code or "")


def peut_voir_voisins(institution):
    """Une structure départementale peut cocher « alertes des départements voisins »."""
    return niveau_de_secteur(institution) == "departement" and bool(departement_de(institution))


def peut_voir_departement(institution):
    """Une commune (ou une intercommunalité) peut voir les alertes sur tout son département."""
    return niveau_de_secteur(institution) in ("commune", "epci") and bool(departement_de(institution))


def departement_de_regle(regle_ou_alerte):
    """Le département d'une règle ou d'une alerte : celui de sa coordination, sinon de l'institution."""
    from . import alertes_coordination

    return (alertes_coordination.departement_de(getattr(regle_ou_alerte, "equipe", None))
            or departement_de(regle_ou_alerte.institution))


def nom_de(regle_ou_alerte):
    """« Mairie de Lanton », « Réserve Résilience, Landes (40) »."""
    from . import alertes_coordination

    nom = regle_ou_alerte.institution.nom
    departement = alertes_coordination.departement_de(getattr(regle_ou_alerte, "equipe", None))
    return f"{nom}, {nom_departement(departement)}" if departement else nom


def perimetre_de(institution, portee="SECTEUR", equipe=None):
    """Le périmètre surveillé par les règles de cette portée, ou None (ni commune, ni secteur, ou
    portée non ouverte). SECTEUR : le secteur de la structure, plus les départements voisins si
    une structure départementale l'a coché. DEPARTEMENT : tout le département d'une commune qui
    l'a demandé (ses règles ont leurs propres seuils)."""
    from django.db.models import Q

    from .geo_lookup import communes_de_secteur
    from .models import Commune

    if equipe is not None:
        from .alertes_coordination import departement_de as departement_de_coordination
        departement = departement_de_coordination(equipe)
        communes = _communes(Commune.objects.filter(departement_code=departement)) if departement else []
        return Perimetre("departement", departement, communes) if communes else None
    if portee == "MODELE":
        return None
    if portee == "DEPARTEMENT":
        if not (institution.alertes_departement and peut_voir_departement(institution)):
            return None
        departement = departement_de(institution)
        communes = _communes(Commune.objects.filter(departement_code=departement))
        return Perimetre("departement", departement, communes) if communes else None
    niveau = niveau_de_secteur(institution)
    code = {"commune": institution.commune_code, "epci": institution.epci_code,
            "departement": departement_de(institution), "region": institution.region_code}.get(niveau)
    if not code:
        niveau, code = "commune", institution.commune_code
    if not code:
        return None
    codes = [code] if niveau == "commune" else (communes_de_secteur(niveau, code) or [])
    filtre, voisins = Q(code__in=codes), []
    if niveau == "departement" and institution.alertes_departements_voisins:
        voisins = departements_voisins(code)
        filtre |= Q(departement_code__in=voisins)
    communes = _communes(Commune.objects.filter(filtre))
    return Perimetre(niveau, code, communes, voisins) if communes else None


def _communes(requete):
    return [(c.code, c.nom or c.code, c.centre_latitude, c.centre_longitude, c.departement_code or "")
            for c in requete.exclude(centre_latitude=None).exclude(centre_longitude=None)
            .only("code", "nom", "centre_latitude", "centre_longitude", "departement_code")]


def libelle_perimetre(perimetre):
    """« Loire (42) et départements voisins : Allier (03), … », « commune Saint-Étienne (42) »."""
    if perimetre is None:
        return ""
    if perimetre.niveau == "departement":
        texte = f"département {nom_departement(perimetre.code)}"
        if perimetre.voisins:
            texte += " et départements voisins : " + ", ".join(nom_departement(d) for d in perimetre.voisins)
        return texte
    if perimetre.niveau == "commune" and len(perimetre.communes) == 1:
        return f"commune {_nom(perimetre.communes[0])}"
    return f"{perimetre.niveau} {perimetre.code}"


def _recent(instant, maintenant, duree):
    return instant is not None and maintenant - instant <= duree


def _lieu(perimetre, latitude, longitude):
    commune = perimetre.plus_proche(latitude, longitude)
    d = distance_km(latitude, longitude, commune[2], commune[3])
    if d < 1:
        return f"à {_nom(commune)}"
    from .lieu_radio import direction
    return f"à {d:.0f} km {direction(commune[2], commune[3], latitude, longitude)} de {_nom(commune)}"


# ── Les détecteurs ────────────────────────────────────────────────────────────
# Chacun : (perimetre, regle, maintenant, contexte) -> [Evenement]. `regle.seuils` porte aussi
# les réglages propres au phénomène (rayon…). Aucun ne lève pour une donnée manquante : il rend
# une liste vide.

def _seismes(perimetre, regle, maintenant, contexte):
    from .models import Seisme

    rayon = regle.reglage("rayon_km")
    if contexte.get("seismes") is not None:
        lus = contexte["seismes"]
    else:
        lus = [{"event_id": s.reference, "magnitude": s.magnitude, "latitude": s.location.y,
                "longitude": s.location.x, "lieu": s.lieu, "date": s.date}
               for s in Seisme.objects.filter(date__gte=maintenant - datetime.timedelta(hours=6), nature="earthquake",
                                              location__within=perimetre.polygone(rayon))]
    evenements = []
    dits = None
    for s in lus:
        d = perimetre.distance_km(s["latitude"], s["longitude"])
        if d > rayon:
            continue
        if dits is None:
            dits = _seismes_dits(regle, maintenant)
        evenements.append(Evenement(
            cle=_cle_seisme(s, dits), valeur=round(float(s["magnitude"]), 1),
            titre=f"Séisme de magnitude {float(s['magnitude']):.1f} {_lieu(perimetre, s['latitude'], s['longitude'])}",
            detail="Source : BCSF-Rénass / EMSC.", latitude=s["latitude"], longitude=s["longitude"],
            heure=s.get("date"), nature="observe" if s.get("date") else None, observe_le=s.get("date"),
            # Fort et tout proche : exceptionnel même un demi-degré sous le seuil.
            au_moins=EXCEPTIONNEL if d <= 30 and s["magnitude"] >= regle.seuil(EXCEPTIONNEL) - 0.5 else None))
    return evenements


#: Deux lectures du même séisme (comme verifier_alertes_sismiques) : 300 s et 50 km.
SEISME_MEME_SECONDES, SEISME_MEME_KM = 300, 50


def _seismes_dits(regle, maintenant):
    """[(clé, latitude, longitude, heure)] des séismes déjà annoncés à cette collectivité."""
    from .models import AlerteNaturelle

    dits = []
    for cle, lieu, tempo in AlerteNaturelle.objects.filter(
            institution_id=regle.institution_id, equipe_id=getattr(regle, "equipe_id", None), phenomene="SEISME", environment=regle.environment,
            emise_le__gte=maintenant - datetime.timedelta(hours=PAR_CODE["SEISME"].memoire_h)).exclude(
            lieu=None).values_list("cle", "lieu", "tempo"):
        try:
            heure = datetime.datetime.fromisoformat((tempo or {}).get("observe_le"))
        except (TypeError, ValueError):
            continue
        dits.append((cle, lieu.y, lieu.x, heure))
    return dits


def _cle_seisme(seisme, dits):
    """La clé d'un séisme : celle d'un séisme déjà annoncé à moins de 300 s et 50 km (23/12/2026),
    sinon son identifiant. L'identifiant est celui du catalogue qui l'a donné : vu d'abord par
    EMSC seul, puis par les deux catalogues, le même séisme changeait de clé et était redit."""
    date = seisme.get("date")
    if date is not None:
        for cle, latitude, longitude, heure in dits:
            try:
                if (abs((date - heure).total_seconds()) <= SEISME_MEME_SECONDES
                        and distance_km(seisme["latitude"], seisme["longitude"], latitude, longitude) <= SEISME_MEME_KM):
                    return cle
            except TypeError:
                continue
    return f"seisme-{seisme['event_id']}"


def _volcans(perimetre, regle, maintenant, contexte):
    from . import seismes

    evenements = []
    for volcan in seismes.activite_volcans(maintenant):
        if perimetre.distance_km(volcan["latitude"], volcan["longitude"]) > regle.reglage("rayon_km"):
            continue
        recents, avant = volcan["seismes_7_jours"], volcan["seismes_7_jours_precedents"]
        if recents < 5:
            continue
        rapport = round(recents / max(1, avant), 1)
        semaine = maintenant.isocalendar()
        evenements.append(Evenement(
            cle=f"volcan-{volcan['code']}-{semaine[0]}-{semaine[1]}", valeur=rapport,
            titre=f"{volcan['nom']} : sismicité en hausse ({recents} séismes en 7 jours, ×{rapport})",
            detail=f"Le niveau d'alerte est fixé par le préfet ; voir {volcan['observatoire']}.",
            latitude=volcan["latitude"], longitude=volcan["longitude"]))
    return evenements


def _vigilance_meteo(perimetre, regle, maintenant, contexte):
    from . import meteo_france
    from .models import VigilanceMeteo

    evenements = []
    for ligne in VigilanceMeteo.objects.filter(pk__in=perimetre.departements):
        if not _recent(ligne.releve_le, maintenant, meteo_france.FRAICHEUR_MAX):
            continue
        niveaux = meteo_france.niveaux_en_cours(ligne.detail, maintenant)
        for phenomene, niveau in niveaux.items():
            debut = niveau.get("debut")
            texte = meteo_france.texte_alerte(ligne.departement_code, phenomene, niveau, maintenant)
            # La couleur dans la clé (23/12/2026) : elle sert aussi aux canaux radio, où rouge
            # puis violet faisaient deux fois la même clé ; la souche garde l'anti-doublon.
            souche = f"vigilance-{ligne.departement_code}-{phenomene}-{debut.date() if debut else maintenant.date()}-"
            evenements.append(Evenement(
                cle=f"{souche}{niveau['couleur']}", souche=souche,
                suite=f"vigilance-{ligne.departement_code}-{phenomene}-",
                valeur=niveau["couleur"], titre=(f"{texte.split(' - ', 1)[0]} - "
                       f"{meteo_france.nom_departement(ligne.departement_code)} ({ligne.departement_code})"),
                detail=texte, nature="prevu", attendu_le=debut, jusqu_le=niveau.get("fin")))
        # Revenu au vert : sous tous les seuils, sert seulement à clore l'alerte en cours.
        evenements += [Evenement(cle=f"vigilance-{ligne.departement_code}-{p}-vert", valeur=1, titre="",
                                 suite=f"vigilance-{ligne.departement_code}-{p}-")
                       for p in meteo_france.PHENOMENES if p not in niveaux]
    return evenements


#: Une commune est représentée par son centre : sa limite peut en être à une dizaine de km.
MARGE_CENTRE_KM = 10
#: Au-delà, une commune n'est pas citée comme proche du tronçon.
PROCHE_DU_TRONCON_KM = 5


def _communes_du_troncon(perimetre, geometrie):
    """Les communes du périmètre, de la plus proche du tronçon à la plus éloignée : [(km, commune,
    latitude, longitude du point du tronçon)]. Distance au centre de la commune."""
    from django.contrib.gis.geos import Point

    # Degrés de longitude ramenés à l'échelle de ceux de latitude : le plus proche est le bon.
    echelle = max(0.2, math.cos(math.radians(geometrie.centroid.y)))
    lignes = [[(x * echelle, y) for x, y, *_ in ligne] for ligne in geometrie.coords]
    from django.contrib.gis.geos import LineString, MultiLineString
    trace = MultiLineString([LineString(l) for l in lignes if len(l) > 1])
    rangees = sorted(((trace.distance(Point(c[3] * echelle, c[2])) * 111.0, c) for c in perimetre.communes),
                     key=lambda r: r[0])
    if not rangees:
        return [], None
    c = rangees[0][1]
    x, y = min((p for l in lignes for p in l), key=lambda p: (p[0] - c[3] * echelle) ** 2 + (p[1] - c[2]) ** 2)
    return rangees, (y, x / echelle)


def _crues(perimetre, regle, maintenant, contexte):
    from . import vigilance_crues
    from .models import TronconVigilanceCrues

    evenements = []
    for troncon in TronconVigilanceCrues.objects.filter(geometrie__intersects=perimetre.polygone(regle.reglage("rayon_km"))):
        if not _recent(troncon.releve_le, maintenant, datetime.timedelta(hours=12)):
            continue
        couleur = vigilance_crues.COULEURS.get(troncon.niveau, "")
        commun = dict(cle=f"crue-{troncon.code}-{troncon.niveau}", suite=f"crue-{troncon.code}-",
                      valeur=troncon.niveau or 0)
        if (troncon.niveau or 0) < 2:   # vert : sert seulement à clore l'alerte en cours
            evenements.append(Evenement(titre=f"Vigilance crues {couleur} : {troncon.nom or troncon.code}", **commun))
            continue
        # Quel cours d'eau, et où (Sylvain, 01/01/2027 : « je ne sais pas quel secteur est concerné »).
        rangees, point = _communes_du_troncon(perimetre, troncon.geometrie)
        # Le rectangle du périmètre déborde chez les voisins (le Célé, à 37 km de la première
        # commune surveillée, 01/01/2027) : seules comptent les communes elles-mêmes.
        if rangees and rangees[0][0] > regle.reglage("rayon_km") + MARGE_CENTRE_KM:
            continue
        proches = [c for km, c in rangees if km <= PROCHE_DU_TRONCON_KM]
        citees = proches or [c for _km, c in rangees[:1]]
        detail = f"Tronçon surveillé : {troncon.nom or troncon.code}. "
        if proches:
            detail += f"Communes de votre secteur à moins de {PROCHE_DU_TRONCON_KM} km : " + ", ".join(
                _nom(c) for c in proches[:8]) + (f" et {len(proches) - 8} autres" if len(proches) > 8 else "") + ". "
        elif rangees:
            detail += f"Commune de votre secteur la plus proche : {_nom(citees[0])}, à {rangees[0][0]:.0f} km. "
        evenements.append(Evenement(
            titre=f"Vigilance crues {couleur} : {troncon.nom or f'tronçon {troncon.code}'}"
                  + (f", vers {_nom(citees[0])}" if citees else ""),
            detail=detail + "Source : Vigicrues.",
            latitude=point[0] if point else None, longitude=point[1] if point else None, **commun))
    return evenements


def _montee_eau(perimetre, regle, maintenant, contexte):
    from .models import StationHydrometrique

    rayon = regle.reglage("rayon_km")
    evenements = []
    for station in StationHydrometrique.objects.filter(location__within=perimetre.polygone(rayon)).exclude(variation_3h_cm=None):
        if not _recent(station.hauteur_le, maintenant, datetime.timedelta(hours=3)):
            continue
        if perimetre.distance_km(station.location.y, station.location.x) > rayon:
            continue
        evenements.append(Evenement(
            cle=f"montee-{station.code}", valeur=round(station.variation_3h_cm),
            titre=f"{station.cours_eau or 'Cours d’eau'} à {station.nom} : +{station.variation_3h_cm:.0f} cm en 3 h",
            detail=(f"Station {_lieu(perimetre, station.location.y, station.location.x)}. "
                    + (f"Hauteur mesurée : {station.hauteur_m:.2f} m. " if station.hauteur_m is not None else "")
                    + "Source : Hub'Eau."),
            latitude=station.location.y, longitude=station.location.x, nature="observe", observe_le=station.hauteur_le))
    return evenements


def _surcote(perimetre, regle, maintenant, contexte):
    from .models import Maregraphe

    rayon = regle.reglage("rayon_km")
    evenements = []
    for maregraphe in Maregraphe.objects.filter(location__within=perimetre.polygone(rayon)).exclude(surcote_cm=None):
        if not _recent(maregraphe.niveau_le, maintenant, datetime.timedelta(hours=3)):
            continue
        if perimetre.distance_km(maregraphe.location.y, maregraphe.location.x) > rayon:
            continue
        evenements.append(Evenement(
            cle=f"surcote-{maregraphe.code}", valeur=maregraphe.surcote_cm,
            titre=f"Mer au-dessus de la marée prévue à {maregraphe.nom} : +{maregraphe.surcote_cm} cm",
            detail=f"Marégraphe {_lieu(perimetre, maregraphe.location.y, maregraphe.location.x)}. "
                   "Source : Shom, réseau REFMAR.", latitude=maregraphe.location.y, longitude=maregraphe.location.x,
            nature="observe", observe_le=maregraphe.niveau_le))
    return evenements


def _restrictions_eau(perimetre, regle, maintenant, contexte):
    from . import restrictions_eau
    from .models import RestrictionEau

    evenements = []
    for ligne in RestrictionEau.objects.filter(departement_code__in=perimetre.departements):
        if ligne.niveau not in restrictions_eau.NIVEAUX:
            continue
        rang = restrictions_eau.NIVEAUX.index(ligne.niveau) + 1
        evenements.append(Evenement(
            cle=f"restriction-{ligne.departement_code}-{ligne.niveau}", valeur=rang,
            titre=f"Restrictions d'eau : {restrictions_eau.LIBELLES.get(ligne.niveau, ligne.niveau)}, {nom_departement(ligne.departement_code)}",
            detail="Source : VigiEau."))
    return evenements


def _orages(perimetre, regle, maintenant, contexte):
    from . import alerte_orage
    from .models import CelluleOrage

    codes = perimetre.codes
    evenements = []
    dites = _communes_d_orage_dites(regle, maintenant)
    for cellule in CelluleOrage.objects.filter(heure_image__gte=maintenant - datetime.timedelta(minutes=20)):
        touchees = [c for c in cellule.communes_touchees or [] if c.get("code") in codes]
        # Pas encore là, mais sur la trajectoire dans l'heure (18/12/2026, « prévu dans… ») :
        # notre estimation, annoncée comme telle, sous une clé à part pour que l'arrivée soit
        # redite.
        atteintes = sorted((c for c in cellule.communes_estimees or [] if c.get("code") in codes),
                           key=lambda c: c.get("dans_min") or 0)
        if not touchees and not atteintes:
            continue
        # Les signes réellement relevés, nommés (18/12/2026) : plus de « grêle ou rotation ».
        signes = alerte_orage.signes_violents(cellule)
        # La cause d'abord (« pluie intense ou grêle ou rotation ? », Sylvain, 18/12/2026).
        cause = cause_courte(signes)
        precis = f"{cellule.max_mmh:.0f} mm/h"
        commun = dict(
            valeur=round(cellule.max_mmh), latitude=cellule.centre.y, longitude=cellule.centre.x,
            au_moins=EXCEPTIONNEL if signes else None, declencheurs=alerte_orage.declencheurs(cellule, codes),
            carte=alerte_orage.instantane(cellule, perimetre), observe_le=cellule.heure_image,
            cause=(signes[0] if signes else alerte_orage.declencheurs(cellule, codes)[0]),
            detail=(f"Se déplace vers {orages_vers(cellule.cap_deg)} à {cellule.vitesse_kmh} km/h. "
                    if cellule.cap_deg is not None and cellule.vitesse_kmh else "") + "Source : radars Météo-France.")
        if touchees:
            noms = ", ".join(nom_commune(c.get("nom"), c["code"]) for c in touchees[:4])
            evenement = Evenement(cle=f"orage-{cellule.identifiant}", titre=f"{cause} : orage sur {noms}, {precis}",
                                  nature="observe", ou=f"sur {noms} en ce moment",
                                  communes=[c["code"] for c in touchees], **commun)
            if not _orage_deja_dit(evenement, regle, dites, ("observe",)):
                evenements.append(evenement)
        else:
            premiere = atteintes[0]
            dans = premiere.get("dans_min")
            nom = nom_commune(premiere.get("nom"), premiere["code"])
            evenement = Evenement(
                cle=f"orage-approche-{cellule.identifiant}",
                titre=f"{cause} : orage en approche de {nom}" + (f", dans ~{dans} min" if dans is not None else "") + f", {precis}",
                nature="estime", ou=nom,
                attendu_le=cellule.heure_image + datetime.timedelta(minutes=dans) if dans is not None else None,
                communes=[c["code"] for c in atteintes], **commun)
            if not _orage_deja_dit(evenement, regle, dites, ("observe", "estime")):
                evenements.append(evenement)
    return evenements


_RANG_NIVEAU = {ALERTE: 1, EXCEPTIONNEL: 2}


def _communes_d_orage_dites(regle, maintenant):
    """{(nature, code commune): rang du niveau le plus haut} des orages annoncés à cette règle
    dans la mémoire du phénomène (23/12/2026)."""
    from .models import AlerteNaturelle

    dites = {}
    if getattr(regle, "institution_id", None) is None:
        return dites
    for niveau, tempo in AlerteNaturelle.objects.filter(
            institution_id=regle.institution_id, equipe_id=getattr(regle, "equipe_id", None), phenomene="ORAGES", environment=regle.environment,
            emise_le__gte=maintenant - datetime.timedelta(hours=PAR_CODE["ORAGES"].memoire_h),
    ).values_list("niveau", "tempo"):
        tempo = tempo or {}
        for code in tempo.get("communes") or []:
            cle = (tempo.get("nature"), code)
            dites[cle] = max(dites.get(cle, 0), _RANG_NIVEAU.get(niveau, 0))
    return dites


def _orage_deja_dit(evenement, regle, dites, natures):
    """Vrai si toutes les communes de cet orage ont déjà été annoncées, au même niveau ou plus
    haut (23/12/2026) : l'identifiant d'une cellule ne survit ni à une image manquée, ni à une
    fusion, ni à un passage sous le seuil, et le même orage était réannoncé aux mêmes communes."""
    if not evenement.communes or not dites:
        return False
    rang = _RANG_NIVEAU.get(niveau_de(PAR_CODE["ORAGES"], regle, evenement), 0)
    if not rang:
        return False
    return all(max(dites.get((nature, code), 0) for nature in natures) >= rang for code in evenement.communes)


def orages_vers(cap):
    from .orages import vers
    return f"{vers(cap)} ({cap}°)"


def cause_courte(signes):
    """La cause d'un orage en tête de titre : « Grêle prévue par Météo-France », « Pluie intense »."""
    cause = _signe_court(signes) if signes else "Pluie intense"
    return cause[:1].upper() + cause[1:]


def _signe_court(signes):
    """Le premier signe de violence, en quelques mots, pour un titre (« grêle prévue par Météo-France »)."""
    premier = signes[0]
    for cle, court in (("Rotation", "rotation au Doppler"), ("débris", "débris, tornade probable"),
                       ("double polarisation", "grêle détectée au radar"), ("Grêle probable", "grêle probable au radar"),
                       ("Grêle prévue", "grêle prévue par Météo-France")):
        if cle in premier:
            reste = len(signes) - 1
            return court + (f" et {reste} autre{'s' if reste > 1 else ''} signe{'s' if reste > 1 else ''}" if reste else "")
    return premier


def _foudre(perimetre, regle, maintenant, contexte):
    from . import foudre
    from .meteo_france import fuseau_de
    from .models import ImpactFoudre, ProduitFoudre

    rayon = regle.reglage("rayon_km")
    # Les 15 minutes qui finissent avec la dernière tranche reçue (23/12/2026), pas avec
    # l'horloge : les produits paraissent 10 à 20 minutes après coup, et la fenêtre à l'horloge
    # ne comptait qu'une partie des éclairs, ou aucun quand le produit avait du retard.
    dernier = ProduitFoudre.objects.filter(fin__lte=maintenant).order_by("-fin").first()
    if dernier is None or maintenant - dernier.fin > foudre.FRAICHEUR_MAX:
        return []
    fin = dernier.fin
    impacts = [i for i in ImpactFoudre.objects.filter(instant__gt=fin - datetime.timedelta(minutes=15), instant__lte=fin,
                                                      location__within=perimetre.polygone(rayon)).only("location", "instant")
               if perimetre.distance_km(i.location.y, i.location.x) <= rayon]
    if not impacts:
        return []
    proche = min(impacts, key=lambda i: perimetre.distance_km(i.location.y, i.location.x))
    ici = _lieu(perimetre, proche.location.y, proche.location.x)
    heure = fin.replace(minute=0, second=0, microsecond=0)
    local = fin.astimezone(fuseau_de(perimetre.departements[0] if perimetre.departements else None))
    return [Evenement(cle=f"foudre-{heure:%Y%m%d%H}", souche="foudre-", par_portee=True, valeur=len(impacts),
                      titre=f"Foudre : {len(impacts)} impact(s) en 15 minutes, le plus proche {ici} "
                            f"(jusqu'à {local:%H}h{local:%M}, heure locale)",
                      detail=f"Impacts à moins de {rayon:.0f} km de votre secteur. Source : EUMETSAT (MTG), produits parus "
                             "10 à 20 minutes après les éclairs.",
                      latitude=proche.location.y, longitude=proche.location.x,
                      nature="observe", observe_le=max(i.instant for i in impacts))]


def _rangs(png, points):
    """Rang de palette aux points d'une image de `rafales.peindre_rangs`, image ouverte une fois."""
    import io

    from PIL import Image

    from . import pluie, rafales

    image = Image.open(io.BytesIO(png))
    ouest, sud, est, nord = rafales.EMPRISE_IMAGE
    haut, bas = pluie._mercator(nord), pluie._mercator(sud)
    rangs = []
    for latitude, longitude in points:
        if not (ouest <= longitude <= est and sud <= latitude <= nord):
            rangs.append(None)
            continue
        colonne = min(image.width - 1, int((longitude - ouest) / (est - ouest) * image.width))
        ligne = min(image.height - 1, int((haut - pluie._mercator(latitude)) / (haut - bas) * image.height))
        rangs.append(image.getpixel((colonne, ligne)))
    return rangs


def _images_a_venir(modele, maintenant, heures):
    return list(modele.objects.filter(echeance__gte=maintenant - datetime.timedelta(minutes=30),
                                      echeance__lte=maintenant + datetime.timedelta(hours=heures)).order_by("echeance"))


def _rafales(perimetre, regle, maintenant, contexte):
    from . import rafales
    from .models import ImageRafales

    points = [(c[2], c[3]) for c in perimetre.communes]
    pire, ou, quand = 0, None, None
    for image in _images_a_venir(ImageRafales, maintenant, 6):
        for rang, commune in zip(_rangs(bytes(image.image), points), perimetre.communes):
            palier = rafales.SEUILS_KMH[rang - 1] if rang else 0
            if palier > pire:
                pire, ou, quand = palier, commune, image.echeance
    if not pire:
        return []
    return [Evenement(cle=f"rafales-{maintenant:%Y%m%d}", souche="rafales-", par_portee=True, valeur=pire,
                      titre=f"Rafales de {pire} km/h ou plus prévues à {_nom(ou)}",
                      detail=f"Vers {timezone.localtime(quand):%H h %M}. Source : Météo-France (prévision immédiate).",
                      latitude=ou[2], longitude=ou[3], nature="prevu", attendu_le=quand, ou=f"à {_nom(ou)}")]


#: Gravité des précipitations d'hiver, du plus bénin au plus dangereux (échelle des seuils).
GRAVITE_HIVER = {"GRESIL": 1, "NEIGE_HUMIDE": 1, "NEIGE": 2, "VERGLAS": 3, "GRELE": 4}


def _precipitations_hiver(perimetre, regle, maintenant, contexte):
    from . import precipitations_hiver
    from .models import ImagePrecipitationHiver

    libelles = {cle: libelle for cle, libelle, _t, _c in precipitations_hiver.FAMILLES}
    points = [(c[2], c[3]) for c in perimetre.communes]
    pire, famille, ou, quand = 0, None, None, None
    for image in _images_a_venir(ImagePrecipitationHiver, maintenant, 6):
        for rang, commune in zip(_rangs(bytes(image.image), points), perimetre.communes):
            cle = precipitations_hiver.FAMILLES[rang - 1][0] if rang else ""
            if GRAVITE_HIVER.get(cle, 0) > pire:
                pire, famille, ou, quand = GRAVITE_HIVER[cle], cle, commune, image.echeance
    if not pire:
        return []
    return [Evenement(cle=f"hiver-{famille}-{maintenant:%Y%m%d}", souche=f"hiver-{famille}-", par_portee=True, valeur=pire,
                      titre=f"{libelles[famille]} prévue à {_nom(ou)}",
                      detail="Dans les six heures. Source : Météo-France (prévision immédiate).",
                      latitude=ou[2], longitude=ou[3], nature="prevu", attendu_le=quand, ou=f"à {_nom(ou)}")]


def _pluie(perimetre, regle, maintenant, contexte):
    from .models import CumulPluieCommune

    from .orages import derniere_image_pluie

    # Cumuls périmés (radar muet depuis 40 min) : pas d'alerte. La table n'est réécrite que pour
    # les communes qui changent (orages.ecrire_cumuls) : la fraîcheur se lit sur la dernière image.
    derniere = derniere_image_pluie()
    if derniere is None or derniere < maintenant - datetime.timedelta(minutes=40):
        return []
    noms = {c[0]: c for c in perimetre.communes}
    pire = CumulPluieCommune.objects.filter(commune_code__in=list(noms)).order_by("-mm_1h").first()
    if pire is None or not pire.mm_1h:
        return []
    commune = noms[pire.commune_code]
    return [Evenement(cle=f"pluie-{pire.commune_code}-{maintenant:%Y%m%d%H}", souche=f"pluie-{pire.commune_code}-",
                      valeur=round(pire.mm_1h),
                      titre=f"Pluie intense à {_nom(commune)} : {pire.mm_1h:.0f} mm en 1 h",
                      detail=f"{pire.mm_3h:.0f} mm en 3 h, {pire.mm_24h:.0f} mm en 24 h. Source : radars Météo-France.",
                      latitude=commune[2], longitude=commune[3], nature="observe", observe_le=derniere,
                      ou=f"à {_nom(commune)}")]


def _cumul_pluie(perimetre, regle, maintenant, contexte):
    """La pluie tombée en 24 h PLUS celle attendue dans les 24 h (01/01/2027, « en prenant les
    cumuls passés et à venir ») : la même averse ne fait pas les mêmes dégâts sur un sol déjà
    gorgé. Un seul événement par périmètre, pour la commune la plus touchée."""
    from . import cumuls_pluie

    episodes = cumuls_pluie.episodes(perimetre.communes, maintenant, contexte)
    seuil = regle.seuil(ALERTE)
    touchees = sorted((e for e in episodes if round(e["total"]) >= seuil), key=lambda e: -e["total"])
    if not touchees:
        return []
    pire = touchees[0]
    commune, total = pire["commune"], round(pire["total"])
    a_venir = min(total, round(pire["attendu"][24]))
    debut, fin = _heure(pire["debut"], maintenant), _heure(pire["fin"], maintenant)
    autour = max((a["max_autour_mm"] for a in cumuls_pluie._attendu_au_point(commune[2], commune[3], maintenant)
                  if a["heures"] == 24), default=0)
    if pire["tombe"] is None:
        parts, releves = f"{a_venir} mm attendus", ["Déjà tombé : inconnu, le radar ne répond plus. Le total réel peut être plus élevé."]
    else:
        parts = f"{total - a_venir} tombés, {a_venir} attendus"
        releves = [f"Déjà tombé en 24 h, jusqu'à {debut} : {total - a_venir} mm (radar)."]
        from .models import ImageRadarOrage
        from .orages import FENETRES_CUMUL
        recues = ((ImageRadarOrage.objects.filter(zone="METROPOLE").order_by("-heure").only("images_par_fenetre").first()
                   or ImageRadarOrage()).images_par_fenetre or {}).get("24h")
        if recues is not None and recues < FENETRES_CUMUL["24h"] * 0.95:
            releves.append("Il manque des images du radar : il est peut-être tombé davantage.")
    releves.append(f"Attendu de {debut} à {fin} : {a_venir} mm (Météo-France)"
                   + (f", jusqu'à {autour:.0f} mm à moins de 10 km." if autour >= pire["attendu"][24] + 5 else "."))
    if pire["tombe"] is not None and pire["tombe"] >= seuil:
        franchi = "déjà dépassés"
    else:
        heures = next(h for h in sorted(pire["attendu"]) if round((pire["tombe"] or 0) + pire["attendu"][h]) >= seuil)
        franchi = f"atteints d'ici {_heure(pire['debut'] + datetime.timedelta(hours=heures), maintenant)}"
    detail = "L'endroit exact des plus fortes pluies reste incertain. Sources : radars et prévision Météo-France."
    if len(touchees) > 1:
        suite = ", ".join(f"{_nom(e['commune'])} {round(e['total'])} mm" for e in touchees[:8])
        detail = (f"{len(touchees)} communes à {seuil:.0f} mm ou plus : {suite}"
                  + (f" et {len(touchees) - 8} autres" if len(touchees) > 8 else "") + f". {detail}")
    return [Evenement(cle=f"cumul-pluie-{maintenant:%Y%m%d%H}", souche="cumul-pluie-", par_portee=True, valeur=total,
                      titre=f"Fort cumul de pluie à {_nom(commune)} : {total} mm ({parts})", detail=detail,
                      latitude=commune[2], longitude=commune[3], nature="prevu", attendu_le=pire["debut"],
                      jusqu_le=pire["fin"], ou=f"à {_nom(commune)}", declencheurs=releves,
                      cause=f"{seuil:.0f} mm {franchi}, pluie tombée et pluie attendue additionnées")]


def _foyers(perimetre, regle, maintenant, contexte):
    from .models import FoyerActif

    rayon = regle.reglage("rayon_km")
    foyers = [f for f in FoyerActif.objects.filter(date__gte=maintenant - datetime.timedelta(hours=24), source_fixe=False,
                                                   location__within=perimetre.polygone(rayon))
              if perimetre.distance_km(f.location.y, f.location.x) <= rayon]
    if not foyers:
        return []
    proche = min(foyers, key=lambda f: perimetre.distance_km(f.location.y, f.location.x))
    maille = f"{round(proche.location.y * 20)}-{round(proche.location.x * 20)}"
    return [Evenement(cle=f"foyers-{maille}-{maintenant:%Y%m%d}", souche=f"foyers-{maille}-", valeur=len(foyers),
                      titre=f"Feu possible : {len(foyers)} détection(s) satellite {_lieu(perimetre, proche.location.y, proche.location.x)}",
                      detail="Écobuages et brûlages donnent aussi des détections : à vérifier. Source : NASA FIRMS.",
                      latitude=proche.location.y, longitude=proche.location.x,
                      nature="observe", observe_le=max(f.date for f in foyers))]


def _feu_suivi(perimetre, regle, maintenant, contexte):
    from .models import FeuSuivi

    rayon = regle.reglage("rayon_km")
    evenements = []
    from . import feux_mtg

    for feu in FeuSuivi.objects.filter(statut="actif", source_fixe=False, centre__within=perimetre.polygone(rayon)):
        # « Actif » se mesure au dernier fichier lu ; si les fichiers ne paraissent plus, le feu
        # le restait 48 h (23/12/2026) : il faut l'avoir vu récemment à l'horloge.
        if not _recent(feu.dernier_vu, maintenant, feux_mtg.FRAICHEUR_MAX):
            continue
        d = perimetre.distance_km(feu.centre.y, feu.centre.x)
        if d > rayon:
            continue
        evenements.append(Evenement(
            cle=f"feu-mtg-{feu.identifiant}", valeur=round(feu.puissance_max_mw),
            titre=f"Feu suivi par satellite {_lieu(perimetre, feu.centre.y, feu.centre.x)} ({feu.puissance_max_mw:.0f} MW)",
            detail="Source : EUMETSAT LSA SAF (MTG), toutes les dix minutes.",
            latitude=feu.centre.y, longitude=feu.centre.x, au_moins=EXCEPTIONNEL if d <= 5 else None,
            nature="observe", observe_le=feu.dernier_vu))
    return evenements


def _danger_feu(perimetre, regle, maintenant, contexte):
    from . import meteo_forets
    from .models import DangerFeuForet

    from zoneinfo import ZoneInfo

    paris = ZoneInfo("Europe/Paris")
    aujourd_hui = maintenant.astimezone(paris).date()
    evenements = []
    for ligne in DangerFeuForet.objects.filter(pk__in=perimetre.departements).exclude(niveau_demain=None):
        if not _recent(ligne.releve_le, maintenant, datetime.timedelta(hours=36)):
            continue
        # Le jour réellement décrit (23/12/2026) : la carte de 17 h, encore en base le lendemain
        # matin, était annoncée « demain » alors qu'elle valait pour le jour même. La date est
        # écrite ; la clé porte ce jour, pas celui du serveur en UTC.
        jour = meteo_forets.jour_de_validite(ligne.releve_le)
        if jour < aujourd_hui:
            continue
        quand_ = ("aujourd'hui" if jour == aujourd_hui else "demain" if jour == aujourd_hui + datetime.timedelta(days=1)
                  else "")
        jour_texte = f"le {jour:%d/%m}" + (f" ({quand_})" if quand_ else "")
        souche = f"danger-feu-{ligne.departement_code}-"
        evenements.append(Evenement(
            cle=f"{souche}{ligne.niveau_demain}-{jour:%Y%m%d}", souche=souche, valeur=ligne.niveau_demain,
            titre=f"Danger de feu de forêt {meteo_forets.NIVEAUX.get(ligne.niveau_demain, '')} {jour_texte}, "
                  f"{nom_departement(ligne.departement_code)}",
            detail="Source : Météo-France, météo des forêts.", nature="prevu",
            attendu_le=datetime.datetime.combine(jour, datetime.time(0, 0), tzinfo=paris)))
    return evenements


def _orage_feu(perimetre, regle, maintenant, contexte):
    from . import orages_de_feu
    from .models import PotentielOrageFeu

    pire, ou, quand = 0, None, None
    for grille in _images_a_venir(PotentielOrageFeu, maintenant, 24):
        rangs = orages_de_feu.decoder(grille.grilles, grille.largeur, grille.hauteur)["rang"]
        for commune in perimetre.communes:
            colonne = min(grille.largeur - 1, max(0, round((commune[3] - grille.ouest) / orages_de_feu.PAS_DEGRES)))
            ligne = min(grille.hauteur - 1, max(0, round((grille.nord - commune[2]) / orages_de_feu.PAS_DEGRES)))
            palier = int(rangs[ligne, colonne])
            if palier > pire:
                pire, ou, quand = palier, commune, grille.echeance
    if not pire:
        return []
    return [Evenement(cle=f"orage-feu-{pire}-{maintenant:%Y%m%d}", souche="orage-feu-", par_portee=True, valeur=pire,
                      titre=f"Potentiel d'orage de feu {orages_de_feu.LIBELLES.get(pire)} vers {_nom(ou)}",
                      detail=f"Échéance {timezone.localtime(quand):%d/%m %H h}. Estimation Assista-Crise (modèle ARPEGE).",
                      latitude=ou[2], longitude=ou[3], nature="prevu", attendu_le=quand, ou=f"vers {_nom(ou)}")]


def _zones_brulees(perimetre, regle, maintenant, contexte):
    from .models import ZoneBrulee

    rayon = regle.reglage("rayon_km")
    evenements = []
    for zone in ZoneBrulee.objects.filter(date_feu__gte=maintenant - datetime.timedelta(days=3),
                                          location__within=perimetre.polygone(rayon)):
        if perimetre.distance_km(zone.location.y, zone.location.x) > rayon:
            continue
        evenements.append(Evenement(
            cle=f"brulee-{zone.reference}", valeur=round(zone.surface_ha),
            titre=f"Surface brûlée de {zone.surface_ha:.0f} ha {_lieu(perimetre, zone.location.y, zone.location.x)}",
            detail="© Union européenne, Copernicus EFFIS.", latitude=zone.location.y, longitude=zone.location.x))
    return evenements


def _avalanche(perimetre, regle, maintenant, contexte):
    from . import avalanche
    from .models import RisqueAvalanche

    evenements = []
    # Les massifs qui contiennent une commune du périmètre (23/12/2026) : le rectangle des
    # centres, sans marge, était réduit à un point pour une commune seule et débordait chez les
    # voisins pour une interco.
    for massif in RisqueAvalanche.objects.filter(geometrie__intersects=perimetre.points()):
        # Bulletin périmé : ni alerte sur un vieil indice, ni silence sur la hausse du jour --
        # le relevé en panne est signalé par la supervision (23/12/2026).
        if massif.valide_jusqu_a is not None and massif.valide_jusqu_a < maintenant:
            continue
        risque = max(massif.risque or 0, massif.risque_demain or 0)
        if not risque:
            continue
        evenements.append(Evenement(
            cle=f"avalanche-{massif.massif_code}-{risque}-{(massif.publie_le or maintenant):%Y%m%d}", valeur=risque,
            titre=f"Risque d'avalanche {avalanche.NIVEAUX.get(risque, risque)} ({risque}/5) : massif {massif.nom}",
            detail=(massif.commentaire or "") + " Source : Météo-France, bulletin d'estimation du risque d'avalanche."))
    return evenements


def _qualite_air(perimetre, regle, maintenant, contexte):
    from . import qualite_air
    from .models import PointQualiteAir

    rayon = regle.reglage("rayon_km")
    evenements = []
    for point in PointQualiteAir.objects.filter(location__within=perimetre.polygone(rayon)):
        if not _recent(point.mesure_le, maintenant, datetime.timedelta(hours=4)):
            continue
        if perimetre.distance_km(point.location.y, point.location.x) > rayon:
            continue
        evenements.append(Evenement(
            cle=f"air-{point.code}-{point.indice}-{maintenant:%Y%m%d}", souche=f"air-{point.code}-", valeur=point.indice,
            titre=f"Qualité de l'air {qualite_air.LIBELLES.get(point.indice, '')} à {point.nom}",
            detail=f"Point {_lieu(perimetre, point.location.y, point.location.x)}. Source : {qualite_air.ATTRIBUTION}.",
            latitude=point.location.y, longitude=point.location.x))
    return evenements


def _radioactivite(perimetre, regle, maintenant, contexte):
    from .models import MesureRadioactivite
    from .radioactivite import MESURES_CONFIRMEES, debit_confirme

    rayon = regle.reglage("rayon_km")
    evenements = []
    for balise in MesureRadioactivite.objects.filter(valide=True, location__within=perimetre.polygone(rayon)):
        if not balise.bruit_de_fond_nsv_h or not _recent(balise.mesure_le, maintenant, datetime.timedelta(hours=6)):
            continue
        if perimetre.distance_km(balise.location.y, balise.location.x) > rayon:
            continue
        # Le seuil doit être atteint par chacune des dernières mesures, jamais par une seule.
        debit = debit_confirme(balise.recentes)
        if debit is None:
            continue
        rapport = round(debit / balise.bruit_de_fond_nsv_h, 1)
        evenements.append(Evenement(
            cle=f"radio-{balise.station}-{maintenant:%Y%m%d}", souche=f"radio-{balise.station}-", valeur=rapport,
            titre=f"Radioactivité ambiante ×{rapport} à la balise {balise.nom}",
            detail=f"Balise {_lieu(perimetre, balise.location.y, balise.location.x)}. {debit:.0f} nSv/h au moins sur {MESURES_CONFIRMEES} mesures de suite, pour un bruit de fond de {balise.bruit_de_fond_nsv_h:.0f}. "
                   "Une forte pluie peut faire monter la mesure une à deux heures. Source : ASNR, Téléray.",
            latitude=balise.location.y, longitude=balise.location.x))
    return evenements


# ── Le catalogue ──────────────────────────────────────────────────────────────

Phenomene = namedtuple(
    "Phenomene",
    "code libelle famille source unite alerte exceptionnel minimum maximum pas radio memoire_h reglages detecter "
    "type_crise rapide echelle",
)

H = datetime.timedelta(hours=1)


def _alertes_territoire(nature):
    """Détecteur des phénomènes CYCLONE et TSUNAMI (19/12/2026) : les alertes déclarées par la
    sécurité civile du territoire (core/alertes_territoire.py) qui touchent le périmètre. La
    phase est dans la clé : chaque nouvelle phase est un nouvel événement."""
    def detecter(perimetre, regle, maintenant, contexte):
        from . import alertes_territoire

        evenements = []
        codes = perimetre.codes
        for alerte in alertes_territoire.en_cours(environment=regle.environment).filter(
                nature=nature, territoire__in=perimetre.departements):
            if alerte.communes and not codes & set(alerte.communes):
                continue
            evenements.append(Evenement(
                cle=f"territoire-{alerte.pk}-{alerte.niveau}",
                valeur=alertes_territoire.rang(alerte.nature, alerte.niveau),
                titre=alertes_territoire.titre_de(alerte), detail=alertes_territoire.texte_de(alerte),
                nature="observe", observe_le=alerte.modifiee_le,
                cause=f"déclarée par {alerte.declaree_par.nom}" if alerte.declaree_par_id else "déclarée"))
        return evenements
    return detecter


def _p(code, libelle, famille, source, unite, alerte, exceptionnel, minimum, maximum, detecter, pas=1, radio=True,
       memoire_h=24, reglages=None, type_crise="AUTRE", rapide=False, echelle=None):
    return Phenomene(code, libelle, famille, source, unite, alerte, exceptionnel, minimum, maximum, pas, radio,
                     memoire_h, reglages or {}, detecter, type_crise, rapide, echelle)


COULEURS_VIGILANCE = {2: "jaune", 3: "orange", 4: "rouge", 5: "violet"}

CATALOGUE = [
    _p("SEISME", "Séisme", "Terre", "SEISMES", "magnitude", 3.5, 4.5, 2.0, 7.0, _seismes, pas=0.1,
       reglages={"rayon_km": (100, 10, 300)}, type_crise="CATASTROPHE_NATURELLE", rapide=True, memoire_h=24 * 7),
    _p("VOLCAN", "Activité volcanique (outre-mer)", "Terre", "SEISMES", "× semaine passée", 3, 10, 2, 50, _volcans,
       reglages={"rayon_km": (250, 20, 500)}, memoire_h=24 * 7, type_crise="CATASTROPHE_NATURELLE"),
    _p("VIGILANCE_METEO", "Vigilance Météo-France", "Météo", "VIGILANCE_METEO", "couleur", 3, 4, 2, 5, _vigilance_meteo,
       echelle=COULEURS_VIGILANCE, type_crise="CATASTROPHE_NATURELLE", memoire_h=48),
    _p("ORAGES", "Orages intenses (radar)", "Météo", "ORAGES_RADAR", "mm/h", 30, 60, 10, 150, _orages,
       type_crise="CATASTROPHE_NATURELLE", rapide=True, memoire_h=3),
    _p("FOUDRE", "Foudre", "Météo", "FOUDRE_MTG", "impacts en 15 min", 5, 20, 1, 500, _foudre,
       reglages={"rayon_km": (10, 2, 50)}, rapide=True, memoire_h=2),
    _p("RAFALES", "Rafales prévues", "Météo", "RAFALES_PREVISION", "km/h", 80, 120, 40, 140, _rafales, pas=20,
       type_crise="CATASTROPHE_NATURELLE", memoire_h=12),
    _p("PLUIE", "Pluie intense (cumul radar)", "Météo", "ORAGES_RADAR", "mm en 1 h", 30, 50, 10, 150, _pluie,
       type_crise="INONDATION", rapide=True, memoire_h=3),
    _p("CUMUL_PLUIE", "Fort cumul de pluie (tombée et attendue)", "Météo", "CUMULS_PLUIE", "mm en 48 h", 80, 150, 30, 400,
       _cumul_pluie, pas=5, type_crise="INONDATION", memoire_h=24),
    _p("HIVER", "Neige, verglas, grêle prévus", "Météo", "PRECIPITATIONS_HIVER", "gravité", 2, 4, 1, 4,
       _precipitations_hiver, echelle={1: "grésil, neige humide", 2: "neige", 3: "verglas", 4: "grêle"},
       type_crise="CATASTROPHE_NATURELLE", memoire_h=12),
    _p("CRUES", "Vigilance crues", "Eau", "VIGILANCE_CRUES", "couleur", 3, 4, 2, 4, _crues,
       echelle={2: "jaune", 3: "orange", 4: "rouge"}, reglages={"rayon_km": (5, 0, 30)}, type_crise="INONDATION"),
    _p("MONTEE_EAU", "Montée rapide d'un cours d'eau", "Eau", "HAUTEURS_EAU", "cm en 3 h", 50, 100, 10, 500, _montee_eau,
       pas=10, reglages={"rayon_km": (10, 0, 50)}, type_crise="INONDATION", memoire_h=6),
    _p("SURCOTE", "Niveau de la mer au-dessus de la marée", "Eau", "NIVEAUX_MER", "cm", 40, 80, 10, 300, _surcote,
       pas=10, reglages={"rayon_km": (30, 5, 100)}, type_crise="INONDATION", memoire_h=12),
    _p("RESTRICTIONS_EAU", "Restrictions d'eau", "Eau", "RESTRICTIONS_EAU", "niveau", 3, 4, 1, 4, _restrictions_eau,
       echelle={1: "vigilance", 2: "alerte", 3: "alerte renforcée", 4: "crise"}, radio=False, memoire_h=24 * 7,
       type_crise="AUTRE"),
    _p("FOYERS", "Foyers détectés par satellite", "Feu", "FOYERS_ACTIFS", "détections en 24 h", 2, 5, 1, 50, _foyers,
       reglages={"rayon_km": (15, 2, 60)}, type_crise="INCENDIE", memoire_h=24),
    _p("FEU_SUIVI", "Feu suivi par satellite (MTG)", "Feu", "FEUX_MTG", "MW", 10, 50, 1, 1000, _feu_suivi,
       reglages={"rayon_km": (15, 2, 60)}, type_crise="INCENDIE", rapide=True, memoire_h=24),
    _p("DANGER_FEU", "Danger de feu de forêt", "Feu", "METEO_FORETS", "niveau", 3, 4, 2, 4, _danger_feu,
       echelle={2: "modéré", 3: "élevé", 4: "très élevé"}, type_crise="INCENDIE", memoire_h=20),
    _p("ORAGE_FEU", "Potentiel d'orage de feu", "Feu", "POTENTIEL_ORAGE_FEU", "niveau", 2, 3, 1, 3, _orage_feu,
       echelle={1: "modéré", 2: "élevé", 3: "très élevé"}, type_crise="INCENDIE", memoire_h=20),
    _p("ZONES_BRULEES", "Surfaces brûlées", "Feu", "FEUX_SATELLITE", "ha", 10, 500, 1, 10000, _zones_brulees,
       reglages={"rayon_km": (20, 2, 100)}, radio=False, type_crise="INCENDIE", memoire_h=24 * 7),
    _p("AVALANCHE", "Risque d'avalanche", "Montagne", "AVALANCHE", "niveau sur 5", 3, 4, 2, 5, _avalanche,
       echelle={2: "limité", 3: "marqué", 4: "fort", 5: "très fort"}, type_crise="CATASTROPHE_NATURELLE", memoire_h=20),
    _p("QUALITE_AIR", "Qualité de l'air", "Air et radioactivité", "QUALITE_AIR", "indice sur 5", 4, 5, 3, 5, _qualite_air,
       echelle={3: "moyen", 4: "mauvais", 5: "très mauvais"}, reglages={"rayon_km": (30, 5, 100)}, memoire_h=20,
       type_crise="AUTRE"),
    # Outre-mer (19/12/2026, 21/12 hors Nouvelle-Calédonie) : déclarées par l'autorité, pas
    # relevées. Les phases de chaque bassin sont ramenées à la même échelle de 1 à 4
    # (core/alertes_territoire.py).
    _p("CYCLONE", "Phase cyclonique (déclarée)", "Météo", "DECLARATION_TERRITOIRE", "phase", 1, 3, 1, 4,
       _alertes_territoire("CYCLONE"), echelle={1: "pré-alerte, jaune, vigilance", 2: "alerte 1, orange", 3: "alerte 2, rouge",
                                             4: "violet, sauvegarde"},
       type_crise="CATASTROPHE_NATURELLE", memoire_h=24 * 7),
    _p("TSUNAMI", "Alerte tsunami (déclarée)", "Eau", "DECLARATION_TERRITOIRE", "niveau", 2, 4, 2, 4,
       _alertes_territoire("TSUNAMI"), echelle={2: "vigilance", 4: "alerte, évacuation"},
       type_crise="CATASTROPHE_NATURELLE", rapide=True, memoire_h=24),
    _p("RADIOACTIVITE", "Radioactivité ambiante", "Air et radioactivité", "RADIOACTIVITE", "× bruit de fond", 2, 10, 1.5, 100,
       _radioactivite, pas=0.5, reglages={"rayon_km": (50, 10, 200)}, type_crise="AUTRE", memoire_h=24),
]
PAR_CODE = {p.code: p for p in CATALOGUE}

#: Phénomènes déclarés par une autorité de territoire, sans objet ailleurs (19/12/2026).
PHENOMENES_DECLARES = {"CYCLONE", "TSUNAMI"}
#: Les phénomènes dont une source couvre le territoire (19/12/2026). La métropole et les
#: départements d'outre-mer ont tout le catalogue, sauf les phénomènes déclarés.
PHENOMENES_PAR_TERRITOIRE = {
    "988": {"SEISME", "ORAGES", "PLUIE", "FOYERS", "QUALITE_AIR", "SURCOTE", "CYCLONE", "TSUNAMI"},
    # Collectivités d'outre-mer (19/12/2026) : sources mondiales et alertes déclarées.
    "987": {"SEISME", "FOYERS", "SURCOTE", "CYCLONE", "TSUNAMI"},
    "986": {"SEISME", "FOYERS", "SURCOTE", "CYCLONE", "TSUNAMI"},
    "977": {"SEISME", "VIGILANCE_METEO", "FOYERS", "SURCOTE", "CYCLONE", "TSUNAMI"},
    "978": {"SEISME", "VIGILANCE_METEO", "FOYERS", "SURCOTE", "CYCLONE", "TSUNAMI"},
    "975": {"SEISME", "VIGILANCE_METEO", "FOYERS", "SURCOTE", "TSUNAMI"},
}


#: Départements d'outre-mer (21/12/2026) : tout le catalogue, plus les alertes déclarées par le
#: préfet là où elles existent (pas de cyclone en Guyane).
DECLARES_PAR_DEPARTEMENT = {
    "971": {"CYCLONE", "TSUNAMI"}, "972": {"CYCLONE", "TSUNAMI"}, "973": {"TSUNAMI"},
    "974": {"CYCLONE", "TSUNAMI"}, "976": {"CYCLONE", "TSUNAMI"},
}


#: Sans source hors de la métropole et de la Corse (01/01/2027).
METROPOLE_SEULE = {"CUMUL_PLUIE"}


def catalogue_de(institution):
    """Les phénomènes proposés à une structure, selon son territoire."""
    return catalogue_du_departement(departement_de(institution) if institution is not None else None)


def catalogue_du_departement(dep):
    if dep in PHENOMENES_PAR_TERRITOIRE:
        return [p for p in CATALOGUE if p.code in PHENOMENES_PAR_TERRITOIRE[dep]]
    declares = DECLARES_PAR_DEPARTEMENT.get(dep, set())
    return [p for p in CATALOGUE if (p.code not in PHENOMENES_DECLARES or p.code in declares)
            and not (p.code in METROPOLE_SEULE and (dep or "").startswith(("97", "98")))]


def valeurs_conseillees(phenomene):
    return {"alerte": phenomene.alerte, "exceptionnel": phenomene.exceptionnel,
            **{nom: defaut for nom, (defaut, _mini, _maxi) in phenomene.reglages.items()}}


def valider_seuils(phenomene, seuils):
    """Les seuils d'une règle, ramenés dans les bornes du catalogue. Lève ValueError si incohérents."""
    propres = valeurs_conseillees(phenomene)
    for cle in ("alerte", "exceptionnel"):
        if cle in (seuils or {}):
            valeur = float(seuils[cle])
            if not phenomene.minimum <= valeur <= phenomene.maximum:
                raise ValueError(f"{phenomene.libelle} : le seuil doit rester entre {phenomene.minimum} et {phenomene.maximum}.")
            propres[cle] = valeur
    if propres["exceptionnel"] < propres["alerte"]:
        raise ValueError(f"{phenomene.libelle} : le seuil exceptionnel ne peut pas être sous le seuil d'alerte.")
    for nom, (_defaut, mini, maxi) in phenomene.reglages.items():
        if nom in (seuils or {}):
            valeur = float(seuils[nom])
            if not mini <= valeur <= maxi:
                raise ValueError(f"{phenomene.libelle} : {nom} doit rester entre {mini} et {maxi}.")
            propres[nom] = valeur
    return propres


def regler_toutes(institution, actif, environment, par=None, portee="SECTEUR", equipe=None) -> int:
    """« Tout activer » (valeurs conseillées ; les seuils déjà réglés sont gardés) ou « Tout
    couper ». Une ligne est écrite même en coupant (31/12/2026) : c'est elle qui dit qu'une
    collectivité a choisi de ne rien recevoir, et qu'on ne doit pas la réactiver."""
    from .models import RegleAlerte

    lignes = 0
    if equipe is not None:
        from .alertes_coordination import departement_de as departement_de_coordination
        phenomenes = catalogue_du_departement(departement_de_coordination(equipe))
    else:
        phenomenes = CATALOGUE if portee == "MODELE" else catalogue_de(institution)
    for p in phenomenes:
        regle, creee = RegleAlerte.objects.get_or_create(
            institution=institution, phenomene=p.code, portee=portee, environment=environment, equipe=equipe,
            defaults={"seuils": valeurs_conseillees(p), "actif": actif, "modifie_par": par})
        if not creee:
            # Une ligne de coordination qui change sur place ne suit plus le modèle national.
            regle.suit_modele = regle.suit_modele and regle.actif == actif
            regle.actif, regle.modifie_par = actif, par
            regle.save()
        lignes += 1
    return lignes


def compte_des_regles(institution, environment) -> dict:
    """L'état réel, pour « Démarrer mon plan » : actives, réglées (même coupées), proposées."""
    from .models import RegleAlerte

    proposes = {p.code for p in catalogue_de(institution)}
    regles = dict(RegleAlerte.objects.filter(institution=institution, environment=environment, portee="SECTEUR", equipe=None)
                  .values_list("phenomene", "actif"))
    return {"actives": sum(1 for code, actif in regles.items() if actif and code in proposes),
            "reglees": len(regles), "total": len(proposes)}


def mairies_sans_regle():
    """Les mairies actives dont personne n'a jamais réglé les alertes : aucune règle, et aucun
    réglage au journal (avant le 31/12/2026, « Tout couper » sans règle ne laissait que cette
    trace)."""
    from .models import AuditLog, Institution, RegleAlerte

    reglees = RegleAlerte.objects.values("institution_id")
    au_journal = AuditLog.objects.filter(objet_type="RegleAlerte", institution__isnull=False).values("institution_id")
    return (Institution.objects.filter(type__code__iexact="mairie", actif=True)
            .exclude(commune_code__isnull=True).exclude(commune_code="")
            .exclude(pk__in=reglees).exclude(pk__in=au_journal).select_related("type").order_by("commune_code", "nom"))


def mairie_creee(sender, instance, created, raw=False, **kwargs):
    """post_save d'Institution (31/12/2026) : une nouvelle mairie reçoit les alertes aux valeurs
    conseillées, sans attendre que quelqu'un ouvre la page. Les fiches créées en nombre (amorçage
    d'un département, import) n'ont encore personne à prévenir : leur parcours « Démarrer mon
    plan » montre l'étape à faire."""
    from django.db import transaction

    from .notifications_admin import creation_en_nombre

    if not created or raw or creation_en_nombre():
        return
    identifiant = instance.pk
    transaction.on_commit(lambda: _activer_a_la_creation(identifiant))


def premier_membre_arrive(sender, instance, created, raw=False, **kwargs):
    """post_save de ContactInstitution (31/12/2026) : la plupart des mairies existent d'avance
    (amorçage d'un département), sans personne à prévenir. Leurs alertes conseillées s'activent
    quand leur premier membre arrive. Une mairie qui a déjà des membres garde ses choix."""
    from django.db import transaction

    if not created or raw or not instance.actif:
        return
    identifiant, contact = instance.institution_id, instance.pk
    transaction.on_commit(lambda: _activer_au_premier_membre(identifiant, contact))


def _activer_au_premier_membre(institution_id, contact_id):
    from .models import ContactInstitution

    try:
        if ContactInstitution.objects.filter(institution_id=institution_id).exclude(pk=contact_id).exists():
            return
        mairie = mairies_sans_regle().filter(pk=institution_id).first()
        if mairie is not None:
            regler_toutes(mairie, True, mairie.environment)
    except Exception:  # l'arrivée du membre est faite : elle ne tombe pas pour les alertes
        logger.exception("Alertes automatiques non activées à l'arrivée du premier membre (%s).", institution_id)


def _activer_a_la_creation(institution_id):
    from .amorcage_commune import est_commune
    from .models import Institution, RegleAlerte

    try:
        mairie = Institution.objects.select_related("type").filter(pk=institution_id).first()
        if not est_commune(mairie) or RegleAlerte.objects.filter(institution=mairie).exists():
            return
        regler_toutes(mairie, True, mairie.environment)
    except Exception:  # la création de la mairie est faite : elle ne tombe pas pour ses alertes
        logger.exception("Alertes automatiques non activées pour la nouvelle mairie %s.", institution_id)


# ── Le moteur ─────────────────────────────────────────────────────────────────

def niveau_de(phenomene, regle, evenement):
    niveau = None
    if evenement.valeur >= regle.seuil(EXCEPTIONNEL):
        niveau = EXCEPTIONNEL
    elif evenement.valeur >= regle.seuil(ALERTE):
        niveau = ALERTE
    if evenement.au_moins == EXCEPTIONNEL and niveau == ALERTE:
        niveau = EXCEPTIONNEL
    return niveau


def passe_le_silence(phenomene, evenement) -> bool:
    """Vigilance crues orange ou rouge : elle prévient aussi la nuit."""
    return phenomene.code == "CRUES" and (evenement.valeur or 0) >= 3


def de_nuit(maintenant, departement=None):
    """22 h – 7 h à l'heure locale de la structure (19/12/2026 : l'heure du serveur, en UTC,
    tenait midi à Nouméa pour une heure de nuit)."""
    from .meteo_france import fuseau_de
    heure = maintenant.astimezone(fuseau_de(departement)).hour
    return heure >= NUIT_DEBUT or heure < NUIT_FIN


def _deja_dit(regle, phenomene, evenement, niveau, maintenant):
    from .models import AlerteNaturelle

    # Par zone (22/12/2026) : une règle réglée en démonstration émettait la première, et la
    # règle réelle de la même collectivité s'entendait répondre « déjà dit » -- sans courriel
    # ni radio, puisqu'une alerte de démonstration n'en envoie pas.
    connues = AlerteNaturelle.objects.filter(institution_id=regle.institution_id, equipe_id=regle.equipe_id, phenomene=phenomene.code,
                                             environment=regle.environment,
                                             emise_le__gte=maintenant - datetime.timedelta(hours=phenomene.memoire_h))
    # Par portée quand la clé ne dit pas où (23/12/2026) : la règle « département » et la règle
    # « secteur » d'une même collectivité ont leurs seuils, et la première émise faisait taire
    # l'autre pour un tout autre endroit. Deux alertes plutôt qu'une manquée.
    if evenement.par_portee:
        connues = connues.filter(portee=regle.portee)
    connues = (connues.filter(cle__startswith=evenement.souche[:120]) if evenement.souche
               else connues.filter(cle=evenement.cle[:120]))
    # Échelles à plus de deux crans (23/12/2026 : couleurs de vigilance, indices) : un cran de
    # plus que tout ce qui a été dit est redit -- rouge puis violet, orange puis rouge quand le
    # seuil exceptionnel est plus haut ; un cran de moins ne l'est pas.
    if phenomene.echelle and evenement.valeur is not None:
        from django.db.models import Max
        plus_haute = connues.aggregate(plus_haute=Max("valeur"))["plus_haute"]
        if plus_haute is not None and evenement.valeur > plus_haute:
            return False
    if niveau == ALERTE:
        return connues.exists()
    return connues.filter(niveau=EXCEPTIONNEL).exists()


def _tenir_a_jour_les_couleurs(regle, phenomene, evenements, maintenant):
    """Une seule couleur de vigilance en cours par phénomène et par lieu (31/12/2026) : l'alerte
    d'une autre couleur n'est plus « en cours » mais reste dans l'historique ; celle de la couleur
    revenue l'est de nouveau. Ne prévient personne. Rend le nombre d'alertes changées."""
    from .models import AlerteNaturelle

    suivis = [e for e in evenements if e.suite]
    if not suivis:
        return 0
    alertes = list(AlerteNaturelle.objects.filter(
        institution_id=regle.institution_id, equipe_id=regle.equipe_id, phenomene=phenomene.code, environment=regle.environment,
        emise_le__gte=maintenant - datetime.timedelta(hours=phenomene.memoire_h)))
    changees = 0
    for alerte in alertes:
        evenement = next((e for e in suivis if alerte.cle.startswith(e.suite)), None)
        if evenement is None:
            continue
        couleur, tempo = int(evenement.valeur or 0), dict(alerte.tempo or {})
        if alerte.valeur == couleur:
            if tempo.pop("remplacee", None) is None:
                # Toujours là au dernier relevé : sa fin est repoussée. Une crue de plusieurs jours
                # s'affichait « terminée » un quart d'heure après l'alerte.
                fin = fin_de(evenement, maintenant)
                if alerte.fin_le is None or fin > alerte.fin_le:
                    alerte.fin_le = fin
                    alerte.save(update_fields=["fin_le"])
                continue
            alerte.fin_le = fin_de(evenement, maintenant)
        elif etat(alerte, maintenant)[0] == "en_cours":
            tempo["remplacee"] = {"le": maintenant.isoformat(), "couleur": couleur,
                                  "hausse": couleur > (alerte.valeur or 0)}
        else:
            continue
        alerte.tempo = tempo
        alerte.save(update_fields=["tempo", "fin_le"])
        changees += 1
    return changees


def destinataires(regle):
    """Qui est prévenu sans réglage particulier (Sylvain, 01/01/2027) : tous les comptes de la
    structure ; pour une association, ses cadres seulement (bureau et contacts principaux, ou
    encadrement de la coordination). À défaut de cadre, tout le monde : rien ne se perd."""
    if regle.equipe_id:
        from . import alertes_coordination
        return alertes_coordination.destinataires(regle)
    from .destinataires_alerte import comptes_de, est_association

    comptes = comptes_de(regle.institution)
    if est_association(regle.institution):
        retenus = [c for c in comptes.values() if c.contact and (c.contact.membre_bureau or c.contact.contact_principal)]
    elif regle.destinataires == "PRINCIPAUX":
        retenus = [c for c in comptes.values() if c.contact and c.contact.contact_principal]
    else:
        retenus = []
    return [c.utilisateur for c in retenus or comptes.values()]


def _ascii(texte):
    return "".join(c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c) and ord(c) < 128)


def _compagnon(modele, institution):
    """La radio qui émet : celle de la collectivité d'abord (à portée de ses membres), puis la
    radio principale, puis n'importe laquelle — jamais une radio de navigateur sans relais vivant
    (même règle que l'envoi des clés de canal, views._compagnon_pour_equipe)."""
    from .relais_navigateur import emetteurs

    actifs = emetteurs(modele.objects.filter(actif=True))
    return (actifs.filter(institution=institution).order_by("-principal").first()
            or actifs.filter(principal=True).first() or actifs.first())


def texte_radio(alerte):
    """« ALERTE 04/12 09h52 : Seisme de magnitude 4.1 a 8 km NE de X, 48.621N 7.853E » (04/12/2026) :
    l'heure de l'événement d'abord, pour qu'un message parti en retard reste juste ; puis les
    coordonnées, plus précises que la commune."""
    from .lieu_radio import coordonnees, heure_radio

    heure = heure_radio(getattr(alerte, "heure_evenement", None) or alerte.emise_le,
                        departement_de_regle(alerte) if getattr(alerte, "equipe_id", None)
                        else getattr(getattr(alerte, "institution", None), "departement_code", None))
    texte = f"ALERTE {heure} : {alerte.titre}" if heure else f"ALERTE {alerte.titre}"
    if alerte.lieu is not None:
        texte += f", {coordonnees(alerte.lieu.y, alerte.lieu.x)}"
    return texte


def _radio(regle, alerte, personnes):
    """Message radio DIRECT à la radio personnelle de chaque personne prévenue (décision de
    Sylvain du 24/11/2026 : « on passe en message direct pour ne pas inonder Fr_EMCOM ») —
    jamais sur un canal partagé. Rend le nombre de messages déposés."""
    from .models import (
        CompagnonMeshCore, CompagnonMeshtastic, DirectionMessageMesh, MessageMeshLog, MessageMeshtasticLog,
        NoeudMeshUtilisateur, NoeudUtilisateurMeshtastic, StatutMessageMesh,
    )

    texte = _ascii(texte_radio(alerte))[:LONGUEUR_RADIO]
    ids = [p.pk for p in personnes]
    deposes = 0
    meshcore = _compagnon(CompagnonMeshCore, regle.institution)
    if meshcore is not None:
        for noeud in NoeudMeshUtilisateur.objects.filter(utilisateur_id__in=ids, actif=True):
            MessageMeshLog.objects.create(compagnon=meshcore, direction=DirectionMessageMesh.SORTANT,
                                          contact_pubkey_hex=noeud.pubkey_hex, contenu=texte,
                                          statut=StatutMessageMesh.EN_ATTENTE, environment=regle.environment)
            deposes += 1
    meshtastic = _compagnon(CompagnonMeshtastic, regle.institution)
    if meshtastic is not None:
        for noeud in NoeudUtilisateurMeshtastic.objects.filter(utilisateur_id__in=ids, actif=True):
            MessageMeshtasticLog.objects.create(compagnon=meshtastic, canal=None, direction=DirectionMessageMesh.SORTANT,
                                                contact_node_num=noeud.node_num, contenu=texte,
                                                statut=StatutMessageMesh.EN_ATTENTE, environment=regle.environment)
            deposes += 1
    return deposes


def _valeur_lisible(phenomene, valeur):
    if valeur is None:
        return "?"
    if phenomene.echelle and round(valeur) in phenomene.echelle:
        return phenomene.echelle[round(valeur)]
    return f"{valeur:g} {phenomene.unite}".strip()


def pourquoi(regle, alerte):
    """Pourquoi ce niveau, en une phrase : la valeur relevée face aux seuils de la règle."""
    phenomene = PAR_CODE.get(alerte.phenomene)
    if phenomene is None or regle is None:
        return ""
    valeur = _valeur_lisible(phenomene, alerte.valeur)
    seuil_a = _valeur_lisible(phenomene, regle.seuil(ALERTE))
    seuil_e = _valeur_lisible(phenomene, regle.seuil(EXCEPTIONNEL))
    if getattr(alerte, "portee", "SECTEUR") == "DEPARTEMENT":
        return _pourquoi_seuils(alerte, regle, valeur, seuil_a, seuil_e).replace("votre seuil", "votre seuil pour le département")
    return _pourquoi_seuils(alerte, regle, valeur, seuil_a, seuil_e)


def _pourquoi_seuils(alerte, regle, valeur, seuil_a, seuil_e):
    mot = "Prévu" if (alerte.tempo or {}).get("nature") == "prevu" else "Relevé"
    if alerte.niveau == EXCEPTIONNEL and alerte.valeur is not None and alerte.valeur < regle.seuil(EXCEPTIONNEL):
        return (f"{mot} : {valeur}, au-dessus de votre seuil d'alerte ({seuil_a}). Exceptionnelle sans atteindre "
                f"votre seuil exceptionnel ({seuil_e}) : un signe de violence a été relevé (voir ci-dessous).")
    if alerte.niveau == EXCEPTIONNEL:
        return f"{mot} : {valeur}, au-delà de votre seuil exceptionnel ({seuil_e})."
    return f"{mot} : {valeur}, au-delà de votre seuil d'alerte ({seuil_a}) ; exceptionnel à partir de {seuil_e}."


def quand(alerte):
    return texte_tempo(alerte.tempo or {}, alerte.emise_le)


def _corps_courriel(regle, alerte, lien, carte_jointe):
    phenomene = PAR_CODE.get(alerte.phenomene)
    lignes = [alerte.titre, ""]
    tempo = quand(alerte)
    if tempo:
        lignes.append(f"Quand : {tempo}")
    cause = (alerte.tempo or {}).get("cause")
    if cause:
        lignes.append(f"Déclenchée par : {cause}")
    lignes += [f"Type : {phenomene.libelle if phenomene else alerte.phenomene} — "
               f"{'ALERTE EXCEPTIONNELLE' if alerte.niveau == EXCEPTIONNEL else 'alerte'}",
               f"Alerte émise le {timezone.localtime(alerte.emise_le):%d/%m/%Y à %H:%M}"]
    raison = pourquoi(regle, alerte)
    if raison:
        lignes.append(raison)
    if alerte.declencheurs:
        lignes += ["", "Ce qui a été relevé et prévu :" if (alerte.tempo or {}).get("nature") == "prevu" else "Ce qui a été relevé :"] + [f"- {d}" for d in alerte.declencheurs]
    if alerte.detail:
        lignes += ["", alerte.detail]
    if alerte.lieu is not None:
        lignes += ["", f"Position : {alerte.lieu.y:.4f} N, {alerte.lieu.x:.4f} E"]
    if carte_jointe:
        lignes += ["", "La carte de l'orage à l'heure de l'alerte est en pièce jointe : contour en rouge, couloir "
                       "qu'il balaierait en une heure en orange, trace des dernières images en noir."]
    lignes += ["", f"Voir l'alerte et sa carte, ouvrir une crise ou demander les disponibilités : {lien}", "",
               "{signature}"]
    return "\n".join(lignes)


def _image_carte(alerte):
    """La carte en PNG pour le courriel, ou None (pas de carte, ou dessin impossible)."""
    if not alerte.carte:
        return None
    try:
        from .carte_alerte import dessiner
        heure = timezone.localtime(alerte.emise_le)
        return dessiner(alerte.carte, titre=f"{heure:%d/%m %H:%M} — {alerte.titre}")
    except Exception:
        logger.exception("Alerte naturelle : carte non dessinée (alerte %s).", alerte.id)
        return None


def _lien(alerte, personne=None):
    if alerte.equipe_id:
        from . import alertes_coordination
        return alertes_coordination.lien(alerte, personne)
    return f"/admin/alertes-automatiques?alerte={alerte.id}"


def _courriel(regle, alerte, personnes, note=""):
    from django.conf import settings

    from .branding import send_branded_mail

    lien = f"{settings.SERVER_URL.rstrip('/')}{_lien(alerte)}"
    sujet = f"{'ALERTE EXCEPTIONNELLE' if alerte.niveau == EXCEPTIONNEL else 'Alerte'} — {alerte.titre}"
    adresses = sorted({a for a in (getattr(p, "adresse", None) or p.email for p in personnes)
                       if isinstance(a, str) and "@" in a})
    image = _image_carte(alerte) if adresses else None
    corps = _corps_courriel(regle, alerte, lien, carte_jointe=image is not None)
    if note:
        corps = f"{note}\n\n{corps}"
    pieces = ([(f"carte-alerte-{timezone.localtime(alerte.emise_le):%Y%m%d-%H%M}.png", image, "image/png")]
              if image else None)
    envoyes = 0
    for adresse in adresses:
        try:
            send_branded_mail(None, regle.institution, sujet, corps, [adresse], fail_silently=False,
                              pieces_jointes=pieces)
            envoyes += 1
        except Exception:
            logger.exception("Alerte naturelle : courriel non parti (alerte %s).", alerte.id)
    return envoyes


#: Dit à chacun pourquoi il reçoit l'alerte (core/destinataires_alerte.py).
RATTRAPAGE = ("Personne n'est d'astreinte ou désigné et joignable pour cette alerte : les responsables de la structure "
              "sont prévenus.")


def _prevenir(regle, alerte, maintenant):
    from . import destinataires_alerte
    from .notifications_application import prevenir

    # Le tableau « Qui est prévenu » de la structure, s'il est rempli (01/01/2027).
    choisis = destinataires_alerte.pour_alerte(regle, alerte.niveau, maintenant)
    table, rattraper = choisis if choisis is not None else (None, False)
    personnes = destinataires(regle) if table is None else [j.utilisateur for j in table if j.utilisateur]
    # Rattrapage : ni les moyens décochés, ni les choix personnels ne le retiennent.
    rattrapes = {p.pk: p for p in destinataires_alerte.rattrapage(regle)} if rattraper else {}
    deja_la = {p.pk for p in personnes}
    personnes = personnes + [p for pk, p in rattrapes.items() if pk not in deja_la]
    # Les associations qui ont obtenu « alertes de la commune » pour une manifestation en cours
    # (26/11/2026, core/partage_manifestation.py) : bureau et inscrits.
    try:
        from .partage_manifestation import personnes_alertees
        deja = {p.pk for p in personnes}
        if not regle.equipe_id:
            personnes = personnes + [p for p in personnes_alertees(regle.institution, maintenant) if p.pk not in deja]
    except Exception:
        logger.exception("Alerte naturelle : associations des manifestations non ajoutées (alerte %s).", alerte.id)
    urgent = alerte.niveau == EXCEPTIONNEL
    tempo, cause = quand(alerte), (alerte.tempo or {}).get("cause")
    texte = " ".join(t for t in (f"{tempo}." if tempo else "", f"Déclenchée par : {cause}." if cause else "",
                                 alerte.detail) if t)
    if rattraper:
        texte = f"{RATTRAPAGE} {texte}"
    choix = preferences_de(personnes)
    voulu = {j.utilisateur.pk: j for j in table or [] if j.utilisateur}
    sans_compte = [j for j in table or [] if not j.utilisateur]

    def recoit(personne, canal, moyen):
        if personne.pk in rattrapes:
            return True
        return (getattr(regle, moyen) and accepte(choix, personne, canal, alerte.niveau)
                and (personne.pk not in voulu or getattr(voulu[personne.pk], moyen)))

    notifiees = 0
    for personne in personnes:
        if not recoit(personne, "application", "application"):
            continue
        prevenir(personne, alerte.titre, texte, urgent=urgent,
                 lien=_lien(alerte, personne), institution=regle.institution,
                 environment=regle.environment)
        notifiees += 1
    bilan = {"personnes": len(personnes) + len(sans_compte), "notifications": notifiees, "courriels": 0, "radio": 0, "canaux": 0}
    if rattraper:
        bilan["rattrapage"] = len(rattrapes)
    if regle.equipe_id:
        from . import alertes_coordination
        try:
            bilan["au_dessus"] = alertes_coordination.prevenir_au_dessus(regle, alerte, personnes)
        except Exception:
            logger.exception("Alerte naturelle : échelons au-dessus non prévenus (alerte %s).", alerte.id)
    # Une règle de la zone de démonstration ne sort pas de la démonstration (Sylvain,
    # 16/12/2026, après l'alerte « Rafales à Larrau » de la « Mairie de Tests. » partie par
    # vrai courriel à dix-huit personnes) : la notification, rangée en DEMO, et rien d'autre --
    # ni courriel, ni radio.
    from .models import Environment
    if regle.environment == Environment.DEMO:
        bilan["demo"] = True
        return bilan
    bilan["courriels"] = _courriel(regle, alerte, [
        *(p for p in personnes if recoit(p, "courriel", "email")), *(j for j in sans_compte if j.email)],
        note=RATTRAPAGE if rattraper else "")
    if table:
        bilan["sms"] = destinataires_alerte.envoyer_sms(regle, alerte, table, tempo)
    phenomene = PAR_CODE[regle.phenomene]
    if urgent and regle.radio_si_exceptionnel and phenomene.radio:
        try:
            bilan["radio"] = _radio(regle, alerte, [p for p in personnes if accepte(choix, p, "radio", alerte.niveau)])
        except Exception:
            logger.exception("Alerte naturelle : radio non déposée (alerte %s).", alerte.id)
    # Canaux radio de la région et du département (18/12/2026, core/alertes_radio.py).
    # Ceux de l'institution : une coordination n'émet pas sur les canaux partagés.
    if phenomene.radio and not regle.equipe_id:
        try:
            from .alertes_radio import diffuser
            bilan["canaux"] = diffuser(regle, alerte)
        except Exception:
            logger.exception("Alerte naturelle : canaux radio non servis (alerte %s).", alerte.id)
    return bilan


def preferences_de(personnes):
    """Les choix de réception des personnes (PreferencesAlertes), par identifiant."""
    from .models import PreferencesAlertes

    return {p.utilisateur_id: p for p in PreferencesAlertes.objects.filter(utilisateur__in=[x.pk for x in personnes])}


def accepte(choix, personne, canal, niveau):
    """Sans choix enregistré, une personne reçoit tout (18/12/2026)."""
    preference = choix.get(personne.pk)
    return preference is None or preference.accepte(canal, niveau)


#: Une alerte enregistrée dont la prévenance n'a rien rendu au bout de ce délai est reprise ;
#: passé le second, elle est trop vieille pour être dite.
REPRISE_APRES = datetime.timedelta(minutes=10)
REPRISE_JUSQU_A = datetime.timedelta(hours=3)
#: Marque, dans le bilan, d'une alerte notée pendant le silence de nuit et pas encore dite ;
#: elle est dite au matin tant qu'elle a moins de `RETENUE_JUSQU_A`.
RETENUE_NUIT = "nuit"
RETENUE_JUSQU_A = datetime.timedelta(hours=18)
PREFIXE_NUIT = "Cette nuit : "


def prevenir_alerte(alerte_id, regle_id, heure_evenement=None, maintenant=None) -> bool:
    """Porte une alerte enregistrée à ses destinataires et note le bilan. Une alerte déjà portée
    (bilan rempli) n'est pas redite. Rend vrai si la prévenance vient d'être faite."""
    from .models import AlerteNaturelle, RegleAlerte

    alerte = AlerteNaturelle.objects.select_related("institution", "equipe").filter(pk=alerte_id).first()
    regle = RegleAlerte.objects.select_related("institution", "equipe").filter(pk=regle_id).first()
    if alerte is None or regle is None or (alerte.bilan and not alerte.bilan.get("retenue")):
        return False
    # Une seule prévenance à la fois par alerte : la reprise et la tâche d'origine peuvent se croiser.
    verrou = f"alerte-naturelle:prevenance:{alerte.pk}"
    if not cache.add(verrou, 1, 600):
        return False
    alerte.heure_evenement = heure_evenement or alerte.emise_le
    try:
        alerte.bilan = _prevenir(regle, alerte, maintenant or timezone.now()) or {"personnes": 0}
        alerte.save(update_fields=["bilan"])
    except Exception:
        logger.exception("Alerte naturelle : prévenance en échec (alerte %s).", alerte.id)
        cache.delete(verrou)
        return False
    return True


def confier_la_prevenance(alerte, regle, maintenant=None):
    """La prévenance part en tâche de fond, une par alerte (22/12/2026). Le moteur portait
    lui-même chaque alerte (carte, courriels, radio), commune après commune, en tenant le verrou
    des relevés : la quarantième commune d'un orage était servie des minutes après la première,
    et un relais de courriel muet arrêtait tout. File injoignable : la prévenance se fait ici."""
    heure = getattr(alerte, "heure_evenement", None)
    try:
        from .tasks import prevenir_alerte_naturelle_task
        prevenir_alerte_naturelle_task.delay(str(alerte.pk), str(regle.pk), heure.isoformat() if heure else None,
                                             maintenant.isoformat() if maintenant else None)
    except Exception:
        logger.exception("Alerte naturelle %s : file de tâches injoignable, prévenance directe.", alerte.pk)
        prevenir_alerte(alerte.pk, regle.pk, heure, maintenant)
    # Déjà portée (file injoignable, ou tâche plus rapide que nous) : l'appelant voit le bilan.
    alerte.refresh_from_db(fields=["bilan"])


def _regle_de(alerte):
    from .models import RegleAlerte

    regles = RegleAlerte.objects.filter(institution_id=alerte.institution_id, phenomene=alerte.phenomene,
                                        equipe_id=alerte.equipe_id, portee=alerte.portee,
                                        environment=alerte.environment, actif=True).select_related("institution", "equipe")
    return _en_service(regles).first()


def _en_service(regles):
    """Sans les règles du modèle national, ni celles d'une coordination coupée ou désactivée."""
    from django.db.models import Exists, OuterRef, Q

    from .models import AlertesCoordination

    allumee = AlertesCoordination.objects.filter(equipe=OuterRef("equipe"), environment=OuterRef("environment"), active=True)
    return regles.exclude(portee="MODELE").filter(Q(equipe=None) | (Q(equipe__actif=True) & Exists(allumee)))


def dire_les_retenues(maintenant=None) -> list:
    """Le matin : les alertes notées pendant le silence de nuit sont portées à leurs
    destinataires, titre précédé de « Cette nuit ». Rend les alertes dites. Une prévenance qui
    échoue est retentée au passage suivant, tant que l'alerte a moins de `RETENUE_JUSQU_A`."""
    from .models import AlerteNaturelle

    maintenant = maintenant or timezone.now()
    dites = []
    for alerte in AlerteNaturelle.objects.filter(
            bilan__retenue=RETENUE_NUIT, emise_le__gte=maintenant - RETENUE_JUSQU_A).select_related("institution", "equipe"):
        regle = _regle_de(alerte)
        if regle is None:
            continue
        # Remplacée dans la nuit par une couleur plus forte, qui a sa propre alerte (31/12/2026).
        if ((alerte.tempo or {}).get("remplacee") or {}).get("hausse"):
            alerte.bilan = {"personnes": 0, "remplacee": True}
            alerte.save(update_fields=["bilan"])
            continue
        # Encore la nuit : on attend, sauf si la règle ne demande plus le silence.
        if regle.silence_nuit and de_nuit(maintenant, departement_de_regle(alerte)):
            continue
        # Trois relevés partent ensemble à 7 h (02/01/2027) : chacun disait les mêmes alertes, et le
        # récapitulatif des administrateurs arrivait en trois exemplaires. Le premier les prend ;
        # le verrou tombe seul, pour qu'une prévenance en échec soit retentée.
        if not cache.add(f"alerte-naturelle:matin:{alerte.pk}", 1, 300):
            continue
        if not alerte.titre.startswith(PREFIXE_NUIT):
            alerte.titre = (PREFIXE_NUIT + alerte.titre)[:200]
            alerte.save(update_fields=["titre"])
        alerte.heure_evenement = alerte.emise_le
        confier_la_prevenance(alerte, regle, maintenant)
        dites.append(alerte)
    return dites


def reprendre_les_prevenances(maintenant=None) -> int:
    """Les alertes enregistrées que personne n'a portées (tâche tuée par un redéploiement) : elles
    répondaient « déjà dit » à chaque passage du moteur, et leurs destinataires n'étaient jamais
    prévenus."""
    from .models import AlerteNaturelle

    maintenant = maintenant or timezone.now()
    reprises = 0
    for alerte in AlerteNaturelle.objects.filter(bilan={}, emise_le__lte=maintenant - REPRISE_APRES,
                                                 emise_le__gte=maintenant - REPRISE_JUSQU_A):
        regle = _regle_de(alerte)
        if regle is None:
            continue
        confier_la_prevenance(alerte, regle, maintenant)
        reprises += 1
    return reprises


def evaluer(phenomenes=None, maintenant=None, contexte=None):
    """Passe les règles actives (des phénomènes donnés, ou toutes) ; rend les alertes émises.

    Jamais d'exception vers l'appelant : un détecteur en panne ne bloque ni les autres, ni le
    relevé qui l'a appelé."""
    from . import sources_ouvertes
    from .models import AlerteNaturelle, RegleAlerte

    maintenant = maintenant or timezone.now()
    contexte = contexte or {}
    du_matin = []
    try:
        reprendre_les_prevenances(maintenant)
        du_matin = dire_les_retenues(maintenant)
    except Exception:
        logger.exception("Alertes naturelles : reprise des prévenances impossible.")
    regles = _en_service(RegleAlerte.objects.filter(actif=True).select_related("institution", "equipe"))
    if phenomenes is not None:
        regles = regles.filter(phenomene__in=list(phenomenes))
    perimetres, perimees, emises = {}, {}, list(du_matin)
    for regle in regles:
        phenomene = PAR_CODE.get(regle.phenomene)
        if phenomene is None:
            continue
        cle_perimetre = (regle.institution_id, regle.portee, regle.equipe_id)
        if cle_perimetre not in perimetres:
            try:
                perimetres[cle_perimetre] = perimetre_de(regle.institution, regle.portee, regle.equipe)
            except Exception:
                logger.exception("Alerte naturelle : périmètre illisible (institution %s).", regle.institution_id)
                perimetres[cle_perimetre] = None
        perimetre = perimetres[cle_perimetre]
        if perimetre is None:
            continue
        # La fraîcheur de la source qui couvre CE périmètre (23/12/2026) : la mosaïque radar de
        # La Réunion, des Antilles, de la Nouvelle-Calédonie, la vigilance outre-mer -- pas celle
        # de la métropole.
        source = source_de(phenomene, perimetre)
        if source not in perimees:
            perimees[source] = (source in sources_ouvertes.SOURCES and sources_ouvertes.est_perime(source, maintenant))
        if perimees[source] and not contexte.get("seismes"):
            continue
        try:
            evenements = phenomene.detecter(perimetre, regle, maintenant, contexte)
        except Exception:
            logger.exception("Alerte naturelle : détecteur %s en échec.", phenomene.code)
            continue
        try:
            _tenir_a_jour_les_couleurs(regle, phenomene, evenements, maintenant)
        except Exception:
            logger.exception("Alerte naturelle : couleur précédente non close (%s).", phenomene.code)
        for evenement in evenements:
            niveau = niveau_de(phenomene, regle, evenement)
            if niveau is None or _deja_dit(regle, phenomene, evenement, niveau, maintenant):
                continue
            # Silence de nuit (22/12/2026) : l'alerte est NOTÉE sans prévenir personne, et dite au
            # matin (`dire_les_retenues`). Jusque-là elle était sautée sans trace : un orage ou
            # un séisme passé avant 7 h n'était jamais dit, et l'historique ne le montrait pas.
            # Une vigilance crues orange ou rouge passe quand même (décision de Sylvain du
            # 31/12/2026) : retenue à 22 h, elle n'était dite qu'à 7 h.
            retenue = (niveau == ALERTE and regle.silence_nuit and not passe_le_silence(phenomene, evenement)
                       and de_nuit(maintenant, departement_de_regle(regle)))
            point = None
            if evenement.latitude is not None and evenement.longitude is not None:
                from django.contrib.gis.geos import Point
                point = Point(evenement.longitude, evenement.latitude, srid=4326)
            alerte = AlerteNaturelle.objects.create(
                institution=regle.institution, phenomene=phenomene.code, cle=evenement.cle[:120], niveau=niveau,
                valeur=evenement.valeur, titre=evenement.titre[:200], detail=evenement.detail, lieu=point,
                emise_le=maintenant, environment=regle.environment,
                declencheurs=list(evenement.declencheurs or []), carte=evenement.carte,
                tempo=tempo_en_dict(evenement), portee=regle.portee, equipe=regle.equipe, fin_le=fin_de(evenement, maintenant),
                bilan={"retenue": RETENUE_NUIT} if retenue else {})
            if retenue:
                continue
            # Pas un champ : sert seulement au message radio de cette prévenance (04/12/2026).
            alerte.heure_evenement = evenement.heure or maintenant
            confier_la_prevenance(alerte, regle, maintenant)
            emises.append(alerte)
    if emises:
        _resume_administrateurs(emises)
    return emises


def _resume_administrateurs(emises):
    """Un résumé par zone : ce qui vient de la démonstration reste en DEMO (16/12/2026)."""
    from .models import Environment
    from .notifications_application import prevenir_administrateurs

    par_zone = {}
    for alerte in emises:
        par_zone.setdefault(alerte.environment or Environment.PROD, []).append(alerte)
    for zone, alertes in par_zone.items():
        lignes = [f"{nom_de(a)} : {a.titre}" for a in alertes[:20]]
        if len(alertes) > 20:
            lignes.append(f"… et {len(alertes) - 20} autres.")
        prevenir_administrateurs(f"Alertes automatiques ({len(alertes)})", "\n".join(lignes),
                                 urgent=any(a.niveau == EXCEPTIONNEL for a in alertes),
                                 lien="/admin/alertes-automatiques", environment=zone)


PHENOMENES_RAPIDES = [p.code for p in CATALOGUE if p.rapide]
PHENOMENES_LENTS = [p.code for p in CATALOGUE if not p.rapide]


#: Les sources relevées sous un autre code que celui du catalogue.
SOURCES_EQUIVALENTES = {"VIGILANCE_OUTRE_MER": "VIGILANCE_METEO"}

#: La mosaïque radar d'un département d'outre-mer (clés de core/orages.ZONES), 23/12/2026.
ZONE_RADAR_PAR_DEPARTEMENT = {"974": "REUNION", "971": "ANTILLES", "972": "ANTILLES", "988": "CALEDONIE"}


def source_de(phenomene, perimetre):
    """La source dont la fraîcheur compte pour ce phénomène sur ce périmètre (23/12/2026) :
    hors métropole, les orages et la pluie viennent de la mosaïque du territoire, la vigilance
    du produit outre-mer. Un périmètre à cheval garde la source du catalogue."""
    from .meteo_france import TERRITOIRES_OUTRE_MER
    from .orages import ZONES

    departements = perimetre.departements
    if not departements:
        return phenomene.source
    if phenomene.source == "ORAGES_RADAR":
        zones = {ZONE_RADAR_PAR_DEPARTEMENT.get(d) for d in departements}
        if len(zones) == 1 and None not in zones:
            return ZONES[zones.pop()]["source"]
    if phenomene.source == "VIGILANCE_METEO" and all(d in TERRITOIRES_OUTRE_MER for d in departements):
        return "VIGILANCE_OUTRE_MER"
    return phenomene.source


def phenomenes_de_source(code_source):
    """Les phénomènes lents à passer après le relevé de cette source."""
    code_source = SOURCES_EQUIVALENTES.get(code_source, code_source)
    return [p.code for p in CATALOGUE if p.source == code_source and not p.rapide]
