# Socle des modèles : chemins d'envoi de fichiers, jetons, environnement, choix partagés.
#
# Module sorti de core/models.py, qui réexporte tous ses noms : `from core.models import …` marche
# toujours, et les migrations continuent de citer core.models. Le code a été déplacé tel quel.
# Règle à garder : ne jamais importer core.models au premier niveau d'ici (import circulaire).
import secrets
import uuid
import os
from django.db import models


# Nom de fichier stocké = UUID : pas de collision, pas de fuite via le nom d'origine, pas de
# dépassement de max_length (100). Une fonction par champ : upload_to doit être une fonction nommée
# pour les migrations.
#: Extensions gardées au rangement d'un fichier déposé (22/12/2026). Le nom venait tel quel du
#: déposant : un fichier rangé en « .html » ou « .svg » repart sous un type que le navigateur
#: exécute. Toute autre extension devient « .bin » ; le contenu, lui, est contrôlé à part.
EXTENSIONS_RANGEES = frozenset({
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".pdf", ".txt", ".csv", ".json", ".zip",
    ".doc", ".docx", ".odt", ".xls", ".xlsx", ".ods", ".ppt", ".pptx", ".odp", ".gpx", ".kml", ".geojson",
    ".mp3", ".m4a", ".ogg", ".wav", ".mp4", ".mov",
})


def extension_sure(filename):
    extension = os.path.splitext(filename or "")[1].lower()
    return extension if extension in EXTENSIONS_RANGEES else ".bin"


def secure_user_photo_path(instance, filename):
    extension = extension_sure(filename)
    return f"photos/{uuid.uuid4()}{extension}"


# Logo public (en-tête du site) : préfixe non bloqué par proxy/nginx.conf. Ne jamais y ranger un
# fichier sensible.
def institution_branding_path(instance, filename):
    extension = extension_sure(filename)
    return f"branding/{uuid.uuid4()}{extension}"


def secure_crisis_photo_path(instance, filename):
    extension = extension_sure(filename)
    return f"photos/crises/{uuid.uuid4()}{extension}"


def secure_demande_photo_path(instance, filename):
    extension = extension_sure(filename)
    return f"photos/demandes/{uuid.uuid4()}{extension}"


def secure_demande_galerie_photo_path(instance, filename):
    extension = extension_sure(filename)
    return f"photos/demandes/galerie/{uuid.uuid4()}{extension}"


def secure_information_photo_path(instance, filename):
    extension = extension_sure(filename)
    return f"photos/informations/{uuid.uuid4()}{extension}"


def secure_animaux_photo_path(instance, filename):
    extension = extension_sure(filename)
    return f"photos/animaux/{uuid.uuid4()}{extension}"


def secure_offre_photo_path(instance, filename):
    extension = extension_sure(filename)
    return f"photos/offres/{uuid.uuid4()}{extension}"


def secure_controle_vehicule_photo_path(instance, filename):
    extension = extension_sure(filename)
    return f"photos/controles_vehicules/{uuid.uuid4()}{extension}"


def secure_offre_galerie_photo_path(instance, filename):
    extension = extension_sure(filename)
    return f"photos/offres/galerie/{uuid.uuid4()}{extension}"


def secure_recherche_personne_photo_path(instance, filename):
    extension = extension_sure(filename)
    return f"recherches/{uuid.uuid4()}{extension}"


class UserRole(models.TextChoices):
    """Rôles des utilisateurs"""
    ADMINISTRATOR = "ADMIN", "Administrateur"
    LOCAL_AUTHORITY = "AUT_LOCALE", "Autorité locale"
    ORGANIZED_RESCUE = "SECOURS", "Secours organisés"
    REGULATEUR = "REGULATEUR", "Régulateur de crise"
    SIMPLE_USER = "UTIL_SIMPLE", "Utilisateur"


class Status(models.TextChoices):
    """Statuts des demandes, offres et informations"""
    UNPROCESSED = "NON_TRAITEE", "Non traitée"
    IN_PROGRESS = "EN_COURS", "En cours de traitement"
    PROCESSED = "TRAITEE", "Traitée"
    AVAILABLE = "DISPONIBLE", "Disponible"
    UNAVAILABLE = "INDISPONIBLE", "Indisponible"


