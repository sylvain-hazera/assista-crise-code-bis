# Habitations, dégâts, rattachements, relogement.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import datetime
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from core.validators import validate_image_file
from .validators import validate_image_file
from .crypto_fields import EncryptedTextField, EncryptedEmailField, blind_index
from .models_base import EnvironmentScopedModel, secure_document_path
from .models_comptes import User
from .models_territoire import Zone


class StatutEvaluationHabitation(models.TextChoices):
    NON_EVALUEE = "NON_EVALUEE", "Non évaluée"
    PAS_DE_DEGATS = "PAS_DE_DEGATS", "Pas de dégâts"
    DEGATS_FAIBLES = "DEGATS_FAIBLES", "Dégâts faibles"
    DEGATS_FORTS = "DEGATS_FORTS", "Dégâts forts"
    #: Maison brûlée, effondrée, emportée : il n'y a plus rien à habiter. Distinct de « dégâts
    #: forts », qui se répare (incendies de l'été 2026 : les deux se côtoyaient dans la même rue).
    DETRUITE = "DETRUITE", "Détruite"

    @classmethod
    def avec_degats(cls):
        """Les états qui constatent un dommage (ouvrent un dossier, comptent dans les exports)."""
        return (cls.DEGATS_FAIBLES, cls.DEGATS_FORTS, cls.DETRUITE)


class NatureDegatsHabitation(models.TextChoices):
    """Ce qui a causé le dommage constaté sur un bâtiment. Le suivi des dégâts sert pour tout
    sinistre, pas seulement l'eau : feu de forêt, tempête ou tornade, grêle, séisme… Posée
    maison par maison, parce qu'une même crise en mêle souvent plusieurs (orage : eau ici, vent
    là), et reprise dans les rapports pour l'assureur."""
    EAU = "EAU", "Eau (inondation, coulée de boue, submersion)"
    FEU = "FEU", "Feu (incendie, feu de forêt)"
    VENT = "VENT", "Vent (tempête, tornade)"
    GRELE = "GRELE", "Grêle"
    NEIGE = "NEIGE", "Neige, glace"
    TERRAIN = "TERRAIN", "Mouvement de terrain, séisme"
    EXPLOSION = "EXPLOSION", "Explosion, accident"
    AUTRE = "AUTRE", "Autre"

    @classmethod
    def pour_la_crise(cls, crise) -> str:
        """La nature proposée d'office d'après le type de la crise ; vide quand il ne dit rien."""
        return {"INCENDIE": cls.FEU, "INONDATION": cls.EAU, "ACCIDENT": cls.EXPLOSION,
                "TEMPETE": cls.VENT}.get(getattr(crise, "type", ""), "")


class StatutChantierHabitation(models.TextChoices):
    A_DEBLAYER = "A_DEBLAYER", "À déblayer"
    NETTOYAGE_EN_COURS = "NETTOYAGE_EN_COURS", "Nettoyage / déblaiement en cours"
    TERMINE = "TERMINE", "Chantier terminé"


