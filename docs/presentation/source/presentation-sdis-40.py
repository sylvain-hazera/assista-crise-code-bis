# Presentation d'Assista-Crise au SDIS des Landes (40), decembre 2026.
import sys
sys.path.insert(0, "/d")
from commun import *  # noqa: F401,F403

SORTIE = "/d/Assista-Crise-Presentation-SDIS-40.pdf"
ENTETE = "Présentation au SDIS des Landes – décembre 2026"
L = W - 2 * M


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
    c.drawString(72 * mm, H - 28 * mm, "Assista-Crise")
    c.setFont("Helvetica", 10)
    c.drawString(72 * mm, H - 35 * mm, "Projet labellisé Journée nationale de la résilience 2026")
    logo_jnr(c, W - M - 48 * mm, H - 94 * mm)
    c.setFillColor(NUIT)
    c.setFont("Helvetica-Bold", 28)
    c.drawString(M, H - 110 * mm, "Assista-Crise au service")
    c.drawString(M, H - 122 * mm, "du SDIS des Landes")
    c.setFillColor(TEAL)
    c.setFont("Helvetica", 13)
    c.drawString(M, H - 136 * mm, "Bénévoles, réserves communales, points d'eau, signalements des habitants")
    c.setFillColor(TEXTE)
    c.setFont("Helvetica", 10.5)
    y = H - 154 * mm
    for ligne in ["Répertoire des bénévoles et de leurs matériels",
                  "Mobilisation et position des équipes depuis l'application",
                  "Points d'eau incendie activés par les réserves communales",
                  "Signalements des habitants lors des épisodes majeurs, pour soulager le 18",
                  "Label JNR, protection des données et sécurité",
                  "Proposition de démarche pilote"]:
        c.drawString(M, y, "–  " + ligne)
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
    c.drawRightString(W - M, H - 4.8 * mm, ENTETE)
    c.setStrokeColor(colors.HexColor("#c9dedb"))
    c.line(M, 14 * mm, W - M, 14 * mm)
    c.setFillColor(GRIS)
    c.setFont("Helvetica", 7.5)
    c.drawString(M, 9.5 * mm, "www.assista-crise.fr")
    c.drawCentredString(W / 2, 9.5 * mm, "Page %d" % (doc.page - 1))
    c.drawRightString(W - M, 9.5 * mm, "Décembre 2026")
    c.restoreState()


f = [NextPageTemplate("std"), PageBreak()]

# ---------------------------------------------------------------- 1
f += titre("1. En bref")
f.append(P("Assista-Crise est une plateforme <b>gratuite et open source</b> qui accompagne les communes "
           "avant, pendant et après une crise : feu de forêt, tempête, inondation. Elle relie les "
           "habitants, les bénévoles, les <b>réserves communales de sécurité civile</b>, les "
           "associations agréées et les autorités, et donne à la cellule de crise communale de quoi "
           "conduire la réponse."))
f.append(P("Pour le SDIS, l'intérêt est simple : <b>ce qui relève de la sauvegarde communale est pris "
           "en charge par les communes, organisé et tracé</b>, au lieu d'arriver au 18 ou de se perdre. "
           "Le SDIS garde la vue d'ensemble et reçoit ce qui le concerne."))
f.append(Spacer(1, 4))
f.append(chiffres([("JNR 2026", "label Journée nationale de la résilience"),
                   ("2022", "née des feux de forêt de Gironde"),
                   ("0 €", "pour les collectivités et le SDIS"),
                   ("Open source", "code public, vérifiable par tous")]))
f.append(Spacer(1, 8))
f.append(encart("Assista-Crise ne remplace ni le 18, ni le 112, ni le CODIS, ni le commandement des "
                "opérations de secours. Elle donne au maire et à ses moyens communaux de quoi faire "
                "mieux et plus vite ce qui leur revient."))

f += titre("2. Pourquoi les Landes")
f += puces([
    "<b>Le massif des Landes de Gascogne</b> : le projet est né des feux de 2022, aux portes du "
    "département. Le circuit des points d'eau et la veille des feux viennent de là.",
    "<b>Les tempêtes</b> : Martin en 1999 et Klaus en 2009 ont montré ce qu'est un afflux d'appels "
    "pour des arbres tombés, des toitures arrachées, des routes coupées. Ce sont ces appels que les "
    "signalements des habitants, pris en charge par les communes, retirent du 18.",
    "<b>Les crues</b> de l'Adour et de ses affluents, et le <b>littoral</b> : la plateforme suit "
    "Vigicrues, les vigilances et la pluie.",
    "<b>Des communes rurales et étendues</b>, où les réserves communales et les bénévoles sont les "
    "premiers moyens sur place.",
])

