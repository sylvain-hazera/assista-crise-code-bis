# Plan communal de sauvegarde : interlocuteurs, plans, fonctions, exercices, activation.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import uuid
from django.utils import timezone
from django.db import models
from .validators import validate_identity_document_file
from .crypto_fields import EncryptedTextField, EncryptedEmailField, EncryptedJSONField
from .file_crypto import get_encrypted_file_storage
from .models_base import EnvironmentScopedModel, secure_document_path
from .models_comptes import User
from .models_territoire import Zone
from .models_crises import Crisis
from .models_dossiers import Dossier
from .models_institutions import Institution


class CategorieInterlocuteurPCS(models.TextChoices):
    """Catégories types d'un annuaire de crise PCS/PICS."""
    PREFECTURE = "PREFECTURE", "Préfecture (SIDPC/COD)"
    SOUS_PREFECTURE = "SOUS_PREFECTURE", "Sous-préfecture"
    GENDARMERIE_POLICE = "GENDARMERIE_POLICE", "Gendarmerie / Police"
    SDIS = "SDIS", "SDIS (secours)"
    SAMU = "SAMU", "SAMU"
    ARS = "ARS", "ARS (santé)"
    SERVICES_ETAT = "SERVICES_ETAT", "Services de l'État (DDT/DREAL...)"
    ELU_PERSONNEL_COMMUNAL = "ELU_PERSONNEL_COMMUNAL", "Élu ou personnel communal"
    EPCI_INTERCOMMUNALITE = "EPCI_INTERCOMMUNALITE", "Intercommunalité / EPCI (PICS)"
    GESTIONNAIRE_RESEAU = "GESTIONNAIRE_RESEAU", "Gestionnaire de réseau (élec./gaz/eau)"
    ETABLISSEMENT_SENSIBLE = "ETABLISSEMENT_SENSIBLE", "Établissement sensible (école, EHPAD...)"
    ASSOCIATION_SECURITE_CIVILE = "ASSOCIATION_SECURITE_CIVILE", "Association agréée de sécurité civile"
    MEDIA = "MEDIA", "Média local"
    COMMUNE_VOISINE = "COMMUNE_VOISINE", "Commune voisine"
    # Animaux d'élevage (12/12/2026) : sanitaire, soins, enlèvement des cadavres.
    DDPP = "DDPP", "DDPP / services vétérinaires de l'État"
    VETERINAIRE = "VETERINAIRE", "Vétérinaire (sanitaire ou de garde)"
    GDS = "GDS", "Groupement de défense sanitaire (GDS)"
    EQUARRISSAGE = "EQUARRISSAGE", "Service d'équarrissage"
    # Nouvelle-Calédonie (19/12/2026) : la sécurité civile relève du gouvernement de la
    # Nouvelle-Calédonie (DSCGR), l'ordre public du haut-commissariat ; les autorités
    # coutumières (chefferies, conseils d'aire) relaient l'alerte en tribu.
    HAUT_COMMISSARIAT = "HAUT_COMMISSARIAT", "Haut-commissariat de la République"
    DSCGR = "DSCGR", "Sécurité civile (DSCGR, gouvernement de la Nouvelle-Calédonie)"
    PROVINCE = "PROVINCE", "Province"
    CIS_COMMUNAL = "CIS_COMMUNAL", "Centre d'incendie et de secours communal"
    DASS = "DASS", "DASS (santé, Nouvelle-Calédonie)"
    AUTORITE_COUTUMIERE = "AUTORITE_COUTUMIERE", "Autorité coutumière (chefferie, conseil d'aire)"
    AUTRE = "AUTRE", "Autre"


class ModeAlertePCS(models.TextChoices):
    """Canal d'alerte préféré d'un interlocuteur PCS. TELEPHONE est manuel ; SMS et API_TIERCE
    sont réservés (aucun envoi implémenté, voir core/alertes_pcs.py)."""
    EMAIL = "EMAIL", "Email"
    MATRIX = "MATRIX", "Notification dans l'application"
    TELEPHONE = "TELEPHONE", "Téléphone (manuel uniquement)"
    SMS = "SMS", "SMS (pas encore disponible)"
    API_TIERCE = "API_TIERCE", "Intégration tierce (Intramuros, Facebook...) -- pas encore disponible"
    AUCUN = "AUCUN", "Aucun envoi automatique"


class StatutNotificationPCS(models.TextChoices):
    EN_ATTENTE = "EN_ATTENTE", "En attente"
    ENVOYE_AUTO = "ENVOYE_AUTO", "Envoyé automatiquement"
    ECHEC_AUTO = "ECHEC_AUTO", "Échec de l'envoi automatique"
    # Accusé de réception cliqué par le destinataire (CONFIRME_MANUEL : coché par la mairie).
    CONFIRME_PAR_CONTACT = "CONFIRME_PAR_CONTACT", "Confirmé par le contact lui-même"
    CONFIRME_MANUEL = "CONFIRME_MANUEL", "Confirmé manuellement"


