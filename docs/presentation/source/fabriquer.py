# Dossier de presentation Assista-Crise, version decembre 2026 (projet labellise JNR 2026).
import sys
from reportlab.lib.pagesizes import A4
from commun import logo_jnr
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_JUSTIFY, TA_CENTER
from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle, Image, PageBreak, NextPageTemplate, KeepTogether,
                                HRFlowable, CondPageBreak)

SORTIE = sys.argv[1]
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


# ---------- fonds de page ----------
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
    c.drawString(72 * mm, H - 28 * mm, "Journée nationale de la résilience")
    c.setFont("Helvetica", 10)
    c.drawString(72 * mm, H - 35 * mm, "Projet labellisé le 1er octobre 2026 – appel à projets 2026")
    # pastille label
    c.setFillColor(TEAL)
    c.roundRect(M, H - 104 * mm, 74 * mm, 11 * mm, 5.5 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 10)
    c.drawCentredString(M + 37 * mm, H - 100.2 * mm, "LABEL JNR 2026 OBTENU")
    logo_jnr(c, W - M - 48 * mm, H - 108 * mm)
    c.setFillColor(NUIT)
    c.setFont("Helvetica-Bold", 34)
    c.drawString(M, H - 124 * mm, "ASSISTA-CRISE")
    c.setFillColor(TEAL)
    c.setFont("Helvetica", 14)
    c.drawString(M, H - 134 * mm, "La plateforme des communes face aux crises :")
    c.drawString(M, H - 141 * mm, "préparer, conduire la crise, mobiliser la solidarité")
    c.setFillColor(TEXTE)
    c.setFont("Helvetica", 10)
    y = H - 156 * mm
    for ligne in ["Dossier de présentation à l'attention de la Préfecture, des élus",
                  "et des acteurs de la sécurité civile",
                  "Né des feux de forêt de l'été 2022 (Gironde) – édition de décembre 2026"]:
        c.drawString(M, y, ligne)
        y -= 5.5 * mm
    c.setFillColor(PALE)
    c.rect(0, 0, W, 30 * mm, stroke=0, fill=1)
    c.setFillColor(NUIT)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(M, 19 * mm, "Contact / porteur de projet")
    c.setFont("Helvetica", 8.5)
    c.drawString(M, 14.5 * mm, "Sylvain HAZERA – www.assista-crise.fr")
    c.drawString(M, 10.5 * mm, "github.com/sylvain-hazera/assista-crise-code-bis")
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
    c.drawRightString(W - M, H - 4.8 * mm,
                      "Dossier de présentation – projet labellisé Journée nationale de la résilience 2026 – décembre 2026")
    c.setStrokeColor(colors.HexColor("#c9dedb"))
    c.line(M, 14 * mm, W - M, 14 * mm)
    c.setFillColor(GRIS)
    c.setFont("Helvetica", 7.5)
    c.drawString(M, 9.5 * mm, "www.assista-crise.fr")
    c.drawCentredString(W / 2, 9.5 * mm, "Page %d" % (doc.page - 1))
    c.drawRightString(W - M, 9.5 * mm, "github.com/sylvain-hazera/assista-crise-code-bis")
    c.restoreState()


doc = BaseDocTemplate(SORTIE, pagesize=A4, title="Assista-Crise – Dossier de présentation (JNR 2026)",
                      author="Sylvain Hazera", leftMargin=M, rightMargin=M, topMargin=16 * mm,
                      bottomMargin=20 * mm)
cadre = Frame(M, 20 * mm, W - 2 * M, H - 36 * mm, id="c")
doc.addPageTemplates([PageTemplate("couv", [cadre], onPage=couverture),
                      PageTemplate("std", [cadre], onPage=courante)])

L = W - 2 * M
f = [NextPageTemplate("std"), PageBreak()]

# ---------- sommaire ----------
f += titre("Sommaire")
for s in ["1. Résumé", "2. Genèse du projet", "3. Une preuve d'usage née du terrain",
          "4. Retours d'expérience (RETEX) sur des crises réelles",
          "5. Reconnaissance institutionnelle", "6. Ce qui a été construit depuis septembre 2026",
          "7. La plateforme aujourd'hui, rôle par rôle", "8. Protection des données et sécurité",
          "9. Architecture technique", "10. Situation juridique",
          "11. Les prochaines étapes et ce dont le projet a besoin", "12. Conclusion et contact",
          "Annexe – Aperçu de la plateforme (captures d'écran)"]:
    f.append(P(s, "corps"))
