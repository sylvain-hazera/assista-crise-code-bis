# Risques : PPR, inondation simulée, risques communaux, sites sensibles.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from .validators import validate_convention_file
from .crypto_fields import EncryptedTextField, EncryptedJSONField
from .file_crypto import get_encrypted_file_storage
from .models_base import EnvironmentScopedModel, secure_document_path
from .models_comptes import User


# --- Simulation d'inondation (planification préventive) ---
# Cache de calcul : ne jamais écrire dans Habitation.statut_evaluation depuis une simulation
# (hypothèse, pas constat). Calcul : core/inondation.py.


class GrilleAltimetrieCommune(EnvironmentScopedModel):
    """Grille régulière de points (altitude IGN) couvrant une commune -- le relief ne change
    jamais, un seul calcul par commune suffit durablement (voir inondation.grille_altitude_commune)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    commune_code = models.CharField(max_length=10)

    points = models.JSONField(help_text="[{lon, lat, altitude}] -- grille régulière, voir pas_metres.")

    pas_metres = models.IntegerField()

    date_calcul = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["commune_code", "environment"], name="uq_grille_altimetrie_commune_environment",
            )
        ]

    def __str__(self):
        return f"Grille altimétrique — {self.commune_code}"


class GrilleRuissellementCommune(EnvironmentScopedModel):
    """Grille d'accumulation de flux (ruissellement) d'une commune, calculée depuis la grille
    d'altitude (core/ruissellement.py)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    commune_code = models.CharField(max_length=10)

    points = models.JSONField(help_text="[{lon, lat, accumulation}] -- grille régulière, voir pas_metres.")

    pas_metres = models.IntegerField()

    date_calcul = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["commune_code", "environment"], name="uq_grille_ruissellement_commune_environment",
            )
        ]

    def __str__(self):
        return f"Grille ruissellement — {self.commune_code}"


class PalierInondationSimule(EnvironmentScopedModel):
    """Zone inondée simulée pour un niveau d'eau, précalculée par paliers pour le curseur du
    frontend. polygone vide = rien d'inondé."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    commune_code = models.CharField(max_length=10)

    niveau_metres = models.FloatField()

    polygone = gis_models.MultiPolygonField(srid=4326, null=True, blank=True)

    date_calcul = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["commune_code", "niveau_metres", "environment"],
                name="uq_palier_inondation_commune_niveau_environment",
            )
        ]

    def __str__(self):
        return f"{self.commune_code} — {self.niveau_metres}m"


class ProcedurePPR(EnvironmentScopedModel):
    """Un plan de prévention des risques qui couvre une commune (Géorisques, base Gaspar),
    gardé en base — voir core/plans_prevention.py. `zones` porte les types de zones de son
    règlement (nom et règle), pas leur tracé, que Géorisques ne sert pas."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    commune_code = models.CharField(max_length=10)
    #: pprn (naturels), pprt (technologiques) ou pprm (miniers).
    famille = models.CharField(max_length=10)
    id_gaspar = models.CharField(max_length=40)
    libelle = models.CharField(max_length=255, blank=True, default="")
    modele = models.CharField(max_length=40, blank=True, default="")
    bassin = models.CharField(max_length=255, blank=True, default="")
    en_revision = models.BooleanField(default=False)
    zonage_existe = models.BooleanField(default=False)
    zones = models.JSONField(default=list, blank=True)
    modifie_le = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["commune_code", "id_gaspar", "environment"],
                name="uq_procedure_ppr_commune_gaspar_environment",
            )
        ]


