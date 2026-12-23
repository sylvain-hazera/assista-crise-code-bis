"""Ce qui change d'un territoire à l'autre (19/12/2026) : fuseau, indicatif téléphonique,
projection, bande radio, emprise des cartes, sources de données disponibles.

Demande de Sylvain du 19/12/2026 : adapter Assista-Crise à la Nouvelle-Calédonie, pour la
sécurité civile du territoire. Plutôt qu'une version à part, chaque endroit qui supposait la
métropole demande ici ce qui vaut pour SON territoire. La métropole reste le cas par défaut.

Deux façons de connaître le territoire :

- par la donnée : une commune 988xx, une institution du 988, un département « 988 » ;
- par l'instance : `TERRITOIRE_INSTANCE=988` dans l'environnement, pour une instance (ou un
  satellite) installée sur place. Elle règle ce qui n'a pas de commune pour décider : le fuseau
  de l'affichage, l'indicatif d'un numéro saisi sans indicatif, le centre des cartes, la région
  radio par défaut.

**À faire valider sur place** (rien de ce qui suit n'a été confirmé par la DSCGR) : la bande
LoRa autorisée et la fréquence du réseau MeshCore local, la région MeshCore (« nc » par
défaut), le rattachement des communes aux aires coutumières (une commune peut en chevaucher
deux : Poya, Bourail), les centres des communes (chefs-lieux, à quelques centaines de mètres).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

METROPOLE = "FR"


@dataclass(frozen=True)
class Territoire:
    code: str
    nom: str
    fuseau: str
    indicatif: str
    #: Longueur d'un numéro local saisi sans indicatif ni zéro (6 en Nouvelle-Calédonie) ;
    #: 0 = numéros nationaux à dix chiffres commençant par 0 (France).
    chiffres_locaux: int = 0
    #: Projection métrique locale (calculs de tampons, coordonnées X/Y des exports).
    epsg: int = 2154
    nom_projection: str = "Lambert 93"
    #: Centre et zoom par défaut des cartes ; emprise (ouest, sud, est, nord).
    centre: tuple = (46.6, 2.4)
    zoom: int = 5
    emprise: tuple = (-5.5, 41.0, 10.0, 51.5)
    #: Radio LoRa : région Meshtastic, fréquence du réseau MeshCore (MHz), région MeshCore de
    #: l'émission (sans « # », voir emission_meshcore).
    region_meshtastic: str = "EU_868"
    frequence_meshcore_mhz: float = 869.525
    region_meshcore: str = "fr"
    puissance_max_dbm: int = 27
    #: Extrait OpenStreetMap (Geofabrik) pour les itinéraires et les tuiles hors ligne.
    extrait_osm: str = "europe/france"
    #: Sources ouvertes (codes de core/sources_ouvertes.SOURCES) qui couvrent ce territoire ;
    #: une instance du territoire ne relève qu'elles. None = toutes (la métropole).
    sources: frozenset | None = None
    #: Niveau intermédiaire entre la commune et le territoire, porté par Commune.epci_code
    #: (code -> nom). En Nouvelle-Calédonie : les provinces (il n'y a pas d'EPCI).
    niveaux_intermediaires: dict = field(default_factory=dict)
    libelle_niveau_intermediaire: str = "Intercommunal"
    liens: dict = field(default_factory=dict)


METROPOLE_TERRITOIRE = Territoire(code=METROPOLE, nom="France", fuseau="Europe/Paris", indicatif="33")

PROVINCES_NC = {
    "NC-PS": "Province Sud",
    "NC-PN": "Province Nord",
    "NC-PIL": "Province des Îles Loyauté",
}

AIRES_COUTUMIERES_NC = (
    "Hoot ma Whaap", "Paici-Camuki", "Ajië-Arhö", "Xârâcùù", "Drubea-Kapumë",
    "Nengone", "Drehu", "Iaai",
)

NOUVELLE_CALEDONIE = Territoire(
    code="988",
    nom="Nouvelle-Calédonie",
    fuseau="Pacific/Noumea",
    indicatif="687",
    chiffres_locaux=6,
    epsg=3163,
    nom_projection="RGNC91-93 Lambert Nouvelle-Calédonie",
    centre=(-21.3, 165.6),
    zoom=7,
    emprise=(163.5, -22.9, 168.2, -19.4),
    # Bande 915-928 MHz du Pacifique : À CONFIRMER auprès du gouvernement de la
    # Nouvelle-Calédonie avant toute émission. Fréquence MeshCore : celle du préréglage
    # australien, en attendant celle de la communauté locale.
    region_meshtastic="ANZ",
    frequence_meshcore_mhz=915.8,
    region_meshcore="nc",
    puissance_max_dbm=30,
    extrait_osm="australia-oceania/new-caledonia",
    sources=frozenset({"ORAGES_RADAR_CALEDONIE", "SEISMES", "FOYERS_ACTIFS", "QUALITE_AIR",
                       "NIVEAUX_MER", "FOUDRE_BLITZORTUNG", "PEI_OSM", "CARTOGRAPHIE_MESHCORE",
                       "PROPAGATION_HF"}),
    niveaux_intermediaires=PROVINCES_NC,
    libelle_niveau_intermediaire="Provincial",
    liens={
        "meteo": "https://www.meteo.nc",
        "securite_civile": "https://securite-civile.nc",
    },
)

#: Sources ouvertes mondiales, valables partout (séismes, foyers satellitaires, marégraphes,
#: foudre, points d'eau OpenStreetMap, couverture radio).
SOURCES_MONDIALES = frozenset({"SEISMES", "FOYERS_ACTIFS", "NIVEAUX_MER", "FOUDRE_BLITZORTUNG", "PEI_OSM",
                               "CARTOGRAPHIE_MESHCORE", "PROPAGATION_HF"})

# ── Les autres collectivités d'outre-mer (19/12/2026) ─────────────────────────────────────────
#
# Même traitement que la Nouvelle-Calédonie : communes chargées d'ici, numéros locaux, fuseau,
# sources mondiales seulement (Météo-France, Vigicrues, Géorisques ne les couvrent pas).
# **À confirmer sur place**, comme pour la Nouvelle-Calédonie : bande LoRa et fréquence MeshCore
# (Pacifique : préréglage ANZ provisoire ; Atlantique : la bande européenne, réglementation
# française), régions MeshCore, interlocuteurs de la sécurité civile.

ARCHIPELS_PF = {
    "PF-IDV": "Îles du Vent",
    "PF-ISLV": "Îles Sous-le-Vent",
    "PF-TG": "Tuamotu-Gambier",
    "PF-MQ": "Marquises",
    "PF-AUS": "Australes",
}

POLYNESIE_FRANCAISE = Territoire(
    code="987", nom="Polynésie française",
    # Tahiti ; les Marquises (UTC-9:30) et les Gambier (UTC-9) ont leur propre heure.
    fuseau="Pacific/Tahiti", indicatif="689", chiffres_locaux=8,
    # Fuseau UTM de Tahiti : les archipels lointains (Marquises, Gambier) gardent une
    # déformation de quelques pour cent, sans effet sur des tampons de quelques kilomètres.
    epsg=3297, nom_projection="RGPF / UTM 6S",
    centre=(-17.65, -149.45), zoom=9, emprise=(-155.0, -28.0, -134.0, -7.0),
    region_meshtastic="ANZ", frequence_meshcore_mhz=915.8, region_meshcore="pf", puissance_max_dbm=30,
    extrait_osm="australia-oceania/polynesie-francaise",
    sources=SOURCES_MONDIALES,
    niveaux_intermediaires=ARCHIPELS_PF, libelle_niveau_intermediaire="Archipel",
    liens={"meteo": "https://www.meteo.pf", "securite_civile": "https://www.polynesie-francaise.pref.gouv.fr"},
)

CIRCONSCRIPTIONS_WF = {
    "WF-UV": "Uvea (Wallis)",
    "WF-AL": "Alo (Futuna)",
    "WF-SG": "Sigave (Futuna)",
}

WALLIS_ET_FUTUNA = Territoire(
    code="986", nom="Wallis-et-Futuna", fuseau="Pacific/Wallis", indicatif="681", chiffres_locaux=6,
    epsg=8903, nom_projection="RGWF96 / UTM 1S",
    centre=(-13.8, -177.15), zoom=8, emprise=(-178.3, -14.4, -176.0, -13.1),
    region_meshtastic="ANZ", frequence_meshcore_mhz=915.8, region_meshcore="wf", puissance_max_dbm=30,
    extrait_osm="australia-oceania/wallis-et-futuna",
    sources=SOURCES_MONDIALES,
    niveaux_intermediaires=CIRCONSCRIPTIONS_WF, libelle_niveau_intermediaire="Circonscription",
    liens={"securite_civile": "https://www.wallis-et-futuna.gouv.fr"},
)

SAINT_PIERRE_ET_MIQUELON = Territoire(
    code="975", nom="Saint-Pierre-et-Miquelon", fuseau="America/Miquelon", indicatif="508", chiffres_locaux=6,
    epsg=4467, nom_projection="RGSPM06 / UTM 21N",
    centre=(46.92, -56.3), zoom=10, emprise=(-56.6, 46.7, -56.0, 47.2),
    region_meshcore="pm", extrait_osm="",
    # Vigilance Météo-France outre-mer : relevée sous son propre code (23/12/2026 : sans lui,
    # l'instance ne la relevait jamais et les règles de vigilance se taisaient).
    sources=SOURCES_MONDIALES | {"VIGILANCE_METEO", "VIGILANCE_OUTRE_MER"},
    liens={"meteo": "https://meteofrance.pm", "securite_civile": "https://www.saint-pierre-et-miquelon.gouv.fr"},
)

SAINT_BARTHELEMY = Territoire(
    code="977", nom="Saint-Barthélemy", fuseau="America/St_Barthelemy", indicatif="590",
    epsg=5490, nom_projection="RGAF09 / UTM 20N",
    centre=(17.9, -62.83), zoom=12, emprise=(-62.97, 17.85, -62.78, 17.98),
    region_meshcore="bl", extrait_osm="",
    sources=SOURCES_MONDIALES | {"VIGILANCE_METEO", "VIGILANCE_OUTRE_MER"},
    liens={"meteo": "https://meteofrance.gp", "securite_civile": "https://www.saint-barth-saint-martin.gouv.fr"},
)

SAINT_MARTIN = Territoire(
    code="978", nom="Saint-Martin", fuseau="America/Marigot", indicatif="590",
    epsg=5490, nom_projection="RGAF09 / UTM 20N",
    centre=(18.07, -63.06), zoom=12, emprise=(-63.16, 18.04, -62.96, 18.13),
    region_meshcore="mf", extrait_osm="",
    sources=SOURCES_MONDIALES | {"VIGILANCE_METEO", "VIGILANCE_OUTRE_MER"},
    liens={"meteo": "https://meteofrance.gp", "securite_civile": "https://www.saint-barth-saint-martin.gouv.fr"},
)

TERRITOIRES = {
    "988": NOUVELLE_CALEDONIE, "987": POLYNESIE_FRANCAISE, "986": WALLIS_ET_FUTUNA,
    "975": SAINT_PIERRE_ET_MIQUELON, "977": SAINT_BARTHELEMY, "978": SAINT_MARTIN,
}

# ── Les départements et régions d'outre-mer : affichage seulement (19/12/2026) ──────────────
#
# Pour le backend, ce sont des départements comme les autres (geo.api.gouv.fr, Géorisques,
# Météo-France, numéros nationaux en 0590/0692…) : ils ne sont PAS dans TERRITOIRES. Ils
# donnent seulement l'affichage (centre et zoom des cartes, fuseau) à une structure de ces
# départements, et la proposition faite à un visiteur.
DEPARTEMENTS_OUTRE_MER = {
    code: Territoire(code=code, nom=nom, fuseau=fz, indicatif=ind, epsg=epsg, nom_projection=proj,
                     centre=centre, zoom=zoom, emprise=emprise, region_meshcore=f"fr-{code}",
                     extrait_osm=f"europe/france/{osm}")
    for code, nom, fz, ind, epsg, proj, centre, zoom, emprise, osm in (
        ("971", "Guadeloupe", "America/Guadeloupe", "590", 5490, "RGAF09 / UTM 20N", (16.2, -61.55), 9,
         (-61.9, 15.8, -61.0, 16.55), "guadeloupe"),
        ("972", "Martinique", "America/Martinique", "596", 5490, "RGAF09 / UTM 20N", (14.65, -61.0), 10,
         (-61.3, 14.35, -60.75, 14.9), "martinique"),
        ("973", "Guyane", "America/Cayenne", "594", 2972, "RGFG95 / UTM 22N", (4.0, -53.0), 7,
         (-54.7, 2.1, -51.5, 5.85), "guyane"),
        ("974", "La Réunion", "Indian/Reunion", "262", 2975, "RGR92 / UTM 40S", (-21.13, 55.53), 9,
         (55.2, -21.4, 55.85, -20.85), "reunion"),
        ("976", "Mayotte", "Indian/Mayotte", "262", 4471, "RGM04 / UTM 38S", (-12.82, 45.15), 10,
         (44.95, -13.05, 45.35, -12.6), "mayotte"),
    )
}


def territoire_affichage(code_departement):
    """Le territoire d'affichage d'un département : collectivité (TERRITOIRES), département
    d'outre-mer (DEPARTEMENTS_OUTRE_MER), ou None (métropole)."""
    code = str(code_departement or "")
    return TERRITOIRES.get(code) or DEPARTEMENTS_OUTRE_MER.get(code)

