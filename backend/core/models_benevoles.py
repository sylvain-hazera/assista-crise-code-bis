# Bénévoles : qualifications, fiches, campagnes de disponibilité, engagements, adhésion.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.contrib.gis.db import models as gis_models
from django.db import models
from django.contrib.postgres.fields import ArrayField
from .validators import validate_identity_document_file
from .crypto_fields import EncryptedTextField, EncryptedJSONField
from .file_crypto import get_encrypted_file_storage
from .coffre import get_coffre_file_storage
from .models_base import EnvironmentScopedModel, Creneau, secure_document_path, _jeton_invitation
from .models_comptes import User
from .models_crises import Crisis
from .models_institutions import EchelonIntervention, Institution


class StatutQualification(models.TextChoices):
    """État d'instruction d'une qualification.

    DECLAREE est le défaut, et le mot compte : tant que l'encadrement ne s'est pas prononcé,
    la qualification est une affirmation de son titulaire. La confondre avec VERIFIEE ferait
    envoyer en intervention quelqu'un sur la foi d'une case qu'il a cochée lui-même."""

    DECLAREE = "DECLAREE", "Déclarée par le membre"
    VERIFIEE = "VERIFIEE", "Vérifiée par l'encadrement"
    REFUSEE = "REFUSEE", "Refusée"


class PieceIdentiteReserve(EnvironmentScopedModel):
    """Permis ou pièce d'identité d'un candidat à une réserve en marque blanche (exigence
    d'assurance du partenaire). Fichier scellé pour le coffre (core/coffre.py, 05/12/2026) : seul
    le coffre rend la clé d'un fichier, sous plafond, dans un `coffre.contexte`. Les fichiers
    antérieurs, chiffrés par FILE_ENCRYPTION_KEY (core/file_crypto.py), se relisent encore. Préfixe documents/ bloqué par proxy/nginx.conf : ne pas le changer
    sans ajouter le blocage correspondant."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="pieces_identite_reserve")

    permis_recto = models.FileField(
        storage=get_coffre_file_storage, upload_to=secure_document_path, max_length=255,
        null=True, blank=True, validators=[validate_identity_document_file],
    )
    permis_verso = models.FileField(
        storage=get_coffre_file_storage, upload_to=secure_document_path, max_length=255,
        null=True, blank=True, validators=[validate_identity_document_file],
    )

    date_depot = models.DateTimeField(auto_now_add=True)

    # ── VÉRIFIER PUIS DÉTRUIRE (13/11/2026) ────────────────────────────────────────────
    #
    # Ce modèle gardait le permis indéfiniment : rien ne le validait, rien ne le supprimait,
    # et la seule date portée était celle du dépôt. C'était l'inverse exact de la politique de
    # conservation du projet (core/conservation_pieces.py, régime VERIFIER_DETRUIRE) sur la
    # pièce qui en est l'exemple même.
    #
    # Désormais : on consigne QUI a vérifié, QUAND, et jusqu'à quand la pièce était valable —
    # puis on détruit les images. C'est cette trace, et non la photo du permis, qui prouve que
    # le contrôle a eu lieu. Le numéro du permis n'est jamais saisi : il est aussi identifiant
    # que la copie.
    statut = models.CharField(
        max_length=12, choices=StatutQualification.choices,
        default=StatutQualification.DECLAREE,
    )
    verifie_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="pieces_identite_verifiees",
    )
    verifie_le = models.DateTimeField(null=True, blank=True)
    valable_jusqu_au = models.DateField(
        null=True, blank=True,
        help_text="Date de fin de validité relevée sur la pièce au moment du contrôle. "
                  "Permet de redemander une pièce à jour sans en avoir gardé la copie.",
    )
    motif_refus = EncryptedTextField(
        blank=True,
        help_text="Obligatoire au refus : la personne doit savoir quoi corriger.",
    )
    piece_detruite_le = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Pièce identité réserve — {self.utilisateur}"


class LieuDeDepart(models.TextChoices):
    """D'où part et où rentre la personne. Quelqu'un « en déplacement sur site » — logé sur
    place pour plusieurs jours — part de son hébergement et y rentre, pas de chez lui : c'est
    ce trajet-là que compte sa journée."""
    DOMICILE = "DOMICILE", "Domicile"
    HEBERGEMENT = "HEBERGEMENT", "Point d'hébergement (en déplacement sur site)"


class VehiculeBenevole(models.TextChoices):
    """Le véhicule d'un déplacement : c'est lui qui fixe le tarif kilométrique de l'association."""
    VOITURE = "VOITURE", "Voiture"
    DEUX_ROUES = "DEUX_ROUES", "Moto, scooter"
    AUCUN = "AUCUN", "Sans véhicule personnel"


class SourceEngagement(models.TextChoices):
    DECLARE = "DECLARE", "Déclaré par la personne"
    PLANNING = "PLANNING", "Pointé par le bureau (manifestation)"


