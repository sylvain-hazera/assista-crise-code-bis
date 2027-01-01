# Guide pratique pour les maires : debuter une crise sans PCS, preparer son PCS, mobiliser les benevoles.
import sys
sys.path.insert(0, "/d")
from commun import *  # noqa: F401,F403 (styles, couleurs, P, puces, titre, encart, tableau, capture)

SORTIE = sys.argv[1]


def petite_capture(nom, legende, titre_c, part=0.78):
    l = (W - 2 * M) * part
    img = Image(CAPT + nom + ".png", width=l, height=l * 1200 / 1920)
    return KeepTogether([P(titre_c, "h2"), img, P(legende, "leg")])


def etapes(lignes):
    """Tableau numerote : la sequence a un ordre reel."""
    data = [[P("<b>%d</b>" % (i + 1), "chiffre"), P("<b>%s</b><br/>%s" % (t, d), "cell"), P(m, "chiffrel")]
            for i, (t, d, m) in enumerate(lignes)]
    tb = Table(data, colWidths=[14 * mm, (W - 2 * M) - 36 * mm, 22 * mm])
    tb.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -2), 0.4, colors.HexColor("#c9dedb")),
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return tb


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
    c.drawString(72 * mm, H - 28 * mm, "Guide pratique pour les maires")
    c.setFont("Helvetica", 10)
    c.drawString(72 * mm, H - 35 * mm, "Projet labellisé Journée nationale de la résilience 2026"); logo_jnr(c, W - M - 48 * mm, H - 94 * mm)
    c.setFillColor(NUIT)
    c.setFont("Helvetica-Bold", 28)
    c.drawString(M, H - 110 * mm, "Débuter, préparer,")
    c.drawString(M, H - 122 * mm, "mobiliser")
    c.setFillColor(TEAL)
    c.setFont("Helvetica", 13)
    c.drawString(M, H - 136 * mm, "La crise communale avec Assista-Crise")
    c.setFillColor(TEXTE)
    c.setFont("Helvetica", 10.5)
    y = H - 154 * mm
    for ligne in ["1.  Bien débuter une crise, même sans plan communal de sauvegarde",
                  "2.  Préparer son plan communal de sauvegarde, en commençant par une heure",
                  "3.  Mobiliser les bénévoles : la force que la plateforme organise",
                  "4.  Emprunter le matériel des voisins avec Platexco"]:
        c.drawString(M, y, ligne)
        y -= 7 * mm
    c.setFillColor(PALE)
    c.rect(0, 0, W, 30 * mm, stroke=0, fill=1)
    c.setFillColor(NUIT)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(M, 19 * mm, "Contact")
    c.setFont("Helvetica", 8.5)
    c.drawString(M, 14.5 * mm, "Sylvain HAZERA – www.assista-crise.fr")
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
    c.drawRightString(W - M, H - 4.8 * mm, "Guide pratique – Débuter, préparer, mobiliser")
    c.setStrokeColor(colors.HexColor("#c9dedb"))
    c.line(M, 14 * mm, W - M, 14 * mm)
    c.setFillColor(GRIS)
    c.setFont("Helvetica", 7.5)
    c.drawString(M, 9.5 * mm, "www.assista-crise.fr")
    c.drawCentredString(W / 2, 9.5 * mm, "Page %d" % (doc.page - 1))
    c.drawRightString(W - M, 9.5 * mm, "Décembre 2026")
    c.restoreState()


doc = BaseDocTemplate(SORTIE, pagesize=A4, title="Assista-Crise – Débuter, préparer, mobiliser",
                      author="Sylvain Hazera", leftMargin=M, rightMargin=M, topMargin=16 * mm,
                      bottomMargin=20 * mm)
cadre = Frame(M, 20 * mm, W - 2 * M, H - 36 * mm, id="c")
doc.addPageTemplates([PageTemplate("couv", [cadre], onPage=couverture),
                      PageTemplate("std", [cadre], onPage=courante)])
L = W - 2 * M
f = [NextPageTemplate("std"), PageBreak()]

# ================= 1 =================
f += titre("1. Bien débuter une crise, même sans plan communal de sauvegarde")
f.append(P("Beaucoup de communes n'ont pas encore de plan communal de sauvegarde (PCS), ou un plan rangé dans "
           "un classeur que personne n'a relu. Ce n'est pas une raison pour improviser : la première heure "
           "décide de la suite. Dans Assista-Crise, <b>un plan absent ou incomplet n'empêche jamais d'ouvrir "
           "une crise</b>, et ce qui est fait pendant la crise nourrit ensuite le plan."))
