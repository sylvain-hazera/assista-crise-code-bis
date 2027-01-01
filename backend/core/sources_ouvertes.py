"""Relevé planifié des sources ouvertes copiées en base : la « veille du territoire ».

Vingt-cinq sources aujourd'hui -- vigilance (métropole et outre-mer), mesures des stations, pluie, rafales, vent, neige et verglas prévus, météo des forêts et
risque d'avalanche (Météo-France), vigilance crues (Vigicrues), hauteurs d'eau en rivière (Hub'Eau), niveau de la mer (Shom), antennes mobiles en panne (Arcep), qualité de l'air estimée (OpenWeather), restrictions d'eau (VigiEau),
foyers actifs (NASA FIRMS) et surfaces brûlées (EFFIS), événements routiers et circulation (Bison Futé), arrêtés de circulation (DiaLog),
recours aux urgences (Santé publique France), radioactivité ambiante (Téléray), séismes
(BCSF-Rénass), défibrillateurs (Géo'DAE), stations de carburant. Toutes obéissent à la même règle (15/11/2026) :

1. Seul le serveur appelle, depuis la tâche planifiée, et toujours pour la France ENTIÈRE.
   Aucun navigateur n'interroge ces services, aucune requête d'utilisateur ne déclenche d'appel
   sortant, et rien de ce qui part ne désigne une personne, une commune ou une institution.
2. La réponse est copiée en base ; les écrans et les alertes lisent la copie.
3. Chaque relevé laisse une trace (`ReleveSourceOuverte`) : c'est elle qui dit si un relevé est
   dû, et qui permet à la supervision de signaler une source qui ne se rafraîchit plus.

Ajouter une source = écrire son module (une fonction `relever()` qui rend un nombre de lignes
et lève une exception en cas d'échec) et l'inscrire dans SOURCES.

Sur un satellite ou un poste de développement sans accès aux sources, tout cela se tait : les
relevés échouent, la trace le dit, les écrans affichent « aucun relevé ».
"""
import datetime
import logging
from collections import namedtuple

from django.utils import timezone

from . import (
    antennes_mobiles, cartographie_meshcore, points_eau_osm, arretes_circulation, avalanche, carburants, circulation, cumuls_pluie, defibrillateurs, feux_satellite, foyers_actifs, hauteurs_eau, meteo_forets, meteo_france, nappes, niveaux_mer,
    doppler, feux_mtg, foudre, observations_meteo, orages, orages_de_feu, pluie, referentiel_adresses,
    precipitations_hiver, propagation, qualite_air, radioactivite, rafales, restrictions_eau, routes_departementales, sante_urgences, seismes, trafic_routier, vent,
    vigilance_crues,
)

logger = logging.getLogger(__name__)

# `intervalle` : délai minimal entre deux relevés réussis. `perime_apres` : âge au-delà duquel
# la copie ne doit plus être présentée comme actuelle (écrans et supervision).
Source = namedtuple("Source", "code libelle relever intervalle perime_apres attribution")

def _releve_par_service():
    raise RuntimeError("Source écoutée en continu par son propre service, pas relevée ici.")