class VehiculePersonnel(models.Model):
    """Le véhicule qu'un bénévole déclare une fois pour son relevé kilométrique (28/11/2026) :
    libellé, immatriculation et puissance fiscale figurent sur le relevé imprimable, et la
    puissance peut fixer le tarif (barème par puissance de l'association). Tout est chiffré ;
    la puissance est lue en Python. Un véhicule qui a servi n'est pas supprimé : il est retiré."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="vehicules_personnels")
    genre = models.CharField(max_length=12, choices=[(VehiculeBenevole.VOITURE, "Voiture"),
                                                     (VehiculeBenevole.DEUX_ROUES, "Moto, scooter")],
                             default=VehiculeBenevole.VOITURE)
    libelle = EncryptedTextField(max_length=80, blank=True, default="")
    immatriculation = EncryptedTextField(max_length=20, blank=True, default="")
    puissance_cv = EncryptedTextField(max_length=4, blank=True, default="")
    actif = models.BooleanField(default=True)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["cree_le"]

    def puissance(self):
        try:
            return int(str(self.puissance_cv or "").strip())
        except ValueError:
            return None

    @property
    def designation(self) -> str:
        morceaux = [self.libelle or self.get_genre_display()]
        if self.immatriculation:
            morceaux.append(self.immatriculation)
        if self.puissance():
            morceaux.append(f"{self.puissance()} CV")
        return " · ".join(morceaux)


class EngagementPersonnel(EnvironmentScopedModel):
    """« Je pars », « je rentre » pour le personnel municipal et les membres d'association
    (17/11/2026) : le temps qu'une personne a réellement passé sur une crise, d'après ce
    qu'elle déclare elle-même. Le pendant, pour les membres d'équipe, de ce que
    `EngagementRessource` fait pour une ressource proposée par une offre.

    Une personne n'a qu'un engagement ouvert à la fois : on ne part pas deux fois sans être
    rentré. `institution` dit au nom de qui elle est partie — celle de son équipe, sinon la
    sienne — et c'est elle qui relit le relevé."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="engagements_personnels")
    # Une crise OU une manifestation d'association (26/11/2026, FCBA 33 : « suivi des heures et
    # des kilomètres » hors crise). Exactement l'un des deux : contrainte en bas.
    crise = models.ForeignKey(Crisis, on_delete=models.CASCADE, null=True, blank=True, related_name="engagements_personnels")
    manifestation = models.ForeignKey(
        "Manifestation", on_delete=models.CASCADE, null=True, blank=True, related_name="engagements_personnels")
    equipe = models.ForeignKey(
        "Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="engagements_personnels")
    institution = models.ForeignKey(
        "Institution", on_delete=models.SET_NULL, null=True, blank=True, related_name="engagements_personnels")
    parti_le = models.DateTimeField()
    rentre_le = models.DateTimeField(null=True, blank=True)
    depart_de = models.CharField(max_length=12, choices=LieuDeDepart.choices, default=LieuDeDepart.DOMICILE)
    retour_a = models.CharField(max_length=12, choices=LieuDeDepart.choices, blank=True, default="")
    #: Nom du logement quand la personne est hébergée sur site (centre ou offre de logement).
    hebergement = EncryptedTextField(max_length=200, blank=True, default="")
    # Vrai dès qu'une heure a été saisie ou corrigée à la main par la personne, après coup :
    # le relevé distingue ce qui a été déclaré sur le moment de ce qui a été complété.
    saisie_manuelle = models.BooleanField(default=False)
    modifie_le = models.DateTimeField(null=True, blank=True)
    # Le chef d'équipe relit et valide ; il ne corrige pas à la place de la personne. Une
    # ligne validée ne se modifie plus. `remarque_chef` : ce qu'il demande de revoir.
    valide_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="engagements_personnels_valides")
    valide_le = models.DateTimeField(null=True, blank=True)
    remarque_chef = EncryptedTextField(blank=True, default="")
    # Kilomètres aller-retour déclarés par la personne (26/11/2026). Chiffré comme toute saisie :
    # nombre en texte, totalisé en Python (core/benevolat.py), jamais par SQL.
    kilometres = EncryptedTextField(blank=True, default="")
    vehicule = models.CharField(max_length=12, choices=VehiculeBenevole.choices, default=VehiculeBenevole.AUCUN)
    #: DECLARE : « je pars / je rentre » ou saisi à la main ; PLANNING : né du pointage d'une manifestation.
    source = models.CharField(max_length=10, choices=SourceEngagement.choices, default=SourceEngagement.DECLARE)
    # Relevé kilométrique (28/11/2026) : le trajet, son motif, le véhicule déclaré et ses
    # compteurs. Quand les deux compteurs sont saisis, les kilomètres en sont la différence.
    vehicule_personnel = models.ForeignKey(
        VehiculePersonnel, on_delete=models.SET_NULL, null=True, blank=True, related_name="engagements")
    lieu_depart = EncryptedTextField(max_length=200, blank=True, default="")
    lieu_arrivee = EncryptedTextField(max_length=200, blank=True, default="")
    motif = EncryptedTextField(max_length=300, blank=True, default="")
    aller_retour = models.BooleanField(default=True)
    compteur_depart = EncryptedTextField(max_length=10, blank=True, default="")
    compteur_arrivee = EncryptedTextField(max_length=10, blank=True, default="")

    class Meta:
        ordering = ["-parti_le"]
        constraints = [
            models.UniqueConstraint(
                fields=["utilisateur", "environment"], condition=models.Q(rentre_le__isnull=True),
                name="uq_engagement_personnel_un_seul_ouvert"),
            models.CheckConstraint(
                condition=(models.Q(crise__isnull=False, manifestation__isnull=True)
                           | models.Q(crise__isnull=True, manifestation__isnull=False)),
                name="ck_engagement_personnel_crise_ou_manifestation"),
        ]

    @property
    def objet_nom(self) -> str:
        """Le nom de ce sur quoi la personne est partie : la crise, ou la manifestation."""
        if self.crise_id:
            return self.crise.name
        return self.manifestation.titre if self.manifestation_id else ""

    def kilometres_nombre(self) -> float:
        try:
            return max(0.0, float(str(self.kilometres or "0").replace(",", ".")))
        except ValueError:
            return 0.0

    @property
    def duree(self):
        if self.rentre_le is None or self.rentre_le < self.parti_le:
            return None
        return self.rentre_le - self.parti_le


class NatureFraisDeplacement(models.TextChoices):
    PEAGE = "PEAGE", "Péage"
    STATIONNEMENT = "STATIONNEMENT", "Stationnement"
    #: Une pièce sans montant (28/11/2026) : photo du tableau de bord, ou toute autre preuve.
    AUTRE = "AUTRE", "Autre justificatif"


class FraisDeplacement(models.Model):
    """Un péage ou un stationnement d'un déplacement du relevé (28/11/2026), avec son ticket.
    Même protection que les autres justificatifs : chiffré au repos, sous `documents/` (bloqué
    par le proxy), rendu seulement par une action qui contrôle les droits."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    engagement = models.ForeignKey(EngagementPersonnel, on_delete=models.CASCADE, related_name="frais")
    nature = models.CharField(max_length=14, choices=NatureFraisDeplacement.choices)
    montant = EncryptedTextField(max_length=12, default="0")
    justificatif = models.FileField(
        storage=get_encrypted_file_storage, upload_to=secure_document_path, max_length=255,
        null=True, blank=True, validators=[validate_identity_document_file])
    justificatif_nom = EncryptedTextField(max_length=255, blank=True, default="")
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["cree_le"]

    def montant_nombre(self) -> float:
        try:
            return max(0.0, float(str(self.montant or "0").replace(",", ".")))
        except ValueError:
            return 0.0

class Qualification(models.Model):
    """Catalogue partagé des qualifications d'un intervenant : PSC1, PSE1/2, radio, permis,
    CACES…

    Distinct de `Competence`, et ce n'est pas un doublon : une compétence dit ce que
    l'association sait faire et se rattache à une équipe sur une crise
    (`AffectationCompetence`) ; une qualification est un TITRE détenu par une personne, avec
    une date d'obtention et surtout une date de péremption. Pour une association agréée de
    sécurité civile, cette péremption est le cœur du suivi : un PSE1 expiré vaut un PSE1
    absent, et c'est le genre de chose qu'on découvre le jour de la mobilisation si personne ne
    l'a suivi.

    Catalogue partagé et extensible comme `Competence` / `RisqueMajeurType` : toute institution
    ajoute une entrée réutilisable par les autres, et les entrées retirées sont masquées
    (`actif=False`), jamais supprimées — un titre déjà attribué doit rester lisible."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    nom = models.CharField(max_length=120, unique=True)

    description = models.TextField(blank=True, null=True)

    # CE QUI DÉCIDE DE LA DESTRUCTION DU FICHIER (13/11/2026). Clé d'une ligne de
    # core/conservation_pieces.py : régime, durée, base légale et « pourquoi », affichés sur la
    # page de dépôt comme sur la page de validation. Une pièce du régime « vérifier puis
    # détruire » (permis, pièce d'identité) voit son justificatif supprimé dès qu'une décision
    # est prise — voir core/pieces_conformite.py.
    #
    # Pas de `choices=` : la table vit en Python et évolue sans migration, et une clé inconnue
    # retombe sur la catégorie par défaut plutôt que de bloquer une entrée de catalogue créée
    # par une institution.
    categorie_piece = models.CharField(
        max_length=32, blank=True, default="SECOURISME",
        help_text="Catégorie de conservation (voir core/conservation_pieces.py) : elle "
                  "décide si le justificatif est détruit après validation.",
    )

    # Durée de validité habituelle, pour préremplir l'échéance à la saisie. Null = sans
    # péremption (un permis de conduire, un diplôme). Jamais appliquée de force : c'est la date
    # portée par le titre réel qui fait foi, pas notre calcul.
    validite_mois = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Durée de validité en mois, pour préremplir l'échéance. Vide = sans "
                  "péremption.",
    )

    actif = models.BooleanField(default=True)

    #: Ce que ce titre vaut aussi (16/12/2026) : un PSE2 vaut un PSE1, un permis C vaut un
    #: permis B. Transitif (PSE2 ⊃ PSE1 ⊃ PSC1), lu par core/qualifications_incluses.py. Un titre
    #: périmé n'inclut plus rien : l'inclusion suit les dates du titre détenu.
    inclut = models.ManyToManyField(
        "self", symmetrical=False, blank=True, related_name="inclus_dans",
        help_text="Les titres que celui-ci vaut aussi.",
    )

    class Meta:
        ordering = ["nom"]

    def __str__(self):
        return self.nom


