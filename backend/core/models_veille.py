# Veille : séismes, météo, feux, crues, qualité de l'air, routes.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils import timezone
from django.db import models
from .models_base import EnvironmentScopedModel


class ConfigurationAlerteSismique(EnvironmentScopedModel):
    """Diffusion automatique des séismes proches sur les canaux mesh de l'institution (commande
    verifier_alertes_sismiques, lancée par cron). Source : API FDSN BCSF-Rénass. Centre =
    centroïde de Institution.commune_code. magnitude_min de 3.5 (séisme ressenti) par choix du
    porteur ; monter vers 4 pour ne garder que les risques de dégâts."""

    institution = models.OneToOneField(
        "Institution", on_delete=models.CASCADE, related_name="configuration_alerte_sismique",
    )
    actif = models.BooleanField(default=False)
    rayon_km = models.PositiveIntegerField(default=100)
    magnitude_min = models.FloatField(default=3.5)
    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Alerte sismique {self.institution.nom} ({'active' if self.actif else 'inactive'})"


class SeismeDiffuse(EnvironmentScopedModel):
    """Séisme déjà diffusé (anti-doublon entre deux cycles). institution vide = diffusion
    communautaire Fr_EMCOM."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, null=True, blank=True, related_name="seismes_diffuses",
    )

    # Identifiant de l'événement dans le catalogue, unique par institution.
    event_id = models.CharField(max_length=64)

    magnitude = models.FloatField()
    lieu = models.CharField(max_length=255)
    latitude = models.FloatField()
    longitude = models.FloatField()
    date_evenement = models.DateTimeField()
    date_diffusion = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["institution", "event_id"], name="uq_seisme_diffuse_institution_event"),
            # PostgreSQL tient deux NULL pour distincts : la diffusion nationale (sans institution)
            # n'était protégée par rien, deux cycles qui se chevauchent émettaient deux fois (23/12/2026).
            models.UniqueConstraint(fields=["event_id"], condition=models.Q(institution__isnull=True),
                                    name="uq_seisme_diffuse_national_event"),
        ]

    def __str__(self):
        return f"M{self.magnitude} {self.lieu} -> {self.institution.nom if self.institution_id else 'Fr_EMCOM'}"


class ReleveSourceOuverte(models.Model):
    """État du dernier relevé de chaque source ouverte copiée en base (vigilance, routes,
    carburants) -- voir core/sources_ouvertes.py. Sert à deux choses : savoir si un relevé est
    dû, et dire à la supervision qu'une source ne se rafraîchit plus. Une copie périmée
    affichée comme fraîche serait pire que pas de copie."""

    source = models.CharField(max_length=30, primary_key=True)
    dernier_essai = models.DateTimeField(null=True, blank=True)
    dernier_succes = models.DateTimeField(null=True, blank=True)
    # Nombre de lignes écrites au dernier relevé réussi.
    lignes = models.PositiveIntegerField(default=0)
    # Motif du dernier échec, vide après un succès. Jamais de secret ici : le texte d'une
    # exception réseau ne porte que l'adresse appelée.
    erreur = models.TextField(blank=True, default="")

    def __str__(self):
        return f"{self.source} : {self.dernier_succes or 'jamais relevé'}"


class EvenementRoutier(models.Model):
    """Événement en cours sur le réseau routier national (Bison Futé, flux DATEX II des
    directions interdépartementales des routes) -- voir core/trafic_routier.py.

    Donnée publique partagée PROD/DEMO. Une ligne par SITUATION : une situation regroupe ce que
    l'exploitant publie d'un même chantier ou d'un même accident (travaux + voie neutralisée +
    limitation + déviation), et c'est elle qu'un agent lit, pas ses quatre fragments. La table
    est un instantané : ce qui disparaît du flux est supprimé au relevé suivant."""

    class Categorie(models.TextChoices):
        FERMETURE = "FERMETURE", "Route fermée"
        ACCIDENT = "ACCIDENT", "Accident"
        OBSTACLE = "OBSTACLE", "Obstacle ou dégât"
        CONDITIONS = "CONDITIONS", "Conditions de circulation"
        DEVIATION = "DEVIATION", "Déviation"
        TRAVAUX = "TRAVAUX", "Travaux"
        RESTRICTION = "RESTRICTION", "Restriction"
        AUTRE = "AUTRE", "Autre"

    reference = models.CharField(max_length=80, primary_key=True)
    categorie = models.CharField(max_length=12, choices=Categorie.choices, db_index=True)
    # Ce que la situation comporte, en clair : ["Travaux", "Voie neutralisée", "Vitesse limitée"].
    natures = models.JSONField(default=list, blank=True)
    # low / medium / high / highest, tel que publié.
    gravite = models.CharField(max_length=10, blank=True, default="")
    route = models.CharField(max_length=20, blank=True, default="")
    commune_nom = models.CharField(max_length=120, blank=True, default="")
    description = models.TextField(blank=True, default="")
    localisation = models.TextField(blank=True, default="")
    gestionnaire = models.CharField(max_length=160, blank=True, default="")
    # Lu dans le point de repère routier (« 42PR12D ») : absent pour une ligne sur douze.
    departement_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    location = gis_models.PointField(srid=4326)
    # Autre extrémité quand l'événement porte sur un tronçon.
    location_fin = gis_models.PointField(srid=4326, null=True, blank=True)
    debut = models.DateTimeField(null=True, blank=True)
    fin = models.DateTimeField(null=True, blank=True)
    mis_a_jour_le = models.DateTimeField(null=True, blank=True)
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"{self.get_categorie_display()} {self.route} {self.commune_nom}".strip()


class StationCarburant(models.Model):
    """Station-service et ce qu'elle peut encore délivrer (flux instantané des prix des
    carburants, ministère de l'Économie) -- voir core/carburants.py.

    Donnée publique partagée PROD/DEMO. Ce qui sert en crise n'est pas le prix mais la RUPTURE :
    savoir où un véhicule d'intervention peut encore faire le plein, et voir une pénurie se
    dessiner sur un territoire."""

    reference = models.CharField(max_length=20, primary_key=True)
    adresse = models.CharField(max_length=255, blank=True, default="")
    ville = models.CharField(max_length=120, blank=True, default="")
    code_postal = models.CharField(max_length=10, blank=True, default="")
    departement_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    location = gis_models.PointField(srid=4326)
    carburants_disponibles = models.JSONField(default=list, blank=True)
    # Rupture temporaire : la station vend ce carburant d'ordinaire et n'en a plus.
    ruptures_temporaires = models.JSONField(default=list, blank=True)
    # Rupture définitive : la station ne le vend plus, ce n'est pas un signal de pénurie.
    ruptures_definitives = models.JSONField(default=list, blank=True)
    # {"Gazole": {"prix": 1.699, "maj": "2026-11-15T06:00:00+00:00"}}
    prix = models.JSONField(default=dict, blank=True)
    automate_24_24 = models.BooleanField(default=False)
    # Dernière mise à jour d'un prix par la station : une station muette depuis des mois a
    # probablement fermé, l'écran le dit.
    mis_a_jour_le = models.DateTimeField(null=True, blank=True)
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Station {self.reference} {self.ville}"


class ObservationMeteo(models.Model):
    """Dernière mesure connue d'une station Météo-France (environ 2 000, métropole et
    outre-mer) -- voir core/observations_meteo.py.

    Donnée publique partagée PROD/DEMO. Une ligne par station, réécrite à chaque relevé : un
    état courant, pas une série. Seule exception, `cumuls` garde les pluies horaires des
    dernières 24 heures, parce que le cumul sur la journée -- l'indicateur qui compte pour une
    inondation -- n'est pas publié et doit être additionné ici."""

    station = models.CharField(max_length=8, primary_key=True)
    nom = models.CharField(max_length=80, blank=True, default="")
    altitude_m = models.IntegerField(null=True, blank=True)
    departement_code = models.CharField(max_length=3, null=True, blank=True, db_index=True)
    location = gis_models.PointField(srid=4326)
    # Mesures du paquet 6 minutes. Toutes les stations ne mesurent pas tout : le vent n'est
    # relevé que par quatre stations sur dix.
    mesure_le = models.DateTimeField(null=True, blank=True)
    temperature_c = models.FloatField(null=True, blank=True)
    humidite_pct = models.FloatField(null=True, blank=True)
    vent_kmh = models.FloatField(null=True, blank=True)
    vent_direction = models.FloatField(null=True, blank=True)
    rafale_kmh = models.FloatField(null=True, blank=True)
    pluie_6min_mm = models.FloatField(null=True, blank=True)
    neige_cm = models.FloatField(null=True, blank=True)
    # Mesures du paquet horaire.
    heure_le = models.DateTimeField(null=True, blank=True)
    pluie_1h_mm = models.FloatField(null=True, blank=True)
    rafale_1h_kmh = models.FloatField(null=True, blank=True)
    # [{"h": instant, "rr": mm}] sur 24 heures glissantes, et ce qu'on en tire. `heures_cumulees`
    # dit sur combien d'heures porte le cumul : il est partiel tant que 24 relevés horaires ne
    # se sont pas succédé.
    cumuls = models.JSONField(default=list, blank=True)
    pluie_24h_mm = models.FloatField(null=True, blank=True)
    heures_cumulees = models.PositiveSmallIntegerField(default=0)
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Station {self.station} {self.nom}".strip()