f.append(PageBreak())

# ---------- 1 ----------
f += titre("1. Résumé")
f.append(P("Assista-Crise est une plateforme numérique gratuite et open source qui accompagne les communes "
           "<b>avant, pendant et après une crise</b> : incendie de forêt, inondation, tempête. Elle met en "
           "relation les habitants, les bénévoles, les réserves communales de sécurité civile, les "
           "associations agréées et les autorités (mairies, intercommunalités, préfecture, SDIS), et "
           "donne à la cellule de crise communale un outil complet pour conduire la réponse."))
f.append(P("Né du retour d'expérience des feux de l'été 2022 en Gironde, sollicité lors de plusieurs "
           "crises réelles, présenté devant la chambre des départements du Sénat et labellisé "
           "« Résilience Tour » en 2023, le projet a obtenu le <b>label de la Journée nationale "
           "de la résilience</b>, le 1er octobre 2026. Depuis la candidature de septembre, la feuille de route demandée par les "
           "collectivités a été entièrement réalisée, et largement dépassée."))
f.append(Spacer(1, 4))
f.append(chiffres([("37 000", "membres du groupe d'entraide des feux de 2022"),
                   ("2022", "année de création, après les incendies de Gironde"),
                   ("JNR 2026", "label Journée nationale de la résilience"),
                   ("0 €", "pour les collectivités : gratuit, open source")]))
f.append(Spacer(1, 8))
f.append(encart("Ce que le label change : il donne au projet la reconnaissance qui lui manquait pour être "
                "présenté aux communes. La plateforme est prête à être essayée par des collectivités "
                "pilotes ; il reste à consolider son hébergement et ses moyens avant une diffusion large "
                "(section 11)."))

# ---------- 2 / 3 ----------
f += titre("2. Genèse du projet")
f.append(P("À l'été 2022, la France a connu des incendies de forêt d'une ampleur exceptionnelle. Habitant "
           "près de Bordeaux et ayant grandi dans les forêts touchées, le porteur du projet a souhaité "
           "apporter une contribution active à l'effort collectif."))
f.append(P("Le constat était clair : il manquait un outil de coordination logistique. La DFCI, les communes, "
           "les SDIS, la Protection civile ou la Croix-Rouge avaient besoin de matériel et de bras, tandis que "
           "des particuliers disposaient de ressources sans moyen simple de les proposer. Assista-Crise est né de "
           "la volonté de mettre ces deux mondes en relation."))
f += titre("3. Une preuve d'usage née du terrain")
f.append(P("Avant même d'être un outil numérique, le besoin s'est exprimé sur les réseaux sociaux : un "
           "groupe d'entraide dédié aux feux de Gironde et du Sud-Ouest a réuni environ <b>37 000 membres</b>. "
           "Les échanges s'y sont spontanément structurés autour de mots-clés – hébergement, besoin "
           "ou solution technique, ravitaillement, situation urgente, informations route."))
f.append(P("« Mise à jour : merci à tous pour votre générosité, nous avons tout ce qu'il nous faut ! "
           "Nous avons besoin de dons pour les petits-déjeuners de demain pour les évacués. » "
           "– Ville d'Arès, été 2022", "cit"))
f.append(P("« Afin de conserver le repas des pompiers, si vous avez une connaissance qui pourrait nous prêter "
           "une chambre froide, cela serait pour nous d'une grande aide. » – Mairie d'Origne, été 2022", "cit"))
f.append(P("Trois enseignements en restent : même des organisations locales solides peuvent être débordées ; "
           "la solidarité citoyenne est présente ; elle est un maillon de la réponse à condition d'être "
           "orientée par l'autorité locale."))