f.append(encart("Le réflexe : ouvrir la crise tout de suite dans Assista-Crise. Tout ce qui arrive ensuite "
                "– appels, demandes des habitants, offres d'aide, équipes, heures – s'y rattache "
                "automatiquement et reste traçable."))
f.append(P("La première heure, étape par étape", "h2"))
f.append(etapes([
    ("Déclarer la crise", "Nom, type (inondation, feu, tempête…), lieu. La zone par défaut est toute la "
     "commune ; on peut dessiner une zone plus précise. Désigner un responsable : sans lui, les demandes des "
     "habitants ne peuvent pas être déposées.", "5 min"),
    ("Dire qui dirige", "Le maire est directeur des opérations (DOS) ; il nomme un coordinateur. "
     "Même à deux ou trois, ouvrir la cellule de crise : c'est là que tout ce qui attend une décision "
     "apparaît, classé.", "5 min"),
    ("Ouvrir le standard", "Chaque appel reçu en mairie devient une fiche numérotée : qui, pour quoi, où, "
     "quelle suite. On ne rappelle plus deux fois la même personne, on n'en oublie aucune.", "5 min"),
    ("Prévenir les autorités", "Préfecture, SDIS, gendarmerie : les numéros utiles sont à saisir une "
     "fois dans l'annuaire de crise, puis ils servent à chaque crise.", "5 min"),
    ("Alerter les habitants", "Un message court : ce qui se passe, ce qu'il faut faire, où aller. Le nombre de "
     "personnes joignables par canal s'affiche avant l'envoi. (FR-Alert reste du ressort du préfet.)", "10 min"),
    ("Ouvrir un lieu d'accueil", "Salle des fêtes, gymnase : nom, lieu, responsable. Le registre compte les "
     "entrées et les sorties ; le lieu apparaît sur la carte publique.", "10 min"),
    ("Faire venir les bras et le matériel", "Les habitants proposent leur aide depuis l'accueil du site ; la cellule les trie, "
     "les rapproche des demandes et compose les équipes (partie 3). Le matériel prêté par les collectivités "
     "voisines s'affiche aussi (partie 4).", "15 min"),
    ("Tenir la main courante", "Décisions, actions, informations reçues, avec l'heure. Le point de situation "
     "se construit à partir d'elle.", "en continu"),
]))
f.append(Spacer(1, 6))
f.append(P("Ce qui est déjà là, sans rien avoir préparé", "h2"))
f += puces([
    "La <b>veille du territoire</b> : vigilances Météo-France, orages et pluie, foudre, foyers de feu, hauteurs "
    "d'eau des rivières, relevés en continu sur la commune.",
    "Les <b>risques connus de l'État</b> (Géorisques) et des <b>sites sensibles</b> proposés à partir des "
    "bases publiques (écoles, établissements de santé…).",
    "La <b>carte</b> avec les points d'eau incendie, les centres ouverts, les demandes et les offres.",
    "Les <b>pages publiques</b> pour que les habitants demandent de l'aide, proposent la leur ou signalent un danger.",
])
f.append(P("Les pièges à éviter", "h2"))
f += puces([
    "Attendre d'avoir « tout compris » avant d'ouvrir la crise : on l'ouvre d'abord, on l'organise ensuite.",
    "Tout gérer au téléphone et sur papier : rien n'est partagé, rien n'est traçable, la relève repart de zéro.",
    "Envoyer des bénévoles sans savoir qui est sur le terrain : c'est un risque pour eux et pour la commune.",
    "Oublier la relève : une crise dure, les mêmes personnes s'épuisent en deux jours.",
])
f.append(petite_capture("mairie-cellule", "La cellule de crise : direction des opérations, postes, messages "
                        "urgents, affectations à confirmer.", "La cellule de crise"))
f.append(P("Après la crise, ce qui a servi devient le début du plan : l'annuaire saisi, le lieu d'accueil "
           "ouvert, les équipes composées, le retour d'expérience. C'est l'objet de la partie 2."))