class FoyerActif(models.Model):
    """Pixel chaud détecté par satellite ces deux derniers jours (NASA FIRMS) -- voir
    core/foyers_actifs.py. Un pixel chaud n'est pas forcément un feu : `source_fixe` marque ceux
    qui reviennent au même endroit quatre jours sur sept (usines, torchères)."""

    reference = models.CharField(max_length=60, primary_key=True)
    date = models.DateTimeField(db_index=True)
    location = gis_models.PointField(srid=4326)
    satellite = models.CharField(max_length=8, blank=True, default="")
    confiance = models.CharField(max_length=10, default="nominale")
    # Puissance radiative du foyer, en mégawatts.
    puissance_mw = models.FloatField(null=True, blank=True)
    de_jour = models.BooleanField(default=True)
    source_fixe = models.BooleanField(default=False, db_index=True)
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Foyer {self.reference}"


class ConfigurationAlerteFeu(EnvironmentScopedModel):
    """Annonce des foyers détectés par satellite près de la commune de l'institution, sur ses
    canaux radio et par message à ses rattachés (commande relever_sources_ouvertes). Inactive
    tant que l'institution ne l'a pas demandée : le signal a des faux positifs (écobuages,
    brûlages) et doit être voulu."""

    institution = models.OneToOneField(
        "Institution", on_delete=models.CASCADE, related_name="configuration_alerte_feu",
    )
    actif = models.BooleanField(default=False)
    rayon_km = models.PositiveIntegerField(
        default=15, validators=[MinValueValidator(2), MaxValueValidator(60)])
    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Alerte feu {self.institution.nom} ({'active' if self.actif else 'inactive'})"