# ---------- 4 ----------
f += titre("4. Retours d'expérience (RETEX) sur des crises réelles")
f.append(tableau([
    ["Crise", "Enseignement", "Réponse apportée dans la plateforme"],
    ["Inondations du Nord (Guines, réservistes)", "Localiser précisément chaque demande et la voir sur une carte",
     "Géolocalisation par téléphone, adresse assistée (Base adresse nationale) ou coordonnées ; carte de crise"],
    ["Tempête Louis (Ardennes, CORG, voirie)", "Créer des demandes en saisissant des coordonnées GPS",
     "Standard de crise : saisie d'appels et de demandes par l'opérateur, coordonnées manuelles"],
    ["Vallée de la Roja", "Affiner le besoin avec les collectivités sinistrées",
     "Retour d'expérience intégré à chaque crise clôturée"],
    ["Associations agréées (ADPC 33 – Mission B, Réserve civile Sud Gironde, GIPS)",
     "Les associations interviennent sur plusieurs communes",
     "Accord commune par commune : l'association vient en renfort sur décision du maire"],
], [L * 0.27, L * 0.33, L * 0.40]))
f.append(Spacer(1, 6))
f.append(P("Un enseignement transversal : sans introduction par un organisme officiel, les collectivités "
           "répondent difficilement à une sollicitation extérieure. Le label JNR 2026 répond précisément "
           "à ce frein."))

# ---------- 5 ----------
f += titre("5. Reconnaissance institutionnelle")
f += puces(["<b>Label Journée nationale de la résilience</b> : projet retenu à l'appel à projets 2026 et labellisé le 1er octobre 2026 par la Direction générale de la sécurité civile et de la gestion des crises (Bureau de la préparation des populations).",
            "Projet labellisé « Résilience Tour » en 2023.",
            "Présentation devant la chambre des départements du Sénat ; intérêt d'élus locaux et de sénateurs.",
            "Partenariat avec l'Université de Grenoble et accompagnement de l'Institut des risques majeurs.",
            "Usage par deux mairies et par une association agréée de sécurité civile lors des inondations "
            "de décembre 2023 (Nord).",
            "Modules demandés directement par les collectivités utilisatrices, tous réalisés (section 6)."])

# ---------- 6 ----------
f.append(PageBreak())
f += titre("6. Ce qui a été construit depuis septembre 2026")
f.append(P("La candidature listait les modules demandés par les autorités locales comme feuille de route "
           "prioritaire. Ils sont aujourd'hui en service :"))
f.append(tableau([
    ["Demandé en septembre", "En service aujourd'hui"],
    ["Cartographie des demandes", "Carte de crise : demandes, offres, signalements, centres, équipes, zones ; carte publique pour les habitants"],
    ["Suivi par catégories", "Classement « quoi + pour qui » (personnes, animaux, biens), entreprises à risque, personnes évacuées ou hors zone, animaux"],
    ["Gestion des moyens disponibles", "Offres d'aide (matériel, hébergement, compétences), stocks des centres, appels aux dons, demandes de mobilisation"],
    ["Intégration des PCS", "« Mon plan de sauvegarde » : PCS guidé et pré-rempli (risques Géorisques, sites sensibles, annuaire, postes de la cellule), activé en un geste le jour de la crise"],
    ["Chiffrement de la base", "Toutes les données personnelles et saisies sont chiffrées en base"],
    ["Géolocalisation", "Position du téléphone, adresse assistée, coordonnées manuelles"],
    ["Module intervenant sécurisé", "Application Android et version iPhone : missions, départ et retour, relevé d'heures, évaluation des dégâts, fonctionnement hors réseau"],
    ["Module pilotage / cellule de crise", "Cellule de crise par postes, standard, main courante, point de situation, décisions et relève, pilotage sur tablette"],
], [L * 0.30, L * 0.70]))
f.append(Spacer(1, 6))
f.append(P("Au-delà de cette feuille de route, la plateforme s'est enrichie de fonctions demandées lors "
           "des échanges avec les acteurs de terrain :"))