class SituationProfessionnelle(models.TextChoices):
    """Situation déclarée par un bénévole. Reprend les valeurs du formulaire d'adhésion des
    Casques Jaunes, qui sont celles que les gens ont déjà remplies."""

    SALARIE = "SALARIE", "Salarié(e)"
    RETRAITE = "RETRAITE", "Retraité(e)"
    INDEPENDANT = "INDEPENDANT", "Chef(fe) d'entreprise, artisan, profession libérale"
    FONCTIONNAIRE = "FONCTIONNAIRE", "Fonctionnaire"
    ETUDIANT = "ETUDIANT", "Étudiant(e)"
    RECHERCHE_EMPLOI = "RECHERCHE_EMPLOI", "En recherche d'emploi"
    AUTRE = "AUTRE", "Autre"


class FrequenceEngagement(models.TextChoices):
    """Volume d'engagement annoncé à l'adhésion. **Ce n'est PAS une disponibilité.**

    Renommé le 11/11/2026 : s'appeler « disponibilité » en faisait un second moteur apparent à
    côté de `DisponibiliteOperationnelle`, qui est le seul interrogé pour constituer une équipe.
    Deux notions se ressemblaient donc sans jamais se parler — exactement la confusion qui fait
    mobiliser sur la mauvaise source.

    La différence est de nature, pas de précision : « environ 10 jours par an » ne dit RIEN du
    5 novembre. On ne peut donc pas la convertir en déclarations datées sans inventer des
    dates, et elle ne peut pas servir à armer une garde. Elle sert à autre chose, qui compte
    aussi : dimensionner l'effectif mobilisable sur l'année, et savoir à qui l'on peut demander
    souvent.

    Les libellés sont ceux du formulaire d'adhésion : les reformuler rendrait incomparables les
    réponses déjà collectées."""

    OCCASIONNELLE = "OCCASIONNELLE", "Occasionnelle (moins de 5 jours par an)"
    REGULIERE = "REGULIERE", "Régulière (environ 10 jours par an)"
    FREQUENTE = "FREQUENTE", "Fréquente (plus de 10 jours par an)"