class FoyerSignale(EnvironmentScopedModel):
    """Maille de 5 km déjà annoncée à une institution (anti-doublon). Effacée au bout de trois
    jours : un feu qui dure n'est annoncé qu'une fois, un nouveau feu au même endroit l'est."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="foyers_signales",
    )
    maille = models.CharField(max_length=24)
    date_signalement = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["institution", "maille"], name="uq_foyer_signale_institution_maille"),
        ]

    def __str__(self):
        return f"Foyer {self.maille} -> {self.institution.nom}"


class MesureRadioactivite(models.Model):
    """Dernière mesure d'une balise du réseau Téléray (ASNR) : débit de dose gamma ambiant et
    bruit de fond habituel de la balise, en nanosieverts par heure -- voir
    core/radioactivite.py. Donnée publique partagée PROD/DEMO."""

    station = models.PositiveIntegerField(primary_key=True)
    nom = models.CharField(max_length=120, blank=True, default="")
    location = gis_models.PointField(srid=4326)
    # Balise posée autour d'une installation nucléaire (les deux tiers du réseau).
    proche_installation = models.BooleanField(default=False)
    debit_nsv_h = models.FloatField()
    bruit_de_fond_nsv_h = models.FloatField(null=True, blank=True)
    # Validation de la mesure par l'ASNR ; une mesure « non valide » est gardée et signalée.
    valide = models.BooleanField(default=True)
    # Dernières mesures valides, [[instant ISO, nSv/h]…] de la plus ancienne à la plus récente.
    recentes = models.JSONField(default=list, blank=True)
    mesure_le = models.DateTimeField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Balise {self.nom} : {self.debit_nsv_h} nSv/h"


class Seisme(models.Model):
    """Événement sismique des trente derniers jours en France, hexagone et outre-mer (catalogue
    du BCSF-Rénass) -- voir core/seismes.py. `nature` distingue les séismes des tirs de
    carrière, explosions et glissements de terrain que le réseau enregistre aussi."""

    reference = models.CharField(max_length=40, primary_key=True)
    date = models.DateTimeField(db_index=True)
    location = gis_models.PointField(srid=4326)
    magnitude = models.FloatField()
    profondeur_km = models.FloatField(null=True, blank=True)
    lieu = models.CharField(max_length=160, blank=True, default="")
    zone = models.CharField(max_length=60, blank=True, default="")
    nature = models.CharField(max_length=40, default="earthquake")
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"M{self.magnitude} {self.lieu}"


class Defibrillateur(models.Model):
    """Défibrillateur déclaré en service dans la base nationale Géo'DAE -- voir
    core/defibrillateurs.py. La carte de tous les appareils du pays, tels que leurs exploitants
    les déclarent ; à ne pas confondre avec les fiches de Sites sensibles, qu'une collectivité
    a vérifiées une à une."""

    reference = models.CharField(max_length=20, primary_key=True)
    nom = models.CharField(max_length=255, blank=True, default="")
    adresse = models.CharField(max_length=255, blank=True, default="")
    commune_code = models.CharField(max_length=10, blank=True, default="", db_index=True)
    # « Intérieur » ou « Extérieur », et si l'accès est libre.
    acces = models.CharField(max_length=40, blank=True, default="")
    acces_libre = models.BooleanField(default=False)
    emplacement = models.CharField(max_length=255, blank=True, default="")
    disponibilite = models.CharField(max_length=120, blank=True, default="")
    location = gis_models.PointField(srid=4326)
    releve_le = models.DateTimeField(db_index=True)

    def __str__(self):
        return f"Défibrillateur {self.reference} {self.adresse}"


class IndicateurSante(models.Model):
    """Part des passages aux urgences attribués à une pathologie dans un département, pour la
    dernière semaine publiée par Santé publique France -- voir core/sante_urgences.py. Un taux
    pour 100 000 passages aux urgences : une tendance, pas un nombre de malades."""

    pathologie = models.CharField(max_length=16)
    departement_code = models.CharField(max_length=3, db_index=True)
    semaine = models.CharField(max_length=10, blank=True, default="")
    debut_semaine = models.DateField()
    taux_urgences = models.FloatField(null=True, blank=True)
    taux_urgences_precedent = models.FloatField(null=True, blank=True)
    taux_sos = models.FloatField(null=True, blank=True)
    releve_le = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["pathologie", "departement_code"],
                                    name="uq_indicateur_sante_pathologie_departement"),
        ]

    def __str__(self):
        return f"{self.pathologie} {self.departement_code} {self.semaine}"


class ArreteCirculation(models.Model):
    """Arrêté de circulation d'une collectivité publié dans DiaLog, quand il change un
    itinéraire : circulation interdite, interdite aux poids lourds, ou alternée -- voir
    core/arretes_circulation.py. Donnée publique partagée PROD/DEMO ; instantané quotidien."""

    class Categorie(models.TextChoices):
        FERMETURE = "FERMETURE", "Circulation interdite"
        POIDS_LOURDS = "POIDS_LOURDS", "Interdite aux poids lourds"
        ALTERNAT = "ALTERNAT", "Circulation alternée"

    reference = models.CharField(max_length=80, primary_key=True)
    categorie = models.CharField(max_length=12, choices=Categorie.choices, db_index=True)
    description = models.CharField(max_length=500, blank=True, default="")
    autorite = models.CharField(max_length=200, blank=True, default="")
    voies = models.CharField(max_length=300, blank=True, default="")
    # Tonnage à partir duquel l'interdiction s'applique (poids lourds).
    tonnage_max = models.FloatField(null=True, blank=True)
    debut = models.DateTimeField(null=True, blank=True)
    # Vide = arrêté permanent.
    fin = models.DateTimeField(null=True, blank=True)
    url = models.CharField(max_length=300, blank=True, default="")
    geometrie = gis_models.GeometryCollectionField(srid=4326)
    location = gis_models.PointField(srid=4326)
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"{self.get_categorie_display()} {self.voies}".strip()


class StationCirculation(models.Model):
    """Station de comptage du réseau routier national (un tronçon, un sens de circulation) et
    sa dernière mesure : vitesse, débit, état du trafic -- voir core/circulation.py.

    `vitesse_habituelle_kmh` n'est pas une donnée de la source : c'est ce serveur qui l'apprend,
    mesure après mesure, pour reconnaître un ralentissement là où l'exploitant ne publie pas
    d'état. Donnée publique partagée PROD/DEMO."""

    code = models.CharField(max_length=40, primary_key=True)
    gestionnaire = models.CharField(max_length=20, blank=True, default="")
    axe = models.CharField(max_length=20, blank=True, default="", db_index=True)
    sens = models.CharField(max_length=20, blank=True, default="")
    longueur_m = models.PositiveIntegerField(default=0)
    # Code de l'agglomération dont l'exploitant publie un état du trafic (« ST42 »), ou vide.
    agglomeration = models.CharField(max_length=20, blank=True, default="")
    # Trait droit du début à la fin du tronçon ; vide quand le référentiel n'a pas de coordonnées.
    trace = gis_models.LineStringField(srid=4326, null=True, blank=True)
    location = gis_models.PointField(srid=4326, null=True, blank=True)
    # +1 : chaussée à droite du trait, -1 : à gauche, 0 : inconnu (voir cote_de_la_chaussee).
    cote = models.SmallIntegerField(default=0)
    referentiel_le = models.DateTimeField()

    vitesse_kmh = models.FloatField(null=True, blank=True)
    debit_veh_h = models.PositiveIntegerField(null=True, blank=True)
    mesure_le = models.DateTimeField(null=True, blank=True)
    # État publié par l'exploitant (FLUIDE, DENSE, SATURE, BLOQUE), vide s'il n'en publie pas.
    etat = models.CharField(max_length=10, blank=True, default="")
    etat_le = models.DateTimeField(null=True, blank=True)
    vitesse_habituelle_kmh = models.FloatField(null=True, blank=True)
    mesures_comptees = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.axe} {self.sens} ({self.code})".strip()