class ReponseContactPCS(models.TextChoices):
    """Réponse rapide proposée sur la page publique d'accusé de réception."""
    PAS_DE_RAPPEL = "PAS_DE_RAPPEL", "Pas besoin de me rappeler"
    MERCI_RAPPELER = "MERCI_RAPPELER", "Merci de me rappeler pour échanger sur la situation"
    AUTRE = "AUTRE", "Autre (voir commentaire)"


class InterlocuteurAlertePCS(EnvironmentScopedModel):
    """Annuaire partagé des interlocuteurs à prévenir à l'activation d'un PCS/PICS : un même
    contact (ex. SIDPC) est rattachable par plusieurs communes. Scopé PROD/DEMO car utilisé pour
    de vrais envois. nom, email, téléphone et notes chiffrés ; organisme en clair."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institutions = models.ManyToManyField(
        "Institution", related_name="interlocuteurs_alerte_pcs", blank=True,
    )

    # Département de l'institution créatrice : borne la recherche d'un contact existant (?q=), sans
    # être une contrainte.
    departement_code = models.CharField(max_length=3, null=True, blank=True)

    categorie = models.CharField(
        max_length=30, choices=CategorieInterlocuteurPCS.choices, default=CategorieInterlocuteurPCS.AUTRE,
    )

    nom = EncryptedTextField()
    organisme = models.CharField(max_length=255, blank=True)
    email = EncryptedEmailField(null=True, blank=True)
    telephone = EncryptedTextField(null=True, blank=True)
    notes = EncryptedTextField(null=True, blank=True)

    # Compte applicatif éventuel (envoi Matrix). SET_NULL : la fiche survit au compte.
    utilisateur = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="interlocuteurs_alerte_pcs",
    )

    mode_alerte = models.CharField(max_length=20, choices=ModeAlertePCS.choices, default=ModeAlertePCS.EMAIL)

    #: À quels moments cet interlocuteur est à prévenir (18/11/2026). Rien ne part tout seul :
    #: la liste est PRÉPARÉE avec ces personnes déjà cochées, et quelqu'un confirme d'un clic —
    #: pour qu'une crise d'essai ne réveille pas la préfecture.
    prevenir_ouverture_crise = models.BooleanField(default=True)
    prevenir_ouverture_centre = models.BooleanField(default=False)
    actif = models.BooleanField(default=True)
    ordre = models.PositiveIntegerField(default=0)
    date_creation = models.DateTimeField(auto_now_add=True)
    #: D'où vient la fiche quand l'amorçage départemental l'a créée (22/11/2026) : identifiant de
    #: la fiche à l'Annuaire de l'administration, ou `institution:<uuid>` pour la copie des
    #: coordonnées d'une mairie ou d'un EPCI. Rend l'import rejouable sans doublon. Vide pour
    #: une fiche saisie à la main, que l'import ne touche jamais. Pas une donnée personnelle.
    cle_source = models.CharField(max_length=80, blank=True, default="", db_index=True)

    class Meta:
        ordering = ["ordre", "categorie"]

    def __str__(self):
        return f"{self.nom} ({self.organisme or self.get_categorie_display()})"


    def save(self, *args, **kwargs):
        """Numéro en E.164 : c'est à ce téléphone que part l'alerte PCS par SMS, et un
        préfixe mal deviné l'envoie à quelqu'un d'autre (voir core/telephone.py)."""
        if self.telephone:
            from .telephone import indicatif_selon, normaliser

            self.telephone = normaliser(self.telephone, indicatif_selon(self.departement_code)) or self.telephone
        super().save(*args, **kwargs)