class FicheBenevole(EnvironmentScopedModel):
    """Fiche d'un bénévole d'association : ce qui permet de le joindre et de le mobiliser.

    **Alignée sur le modèle des RESSOURCES** (`Offer`, `Habitation`) et non inventée : une
    adresse texte, un point géocodé, et le secteur dénormalisé (commune, EPCI, département,
    région). C'est ce qui fait qu'un bénévole se cherche et se filtre comme une offre d'aide ou
    une habitation — « une ressource particulière, qui se trouve être membre de l'association »
    (décision du 11/11/2026).

    Conséquence directe et voulue : **le département d'affectation vient du GÉOCODAGE**, pas
    d'un préfixe de code postal. Un code postal n'est pas un code commune — la Corse partage
    `20xxx` entre 2A et 2B, l'outre-mer demande trois chiffres — alors que `commune_code` donne
    le département de façon exacte par `commune_secteur_codes`. La dérivation par code postal
    (`core/departements.py`) ne sert plus que de repli quand le géocodage échoue.

    **Rattachée à l'UTILISATEUR et non au rattachement associatif**, exactement pour la raison
    déjà écrite sur `QualificationMembre` : une adresse et une date de naissance appartiennent à
    la personne, pas à l'association. Quelqu'un membre de deux AASC a une seule adresse, et la
    saisir deux fois ferait diverger les deux copies.

    Qui la voit : la hiérarchie du bénévole, par le même filtre que les comptes (voir
    core/visibilite_membres.py). Les champs personnels sont chiffrés au repos — règle du
    projet, on ne stocke rien en clair.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    utilisateur = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="fiche_benevole",
    )

    # ── Adresse, alignée sur Habitation/Offer ────────────────────────────────────────────
    adresse = EncryptedTextField(blank=True)
    code_postal = EncryptedTextField(blank=True)
    ville = EncryptedTextField(max_length=255, blank=True)

    location = gis_models.PointField(srid=4326, null=True, blank=True)
    ban_id = models.CharField(
        max_length=50, blank=True,
        help_text="Identifiant BAN de l'adresse, pour rafraîchissement et déduplication "
                   "ultérieurs (même usage que Habitation.ban_id).",
    )

    # Secteur dénormalisé, posé une fois depuis commune_code (voir commune_secteur_codes) —
    # même motif qu'Offer : éviter une jointure sur Commune à chaque lecture.
    commune_code = models.CharField(max_length=10, blank=True, null=True, db_index=True)
    epci_code = models.CharField(max_length=10, blank=True, null=True, db_index=True)
    departement_code = models.CharField(max_length=3, blank=True, null=True, db_index=True)
    region_code = models.CharField(max_length=3, blank=True, null=True, db_index=True)

    # ── Ce que la personne a déclaré en adhérant ─────────────────────────────────────────
    date_naissance = models.DateField(
        null=True, blank=True,
        help_text="Déclarée à l'adhésion. Sert à vérifier la majorité et à instruire une "
                   "candidature ; jamais affichée dans les listes.",
    )
    metier = EncryptedTextField(
        blank=True,
        help_text="Métier ou formation déclarés. C'est ce qui permet de chercher un "
                   "électricien ou une infirmière parmi les membres.",
    )
    situation = models.CharField(
        max_length=20, choices=SituationProfessionnelle.choices, blank=True,
    )
    # JAMAIS lu par la constitution d'équipe : la seule source de disponibilité est
    # `DisponibiliteOperationnelle` (voir FrequenceEngagement et MesDisponibilitesView).
    frequence_engagement = models.CharField(
        max_length=20, choices=FrequenceEngagement.choices, blank=True,
        help_text="Volume d'engagement annoncé à l'adhésion. N'est pas une disponibilité : "
                   "les disponibilités datées vivent dans DisponibiliteOperationnelle.",
    )
    # Ce que la personne a écrit en s'inscrivant : une motivation, une contrainte, un souhait
    # de territoire. Chiffré — c'est un texte libre où les gens parlent d'eux.
    message = EncryptedTextField(blank=True)

    # Déclaratif, jamais une preuve : une qualification vérifiée vit dans QualificationMembre,
    # avec ses dates et sa pièce justificative. Les confondre ferait passer une case cochée à
    # l'inscription pour un diplôme contrôlé par le bureau.
    diplome_premier_secours = models.BooleanField(
        default=False,
        help_text="Déclaré par la personne à l'adhésion. Une qualification VÉRIFIÉE se saisit "
                   "dans QualificationMembre, avec ses dates et son justificatif.",
    )

    date_adhesion = models.DateField(
        null=True, blank=True,
        help_text="Date d'adhésion déclarée par le fichier d'origine, quand elle est connue.",
    )

    # Ce que la personne sait faire, dans le MÊME arbre que « Proposer mon aide » (catalogue
    # Competence, thèmes et sous-thèmes) — 21/11/2026. Avant, un membre n'avait nulle part où
    # le dire : sa ressource n'avait aucune compétence, et une campagne filtrée sur une
    # compétence ne trouvait aucun membre. Recopié sur la ressource de chaque association
    # (core/fiches_benevoles.py::ressource_du_benevole), qui est ce que lisent le ciblage et la
    # constitution d'équipe.
    competences = models.ManyToManyField(
        "Competence", blank=True, related_name="fiches_benevoles",
        help_text="Compétences déclarées par la personne (catalogue partagé avec les offres).",
    )

    # Posée par la page de complétion : tant qu'elle est nulle, la personne n'a pas relu sa
    # fiche, et l'écran le lui redemande à la connexion.
    completee_le = models.DateTimeField(null=True, blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)
    date_modification = models.DateTimeField(auto_now=True)

    @property
    def est_complete(self):
        """Ce qu'on considère comme une fiche exploitable : de quoi joindre la personne et
        savoir où elle est. Le reste est utile mais n'empêche pas de la mobiliser.

        **La fréquence d'engagement n'en fait plus partie** (11/11/2026, avec le passage au
        moteur unique) : elle dit un volume annuel, pas une capacité à être mobilisé. Une
        fiche sans elle reste parfaitement exploitable — on sait qui joindre et où. Ce qui
        dit « est-il disponible le 5 novembre » est ailleurs, dans
        `DisponibiliteOperationnelle`.

        Au passage, cette propriété lisait encore `self.disponibilite` après le renommage :
        l'`AttributeError` était avalée par DRF, qui retirait silencieusement `est_complete`
        de la réponse. L'écran ne voyait donc plus jamais « fiche à compléter ». Trouvé par un
        test, pas à l'œil."""
        return bool(self.adresse and self.commune_code)

    def __str__(self):
        return f"Fiche de {self.utilisateur.email}"


class QualificationMembre(EnvironmentScopedModel):
    """Qualification détenue par une personne, avec ses dates.

    Rattachée à l'UTILISATEUR et non à son rattachement associatif : un PSC1 appartient à la
    personne, pas à l'association. Quelqu'un membre de deux AASC détient un seul PSC1, et le
    bureau de chacune le voit — sans quoi la même attestation serait saisie deux fois et les
    deux copies divergeraient."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="qualifications",
    )

    qualification = models.ForeignKey(
        Qualification, on_delete=models.PROTECT, related_name="detenteurs",
    )

    date_obtention = models.DateField(null=True, blank=True)

    # Le champ qui justifie tout ce modèle. Null = sans péremption (voir
    # Qualification.validite_mois).
    date_expiration = models.DateField(null=True, blank=True)

    organisme = EncryptedTextField(
        max_length=160, blank=True, null=True,
        help_text="Organisme ayant délivré le titre.",
    )

    commentaire = EncryptedTextField(blank=True, null=True)

    # Qui l'a saisie : une qualification affirmée par le bureau n'a pas le même poids qu'une
    # ligne déclarée par l'intéressé, et il faut pouvoir le distinguer sans interroger les logs.
    # ── JUSTIFICATIF ET VÉRIFICATION (11/11/2026) ───────────────────────────────────────
    #
    # Le membre dépose lui-même sa pièce ; l'encadrement la consulte et la valide. Avant, une
    # qualification se saisissait à la main par le bureau, sur la foi d'une attestation vue
    # ailleurs : rien ne restait dans l'application, et une qualification « vérifiée » ne
    # l'était que dans le souvenir de celui qui l'avait saisie.
    #
    # MÊME PROTECTION QUE LES PIÈCES D'IDENTITÉ (voir PieceIdentiteReserve) : chiffré au repos
    # par `get_encrypted_file_storage` (core/file_crypto.py), rangé sous le préfixe
    # `documents/` que proxy/nginx.conf bloque — ne pas changer ce préfixe sans ajouter le
    # blocage correspondant — et jamais servi comme URL /media/ directe : seule une action
    # dédiée le rend, après contrôle des droits.
    justificatif = models.FileField(
        storage=get_encrypted_file_storage, upload_to=secure_document_path, max_length=255,
        null=True, blank=True, validators=[validate_identity_document_file],
        help_text="Attestation, diplôme ou permis. Chiffré au repos, jamais accessible par "
                   "URL directe.",
    )
    justificatif_nom = EncryptedTextField(
        max_length=255, blank=True,
        help_text="Nom du fichier tel que déposé. Le nom réel est un UUID : sans cela, "
                   "l'écran afficherait « a3f2…pdf » au lieu de « PSC1-2024.pdf ».",
    )
    justificatif_depose_le = models.DateTimeField(null=True, blank=True)

    # LA TRACE QUI SURVIT AU FICHIER (13/11/2026). Renseignée quand le justificatif a été
    # détruit — après décision pour une pièce qui se vérifie sans se conserver, ou faute de
    # décision sous 30 jours. Sans ce champ, une pièce détruite serait indiscernable d'une
    # pièce jamais déposée, et l'écran dirait « aucune pièce » là où il faut dire « vérifiée,
    # puis détruite comme prévu ».
    piece_detruite_le = models.DateTimeField(null=True, blank=True)

    statut = models.CharField(
        max_length=12, choices=StatutQualification.choices,
        default=StatutQualification.DECLAREE,
        help_text="DÉCLARÉE tant que l'encadrement ne s'est pas prononcé. Une qualification "
                   "déclarée n'est PAS une qualification vérifiée.",
    )
    verifie_par = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="qualifications_verifiees",
    )
    verifie_le = models.DateTimeField(null=True, blank=True)
    motif_refus = EncryptedTextField(
        blank=True,
        help_text="Obligatoire au refus : le membre doit savoir quoi corriger pour redéposer.",
    )

    saisie_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="qualifications_saisies",
    )

    date_creation = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["qualification__nom"]
        constraints = [
            models.UniqueConstraint(
                fields=["utilisateur", "qualification", "environment"],
                name="uq_qualification_par_personne",
            ),
        ]

    def __str__(self):
        return f"{self.qualification} — {self.utilisateur}"

    @property
    def expiree(self):
        """Vrai quand le titre est périmé. Un titre sans date d'expiration ne périme jamais."""
        from django.utils import timezone

        if self.date_expiration is None:
            return False
        return self.date_expiration < timezone.localdate()

    def jours_avant_expiration(self):
        """Jours restants, négatif si déjà périmé, None si sans péremption. Sert l'alerte avant
        échéance : prévenir après coup ne sert à rien, le titre est déjà invalide."""
        from django.utils import timezone

        if self.date_expiration is None:
            return None
        return (self.date_expiration - timezone.localdate()).days