# ── Les 33 communes de Nouvelle-Calédonie ───────────────────────────────────────────────────
#
# Code officiel géographique (988xx), nom officiel et centre (geo.api.gouv.fr), province, aire
# coutumière principale. geo.api.gouv.fr sert ces communes (par code, nom, code postal, point)
# mais ne connaît ni les provinces ni les aires coutumières : elles sont chargées d'ici
# (migration 0447, commande charger_territoire) et complétées par lui.
COMMUNES_NC = (
    ("98801", "Belep", "NC-PN", "Hoot ma Whaap", -19.7110, 163.6412),
    ("98802", "Bouloupari", "NC-PS", "Xârâcùù", -21.8901, 166.1346),
    ("98803", "Bourail", "NC-PS", "Ajië-Arhö", -21.5545, 165.4406),
    ("98804", "Canala", "NC-PN", "Xârâcùù", -21.4970, 165.9932),
    ("98805", "Dumbéa", "NC-PS", "Drubea-Kapumë", -22.1337, 166.4970),
    ("98806", "Farino", "NC-PS", "Xârâcùù", -21.6480, 165.7568),
    ("98807", "Hienghène", "NC-PN", "Hoot ma Whaap", -20.7333, 164.8356),
    ("98808", "Houaïlou", "NC-PN", "Ajië-Arhö", -21.3189, 165.5605),
    ("98809", "L'Île-des-Pins", "NC-PS", "Drubea-Kapumë", -22.6132, 167.4757),
    ("98810", "Kaala-Gomen", "NC-PN", "Hoot ma Whaap", -20.7203, 164.5001),
    ("98811", "Koné", "NC-PN", "Paici-Camuki", -21.0276, 164.9024),
    ("98812", "Koumac", "NC-PN", "Hoot ma Whaap", -20.5133, 164.2925),
    ("98813", "La Foa", "NC-PS", "Xârâcùù", -21.7474, 165.8716),
    ("98814", "Lifou", "NC-PIL", "Drehu", -20.9581, 167.3788),
    ("98815", "Maré", "NC-PIL", "Nengone", -21.3952, 167.8386),
    ("98816", "Moindou", "NC-PS", "Ajië-Arhö", -21.6466, 165.6568),
    ("98817", "Le Mont-Dore", "NC-PS", "Drubea-Kapumë", -22.5171, 166.7682),
    ("98818", "Nouméa", "NC-PS", "Drubea-Kapumë", -22.3363, 166.4076),
    ("98819", "Ouégoa", "NC-PN", "Hoot ma Whaap", -20.3177, 164.4260),
    ("98820", "Ouvéa", "NC-PIL", "Iaai", -20.4806, 166.3602),
    ("98821", "Païta", "NC-PS", "Drubea-Kapumë", -22.0651, 166.2770),
    ("98822", "Poindimié", "NC-PN", "Paici-Camuki", -20.9337, 165.1927),
    ("98823", "Ponérihouen", "NC-PN", "Paici-Camuki", -21.1297, 165.3366),
    ("98824", "Pouébo", "NC-PN", "Hoot ma Whaap", -20.4103, 164.5946),
    ("98825", "Pouembout", "NC-PN", "Paici-Camuki", -21.1913, 164.9818),
    ("98826", "Poum", "NC-PN", "Hoot ma Whaap", -20.2029, 164.0740),
    ("98827", "Poya", "NC-PN", "Ajië-Arhö", -21.3374, 165.1764),
    ("98828", "Sarraméa", "NC-PS", "Xârâcùù", -21.6229, 165.8274),
    ("98829", "Thio", "NC-PS", "Xârâcùù", -21.7220, 166.2810),
    ("98830", "Touho", "NC-PN", "Paici-Camuki", -20.8027, 165.1440),
    ("98831", "Voh", "NC-PN", "Paici-Camuki", -20.8788, 164.7405),
    ("98832", "Yaté", "NC-PS", "Drubea-Kapumë", -22.1000, 166.7309),
    ("98833", "Kouaoua", "NC-PN", "Ajië-Arhö", -21.4584, 165.7661),
)