class NotificationAlertePCS(EnvironmentScopedModel):
    """Une ligne par (crise, interlocuteur), créée à la déclaration de la crise : checklist et
    suivi des envois. Les champs *_snapshot figent l'historique si l'annuaire change.
    token_confirmation : accusé de réception sans compte (AccuserReceptionAlertePCSPublicView)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    crise = models.ForeignKey(Crisis, on_delete=models.CASCADE, related_name="notifications_alerte_pcs")

    interlocuteur = models.ForeignKey(
        InterlocuteurAlertePCS, on_delete=models.SET_NULL, null=True, blank=True, related_name="notifications",
    )
    nom_snapshot = EncryptedTextField()
    organisme_snapshot = models.CharField(max_length=255, blank=True)
    categorie_snapshot = models.CharField(max_length=30, choices=CategorieInterlocuteurPCS.choices)
    institution_nom_snapshot = models.CharField(max_length=255, blank=True)
    #: La collectivité dont c'est la liste. Un même contact sert souvent à plusieurs communes :
    #: sans elle, l'une voyait et envoyait la liste de l'autre (31/12/2026). Vide = ligne ancienne.
    institution = models.ForeignKey(
        "Institution", on_delete=models.CASCADE, null=True, blank=True, related_name="notifications_alerte_pcs")

    #: Pourquoi cette ligne a été préparée : l'ouverture de la crise, ou celle d'un centre d'accueil.
    motif = models.CharField(max_length=10, default="CRISE", choices=[("CRISE", "Ouverture de la crise"), ("CENTRE", "Ouverture d'un centre d'accueil"), ("POINT_EAU", "Point d'eau actif ou fermé")])
    #: Le point d'eau dont l'ouverture ou la fermeture est annoncée (circuit eau, 24/11/2026).
    activation = models.ForeignKey("ActivationPointEau", on_delete=models.SET_NULL, null=True, blank=True, related_name="notifications_alerte_pcs")
    point = models.ForeignKey("PointOperationnel", on_delete=models.SET_NULL, null=True, blank=True, related_name="notifications_alerte_pcs")
    point_nom_snapshot = models.CharField(max_length=255, blank=True, default="")
    #: Cochée d'avance dans la liste à confirmer : l'annuaire dit de prévenir cette personne à ce moment-là.
    preselectionne = models.BooleanField(default=True)
    canal_tente = models.CharField(max_length=20, choices=ModeAlertePCS.choices)

    statut = models.CharField(max_length=20, choices=StatutNotificationPCS.choices, default=StatutNotificationPCS.EN_ATTENTE)
    detail_erreur = EncryptedTextField(null=True, blank=True)

    # Chiffré ; retrouvé par son empreinte exacte (`token_confirmation_empreinte`, remplie avant
    # chaque enregistrement) : un jeton en clair en base vaut le lien lui-même.
    token_confirmation = EncryptedTextField(max_length=64)
    token_confirmation_empreinte = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    # Texte réellement envoyé, conservé pour trace.
    message_envoye = EncryptedTextField(null=True, blank=True)

    reponse_contact = models.CharField(max_length=20, choices=ReponseContactPCS.choices, null=True, blank=True)
    commentaire_contact = EncryptedTextField(null=True, blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)
    date_envoi_auto = models.DateTimeField(null=True, blank=True)
    #: Les dates (ISO) de tous les envois, relances comprises : le dernier reste dans `date_envoi_auto`.
    dates_envois = models.JSONField(default=list, blank=True)
    date_confirmation = models.DateTimeField(null=True, blank=True)

    # Seulement pour CONFIRME_MANUEL.
    confirme_par = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="notifications_pcs_confirmees",
    )

    class Meta:
        constraints = [
            # Une ligne par interlocuteur pour l'ouverture de la crise ; et une par centre d'accueil
            # ouvert, pour ceux à prévenir à ce moment-là (18/11/2026).
            models.UniqueConstraint(fields=["crise", "interlocuteur", "institution"], condition=models.Q(motif="CRISE"),
                                    name="uq_notification_pcs_crise_interlocuteur"),
            models.UniqueConstraint(fields=["crise", "interlocuteur", "point", "institution"], condition=models.Q(motif="CENTRE"),
                                    name="uq_notification_pcs_centre"),
        ]

    def __str__(self):
        return f"{self.nom_snapshot} / {self.crise.name} ({self.statut})"


class Plan(EnvironmentScopedModel):
    """Dispositif préparé d'une institution (ex. « Plan canicule ») regroupant équipes, points
    et zones existants, activable sur une crise (PlanViewSet.activer)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    institution = models.ForeignKey(
        "Institution",
        on_delete=models.PROTECT,
        related_name="plans",
    )

    nom = models.CharField(max_length=255)

    description = EncryptedTextField(blank=True, null=True)

    zones = models.ManyToManyField(Zone, blank=True, related_name="plans")

    equipes = models.ManyToManyField("Team", blank=True, related_name="plans")

    points = models.ManyToManyField(
        "PointOperationnel", blank=True, related_name="plans",
    )

    risques = models.ManyToManyField(
        "RisqueCommunal", blank=True, related_name="plans",
        help_text="Risques communaux (déjà déclarés par l'institution, voir RisqueCommunal) que "
                   "ce dispositif couvre -- jamais le catalogue RisqueMajeurType directement, "
                   "toujours la déclaration propre à l'institution.",
    )

    contacts_internes = models.ManyToManyField(
        "ContactInstitution", blank=True, related_name="plans",
        help_text="Contacts internes de l'institution (déjà déclarés, voir ContactInstitution) "
                   "mobilisables sur ce dispositif.",
    )

    interlocuteurs = models.ManyToManyField(
        "InterlocuteurAlertePCS", blank=True, related_name="plans",
        help_text="Interlocuteurs externes à prévenir (annuaire partagé, voir "
                   "InterlocuteurAlertePCS) rattachés à ce dispositif.",
    )

    actif = models.BooleanField(default=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self) -> str:
        return self.nom