SOURCES = {
    source.code: source for source in (
        Source("VIGILANCE_METEO", "Vigilance météorologique", meteo_france.relever,
               datetime.timedelta(minutes=9), meteo_france.FRAICHEUR_MAX, "Météo-France"),
        # Même API, même clé, autre produit : une archive pour tous les territoires.
        Source("VIGILANCE_OUTRE_MER", "Vigilance météorologique outre-mer", meteo_france.relever_outre_mer,
               datetime.timedelta(minutes=9), meteo_france.FRAICHEUR_MAX, "Météo-France"),
        # Mesures des stations : un paquet toutes les six minutes, relevé à chaque passage.
        Source("OBSERVATIONS_METEO", "Mesures des stations météorologiques",
               observations_meteo.relever, datetime.timedelta(minutes=9),
               datetime.timedelta(hours=1), "Météo-France"),
        # Pluie prévue : douze images par heure quand un nouveau calcul paraît, presque rien
        # entre-temps (les échéances déjà copiées ne sont pas redemandées).
        Source("PLUIE_PREVISION", "Pluie prévue (prévision immédiate)", pluie.relever,
               datetime.timedelta(minutes=9), datetime.timedelta(hours=1), "Météo-France"),
        # Orages selon les relevés radar (19/11/2026) : placé ici et non en fin de liste, où
        # se rangent les sources lentes ; de toute façon hors du cron : une image toutes les cinq minutes. Relevé
        # par son propre service (`manage.py analyser_orages --service`), qui regarde chaque
        # minute si une image est parue -- pas par le cron de dix minutes, trop lent.
        Source("ORAGES_RADAR", "Orages et pluies intenses (radar)", orages.relever,
               datetime.timedelta(minutes=1), orages.FRAICHEUR_MAX, "Météo-France"),
        # La Réunion (20/11/2026) : sa propre mosaïque, même service, même analyse.
        Source("ORAGES_RADAR_REUNION", "Orages et pluies intenses (radar, La Réunion)", orages.relever_reunion,
               datetime.timedelta(minutes=1), orages.FRAICHEUR_MAX, "Météo-France"),
        Source("ORAGES_RADAR_ANTILLES", "Orages et pluies intenses (radar, Antilles)", orages.relever_antilles,
               datetime.timedelta(minutes=1), orages.FRAICHEUR_MAX, "Météo-France"),
        Source("ORAGES_RADAR_CALEDONIE", "Orages et pluies intenses (radar, Nouvelle-Calédonie)",
               orages.relever_caledonie, datetime.timedelta(minutes=1), orages.FRAICHEUR_MAX, "Météo-France"),
        # Éclairs vus par le satellite MTG (19/11/2026) : même service que les orages, un
        # produit par tranche de dix minutes, paru dix à vingt minutes après coup.
        Source("FOUDRE_MTG", "Éclairs vus par satellite (MTG)", foudre.relever,
               datetime.timedelta(minutes=2), foudre.FRAICHEUR_MAX, "EUMETSAT (MTG Lightning Imager)"),
        # Signatures Doppler des cellules intenses (19/11/2026) : rotation, grêle, divergence, lues
        # radar par radar après chaque analyse des orages, par le même service.
        Source("DOPPLER_RADAR", "Rotation, grêle et divergence (radars Doppler)", doppler.relever,
               datetime.timedelta(minutes=4), datetime.timedelta(minutes=30), "Météo-France"),
        # Feux en cours suivis par le satellite MTG (20/11/2026) : une liste de pixels en feu
        # toutes les dix minutes (LSA SAF), lue par le même service que les orages, qui croise
        # chaque feu avec les cellules radar et la foudre.
        Source("FEUX_MTG", "Feux en cours suivis par satellite (MTG)", feux_mtg.relever,
               datetime.timedelta(minutes=4), feux_mtg.FRAICHEUR_MAX, feux_mtg.ATTRIBUTION),
        # Impacts Blitzortung, à titre indicatif (19/11/2026) : écoutés en continu par leur propre
        # service (`manage.py ecouter_blitzortung --service`), qui tient cette trace à jour.
        Source("FOUDRE_BLITZORTUNG", "Impacts de foudre Blitzortung (indicatif)", _releve_par_service,
               datetime.timedelta(minutes=1), datetime.timedelta(minutes=15), "Blitzortung.org et ses contributeurs"),
        # Vent moyen pour l'animation de la carte : un calcul toutes les six heures, une
        # échéance nouvelle par heure, 300 Ko chacune.
        Source("VENT", "Vent prévu (écoulement, modèle ARPEGE)", vent.relever,
               datetime.timedelta(minutes=19), datetime.timedelta(hours=3), "Météo-France"),
        # Vigicrues publie deux fois par jour et à chaque aggravation : une demi-heure borne
        # le retard sans retélécharger 2 Mo à chaque passage.
        Source("VIGILANCE_CRUES", "Vigilance crues par tronçon", vigilance_crues.relever,
               datetime.timedelta(minutes=29), datetime.timedelta(hours=6),
               "Vigicrues - réseau de prévision des crues"),
        # Les stations mesurent toutes les 5 à 60 minutes ; trois pages à lire à chaque passage.
        Source("HAUTEURS_EAU", "Hauteurs d'eau mesurées en rivière", hauteurs_eau.relever,
               datetime.timedelta(minutes=19), datetime.timedelta(hours=2),
               "Hub'Eau - plate-forme nationale d'hydrométrie"),
        # Chaque ouvrage transmet environ une fois par jour : quatre lectures quotidiennes suffisent.
        Source("NAPPES", "Niveau des nappes souterraines", nappes.relever,
               datetime.timedelta(hours=6), datetime.timedelta(hours=36),
               "Hub'Eau - réseau ADES (BRGM)"),
        # Une demande par marégraphe (140 environ), plus le (ré)ajustement de la marée de
        # quelques stations : une à deux minutes, deux fois par heure.
        Source("NIVEAUX_MER", "Niveau de la mer aux marégraphes", niveaux_mer.relever,
               datetime.timedelta(minutes=29), datetime.timedelta(hours=3),
               "Shom - réseaux de marégraphes REFMAR"),
        # Un fichier par jour, vers 10 h, et pas tous les jours : quatre relevés quotidiens
        # suffisent à le prendre dès sa parution, et « périmé » tolère un week-end sans fichier.
        Source("ANTENNES_MOBILES", "Antennes mobiles en panne ou en maintenance", antennes_mobiles.relever,
               datetime.timedelta(hours=6), datetime.timedelta(hours=96), "Arcep - déclarations des opérateurs"),
        # Une demande par ville de la liste fixe (112), une par seconde : deux minutes, une fois
        # par heure. Le service donne des valeurs horaires.
        Source("QUALITE_AIR", "Qualité de l'air estimée (grandes villes)", qualite_air.relever,
               datetime.timedelta(minutes=55), datetime.timedelta(hours=4), qualite_air.ATTRIBUTION),
        # Les arrêtés de restriction changent au rythme des préfectures : quatre relevés par
        # jour suffisent, et les données du jour ne paraissent que dans la matinée.
        Source("RESTRICTIONS_EAU", "Restrictions d'usage de l'eau", restrictions_eau.relever,
               datetime.timedelta(hours=6), datetime.timedelta(hours=48),
               "VigiEau - ministère de la Transition écologique"),
        # Six passages de satellite par jour, publiés trois heures après : toutes les demi-heures
        # suffit à ne manquer aucun passage.
        Source("FOYERS_ACTIFS", "Foyers d'incendie détectés par satellite", foyers_actifs.relever,
               datetime.timedelta(minutes=29), datetime.timedelta(hours=12), "NASA FIRMS"),
        Source("FEUX_SATELLITE", "Surfaces brûlées repérées par satellite", feux_satellite.relever,
               datetime.timedelta(hours=3), datetime.timedelta(hours=24),
               "© Union européenne, Copernicus EFFIS"),
        # Publiée une fois par jour à 17 h, de juin à septembre. Hors saison le relevé réussit
        # « à vide » : la source n'est donc jamais signalée périmée l'hiver.
        Source("METEO_FORETS", "Météo des forêts (danger de feu)", meteo_forets.relever,
               datetime.timedelta(hours=3), datetime.timedelta(hours=30), "Météo-France"),
        # Un bulletin par jour et par massif, publié vers 16 h : quatre relevés par jour.
        Source("AVALANCHE", "Risque d'avalanche par massif", avalanche.relever,
               datetime.timedelta(hours=6), datetime.timedelta(hours=36), "Météo-France"),
        # Le service ne reçoit les mesures que par paquets, avec du retard : un relevé toutes les
        # vingt minutes n'en perd aucune, et ménage un service qui n'est pas une API publiée.
        # Cartographie MeshCore publique des instances CoreScope (meshstats), 23/11/2026 : un
        # seul import manuel jusque-là. Les instances recalculent leurs scores à l'heure.
        Source("CARTOGRAPHIE_MESHCORE", "Cartographie MeshCore publique (CoreScope)", cartographie_meshcore.relever,
               datetime.timedelta(minutes=59), datetime.timedelta(hours=6), "CoreScope (instances meshstats)"),
        Source("RADIOACTIVITE", "Radioactivité ambiante (balises Téléray)", radioactivite.relever,
               datetime.timedelta(minutes=19), datetime.timedelta(hours=3),
               "ASNR - réseau Téléray"),
        # Affichage des trente derniers jours. L'ALERTE sismique, elle, a sa propre commande
        # toutes les deux minutes (verifier_alertes_sismiques) : rien à accélérer ici.
        Source("SEISMES", "Séismes des trente derniers jours", seismes.relever,
               datetime.timedelta(minutes=29), datetime.timedelta(hours=6),
               "BCSF-Rénass (EOST) et observatoires de l'IPGP"),
        Source("TRAFIC_ROUTIER", "Événements routiers", trafic_routier.relever,
               datetime.timedelta(minutes=9), datetime.timedelta(hours=1),
               "Bison Futé - ministère chargé des transports"),
        # Routes départementales coupées (01/01/2027) : la liste tenue par le Département.
        Source("ROUTES_GIRONDE", "Routes départementales de la Gironde", routes_departementales.relever_gironde,
               datetime.timedelta(minutes=9), datetime.timedelta(hours=1), "Département de la Gironde"),
        # Les stations se déclarent au fil de la journée : une demi-heure suffit à voir une
        # pénurie s'installer, et 6 Mo toutes les dix minutes seraient du gaspillage.
        # Un fichier de 80 Mo, qui change au rythme des arrêtés municipaux : une fois par jour.
        Source("ARRETES_CIRCULATION", "Arrêtés de circulation des collectivités",
               arretes_circulation.relever, datetime.timedelta(hours=23),
               datetime.timedelta(hours=72), "DiaLog - ministère chargé des transports"),
        # Données hebdomadaires, publiées avec une dizaine de jours de recul : un relevé par jour
        # suffit, et « périmé » ne veut dire ici que « le relevé ne tourne plus ».
        Source("SANTE_URGENCES", "Recours aux urgences par pathologie", sante_urgences.relever,
               datetime.timedelta(hours=23), datetime.timedelta(hours=72),
               "Santé publique France (réseaux OSCOUR et SOS Médecins)"),
        # 80 Mo à lire en flot, pour une base qui bouge peu : une fois par jour.
        # Points d'eau incendie d'OpenStreetMap (24/11/2026) : un département par passage, la
        # France en neuf jours environ (core/points_eau_osm.py).
        Source("PEI_OSM", "Points d'eau incendie (OpenStreetMap, par département)", points_eau_osm.relever,
               datetime.timedelta(minutes=115), datetime.timedelta(days=10), points_eau_osm.ATTRIBUTION),
        Source("DEFIBRILLATEURS", "Défibrillateurs (base nationale Géo'DAE)", defibrillateurs.relever,
               datetime.timedelta(hours=23), datetime.timedelta(hours=96),
               "Géo'DAE - ministère de la Santé"),
        Source("CARBURANTS", "Stations de carburant", carburants.relever,
               datetime.timedelta(minutes=29), datetime.timedelta(hours=3),
               "Prix des carburants - ministère de l'Économie"),
        # Vitesses et débits republiés toutes les six minutes, états du trafic chaque minute :
        # une trentaine de petits fichiers à chaque passage.
        Source("CIRCULATION", "Circulation sur le réseau routier national", circulation.relever,
               datetime.timedelta(minutes=9), datetime.timedelta(minutes=45),
               "Bison Futé - directions interdépartementales des routes"),
        # Référentiel d'adresses (20/11/2026) : un fichier par département concerné, une fois par
        # semaine (la BAN publie chaque nuit, une adresse change rarement). Parmi les sources
        # lentes : quelques dizaines de Mo à lire par département.
        Source("ADRESSES_BAN", "Adresses des communes (Base Adresse Nationale)", referentiel_adresses.relever,
               datetime.timedelta(days=7), datetime.timedelta(days=10), "Base Adresse Nationale"),
        # Potentiel d'orage de feu (20/11/2026), nos estimations : profil vertical d'ARPEGE,
        # trois heures par jour, aujourd'hui et demain. 54 grilles de 70 Ko par heure calculée,
        # une heure par relevé, appels espacés de 3 s (clé partagée) ; rien entre deux calculs du modèle. Parmi les
        # sources lentes, avant les deux plus lourdes.
        # Météo de l'espace pour les ondes courtes (28/11/2026) : cinq petits fichiers JSON de
        # la NOAA ; le Kp change toutes les trois heures, les échelles une fois par jour.
        Source("PROPAGATION_HF", "Propagation en ondes courtes (météo de l'espace)", propagation.relever,
               datetime.timedelta(minutes=29), datetime.timedelta(hours=6), propagation.ATTRIBUTION),
        Source("POTENTIEL_ORAGE_FEU", "Potentiel d'orage de feu (nos estimations)", orages_de_feu.relever,
               datetime.timedelta(minutes=19), datetime.timedelta(hours=12), "Météo-France (ARPEGE), nos estimations"),
        # Cumuls de pluie attendus (01/01/2027) : cinq grilles par heure, 8 Mo ; rien entre deux heures
        # ni deux calculs, hormis « le suivant est-il paru ? ».
        Source("CUMULS_PLUIE", "Cumuls de pluie attendus (6 à 48 h)", cumuls_pluie.relever,
               datetime.timedelta(minutes=14), datetime.timedelta(hours=3), "Météo-France (AROME, ARPEGE)"),
        # Neige, verglas, grêle prévus : même service et même poids que les rafales (treize
        # grilles de 13 Mo par heure). Les deux sources lentes ferment la marche.
        Source("PRECIPITATIONS_HIVER", "Neige, verglas et grêle prévus (prévision immédiate)",
               precipitations_hiver.relever, datetime.timedelta(minutes=9), datetime.timedelta(hours=1),
               "Météo-France"),
        # Rafales prévues : même calcul horaire que la pluie, treize grilles à chaque parution.
        # EN DERNIER, et c'est voulu : chaque grille pèse 13 Mo et met une quinzaine de secondes
        # à venir, soit trois à quatre minutes une fois par heure (mesuré le 15/11/2026). Les
        # sources sont relevées l'une après l'autre : placée ici, celle-ci ne fait attendre ni
        # la vigilance ni aucune autre.
        Source("RAFALES_PREVISION", "Rafales prévues (prévision immédiate)", rafales.relever,
               datetime.timedelta(minutes=9), datetime.timedelta(hours=1), "Météo-France"),
    )
}