class ServitudePPR(EnvironmentScopedModel):
    """Le périmètre d'un plan de prévention des risques qui touche une commune, et l'adresse de
    son acte, tels que le Géoportail de l'urbanisme les publie (core/geoportail_urbanisme.py).
    Donnée publique. L'acte lui-même n'est pas recopié : il peut peser plus de 100 Mo."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    commune_code = models.CharField(max_length=10, db_index=True)
    categorie = models.CharField(max_length=5)
    identifiant = models.CharField(max_length=120, blank=True, default="")
    nom = models.CharField(max_length=255)
    type_assiette = models.CharField(max_length=120, blank=True, default="")
    fichier = models.CharField(max_length=255, blank=True, default="")
    url_acte = models.CharField(max_length=500, blank=True, default="")
    polygone = gis_models.MultiPolygonField(srid=4326)
    releve_le = models.DateTimeField(auto_now=True)


class ZoneUrbanisme(EnvironmentScopedModel):
    """Une zone du document d'urbanisme (PLU, PLUi) d'une commune, telle que le Géoportail de
    l'urbanisme la publie (`wfs_du:zone_urba`, core/geoportail_urbanisme.py) : urbaine (U), à
    urbaniser (AU…), agricole (A), naturelle (N). Donnée publique (22/11/2026)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    commune_code = models.CharField(max_length=10, db_index=True)
    type_zone = models.CharField(max_length=10)
    libelle = models.CharField(max_length=120, blank=True, default="")
    libelle_long = models.CharField(max_length=255, blank=True, default="")
    url_reglement = models.CharField(max_length=500, blank=True, default="")
    polygone = gis_models.MultiPolygonField(srid=4326)
    releve_le = models.DateTimeField(auto_now=True)


class ReleveGeorisques(EnvironmentScopedModel):
    """Ce que Géorisques publie pour une commune, rubrique par rubrique, copié en base : risques
    recensés, arrêtés de catastrophe naturelle, atlas des zones inondables, mouvements de
    terrain, radon, sismicité (voir core/releve_georisques.py). Données publiques : rien de
    personnel. Les pages lisent cette copie, jamais le service."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    commune_code = models.CharField(max_length=10)
    rubrique = models.CharField(max_length=20)
    donnees = models.JSONField(default=list)
    releve_le = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["commune_code", "rubrique", "environment"], name="uq_releve_georisques"),
        ]


class RelevePPR(EnvironmentScopedModel):
    """Trace qu'une famille de plans a été relevée pour une commune, même s'il n'y en a aucun :
    « relevé, et rien ici » n'est pas « jamais relevé »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    commune_code = models.CharField(max_length=10)
    famille = models.CharField(max_length=10)
    releve_le = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["commune_code", "famille", "environment"],
                name="uq_releve_ppr_commune_famille_environment",
            )
        ]


class ZonageOfficiel(EnvironmentScopedModel):
    """Une zone inondable officielle de l'État pour une commune (Géorisques), gardée en base.

    Relevée une fois, à la demande d'un agent, puis relue d'ici : la carte, le croisement avec
    les enjeux du plan, l'export et le document du plan n'interrogent jamais Géorisques
    eux-mêmes (voir core/zonages_officiels.py, qui espace les requêtes). Une ligne par scénario,
    même quand la commune n'a aucune zone pour lui : `polygone` vide veut alors dire « relevé,
    et rien ici » -- ce qui n'est pas la même chose que « jamais relevé »."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    commune_code = models.CharField(max_length=10)
    #: Nom de la couche chez Géorisques (voir habitations.COUCHES_GEORISQUES).
    couche = models.CharField(max_length=40)
    polygone = gis_models.MultiPolygonField(srid=4326, null=True, blank=True)
    releve_le = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["commune_code", "couche", "environment"],
                name="uq_zonage_officiel_commune_couche_environment",
            )
        ]

    def __str__(self):
        return f"{self.commune_code} — {self.couche}"


class AdresseSimuleeInondation(EnvironmentScopedModel):
    """Adresse BAN scannée : altitude et plus petit niveau d'eau qui l'atteint (null = jamais
    dans la plage testée)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    commune_code = models.CharField(max_length=10)

    ban_id = models.CharField(max_length=64, null=True, blank=True)

    adresse = models.TextField()

    location = gis_models.PointField(srid=4326)

    altitude_metres = models.FloatField(null=True, blank=True)

    seuil_inondation_metres = models.FloatField(null=True, blank=True)

    date_calcul = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.adresse