class PlanMissionModele(EnvironmentScopedModel):
    """Modèle de mission d'une équipe d'un Plan : instancie une Mission et un Dossier à
    l'activation. Le stock n'a pas besoin de modèle : il reste sur son point."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name="missions_modeles")

    equipe = models.ForeignKey(
        "Team", on_delete=models.CASCADE, related_name="missions_modeles_plan",
        help_text="Doit être l'une des équipes du plan — vérifié à la création (voir "
                   "PlanMissionModeleViewSet.perform_create), pas de contrainte DB (l'équipe "
                   "peut être ajoutée au plan après coup).",
    )

    titre = models.CharField(max_length=255)

    description = EncryptedTextField(blank=True, null=True)

    # Référent (pas forcément membre) seul rattaché au dossier instancié.
    referent = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="missions_modeles_referent",
        help_text="Personne désignée pour cette mission à l'activation (pas forcément un "
                   "membre de l'équipe) — optionnel.",
    )

    priorite = models.CharField(max_length=10, choices=Dossier.Priorite.choices, default=Dossier.Priorite.NORMALE)

    class Meta:
        ordering = ["titre"]

    def __str__(self) -> str:
        return f"{self.titre} ({self.equipe.name})"


class DossierPCS(EnvironmentScopedModel):
    """Ce que le plan communal de sauvegarde d'une institution a d'ADMINISTRATIF, et que rien
    d'autre ne porte : l'arrêté qui l'approuve, le lieu du poste de commandement communal, et
    le texte des modalités d'activation.

    Tout le reste du plan -- risques, enjeux, dispositifs, missions, annuaire, moyens -- existe
    déjà ailleurs et n'est PAS recopié ici : le document se construit à la demande depuis ces
    données vivantes (core/document_pcs.py). Recopier ferait deux vérités, dont une périmée.

    Une ligne par institution et par zone (PROD/DEMO), créée à la première ouverture."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="dossiers_pcs")

    arrete_numero = models.CharField(max_length=60, blank=True)
    arrete_date = models.DateField(null=True, blank=True)
    lieu_pcc = EncryptedTextField(
        max_length=255, blank=True,
        help_text="Où se réunit le poste de commandement communal (salle, adresse).",
    )
    lieu_pcc_repli = EncryptedTextField(
        max_length=255, blank=True,
        help_text="Lieu de repli si le premier est inaccessible (inondé, sans courant).",
    )
    modalites_activation = EncryptedTextField(
        blank=True,
        help_text="Qui déclenche le plan, sur quels signaux, et comment l'équipe est prévenue.",
    )
    #: Le contact d'astreinte transmis à la préfecture, pour qu'elle puisse alerter la commune à
    #: toute heure (guide PCS 2024 fiche 13, ORSEC G1 annexe 3) -- 29/11/2026.
    astreinte_transmise_prefecture_le = models.DateField(null=True, blank=True)
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["institution", "environment"], name="dossier_pcs_unique"),
        ]

    def __str__(self) -> str:
        return f"Dossier PCS — {self.institution.nom}"