class Habitation(EnvironmentScopedModel):
    """Bâtiment référencé pour l'estimation des dégâts (couleur = statut_evaluation, puis
    statut_chantier). Alimenté par import CSV (ImportHabitationsView)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    crise = models.ForeignKey(
        "Crisis", on_delete=models.CASCADE, null=True, blank=True,
        related_name="habitations",
        help_text="Crise à laquelle ce référencement est rattaché, si applicable.",
    )

    zone = models.ForeignKey(
        Zone, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="habitations",
        help_text="Regroupement (quartier/secteur) pour le filtrage de la vue de suivi.",
    )

    adresse = EncryptedTextField()

    # Dénormalisé pour réutiliser zone_scoping.py (filtrage par commune/secteur de
    # l'institution) tel quel, comme Request/Offer -- voir SECTEUR_CHAMP_PAR_NIVEAU.
    commune_code = models.CharField(max_length=10, blank=True, null=True)
    commune_nom = models.CharField(max_length=255, blank=True, null=True)

    location = gis_models.PointField(srid=4326, null=True, blank=True)

    parcelle_cadastrale = EncryptedTextField(
        max_length=20, blank=True, null=True,
        help_text="Identifiant cadastral (ex: 33333000BK0034) -- IGN APICarto cadastre si absent de la BAN.",
    )

    ban_id = models.CharField(
        max_length=64, blank=True, null=True,
        help_text="Identifiant BAN de l'adresse, pour rafraîchissement/déduplication ultérieurs.",
    )

    statut_evaluation = models.CharField(
        max_length=20,
        choices=StatutEvaluationHabitation.choices,
        default=StatutEvaluationHabitation.NON_EVALUEE,
    )

    statut_chantier = models.CharField(
        max_length=20,
        choices=StatutChantierHabitation.choices,
        null=True, blank=True,
        help_text="Uniquement pertinent si statut_evaluation indique des dégâts.",
    )

    nature_degats = models.CharField(
        max_length=20, choices=NatureDegatsHabitation.choices, blank=True, default="",
        help_text="Cause du dommage constaté (eau, feu, vent…). Vide tant que rien n'est constaté.",
    )

    evalue_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="habitations_evaluees",
    )

    date_derniere_evaluation = models.DateTimeField(null=True, blank=True)

    # Surfaces (m²) -- totales et part impactée par les dégâts (demande utilisateur du 20/10/2026).
    surface_habitable_totale = models.FloatField(null=True, blank=True, help_text="Surface habitable totale (m²).")
    surface_habitable_impactee = models.FloatField(null=True, blank=True, help_text="Surface habitable impactée (m²).")
    surface_non_habitable_totale = models.FloatField(null=True, blank=True, help_text="Surface non habitable totale (annexes, garage, local…) (m²).")
    surface_non_habitable_impactee = models.FloatField(null=True, blank=True, help_text="Surface non habitable impactée (m²).")

    # Valeur indicative du bien (€), typiquement issue de DVF (valeurs foncières open data) --
    # jamais une expertise, toujours affichée comme indicative (voir vue DVF).
    valeur_estimee = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                         help_text="Valeur indicative du bien (€), ex. DVF.")
    valeur_source = models.CharField(max_length=40, null=True, blank=True,
                                     help_text="Origine de la valeur (ex: DVF, saisie manuelle).")

    # ── Évaluation à pied (20/11/2026, DOSSIER-ADRESSES-ET-DEGATS.md) ──
    #: Ce qu'est le bien : un logement par défaut (vide), sinon un type du catalogue extensible
    #: (véhicule, ouvrage, réseau…). La fiche reste la même : carte, décomptes, dossiers.
    type_bien = models.ForeignKey("TypeBien", on_delete=models.SET_NULL, null=True, blank=True, related_name="biens")
    #: Dangers relevés sur place : STRUCTURE, ELECTRICITE, GAZ, EAU, AUTRE.
    dangers = models.JSONField(default=list, blank=True)
    personne_sur_place = models.BooleanField(null=True, blank=True)
    a_reloger = models.BooleanField(null=True, blank=True)
    #: Vrai quand l'évaluateur a replacé le point : l'adresse nationale ne change pas.
    position_corrigee = models.BooleanField(default=False)
    #: Rapproché d'un autre bien (le même, vu deux fois) : jamais effacé, il est rattaché à
    #: celui-ci, et la séparation le détache sans rien perdre (RapprochementBien).
    fusionne_dans = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="rapproches")

    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.adresse


class TypeBien(models.Model):
    """Catalogue partagé et extensible des types de bien évalués (logement, véhicule, route…),
    comme MaterielCatalogue : un texte libre saisi sur le terrain ajoute une entrée, proposée
    ensuite à tous dans la liste."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    nom = models.CharField(max_length=80, unique=True)
    #: Pour reconnaître « véhicule » et « Véhicule » : minuscules, sans accents ni espaces doubles.
    cle = models.CharField(max_length=80, unique=True)
    #: Un bien de ce type peut-il avoir une adresse ? (Non pour un véhicule, un arbre.)
    a_une_adresse = models.BooleanField(default=True)
    ordre = models.PositiveSmallIntegerField(default=100)
    actif = models.BooleanField(default=True)
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ordre", "nom"]

    @staticmethod
    def cle_de(nom):
        import unicodedata
        texte = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode().lower()
        return " ".join(texte.split())[:80]

    @staticmethod
    def id_de(cle):
        """Identifiant déduit du nom : le même type a le même identifiant sur le central et sur
        chaque satellite, qu'il vienne de la migration ou d'un texte libre saisi sur le terrain --
        sans cela, un bien remonté d'un satellite pointerait vers un type introuvable."""
        return uuid.uuid5(uuid.NAMESPACE_URL, f"assista-crise:type-bien:{cle}")

    def save(self, *args, **kwargs):
        self.nom = " ".join((self.nom or "").split())[:80]
        self.cle = TypeBien.cle_de(self.nom)
        if self._state.adding:
            self.id = TypeBien.id_de(self.cle)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nom


