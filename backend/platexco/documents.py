"""Les papiers d'un echange et le recapitulatif, en PDF.

Au plus simple (decision du 06/12/2026) :
- un don (un panneau, le sable restant d'un chantier) : un bon de remise d'une page, facultatif,
  pour la sortie d'inventaire ;
- un pret de materiel : une convention de pret pre-remplie ;
- un service avec agent : une convention de mise a disposition pre-remplie.
Ces modeles sont des trames a faire relire par un juriste avant ouverture du service.
"""
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

from .models import Nature, TypeAnnonce

ORANGE = colors.HexColor("#E8590C")
ANTHRACITE = colors.HexColor("#2B2F33")
GRIS = colors.HexColor("#E9E5E1")

_styles = getSampleStyleSheet()
TITRE = ParagraphStyle("titre", parent=_styles["Title"], textColor=ANTHRACITE, fontSize=18,
                       leading=22, alignment=0, spaceAfter=4)
SOUS_TITRE = ParagraphStyle("sous", parent=_styles["Normal"], textColor=ORANGE, fontSize=10,
                            leading=13, fontName="Helvetica-Bold")
H2 = ParagraphStyle("h2", parent=_styles["Heading2"], textColor=ANTHRACITE, fontSize=12,
                    leading=15, spaceBefore=10, spaceAfter=4)
CORPS = ParagraphStyle("corps", parent=_styles["Normal"], fontSize=10, leading=14)
PETIT = ParagraphStyle("petit", parent=CORPS, fontSize=8, leading=11, textColor=colors.HexColor("#5F5A55"))


def _p(texte, style=CORPS):
    return Paragraph(escape(str(texte or "")).replace("\n", "<br/>"), style)