class RevisionPCS(EnvironmentScopedModel):
    """Une ligne du « tableau des mises à jour » du plan : ce qui a été revu, quand, par qui.
    Immuable, comme la main courante : on n'efface pas l'historique d'un plan."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dossier = models.ForeignKey(DossierPCS, on_delete=models.CASCADE, related_name="revisions")
    date = models.DateField()
    objet = EncryptedTextField(max_length=500)
    auteur = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="revisions_pcs",
    )
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-date_creation"]

    def __str__(self) -> str:
        return f"{self.date:%d/%m/%Y} — {self.objet[:60]}"


class FonctionPCS(EnvironmentScopedModel):
    """Une case de l'organigramme du poste de commandement communal, et sa fiche réflexe.

    Deux façons de dire qui tient la fonction, et la première évite les doublons : désigner
    l'ÉQUIPE qui la tient (`equipe`), dont le responsable et l'encadrement sont alors repris ; ou,
    à défaut, saisir des NOMS -- dans une petite commune, l'adjoint chargé de la logistique n'a
    pas forcément de compte, et le jour de la crise c'est un nom et un téléphone qu'on cherche.
    Un nom saisi l'emporte sur celui de l'équipe. Chiffrés, comme toute coordonnée.

    `consignes` vide = la fiche type de la trame de l'État (core/pcs_fiches.py), reprise telle
    quelle dans le document. La commune ne réécrit que ce qu'elle veut changer."""

    class Fonction(models.TextChoices):
        DOS = "DOS", "Maire — directeur des opérations de secours"
        # « Responsable des actions communales » : le nom du guide PCS 2024 (fiche 10). Code
        # inchangé, pour ne rien migrer (29/11/2026).
        COORDINATION = "COORDINATION", "Responsable des actions communales (RAC)"
        ALERTE = "ALERTE", "Responsable de l'alerte de la population"
        SOUTIEN = "SOUTIEN", "Responsable du soutien des populations"
        LOGISTIQUE = "LOGISTIQUE", "Responsable logistique"
        # Ajoutées le 29/11/2026 : présentes dans les organigrammes types du guide PCS (annexe 7),
        # la cellule d'information du public d'ORSEC et l'officier de liaison des pompiers.
        COMMUNICATION = "COMMUNICATION", "Responsable de la communication"
        EVALUATION = "EVALUATION", "Évaluation et renseignement"
        LIAISON = "LIAISON", "Liaison avec le commandant des opérations de secours et la préfecture"
        SECRETARIAT = "SECRETARIAT", "Secrétariat"
        AUTRE = "AUTRE", "Autre fonction"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dossier = models.ForeignKey(DossierPCS, on_delete=models.CASCADE, related_name="fonctions")
    fonction = models.CharField(max_length=20, choices=Fonction.choices)
    libelle = models.CharField(max_length=120, blank=True, help_text="Nom de la fonction, quand elle est « autre ».")
    # L'équipe qui tient la fonction. C'est le lien qui évite de nommer les mêmes personnes deux
    # fois : quand il est posé, le responsable de l'équipe est le titulaire et son encadrement
    # fournit le suppléant (voir document_pcs.personnes_de_la_fonction). Et c'est de CETTE
    # équipe que l'équipe créée pour une crise reprend ses membres, pour le point correspondant
    # (cellule de crise, centre d'accueil, regroupement des moyens). L'équipe de la crise reste
    # une équipe à part : un salon par crise (document_pcs.composer_depuis_le_plan).
    equipe = models.ForeignKey(
        "Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="fonctions_pcs",
    )
    titulaire = EncryptedTextField(blank=True, default="")
    titulaire_telephone = EncryptedTextField(blank=True, default="")
    suppleant = EncryptedTextField(blank=True, default="")
    suppleant_telephone = EncryptedTextField(blank=True, default="")
    consignes = EncryptedTextField(blank=True, help_text="Fiche réflexe propre à la commune ; vide = la fiche type.")
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date_maj"]

    def __str__(self) -> str:
        return self.libelle or self.get_fonction_display()


class MoyenAlertePCS(EnvironmentScopedModel):
    """Un moyen d'alerter la population : sirène, véhicule avec haut-parleur, automate d'appel,
    personne relais d'un quartier… FR-Alert n'en fait pas partie : il relève du préfet."""

    class Type(models.TextChoices):
        SIRENE = "SIRENE", "Sirène"
        VEHICULE = "VEHICULE", "Véhicule avec haut-parleur"
        AUTOMATE = "AUTOMATE", "Automate d'appel ou de SMS"
        RELAIS = "RELAIS", "Personne relais de quartier"
        PORTE_A_PORTE = "PORTE_A_PORTE", "Porte-à-porte"
        AFFICHAGE = "AFFICHAGE", "Panneaux, site et réseaux de la commune"
        AUTRE = "AUTRE", "Autre moyen"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dossier = models.ForeignKey(DossierPCS, on_delete=models.CASCADE, related_name="moyens_alerte")
    type = models.CharField(max_length=20, choices=Type.choices)
    description = EncryptedTextField(max_length=500, blank=True, help_text="Lieu, circuit, liste de diffusion…")
    zone = models.ForeignKey(Zone, on_delete=models.SET_NULL, null=True, blank=True, related_name="moyens_alerte")
    personne = EncryptedTextField(blank=True, default="")
    personne_telephone = EncryptedTextField(blank=True, default="")
    #: Fiche de déclenchement propre à la commune ; vide = la fiche type du moyen (core/pcs_fiches.py).
    consignes = EncryptedTextField(blank=True, default="")
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["type", "date_maj"]

    def __str__(self) -> str:
        return f"{self.get_type_display()} — {self.description[:60]}"