# ================= 2 =================
f.append(PageBreak())
f += titre("2. Préparer son plan communal de sauvegarde")
f.append(P("Le PCS organise la réponse de la commune : qui décide, qui alerte, où accueillir, avec quels "
           "moyens. Il est <b>obligatoire</b> pour les communes exposées à certains risques (notamment celles "
           "couvertes par un plan de prévention des risques ou un plan particulier d'intervention, ou exposées "
           "aux feux de forêt), en application de l'article L. 731-3 du code de la sécurité intérieure "
           "modifié par la loi du 25 novembre 2021 dite « Matras ». Toute commune peut en établir un."))
f.append(P("Un plan complet compte de nombreuses parties, ce qui décourage le premier jour. Assista-Crise "
           "propose donc de <b>commencer par l'essentiel, en une heure</b>, puis de compléter à son rythme."))
f.append(P("Démarrer mon plan en une heure", "h2"))
f.append(P("Huit étapes. Chacune se coche toute seule dès que l'information est saisie : rien n'est déclaré "
           "« fait » à la main."))
f.append(etapes([
    ("Qui décide", "Le maire (directeur des opérations) et un coordinateur, chacun avec un suppléant si possible.", "10 min"),
    ("Qui répond la nuit", "Une astreinte qui couvre aujourd'hui, transmise à la préfecture : c'est elle qui "
     "reçoit l'alerte.", "10 min"),
    ("Qui appeler", "Préfecture, SDIS, gendarmerie ou police, et les partenaires : les numéros qu'on cherche "
     "toujours au mauvais moment.", "10 min"),
    ("Quoi faire", "Adapter quelques fiches réflexes à la commune : la fiche type de l'État est proposée, "
     "il suffit de la relire et de la corriger.", "15 min"),
    ("Où accueillir", "Un lieu d'accueil avec sa capacité : salle des fêtes, gymnase, école.", "5 min"),
    ("Comment prévenir", "Un moyen d'alerter les habitants : sirène, véhicule à haut-parleur, personnes "
     "relais, porte-à-porte.", "5 min"),
    ("Alertes automatiques", "Vigilance météo, crues, orages, feux : la collectivité est prévenue d'elle-même, "
     "selon les seuils qu'elle choisit.", "5 min"),
    ("L'avoir essayé une fois", "Ouvrir une crise d'essai, la dérouler une heure, noter ce qui a coincé. "
     "Les données d'essai restent à part et n'alertent personne.", "15 min"),
]))
f.append(Spacer(1, 6))
f.append(P("Ensuite, compléter à son rythme", "h2"))
f.append(tableau([
    ["Partie du plan", "Ce que la plateforme apporte"],
    ["Les risques de la commune", "Les risques recensés par l'État sont proposés ; on déclare ceux qu'on retient, "
     "chacun relié aux dispositifs qu'il déclenche. Plans de prévention relevés auprès de Géorisques."],
    ["Les sites sensibles", "Écoles, établissements de santé, installations à protéger proposés depuis les "
     "bases publiques ; rien n'entre au plan sans vérification."],
    ["Le poste de commandement", "Les fonctions de la cellule et leurs titulaires, avec remplaçants."],
    ["Les moyens et les stocks", "Matériel, véhicules, stocks des centres, entreprises du territoire."],
    ["La population vulnérable", "Le registre des personnes vulnérables tenu par la commune "
     "(article L. 121-6-1 du code de l'action sociale et des familles), chiffré."],
    ["La réserve communale", "Les bénévoles inscrits, leurs compétences et disponibilités, les équipes (partie 3)."],
    ["L'information des habitants", "Le DICRIM édité depuis les mêmes données."],
    ["Les exercices", "Chaque exercice consigné avec ce qu'il a appris."],
], [L * 0.28, L * 0.72]))
f.append(Spacer(1, 6))
f.append(P("Le document du plan et le DICRIM s'éditent en PDF à tout moment, à jour. Le jour de la crise, "
           "le plan s'active en un geste : les fonctions, l'annuaire et les lieux préparés sont immédiatement "
           "dans la cellule de crise."))
f.append(petite_capture("mairie-plan", "Mon plan de sauvegarde : ce qui reste à compléter, les paragraphes du "
                        "plan, l'édition du PDF, du DICRIM et du kit papier.", "Mon plan de sauvegarde"))