class StatutTacheInondation(models.TextChoices):
    EN_COURS = "EN_COURS", "En cours"
    TERMINEE = "TERMINEE", "Terminée"
    ECHEC = "ECHEC", "Échec"


class TypeTacheInondation(models.TextChoices):
    # Grille d'altitude et paliers : calcul borné.
    PALIERS = "PALIERS", "Relief et paliers d'eau"
    # Scan BAN des adresses : non borné (grandes villes), séparé pour que les paliers restent
    # utilisables s'il échoue.
    ADRESSES = "ADRESSES", "Adresses BAN"
    # Accumulation de flux (crue éclair) : même grille, algorithme différent.
    RUISSELLEMENT = "RUISSELLEMENT", "Ruissellement"


class TacheSimulationInondation(EnvironmentScopedModel):
    """État de la dernière tâche Celery par (commune, environnement, type) : empêche un double
    lancement et survit à un changement de page."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    commune_code = models.CharField(max_length=10)

    type_tache = models.CharField(max_length=20, choices=TypeTacheInondation.choices, default=TypeTacheInondation.PALIERS)

    statut = models.CharField(max_length=20, choices=StatutTacheInondation.choices, default=StatutTacheInondation.EN_COURS)

    erreur = models.TextField(blank=True, null=True)

    date_lancement = models.DateTimeField(auto_now_add=True)

    date_fin = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["commune_code", "environment", "type_tache"],
                name="uq_tache_simulation_inondation_commune_environment_type",
            )
        ]

    def __str__(self):
        return f"{self.commune_code} — {self.type_tache} — {self.statut}"


class RisqueMajeurType(models.Model):
    """Catalogue partagé et extensible des risques majeurs (chaque commune a sa propre liste).
    generalites : texte générique type DICRIM ; le local est dans RisqueCommunal."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    nom = models.CharField(max_length=100, unique=True)
    generalites = models.TextField(blank=True, help_text="Description générique du risque, indépendante de la commune.")
    actif = models.BooleanField(default=True)

    def __str__(self):
        return self.nom