class PieceJointePCS(EnvironmentScopedModel):
    """Un fichier déposé par la commune sur son plan : la procédure de déclenchement de la
    sirène, le plan du gymnase, la fiche réflexe maison en PDF (18/11/2026).

    Rattaché au plan tout entier, ou à UNE fiche réflexe (`fonction`), ou à UN moyen d'alerte
    (`moyen_alerte`) — c'est ce dernier que la page « Alerter les habitants » ressort quand on
    coche la sirène.

    Même sécurité que le reste : chiffré sur le disque (`get_encrypted_file_storage`), rangé
    sous `documents/` que le serveur web refuse de servir, et lu seulement par la vue du plan,
    qui vérifie que l'appelant tient le plan de CETTE collectivité et inscrit chaque
    téléchargement à la main courante."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dossier = models.ForeignKey(DossierPCS, on_delete=models.CASCADE, related_name="pieces")
    fonction = models.ForeignKey(FonctionPCS, on_delete=models.CASCADE, null=True, blank=True, related_name="pieces")
    moyen_alerte = models.ForeignKey(MoyenAlertePCS, on_delete=models.CASCADE, null=True, blank=True, related_name="pieces")
    titre = EncryptedTextField(max_length=200)
    fichier = models.FileField(
        storage=get_encrypted_file_storage, upload_to=secure_document_path, max_length=255,
        validators=[validate_identity_document_file],
    )
    #: Nom d'origine, pour le rendre au téléchargement ; le nom sur le disque est un identifiant.
    nom_fichier = EncryptedTextField(max_length=200, blank=True, default="")
    type_mime = models.CharField(max_length=60, blank=True, default="")
    taille = models.PositiveIntegerField(default=0)
    depose_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    date_depot = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date_depot"]   # le titre est chiffré : trié en Python à l'affichage
        verbose_name = "pièce jointe du plan"

class ExercicePCS(EnvironmentScopedModel):
    """Un exercice du plan et ce qu'on en a tiré. `crise` relie, quand il y en a une, la crise
    d'exercice qui a servi à le jouer dans l'application."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dossier = models.ForeignKey(DossierPCS, on_delete=models.CASCADE, related_name="exercices")
    date = models.DateField()
    theme = EncryptedTextField(max_length=255)
    deroulement = EncryptedTextField(blank=True)
    enseignements = EncryptedTextField(blank=True)
    actions = EncryptedTextField(blank=True, help_text="Ce qui doit changer dans le plan à la suite de l'exercice.")
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="exercices_pcs")
    date_creation = models.DateTimeField(auto_now_add=True)

    # Guide PCS 2024 fiche 29 (29/11/2026) : le format, les objectifs mesurables (base du RETEX)
    # et les observateurs.
    class Type(models.TextChoices):
        TABLE = "TABLE", "Exercice sur table"
        TERRAIN = "TERRAIN", "Exercice de terrain"
        TEST_ALERTE = "TEST_ALERTE", "Test de procédure (chaîne d'alerte, armement du PCC)"
        INOPINE = "INOPINE", "Exercice inopiné"

    type = models.CharField(max_length=12, choices=Type.choices, default=Type.TABLE)
    objectifs = EncryptedTextField(blank=True, default="")
    observateurs = EncryptedTextField(blank=True, default="")

    class Meta:
        ordering = ["-date"]

    def __str__(self) -> str:
        return f"{self.date:%d/%m/%Y} — {self.theme[:60]}"


class AstreintePCS(EnvironmentScopedModel):
    """Une période d'astreinte de la commune : qui reçoit l'alerte, à toute heure (guide PCS
    2024 fiche 13 ; ORSEC G1 annexe 3 « dispositions pour recevoir une alerte à tout moment »).
    Nom et téléphone chiffrés (29/11/2026)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dossier = models.ForeignKey(DossierPCS, on_delete=models.CASCADE, related_name="astreintes")
    personne = EncryptedTextField()
    telephone = EncryptedTextField(blank=True, default="")
    #: Pour recevoir les alertes automatiques (01/01/2027, core/destinataires_alerte.py).
    courriel = EncryptedEmailField(blank=True, default="")
    debut = models.DateField()
    fin = models.DateField()
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["debut"]

    def __str__(self) -> str:
        return f"Astreinte du {self.debut:%d/%m/%Y} au {self.fin:%d/%m/%Y}"


class AbonnementAlerte(EnvironmentScopedModel):
    """Un habitant qui a demandé à recevoir les alertes d'une collectivité.

    C'est un consentement, pas une déduction : on n'écrit pas aux gens parce qu'ils habitent
    quelque part, on écrit à ceux qui l'ont demandé. `actif=False` = il s'est désabonné ; la
    ligne reste, pour savoir qu'il l'a fait."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="abonnements_alerte")
    institution = models.ForeignKey("Institution", on_delete=models.CASCADE, related_name="abonnes_alerte")
    actif = models.BooleanField(default=True)
    date_creation = models.DateTimeField(auto_now_add=True)
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["utilisateur", "institution", "environment"], name="abonnement_alerte_unique"),
        ]

    def __str__(self) -> str:
        return f"Abonnement de {self.utilisateur_id} aux alertes de {self.institution.nom}"


