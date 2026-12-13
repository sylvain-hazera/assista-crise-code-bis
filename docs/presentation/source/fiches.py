# Trois fiches "Debuter" tirees du guide : ma crise, mon PCS, Platexco.
import sys
sys.path.insert(0, "/d")
from commun import *  # noqa: F401,F403

SRC = open("/d/guide.py", encoding="utf-8").read().splitlines()


def bloc(debut, fin):
    """Code du guide entre deux marqueurs de section (lignes 1-indexees incluses/exclues)."""
    return "\n".join(SRC[debut - 1:fin - 1])


# Les helpers du guide (petite_capture, etapes) sans sa couverture ni son document.
exec(bloc(9, 26))  # noqa: S102


def fabriquer(sortie, haut, l1, l2, sous, lignes, entete, code):
    def couverture(c, doc):
        c.saveState()
        c.setFillColor(TEAL)
        c.rect(0, H - 62 * mm, 62 * mm, 62 * mm, stroke=0, fill=1)
        c.setFillColor(NUIT)
        c.rect(62 * mm, H - 62 * mm, W - 62 * mm, 62 * mm, stroke=0, fill=1)
        c.setStrokeColor(colors.white)
        c.setLineWidth(1.5)
        c.circle(31 * mm, H - 31 * mm, 12 * mm, stroke=1, fill=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 15)
        c.drawCentredString(31 * mm, H - 33.5 * mm, "AC")
        c.setFont("Helvetica-Bold", 13)
        c.drawString(72 * mm, H - 28 * mm, haut)
        c.setFont("Helvetica", 10)
        c.drawString(72 * mm, H - 35 * mm, "Projet labellisé Journée nationale de la résilience 2026"); logo_jnr(c, W - M - 48 * mm, H - 94 * mm)
        c.setFillColor(NUIT)
        c.setFont("Helvetica-Bold", 28)
        c.drawString(M, H - 110 * mm, l1)
        c.drawString(M, H - 122 * mm, l2)
        c.setFillColor(TEAL)
        c.setFont("Helvetica", 13)
        c.drawString(M, H - 136 * mm, sous)
        c.setFillColor(TEXTE)
        c.setFont("Helvetica", 10.5)
        y = H - 154 * mm
        for ligne in lignes:
            c.drawString(M, y, ligne)
            y -= 7 * mm
        c.setFillColor(PALE)
        c.rect(0, 0, W, 30 * mm, stroke=0, fill=1)
        c.setFillColor(NUIT)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(M, 19 * mm, "Contact")
        c.setFont("Helvetica", 8.5)
        c.drawString(M, 14.5 * mm, "Sylvain HAZERA – www.assista-crise.fr – platexco.fr")
        c.drawString(M, 10.5 * mm, "Édition de décembre 2026")
        c.restoreState()

    def courante(c, doc):
        c.saveState()
        c.setFillColor(TEAL)
        c.rect(0, H - 7 * mm, 55 * mm, 7 * mm, stroke=0, fill=1)
        c.setFillColor(NUIT)
        c.rect(55 * mm, H - 7 * mm, W - 55 * mm, 7 * mm, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(M, H - 4.8 * mm, "ASSISTA-CRISE")
        c.setFont("Helvetica", 8)
        c.drawRightString(W - M, H - 4.8 * mm, entete)
        c.setStrokeColor(colors.HexColor("#c9dedb"))
        c.line(M, 14 * mm, W - M, 14 * mm)
        c.setFillColor(GRIS)
        c.setFont("Helvetica", 7.5)
        c.drawString(M, 9.5 * mm, "www.assista-crise.fr")
        c.drawCentredString(W / 2, 9.5 * mm, "Page %d" % (doc.page - 1))
        c.drawRightString(W - M, 9.5 * mm, "Décembre 2026")
        c.restoreState()

    doc = BaseDocTemplate(sortie, pagesize=A4, title="Assista-Crise – " + entete, author="Sylvain Hazera",
                          leftMargin=M, rightMargin=M, topMargin=16 * mm, bottomMargin=20 * mm)
    cadre = Frame(M, 20 * mm, W - 2 * M, H - 36 * mm, id="c")
    doc.addPageTemplates([PageTemplate("couv", [cadre], onPage=couverture),
                          PageTemplate("std", [cadre], onPage=courante)])
    ns = dict(globals())
    ns["f"] = [NextPageTemplate("std"), PageBreak()]
    ns["L"] = W - 2 * M
    exec(code, ns)  # noqa: S102
    doc.build(ns["f"])
    print("ok", sortie)


# --------- Fiche 1 : debuter ma crise (partie 1 du guide + benevoles et materiel en bref) ---------
p1 = bloc(99, 152).replace('titre("1. Bien débuter une crise, même sans plan communal de sauvegarde")',
                           'titre("Bien débuter une crise, même sans plan communal de sauvegarde")')
p1 = p1.replace("C'est l'objet de la partie 2.", "C'est l'objet de la fiche « Débuter mon plan communal de sauvegarde ».")
p1 = p1.replace("(partie 3)", "(page suivante)").replace("(partie 4)", "(page suivante)")
p1 += '''
f.append(PageBreak())
f += titre("Les bras et les moyens : bénévoles et matériel des voisins")
f.append(encart("Dans les premières heures, ce qui manque le plus, ce sont des bras et du matériel. "
                "Assista-Crise organise les deux."))
f.append(P("Les bénévoles", "h2"))
f += puces([
    "Les habitants <b>proposent leur aide</b> depuis l'accueil du site : du temps, un véhicule, un hébergement, "
    "du matériel. Les offres sont triées et rapprochées des demandes ; rien n'est engagé avant que la commune "
    "ne recontacte la personne.",
    "La <b>réserve communale</b> et les <b>associations agréées</b> acceptées par le maire sont affectées en un "
    "geste depuis la cellule de crise ; chaque équipe reçoit sa mission sur son téléphone.",
    "<b>« Je pars », « Je rentre »</b> : la commune sait à tout moment qui est sur le terrain. Le relevé "
    "d'heures et les frais se tiennent au fil de l'eau.",
    "La <b>relève</b> se prévoit dans le planning des équipes, par créneaux.",
])
f.append(P("Le matériel des collectivités voisines (Platexco)", "h2"))
f += puces([
    "La page <b>« Matériel des voisins »</b> montre ce que prêtent les collectivités autour de la crise, "
    "le matériel « mobilisable en crise » et le plus proche d'abord.",
    "La demande de prêt est <b>rattachée à la crise</b> et reste tracée.",
    "Pour que ce carnet soit rempli le jour J, les communes l'alimentent au quotidien sur platexco.fr "
    "(fiche « Débuter sur Platexco »).",
])
'''
fabriquer("/d/Fiche-1-Debuter-ma-crise.pdf", "Fiche pratique n° 1 pour les maires", "Débuter",
          "ma crise", "La première heure avec Assista-Crise, même sans plan",
          ["•  Les 8 étapes de la première heure", "•  Ce qui est déjà là sans rien préparer",
           "•  Les pièges à éviter", "•  Les bras et les moyens : bénévoles et matériel des voisins"],
          "Fiche n° 1 – Débuter ma crise", p1)

# --------- Fiche 2 : debuter mon PCS ---------
p2 = bloc(152, 202).replace("f.append(PageBreak())\n", "", 1)
p2 = p2.replace('titre("2. Préparer son plan communal de sauvegarde")', 'titre("Débuter mon plan communal de sauvegarde")')
p2 = p2.replace("(partie 3)", "(voir la fiche n° 1)")
p2 += '''
f += titre("Et le jour de la crise ?")
f += puces([
    "Le plan s'active en un geste : les fonctions, l'annuaire et les lieux préparés sont aussitôt dans la cellule de crise.",
    "Même un plan incomplet n'empêche jamais d'ouvrir une crise : voir la fiche n° 1 « Débuter ma crise ».",
    "Pensez aussi à recenser le matériel de la commune sur Platexco : le jour J, vos voisins le trouveront, et "
    "vous trouverez le leur (fiche n° 3).",
])
'''
fabriquer("/d/Fiche-2-Debuter-mon-PCS.pdf", "Fiche pratique n° 2 pour les maires", "Débuter mon",
          "plan de sauvegarde", "Le PCS avec Assista-Crise, en commençant par une heure",
          ["•  Pourquoi un PCS, et qui doit en avoir un", "•  Démarrer mon plan en une heure : 7 étapes",
           "•  Compléter à son rythme", "•  Le jour de la crise"],
          "Fiche n° 2 – Débuter mon plan communal de sauvegarde", p2)

# --------- Fiche 3 : debuter sur Platexco ---------
p4 = bloc(263, 308).replace("f.append(PageBreak())\n", "", 1)
p4 = p4.replace('titre("4. Emprunter le matériel des voisins avec Platexco")', 'titre("Pourquoi Platexco")')
p4 = p4.replace("Avec les bénévoles (partie 3) et le matériel des voisins",
                "Avec les bénévoles et le matériel des voisins")
p3 = p4 + '''
f.append(PageBreak())
f += titre("Débuter sur Platexco, pas à pas")
f.append(etapes([
    ("Avoir un compte Assista-Crise", "Platexco n'a pas de compte à lui : on se connecte avec celui d'Assista-Crise, "
     "rattaché à sa collectivité, avec le code de sécurité activé. Pas encore de compte ? Il se crée sur "
     "Assista-Crise.", "5 min"),
    ("Se connecter sur platexco.fr", "Adresse e-mail professionnelle, mot de passe, puis le code à six chiffres "
     "de l'application ou reçu par e-mail.", "1 min"),
    ("Désigner les référents", "Page « Notre collectivité » : le contact principal désigne les agents qui "
     "valideront les échanges. Tant qu'il n'y en a pas, c'est lui qui valide.", "5 min"),
    ("Publier une annonce", "Un objet ou un service avec agent (par exemple un tracteur avec son chauffeur), "
     "ses conditions, ce qu'on aimerait en échange, le lieu de stockage, une valeur en étoiles, des photos "
     "et les disponibilités. Cocher « mobilisable en cas de crise » si c'est le cas.", "10 min"),
    ("Chercher ce dont on a besoin", "Page « Annonces » : le matériel des collectivités du département et des "
     "communes proches des départements voisins.", "2 min"),
    ("Se mettre d'accord", "On contacte la collectivité qui prête ; puis on déclare l'échange : qui reçoit, "
     "date d'enlèvement, étoiles retenues, ce qui est donné en retour.", "5 min"),
    ("Faire valider", "Les référents des deux collectivités valident ; l'échange n'est compté qu'à ce moment. "
     "Un bon de remise et un modèle de convention de prêt s'éditent en PDF.", "2 min"),
]))
f.append(Spacer(1, 6))
f.append(P("Bon à savoir", "h2"))
f += puces([
    "L'adresse exacte du lieu de stockage n'est visible que de votre collectivité ; les autres voient son nom.",
    "Les informations cachées des photos (position GPS, appareil) sont retirées à l'envoi.",
    "La page « Récapitulatifs » donne, trimestre par trimestre, ce que la collectivité a fourni et reçu, "
    "en PDF ; les volumes du département y figurent sans qu'aucune collectivité soit nommée ni classée.",
])
f.append(petite_capture_ext("/d/platexco-connexion.png", "La page de connexion de Platexco : un seul compte, "
                            "celui d'Assista-Crise.", "platexco.fr", 0.70))
'''


def petite_capture_ext(chemin, legende, titre_c, part=0.78):
    l = (W - 2 * M) * part
    img = Image(chemin, width=l, height=l * 1200 / 1920)
    return KeepTogether([P(titre_c, "h2"), img, P(legende, "leg")])


fabriquer("/d/Fiche-3-Debuter-sur-Platexco.pdf", "Fiche pratique n° 3 pour les collectivités", "Débuter",
          "sur Platexco", "Le matériel des collectivités circule entre voisins",
          ["•  Pourquoi Platexco", "•  Au quotidien, et pendant une crise",
           "•  Débuter pas à pas : 7 étapes", "•  Bon à savoir"],
          "Fiche n° 3 – Débuter sur Platexco", p3)