#: Population et codes postaux officiels (geo.api.gouv.fr, relevés le 19/12/2026).
POPULATION_NC = {"98801": 686, "98802": 3359, "98803": 5575, "98804": 3911, "98805": 34926, "98806": 736, "98807": 2455, "98808": 3756, "98809": 2050, "98810": 2112, "98811": 8048, "98812": 4272, "98813": 3449, "98814": 9225, "98815": 6284, "98816": 944, "98817": 25303, "98818": 85976, "98819": 2409, "98820": 3162, "98821": 27609, "98822": 4613, "98823": 2332, "98824": 2292, "98825": 3062, "98826": 1597, "98827": 2962, "98828": 581, "98829": 2581, "98830": 2284, "98831": 3122, "98832": 1588, "98833": 1335}
CODES_POSTAUX_NC = {"98801": ["98811"], "98802": ["98812"], "98803": ["98870"], "98804": ["98813"], "98805": ["98835"], "98806": ["98881"], "98807": ["98815"], "98808": ["98816"], "98809": ["98832"], "98810": ["98817"], "98811": ["98859"], "98812": ["98850"], "98813": ["98880"], "98814": ["98820"], "98815": ["98828"], "98816": ["98819"], "98817": ["98809"], "98818": ["98800"], "98819": ["98821"], "98820": ["98814"], "98821": ["98889"], "98822": ["98822"], "98823": ["98823"], "98824": ["98824"], "98825": ["98825"], "98826": ["98826"], "98827": ["98827"], "98828": ["98882"], "98829": ["98829"], "98830": ["98831"], "98831": ["98833"], "98832": ["98834"], "98833": ["98818"]}