class StatutAlertePopulation(models.TextChoices):
    EN_COURS = "EN_COURS", "Envoi en cours"
    TERMINEE = "TERMINEE", "Envoi terminé"


class AlertePopulation(EnvironmentScopedModel):
    """Une alerte envoyée aux habitants par une collectivité, et ce qu'elle est devenue.

    Ce n'est PAS l'alerte officielle (FR-Alert relève du préfet) : c'est le message de la
    commune à ceux qui ont demandé à le recevoir, et aux personnes déjà touchées par la crise.

    `bilan` garde, canal par canal, combien de personnes étaient joignables, combien de messages
    sont partis et pourquoi les autres ne le sont pas -- une alerte « envoyée » qui n'a touché
    personne est la pire des fausses assurances. Immuable : une alerte partie ne se corrige pas,
    on en envoie une autre."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey("Institution", on_delete=models.PROTECT, related_name="alertes_population")
    crise = models.ForeignKey("Crisis", on_delete=models.SET_NULL, null=True, blank=True, related_name="alertes_population")
    titre = EncryptedTextField(max_length=150)
    message = EncryptedTextField()
    urgent = models.BooleanField(default=True)
    canaux = models.JSONField(default=list)
    bilan = EncryptedJSONField(default=dict)
    #: Ce que l'alerte a demandé SUR LE TERRAIN : sirène, véhicule, relais, porte-à-porte — les
    #: moyens décrits dans « Alerte de la population » (18/11/2026). Une ligne par moyen coché.
    terrain = EncryptedJSONField(default=list, blank=True)
    destinataires = models.PositiveIntegerField(default=0)
    auteur = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="alertes_population")
    date_creation = models.DateTimeField(auto_now_add=True)
    #: L'envoi se fait en tâche de fond, personne par personne (22/12/2026) : parti dans la
    #: requête web, il était coupé au bout d'une minute sans laisser de trace. `jeton` désigne la
    #: tâche qui envoie (une reprise en change, l'ancienne s'arrête) ; `battement` dit qu'elle
    #: avance encore.
    statut = models.CharField(max_length=10, choices=StatutAlertePopulation.choices,
                              default=StatutAlertePopulation.TERMINEE)
    jeton = models.CharField(max_length=32, blank=True, default="")
    battement = models.DateTimeField(null=True, blank=True)
    termine_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_creation"]

    def __str__(self) -> str:
        return f"{timezone.localtime(self.date_creation):%d/%m/%Y %H:%M} — {self.titre}"


class EnvoiAlertePopulation(models.Model):
    """Un message d'une alerte aux habitants, pour une personne et un canal. Une seule ligne par
    (alerte, personne, canal) : une reprise ne renvoie pas ce qui est déjà parti, et l'écran
    montre où en est l'envoi. `parti` vide = envoi commencé, pas encore conclu."""

    id = models.BigAutoField(primary_key=True)
    alerte = models.ForeignKey(AlertePopulation, on_delete=models.CASCADE, related_name="envois")
    utilisateur = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    canal = models.CharField(max_length=12)
    parti = models.BooleanField(null=True, blank=True)
    echec = models.BooleanField(default=False)
    date = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["alerte", "utilisateur", "canal"],
                                               name="uq_envoi_alerte_population")]


class EvenementPCS(models.TextChoices):
    PRE_ALERTE = "PRE_ALERTE", "Pré-alerte"
    ACTIVATION = "ACTIVATION", "Activation du plan"
    SUIVI = "SUIVI", "Suivi"


class ServicePartenairePCS(models.TextChoices):
    SIDPC = "SIDPC", "SIDPC / cabinet du préfet"
    PERMANENCE = "PERMANENCE", "Permanence"
    COD = "COD", "COD (centre opérationnel départemental)"
    CODIS = "CODIS", "CODIS"
    CORG = "CORG", "CORG (gendarmerie)"
    CIC = "CIC", "CIC (police)"
    AUTRE = "AUTRE", "Autre"