class InvitationAssociation(EnvironmentScopedModel):
    """Lien d'invitation d'une association : qui s'inscrit par là demande à la rejoindre.

    Raison d'être : une AASC recrute avec des adresses personnelles (gmail, hotmail), donc le
    mécanisme de rattachement par domaine email des mairies (InstitutionDomaine) ne marchera
    jamais pour elle. Et faire SAISIR le nom de l'association est ce qui fabriquait des
    associations fantômes (voir attach_secours_user_to_institution). Un lien fait CHOISIR sans
    rien taper, et laisse une trace de qui a recruté qui.

    Le lien n'accorde rien par lui-même : il pose une candidature, que le bureau instruit
    (voir CandidatureAssociation). Quelqu'un qui devine un jeton n'obtient donc pas un accès,
    seulement une demande de plus à examiner."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="invitations",
    )

    # Chiffré ; retrouvé par son empreinte exacte (`jeton_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    jeton = EncryptedTextField(max_length=64, default=_jeton_invitation, editable=False)
    jeton_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)

    libelle = EncryptedTextField(
        max_length=160, blank=True, null=True,
        help_text="À quoi sert ce lien (ex: « Forum des associations 2026 ») — permet de "
                  "savoir d'où viennent les candidatures.",
    )

    cree_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="invitations_creees",
    )

    # Un lien qui traîne indéfiniment sur un site public finit par être partagé n'importe où :
    # une échéance est la seule chose qui le referme sans intervention.
    date_expiration = models.DateField(null=True, blank=True)

    actif = models.BooleanField(default=True)

    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_creation"]

    def __str__(self):
        return f"Invitation {self.institution} ({self.libelle or self.jeton[:8]})"

    @property
    def utilisable(self):
        from django.utils import timezone

        if not self.actif:
            return False
        if self.date_expiration and self.date_expiration < timezone.localdate():
            return False
        return self.institution.actif


class CandidatureAssociation(EnvironmentScopedModel):
    """Candidature d'une personne à une association, et son instruction par le bureau.

    Le circuit tel que l'association le pratique : demande reçue, prise en charge par quelqu'un
    du bureau, pièces et qualifications vérifiées, puis acceptée — ou refusée, car un
    recrutement peut aussi se conclure par un non et l'omettre obligerait à laisser des
    dossiers ouverts indéfiniment.

    Distinct de l'approbation de compte (`approve_account`), qui est la porte de la
    PLATEFORME : ici c'est l'association qui décide de ses membres. Accepter une candidature
    fait les deux d'un geste — le compte est activé et le rattachement posé — parce que
    demander au bureau de valider deux fois la même personne dans deux écrans différents
    produirait des comptes acceptés mais non rattachés, ce qu'on a déjà observé."""

    class Etape(models.TextChoices):
        DEMANDE = "DEMANDE", "Demande reçue"
        PRISE_EN_CHARGE = "PRISE_EN_CHARGE", "Prise en charge"
        VERIFICATION = "VERIFICATION", "Pièces et qualifications vérifiées"
        ACCEPTE = "ACCEPTE", "Accepté"
        REFUSE = "REFUSE", "Refusé"

    # Ordre du circuit. REFUSE n'y figure pas : il se prononce depuis n'importe quelle étape
    # non terminale, ce n'est pas une progression.
    ORDRE_ETAPES = [Etape.DEMANDE, Etape.PRISE_EN_CHARGE, Etape.VERIFICATION, Etape.ACCEPTE]
    ETAPES_TERMINALES = {Etape.ACCEPTE, Etape.REFUSE}

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="candidatures",
    )

    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="candidatures",
    )

    etape = models.CharField(max_length=16, choices=Etape.choices, default=Etape.DEMANDE)

    # D'où vient la candidature : un lien d'invitation nommé dit quelle action de recrutement a
    # porté. Null = demande spontanée.
    invitation = models.ForeignKey(
        InvitationAssociation, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="candidatures",
    )

    # Qui instruit le dossier. Nommément, et pas seulement « le bureau » : une candidature dont
    # personne ne se sent responsable est une candidature qui dort.
    pris_en_charge_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="candidatures_instruites",
    )

    message_candidat = EncryptedTextField(
        blank=True, null=True,
        help_text="Ce que la personne a écrit en demandant à rejoindre l'association.",
    )

    commentaire_bureau = EncryptedTextField(blank=True, null=True)

    # Dire pourquoi : un refus sans motif se represente à l'identique six mois plus tard.
    motif_refus = EncryptedTextField(blank=True, null=True)

    date_demande = models.DateTimeField(auto_now_add=True)
    date_prise_en_charge = models.DateTimeField(null=True, blank=True)
    date_decision = models.DateTimeField(null=True, blank=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date_demande"]
        constraints = [
            # Une seule candidature EN COURS par personne et par association : deux dossiers
            # ouverts pour la même personne feraient instruire deux fois, et accepter deux
            # fois. Une candidature refusée n'empêche pas d'en redéposer une plus tard.
            models.UniqueConstraint(
                fields=["institution", "utilisateur", "environment"],
                condition=models.Q(etape__in=["DEMANDE", "PRISE_EN_CHARGE", "VERIFICATION"]),
                name="uq_candidature_en_cours",
            ),
        ]

    def __str__(self):
        return f"{self.utilisateur} → {self.institution} ({self.get_etape_display()})"

    @property
    def terminee(self):
        return self.etape in self.ETAPES_TERMINALES

    def transition_possible(self, vers):
        """Le circuit avance, il ne recule pas, et il ne repart pas d'une décision prise.

        Avancer de plusieurs crans d'un coup est permis : un bureau qui connaît la personne ne
        doit pas être forcé de cliquer trois fois pour dire oui. Reculer ne l'est pas — une
        étape franchie l'a été par quelqu'un, et la défranchir sans trace réécrirait
        l'instruction du dossier.

        Sortir d'une étape terminale ne l'est pas non plus : accepter a posé un rattachement et
        ouvert des accès, les retirer est un autre acte (voir ContactInstitution.statut, qui a
        « Sorti »), pas un retour en arrière du recrutement."""
        if self.terminee:
            return False
        if vers == self.Etape.REFUSE:
            return True
        if vers not in self.ORDRE_ETAPES:
            return False
        return self.ORDRE_ETAPES.index(vers) > self.ORDRE_ETAPES.index(self.etape)



# ══════════════════════════════════════════════════════════════════════════════════════════════
# CAMPAGNES DE DISPONIBILITÉ
#
# Demande de Sylvain du 11/11/2026 : une association doit pouvoir solliciter en masse ses
# bénévoles pour une période à venir, sur critères, et que la PÉRIODE ENTRE EN BASE — « et pas
# seulement un texte libre dans le mail » — pour constituer les équipes en avance.
# ══════════════════════════════════════════════════════════════════════════════════════════════


class MotifCampagne(models.TextChoices):
    """Pourquoi on solliciter ses bénévoles. **Typé et non libre**, et c'est le cœur du sujet.

    Un texte libre ne permet ni de trier les campagnes passées, ni d'adapter le ton du message,
    ni de savoir plus tard si l'association a été sollicitée pour une crise qui n'est jamais
    arrivée. Les trois valeurs sont celles que Sylvain a nommées, et elles ne décrivent pas la
    même urgence : on ne demande pas la même chose avant, pendant et après."""

    CRISE_A_VENIR = "CRISE_A_VENIR", "Crise à venir (prévisions, vigilance)"
    CRISE_EN_COURS = "CRISE_EN_COURS", "Crise en cours"
    RETABLISSEMENT = "RETABLISSEMENT", "Rétablissement à long terme"
    EXERCICE = "EXERCICE", "Exercice ou formation"


class StatutCampagne(models.TextChoices):
    BROUILLON = "BROUILLON", "Brouillon"
    ENVOYEE = "ENVOYEE", "Envoyée"
    CLOTUREE = "CLOTUREE", "Clôturée"


class EchelonCiblage(models.TextChoices):
    """Étendue géographique de la sollicitation.

    `RAYON_CRISE` exige une crise rattachée : c'est le seul critère qui ne se déduit pas des
    codes de secteur du bénévole mais d'une distance réelle."""

    NATIONAL = "NATIONAL", "National"
    ZONE_DEFENSE = "ZONE_DEFENSE", "Zone de défense"
    REGION = "REGION", "Région"
    DEPARTEMENT = "DEPARTEMENT", "Département"
    COMMUNE = "COMMUNE", "Commune"
    RAYON_CRISE = "RAYON_CRISE", "Rayon autour de la crise"


class CampagneDisponibilite(EnvironmentScopedModel):
    """Sollicitation de masse : « êtes-vous disponible du X au Y ? ».

    **La période est une donnée, pas une phrase.** C'est la demande explicite de Sylvain : un
    mail qui dit « du 12 au 26 janvier » dans son corps ne permet pas de constituer les équipes
    en avance, parce que rien en base ne sait de quoi il parle. Ici, `periode_debut` et
    `periode_fin` bornent la grille que le bénévole voit, les créneaux qu'il déclare, et les
    rotations qu'on en tire.

    Les réponses, elles, ne créent **aucun** nouveau stockage de disponibilité : elles vont dans
    `DisponibiliteOffre`, le moteur unique que lit la constitution d'équipe. Une campagne est un
    moyen de faire remplir ce moteur, pas une source parallèle.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, related_name="campagnes_disponibilite",
    )
    cree_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="campagnes_disponibilite_creees",
    )

    intitule = EncryptedTextField(
        max_length=200,
        help_text="Ce que l'association verra dans sa liste de campagnes. Jamais envoyé tel "
                   "quel au bénévole : le message a son propre texte.",
    )
    motif = models.CharField(max_length=20, choices=MotifCampagne.choices)

    # Texte d'explication, écrit par l'association et inséré dans le message. Chiffré : il
    # décrit une situation opérationnelle, parfois avant qu'elle soit publique (une vigilance
    # météo attendue, un dispositif préfectoral en préparation).
    texte = EncryptedTextField(
        blank=True,
        help_text="Le « pourquoi », écrit par l'association. Inséré dans le message à la place "
                   "du placeholder [TEXTE].",
    )

    crise = models.ForeignKey(
        "Crisis", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="campagnes_disponibilite",
        help_text="Obligatoire pour un ciblage par rayon : c'est son point qui sert de centre.",
    )

    periode_debut = models.DateField()
    periode_fin = models.DateField()

    #: Créneaux sur lesquels on interroge. Vide = les quatre. Une permanence de nuit ne se
    #: demande pas en cochant « disponible » tout court, et interroger sur les quatre quand
    #: trois ne servent pas fait répondre à côté.
    creneaux = ArrayField(
        models.CharField(max_length=10, choices=Creneau.choices),
        blank=True, default=list,
    )

    # ── Critères de ciblage, figés à la création ────────────────────────────────────────────
    # Figés et non recalculés : la liste des destinataires doit rester celle à qui on a
    # réellement écrit. Un bénévole qui obtient son PSE1 la semaine suivante n'a pas reçu le
    # message, et prétendre le contraire dans le suivi serait un mensonge.
    echelon = models.CharField(
        max_length=15, choices=EchelonCiblage.choices, default=EchelonCiblage.NATIONAL,
    )
    #: Code du territoire visé selon l'échelon (code INSEE de commune/département/région, ou
    #: identifiant de zone de défense « ZD-SUD »). Vide pour NATIONAL et RAYON_CRISE.
    territoire_code = models.CharField(max_length=20, blank=True)
    rayon_km = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="RAYON_CRISE uniquement : distance au point de la crise.",
    )

    competences = models.ManyToManyField(
        "Competence", blank=True, related_name="campagnes_disponibilite",
        help_text="Le bénévole doit déclarer AU MOINS UNE de ces compétences. Vide = toutes.",
    )
    qualifications = models.ManyToManyField(
        "Qualification", blank=True, related_name="campagnes_disponibilite",
        help_text="Titres exigés : permis, diplômes. Le bénévole doit les avoir TOUS.",
    )
    #: Exige que les titres exigés soient vérifiés par l'encadrement et non périmés, et que
    #: l'aptitude du membre soit valide. C'est le « à jour » demandé : un PSE1 déclaré mais
    #: jamais contrôlé, ou expiré, ne vaut pas un PSE1.
    titres_a_jour = models.BooleanField(default=True)
    #: « Taper large » (demande de Sylvain du 14/11/2026) : inclure les membres dont le dossier
    #: informatique ne permet pas de vérifier les critères — pas de fiche, pas d'adresse, pas
    #: de compétence saisie, titres non enregistrés. Leur dossier peut être en règle sur le
    #: papier ; l'outil, lui, ne le sait pas encore. Voir `ciblage_benevoles.cibler_large`.
    ciblage_large = models.BooleanField(
        default=False,
        help_text="Inclut aussi les membres dont le dossier n'est pas à jour dans l'outil : "
                  "les critères n'écartent alors que ceux dont on sait qu'ils n'y répondent "
                  "pas.",
    )

    equipe = models.ForeignKey(
        "Team", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="campagnes_disponibilite",
        help_text="Limite la sollicitation à cette équipe et à toutes celles en dessous.",
    )

    # ── Rotations ───────────────────────────────────────────────────────────────────────────
    #: Les tours de garde sont une OPTION, explicitement activée (demande de Sylvain du
    #: 12/11/2026). La première version s'en remettait à `effectif_cible = 0`, ce qui faisait
    #: dépendre une décision d'organisation d'un nombre laissé à zéro — personne ne lit un
    #: formulaire comme ça. Beaucoup de campagnes ne veulent d'ailleurs que recueillir des
    #: disponibilités : « qui peut venir la semaine prochaine ? » n'appelle aucun tour de garde.
    tours_de_garde = models.BooleanField(
        default=False,
        help_text="Active le découpage de la période en tours de garde et la proposition "
                   "d'affectations. Sans elle, la campagne recueille seulement des "
                   "disponibilités.",
    )

    duree_rotation_jours = models.PositiveSmallIntegerField(
        default=3,
        help_text="Longueur d'un tour de garde. Les rotations découpent la période par "
                   "tranches de cette durée.",
    )
    repos_min_jours = models.PositiveSmallIntegerField(
        default=2,
        help_text="Repos minimum entre deux tours pour une même personne.",
    )
    effectif_cible = models.PositiveSmallIntegerField(
        default=0,
        help_text="Combien de personnes par créneau et par rotation. N'a de sens qu'avec "
                   "`tours_de_garde`.",
    )

    #: Par quels canaux la campagne part (voir `core/canaux_campagne.py`). Plusieurs sont
    #: possibles : écrire par email ET par SMS double les chances d'être lu, et c'est ce que
    #: l'on fait quand la réponse est urgente — au prix du SMS, que l'écran annonce avant
    #: l'envoi. Email seul par défaut, parce que c'est le canal le moins cher et le seul qui
    #: porte un lien cliquable.
    canaux = models.JSONField(default=list, blank=True)

    statut = models.CharField(
        max_length=12, choices=StatutCampagne.choices, default=StatutCampagne.BROUILLON,
    )
    date_creation = models.DateTimeField(auto_now_add=True)
    date_envoi = models.DateTimeField(null=True, blank=True)
    date_cloture = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_creation"]
        constraints = [
            # `condition` et non `check` : ce dernier est déprécié depuis Django 5.1 et
            # disparaît en 6.0. Autant ne pas semer un avertissement dans toute la suite.
            models.CheckConstraint(
                condition=models.Q(periode_fin__gte=models.F("periode_debut")),
                name="ck_campagne_periode_coherente",
            ),
        ]

    def __str__(self):
        return f"{self.intitule} ({self.periode_debut} → {self.periode_fin})"

    @property
    def canaux_effectifs(self):
        """Les canaux retenus, la liste vide valant « email seul ».

        Même parti pris que `creneaux_effectifs` : une campagne créée avant l'ajout des
        canaux, ou enregistrée sans y toucher, continue de partir comme avant."""
        from .canaux_campagne import CANAL_EMAIL, sans_matrix

        return sans_matrix(self.canaux) if self.canaux else [CANAL_EMAIL]

    @property
    def creneaux_effectifs(self):
        """Les créneaux interrogés, la liste vide valant « les quatre »."""
        return list(self.creneaux) if self.creneaux else list(Creneau.values)

    @property
    def nombre_de_jours(self):
        return (self.periode_fin - self.periode_debut).days + 1


class EtatCible(models.TextChoices):
    A_CONTACTER = "A_CONTACTER", "À contacter"
    CONTACTE = "CONTACTE", "Contacté"
    A_REPONDU = "A_REPONDU", "A répondu"
    INJOIGNABLE = "INJOIGNABLE", "Envoi impossible"


class CibleCampagne(EnvironmentScopedModel):
    """Un bénévole retenu par les critères d'une campagne, et ce qu'il en a fait.

    **Pourquoi matérialiser la cible** plutôt que rejouer les critères à la lecture : les
    critères évoluent (un titre obtenu, un déménagement), et le suivi doit rester celui des gens
    à qui on a **réellement** écrit. Sans cette table, « 12 sans réponse » changerait de sens
    d'un jour à l'autre, et relancer les silencieux deviendrait impossible.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    campagne = models.ForeignKey(
        CampagneDisponibilite, on_delete=models.CASCADE, related_name="cibles",
    )
    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="cibles_campagne",
    )
    #: La ressource du bénévole au moment du ciblage : c'est elle qui porte les créneaux.
    ressource = models.ForeignKey(
        "Offer", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="cibles_campagne",
    )

    etat = models.CharField(
        max_length=12, choices=EtatCible.choices, default=EtatCible.A_CONTACTER,
    )
    date_envoi = models.DateTimeField(null=True, blank=True)
    date_reponse = models.DateTimeField(null=True, blank=True)
    #: Combien de créneaux la personne a déclarés DANS la période, au moment de sa réponse.
    #: Zéro est une réponse : « je ne suis pas disponible » n'est pas un silence, et les
    #: confondre ferait relancer quelqu'un qui a déjà répondu non.
    creneaux_declares = models.PositiveSmallIntegerField(default=0)
    erreur = EncryptedTextField(max_length=255, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["campagne", "utilisateur"], name="uq_cible_campagne_utilisateur",
            ),
        ]
        ordering = ["utilisateur_id"]   # les noms sont chiffrés : triés en Python à l'affichage

    def __str__(self):
        return f"{self.utilisateur.email} — {self.campagne.intitule} ({self.etat})"