# ================= 3 =================
f.append(PageBreak())
f += titre("3. Mobiliser les bénévoles : la force que la plateforme organise")
f.append(P("En 2022, pendant les feux de Gironde, un groupe d'entraide a réuni 37 000 personnes en quelques "
           "jours. La solidarité était là ; ce qui manquait, c'était de l'orienter. Des offres se perdaient, "
           "des mairies étaient débordées d'appels, des volontaires arrivaient sans consigne. "
           "<b>C'est pour cela qu'Assista-Crise existe.</b>"))
f.append(encart("Avec Assista-Crise, les bénévoles ne sont plus un afflux à canaliser : ce sont des équipes "
                "connues, encadrées par la commune, dont on sait à tout moment qui est sur le terrain, où, et "
                "pour combien de temps."))
f.append(P("Avant la crise : constituer sa réserve", "h2"))
f += puces([
    "<b>Réserve communale de sécurité civile</b> (créée par délibération du conseil municipal) : "
    "chaque réserviste tient sa <b>fiche</b> – compétences, disponibilités, justificatifs (permis, "
    "secourisme…). C'est d'après ces fiches qu'une équipe se compose.",
    "<b>Équipes et planning</b> préparés : qui encadre, qui part avec qui, tours de garde matin, midi, soir, nuit.",
    "<b>Associations agréées de sécurité civile</b> partenaires, acceptées commune par commune.",
])
f.append(P("Pendant la crise : transformer l'élan en équipes", "h2"))
f += puces([
    "<b>Les habitants proposent leur aide</b> depuis l'accueil du site : du temps, un véhicule, un hébergement, "
    "du matériel. Les offres sont triées par type et rapprochées des demandes. Rien n'est engagé tant que "
    "la commune n'a pas recontacté la personne.",
    "<b>La cellule affecte</b> chaque demande à une équipe en un geste ; l'équipe la reçoit sur son téléphone.",
    "<b>La mobilisation formelle</b> d'une personne ou d'une institution se fait par une demande tracée : le "
    "destinataire répond par un lien, et son attestation se vérifie sur le terrain par QR code.",
    "<b>Le renfort des voisins</b> : réserves et associations d'autres communes viennent en appui, sur accord du maire.",
    "<b>La relève</b> est prévue dans le planning : l'effectif tenu est comparé à l'effectif visé.",
])
f.append(P("Sur le terrain : savoir qui est où", "h2"))
f += puces([
    "<b>« Je pars », « Je rentre »</b> : en deux gestes, la commune sait qui est sur le terrain à tout moment. "
    "C'est d'abord une question de sécurité pour les bénévoles.",
    "Le <b>relevé d'heures</b> se construit tout seul ; les <b>frais</b> (trajet, kilomètres, péages) se "
    "déclarent avec photo des justificatifs, et la note kilométrique s'imprime en PDF. Le chef d'équipe ou la "
    "mairie valide.",
    "L'<b>application de l'intervenant</b> (Android, et iPhone par le navigateur) donne les missions, le lieu, la "
    "consigne, et permet de rendre compte – y compris <b>sans réseau</b>, avec une liaison radio de secours.",
])
f.append(P("Ce que la commune y gagne", "h2"))
f.append(tableau([
    ["Sans outil", "Avec Assista-Crise"],
    ["Des volontaires arrivent sans consigne, la mairie ne sait pas qui ils sont",
     "Des personnes connues, avec leurs compétences, affectées à une équipe encadrée"],
    ["Les offres d'aide se perdent dans les appels et les messages", "Chaque offre est enregistrée, triée et rapprochée d'un besoin"],
    ["On ignore qui est sur le terrain", "Départ et retour déclarés : la liste des personnes engagées est à jour"],
    ["Les mêmes s'épuisent, personne ne prévoit la relève", "Un planning par créneaux et un effectif cible"],
    ["Les heures et les frais se reconstituent après coup, de mémoire",
     "Relevé d'heures et notes de frais tenus au fil de l'eau, validés"],
], [L * 0.45, L * 0.55]))
f.append(Spacer(1, 6))
f.append(P("Les données des bénévoles et des habitants sont chiffrées, leurs positions sont floutées sur "
           "la carte publique, et les données des habitants sont effacées à la clôture de la crise."))
f.append(petite_capture("public-proposer", "« Proposer mon aide » : l'habitant choisit la crise, le type d'offre, "
                        "les quantités et ses disponibilités.", "L'offre d'aide d'un habitant", 0.70))