# ---------------------------------------------------------------- 3
f += titre("3. Le répertoire des bénévoles et de leurs matériels")
f.append(P("Chaque bénévole, réserviste ou membre d'association a sa <b>fiche</b> : son adresse, qui "
           "le rattache à son secteur, ses compétences, ses qualifications et leur date d'échéance, "
           "ses diplômes vérifiés par son encadrement. Les habitants peuvent aussi <b>proposer</b> du "
           "matériel, un véhicule ou un savoir-faire."))
f.append(tableau([
    ["Ce qu'on recense", "Exemples"],
    ["Matériel", "Pompes, cuves, remorques, groupes électrogènes, chambres froides, engins"],
    ["Véhicules", "Type, nombre de places"],
    ["Compétences", "Secourisme, conduite, tronçonnage, <b>anciens sapeurs-pompiers</b> "
                    "(repérables sur la carte)"],
    ["Disponibilités", "Planning par créneaux, appels à disponibilité pour des dates précises, tours de garde"],
], [L * 0.27, L * 0.73]))
f.append(Spacer(1, 6))
f.append(P("<b>Recherche ciblée</b> : par compétence, permis, qualification à jour, distance, commune "
           "ou équipe. En quelques secondes, la cellule sait qui peut tronçonner à moins de 15 km et "
           "dispose d'une remorque."))
f.append(P("Les <b>réserves communales</b> travaillent sous l'autorité de leur maire. Elles peuvent "
           "venir <b>en renfort</b> dans une commune voisine, avec l'accord de son maire."))

# ---------------------------------------------------------------- 4
f += titre("4. Mobilisation et position depuis l'application")
f += puces([
    "<b>Missions sur le téléphone</b> : application Android, version iPhone, pilotage sur "
    "tablette. La cellule affecte, l'équipe reçoit.",
    "<b>« Je pars », « Je rentre »</b> : la commune sait à tout moment qui est engagé, et les heures "
    "se comptent toutes seules.",
    "<b>Messages de terrain en un geste</b> : arrivé sur place, danger, premiers secours, besoin de "
    "renfort. « Danger » et « premiers secours » alertent immédiatement la cellule.",
    "<b>Position des équipes sur la carte</b>, visible des seuls services (mairie, SDIS, "
    "préfecture). Elle n'est partagée que <b>pendant une mission</b> ou avec l'accord de "
    "l'intervenant : personne n'est suivi en dehors.",
    "<b>Sans réseau</b> : les saisies partent dès que le réseau revient, et les cartes IGN sont "
    "dans le téléphone.",
    "<b>Radio de secours</b> (MeshCore, Meshtastic), <b>utilisée au quotidien</b> : quand les réseaux "
    "mobiles tombent, chaque équipe garde son canal et son indicatif, et les SOS sont repérés.",
])
f.append(encart("Pendant une tempête, les antennes relais tombent souvent en même temps que les "
                "lignes. L'application continue de fonctionner sans réseau, et la radio prend le "
                "relais pour les messages courts."))

# ---------------------------------------------------------------- 5
f += titre("5. Les points d'eau incendie, activés par les réserves communales")
f.append(P("Trois sources sont affichées <b>sans jamais être mélangées</b> : la base du SDIS reste la "
           "référence."))
f.append(tableau([
    ["Source", "Rôle", "Qui la tient"],
    ["Base du SDIS", "La référence, importée au <b>schéma national des PEI</b>.", "Le SDIS"],
    ["OpenStreetMap", "Indicative, en attendant la base du SDIS ; jamais mélangée à elle.",
     "Contributeurs OpenStreetMap"],
    ["Terrain", "Point manquant ou indisponible signalé par la réserve ou un intervenant, validé par "
                "la commune, puis transmis au SDIS.", "Commune, réserve"],
], [L * 0.18, L * 0.57, L * 0.25]))
f.append(P("Le circuit réflexe sur un feu", "h2"))
f += puces([
    "Sur un <b>feu</b>, la cellule communale active les points d'eau voulus en un geste ; chaque "
    "point devient une <b>mission</b> pour un binôme de la réserve.",
    "Le binôme indique depuis l'application : <b>en route</b>, <b>point ouvert</b> (remplissage "
    "possible), <b>fermé</b>.",
    "À chaque changement, la cellule est prévenue et le <b>CODIS reçoit un courriel</b> avec accusé "
    "de réception et le lien d'une <b>carte en direct</b> des points ouverts, consultable sans "
    "compte et sans aucun nom de personne.",
    "Les points signalés par le terrain s'exportent au <b>schéma national</b>, prêts à entrer dans "
    "la base du SDIS.",
])
f.append(capture("mairie-points-eau", "La page des points d'eau d'une commune : signalements à valider, "
                 "base du SDIS, couverture, export au schéma national.", "Les points d'eau incendie"))