f += puces([
    "<b>Veille du territoire</b> : vigilances Météo-France, radar de pluie et orages, foudre, foyers de feu "
    "détectés par satellite, hauteurs d'eau des rivières, séismes ; <b>alertes automatiques</b> réglées "
    "commune par commune.",
    "<b>Alerte et information des habitants</b>, recherches de personnes, relogement des familles, centres "
    "d'accueil avec secrétariat nominatif.",
    "<b>Registre des personnes vulnérables</b> tenu par la commune (article L. 121-6-1 du code de l'action "
    "sociale et des familles), jamais ouvert aux associations.",
    "<b>Points d'eau incendie</b> sur la carte, signalés par le terrain et validés par la commune.",
    "<b>Réserve communale et associations</b> : fiches de bénévoles, équipes et planning, relevé "
    "d'heures, renfort entre communes sur accord du maire.",
    "<b>Radio de secours</b> (Meshtastic / MeshCore) quand les réseaux mobiles tombent, et <b>serveurs de "
    "secours</b> qui prennent le relais si le serveur central ne répond plus.",
    "<b>Platexco</b> (platexco.fr, ouvert en décembre 2026) : bourse d'échange de matériel entre "
    "collectivités, sans prix ni classement, avec le même compte qu'Assista-Crise ; pendant une crise, le "
    "matériel « mobilisable en crise » des collectivités voisines s'affiche dans la cellule de crise.",
    "<b>Vue d'ensemble</b> pour l'intercommunalité, la préfecture et le SDIS, et transmission des "
    "informations utiles à la préfecture, au SDIS et à la gendarmerie.",
    "<b>Exercices</b> sur une commune fictive et <b>manuel de formation</b> illustré (56 pages).",
])

# ---------- 7 ----------
f += titre("7. La plateforme aujourd'hui, rôle par rôle")
f.append(tableau([
    ["Qui", "Ce qu'il fait dans Assista-Crise"],
    ["L'habitant", "Demande de l'aide, propose son aide, signale une information ou un danger, indique qu'il va bien ou "
     "qu'il est hors zone ; suit la situation sur la carte publique."],
    ["Le bénévole, le réserviste, l'agent", "Reçoit ses missions sur son téléphone, déclare son départ et son "
     "retour, rend compte sur place, même sans réseau."],
    ["La mairie et sa cellule de crise", "Prépare son plan, déclare la crise, organise la cellule par postes, traite "
     "les demandes, affecte les équipes, ouvre les centres, alerte la population, tient la main courante."],
    ["L'association agréée", "Met ses équipes au service des communes qui l'acceptent, gère ses membres et "
     "ses interventions."],
    ["Intercommunalité, préfecture, SDIS", "Voient la synthèse de leur territoire, reçoivent les informations "
     "qui les concernent, sans se substituer à la décision du maire."],
], [L * 0.27, L * 0.73]))

# ---------- 8 ----------
f += titre("8. Protection des données et sécurité")
f += puces([
    "Données personnelles et saisies <b>chiffrées en base</b> ; registre des personnes vulnérables et pièces "
    "d'identité conservés dans un coffre séparé.",
    "Chaque acteur ne voit que ce qui relève de son rôle et de son territoire : le détail chez soi, la "
    "synthèse chez les voisins.",
    "Purge des données personnelles à la clôture d'une crise, export de réversibilité pour la collectivité.",
    "Infrastructure protégée par un pare-feu (FortiGate), un pare-feu applicatif (WAF), Fail2Ban, la "
    "détection des collectes massives, des conteneurs durcis et des sauvegardes quotidiennes.",
    "Aucune publicité, aucun cookie commercial.",
])

# ---------- 9 ----------
f += titre("9. Architecture technique")
f.append(tableau([
    ["Composant", "Technologie"],
    ["Serveur", "Django + Django REST Framework (Python)"],
    ["Site web et tablette", "Angular 20 + MapLibre GL (TypeScript), installable sur iPhone et iPad"],
    ["Application terrain", "Android natif (Kotlin), fonctionnement hors réseau"],
    ["Base de données", "PostgreSQL + PostGIS (données géographiques)"],
    ["Radio", "Passerelles Meshtastic et MeshCore"],
    ["Infrastructure", "Docker Compose ; serveurs de secours sur site"],
    ["Code source", "github.com/sylvain-hazera/assista-crise-code-bis (public)"],
], [L * 0.30, L * 0.70]))
f.append(Spacer(1, 6))
f.append(P("Des essais de charge ont été menés pour qu'un afflux de connexions au plus fort d'une crise ne "
           "fasse pas tomber le service (environ 2 800 requêtes par seconde sur le serveur actuel)."))

# ---------- 10 ----------
f += titre("10. Situation juridique")
f += puces(["Code publié sous licence libre (GNU AGPL v3).",
            "Plateforme gratuite pour les collectivités ; chaque collectivité reste propriétaire de ses données.",
            "Développement assuré à titre personnel et bénévole.",
            "Hébergement en France, aux frais du porteur de projet, sur une infrastructure personnelle."])