class RisqueCommunal(EnvironmentScopedModel):
    """Déclaration d'une institution sur un risque : état des lieux et enjeux locaux."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="risques_communaux")
    risque_type = models.ForeignKey(RisqueMajeurType, on_delete=models.PROTECT, related_name="declarations_communales")
    etat_des_lieux = EncryptedTextField(blank=True)
    enjeux = EncryptedTextField(blank=True)
    actif = models.BooleanField(default=True)
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["institution", "risque_type"], name="uq_risque_communal_institution_type")]

    def __str__(self):
        return f"{self.risque_type.nom} / {self.institution.nom}"


class SourceSiteSensible(models.TextChoices):
    """D'où vient une ligne de SiteSensible. Chaque valeur correspond à un connecteur de
    core/opendata/, sauf SAISIE (ajout manuel par un agent)."""
    ANNUAIRE_EDUCATION = "ANNUAIRE_EDUCATION", "Annuaire de l'éducation nationale"
    FINESS = "FINESS", "FINESS (Agence du numérique en santé)"
    ICPE = "ICPE", "Installations classées (Géorisques)"
    EQUIPEMENTS_SPORTIFS = "EQUIPEMENTS_SPORTIFS", "Équipements sportifs (ministère des Sports)"
    SIRENE = "SIRENE", "Annuaire des entreprises (SIRENE / INSEE)"
    GEODAE = "GEODAE", "Géo'DAE (base nationale des défibrillateurs)"
    SAISIE = "SAISIE", "Saisie manuelle"


class CategorieSiteSensible(models.TextChoices):
    """Ce qu'est le site. Deux choses à ne pas confondre avec elle : son STATUT (proposé, retenu,
    écarté), et son rôle — `est_enjeu` / `est_ressource`, qui disent s'il faut le protéger, s'en
    servir, ou les deux."""
    ENSEIGNEMENT = "ENSEIGNEMENT", "Établissement d'enseignement"
    PETITE_ENFANCE = "PETITE_ENFANCE", "Accueil du jeune enfant"
    SOINS = "SOINS", "Structure de soins ou médico-sociale"
    INDUSTRIE = "INDUSTRIE", "Site industriel ou installation classée"
    # Les élevages sortent de la même API que les sites industriels, mais ne se planifient pas
    # pareil : la protection des animaux est une mission possible du plan de sauvegarde
    # (évacuation d'un cheptel, inondation, feu, coupure électrique longue qui arrête traite et
    # ventilation). Les mélanger aux usines les rendait invisibles.
    ELEVAGE = "ELEVAGE", "Élevage ou détention d'animaux"
    VETERINAIRE = "VETERINAIRE", "Soins aux animaux"
    HEBERGEMENT = "HEBERGEMENT", "Hébergement (hôtel, camping, village vacances)"
    RASSEMBLEMENT = "RASSEMBLEMENT", "Équipement recevant du public"
    MOYENS = "MOYENS", "Moyens et travaux (transport, engins, bâchage)"
    APPROVISIONNEMENT = "APPROVISIONNEMENT", "Approvisionnement (alimentation, carburant, repas)"
    FUNERAIRE = "FUNERAIRE", "Opérateur funéraire"
    # Un défibrillateur n'est pas un lieu à protéger mais un moyen à connaître : toujours une
    # ressource, jamais un enjeu.
    DEFIBRILLATEUR = "DEFIBRILLATEUR", "Défibrillateur"
    AUTRE = "AUTRE", "Autre"


class EchelonCompetence(models.TextChoices):
    """Qui a la charge du site — et donc qui le valide dans SON plan.

    Une collectivité ne valide pas un territoire, elle valide sa compétence : sur les 852
    établissements scolaires du Finistère, 75 collèges publics relèvent du département, 374
    écoles publiques des communes, 40 lycées publics de la région. Mélanger les trois donne une
    liste de 852 lignes « à relire » qu'aucun agent départemental ne relira.

    Le reste doit rester RETROUVABLE sans être à valider : d'où un échelon par ligne et un
    filtre par défaut, plutôt qu'un import qui trierait à la place de l'agent."""
    COMMUNE = "COMMUNE", "Commune"
    EPCI = "EPCI", "Intercommunalité"
    DEPARTEMENT = "DEPARTEMENT", "Département"
    REGION = "REGION", "Région"
    ETAT = "ETAT", "État"
    PRIVE = "PRIVE", "Privé ou associatif"
    INDETERMINE = "INDETERMINE", "À déterminer"


# Le niveau de secteur d'une institution (Institution.secteur_niveau_effectif, voir
# SECTEUR_NIVEAU_PAR_TYPE_INSTITUTION) vers l'échelon de compétence correspondant : c'est ce qui
# permet à la page de n'afficher par défaut que ce qui relève de la collectivité connectée.
ECHELON_PAR_NIVEAU_SECTEUR = {
    "commune": EchelonCompetence.COMMUNE,
    "epci": EchelonCompetence.EPCI,
    "departement": EchelonCompetence.DEPARTEMENT,
    "region": EchelonCompetence.REGION,
    "national": EchelonCompetence.ETAT,
}


class StatutSiteSensible(models.TextChoices):
    """Décision de la mairie sur une proposition. PROPOSE est l'état de sortie de tout import :
    rien n'entre jamais directement au plan sans qu'un agent l'ait regardé."""
    PROPOSE = "PROPOSE", "Proposé — à vérifier"
    RETENU = "RETENU", "Retenu au plan de sauvegarde"
    ECARTE = "ECARTE", "Écarté"