class ConstatTerrain(EnvironmentScopedModel):
    """Un constat fait sur le terrain depuis l'application (évaluation à pied). Son identifiant
    est tiré SUR LE TÉLÉPHONE : renvoyé deux fois (réseau revenu, file rejouée), il ne crée
    jamais deux constats. Un fait daté, jamais modifié."""

    id = models.UUIDField(primary_key=True, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="constats_terrain")
    habitation = models.ForeignKey(Habitation, on_delete=models.CASCADE, related_name="constats")
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="constats_terrain")
    #: Heure du constat sur le téléphone (il peut arriver des heures plus tard).
    constate_le = models.DateTimeField()
    recu_le = models.DateTimeField(auto_now_add=True)
    statut_evaluation = models.CharField(max_length=20, choices=StatutEvaluationHabitation.choices)
    nature_degats = models.CharField(max_length=20, blank=True, default="")
    nouveau_bien = models.BooleanField(default=False, help_text="Point ajouté sur place, sans adresse du référentiel.")

    class Meta:
        ordering = ["-constate_le"]


class PieceEnvoyee(models.Model):
    """Sur un satellite : une photo (Document d'un bien ou d'un dossier) déjà envoyée au central,
    avec son empreinte vérifiée par lui. Les fichiers ne passent pas par la file d'événements
    (core/sync_pieces.py)."""

    document_id = models.UUIDField(primary_key=True)
    envoyee_le = models.DateTimeField(auto_now_add=True)


class StatutRapprochementBien(models.TextChoices):
    PROPOSE = "PROPOSE", "Proposé"
    CONFIRME = "CONFIRME", "Même bien"
    REFUSE = "REFUSE", "Biens différents"
    SEPARE = "SEPARE", "Séparés après rapprochement"


class RapprochementBien(EnvironmentScopedModel):
    """Deux fiches qui désignent peut-être le même bien (même type, à moins de 50 m sur la même
    crise, ou rapprochées à la main). JAMAIS fusionnées d'office (décision du 20/11/2026) :
    confirmer rattache `autre` à `bien` (Habitation.fusionne_dans), séparer l'en détache."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="rapprochements_biens")
    bien = models.ForeignKey(Habitation, on_delete=models.CASCADE, related_name="rapprochements_garde")
    autre = models.ForeignKey(Habitation, on_delete=models.CASCADE, related_name="rapprochements_rattache")
    distance_m = models.FloatField(null=True, blank=True)
    statut = models.CharField(max_length=10, choices=StatutRapprochementBien.choices, default=StatutRapprochementBien.PROPOSE)
    manuel = models.BooleanField(default=False)
    propose_le = models.DateTimeField(auto_now_add=True)
    decide_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decide_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-propose_le"]
        indexes = [models.Index(fields=["crise", "statut"])]


class HabitationCommentaire(EnvironmentScopedModel):
    """Échanges sur une habitation entre agents et rattachés acceptés (propriétaire, locataire)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    habitation = models.ForeignKey(Habitation, on_delete=models.CASCADE, related_name="commentaires")

    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)

    commentaire = EncryptedTextField()

    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.habitation.adresse}"


