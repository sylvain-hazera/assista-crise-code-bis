# Dossier de presentation Assista-Crise, version decembre 2026 (projet labellise JNR 2026).
import sys
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_JUSTIFY, TA_CENTER
from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle, Image, PageBreak, NextPageTemplate, KeepTogether,
                                HRFlowable, CondPageBreak)


CAPT = "/home/sylvain/manuel-assista/captures/manuel/"

TEAL = colors.HexColor("#1aa594")
NUIT = colors.HexColor("#1f3a3d")
PALE = colors.HexColor("#e6f4f2")
TEXTE = colors.HexColor("#2b3436")
GRIS = colors.HexColor("#5f6b6d")
W, H = A4
M = 18 * mm

st = {
    "corps": ParagraphStyle("corps", fontName="Helvetica", fontSize=9.6, leading=13.6,
                            textColor=TEXTE, alignment=TA_JUSTIFY, spaceAfter=6),
    "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=NUIT,
                         spaceBefore=10, spaceAfter=4),
    "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=TEAL,
                         spaceBefore=8, spaceAfter=3),
    "puce": ParagraphStyle("puce", fontName="Helvetica", fontSize=9.6, leading=13.4, textColor=TEXTE,
                           leftIndent=12, bulletIndent=2, spaceAfter=2),
    "cit": ParagraphStyle("cit", fontName="Helvetica-Oblique", fontSize=9.4, leading=13, textColor=GRIS,
                          leftIndent=14, rightIndent=14, spaceAfter=8),
    "leg": ParagraphStyle("leg", fontName="Helvetica-Oblique", fontSize=8.6, leading=11.5,
                          textColor=GRIS, spaceBefore=4, spaceAfter=10),
    "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=8.8, leading=11.6, textColor=TEXTE),
    "cellb": ParagraphStyle("cellb", fontName="Helvetica-Bold", fontSize=8.8, leading=11.6, textColor=NUIT),
    "chiffre": ParagraphStyle("chiffre", fontName="Helvetica-Bold", fontSize=17, leading=20,
                              textColor=TEAL, alignment=TA_CENTER),
    "chiffrel": ParagraphStyle("chiffrel", fontName="Helvetica", fontSize=7.6, leading=9.6,
                               textColor=GRIS, alignment=TA_CENTER),
    "encart": ParagraphStyle("encart", fontName="Helvetica-Bold", fontSize=9.8, leading=13.6,
                             textColor=NUIT, alignment=TA_JUSTIFY),
}


def P(t, s="corps"):
    return Paragraph(t, st[s])


def puces(items):
    return [Paragraph(i, st["puce"], bulletText="•") for i in items]


def titre(t):
    return [CondPageBreak(55 * mm), P(t, "h1"), HRFlowable(width="100%", thickness=0.8, color=TEAL, spaceAfter=8)]


def encart(t):
    tb = Table([[P(t, "encart")]], colWidths=[W - 2 * M])
    tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), PALE),
                            ("LINEBEFORE", (0, 0), (0, -1), 3, TEAL),
                            ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                            ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    return tb


def tableau(lignes, largeurs, entete=True):
    data = [[P(c, "cellb" if (entete and i == 0) or j == 0 else "cell") for j, c in enumerate(l)]
            for i, l in enumerate(lignes)]
    tb = Table(data, colWidths=largeurs, repeatRows=1 if entete else 0)
    style = [("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9dedb")),
             ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    if entete:
        style.append(("BACKGROUND", (0, 0), (-1, 0), PALE))
    tb.setStyle(TableStyle(style))
    return tb


def chiffres(items):
    l = W - 2 * M
    haut = [P(a, "chiffre") for a, _ in items]
    bas = [P(b, "chiffrel") for _, b in items]
    tb = Table([haut, bas], colWidths=[l / len(items)] * len(items))
    tb.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, TEAL),
                            ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9dedb")),
                            ("BACKGROUND", (0, 0), (-1, 0), PALE),
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return tb


def capture(nom, legende, titre_c):
    l = W - 2 * M
    img = Image(CAPT + nom + ".png", width=l, height=l * 1200 / 1920)
    return KeepTogether([P(titre_c, "h2"), img, P(legende, "leg")])




# Logo officiel du kit de communication de la Journee nationale de la resilience (« Face aux
# risques, agissons », kit DGSCGC). Mini-charte de septembre 2024 : une seule fois par face,
# jamais modifie, 27 mm de large au moins, version couleurs sur fond blanc.
import os as _os
LOGO_JNR = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "logo-face-aux-risques-agissons.png")
LOGO_JNR_RATIO = 818 / 2005


def logo_jnr(c, x, y, largeur=48 * mm):
    """Pose le logo, coin bas gauche en (x, y), sur le fond blanc de la couverture."""
    c.drawImage(LOGO_JNR, x, y, width=largeur, height=largeur * LOGO_JNR_RATIO, mask="auto")