class RotationCampagne(EnvironmentScopedModel):
    """Un tour de garde : une tranche de la période, à armer.

    Découpée mécaniquement par `duree_rotation_jours` : c'est ce qui empêche qu'un bénévole
    reste mobilisé toute la période, demande explicite de Sylvain."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    campagne = models.ForeignKey(
        CampagneDisponibilite, on_delete=models.CASCADE, related_name="rotations",
    )
    numero = models.PositiveSmallIntegerField()
    date_debut = models.DateField()
    date_fin = models.DateField()

    class Meta:
        ordering = ["campagne", "numero"]
        constraints = [
            models.UniqueConstraint(
                fields=["campagne", "numero"], name="uq_rotation_campagne_numero",
            ),
        ]

    def __str__(self):
        return f"Rotation {self.numero} ({self.date_debut} → {self.date_fin})"


class StatutAffectationRotation(models.TextChoices):
    PROPOSEE = "PROPOSEE", "Proposée par le planificateur"
    CONFIRMEE = "CONFIRMEE", "Confirmée par l'encadrement"
    RETIREE = "RETIREE", "Retirée"


class AffectationRotation(EnvironmentScopedModel):
    """Qui tient quel créneau de quel tour de garde.

    `PROPOSEE` par défaut : le planificateur **propose**, l'encadrement tranche. Une affectation
    générée automatiquement et présentée comme acquise ferait partir une garde sur un calcul que
    personne n'a relu — et le planificateur ne connaît ni les brouilles, ni les trajets, ni ce
    qui s'est dit au téléphone.

    Une régénération efface les `PROPOSEE` et **garde les `CONFIRMEE`** : sinon chaque
    recalcul détruirait les décisions prises."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    rotation = models.ForeignKey(
        RotationCampagne, on_delete=models.CASCADE, related_name="affectations",
    )
    utilisateur = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="affectations_rotation",
    )
    creneau = models.CharField(max_length=10, choices=Creneau.choices)
    statut = models.CharField(
        max_length=10, choices=StatutAffectationRotation.choices,
        default=StatutAffectationRotation.PROPOSEE,
    )
    #: Pourquoi le planificateur a retenu cette personne. Affiché tel quel : une proposition
    #: qu'on ne peut pas expliquer ne se relit pas, elle se subit.
    motif = EncryptedTextField(max_length=255, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["rotation", "utilisateur", "creneau"],
                name="uq_affectation_rotation",
            ),
        ]
        ordering = ["rotation", "creneau"]

    def __str__(self):
        return f"{self.utilisateur.email} — {self.rotation} ({self.creneau})"