class HabitationHistorique(EnvironmentScopedModel):

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    habitation = models.ForeignKey(Habitation, on_delete=models.CASCADE, related_name="historique")

    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)

    evenement = models.CharField(max_length=255)

    commentaire = EncryptedTextField(blank=True, null=True)

    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.evenement


class StatutPointageTerrain(models.TextChoices):
    A_VALIDER = "A_VALIDER", "À valider"
    VALIDE = "VALIDE", "Validé"
    REFUSE = "REFUSE", "Refusé"


class PointageTerrain(EnvironmentScopedModel):
    """Ce qu'un intervenant (membre d'une équipe engagée sur la crise) a pointé sur le terrain,
    en attente de validation par la commune.

    Décision de Sylvain du 17/11/2026 : « ouvre le pointage aux intervenants mais le pointage
    doit être validé par du personnel municipal ou élu ». Tant qu'il n'est pas validé, un
    pointage n'est PAS une habitation : il n'apparaît ni sur la carte publique, ni dans les
    décomptes, ni dans les rapports, et n'ouvre aucun dossier. À la validation il devient (ou
    complète) une `Habitation`, et le constat proposé devient son évaluation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="pointages_terrain")
    location = gis_models.PointField(srid=4326)
    adresse = EncryptedTextField()
    ban_id = models.CharField(max_length=64, blank=True, null=True)
    commune_code = models.CharField(max_length=10, blank=True, null=True)
    commune_nom = models.CharField(max_length=255, blank=True, null=True)
    #: Le constat proposé par l'intervenant ; la commune peut le corriger en validant.
    statut_evaluation = models.CharField(
        max_length=20, choices=StatutEvaluationHabitation.choices, default=StatutEvaluationHabitation.NON_EVALUEE)
    nature_degats = models.CharField(max_length=20, choices=NatureDegatsHabitation.choices, blank=True, default="")
    commentaire = EncryptedTextField(blank=True, default="")
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="pointages_terrain")
    date_creation = models.DateTimeField(auto_now_add=True)

    statut = models.CharField(max_length=12, choices=StatutPointageTerrain.choices, default=StatutPointageTerrain.A_VALIDER)
    #: La maison déjà référencée à cet endroit, puis celle que la validation a créée ou complétée.
    habitation = models.ForeignKey(Habitation, on_delete=models.SET_NULL, null=True, blank=True, related_name="pointages")
    traite_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    traite_le = models.DateTimeField(null=True, blank=True)
    motif_refus = EncryptedTextField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["-date_creation"]
        indexes = [models.Index(fields=["crise", "statut"])]


class TypeLienHabitation(models.TextChoices):
    PROPRIETAIRE = "PROPRIETAIRE", "Propriétaire"
    LOCATAIRE = "LOCATAIRE", "Locataire"


class StatutRattachementHabitation(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente"
    ACCEPTE = "ACCEPTE", "Accepté"
    REFUSE = "REFUSE", "Refusé"


class RattachementHabitation(EnvironmentScopedModel):
    """Demande de rattachement (propriétaire ou locataire) à une habitation, sans compte
    obligatoire ; suivi par lien magique ou compte. Pas d'unicité stricte : la vue refuse
    seulement un doublon EN_ATTENTE."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    habitation = models.ForeignKey(Habitation, on_delete=models.CASCADE, related_name="rattachements")

    # Rempli si le demandeur avait déjà un compte au moment de la demande, ou dès qu'il se
    # connecte avec l'email correspondant -- jamais requis pour déposer la demande elle-même.
    utilisateur = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="rattachements_habitations",
    )

    # Prénom séparé depuis le 11/11/2026. Avant, `nom_demandeur` portait l'identité entière et
    # le compte créé à l'acceptation était fabriqué en coupant cette chaîne au PREMIER espace
    # (voir RattachementHabitationViewSet.traiter) : « Jean Pierre Dupont » donnait le prénom
    # « Jean » et le patronyme « Pierre Dupont », sans que rien ne le signale.
    #
    # `blank=True` pour les lignes antérieures, qui n'ont jamais eu ce champ ; l'API l'exige à
    # la création (voir RattachementHabitationSerializer).
    prenom_demandeur = EncryptedTextField(max_length=255, blank=True)
    nom_demandeur = EncryptedTextField(max_length=255)
    email_demandeur = EncryptedEmailField()
    # Index aveugle : anti-doublon et rapprochement avec un compte.
    email_demandeur_bidx = models.CharField(max_length=64, null=True, blank=True, db_index=True)
    telephone_demandeur = EncryptedTextField(blank=True, null=True)

    type_lien = models.CharField(max_length=20, choices=TypeLienHabitation.choices)

    statut = models.CharField(
        max_length=20,
        choices=StatutRattachementHabitation.choices,
        default=StatutRattachementHabitation.EN_ATTENTE,
    )

    message = EncryptedTextField(
        blank=True, null=True,
        help_text="Complément fourni par le demandeur (justificatif à venir, précisions...).",
    )

    date_demande = models.DateTimeField(auto_now_add=True)

    traite_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="rattachements_habitations_traites",
    )
    date_traitement = models.DateTimeField(null=True, blank=True)
    motif_refus = EncryptedTextField(blank=True, null=True)

    # Justificatif optionnel (titre, bail, facture). Champ direct plutôt que Document, qui exige un
    # compte.
    justificatif = models.ImageField(
        upload_to=secure_document_path, max_length=255, null=True, blank=True,
        validators=[validate_image_file],
    )

    def save(self, *args, **kwargs):
        self.email_demandeur_bidx = blind_index(self.email_demandeur) if self.email_demandeur else None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.identite_demandeur} ({self.type_lien}) -> {self.habitation.adresse}"

    @property
    def identite_demandeur(self):
        """« Prénom Nom », ou le seul nom pour une demande antérieure au 11/11/2026.

        Existe pour que les quatre endroits qui affichent cette identité (journal, notification,
        deux emails) ne la recomposent pas chacun à leur façon — c'est ainsi qu'on finit avec un
        écran qui dit « Dupont » et un autre « Jean Dupont » pour la même demande."""
        return " ".join(part for part in ((self.prenom_demandeur or '').strip(),
                                          (self.nom_demandeur or '').strip()) if part)

    @property
    def noms_pour_compte(self):
        """(prénom, patronyme) pour le compte créé à l'acceptation.

        Le repli sur la découpe au premier espace ne sert QUE les demandes déposées avant le
        11/11/2026, qui n'ont pas de prénom séparé. Extrait ici pour être testable : il vivait
        en ligne dans la vue, où personne ne pouvait constater qu'il attribuait
        « Pierre Dupont » comme patronyme à un « Jean Pierre Dupont »."""
        prenom = (self.prenom_demandeur or '').strip()
        patronyme = (self.nom_demandeur or '').strip()
        if prenom:
            return prenom, patronyme
        parts = patronyme.split(' ', 1)
        if len(parts) > 1:
            return parts[0], parts[1]
        return '', patronyme

    @property
    def salutation_demandeur(self):
        """De quoi écrire « Bonjour … » : le prénom seul quand on l'a.

        Saluer quelqu'un par son patronyme est ce que faisaient ces emails faute de prénom
        séparé ; on garde ce repli pour les demandes qui n'en ont pas."""
        return (self.prenom_demandeur or '').strip() or (self.nom_demandeur or '').strip()