# ── Collectivités d'outre-mer (19/12/2026) : communes officielles (geo.api.gouv.fr, relevées le
# 19/12/2026) ; archipels de Polynésie et circonscriptions (royaumes) de Wallis-et-Futuna en
# niveau intermédiaire, comme les provinces calédoniennes.

COMMUNES_PM = (
    ("97501", "Miquelon-Langlade", "", "", 46.9711, -56.3405),
    ("97502", "Saint-Pierre", "", "", 46.788, -56.1805),
)
COMMUNES_BL = (
    ("97701", "Saint-Barthélemy", "", "", 17.9204, -62.8601),
)
COMMUNES_MF = (
    ("97801", "Saint-Martin", "", "", 18.0855, -63.062),
)
COMMUNES_WF = (
    ("98611", "Alo", "WF-AL", "", -14.3042, -178.0792),
    ("98612", "Sigave", "WF-SG", "", -14.2743, -178.1584),
    ("98613", "Uvea", "WF-UV", "", -13.2846, -176.2065),
)
COMMUNES_PF = (
    ("98711", "Anaa", "PF-TG", "", -16.8951, -144.8758),
    ("98712", "Arue", "PF-IDV", "", -17.0496, -149.5463),
    ("98713", "Arutua", "PF-TG", "", -15.4938, -146.438),
    ("98714", "Bora-Bora", "PF-ISLV", "", -16.4376, -151.7585),
    ("98715", "Faaa", "PF-IDV", "", -17.5843, -149.56),
    ("98716", "Fakarava", "PF-TG", "", -16.0532, -145.6178),
    ("98717", "Fangatau", "PF-TG", "", -15.9797, -140.17),
    ("98718", "Fatu-Hiva", "PF-MQ", "", -10.4657, -138.6088),
    ("98719", "Gambier", "PF-TG", "", -22.0353, -136.186),
    ("98720", "Hao", "PF-TG", "", -18.7199, -141.8698),
    ("98721", "Hikueru", "PF-TG", "", -17.611, -142.5538),
    ("98722", "Hitiaa O Te Ra", "PF-IDV", "", -17.5914, -149.3909),
    ("98723", "Hiva-Oa", "PF-MQ", "", -9.7286, -138.9803),
    ("98724", "Huahine", "PF-ISLV", "", -16.7517, -150.996),
    ("98725", "Mahina", "PF-IDV", "", -17.5575, -149.4753),
    ("98726", "Makemo", "PF-TG", "", -16.6551, -143.3857),
    ("98727", "Manihi", "PF-TG", "", -14.4453, -146.0776),
    ("98728", "Maupiti", "PF-ISLV", "", -16.78, -153.9401),
    ("98729", "Moorea-Maiao", "PF-IDV", "", -17.506, -149.9179),
    ("98730", "Napuka", "PF-TG", "", -14.1661, -141.2747),
    ("98731", "Nuku-Hiva", "PF-MQ", "", -8.6775, -140.6052),
    ("98732", "Nukutavake", "PF-TG", "", -18.7825, -138.8598),
    ("98733", "Paea", "PF-IDV", "", -17.6961, -149.5485),
    ("98734", "Papara", "PF-IDV", "", -17.7119, -149.508),
    ("98735", "Papeete", "PF-IDV", "", -17.5572, -149.5555),
    ("98736", "Pirae", "PF-IDV", "", -17.5699, -149.5223),
    ("98737", "Pukapuka", "PF-TG", "", -14.8202, -138.8203),
    ("98738", "Punaauia", "PF-IDV", "", -17.618, -149.5486),
    ("98739", "Raivavae", "PF-AUS", "", -23.8696, -147.6504),
    ("98740", "Rangiroa", "PF-TG", "", -15.1921, -147.8597),
    ("98741", "Rapa", "PF-AUS", "", -27.6451, -144.3053),
    ("98742", "Reao", "PF-TG", "", -18.4685, -136.4666),
    ("98743", "Rimatara", "PF-AUS", "", -22.6457, -152.822),
    ("98744", "Rurutu", "PF-AUS", "", -22.4437, -151.3771),
    ("98745", "Tahaa", "PF-ISLV", "", -16.6197, -151.4907),
    ("98746", "Tahuata", "PF-MQ", "", -9.9575, -139.0833),
    ("98747", "Taiarapu-Est", "PF-IDV", "", -17.7821, -149.1276),
    ("98748", "Taiarapu-Ouest", "PF-IDV", "", -17.8103, -149.2446),
    ("98749", "Takaroa", "PF-TG", "", -14.494, -144.989),
    ("98750", "Taputapuatea", "PF-ISLV", "", -16.8208, -151.395),
    ("98751", "Tatakoto", "PF-TG", "", -17.3513, -138.3941),
    ("98752", "Teva I Uta", "PF-IDV", "", -17.7224, -149.3992),
    ("98753", "Tubuai", "PF-AUS", "", -23.3687, -149.4626),
    ("98754", "Tumaraa", "PF-ISLV", "", -16.8301, -151.453),
    ("98755", "Tureia", "PF-TG", "", -21.8794, -139.0412),
    ("98756", "Ua-Huka", "PF-MQ", "", -8.9098, -139.5493),
    ("98757", "Ua-Pou", "PF-MQ", "", -9.4092, -140.0731),
    ("98758", "Uturoa", "PF-ISLV", "", -16.7425, -151.4544),
)
POPULATION_COM = {"97501": 596, "97502": 5194, "97701": 10660, "97801": 31160, "98611": 1875, "98612": 1188, "98613": 8088, "98711": 970, "98712": 10322, "98713": 1736, "98714": 10758, "98715": 29826, "98716": 1679, "98717": 323, "98718": 600, "98719": 1570, "98720": 1227, "98721": 199, "98722": 10196, "98723": 2371, "98724": 6263, "98725": 14623, "98726": 1391, "98727": 1138, "98728": 1302, "98729": 18201, "98730": 307, "98731": 3025, "98732": 287, "98733": 12756, "98734": 11743, "98735": 26654, "98736": 14068, "98737": 137, "98738": 28781, "98739": 900, "98740": 3761, "98741": 451, "98742": 513, "98743": 893, "98744": 2163, "98745": 5296, "98746": 595, "98747": 13602, "98748": 8371, "98749": 1050, "98750": 5007, "98751": 180, "98752": 10837, "98753": 2185, "98754": 3718, "98755": 261, "98756": 719, "98757": 2168, "98758": 3663}
CODES_POSTAUX_COM = {"97501": ["97500"], "97502": ["97500"], "97701": ["97133"], "97801": ["97150"], "98611": ["98610"], "98612": ["98620"], "98613": ["98600"], "98711": ["98760", "98786", "98790"], "98712": ["98701"], "98713": ["98761", "98762", "98785"], "98714": ["98730"], "98715": ["98704"], "98716": ["98763", "98764", "98787", "98790"], "98717": ["98765", "98766"], "98718": ["98740"], "98719": ["98755", "98792", "98793"], "98720": ["98767", "98790"], "98721": ["98768", "98790"], "98722": ["98705", "98706", "98707", "98708"], "98723": ["98741", "98749", "98796"], "98724": ["98731", "98732"], "98725": ["98709", "98710"], "98726": ["98769", "98789", "98790"], "98727": ["98770", "98771"], "98728": ["98732"], "98729": ["98728", "98729"], "98730": ["98772"], "98731": ["98742", "98748", "98796"], "98732": ["98773", "98788"], "98733": ["98711"], "98734": ["98712"], "98735": ["98714"], "98736": ["98716"], "98737": ["98774"], "98738": ["98703", "98718"], "98739": ["98750"], "98740": ["98775", "98776", "98777", "98778", "98790"], "98741": ["98751", "98794"], "98742": ["98779", "98780"], "98743": ["98752", "98795"], "98744": ["98753"], "98745": ["98733", "98734"], "98746": ["98743"], "98747": ["98719", "98720", "98721", "98722"], "98748": ["98723", "98724", "98725"], "98749": ["98781", "98782", "98790"], "98750": ["98735"], "98751": ["98783"], "98752": ["98726", "98727"], "98753": ["98754"], "98754": ["98735"], "98755": ["98784"], "98756": ["98744", "98747"], "98757": ["98745", "98746"], "98758": ["98735"]}