class PointQualiteAir(models.Model):
    """Qualité de l'air ESTIMÉE par modèle (OpenWeather) en l'un des points fixes de la liste de
    core/qualite_air.py : l'indice courant (1 bon à 5 très mauvais -- ce n'est pas l'indice ATMO),
    les polluants, et la prévision des deux jours à venir. État courant seulement, réécrit à
    chaque relevé : rien n'est archivé. Donnée sous licence CC BY-SA 4.0, mention obligatoire."""

    code = models.CharField(max_length=10, primary_key=True)        # code INSEE de la commune
    nom = models.CharField(max_length=120)
    departement = models.CharField(max_length=3, db_index=True)
    location = gis_models.PointField(srid=4326)
    indice = models.PositiveSmallIntegerField()
    # Concentrations en microgrammes par mètre cube : {"pm2_5": 4.1, "pm10": 6.0, "no2": …}.
    composants = models.JSONField(default=dict, blank=True)
    mesure_le = models.DateTimeField()
    # [[instant ISO, indice]…], heure par heure.
    prevision = models.JSONField(default=list, blank=True)
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Air à {self.nom} : {self.indice}"


class AntenneIndisponible(models.Model):
    """Antenne de téléphonie mobile déclarée en panne ou en maintenance par son opérateur
    (fichier quotidien de l'Arcep) -- voir core/antennes_mobiles.py.

    `premiere_vue_le` n'est pas une donnée de la source : c'est le jour où ce serveur a vu le
    site en panne pour la première fois, qui sert d'âge à la panne quand l'opérateur ne déclare
    pas de date de début. Donnée publique partagée PROD/DEMO."""

    # « opérateur|numéro de station ANFR » : deux opérateurs peuvent partager un pylône.
    cle = models.CharField(max_length=80, primary_key=True)
    operateur = models.CharField(max_length=40, db_index=True)
    station = models.CharField(max_length=20, blank=True, default="")
    commune = models.CharField(max_length=120, blank=True, default="")
    code_insee = models.CharField(max_length=5, blank=True, default="")
    location = gis_models.PointField(srid=4326)
    # Vrai : hors service. Faux : en service. Vide : l'opérateur ne le dit pas.
    voix_hs = models.BooleanField(null=True, blank=True)
    donnees_hs = models.BooleanField(null=True, blank=True)
    # {"voix2g": "OK", "data4g": "HS", …} : le détail par technologie, quand il est donné.
    technologies = models.JSONField(default=dict, blank=True)
    motif = models.CharField(max_length=12, blank=True, default="")
    debut = models.DateTimeField(null=True, blank=True)
    premiere_vue_le = models.DateTimeField()
    jour_du_fichier = models.DateField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"{self.operateur} {self.commune}".strip()


class Maregraphe(models.Model):
    """Marégraphe du réseau REFMAR (Shom et partenaires) : dernier niveau mesuré, et ce que ce
    serveur en déduit -- marée attendue, surcote estimée, prochaine pleine mer. Voir
    core/niveaux_mer.py.

    `ajustement` n'est pas une donnée de la source : ce sont les amplitudes des ondes de marée
    que ce serveur a ajustées sur six mois de mesures de la station, avec l'incertitude mesurée
    de cet ajustement. Vide tant que l'historique ne suffit pas. Donnée publique partagée
    PROD/DEMO."""

    code = models.CharField(max_length=20, primary_key=True)
    nom = models.CharField(max_length=120, blank=True, default="")
    reseau = models.CharField(max_length=20, blank=True, default="")
    location = gis_models.PointField(srid=4326)
    referentiel_le = models.DateTimeField()

    niveau_m = models.FloatField(null=True, blank=True)
    niveau_le = models.DateTimeField(null=True, blank=True)
    maree_attendue_m = models.FloatField(null=True, blank=True)
    surcote_cm = models.IntegerField(null=True, blank=True)
    pleine_mer_le = models.DateTimeField(null=True, blank=True)
    pleine_mer_niveau_m = models.FloatField(null=True, blank=True)

    ajustement = models.JSONField(default=dict, blank=True)
    ajuste_le = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.nom or self.code


class StationHydrometrique(models.Model):
    """Station de mesure en rivière (Hub'Eau) et ses dernières mesures : hauteur à l'échelle,
    débit, variation sur une et trois heures -- voir core/hauteurs_eau.py.

    `historique` garde six heures de hauteurs ([[instant ISO, millimètres]…]) : c'est lui qui
    donne la tendance, sans rien redemander à la source. Donnée publique partagée PROD/DEMO."""

    code = models.CharField(max_length=20, primary_key=True)
    nom = models.CharField(max_length=200, blank=True, default="")
    cours_eau = models.CharField(max_length=120, blank=True, default="")
    departement = models.CharField(max_length=3, blank=True, default="", db_index=True)
    location = gis_models.PointField(srid=4326)
    referentiel_le = models.DateTimeField()

    hauteur_m = models.FloatField(null=True, blank=True)
    hauteur_le = models.DateTimeField(null=True, blank=True)
    debit_m3s = models.FloatField(null=True, blank=True)
    debit_le = models.DateTimeField(null=True, blank=True)
    variation_1h_cm = models.FloatField(null=True, blank=True)
    variation_3h_cm = models.FloatField(null=True, blank=True)
    historique = models.JSONField(default=list, blank=True)

    def __str__(self):
        return self.nom or self.code


class OuvrageNappe(models.Model):
    """Ouvrage de mesure d'une nappe souterraine (Hub'Eau, réseau ADES) : profondeur de l'eau,
    montée sur 24 heures et 7 jours -- voir core/nappes.py. Donnée publique partagée PROD/DEMO."""

    code = models.CharField(max_length=30, primary_key=True)
    nom = models.CharField(max_length=200, blank=True, default="")
    commune = models.CharField(max_length=120, blank=True, default="")
    departement = models.CharField(max_length=3, blank=True, default="", db_index=True)
    location = gis_models.PointField(srid=4326)
    profondeur_ouvrage_m = models.FloatField(null=True, blank=True)
    profondeur_m = models.FloatField()
    niveau_ngf_m = models.FloatField(null=True, blank=True)
    mesure_le = models.DateTimeField()
    montee_24h_cm = models.FloatField(null=True, blank=True)
    montee_7j_cm = models.FloatField(null=True, blank=True)
    historique = models.JSONField(default=list, blank=True)

    def __str__(self):
        return f"{self.commune or self.code} : {self.profondeur_m} m"


