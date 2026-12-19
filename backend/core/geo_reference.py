"""Référentiel administratif français statique (départements/régions) — une liste fermée,
quasi immuable (le dernier découpage régional date de 2016), pas besoin de la résoudre via
geo.api.gouv.fr à chaque fois comme Commune (variable, ~35000 lignes). Sert à afficher un nom
lisible pour Institution.secteur_nom sans appel réseau pour ces deux niveaux."""

DEPARTEMENTS = {
    "01": "Ain", "02": "Aisne", "03": "Allier", "04": "Alpes-de-Haute-Provence",
    "05": "Hautes-Alpes", "06": "Alpes-Maritimes", "07": "Ardèche", "08": "Ardennes",
    "09": "Ariège", "10": "Aube", "11": "Aude", "12": "Aveyron", "13": "Bouches-du-Rhône",
    "14": "Calvados", "15": "Cantal", "16": "Charente", "17": "Charente-Maritime", "18": "Cher",
    "19": "Corrèze", "21": "Côte-d'Or", "22": "Côtes-d'Armor", "23": "Creuse", "24": "Dordogne",
    "25": "Doubs", "26": "Drôme", "27": "Eure", "28": "Eure-et-Loir", "29": "Finistère",
    "2A": "Corse-du-Sud", "2B": "Haute-Corse", "30": "Gard", "31": "Haute-Garonne", "32": "Gers",
    "33": "Gironde", "34": "Hérault", "35": "Ille-et-Vilaine", "36": "Indre",
    "37": "Indre-et-Loire", "38": "Isère", "39": "Jura", "40": "Landes",
    "41": "Loir-et-Cher", "42": "Loire", "43": "Haute-Loire", "44": "Loire-Atlantique",
    "45": "Loiret", "46": "Lot", "47": "Lot-et-Garonne", "48": "Lozère",
    "49": "Maine-et-Loire", "50": "Manche", "51": "Marne", "52": "Haute-Marne",
    "53": "Mayenne", "54": "Meurthe-et-Moselle", "55": "Meuse", "56": "Morbihan",
    "57": "Moselle", "58": "Nièvre", "59": "Nord", "60": "Oise", "61": "Orne",
    "62": "Pas-de-Calais", "63": "Puy-de-Dôme", "64": "Pyrénées-Atlantiques",
    "65": "Hautes-Pyrénées", "66": "Pyrénées-Orientales", "67": "Bas-Rhin", "68": "Haut-Rhin",
    "69": "Rhône", "70": "Haute-Saône", "71": "Saône-et-Loire", "72": "Sarthe",
    "73": "Savoie", "74": "Haute-Savoie", "75": "Paris", "76": "Seine-Maritime",
    "77": "Seine-et-Marne", "78": "Yvelines", "79": "Deux-Sèvres", "80": "Somme",
    "81": "Tarn", "82": "Tarn-et-Garonne", "83": "Var", "84": "Vaucluse", "85": "Vendée",
    "86": "Vienne", "87": "Haute-Vienne", "88": "Vosges", "89": "Yonne",
    "90": "Territoire de Belfort", "91": "Essonne", "92": "Hauts-de-Seine",
    "93": "Seine-Saint-Denis", "94": "Val-de-Marne", "95": "Val-d'Oise",
    "971": "Guadeloupe", "972": "Martinique", "973": "Guyane", "974": "La Réunion",
    "976": "Mayotte", "988": "Nouvelle-Calédonie",
    # Collectivités d'outre-mer (19/12/2026), comme la Nouvelle-Calédonie.
    "975": "Saint-Pierre-et-Miquelon", "977": "Saint-Barthélemy", "978": "Saint-Martin",
    "986": "Wallis-et-Futuna", "987": "Polynésie française",
}

REGIONS = {
    "01": "Guadeloupe", "02": "Martinique", "03": "Guyane", "04": "La Réunion",
    "06": "Mayotte", "11": "Île-de-France", "24": "Centre-Val de Loire",
    "27": "Bourgogne-Franche-Comté", "28": "Normandie", "32": "Hauts-de-France",
    "44": "Grand Est", "52": "Pays de la Loire", "53": "Bretagne",
    "75": "Nouvelle-Aquitaine", "76": "Occitanie", "84": "Auvergne-Rhône-Alpes",
    "93": "Provence-Alpes-Côte d'Azur", "94": "Corse",
    # Nouvelle-Calédonie (19/12/2026) : territoire et « région » ne font qu'un, comme pour les
    # départements d'outre-mer ; le niveau intermédiaire est la province (Commune.epci_code).
    "988": "Nouvelle-Calédonie",
    "975": "Saint-Pierre-et-Miquelon", "977": "Saint-Barthélemy", "978": "Saint-Martin",
    "986": "Wallis-et-Futuna", "987": "Polynésie française",
}

# Niveau de secteur consultable selon le type d'institution — voir _institution_secteur_or_400
# (core/views.py). Une mairie/police municipale voit sa commune ; une communauté de communes
# voit son EPCI ; les acteurs départementaux (SDIS, gendarmerie, préfecture, sous-préfecture,
# conseil départemental) voient leur département ; un conseil régional voit sa région. Un type
# non listé retombe sur "commune" (le niveau le plus restrictif), jamais un niveau plus large
# par défaut.
SECTEUR_NIVEAU_PAR_TYPE_INSTITUTION = {
    "MAIRIE": "commune",
    "POLICE_MUNICIPALE": "commune",
    "EPCI": "epci",
    "SDIS": "departement",
    "GENDARMERIE": "departement",
    "PREFECTURE": "departement",
    "SOUS_PREF": "departement",
    "CG": "departement",
    "CR": "region",
    # Nouvelle-Calédonie (19/12/2026) : la sécurité civile (DSCGR, gouvernement de la
    # Nouvelle-Calédonie) et le haut-commissariat voient tout le territoire ; une province voit
    # ses communes, portées par le niveau intermédiaire (epci_code = « NC-PS », « NC-PN »,
    # « NC-PIL »).
    "DSCGR": "departement",
    "HAUT_COMMISSARIAT": "departement",
    "PROVINCE": "epci",
}

SECTEUR_NIVEAU_LABEL = {
    "commune": "Communal",
    "epci": "Intercommunal",
    "departement": "Départemental",
    "region": "Régional",
    "national": "National",
}
