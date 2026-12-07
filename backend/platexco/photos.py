"""Photos d'annonce : reencodees a l'envoi.

Une photo prise au telephone porte dans ses metadonnees la position GPS, l'appareil, parfois
le nom de son proprietaire. On ne garde que les pixels : reencodage en JPEG, 1600 px au plus
sur le grand cote, orientation appliquee.
"""
import io

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError
from rest_framework.exceptions import ValidationError

TAILLE_MAX_OCTETS = 8 * 1024 * 1024
COTE_MAX = 1600
PHOTOS_PAR_ANNONCE = 6
FORMATS = {"JPEG", "PNG", "WEBP", "HEIF", "MPO"}


def preparer(fichier) -> ContentFile:
    if fichier.size > TAILLE_MAX_OCTETS:
        raise ValidationError({"fichier": "Photo trop lourde (8 Mo au plus)."})
    try:
        image = Image.open(fichier)
        if image.format not in FORMATS:
            raise ValidationError({"fichier": "Formats acceptés : JPEG, PNG, WEBP."})
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValidationError({"fichier": "Ce fichier n'est pas une image lisible."})
    image = ImageOps.exif_transpose(image)
    if image.mode not in ("RGB", "L"):
        fond = Image.new("RGB", image.size, (255, 255, 255))
        fond.paste(image, mask=image.convert("RGBA").split()[-1])
        image = fond
    image.thumbnail((COTE_MAX, COTE_MAX))
    sortie = io.BytesIO()
    image.convert("RGB").save(sortie, "JPEG", quality=82, optimize=True)
    return ContentFile(sortie.getvalue(), name="photo.jpg")