class ModuleDegatsCrise(EnvironmentScopedModel):
    """Activation du module « Estimation des dégâts » par une institution pour une crise
    (désactivé par défaut). zone restreint les bâtiments chargeables."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="modules_degats")

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="modules_degats_actives",
    )

    actif = models.BooleanField(default=True)

    zone = models.ForeignKey(
        Zone, on_delete=models.SET_NULL, null=True, blank=True, related_name="modules_degats",
        help_text="Zone où les points doivent être chargés -- vide = pas de restriction posée.",
    )

    active_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )

    date_activation = models.DateTimeField(auto_now_add=True)

    date_desactivation = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["crise", "institution"], name="uq_module_degats_crise_institution",
            )
        ]

    def __str__(self):
        return f"{self.institution.nom} — {self.crise.name} ({'actif' if self.actif else 'inactif'})"


# ══ Suivi du relogement des familles ═══════════════════════════════════════════════════════
#
# Demande de Sylvain du 12/11/2026 : « comme on a fait une page suivi hébergement des équipes,
# il me faudra une page, suivi hébergement des familles nécessitant un relogement [...] tout ce
# qui est nécessaire pour assurer le suivi de personnes ayant bénéficié d'un relogement suite à
# une crise. À terme, on devra pouvoir éditer des rapports [...] tant de familles relogées,
# tant de manières pérennes. »
#
# **Pourquoi DEUX tables et non une.** Un foyer sinistré passe presque toujours par plusieurs
# solutions successives : gymnase la première nuit, hôtel la semaine suivante, logement
# communal pour six mois, puis un bail. Écrire tout cela dans une seule ligne mise à jour en
# place détruit l'historique — or c'est précisément l'historique que le rapport demande : « tant
# de familles relogées DE MANIÈRE PÉRENNE » suppose de savoir distinguer le provisoire de ce qui
# a tenu. Le dossier porte donc le foyer et son parcours ; chaque hébergement est une ligne.
#
# **Rien en clair.** Le nom du référent, ses coordonnées, la composition du foyer et les notes
# d'accompagnement sont les données les plus sensibles de tout le produit : des personnes
# sinistrées, nommées, avec l'adresse où elles dorment. Tout ce qui est nominatif est en
# `EncryptedTextField`, comme le reste du domaine (voir DOCUMENTATION.md § 10.1).


class TypeSolutionRelogement(models.TextChoices):
    """Ce que vaut la solution dans le temps — la colonne qui fait le rapport.

    Trois valeurs, pas deux : l'intermédiaire existe pour de vrai (un logement communal prêté
    six mois pendant que l'assurance instruit), et le compter comme définitif ferait annoncer
    des familles relogées qui seront à la rue au printemps."""

    URGENCE = "URGENCE", "Hébergement d'urgence (quelques nuits)"
    TEMPORAIRE = "TEMPORAIRE", "Solution temporaire (quelques semaines)"
    INTERMEDIAIRE = "INTERMEDIAIRE", "Solution intermédiaire (plusieurs mois)"
    DEFINITIVE = "DEFINITIVE", "Solution définitive (retour ou relogement pérenne)"


class TitreOccupation(models.TextChoices):
    """À quel titre la famille occupe le logement : ce qui dit si elle peut en être sortie."""

    CENTRE = "CENTRE", "Centre d'hébergement collectif"
    HOTEL = "HOTEL", "Hôtel ou meublé payé par la collectivité"
    PROCHES = "PROCHES", "Hébergée par des proches"
    PRET = "PRET", "Prêt à titre gratuit"
    CONVENTION = "CONVENTION", "Convention d'occupation précaire"
    BAIL = "BAIL", "Bail (meublé, HLM, parc privé)"
    RETOUR = "RETOUR", "Retour au domicile d'origine"


class StatutDossierRelogement(models.TextChoices):
    EN_RECHERCHE = "EN_RECHERCHE", "Sans solution — en recherche"
    HEBERGE = "HEBERGE", "Hébergée"
    RELOGEE = "RELOGEE", "Relogée durablement"
    RETOUR_DOMICILE = "RETOUR_DOMICILE", "Retournée au domicile"
    CLOS_SANS_SUITE = "CLOS_SANS_SUITE", "Clos sans suite (perdue de vue, refus, départ)"


class DossierRelogement(EnvironmentScopedModel):
    """Un foyer à reloger à la suite d'une crise, et son parcours.

    L'unité est le FOYER et non la personne : on reloge une famille, on ne la découpe pas. La
    composition (`nombre_adultes`, `nombre_enfants`) sert aux rapports — « 31 personnes » n'est
    pas « 12 familles », et les deux chiffres sont attendus."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    crise = models.ForeignKey(
        "Crisis", on_delete=models.CASCADE, related_name="dossiers_relogement",
    )
    #: Qui assure le suivi. La mairie le plus souvent, parfois l'association mandatée.
    institution = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="dossiers_relogement",
    )

    # ── Le foyer ────────────────────────────────────────────────────────────────────────
    # Chiffrés : des personnes sinistrées, nommées, avec l'endroit où elles dorment.
    nom_referent = EncryptedTextField(
        max_length=255,
        help_text="Nom de la personne référente du foyer, telle qu'on s'adresse à elle.",
    )
    telephone_referent = EncryptedTextField(max_length=50, blank=True, null=True)
    email_referent = EncryptedTextField(max_length=255, blank=True, null=True)

    nombre_adultes = models.PositiveSmallIntegerField(default=1)
    nombre_enfants = models.PositiveSmallIntegerField(default=0)
    #: Ce qui fait passer un dossier devant les autres, et qui conditionne le type de logement.
    personnes_vulnerables = models.BooleanField(
        default=False,
        help_text="Personne âgée, en situation de handicap, malade, femme enceinte, "
                   "nourrisson : à loger en priorité et pas n'importe où.",
    )
    animaux = models.BooleanField(
        default=False,
        help_text="Un foyer avec animaux est refusé par la plupart des hébergements : c'est "
                   "un critère de recherche, pas un détail.",
    )
    besoin_pmr = models.BooleanField(default=False)

    commune_origine_code = models.CharField(max_length=10, blank=True, default="")
    commune_origine_nom = models.CharField(max_length=255, blank=True, default="")

    # ── Rattachements, tous facultatifs ─────────────────────────────────────────────────
    # Un dossier de relogement naît souvent d'une demande d'aide ou d'un constat de dégâts ;
    # il peut aussi être ouvert à la main depuis un accueil physique, sans rien derrière.
    demande = models.ForeignKey(
        "Request", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="dossiers_relogement",
        help_text="Demande d'hébergement à l'origine du dossier, si elle existe.",
    )
    dossier = models.ForeignKey(
        "Dossier", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="dossiers_relogement",
    )
    habitation = models.ForeignKey(
        "Habitation", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="dossiers_relogement",
        help_text="Logement sinistré d'origine (module d'estimation des dégâts).",
    )

    statut = models.CharField(
        max_length=20, choices=StatutDossierRelogement.choices,
        default=StatutDossierRelogement.EN_RECHERCHE,
    )

    #: Notes d'accompagnement social. Chiffrées : c'est ce qu'il y a de plus intime dans un
    #: dossier de crise.
    accompagnement = EncryptedTextField(blank=True, null=True)

    date_ouverture = models.DateField(default=datetime.date.today)
    date_cloture = models.DateField(null=True, blank=True)

    cree_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date_creation"]

    def __str__(self) -> str:
        return f"Relogement {self.crise.name} — {self.nombre_personnes} personne(s)"

    @property
    def nombre_personnes(self) -> int:
        return (self.nombre_adultes or 0) + (self.nombre_enfants or 0)

    @property
    def solution_courante(self):
        """L'hébergement en cours, c'est-à-dire la dernière ligne non terminée.

        Pas « la plus récente » tout court : une solution close le mois dernier ne loge
        personne, et l'afficher comme courante ferait croire la famille à l'abri."""
        return self.solutions.filter(date_fin_effective__isnull=True).order_by(
            "-date_debut", "-date_creation").first()