f.append(petite_capture("mairie-planning", "Le planning des équipes : une case par personne et par créneau, et "
                        "l'effectif tenu face à l'effectif visé.", "Le planning et la relève", 0.70))
f.append(petite_capture("benevole-releve", "Le relevé d'heures du bénévole : départs, retours, frais et "
                        "véhicules.", "Je pars, je rentre", 0.70))


# ================= 4 =================
f.append(PageBreak())
f += titre("4. Emprunter le matériel des voisins avec Platexco")
f.append(P("Les bras ne suffisent pas : il faut aussi des barrières, des pompes, des groupes électrogènes, "
           "des lits de camp, des panneaux. Ce matériel existe presque toujours dans une commune voisine, "
           "mais on ne sait pas laquelle, et on le cherche au téléphone au pire moment."))
f.append(P("<b>Platexco</b> (platexco.fr), ouvert en décembre 2026, est la bourse d'échange de matériel "
           "entre collectivités qui accompagne Assista-Crise : mairies, intercommunalités, départements, "
           "régions, SDIS, syndicats et CCAS s'y prêtent et s'y donnent du matériel <b>au quotidien</b>."))
f.append(encart("L'idée : le carnet d'entraide se construit en temps normal, à l'occasion d'une fête de "
                "village ou d'un chantier. Le jour de la crise, il est déjà à jour, et il s'affiche "
                "directement dans la cellule de crise d'Assista-Crise."))
f.append(P("Au quotidien, sur Platexco", "h2"))
f += puces([
    "Chaque collectivité publie ce qu'elle peut <b>prêter ou donner</b>, avec son lieu de stockage "
    "(l'adresse exacte n'est visible que d'elle-même).",
    "<b>Jamais de prix</b> : on se prête entre voisins. Une appréciation de 1 à 5 étoiles après chaque "
    "échange, mais <b>ni solde ni classement</b>, pour ne pas mettre en difficulté les petites communes.",
    "Un échange ne compte qu'une fois <b>validé des deux côtés</b>.",
    "La case <b>« mobilisable en crise »</b> signale le matériel qu'on accepte de mettre à disposition en urgence.",
    "Par défaut, on voit les annonces de son département et des communes proches dans les départements voisins.",
])
f.append(P("Pendant la crise, dans Assista-Crise", "h2"))
f += puces([
    "<b>Même compte, même base</b> : les agents déjà inscrits sur Assista-Crise utilisent Platexco sans "
    "nouvelle inscription, et les lieux de stockage sont partagés avec les stocks d'Assista-Crise.",
    "La page <b>« Matériel des voisins »</b> montre ce que prêtent les collectivités autour de la crise : "
    "d'abord celles des communes touchées, puis les plus proches ; le matériel « mobilisable en crise » "
    "passe en premier.",
    "La demande de prêt est <b>rattachée à la crise</b> : elle reste tracée avec le reste (main courante, "
    "point de situation, retour d'expérience).",
    "Les prêts et dons de crise sont <b>comptés à part</b> des échanges du quotidien.",
])
f.append(P("Ce que la commune y gagne", "h2"))
f.append(tableau([
    ["Sans outil", "Avec Platexco et Assista-Crise"],
    ["On appelle les mairies voisines une par une pour trouver une pompe",
     "Le matériel disponible autour de la crise s'affiche, le mobilisable et le plus proche d'abord"],
    ["On découvre le jour J qui possède quoi", "Le carnet d'entraide est tenu à jour toute l'année"],
    ["Le prêt se fait sur parole, sans trace", "Chaque échange est rattaché à la crise et validé des deux côtés"],
], [L * 0.45, L * 0.55]))
f.append(Spacer(1, 6))
f.append(P("Avec les bénévoles (partie 3) et le matériel des voisins, la commune dispose des deux leviers "
           "qui manquent le plus dans les premières heures : <b>des bras et des moyens</b>."))

f += titre("Pour aller plus loin")
f += puces(["Le <b>manuel de formation</b> décrit chaque écran (56 pages, illustré sur une commune fictive).",
            "Une <b>crise d'essai</b> peut être organisée sur votre commune pour former la cellule et la réserve.",
            "<b>Platexco</b>, la bourse d'échange de matériel entre collectivités : platexco.fr",
            "Contact : Sylvain HAZERA – www.assista-crise.fr"])

doc.build(f)
print("ok", SORTIE)