class ReglagesBenevolat(EnvironmentScopedModel):
    """Ce que l'association retient pour une année : taux de valorisation, tarifs kilométriques,
    reçus fiscaux. **Aucun barème n'est codé en dur** : il n'existe plus de barème propre aux
    bénévoles depuis 2022, et le barème fiscal dépend du véhicule et du kilométrage annuel ;
    c'est au trésorier de reporter ce qu'il applique."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="reglages_benevolat")
    annee = models.PositiveSmallIntegerField()
    taux_horaire = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True,
                                       help_text="Valorisation d'une heure de bénévolat (€).")
    tarif_km_voiture = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    tarif_km_deux_roues = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    #: Tarif par puissance fiscale, saisi par le trésorier (28/11/2026) : {"3": "0.529", …, "7": "0.697"}.
    #: « 3 » vaut pour 3 CV et moins, « 7 » pour 7 CV et plus. Vide : le tarif voiture s'applique.
    tarifs_km_puissance = models.JSONField(default=dict, blank=True)
    #: L'association est habilitée à délivrer des reçus fiscaux (intérêt général, art. 200 du CGI).
    recus_fiscaux = models.BooleanField(default=False)
    fondement_recus = EncryptedTextField(max_length=300, blank=True, default="")
    signataire_nom = EncryptedTextField(max_length=150, blank=True, default="")
    signataire_qualite = EncryptedTextField(max_length=100, blank=True, default="")
    #: Numéro du dernier reçu émis cette année (« 2027-0001 » pour le premier).
    dernier_recu = models.PositiveIntegerField(default=0)
    modifie_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["institution", "annee", "environment"], name="uq_reglages_benevolat")]


class StatutAbandonFrais(models.TextChoices):
    DEMANDE = "DEMANDE", "Demandé par le bénévole"
    ACCEPTE = "ACCEPTE", "Accepté par le bureau"
    RECU_EMIS = "RECU_EMIS", "Reçu fiscal émis"
    REFUSE = "REFUSE", "Refusé"


class AbandonFrais(EnvironmentScopedModel):
    """Un bénévole renonce, pour une année, au remboursement de ses frais kilométriques validés :
    c'est un don à l'association, qui lui délivre un reçu fiscal. Le montant et les lignes sont
    figés à l'acceptation : une ligne corrigée ensuite ne change pas un reçu déjà émis."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="abandons_frais")
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="abandons_frais")
    annee = models.PositiveSmallIntegerField()
    statut = models.CharField(max_length=10, choices=StatutAbandonFrais.choices, default=StatutAbandonFrais.DEMANDE)
    #: Figés à l'acceptation : {"lignes": [id…], "kilometres": …, "montant": "123.45"}.
    detail = EncryptedJSONField(default=dict, blank=True)
    numero_recu = models.CharField(max_length=20, blank=True, default="")
    date_recu = models.DateField(null=True, blank=True)
    traite_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    motif_refus = EncryptedTextField(max_length=300, blank=True, default="")
    date_demande = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_demande"]
        constraints = [models.UniqueConstraint(fields=["institution", "utilisateur", "annee", "environment"],
                                               name="uq_abandon_frais_annee")]