class RisqueAvalanche(models.Model):
    """Indice de risque d'avalanche d'un massif (bulletin de Météo-France), aujourd'hui et
    demain, sur l'échelle européenne de 1 (faible) à 5 (très fort) -- voir core/avalanche.py.
    Le contour du massif est gardé même sans bulletin (hors saison) : `risque` est alors vide."""

    massif_code = models.PositiveSmallIntegerField(primary_key=True)
    nom = models.CharField(max_length=120, blank=True, default="")
    chaine = models.CharField(max_length=60, blank=True, default="")
    departement_nom = models.CharField(max_length=160, blank=True, default="")
    geometrie = gis_models.MultiPolygonField(srid=4326)
    risque = models.PositiveSmallIntegerField(null=True, blank=True)
    risque_demain = models.PositiveSmallIntegerField(null=True, blank=True)
    commentaire = models.CharField(max_length=300, blank=True, default="")
    resume = models.TextField(blank=True, default="")
    publie_le = models.DateTimeField(null=True, blank=True)
    valide_jusqu_a = models.DateTimeField(null=True, blank=True)
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Avalanche {self.nom} : {self.risque}"


class TronconVigilanceCrues(models.Model):
    """Tronçon de cours d'eau surveillé par Vigicrues et son niveau de vigilance (1 vert,
    2 jaune, 3 orange, 4 rouge) -- voir core/vigilance_crues.py. Donnée publique partagée
    PROD/DEMO ; instantané réécrit à chaque relevé."""

    code = models.CharField(max_length=20, primary_key=True)
    nom = models.CharField(max_length=160, blank=True, default="")
    niveau = models.PositiveSmallIntegerField(default=1, db_index=True)
    geometrie = gis_models.MultiLineStringField(srid=4326)
    publie_le = models.DateTimeField(null=True, blank=True)
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"{self.nom} (vigilance {self.niveau})"


class RestrictionEau(models.Model):
    """Niveau de restriction d'usage de l'eau le plus élevé en vigueur dans un département,
    d'après VigiEau -- voir core/restrictions_eau.py. Vide = aucune restriction ; sinon
    « vigilance », « alerte », « alerte_renforcee » ou « crise ». Le niveau le plus élevé du
    département ne s'applique pas forcément à chaque commune : l'écran le dit."""

    departement_code = models.CharField(max_length=3, primary_key=True)
    niveau = models.CharField(max_length=20, blank=True, default="")
    niveau_superficielle = models.CharField(max_length=20, blank=True, default="")
    niveau_souterraine = models.CharField(max_length=20, blank=True, default="")
    niveau_potable = models.CharField(max_length=20, blank=True, default="")
    # Jour auquel VigiEau rapporte ces niveaux (le jour même, ou la veille le matin).
    date_donnees = models.DateField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Restrictions d'eau {self.departement_code} : {self.niveau or 'aucune'}"


class ZoneBrulee(models.Model):
    """Surface brûlée des trente derniers jours, repérée par satellite (EFFIS, Copernicus) --
    voir core/feux_satellite.py. Une mémoire de ce qui a brûlé, pas une alerte : seuls les feux
    d'une trentaine d'hectares ou plus y figurent, avec un jour de retard."""

    reference = models.CharField(max_length=40, primary_key=True)
    date_feu = models.DateTimeField(null=True, blank=True)
    commune_nom = models.CharField(max_length=160, blank=True, default="")
    departement_nom = models.CharField(max_length=120, blank=True, default="")
    surface_ha = models.FloatField(null=True, blank=True)
    geometrie = gis_models.MultiPolygonField(srid=4326)
    # Centre de la zone : pour la borner à une emprise sans manipuler le contour.
    location = gis_models.PointField(srid=4326)
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Feu {self.commune_nom} ({self.surface_ha} ha)"


class DangerFeuForet(models.Model):
    """Danger de feu de forêt d'un département pour demain et après-demain (« météo des
    forêts » de Météo-France, publiée de juin à septembre) -- voir core/meteo_forets.py.
    1 faible, 2 modéré, 3 élevé, 4 très élevé. Table vide hors saison."""

    departement_code = models.CharField(max_length=3, primary_key=True)
    niveau_demain = models.PositiveSmallIntegerField(null=True, blank=True)
    niveau_apres_demain = models.PositiveSmallIntegerField(null=True, blank=True)
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Danger feu {self.departement_code} : {self.niveau_demain}"


class ReleveMeteoForets(models.Model):
    """Ligne unique : l'état du dernier relevé de la météo des forêts, et la réponse BRUTE de
    Météo-France. Le connecteur a été écrit hors saison, sans avoir vu une vraie réponse :
    garder la première permet d'ajuster l'analyse sans attendre la publication suivante (voir
    l'avertissement en tête de core/meteo_forets.py)."""

    en_saison = models.BooleanField(default=False)
    # Faux quand une carte a été publiée mais que l'analyse n'y a rien reconnu.
    compris = models.BooleanField(default=True)
    type_contenu = models.CharField(max_length=120, blank=True, default="")
    brut = models.BinaryField(null=True, blank=True)
    releve_le = models.DateTimeField()

    def __str__(self):
        return "Météo des forêts : " + ("en saison" if self.en_saison else "hors saison")


class ImagePluie(models.Model):
    """Image nationale de la pluie prévue pour un quart d'heure donné (prévision immédiate de
    Météo-France), déjà mise en projection Mercator pour être posée sur la carte -- voir
    core/pluie.py. Une douzaine de lignes au plus : les échéances passées sont retirées.

    Donnée publique partagée PROD/DEMO. En base et non dans un cache, pour la même raison que
    `VignetteVigilanceMeteo` : la tâche planifiée et le serveur web lisent la même copie."""

    echeance = models.DateTimeField(primary_key=True)
    # Heure de référence du calcul qui a produit cette image.
    calcul = models.DateTimeField()
    image = models.BinaryField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Pluie prévue pour {timezone.localtime(self.echeance):%d/%m %H:%M}"


class ImageRafales(models.Model):
    """Image nationale des rafales de vent prévues pour un quart d'heure donné (prévision
    immédiate de Météo-France), peinte par ce serveur en paliers de km/h et déjà en projection
    Mercator -- voir core/rafales.py. Même forme et même durée de vie que `ImagePluie`.

    Donnée publique partagée PROD/DEMO."""

    echeance = models.DateTimeField(primary_key=True)
    # Heure de référence du calcul qui a produit cette image.
    calcul = models.DateTimeField()
    image = models.BinaryField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Rafales prévues pour {timezone.localtime(self.echeance):%d/%m %H:%M}"


