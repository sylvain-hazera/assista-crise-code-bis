"""Le tableau des demandes et signalements d'une collectivité, en CSV ou en PDF (02/01/2027).

Une ligne par fiche, avec de quoi joindre la personne et aller chez elle. Les lignes viennent des
sérialiseurs de l'API : mêmes droits et même masquage en démonstration que l'écran."""
import csv
import io
import unicodedata
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .cellules_csv import ligne_sans_formule
from .registre_vulnerables_pdf import FILET, FOND_ENTETE, GRIS, SOMBRE, _CanevasNumerote

GENRES = {"Request": ("request", "Demande"), "Information": ("information", "Signalement")}

#: (clé, titre, largeur dans le PDF en mm — None : dans le CSV seulement).
COLONNES = (
    ("nom", "Nom", 28), ("prenom", "Prénom", 22), ("adresse", "Adresse (la plus proche du point)", 42),
    ("commune", "Commune", 26), ("telephone", "Téléphone", 24), ("mail", "Mail", 40), ("motif", "Motif", 24),
    ("description", "Description", 45), ("date_texte", "Reçu le", 21), ("genre", "Type", None), ("statut", "Statut", None),
    ("latitude", "Latitude", None), ("longitude", "Longitude", None),
)
TRIS = ("nom", "commune", "statut", "date", "titre")
#: Un texte long ne doit pas faire déborder une ligne du tableau d'une page entière.
LONGUEUR_PDF = 600


def _cle(texte):
    sans_accent = unicodedata.normalize("NFD", (texte or "").lower())
    return "".join(c for c in sans_accent if not unicodedata.combining(c))


def ligne(fiche, donnees, genre: str) -> dict:
    """`donnees` : la fiche telle que l'API la rend à l'appelant."""
    from .referentiel_adresses import la_plus_proche

    suffixe, libelle = GENRES[genre]
    latitude, longitude = donnees.get("latitude"), donnees.get("longitude")
    adresse = la_plus_proche(latitude, longitude) if latitude is not None and longitude is not None else None
    titre, texte = (donnees.get("title") or "").strip(), (donnees.get("description") or "").strip()
    motif = str(fiche.request_type if genre == "Request" else fiche.information_type)
    automatique = titre.startswith(motif)   # « Maison inondée — Mios » : déjà dans deux colonnes
    return {
        "id": str(fiche.id), "genre": libelle, "titre": titre,
        "nom": donnees.get(f"last_name_{suffixe}") or "", "prenom": donnees.get(f"first_name_{suffixe}") or "",
        "adresse": str(adresse) if adresse else "", "commune": donnees.get("commune") or "",
        "telephone": donnees.get(f"phone_{suffixe}") or "", "mail": donnees.get(f"email_{suffixe}") or "",
        # Un signalement n'a qu'un titre.
        "description": texte if texte and (automatique or texte == titre) else " — ".join(t for t in (titre, texte) if t),
        "motif": motif,
        "statut": fiche.get_status_display(),
        "date": fiche.created_at, "date_texte": timezone.localtime(fiche.created_at).strftime("%d/%m/%Y %H:%M"),
        "latitude": f"{latitude:.6f}" if latitude is not None else "", "longitude": f"{longitude:.6f}" if longitude is not None else "",
    }


def trier(lignes: list[dict], tri: str, croissant: bool) -> list[dict]:
    if tri not in TRIS:
        tri, croissant = "date", False
    def cle(l):
        return l["date"] if tri == "date" else (_cle(l[tri]), _cle(l["prenom"]) if tri == "nom" else "")
    return sorted(lignes, key=cle, reverse=not croissant)


def en_csv(lignes: list[dict]) -> str:
    sortie = io.StringIO()
    sortie.write("\ufeff")   # Excel reconnaît l'UTF-8
    ecrivain = csv.writer(sortie, delimiter=";")
    ecrivain.writerow([titre for _, titre, _ in COLONNES])
    ecrivain.writerows(ligne_sans_formule([l[cle] for cle, _, _ in COLONNES]) for l in lignes)
    return sortie.getvalue()


_TITRE = ParagraphStyle("sig_titre", fontName="Helvetica-Bold", fontSize=15, textColor=SOMBRE, leading=19)
_SOUS = ParagraphStyle("sig_sous", fontName="Helvetica", fontSize=9.5, textColor=GRIS, leading=13)
_CELLULE = ParagraphStyle("sig_cellule", fontName="Helvetica", fontSize=8, textColor=SOMBRE, leading=10, splitLongWords=1)
_ENTETE = ParagraphStyle("sig_entete", fontName="Helvetica-Bold", fontSize=8, textColor=SOMBRE, leading=10)


def en_pdf(lignes: list[dict], *, titre: str, institution: str, edite_par: str) -> bytes:
    maintenant = timezone.localtime().strftime("%d/%m/%Y à %H:%M")
    colonnes = [(cle, nom, largeur) for cle, nom, largeur in COLONNES if largeur]
    table = [[Paragraph(escape(nom), _ENTETE) for _, nom, _ in colonnes]]
    for l in lignes:
        cellules = []
        for cle, _, _ in colonnes:
            texte = str(l[cle])
            if cle == "adresse" and not texte and l["latitude"]:
                texte = f"Point GPS : {l['latitude']}, {l['longitude']}"
            if len(texte) > LONGUEUR_PDF:
                texte = texte[:LONGUEUR_PDF].rstrip() + "… (suite dans le CSV)"
            cellules.append(Paragraph(escape(texte).replace("\n", "<br/>"), _CELLULE))
        table.append(cellules)
    tableau = Table(table, colWidths=[largeur * mm for _, _, largeur in colonnes], repeatRows=1)
    tableau.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), FOND_ENTETE), ("GRID", (0, 0), (-1, -1), 0.5, FILET), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    nombre = f"{len(lignes)} fiche{'s' if len(lignes) > 1 else ''}"
    contenu = [
        Paragraph(escape(titre), _TITRE),
        Paragraph(f"{escape(institution + ' — ') if institution else ''}édité le {maintenant} par {escape(edite_par)} — {nombre}", _SOUS),
        Paragraph("Données personnelles : document réservé au service, à détruire après usage.", _SOUS),
        Spacer(1, 4 * mm), tableau,
    ]
    tampon = io.BytesIO()
    document = SimpleDocTemplate(tampon, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                                 topMargin=12 * mm, bottomMargin=15 * mm, title=titre, author=edite_par)
    pied = f"{titre} — {institution + ' — ' if institution else ''}édité le {maintenant}"
    document.build(contenu, canvasmaker=lambda *args, **kwargs: _CanevasNumerote(*args, pied=pied, **kwargs))
    return tampon.getvalue()