COMMUNES_PAR_TERRITOIRE = {"988": COMMUNES_NC, "987": COMMUNES_PF, "986": COMMUNES_WF, "975": COMMUNES_PM,
                           "977": COMMUNES_BL, "978": COMMUNES_MF}
POPULATION_PAR_COMMUNE = {**POPULATION_NC, **POPULATION_COM}
CODES_POSTAUX_PAR_COMMUNE = {**CODES_POSTAUX_NC, **CODES_POSTAUX_COM}


# ── Le territoire d'une donnée ──────────────────────────────────────────────────────────────

def departement_de_commune(code_commune) -> str | None:
    """Code du département (ou du territoire) d'une commune, d'après son code INSEE :
    « 33063 » -> « 33 », « 2A004 » -> « 2A », « 97411 » -> « 974 », « 98818 » -> « 988 ».

    Remplace les `code[:2]` (et `code[:3] if code.startswith("97")`) dispersés, qui
    rendaient « 98 » pour une commune calédonienne."""
    code = str(code_commune or "").strip().upper()
    if len(code) < 2:
        return None
    if code[:2] in ("97", "98"):
        return code[:3] if len(code) >= 3 else None
    return code[:2]


def territoire(code_departement) -> Territoire:
    """Le territoire d'un département : la Nouvelle-Calédonie pour « 988 », la France sinon."""
    return TERRITOIRES.get(str(code_departement or "")) or METROPOLE_TERRITOIRE