# ---------------------------------------------------------------- 6
f += titre("6. Les signalements des habitants : soulager le 18")
f.append(P("Lors d'une tempête, une grande part des appels ne relève pas de l'urgence vitale : arbre "
           "sur la chaussée, toiture endommagée, cave inondée, personne isolée mais en sécurité. "
           "Assista-Crise donne aux habitants un <b>autre canal</b>, pris en charge par la commune, et "
           "les renvoie vers le 18 ou le 112 quand il le faut."))
f.append(tableau([
    ["Situation", "Où elle va"],
    ["Danger immédiat, personne blessée, départ de feu",
     "<b>Le 18 ou le 112</b>, rappelés en tête de chaque formulaire (« ce formulaire n'alerte pas les "
     "secours »), sur l'accueil et à la confirmation d'envoi."],
    ["Arbre tombé, route coupée, toiture, inondation",
     "Signalement avec photo localisée ; la commune le confie à une équipe (réserve, services "
     "techniques, bénévoles)."],
    ["Besoin d'aide (hébergement, évacuation, ravitaillement, animaux)",
     "Demande d'aide ; la commune la confie à l'équipe qui convient."],
    ["« Je suis en sécurité », « je suis hors zone »",
     "Autant de recherches et d'appels en moins."],
    ["Appels reçus en mairie", "Le <b>standard de crise</b> enregistre l'appel pour l'habitant, qui "
                               "suit le même circuit."],
], [L * 0.33, L * 0.67]))
f.append(Spacer(1, 6))
f += puces([
    "Chaque signalement est suivi (<b>non traité, en cours, traité</b>) ; la cellule trie, affecte et "
    "exporte.",
    "Les <b>dégâts</b> se relèvent maison par maison, dangers compris (structure, électricité, gaz, "
    "eau), avec des photos datées et infalsifiables pour le dossier de catastrophe naturelle.",
    "La <b>carte publique</b> montre aux habitants les crises et les centres d'accueil ouverts, "
    "jamais les signalements de leurs voisins.",
])
f.append(capture("mairie-signalements", "Les signalements et demandes d'une commune, triés par état, "
                 "zone, distance et compétence.", "Les signalements reçus par la commune"))

# ---------------------------------------------------------------- 7
f += titre("7. Ce que le SDIS voit et reçoit")
f += puces([
    "<b>Une vue d'ensemble</b> : le SDIS voit toute la crise, toutes communes confondues, là où une "
    "mairie ne voit en détail que la sienne.",
    "<b>Des documents au format des sapeurs-pompiers</b> : message « Je suis, je vois, je prévois, "
    "je fais, je demande », compte rendu des actions communales, point de situation, demande "
    "FR-Alert.",
    "<b>La veille du territoire</b> : foyers de feu vus par satellite (jusqu'à toutes les "
    "10 minutes), vigilances, crues, foudre, pluie, rafales. Ces informations complètent la "
    "détection, elles ne la remplacent pas.",
    "<b>Le carroyage</b> des sapeurs-pompiers, sur la carte de la commune.",
    "<b>Un serveur de secours sur place</b>, dans un PC de crise, qui fait fonctionner la plateforme "
    "sans Internet.",
])

# ---------------------------------------------------------------- 8
f += titre("8. Label JNR, protection des données et sécurité")
f.append(P("Label Journée nationale de la résilience", "h2"))
f.append(P("Le projet a été retenu à l'appel à projets 2026 et <b>labellisé le 1er octobre 2026</b> "
           "par la Direction générale de la sécurité civile et de la gestion des crises. Il avait été "
           "labellisé « Résilience Tour » en 2023 et présenté devant la chambre des départements du "
           "Sénat."))