#: Sources relevées par un service à part et non par `relever_sources_ouvertes` : deux
#: relevés concurrents de la même source doubleraient les appels et se disputeraient la base.
SOURCES_EN_CONTINU = {"ORAGES_RADAR", "ORAGES_RADAR_REUNION", "ORAGES_RADAR_ANTILLES", "ORAGES_RADAR_CALEDONIE", "FOUDRE_MTG", "FOUDRE_BLITZORTUNG", "DOPPLER_RADAR", "FEUX_MTG"}


def etat(code):
    from .models import ReleveSourceOuverte

    return ReleveSourceOuverte.objects.filter(pk=code).first()


def est_perime(code, maintenant=None):
    """Vrai si la copie de cette source est trop ancienne (ou n'existe pas)."""
    trace = etat(code)
    if trace is None or trace.dernier_succes is None:
        return True
    return (maintenant or timezone.now()) - trace.dernier_succes > SOURCES[code].perime_apres


def resume(code, maintenant=None):
    """Ce qu'un écran doit savoir de la fraîcheur d'une source."""
    source, trace = SOURCES[code], etat(code)
    return {
        "source": source.attribution,
        "releve_le": trace.dernier_succes if trace else None,
        "perime": est_perime(code, maintenant),
    }


def relever_source(code, forcer=False, maintenant=None):
    """Relève une source si son intervalle est écoulé. Rend « ignoré », « réussi » ou « échec ».

    Jamais d'exception vers l'appelant : une source en panne ne doit pas empêcher le relevé des
    autres, ni faire échouer la tâche planifiée."""
    from .models import ReleveSourceOuverte

    source = SOURCES[code]
    maintenant = maintenant or timezone.now()
    # Une instance hors métropole (Nouvelle-Calédonie, 19/12/2026) ne relève pas les sources
    # qui ne couvrent pas son territoire.
    from .territoires import territoire_instance
    couvertes = territoire_instance().sources
    if couvertes is not None and code not in couvertes:
        return "ignoré"
    trace, _ = ReleveSourceOuverte.objects.get_or_create(pk=code)
    if not forcer and trace.dernier_succes and maintenant - trace.dernier_succes < source.intervalle:
        return "ignoré"

    trace.dernier_essai = maintenant
    try:
        lignes = source.relever()
    except (meteo_france.CleAbsente, foudre.IdentifiantsAbsents, feux_mtg.IdentifiantsAbsents):
        trace.erreur = "aucune clé sur cette machine"
        trace.save(update_fields=["dernier_essai", "erreur"])
        return "échec"
    except Exception as exc:
        # Tout attraper est voulu ici : réseau, format inattendu, base -- quelle que soit la
        # cause, la trace doit l'enregistrer et les autres sources doivent être relevées.
        logger.warning("Relevé %s impossible : %s", code, exc)
        trace.erreur = f"{type(exc).__name__} : {exc}"[:500]
        trace.save(update_fields=["dernier_essai", "erreur"])
        return "échec"

    trace.dernier_succes = timezone.now()
    trace.lignes = lignes
    trace.erreur = ""
    trace.save()
    return "réussi"