class Environment(models.TextChoices):
    """PROD et DEMO partagent le backend mais jamais les données de contenu ; le vocabulaire
    partagé (types, compétences, catalogue) n'a pas ce champ."""
    PROD = "PROD", "Production"
    DEMO = "DEMO", "Démonstration"


class EnvironmentScopedModel(models.Model):
    """Base commune à toutes les données "de contenu" isolées entre PROD et DEMO — voir
    Environment. `EnvironmentScopedViewSetMixin` (views.py) filtre automatiquement dessus."""
    # `editable=False` : l'API le rend en lecture seule partout (22/12/2026). Il se modifiait par
    # PATCH, et une crise d'exercice pouvait passer en production.
    environment = models.CharField(max_length=4, choices=Environment.choices, default=Environment.PROD,
                                   editable=False)

    class Meta:
        abstract = True


class Beneficiaire(models.TextChoices):
    """« Pour qui » (27/11/2026) : le second axe du classement « quoi + pour qui ». La famille
    dit l'action (évacuer, héberger, soigner, nourrir...), le bénéficiaire dit pour qui. Ainsi
    « transport d'animaux » et « animaux à évacuer » ne sont qu'un seul chemin : Évacuation +
    animaux. Jamais de type qui mélange les deux axes."""
    PERSONNES = "PERSONNES", "Personnes"
    ANIMAUX = "ANIMAUX", "Animaux"
    BIENS = "BIENS", "Biens"


class CategorieAnimaux(models.TextChoices):
    """Troisième niveau, facultatif, quand le bénéficiaire est ANIMAUX : il oriente vers une
    équipe spécialisée (une évacuation de chevaux demande un van, pas une caisse de transport)."""
    COMPAGNIE = "COMPAGNIE", "Animaux de compagnie"
    EQUIDES = "EQUIDES", "Équidés"
    BETAIL = "BETAIL", "Bétail"
    VOLAILLES = "VOLAILLES", "Volailles"
    AUTRES = "AUTRES", "Autres animaux"


#: Codes radio (⚑BES) des bénéficiaires et des catégories d'animaux.
CODE_BENEFICIAIRE = {"PERSONNES": "P", "ANIMAUX": "A", "BIENS": "B"}
CODE_CATEGORIE_ANIMAUX = {"COMPAGNIE": "CO", "EQUIDES": "EQ", "BETAIL": "BE", "VOLAILLES": "VO", "AUTRES": "AU"}


class Creneau(models.TextChoices):
    MATIN = "MATIN", "Matin"
    MIDI = "MIDI", "Midi"
    SOIR = "SOIR", "Soir"
    NUIT = "NUIT", "Nuit"


class PosteCellule(models.TextChoices):
    """Les trois postes de la page Cellule de crise (29/11/2026), nommés comme les cellules des
    organigrammes types du guide PCS 2024 (annexe 7). Une personne peut tenir les trois (petite
    commune), plusieurs peuvent tenir le même (grande commune) : voir TenuePoste."""
    SOUTIEN = "SOUTIEN", "Soutien des populations"
    LOGISTIQUE = "LOGISTIQUE", "Logistique et moyens"
    COORDINATION = "COORDINATION", "Coordination (RAC)"

def secure_document_path(instance, filename):

    extension = extension_sure(filename)

    return (
        f"documents/"
        f"{uuid.uuid4()}"
        f"{extension}"
    )


def secure_recherche_photo_path(
    instance,
    filename
):

    extension = extension_sure(filename)

    return (
        f"recherches/"
        f"{uuid.uuid4()}"
        f"{extension}"
    )


def _jeton_collectivite():
    import secrets
    return secrets.token_urlsafe(32)


def _jeton_invitation():
    """Jeton d'invitation : 32 octets d'aléa cryptographique, URL-safe.

    `secrets` et non `random` : ce jeton vaut droit d'entrée dans le circuit de recrutement
    d'une association, un générateur prévisible permettrait de le devenir sans invitation."""
    return secrets.token_urlsafe(32)