f.append(P("Données personnelles", "h2"))
f += puces([
    "<b>Chiffrement</b> de toutes les données personnelles : noms, coordonnées, adresses, "
    "immatriculations.",
    "<b>Registre des personnes vulnérables</b> à part, sous clé : chaque ouverture est motivée, "
    "limitée et tracée ; jamais ouvert aux associations.",
    "<b>Chacun voit ce qui le concerne</b> : le détail dans sa commune, une synthèse chez les "
    "voisins, la vue d'ensemble pour les services de l'État.",
    "<b>Position des intervenants</b> partagée seulement pendant une mission ou avec leur accord.",
    "<b>Effacement</b> des données personnelles à la clôture de la crise ; chaque collectivité peut "
    "récupérer toutes ses données à tout moment.",
    "<b>Le SDIS et la préfecture ont accès aux données des interventions</b> : c'est écrit dans la "
    "convention que signe chaque commune, et les habitants en sont informés sur chaque formulaire "
    "(annexe A).",
])
f.append(P("Sécurité", "h2"))
f += puces([
    "<b>Double authentification</b> obligatoire pour les comptes des services et des cellules de crise.",
    "Pare-feu réseau et applicatif, blocage automatique des attaques, détection des aspirations de "
    "données, sauvegardes quotidiennes chiffrées.",
    "<b>Traçabilité</b> des consultations sensibles et des exports.",
    "Hébergement en France ; code source public, donc vérifiable.",
])

# ---------------------------------------------------------------- 9
f += titre("9. Ce que nous construirions avec le SDIS 40")
f.append(P("Ce qui reste à construire, et que nous proposons de bâtir avec les équipes du SDIS :"))
f.append(tableau([
    ["Piste", "Principe", "Aujourd'hui"],
    ["<b>API de connexion</b> avec l'outil du SDIS 40",
     "Échanges directs et sécurisés entre les deux outils : points d'eau, synthèses de crise, "
     "signalements utiles au SDIS. Contenu et sens des échanges définis ensemble.",
     "Courriel, lien et fichier au schéma national"],
    ["Regroupement des signalements en double",
     "À l'envoi, l'habitant voit qu'un arbre tombé est déjà signalé à 80 m et répond « c'est le "
     "même » ; la cellule se voit proposer de réunir les signalements proches en un seul incident.",
     "Tri à la main ; déjà fait pour les dégâts"],
    ["Validation des points d'eau par le SDIS",
     "Les points transmis arrivent au SDIS, qui répond : intégré à sa base, refusé avec motif, ou "
     "indisponible ; les communes sont prévenues.",
     "La commune valide ; la base du SDIS fait référence"],
    ["Synthèse automatique vers le CODIS et le COD de la préfecture",
     "Chiffres par commune, sans aucun nom, envoyés à intervalle régulier ou à chaque fait "
     "marquant, avec accusé de réception et carte en direct ; aussi par l'API.",
     "Courriel et carte pour les points d'eau ; documents à la demande"],
], [L * 0.24, L * 0.50, L * 0.26]))

# ---------------------------------------------------------------- 10
f += titre("10. Proposition de démarche pilote")
f.append(tableau([
    ["Étape", "Contenu"],
    ["1. Cadrage", "Démonstration, puis cadrage de l'<b>API de connexion</b> : données échangées, "
                  "sens, sécurité, outils du SDIS concernés."],
    ["2. Points d'eau", "Export de la base des PEI du SDIS 40 depuis son logiciel, au schéma "
                        "national, puis import et contrôle."],
    ["3. Communes pilotes", "Deux ou trois communes landaises dotées d'une réserve communale : "
                            "plan communal, fiches des réservistes, matériel."],
    ["4. Exercices", "Un exercice tempête et un exercice feu de forêt : signalements simulés, "
                     "mobilisation, points d'eau, transmission au CODIS."],
    ["5. Retour d'expérience", "Choix des pistes de la section 9 avec le SDIS, puis extension "
                               "progressive."],
], [L * 0.22, L * 0.78]))

# ---------------------------------------------------------------- annexe A
f.append(PageBreak())
f += titre("Annexe A – Les données échangées")
f.append(P("Les données des communes leur appartiennent. La convention que signe chaque commune "
           "<b>donne au SDIS et à la préfecture l'accès aux données des interventions</b>, par leurs "
           "comptes sur la plateforme et, demain, par l'API de connexion. Les habitants en sont "
           "informés sur chaque formulaire."))