def _bandeau(canvas, doc, pied="Document généré par Platexco."):
    canvas.saveState()
    largeur, hauteur = A4
    canvas.setFillColor(ORANGE)
    canvas.rect(0, hauteur - 14 * mm, largeur, 14 * mm, fill=1, stroke=0)
    # Chevrons de signalisation, discrets, dans le coin.
    canvas.setFillColor(colors.white)
    for i in range(4):
        x = largeur - 60 * mm + i * 12 * mm
        canvas.saveState()
        p = canvas.beginPath()
        p.moveTo(x, hauteur - 14 * mm)
        p.lineTo(x + 5 * mm, hauteur - 14 * mm)
        p.lineTo(x + 12 * mm, hauteur)
        p.lineTo(x + 7 * mm, hauteur)
        p.close()
        canvas.setFillAlpha(0.35)
        canvas.drawPath(p, fill=1, stroke=0)
        canvas.restoreState()
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 13)
    canvas.drawString(15 * mm, hauteur - 9.5 * mm, "PLATEXCO")
    canvas.setFont("Helvetica", 8)
    canvas.drawString(43 * mm, hauteur - 9.5 * mm, "Plateforme d'échange des collectivités")
    canvas.setFillColor(colors.HexColor("#5F5A55"))
    canvas.setFont("Helvetica", 7.5)
    canvas.drawString(15 * mm, 10 * mm, pied)
    canvas.drawRightString(largeur - 15 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def _construire(elements, pied="Document généré par Platexco.") -> bytes:
    tampon = io.BytesIO()
    doc = SimpleDocTemplate(tampon, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=24 * mm, bottomMargin=18 * mm, title="Platexco")

    def page(canvas, d):
        _bandeau(canvas, d, pied)
    doc.build(elements, onFirstPage=page, onLaterPages=page)
    return tampon.getvalue()


def _etoiles(n):
    # Pas de glyphe etoile dans les polices de base de reportlab : en toutes lettres.
    return f"{n} étoile" + ("s" if n > 1 else "")


def _table(lignes, largeurs):
    t = Table(lignes, colWidths=largeurs)
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), "Helvetica", 9),
        ("FONT", (0, 0), (0, -1), "Helvetica-Bold", 9),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, GRIS),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def _signatures(fournisseur, beneficiaire):
    t = Table([[_p(f"Pour {fournisseur}\nNom, qualité, date et signature"),
                _p(f"Pour {beneficiaire}\nNom, qualité, date et signature")],
               ["", ""]], colWidths=[87 * mm, 87 * mm], rowHeights=[None, 28 * mm])
    t.setStyle(TableStyle([("BOX", (0, 0), (0, -1), 0.6, ANTHRACITE),
                           ("BOX", (1, 0), (1, -1), 0.6, ANTHRACITE),
                           ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


def _periode(e):
    if e.debut and e.fin:
        return f"du {e.debut:%d/%m/%Y} au {e.fin:%d/%m/%Y}"
    if e.debut:
        return f"à partir du {e.debut:%d/%m/%Y}"
    return "à convenir entre les parties"


def document_echange(e) -> tuple[str, bytes]:
    f, b = e.fournisseur.nom, e.beneficiaire.nom
    if e.type == TypeAnnonce.DON:
        titre, nom = "Bon de remise", "bon-de-remise"
        articles = [
            ("Objet", f"{f} remet gracieusement à {b} : {e.titre}."),
            ("Sortie d'inventaire", "Si le bien figure à l'inventaire, la collectivité qui donne en "
             "assure la sortie selon ses règles (décision ou délibération le cas échéant)."),
            ("Enlèvement", "L'enlèvement est assuré par la collectivité bénéficiaire, à la date convenue."),
            ("État", "Le bien est remis en l'état, sans garantie."),
        ]
    elif e.nature == Nature.SERVICE:
        titre, nom = "Convention de mise à disposition", "convention-mise-a-disposition"
        articles = [
            ("Objet", f"{f} met à disposition de {b} le service suivant : {e.titre}."),
            ("Durée", f"La mise à disposition a lieu {_periode(e)}."),
            ("Agents", "Les agents restent placés sous l'autorité hiérarchique de leur collectivité "
             "d'origine, qui conserve leur rémunération, leur couverture et la responsabilité de "
             "leurs conditions de travail. La collectivité d'accueil organise le travail sur place "
             "et veille à la sécurité du chantier."),
            ("Matériel", "Le matériel éventuellement fourni avec le service reste sous la conduite "
             "des agents de la collectivité d'origine."),
            ("Assurance et responsabilité", "Chaque collectivité garde sa propre assurance responsabilité "
             "civile. Les dommages causés aux tiers du fait du chantier relèvent de la collectivité d'accueil, "
             "sauf faute propre des agents mis à disposition."),
            ("Contrepartie", "Aucune contrepartie financière. Valeur indicative sur Platexco : "
             f"{e.etoiles} étoile(s)." + (f" En retour : {e.contrepartie}." if e.contrepartie else "")),
        ]
    else:
        titre, nom = "Convention de prêt", "convention-de-pret"
        articles = [
            ("Objet", f"{f} prête à {b} : {e.titre}."),
            ("Durée", f"Le prêt a lieu {_periode(e)}."),
            ("État des lieux", "Un état contradictoire est dressé au départ et au retour "
             "(photographies conseillées)."),
            ("Usage", "L'emprunteur utilise le bien conformément à sa destination, ne le prête pas à un "
             "tiers et le restitue dans l'état où il l'a reçu, propre, à la date convenue."),
            ("Assurance et responsabilité", "L'emprunteur assure le bien pendant le prêt et répond des "
             "dégradations autres que l'usure normale. Il vérifie que son contrat couvre les biens "
             "confiés."),
            ("Transport", "Le transport aller et retour est à la charge de l'emprunteur, sauf accord contraire."),
            ("Contrepartie", "Aucune contrepartie financière. Valeur indicative sur Platexco : "
             f"{e.etoiles} étoile(s)." + (f" En retour : {e.contrepartie}." if e.contrepartie else "")),
        ]
    elements = [
        _p(titre, TITRE),
        _p(f"Échange Platexco n° {str(e.id)[:8].upper()}" + (f" - entraide de crise : {e.crise.name}" if e.crise_id else ""), SOUS_TITRE),
        Spacer(1, 8),
        _table([
            ["Fournisseur", _p(f)], ["Bénéficiaire", _p(b)], ["Objet", _p(e.titre)],
            ["Période", _p(_periode(e))], ["Valeur", _p(f"{_etoiles(e.etoiles)} sur 5")],
        ], [40 * mm, 134 * mm]),
    ]
    for i, (intitule, texte) in enumerate(articles, 1):
        elements += [_p(f"Article {i} - {intitule}", H2), _p(texte)]
    if e.message:
        elements += [_p("Précisions", H2), _p(e.message)]
    elements += [Spacer(1, 14), _signatures(f, b)]
    pied = "Document généré par Platexco - modèle à faire valider par votre service juridique."
    return f"platexco-{nom}-{str(e.id)[:8]}.pdf", _construire(elements, pied)


def _bloc_compte(intitule, c):
    return _table([
        [intitule, ""],
        ["Échanges", str(c["echanges"])],
        ["Prêts / échanges / dons", f"{c['par_type']['PRET']} / {c['par_type']['ECHANGE']} / {c['par_type']['DON']}"],
        ["Étoiles fournies", str(c["etoiles_fournies"])],
        ["Étoiles reçues", str(c["etoiles_recues"])],
        ["Collectivités partenaires", str(c["partenaires"])],
    ], [60 * mm, 25 * mm])


def recap_pdf(r) -> bytes:
    elements = [
        _p(f"Récapitulatif - {r['libelle']}", TITRE),
        _p(r["institution"]["nom"], SOUS_TITRE),
        _p(f"Du {r['debut'][8:10]}/{r['debut'][5:7]}/{r['debut'][:4]} au "
           f"{r['fin'][8:10]}/{r['fin'][5:7]}/{r['fin'][:4]}. Seuls les échanges validés par les deux "
           "collectivités sont comptés.", PETIT),
        Spacer(1, 8),
    ]
    blocs = Table([[_bloc_compte("Quotidien", r["quotidien"]), _bloc_compte("Entraide de crise", r["crise"])]],
                  colWidths=[87 * mm, 87 * mm])
    blocs.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    elements.append(blocs)
    if r.get("trimestres"):
        elements.append(_p("Trimestre par trimestre", H2))
        lignes = [["", "Échanges", "Fournies", "Reçues", "Crise : échanges"]]
        for t in r["trimestres"]:
            q, c = t["quotidien"], t["crise"]
            lignes.append([t["libelle"], q["echanges"], q["etoiles_fournies"], q["etoiles_recues"], c["echanges"]])
        t = Table(lignes, colWidths=[44 * mm, 30 * mm, 30 * mm, 30 * mm, 40 * mm])
        t.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica", 9),
                               ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9),
                               ("BACKGROUND", (0, 0), (-1, 0), GRIS),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.4, GRIS)]))
        elements.append(t)
    elements.append(_p("Détail", H2))
    if not r["detail"]:
        elements.append(_p("Aucun échange validé sur la période."))
    else:
        lignes = [["Date", "Objet", "Sens", "Partenaire", "Étoiles"]]
        for d in r["detail"]:
            sens = "Fourni" if d["sens"] == "FOURNI" else "Reçu"
            if d["crise"]:
                sens += " (crise)"
            lignes.append([f"{d['date'][8:10]}/{d['date'][5:7]}", _p(d["titre"], PETIT), sens,
                           _p(d["partenaire"], PETIT), str(d["etoiles"])])
        t = Table(lignes, colWidths=[16 * mm, 66 * mm, 24 * mm, 52 * mm, 16 * mm], repeatRows=1)
        t.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica", 8.5),
                               ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5),
                               ("BACKGROUND", (0, 0), (-1, 0), GRIS), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.4, GRIS)]))
        elements.append(t)
    elements += [Spacer(1, 10), _p("Platexco ne calcule pas de solde : les prêts circulent d'une collectivité "
                                   "à l'autre, et l'entraide ne se mesure pas au budget de chacun.", PETIT)]
    return _construire(elements)