class ContactActivationPCS(EnvironmentScopedModel):
    """Une adresse de la fiche d'un partenaire (préfecture, SDIS, gendarmerie…), prévenue
    automatiquement quand une commune de son secteur se met en pré-alerte, active son plan
    communal de sauvegarde ou le fait évoluer (05/12/2026, core/diffusion_pcs.py).

    La fiche appartient au partenaire : avec un compte, il tient ses adresses. Les communes
    complètent ce qu'il n'a pas mis -- ou, sans compte, la remplissent pour toutes les communes du
    secteur. Une adresse saisie par le partenaire (`ajoutee_par_institution` vide) ne se modifie
    pas depuis une mairie. Adresse chiffrée : jamais cherchée en SQL, comparée par son empreinte."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey(Institution, on_delete=models.CASCADE, related_name="contacts_activation_pcs")
    service = models.CharField(max_length=12, choices=ServicePartenairePCS.choices, default=ServicePartenairePCS.AUTRE)
    #: Précision libre : « Cabinet – bureau de la sécurité civile », « CODIS 42 »…
    libelle = models.CharField(max_length=120, blank=True, default="")
    email = EncryptedEmailField()
    email_bidx = models.CharField(max_length=64, db_index=True, default="")
    pre_alerte = models.BooleanField(default=True)
    activation = models.BooleanField(default=True)
    #: Points de situation, post-urgence, direction des opérations, fin de crise.
    suivi = models.BooleanField(default=True)
    actif = models.BooleanField(default=True)
    #: La commune qui a complété la fiche ; vide = le partenaire lui-même.
    ajoutee_par_institution = models.ForeignKey(Institution, on_delete=models.SET_NULL, null=True, blank=True,
                                                related_name="+")
    cree_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["service", "cree_le"]

    def save(self, *args, **kwargs):
        from .crypto_fields import blind_index
        self.email = (self.email or "").strip().lower()
        self.email_bidx = blind_index(self.email)
        super().save(*args, **kwargs)

    def recoit(self, evenement):
        return self.actif and {EvenementPCS.PRE_ALERTE: self.pre_alerte, EvenementPCS.ACTIVATION: self.activation,
                               EvenementPCS.SUIVI: self.suivi}.get(evenement, False)


class EnvoiActivationPCS(EnvironmentScopedModel):
    """Un message automatique parti vers une adresse (05/12/2026). Une même nouvelle ne part
    qu'une fois à la même adresse (empreinte), qu'elle vienne de la fiche du partenaire ou de
    l'annuaire de la commune. Porte le jeton des deux liens du message : « bien reçu » et
    « suivre en ligne » (créer son compte), qui ne conditionnent jamais l'envoi."""

    class Statut(models.TextChoices):
        ENVOYE = "ENVOYE", "Envoyé"
        ECHEC = "ECHEC", "Échec"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    crise = models.ForeignKey("Crisis", on_delete=models.CASCADE, related_name="envois_activation_pcs")
    commune = models.ForeignKey(Institution, on_delete=models.CASCADE, related_name="+")
    #: Le partenaire prévenu (fiche trouvée ou créée) ; vide pour une adresse d'annuaire sans fiche.
    destinataire = models.ForeignKey(Institution, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="activations_pcs_recues")
    destinataire_nom = models.CharField(max_length=255, blank=True, default="")
    #: Pour une adresse d'annuaire : quel genre de partenaire (prefecture, sdis, gendarmerie, sous_pref).
    genre = models.CharField(max_length=20, blank=True, default="")
    contact = models.ForeignKey(ContactActivationPCS, on_delete=models.SET_NULL, null=True, blank=True, related_name="envois")
    interlocuteur = models.ForeignKey("InterlocuteurAlertePCS", on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name="+")
    email = EncryptedEmailField()
    email_bidx = models.CharField(max_length=64, default="")
    evenement = models.CharField(max_length=12, choices=EvenementPCS.choices)
    #: Ce qui est annoncé, en clair : « Pré-alerte », « Point de situation n° 3 », « Fin de crise »…
    detail = models.CharField(max_length=200, blank=True, default="")
    cle = models.CharField(max_length=120)
    jeton = models.CharField(max_length=64, unique=True)
    statut = models.CharField(max_length=6, choices=Statut.choices, default=Statut.ENVOYE)
    envoye_le = models.DateTimeField(auto_now_add=True)
    accuse_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-envoye_le"]
        constraints = [models.UniqueConstraint(fields=["crise", "commune", "cle", "email_bidx"],
                                               name="envoi_activation_pcs_unique")]


class OuvertureCOD(EnvironmentScopedModel):
    """Le centre opérationnel départemental d'une préfecture est ouvert (05/12/2026). Tant
    qu'une ouverture n'est pas fermée, les adresses « COD » de la fiche de la préfecture
    reçoivent les activations de PCS ; fermé, elles ne reçoivent rien, et les autres adresses
    de la fiche (SIDPC, permanence…) continuent comme avant. Une ligne par ouverture : l'historique
    dit quand le COD a tourné."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    institution = models.ForeignKey(Institution, on_delete=models.CASCADE, related_name="ouvertures_cod")
    ouvert_le = models.DateTimeField(default=timezone.now)
    ouvert_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    ferme_le = models.DateTimeField(null=True, blank=True)
    ferme_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-ouvert_le"]
        constraints = [models.UniqueConstraint(fields=["institution"], condition=models.Q(ferme_le__isnull=True),
                                               name="une_ouverture_cod_en_cours")]

    @classmethod
    def en_cours(cls, institution):
        if institution is None:
            return None
        return cls.objects.filter(institution=institution, ferme_le__isnull=True).first()