f.append(P("Données des communes", "h2"))
f.append(tableau([
    ["Quand", "Données", "Précautions"],
    ["En continu", "Crises, zone et communes touchées ; chiffres par commune ; signalements de danger "
                   "sur la voie publique (nature, lieu, heure, état) ; points d'eau signalés et leur "
                   "état ; centres d'accueil et places libres ; matériel mobilisable ; bilan des dégâts",
     "Sans les coordonnées des habitants qui signalent"],
    ["Pour une intervention", "Demande d'aide à domicile (adresse, besoin) ; dégâts par adresse avec "
                              "danger (gaz, structure, électricité) ; position des équipes engagées, "
                              "sous leur indicatif ; contacts de crise des communes",
     "Quand l'intervention l'exige ; chaque consultation est tracée"],
    ["Non transmis", "Registre des personnes vulnérables ; pièces d'identité et justificatifs ; "
                     "fiches des bénévoles en dehors de leur engagement",
     "Le registre va au préfet, à sa demande, quand le plan d'alerte et d'urgence est déclenché"],
], [L * 0.18, L * 0.52, L * 0.30]))
f.append(Spacer(1, 4))
f.append(P("En retour, le SDIS peut transmettre sa base de points d'eau, les points indisponibles, "
           "le carroyage, ses réponses sur les points signalés par le terrain, et des consignes à "
           "relayer aux communes."))
f.append(P("Données externes", "h2"))
f.append(tableau([
    ["Données", "Source"],
    ["Vigilances, observations, pluie, rafales, neige et verglas prévus, vent, météo des forêts", "Météo-France"],
    ["Vigilance crues, hauteurs d'eau et débits des rivières", "Vigicrues, Hub'Eau"],
    ["Foyers de feu détectés par satellite", "NASA FIRMS"],
    ["Feux suivis et éclairs vus par satellite", "EUMETSAT (Meteosat troisième génération)"],
    ["Surfaces brûlées", "Copernicus EFFIS"],
    ["Antennes mobiles en panne", "Arcep"],
    ["Routes, circulation, arrêtés de circulation", "Bison Futé, DiaLog"],
    ["Restrictions d'eau", "VigiEau"],
    ["Passages aux urgences", "Santé publique France"],
    ["Défibrillateurs", "Géo'DAE"],
    ["Stations-service et ruptures de carburant", "Prix des carburants"],
    ["Séismes", "BCSF-Rénass"],
    ["Niveau de la mer", "Shom"],
    ["Adresses, risques, entreprises, services publics", "BAN, Géorisques, SIRENE, Annuaire de l'administration"],
], [L * 0.62, L * 0.38]))
f.append(Spacer(1, 4))
f.append(P("<b>Nos calculs</b> : surcote de la mer, cumul de pluie sur 24 heures, tendance des rivières "
           "sur 1 et 3 heures, potentiel d'orage de feu, simulations d'inondation et de ruissellement "
           "par adresse."))

# ---------------------------------------------------------------- annexe
f.append(PageBreak())
f += titre("Annexe B – Aperçu de la plateforme")
f.append(P("Captures prises sur une commune fictive, pendant un exercice. Les noms et adresses sont "
           "inventés."))
for nom, t, leg in [
    ("public-signaler", "Le signalement d'un habitant",
     "Formulaire public : situation, personnes concernées, position, photo."),
    ("terrain-accueil", "L'application de l'intervenant",
     "Les missions de l'équipe, le partage de position pendant l'engagement, le compte rendu."),
    ("mairie-carte", "La carte de crise",
     "Demandes, signalements, équipes, centres et zone de la crise."),
    ("benevole-fiche", "La fiche du bénévole",
     "Coordonnées, disponibilités, diplômes ; le secteur se déduit de l'adresse."),
    ("mairie-veille", "La veille du territoire",
     "Vigilances, pluie, orages, foudre et feux relevés en continu sur la commune."),
    ("pilotage-accueil", "Le pilotage sur tablette",
     "Situation, équipes engagées, accueil, dégâts, radio et main courante."),
]:
    f.append(capture(nom, leg, t))

doc = BaseDocTemplate(SORTIE, pagesize=A4, title="Assista-Crise – " + ENTETE, author="Sylvain Hazera",
                      leftMargin=M, rightMargin=M, topMargin=16 * mm, bottomMargin=20 * mm)
cadre = Frame(M, 20 * mm, W - 2 * M, H - 36 * mm, id="c")
doc.addPageTemplates([PageTemplate("couv", [cadre], onPage=couverture),
                      PageTemplate("std", [cadre], onPage=courante)])
doc.build(f)
print("ok", SORTIE)