class SolutionRelogement(EnvironmentScopedModel):
    """Un hébergement successif d'un foyer : où, à quel titre, de quand à quand.

    Une ligne par solution, jamais une mise à jour en place : le parcours d'un foyer EST
    l'information que le rapport de fin de crise demande."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    dossier_relogement = models.ForeignKey(
        DossierRelogement, on_delete=models.CASCADE, related_name="solutions",
    )

    type_solution = models.CharField(max_length=20, choices=TypeSolutionRelogement.choices)
    titre_occupation = models.CharField(max_length=20, choices=TitreOccupation.choices)

    # ── Où ──────────────────────────────────────────────────────────────────────────────
    # Trois origines possibles, toutes facultatives : un centre du dispositif, une offre
    # d'hébergement reçue, ou rien de tout cela (un hôtel réservé au téléphone).
    point = models.ForeignKey(
        "PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="solutions_relogement",
        help_text="Centre d'hébergement du dispositif.",
    )
    offre = models.ForeignKey(
        "Offer", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="solutions_relogement",
        help_text="Offre d'hébergement retenue pour ce foyer.",
    )
    #: Chiffrée : c'est l'adresse où dort une famille sinistrée.
    adresse = EncryptedTextField(blank=True, null=True)
    commune_code = models.CharField(max_length=10, blank=True, default="")
    commune_nom = models.CharField(max_length=255, blank=True, default="")
    #: Qui héberge, quand ce n'est ni un centre ni une offre enregistrée (un hôtel, un bailleur
    #: social, un particulier venu au guichet).
    hebergeur = EncryptedTextField(max_length=255, blank=True, null=True)
    hebergeur_contact = EncryptedTextField(max_length=255, blank=True, null=True)

    # ── Quand ───────────────────────────────────────────────────────────────────────────
    date_debut = models.DateField()
    #: Terme prévu du prêt, de la convention ou du bail. C'est LA date qui fait le suivi :
    #: sans elle, « arrive à son terme » ne peut pas se calculer, et on découvre la sortie le
    #: jour où la famille appelle.
    date_fin_prevue = models.DateField(null=True, blank=True)
    date_fin_effective = models.DateField(null=True, blank=True)
    motif_fin = EncryptedTextField(max_length=255, blank=True, default="")

    # ── Combien ─────────────────────────────────────────────────────────────────────────
    loyer_mensuel = models.PositiveIntegerField(
        null=True, blank=True, help_text="Euros par mois, entier (même convention que "
                                          "HebergementDetailsMixin.loyer_montant_*).")
    reste_a_charge = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Ce que paie réellement la famille, une fois les aides déduites.")
    prise_en_charge_par = EncryptedTextField(
        max_length=255, blank=True, default="",
        help_text="Qui paie le reste : commune, CCAS, assurance, association…")

    commentaire = EncryptedTextField(blank=True, null=True)

    cree_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_debut", "-date_creation"]

    def __str__(self) -> str:
        return f"{self.get_type_solution_display()} du {self.date_debut}"

    @property
    def en_cours(self) -> bool:
        return self.date_fin_effective is None

    @property
    def jours_restants(self):
        """Jours avant le terme PRÉVU, ou None si aucun terme n'est posé.

        Négatif quand le terme est dépassé sans que la sortie ait été enregistrée : c'est un
        cas réel et c'est le plus urgent de tous — personne ne sait où en est cette famille."""
        if self.date_fin_effective is not None or self.date_fin_prevue is None:
            return None
        return (self.date_fin_prevue - datetime.date.today()).days
