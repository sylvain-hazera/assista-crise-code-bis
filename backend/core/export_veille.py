"""Export PDF de la page « Veille du territoire » (Sylvain, 01/01/2027).

L'écran envoie ce qu'il affiche, en blocs (titres, textes, tableaux) ; le serveur ne fait que la mise
en page. Le document dit ainsi la même chose que la page, heure des relevés comprise. Rien n'est gardé."""
import io
import json
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone
from rest_framework import permissions
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

BLOCS_MAX, TEXTE_MAX, LIGNES_MAX, COLONNES_MAX, CARACTERES_MAX = 6000, 20_000, 1500, 15, 1_200_000
FICHIER_MAX = 4 * 1024 * 1024
POLICES = ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")


def _polices():
    """DejaVu sait écrire « ≥ », « → », « − » ; sans elle, Helvetica."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFError, TTFont

    try:
        if "VeilleTexte" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("VeilleTexte", POLICES[0]))
            pdfmetrics.registerFont(TTFont("VeilleGras", POLICES[1]))
        return "VeilleTexte", "VeilleGras"
    except (TTFError, OSError):
        return "Helvetica", "Helvetica-Bold"


def valider(blocs):
    if not isinstance(blocs, list) or not blocs or len(blocs) > BLOCS_MAX:
        raise ValidationError({"blocs": "Rien à exporter, ou page trop longue."})
    total, propres = 0, []
    for b in blocs:
        genre = b.get("genre") if isinstance(b, dict) else None
        if genre in ("titre", "texte"):
            textes = [b.get("texte")]
        elif genre == "tableau":
            lignes = b.get("lignes")
            if (not isinstance(lignes, list) or not 0 < len(lignes) <= LIGNES_MAX
                    or any(not isinstance(ligne, list) or not 0 < len(ligne) <= COLONNES_MAX for ligne in lignes)):
                raise ValidationError({"blocs": "Tableau illisible ou trop grand."})
            textes = [c for ligne in lignes for c in ligne]
        else:
            raise ValidationError({"blocs": "Bloc inconnu."})
        if any(not isinstance(t, str) or len(t) > TEXTE_MAX for t in textes):
            raise ValidationError({"blocs": "Texte illisible ou trop long."})
        total += sum(map(len, textes))
        if total > CARACTERES_MAX:
            raise ValidationError({"blocs": "Page trop longue."})
        niveau = b.get("niveau")
        propres.append({**b, "niveau": niveau if niveau in (2, 3, 4) else 2})
    return propres


def composer(blocs, maintenant=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    texte, gras = _polices()
    edite = f"{timezone.localtime(maintenant or timezone.now()):%d/%m/%Y à %H:%M}"

    def style(nom, police=texte, taille=9, avant=0, apres=1.5, **autres):
        return ParagraphStyle(nom, fontName=police, fontSize=taille, leading=taille * 1.35, spaceBefore=avant * mm,
                              spaceAfter=apres * mm, **autres)
    styles = {2: style("v2", gras, 13, 5, 2, keepWithNext=1), 3: style("v3", gras, 10.5, 3, 1.5, keepWithNext=1),
              4: style("v4", gras, 9.5, 2, 1, keepWithNext=1)}
    corps, cellule, entete = style("vc"), style("vt", taille=8, apres=0), style("ve", gras, 8, apres=0)
    puce = style("vp", leftIndent=4 * mm, bulletIndent=1 * mm)
    largeur = 180 * mm
    suite = [Paragraph("Veille du territoire", style("v1", gras, 18, 0, 1)),
             Paragraph(f"Édité le {edite} (heure de Paris) avec Assista-Crise, d'après la page affichée.", corps), Spacer(1, 2 * mm)]
    for b in blocs:
        if b["genre"] == "titre":
            suite.append(Paragraph(escape(b["texte"]), styles[b["niveau"]]))
        elif b["genre"] == "texte":
            suite.append(Paragraph(escape(b["texte"]), puce, bulletText="•") if b.get("puce") else Paragraph(escape(b["texte"]), corps))
        else:
            n = max(map(len, b["lignes"]))
            # Largeur selon le texte le plus long, sans qu'une colonne en écrase une autre.
            poids = [min(40, max(8, *(len(ligne[i]) if i < len(ligne) else 0 for ligne in b["lignes"]))) for i in range(n)]
            tableau = Table([[Paragraph(escape(c), entete if rang == 0 else cellule) for c in ligne + [""] * (n - len(ligne))]
                             for rang, ligne in enumerate(b["lignes"])],
                            colWidths=[largeur * p / sum(poids) for p in poids], repeatRows=1)
            tableau.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
                                         ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                                         ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            suite += [tableau, Spacer(1, 2 * mm)]

    def pied(canvas, document):
        canvas.saveState()
        canvas.setFont(texte, 7.5)
        canvas.drawString(15 * mm, 8 * mm, f"Veille du territoire, {edite}")
        canvas.drawRightString(195 * mm, 8 * mm, f"Page {document.page}")
        canvas.restoreState()
    tampon = io.BytesIO()
    SimpleDocTemplate(tampon, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=15 * mm,
                      title="Veille du territoire", author="Assista-Crise").build(suite, onFirstPage=pied, onLaterPages=pied)
    return tampon.getvalue()


class ExportVeillePdfView(APIView):
    """POST, pièce jointe `page` : [{genre: titre|texte|tableau, niveau?, texte?, puce?, lignes?}] en
    JSON. En pièce jointe et non dans le corps : le pare-feu s'arrête à mille valeurs JSON."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        fichier = request.FILES.get("page")
        if fichier is None or fichier.size > FICHIER_MAX:
            raise ValidationError({"page": "Rien à exporter, ou page trop longue."})
        try:
            blocs = json.loads(fichier.read().decode("utf-8"))
        except (ValueError, RecursionError):
            raise ValidationError({"page": "Page illisible."}) from None
        reponse = HttpResponse(composer(valider(blocs)), content_type="application/pdf")
        reponse["Content-Disposition"] = 'attachment; filename="veille-du-territoire.pdf"'
        reponse["Cache-Control"] = "no-store"
        return reponse