def territoire_de_commune(code_commune) -> Territoire:
    return territoire(departement_de_commune(code_commune))


def source_couverte(nom_source, code_departement=None) -> bool:
    """Vrai si une source de données nationale couvre ce département (ou l'instance)."""
    t = territoire(code_departement) if code_departement else territoire_instance()
    return t.sources is None or nom_source in t.sources


def fuseau(code_departement=None) -> ZoneInfo:
    t = territoire(code_departement) if code_departement else territoire_instance()
    return ZoneInfo(t.fuseau)


def nom_niveau_intermediaire(code) -> str | None:
    """Nom d'une province calédonienne d'après son code (« NC-PS »), sinon None."""
    for t in TERRITOIRES.values():
        if code in t.niveaux_intermediaires:
            return t.niveaux_intermediaires[code]
    return None


# ── Le territoire de l'instance ─────────────────────────────────────────────────────────────

def code_territoire_instance() -> str:
    return (os.environ.get("TERRITOIRE_INSTANCE") or "").strip().upper()


def territoire_instance() -> Territoire:
    """Territoire de cette installation (TERRITOIRE_INSTANCE), la France par défaut."""
    return TERRITOIRES.get(code_territoire_instance()) or METROPOLE_TERRITOIRE


def en_dict(t: Territoire) -> dict:
    """Ce que l'interface et l'appli lisent (GET /api/territoire/)."""
    return {
        "code": t.code,
        "nom": t.nom,
        "fuseau": t.fuseau,
        "indicatif": t.indicatif,
        "chiffres_locaux": t.chiffres_locaux,
        "epsg": t.epsg,
        "centre": list(t.centre),
        "zoom": t.zoom,
        "emprise": list(t.emprise),
        "region_meshtastic": t.region_meshtastic,
        "frequence_meshcore_mhz": t.frequence_meshcore_mhz,
        "region_meshcore": t.region_meshcore,
        "puissance_max_dbm": t.puissance_max_dbm,
        "sources": sorted(t.sources) if t.sources is not None else None,
        "niveaux_intermediaires": t.niveaux_intermediaires,
        "libelle_niveau_intermediaire": t.libelle_niveau_intermediaire,
        "liens": t.liens,
    }