class CelluleOrage(models.Model):
    """Une cellule de pluie intense de la dernière image radar analysée (core/orages.py) :
    SELON LES RELEVÉS pour son contour et son intensité, SELON NOS ESTIMATIONS (qui ne sont pas
    des prévisions) pour son déplacement et les communes qu'elle atteindrait. Remplacées à
    chaque image. Donnée publique partagée PROD/DEMO."""

    identifiant = models.CharField(max_length=12, help_text="Stable d'une image à l'autre tant que la cellule est suivie.")
    # Mosaïque radar d'où vient la cellule (core/orages.ZONES) : métropole, La Réunion…
    zone = models.CharField(max_length=12, default="METROPOLE", db_index=True)
    heure_image = models.DateTimeField()
    centre = gis_models.PointField(srid=4326)
    contour = gis_models.PolygonField(srid=4326)
    # Zone balayée en une heure si la cellule gardait sa vitesse et sa direction.
    couloir = gis_models.PolygonField(srid=4326, null=True, blank=True)
    # Position et déplacement dans la grille radar (1 km), pour suivre la cellule à l'image suivante.
    ligne = models.FloatField()
    colonne = models.FloatField()
    vitesse_lignes = models.FloatField(null=True, blank=True)
    vitesse_colonnes = models.FloatField(null=True, blank=True)
    max_mmh = models.FloatField()
    moyenne_mmh = models.FloatField()
    surface_km2 = models.FloatField()
    tendance_mmh = models.FloatField(null=True, blank=True, help_text="Écart d'intensité maximale avec l'image précédente.")
    cap_deg = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Direction vers laquelle elle va, 0 = nord.")
    vitesse_kmh = models.PositiveSmallIntegerField(null=True, blank=True)
    longueur_km = models.PositiveIntegerField(default=0)
    ligne_de_grain = models.BooleanField(default=False)
    communes_touchees = models.JSONField(default=list, blank=True)
    communes_estimees = models.JSONField(default=list, blank=True)
    grele_prevue = models.BooleanField(default=False, help_text="Grêle prévue par Météo-France (AROME-PI) sous la cellule.")
    rafale_prevue_kmh = models.PositiveSmallIntegerField(null=True, blank=True)
    rafale_mesuree = models.JSONField(null=True, blank=True)
    trace = models.JSONField(default=list, blank=True)
    # Diagnostic de grêle d'AROME-PI le plus fort sous la cellule (kg/m², voir orages.SEUIL_GRELE_KGM2).
    grele_diagnostic_kgm2 = models.FloatField(null=True, blank=True)
    # Éclairs vus par le satellite MTG sous la cellule dans les 20 minutes autour de l'image.
    eclairs = models.PositiveIntegerField(null=True, blank=True)
    # Signatures Doppler (core/doppler.py), SELON LES RELEVÉS des radars les plus proches :
    # rotation {vrot_ms, elevations, lon, lat, radar}, grêle {z_max_dbz, sommet_45_m,
    # isotherme0_m, probable, radar}, divergence {ms, radar}.
    doppler_rotation = models.JSONField(null=True, blank=True)
    doppler_grele = models.JSONField(null=True, blank=True)
    doppler_divergence = models.JSONField(null=True, blank=True)
    # Double polarisation : {grele, portes_grele, debris, radar}.
    doppler_polarimetrie = models.JSONField(null=True, blank=True)
    doppler_radars = models.JSONField(default=list, blank=True)
    doppler_heure = models.DateTimeField(null=True, blank=True)
    # Suivi par tobac sur l'heure écoulée (core/suivi_tobac.resumer) : {suivie_depuis_min, noyaux,
    # noyaux_intenses, surface_10min_km2, max_10min_mmh, evolution, fusion, division}.
    suivi = models.JSONField(null=True, blank=True)
    releve_le = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["-max_mmh"])]


class ImageRadarOrage(models.Model):
    """Les dernières images radar, ramenées à 1 km et compactées : il en faut deux pour estimer
    un déplacement (core/orages.py). Une heure d'images par mosaïque (`zone`)."""

    zone = models.CharField(max_length=12, default="METROPOLE")
    heure = models.DateTimeField()
    largeur = models.PositiveIntegerField()
    hauteur = models.PositiveIntegerField()
    projdef = models.CharField(max_length=300)
    x0 = models.FloatField()
    y0 = models.FloatField()
    grille = models.BinaryField()
    radars = models.JSONField(default=list, blank=True)
    radars_absents = models.JSONField(default=list, blank=True)
    # Nombre d'images que contient chaque fenêtre de cumul de pluie ({"1h": 12, …}).
    images_par_fenetre = models.JSONField(default=dict, blank=True)
    releve_le = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["zone", "heure"], name="image_radar_zone_heure")]


class ImpactFoudre(models.Model):
    """Un éclair vu par l'imageur de foudre du satellite MTG (core/foudre.py), sur la métropole.
    48 heures gardées. Donnée publique partagée PROD/DEMO."""

    instant = models.DateTimeField(db_index=True)
    location = gis_models.PointField(srid=4326)
    duree_ms = models.PositiveIntegerField(default=0)
    radiance = models.FloatField(default=0)
    confiance = models.FloatField(null=True, blank=True)


class RadarMeteo(models.Model):
    """Radar de Météo-France : identifiant de l'API, balayages publiés, position lue dans
    l'en-tête de ses propres fichiers (core/doppler.py)."""

    station = models.PositiveSmallIntegerField(primary_key=True)
    nom = models.CharField(max_length=80)
    tours = models.JSONField(default=list, blank=True)
    latitude = models.FloatField()
    longitude = models.FloatField()
    altitude = models.FloatField(default=0)
    maj = models.DateTimeField()


class ImpactBlitzortung(models.Model):
    """Impact de foudre du réseau communautaire Blitzortung (commande ecouter_blitzortung), à
    titre INDICATIF : affiché, jamais analysé ni annoncé (conditions de Blitzortung.org).
    24 heures gardées."""

    instant = models.DateTimeField(db_index=True)
    location = gis_models.PointField(srid=4326)


class ProduitFoudre(models.Model):
    """Produit EUMETSAT déjà lu (une tranche de dix minutes, parfois en plusieurs fichiers)."""

    identifiant = models.CharField(max_length=200, primary_key=True)
    debut = models.DateTimeField()
    fin = models.DateTimeField()
    eclairs = models.PositiveIntegerField(default=0)
    releve_le = models.DateTimeField()


class PluieCommunesImage(models.Model):
    """Pluie tombée en cinq minutes au centre de chaque commune où il a plu, selon une image
    radar (core/orages.cumuler_pluie). 25 heures gardées, de quoi recalculer les cumuls."""

    heure = models.DateTimeField(primary_key=True)
    valeurs = models.JSONField(default=dict, blank=True, help_text="code INSEE -> mm en cinq minutes")