class StatutAdhesionAssociation(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente"
    ACCEPTEE = "ACCEPTEE", "Acceptée"
    REFUSEE = "REFUSEE", "Refusée"


class DemandeAdhesionAssociation(EnvironmentScopedModel):
    """Une association qui existe déjà demande à rejoindre le réseau (26/11/2026) : son nom, ce
    qu'elle fait, la commune de son siège et jusqu'où elle intervient. L'administrateur vérifie
    qu'il ne s'agit pas d'un doublon et valide ; le demandeur devient alors son bureau. Vaut pour
    une AASC comme pour une association non agréée (FCBA 33 : signaleurs radio)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    demandeur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="demandes_adhesion_association")
    nom = EncryptedTextField(max_length=200)
    activite = EncryptedTextField(max_length=300)
    commune_code = models.CharField(max_length=10)
    echelon = models.CharField(max_length=12, choices=EchelonIntervention.choices, default=EchelonIntervention.COMMUNE)
    #: L'agrément de sécurité civile, s'il y en a un, tel que déclaré (types, numéro).
    agrement = EncryptedTextField(max_length=300, blank=True, default="")
    fonction = EncryptedTextField(max_length=100, blank=True, default="")
    telephone = EncryptedTextField(max_length=30, blank=True, default="")
    statut = models.CharField(max_length=10, choices=StatutAdhesionAssociation.choices, default=StatutAdhesionAssociation.EN_ATTENTE)
    motif_refus = EncryptedTextField(max_length=300, blank=True, default="")
    institution = models.ForeignKey(Institution, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    traite_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    traite_le = models.DateTimeField(null=True, blank=True)
    date_demande = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_demande"]