class SiteSensible(EnvironmentScopedModel):
    """La FICHE d'un enjeu du territoire : école, EHPAD, site industriel, élevage, gymnase…

    **Une fiche par établissement, partagée par toutes les collectivités concernées.** Le
    collège de Châteauneuf n'existe qu'une fois : si la mairie l'importe la première, le
    département en profite ; si le département l'importe le premier, la mairie en profite. Les
    corrections aussi sont partagées — une adresse redressée par un agent communal sert au
    conseil départemental, et réciproquement. C'est ce qui évite deux inventaires divergents du
    même territoire, chacun se dégradant de son côté.

    Ce que chaque collectivité fait de la fiche lui appartient en revanche : sa décision
    (retenu/écarté), son commentaire, sa convention, son point opérationnel. C'est
    `SuiviSiteSensible`, une ligne par (fiche, institution).

    Pré-alimenté depuis des bases publiques nationales (voir core/opendata/) et jamais retenu
    d'office : une base ouverte se trompe et vieillit (FINESS garde des pharmacies fermées
    depuis 2009, le recensement des équipements sportifs classe les écluses du canal de Nantes à
    Brest en « installation sportive »). L'open data épargne la saisie, jamais la vérification.

    `attributs` conserve le brut utile de la source (statut Seveso, régime ICPE, public/privé,
    restauration, internat…) sans imposer une colonne par source : seules les notions communes à
    toutes les sources sont des champs."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Qui l'a fait entrer dans la base — trace, et rien de plus : la fiche n'appartient à
    # personne. SET_NULL pour qu'une institution supprimée ne fasse pas disparaître l'enjeu du
    # territoire, qui existe toujours.
    institution_origine = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sites_sensibles_importes",
    )

    # Dénormalisé comme sur Habitation : permet de filtrer sans jointure, et de garder la trace
    # de la commune d'origine même si l'institution change de périmètre.
    commune_code = models.CharField(max_length=10, blank=True, null=True, db_index=True)
    commune_nom = models.CharField(max_length=255, blank=True, null=True)

    source = models.CharField(
        max_length=25, choices=SourceSiteSensible.choices, default=SourceSiteSensible.SAISIE,
    )

    source_id = models.CharField(
        max_length=64, blank=True,
        help_text="Identifiant stable dans la source (UAI, n° FINESS, code AIOT, n° RES) : "
                  "permet de ré-importer sans dupliquer ni perdre la décision déjà prise.",
    )

    categorie = models.CharField(
        max_length=20, choices=CategorieSiteSensible.choices,
        default=CategorieSiteSensible.AUTRE,
    )

    nom = models.CharField(max_length=255)

    # Adresse d'établissement, jamais le domicile d'un particulier : pas de chiffrement,
    # contrairement à Habitation.adresse. Les sources qui diffusent des adresses personnelles
    # (assistantes maternelles) sont délibérément hors de ce paquet.
    # Chiffrée comme toute adresse du projet (§ 10.1). Même une liste d'enjeux communaux finit
    # par contenir des adresses de personnes : un exploitant en nom propre recensé via SIRENE
    # est enregistré chez lui. On ne stocke rien en clair, la règle ne souffre pas d'exception
    # « parce que c'est un établissement ».
    adresse = EncryptedTextField(blank=True, null=True)

    # Point utilisable par la carte et par la création d'un point opérationnel — vide pour une
    # personne en nom propre : des coordonnées GPS désignent son domicile aussi sûrement que
    # l'adresse. Les siennes vivent dans `donnees_personnelles`, chiffrées.
    location = gis_models.PointField(srid=4326, null=True, blank=True)

    telephone = EncryptedTextField(max_length=30, blank=True, null=True)

    # Vrai quand la source désigne une personne physique et non une société (SIRENE : nature
    # juridique 1000, entrepreneur individuel). Ce qui change alors : l'adresse et les
    # coordonnées ne sortent de l'API que par l'action « dévoiler », qui laisse une ligne de
    # main courante, et le site ne peut pas devenir un point opérationnel — celui-ci est public.
    personne_physique = models.BooleanField(default=False)

    # Ce qu'on ne montre qu'après un dévoilement tracé : {"latitude": …, "longitude": …}.
    donnees_personnelles = EncryptedJSONField(default=dict, blank=True)

    effectif_estime = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Personnes présentes à estimer par la commune (élèves, résidents, salariés) : "
                  "aucune source ouverte ne le donne de façon fiable.",
    )

    attributs = models.JSONField(default=dict, blank=True)

    # Deux questions différentes, posées à deux moments différents de la crise : « qui est
    # menacé ? » et « avec quoi j'agis ? ». Deux booléens et non une catégorie, parce que les
    # cas qui comptent sont les deux à la fois : un camping, c'est 200 personnes à évacuer ET
    # 200 lits ; une ferme, c'est un cheptel à sauver ET un tracteur avec une cuve.
    # Pré-positionnés par le connecteur selon la catégorie, corrigeables par l'agent.
    est_enjeu = models.BooleanField(default=True)
    est_ressource = models.BooleanField(default=False)

    # Qui en a la charge. Déduit par le connecteur quand la source le dit (l'annuaire de
    # l'éducation donne le type d'établissement et le statut public/privé, donc la compétence),
    # corrigeable par l'agent, et INDETERMINE quand la source ne permet pas de conclure.
    echelon_competence = models.CharField(
        max_length=15, choices=EchelonCompetence.choices,
        default=EchelonCompetence.INDETERMINE,
    )

    # Date de la donnée source telle qu'annoncée par le producteur, pas la date d'import : c'est
    # elle qui dit à l'agent à quel point l'information peut être périmée.
    date_source = models.DateField(null=True, blank=True)

    date_import = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    # Qui a corrigé la fiche à la main, et quand. Indispensable depuis qu'elle est partagée : un
    # ré-import ne doit pas réécraser le nom qu'un agent a redressé, et comme la décision vit
    # désormais ailleurs (SuiviSiteSensible), elle ne peut plus servir d'indice.
    corrige_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sites_sensibles_corriges",
    )
    corrige_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["categorie", "nom"]
        constraints = [
            # Une seule fiche par établissement et par environnement, toutes collectivités
            # confondues : c'est la contrainte qui tient la promesse « pas de doublon ».
            models.UniqueConstraint(
                fields=["source", "source_id", "environment"],
                condition=~models.Q(source_id=""),
                name="uq_site_sensible_source_id",
            )
        ]

    def __str__(self):
        return f"{self.nom} ({self.get_categorie_display()})"


class SuiviSiteSensible(EnvironmentScopedModel):
    """Ce qu'UNE collectivité fait d'une fiche partagée : sa décision, et ce qui en découle.

    La fiche est commune (SiteSensible), le suivi est propre : un collège est retenu au plan du
    département et peut être écarté de celui de la commune, qui n'en a pas la charge. De même,
    une convention lie une collectivité précise à une entreprise précise — elle n'est pas
    transposable à la voisine.

    Absence de ligne = aucune décision prise : c'est l'état « à vérifier », et c'est pourquoi il
    n'y a pas de ligne créée à l'import."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    site = models.ForeignKey(SiteSensible, on_delete=models.CASCADE, related_name="suivis")
    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="suivis_sites_sensibles",
    )

    statut = models.CharField(
        max_length=10, choices=StatutSiteSensible.choices, default=StatutSiteSensible.PROPOSE,
    )

    commentaire = EncryptedTextField(blank=True, null=True)

    valide_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sites_sensibles_valides",
    )

    # Une ressource recensée n'est pas une ressource acquise : seule une convention engage. La
    # case cochée est l'information opérationnelle (« a-t-on un accord ? »), les champs suivants
    # servent à la retrouver le jour où il faut l'invoquer à 3 h du matin.
    convention_existe = models.BooleanField(default=False)
    convention_numero = models.CharField(max_length=100, blank=True, null=True)
    convention_date_signature = models.DateField(null=True, blank=True)
    # Pas demandée, ajoutée quand même : une convention expirée est plus dangereuse qu'une
    # absence de convention, parce qu'on compte dessus.
    convention_echeance = models.DateField(null=True, blank=True)
    # Chiffré au repos comme une pièce d'identité (core/file_crypto.py) : une convention porte
    # des noms, des signatures, parfois l'adresse personnelle d'un exploitant en nom propre.
    # Préfixe documents/ bloqué par proxy/nginx.conf, jamais servi comme URL /media/ directe —
    # le téléchargement passe par l'action dédiée, qui trace.
    convention_document = models.FileField(
        storage=get_encrypted_file_storage, upload_to=secure_document_path, max_length=255,
        null=True, blank=True, validators=[validate_convention_file],
    )

    # Rempli quand la collectivité transforme le site en point opérationnel (un gymnase retenu
    # devient le centre d'accueil qu'on ouvrira le jour J, nom, adresse et coordonnées déjà
    # renseignés). SET_NULL et pas CASCADE : supprimer un point ne doit pas effacer la décision.
    point_operationnel = models.ForeignKey(
        "PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="suivis_sites_sensibles",
    )

    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["site", "institution", "environment"],
                name="uq_suivi_site_sensible_institution",
            )
        ]

    def __str__(self):
        return f"{self.site_id} — {self.institution_id} ({self.get_statut_display()})"