class PluieCommunesHeure(models.Model):
    """La même pluie, ramassée par heure quand ses images quittent la table ci-dessus : de quoi
    remonter à 48 heures sans garder 600 images (01/01/2027, core/cumuls_pluie.py)."""

    heure = models.DateTimeField(primary_key=True)
    valeurs = models.JSONField(default=dict, blank=True, help_text="code INSEE -> mm dans l'heure")
    images = models.PositiveSmallIntegerField(default=0)


class PrevisionPluieCommune(models.Model):
    """Estimation de la pluie de l'heure qui vient par commune, par extrapolation des images radar
    (core/prevision_immediate.py, pysteps) : NOS ESTIMATIONS, pas une prévision officielle.
    Remplacées à chaque image ; une ligne seulement là où il pleuvrait."""

    commune_code = models.CharField(max_length=10, primary_key=True)
    heure_image = models.DateTimeField()
    dans_min_intense = models.PositiveSmallIntegerField(null=True, blank=True,
                                                        help_text="Minutes avant 30 mm/h ou plus, si dans l'heure.")
    max_mmh = models.FloatField(default=0)
    cumul_mm = models.FloatField(default=0)
    releve_le = models.DateTimeField()


class ImageRadarEstimee(models.Model):
    """Pluie de l'heure qui vient, extrapolée des images radar par pysteps
    (core/prevision_immediate.enregistrer_images) : NOS ESTIMATIONS, pas une prévision. Une image
    par pas de cinq minutes, de +5 à +60, remplacées à chaque image observée. Grille compacte
    comme ImageRadarOrage (mm/h plafonné à 254)."""

    zone = models.CharField(max_length=12, default="METROPOLE")
    minutes = models.PositiveSmallIntegerField()
    heure_base = models.DateTimeField(help_text="Heure de l'image observée dont elle est extrapolée.")
    largeur = models.PositiveIntegerField()
    hauteur = models.PositiveIntegerField()
    projdef = models.CharField(max_length=300)
    x0 = models.FloatField()
    y0 = models.FloatField()
    grille = models.BinaryField()
    releve_le = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["zone", "minutes"], name="image_radar_estimee_zone_minutes")]


class PotentielOrageFeu(models.Model):
    """Potentiel d'orage de feu (pyrocumulonimbus) pour une heure de l'après-midi, calculé sur le
    profil vertical d'ARPEGE (core/orages_de_feu.py) : NOS ESTIMATIONS, pas une prévision.
    `grilles` : PFT, C-Haines et palier, compressés ; `image` : le palier peint pour la carte.
    Donnée publique partagée PROD/DEMO."""

    echeance = models.DateTimeField(primary_key=True)
    calcul = models.DateTimeField(help_text="Heure de référence du calcul ARPEGE.")
    largeur = models.PositiveIntegerField()
    hauteur = models.PositiveIntegerField()
    ouest = models.FloatField(help_text="Longitude du premier point de grille.")
    nord = models.FloatField(help_text="Latitude du premier point de grille.")
    grilles = models.BinaryField()
    image = models.BinaryField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Potentiel d'orage de feu pour {timezone.localtime(self.echeance):%d/%m %H:%M}"


class PropagationTropo(models.Model):
    """Conduits troposphériques (VHF, UHF, LoRa 868 MHz) pour une heure, calculés sur le profil
    vertical d'ARPEGE déjà lu pour le potentiel d'orage de feu (core/tropo.py) : NOS
    ESTIMATIONS. `grilles` : gradient de réfractivité (N/km) et classe, compressés ; `image` :
    la classe peinte pour la carte. Donnée publique partagée PROD/DEMO (28/11/2026)."""

    echeance = models.DateTimeField(primary_key=True)
    calcul = models.DateTimeField(help_text="Heure de référence du calcul ARPEGE.")
    largeur = models.PositiveIntegerField()
    hauteur = models.PositiveIntegerField()
    ouest = models.FloatField()
    nord = models.FloatField()
    grilles = models.BinaryField()
    image = models.BinaryField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Propagation troposphérique pour {timezone.localtime(self.echeance):%d/%m %H:%M}"