# ── Chargement du référentiel ───────────────────────────────────────────────────────────────

TYPES_INSTITUTION_DU_TERRITOIRE = {
    "988": (
        ("dscgr", "Sécurité civile (DSCGR, gouvernement de la Nouvelle-Calédonie)"),
        ("haut_commissariat", "Haut-commissariat de la République"),
        ("province", "Province"),
    ),
    "987": (("haut_commissariat", "Haut-commissariat de la République"),),
}


def charger_referentiel(code_territoire, communes_model=None, departement_model=None,
                        type_model=None) -> int:
    """Charge (ou remet à jour) les communes d'un territoire hors geo.api.gouv.fr, sa ligne dans
    la table des départements et ses types d'institution. Rend le nombre de communes.

    Les modèles peuvent être passés (migration de données) ; sinon ceux de core.models."""
    if communes_model is None:
        from .models import Commune as communes_model, Departement as departement_model
        from .models import InstitutionType as type_model
    lignes = COMMUNES_PAR_TERRITOIRE.get(code_territoire) or ()
    for code, nom, niveau, aire, lat, lon in lignes:
        communes_model.objects.update_or_create(code=code, defaults={
            "nom": nom, "departement_code": code_territoire, "region_code": code_territoire,
            "epci_code": niveau, "aire_coutumiere": aire,
            "centre_latitude": lat, "centre_longitude": lon,
            "population": POPULATION_PAR_COMMUNE.get(code),
        })
    t = TERRITOIRES.get(code_territoire)
    if t is not None and departement_model is not None:
        departement_model.objects.update_or_create(
            code=code_territoire, defaults={"nom": t.nom, "region_code": code_territoire})
    if type_model is not None:
        for code, libelle in TYPES_INSTITUTION_DU_TERRITOIRE.get(code_territoire, ()):
            if not type_model.objects.filter(code__iexact=code).exists():
                type_model.objects.create(code=code, libelle=libelle, est_public=True)
    return len(lignes)