f.append(P("Cette situation traduit un engagement citoyen désintéressé, mais elle reste la principale "
           "fragilité du projet : sa pérennité dépend de la disponibilité de son créateur."))

# ---------- 11 ----------
f += titre("11. Les prochaines étapes et ce dont le projet a besoin")
f.append(P("La preuve de concept est faite et la plateforme est complète. L'étape suivante est de la faire "
           "utiliser par des communes, sans prendre le risque d'une panne au pire moment."))
f.append(P("1. Des communes pilotes, dès maintenant", "h2"))
f += puces(["Présenter la plateforme aux maires et aux réserves communales, avec l'appui du label.",
            "Accompagner quelques communes pilotes : saisie du plan, exercice sur leur territoire, retour d'expérience.",
            "Proposer la plateforme comme support d'exercices de gestion de crise."])
f.append(P("2. Consolider avant de diffuser largement", "h2"))
f += puces(["Un hébergement professionnel, redondé et dimensionné pour un pic de crise.",
            "Un soutien financier (une demande est ouverte aux projets labellisés) ou en compétences pour la maintenance, la sécurité et l'accompagnement des communes.",
            "Une structure porteuse durable pour l'exploitation et les conventions avec les collectivités."])
f.append(P("3. Diffuser", "h2"))
f += puces(["Une communication des autorités vers les élus locaux, pour lever le frein observé lors des RETEX.",
            "Un déploiement progressif, département par département."])

# ---------- 12 ----------
f += titre("12. Conclusion et contact")
f.append(P("Assista-Crise n'est pas un projet théorique : il est né d'un besoin observé sur le terrain en "
           "2022, il a été sollicité lors de plusieurs crises réelles et il est désormais reconnu par le "
           "label de la Journée nationale de la résilience 2026. La plateforme couvre aujourd'hui toute la "
           "chaîne, de la préparation du plan communal à la mobilisation des habitants et des bénévoles. "
           "Il lui faut maintenant des communes pour l'utiliser et des moyens pour durer."))
f.append(P("<b>Contact</b> : Sylvain HAZERA, porteur du projet – www.assista-crise.fr – "
           "github.com/sylvain-hazera/assista-crise-code-bis"))
f.append(P("Remerciements : à Guilhem Dupuis, Institut des risques majeurs, pour son accompagnement ; à "
           "Didier Donsez, pour la mise en relation ; à tous ceux qui ont participé.", "leg"))

# ---------- annexe ----------
f.append(PageBreak())
f += titre("Annexe – Aperçu de la plateforme")
f.append(P("Captures prises en décembre 2026 sur une commune fictive, pendant un exercice d'inondation. "
           "Les noms et adresses sont inventés."))
for nom, t, leg in [
    ("public-accueil", "L'accueil des habitants",
     "Demander de l'aide, proposer son aide, signaler une information ou une personne disparue ; les crises en cours et les centres d'accueil ouverts."),
    ("mairie-tableau", "Le tableau de bord de la mairie",
     "Crises en cours, ressources, besoins, signalements et bénévoles d'un coup d'œil."),
    ("mairie-cellule", "La cellule de crise",
     "Direction des opérations par le maire, postes de la cellule, messages urgents, affectations à confirmer."),
    ("mairie-plan", "Mon plan de sauvegarde",
     "Le PCS guidé : ce qui reste à compléter, les paragraphes du plan, l'édition du DICRIM et du kit papier."),
    ("mairie-veille", "La veille du territoire",
     "Vigilances, orages et pluies, foudre : ce que les services publics publient sur la commune, relevé en continu."),
    ("pilotage-accueil", "Le pilotage sur tablette",
     "Situation de la crise, équipes engagées, accueil et hébergement, dégâts, radio et main courante sur un écran."),
    ("terrain-accueil", "L'application de l'intervenant",
     "Les missions de l'équipe sur le terrain, le partage de position, le compte rendu."),
    ("benevole-releve", "Le relevé d'heures du bénévole",
     "Départs et retours déclarés depuis le téléphone, pour la traçabilité et l'indemnisation."),
]:
    f.append(capture(nom, leg, t))

doc.build(f)
print("ok", SORTIE)