class ReleveEspace(models.Model):
    """Météo de l'espace pour la propagation en ondes courtes (core/propagation.py) : le dernier
    relevé des données publiques de la NOAA (SWPC). Une seule ligne (pk=1)."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    donnees = models.JSONField(default=dict)
    releve_le = models.DateTimeField()


class ProduitFeuMTG(models.Model):
    """Liste de pixels en feu du satellite MTG déjà lue (LSA SAF, une toutes les dix minutes) --
    core/feux_mtg.py. Gardée une semaine."""

    creneau = models.DateTimeField(primary_key=True)
    detections = models.PositiveIntegerField(default=0, help_text="Pixels retenus dans l'emprise.")
    releve_le = models.DateTimeField()


class DetectionFeuMTG(models.Model):
    """Un pixel en feu vu par MTG dans l'emprise de la France (core/feux_mtg.py). Gardé une
    semaine, pour reconnaître les sources fixes. Donnée publique partagée PROD/DEMO."""

    creneau = models.DateTimeField(db_index=True)
    instant = models.DateTimeField()
    location = gis_models.PointField(srid=4326)
    puissance_mw = models.FloatField(help_text="Puissance rayonnée du pixel (FRP), en MW.")
    incertitude_mw = models.FloatField(default=0)
    confiance = models.FloatField(default=0)


class FeuSuivi(models.Model):
    """Un feu en cours suivi par le satellite MTG : pixels voisins regroupés, puissance toutes
    les dix minutes, contexte (orage, foudre, potentiel d'orage de feu) -- core/feux_mtg.py.
    Recalculés à chaque relevé. Détection satellite, à confirmer ; jamais annoncée."""

    identifiant = models.CharField(max_length=40, primary_key=True)
    premier_vu = models.DateTimeField()
    dernier_vu = models.DateTimeField()
    centre = gis_models.PointField(srid=4326)
    statut = models.CharField(max_length=10, default="actif", help_text="« actif » ou « plus vu ».")
    puissance_mw = models.FloatField(help_text="Puissance rayonnée totale à la dernière image où il est vu.")
    puissance_max_mw = models.FloatField()
    instant_max = models.DateTimeField()
    pixels = models.PositiveIntegerField(default=0)
    confirme = models.BooleanField(default=False, help_text="Vu sur au moins deux images.")
    source_fixe = models.BooleanField(default=False, db_index=True)
    courbe = models.JSONField(default=list, blank=True, help_text="[[créneau, MW, pixels]] des dernières 24 h.")
    contexte = models.JSONField(default=dict, blank=True)
    calcule_le = models.DateTimeField()

    def __str__(self):
        return f"Feu suivi {self.identifiant}"


class CumulPluieCommune(models.Model):
    """Cumuls glissants de pluie par commune, selon le radar (1 h, 3 h, 24 h), recalculés à
    chaque image. Seules les communes où il a plu dans les 24 h ont une ligne."""

    commune_code = models.CharField(max_length=10, primary_key=True)
    mm_1h = models.FloatField(default=0)
    mm_3h = models.FloatField(default=0)
    mm_24h = models.FloatField(default=0)
    heure = models.DateTimeField()


class CumulPluiePrevu(models.Model):
    """Pluie attendue sur les 6, 12, 24 et 48 heures à venir, toute la métropole (core/cumuls_pluie.py) :
    quatre lignes, remplacées ensemble. Donnée publique partagée PROD/DEMO."""

    heures = models.PositiveSmallIntegerField(primary_key=True)
    debut = models.DateTimeField()
    fin = models.DateTimeField()
    calcul = models.DateTimeField()
    grille = models.BinaryField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Pluie attendue en {self.heures} h"


class AnalyseOrages(models.Model):
    """Résumé de chaque analyse radar, gardé trente jours : de quoi comparer après coup les
    cellules détectées aux orages réellement signalés, et régler les seuils avant toute annonce.
    Les signatures Doppler d'une cellule (clé « doppler ») n'y restent que sept jours
    (doppler.SIGNATURES_GARDEES)."""

    heure = models.DateTimeField(primary_key=True)
    radars_absents = models.JSONField(default=list, blank=True)
    cellules = models.JSONField(default=list, blank=True)
    releve_le = models.DateTimeField()


class ChampVent(models.Model):
    """Champ de vent à dix mètres pour une heure donnée (modèle ARPEGE de Météo-France), gardé
    sous forme compacte pour l'animation de la carte -- voir core/vent.py. `donnees` : un octet
    par point pour la composante vers l'est, puis autant pour la composante vers le nord.

    Donnée publique partagée PROD/DEMO. Une dizaine de lignes au plus."""

    echeance = models.DateTimeField(primary_key=True)
    calcul = models.DateTimeField()
    largeur = models.PositiveIntegerField()
    hauteur = models.PositiveIntegerField()
    # Position du premier point (coin nord-ouest) ; le pas est celui de vent.PAS_DEGRES.
    ouest = models.FloatField()
    nord = models.FloatField()
    donnees = models.BinaryField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Vent prévu pour {timezone.localtime(self.echeance):%d/%m %H:%M}"


class ImagePrecipitationHiver(models.Model):
    """Image nationale du type de précipitation prévu pour un quart d'heure donné -- neige,
    verglas, grésil, grêle -- peinte par ce serveur, en projection Mercator. Voir
    core/precipitations_hiver.py. Même forme et même durée de vie que `ImagePluie`.

    Donnée publique partagée PROD/DEMO."""

    echeance = models.DateTimeField(primary_key=True)
    calcul = models.DateTimeField()
    image = models.BinaryField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Neige et verglas prévus pour {timezone.localtime(self.echeance):%d/%m %H:%M}"


class VigilanceMeteo(models.Model):
    """Dernière vigilance Météo-France connue pour un département (ou « FRA » pour la France
    entière), copiée par `verifier_vigilance_meteo` -- voir core/meteo_france.py.

    Donnée publique, partagée PROD/DEMO comme `Commune` : rien de personnel, donc rien de
    chiffré. Une ligne par département, réécrite à chaque relevé : c'est un état courant, pas un
    historique. Les pages et la diffusion d'alerte lisent CETTE copie ; aucun navigateur
    n'interroge Météo-France, et aucune requête d'utilisateur ne déclenche d'appel sortant."""

    departement_code = models.CharField(max_length=3, primary_key=True)
    # 1 vert, 2 jaune, 3 orange, 4 rouge -- le maximum tous phénomènes confondus.
    couleur_j = models.PositiveSmallIntegerField(default=1)
    couleur_j1 = models.PositiveSmallIntegerField(default=1)
    # {"J": {"debut", "fin", "phenomenes": [{"id", "couleur", "periodes": [...]}]}, "J1": {...}}
    # -- seuls les phénomènes en jaune ou plus y figurent.
    detail = models.JSONField(default=dict, blank=True)
    # Bulletin de suivi : [{"titre", "lignes": [...]}]. Vide tant que le département est vert ou
    # jaune (Météo-France ne rédige un bulletin départemental qu'à partir de l'orange).
    bulletin = models.JSONField(default=list, blank=True)
    # Heure de publication par Météo-France, et heure de notre dernier relevé réussi.
    publie_le = models.DateTimeField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Vigilance {self.departement_code} : J={self.couleur_j} J+1={self.couleur_j1}"


class VignetteVigilanceMeteo(models.Model):
    """Carte nationale de vigilance (image officielle de Météo-France) pour aujourd'hui (« J »)
    et demain (« J1 »), copiée au même moment que `VigilanceMeteo`. Stockée en base et non dans
    un cache : la commande planifiée et le serveur web doivent lire la même copie."""

    echeance = models.CharField(max_length=2, primary_key=True)
    image = models.BinaryField()
    releve_le = models.DateTimeField()

    def __str__(self):
        return f"Vignette de vigilance {self.echeance}"


class ConfigurationAlerteVigilance(EnvironmentScopedModel):
    """Diffusion automatique de la vigilance Météo-France du département de l'institution, sur
    ses canaux radio et par message aux personnes qui lui sont rattachées (commande
    verifier_vigilance_meteo). Inactive tant que l'institution ne l'a pas demandée. Seuil orange
    par défaut : le jaune revient plusieurs fois par semaine et userait l'attention."""

    COULEURS_SEUIL = [(2, "Jaune"), (3, "Orange"), (4, "Rouge")]

    institution = models.OneToOneField(
        "Institution", on_delete=models.CASCADE, related_name="configuration_alerte_vigilance",
    )
    actif = models.BooleanField(default=False)
    couleur_min = models.PositiveSmallIntegerField(default=3, choices=COULEURS_SEUIL)
    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Alerte vigilance {self.institution.nom} ({'active' if self.actif else 'inactive'})"