def _sans_accents(texte):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", texte or "")
                   if unicodedata.category(c) != "Mn").lower().replace("'", " ").replace("-", " ").strip()


def commune_locale_par_nom(nom) -> str | None:
    """Code INSEE d'une commune des territoires hors geo.api.gouv.fr, d'après son nom
    (« Noumea », « Île des Pins », « Mont-Dore »), sinon None."""
    cible = _sans_accents(nom)
    if not cible:
        return None
    for lignes in COMMUNES_PAR_TERRITOIRE.values():
        for code, nom_commune, *_ in lignes:
            n = _sans_accents(nom_commune)
            if cible in (n, n.removeprefix("l ").removeprefix("le ")):
                return code
    return None


def _territoires_projetes():
    """La métropole, les collectivités et les départements d'outre-mer : chacun sa projection."""
    return (METROPOLE_TERRITOIRE, *TERRITOIRES.values(), *DEPARTEMENTS_OUTRE_MER.values())


def _dans(t, longitude, latitude):
    o, s, e, n = t.emprise
    return o <= longitude <= e and s <= latitude <= n


def epsg_metrique(longitude, latitude) -> int:
    """Projection métrique locale d'un point : celle du territoire dont l'emprise le contient
    (Lambert NC, RGPF UTM 6S, RGR92 UTM 40S à La Réunion…), le Lambert 93 sinon."""
    if longitude is None or latitude is None:
        return METROPOLE_TERRITOIRE.epsg
    for t in _territoires_projetes()[1:]:
        if _dans(t, longitude, latitude):
            return t.epsg
    return METROPOLE_TERRITOIRE.epsg


def nom_de_projection(epsg) -> str:
    """Le nom d'une projection locale (« Lambert 93 », « RGPF / UTM 6S »)."""
    return {2154: "Lambert 93", 3163: "Lambert NC"}.get(epsg) or next(
        (t.nom_projection for t in _territoires_projetes() if t.epsg == epsg), f"EPSG:{epsg}")


def projections_connues() -> set:
    return {t.epsg for t in _territoires_projetes()}


def deviner_epsg(x, y, departement=None) -> int | None:
    """La projection de coordonnées X/Y sans système déclaré (19/12/2026) : celle qui place le
    point dans son propre territoire. Les zones UTM se chevauchent en chiffres (un X/Y de
    Guyane ressemble à du Lambert NC ; ceux de La Réunion et de la Polynésie, toutes deux en UTM
    sud, tombent chacun dans l'emprise de l'autre) : quand plusieurs conviennent, le
    département de la donnée tranche ; sans lui, None plutôt qu'un point au bout du monde."""
    from django.contrib.gis.geos import Point

    possibles, vues = [], set()
    for t in _territoires_projetes():
        if t.epsg in vues:
            continue
        vues.add(t.epsg)
        try:
            p = Point(float(x), float(y), srid=t.epsg)
            p.transform(4326)
        except Exception:
            continue
        if any(u.epsg == t.epsg and _dans(u, p.x, p.y) for u in _territoires_projetes()):
            possibles.append(t.epsg)
    if len(possibles) == 1:
        return possibles[0]
    if departement:
        attendu = (territoire_affichage(departement) or METROPOLE_TERRITOIRE).epsg
        if attendu in possibles:
            return attendu
    return None


def epsg_de_geometrie(geometrie) -> int:
    try:
        c = geometrie.centroid
        if geometrie.srid and geometrie.srid != 4326:
            c = c.transform(4326, clone=True)
        return epsg_metrique(c.x, c.y)
    except Exception:
        return METROPOLE_TERRITOIRE.epsg