class StatutImportOpenData(models.TextChoices):
    EN_COURS = "EN_COURS", "En cours"
    TERMINEE = "TERMINEE", "Terminé"
    ECHEC = "ECHEC", "Échec"


class ImportOpenData(EnvironmentScopedModel):
    """Dernier import d'une source ouverte pour une institution : date, résultat, erreur.

    Sert deux choses à l'écran : dire quand une source a été consultée pour la dernière fois (une
    base publique vieillit, l'agent doit savoir sur quoi il travaille), et porter l'état de
    l'import FINESS, qui tourne en Celery et peut durer une minute — l'état vit ici et pas dans le
    navigateur, pour que changer de page ne le perde pas (même raisonnement que
    TacheSimulationInondation)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="imports_open_data",
    )

    source = models.CharField(max_length=25, choices=SourceSiteSensible.choices)

    statut = models.CharField(
        max_length=10, choices=StatutImportOpenData.choices,
        default=StatutImportOpenData.EN_COURS,
    )

    # {"crees": 12, "mis_a_jour": 0, "inchanges": 2, "total": 14} — tel que rendu par
    # sites_sensibles.importer_source, plus deux choses pendant que l'import tourne :
    # l'avancement ({"tranches_faites": 5, "tranches_total": 12, "tranche_en_cours":
    # "département 24"}), et `incomplet`, la liste en français de ce qui manque et pourquoi.
    # Cette dernière est la plus importante : les sources plafonnent le nombre de résultats
    # qu'elles servent, parfois sans le dire, et un recensement tronqué qui se croit complet est
    # plus dangereux qu'une absence de recensement (voir opendata/base.py:Collecte).
    resultat = models.JSONField(default=dict, blank=True)

    erreur = models.TextField(blank=True, null=True)

    date_lancement = models.DateTimeField(auto_now_add=True)
    date_fin = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["institution", "source", "environment"],
                name="uq_import_open_data_institution_source",
            )
        ]

    def __str__(self):
        return f"{self.get_source_display()} / {self.institution.nom} — {self.statut}"
