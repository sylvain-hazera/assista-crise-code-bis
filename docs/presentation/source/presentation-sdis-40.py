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
                  "Signalements des habitants lors des épisodes majeurs, hors du 18",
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
           "habitants, les bénévoles, les <b>réserves communales de sécurité civile</b> (RCSC), les "
           "associations agréées et les autorités, et donne à la cellule de crise communale un outil "
           "complet pour conduire la réponse."))
f.append(P("Pour un SDIS, son intérêt est simple : <b>tout ce qui relève de la sauvegarde communale "
           "est pris en charge par les communes, organisé et tracé</b>, au lieu d'arriver au 18 ou de "
           "se perdre. Le SDIS garde la vue d'ensemble et reçoit ce qui le concerne."))
f.append(Spacer(1, 4))
f.append(chiffres([("JNR 2026", "label Journée nationale de la résilience"),
                   ("2022", "née des feux de forêt de Gironde"),
                   ("0 €", "gratuit pour les collectivités et le SDIS"),
                   ("AGPL v3", "code source public")]))
f.append(Spacer(1, 8))
f.append(encart("Assista-Crise ne remplace ni le 18, ni le 112, ni le CODIS, ni le commandement des "
                "opérations de secours. Elle outille le maire et ses moyens communaux, sous la "
                "direction des opérations, pour qu'ils fassent mieux et plus vite ce qui leur revient."))

f += titre("2. Pourquoi les Landes")
f += puces([
    "<b>Le massif forestier des Landes de Gascogne</b> : les feux de 2022, à quelques kilomètres, "
    "sont à l'origine du projet. Le circuit des points d'eau et la veille des feux en découlent.",
    "<b>Les tempêtes</b> : Martin en 1999 et Klaus en 2009 ont montré ce qu'est un afflux d'appels "
    "pour des arbres tombés, des toitures arrachées, des routes coupées. C'est là que les "
    "signalements des habitants, triés par les communes, soulagent le 18.",
    "<b>Les crues</b> de l'Adour et de ses affluents, et le <b>littoral</b> : la veille suit "
    "Vigicrues par tronçon, les vigilances et la pluie.",
    "<b>Des communes rurales et étendues</b>, où les réserves communales et les bénévoles sont les "
    "premiers moyens disponibles.",
])

# ---------------------------------------------------------------- 3
f += titre("3. Le répertoire des bénévoles et de leurs matériels")
f.append(P("Chaque bénévole, réserviste ou membre d'association a une <b>fiche</b> : adresse géocodée "
           "(qui le range dans son secteur), compétences, qualifications avec leur date d'échéance, "
           "justificatifs validés par sa hiérarchie. Les habitants peuvent aussi <b>proposer</b> du "
           "matériel, un véhicule ou un savoir-faire, rattachés à leur fiche."))
f.append(tableau([
    ["Ce qu'on recense", "Exemples"],
    ["Matériel", "Pompes, cuves, remorques, groupes électrogènes, chambres froides, engins (catalogue)"],
    ["Véhicules et transport", "Type, nombre de places ; immatriculation chiffrée"],
    ["Compétences", "Secourisme (diplôme déclaré puis justifié), conduite, tronçonnage, "
                    "<b>ancien sapeur-pompier</b> (calque dédié sur la carte)"],
    ["Disponibilités", "Grille par créneaux, campagnes ciblées pour des dates précises, tours de garde"],
], [L * 0.27, L * 0.73]))
f.append(Spacer(1, 6))
f.append(P("<b>Recherche ciblée</b> : par compétence, permis, qualification à jour, rayon autour de la "
           "crise, commune, département, branche d'équipe. En quelques secondes, la cellule sait qui "
           "peut tronçonner à moins de 15 km et dispose d'une remorque."))
f.append(P("Les <b>RCSC</b> sont rattachées à leur mairie, avec ses droits sauf l'accès au registre "
           "des personnes vulnérables. Une réserve peut venir <b>en renfort</b> dans une commune "
           "voisine, sur accord du maire de cette commune."))

# ---------------------------------------------------------------- 4
f += titre("4. Mobilisation et position depuis l'application")
f += puces([
    "<b>Missions sur le téléphone</b> : application Android, version iPhone (site /terrain) et "
    "pilotage sur tablette. La cellule affecte, l'équipe reçoit.",
    "<b>« Je pars », « Je rentre »</b> à l'heure du serveur : la commune sait à tout moment qui est "
    "engagé, et le relevé d'heures se tient seul.",
    "<b>Messages de terrain en un geste</b> : arrivé sur place, danger, premiers secours, besoin de "
    "renfort. « Danger » et « premiers secours » déclenchent une alerte immédiate à la cellule.",
    "<b>Position des équipes sur la carte</b>, visible des seuls institutionnels. Sur Android, elle "
    "n'est partagée que <b>pendant une mission</b> ; sur iPhone, sur accord explicite et 12 heures "
    "au plus. Jamais de traçage permanent imposé.",
    "<b>Hors réseau</b> : les saisies attendent le retour du réseau, les cartes IGN sont embarquées "
    "sur le téléphone.",
    "<b>Radio de secours</b> MeshCore et Meshtastic, <b>en service au quotidien</b> : un canal et un indicatif par équipe, "
    "détection des SOS, quand les réseaux mobiles tombent.",
])
f.append(encart("Pendant une tempête, les antennes relais tombent souvent en même temps que les "
                "lignes. L'application continue de fonctionner sans réseau, et la radio prend le "
                "relais pour les messages courts."))

# ---------------------------------------------------------------- 5
f += titre("5. Les points d'eau incendie, activés par les réserves communales")
f.append(P("Trois sources sont affichées <b>sans jamais être mélangées</b>, ce qui garantit que la "
           "référence du SDIS reste la sienne :"))
f.append(tableau([
    ["Source", "Rôle", "Qui la tient"],
    ["Base du SDIS", "La référence. Import d'un fichier au <b>schéma national des PEI</b> (CSV ou GeoJSON).",
     "Le SDIS"],
    ["OpenStreetMap", "Indicative, en attendant la base du SDIS ; jamais réexportée vers le SDIS "
                      "(licence ODbL).", "Relevé automatique"],
    ["Terrain", "Point manquant ou indisponible signalé par la réserve ou un intervenant, validé par "
                "la commune, puis marqué « transmis au SDIS ».", "Commune, RCSC"],
], [L * 0.18, L * 0.60, L * 0.22]))
f.append(P("Le circuit réflexe sur un feu", "h2"))
f += puces([
    "Sur une crise de type <b>incendie</b>, la cellule communale active les points d'eau voulus "
    "en un geste ; chaque point devient une <b>mission</b> pour un binôme de la réserve.",
    "Le binôme déclare depuis l'application : <b>en route</b>, <b>point actif</b> (ouvert, "
    "remplissage possible), <b>fermé</b>.",
    "À chaque changement, la cellule est prévenue et le <b>CODIS reçoit un courriel</b> avec accusé "
    "de réception, et un lien vers une <b>carte en direct</b> des points actifs, sans compte et sans "
    "aucun nom de personne. Le lien est révocable.",
    "L'export des points signalés se fait au <b>schéma national</b>, pour intégration dans la base "
    "du SDIS.",
])
f.append(capture("mairie-points-eau", "La page des points d'eau d'une commune : signalements à valider, "
                 "import de la base SDIS, couverture, export au schéma national.", "Les points d'eau incendie"))

# ---------------------------------------------------------------- 6
f += titre("6. Les signalements des habitants : soulager le 18")
f.append(P("Lors d'une tempête, une grande part des appels ne relève pas de l'urgence vitale : arbre "
           "sur la chaussée, toiture endommagée, cave inondée, personne isolée mais en sécurité. "
           "Assista-Crise donne aux habitants un <b>autre canal</b>, traité par la commune et ses "
           "moyens, et les renvoie vers le 18 ou le 112 quand c'est nécessaire."))
f.append(tableau([
    ["Situation", "Où elle va"],
    ["Danger immédiat, personne blessée, départ de feu",
     "<b>Le 18 ou le 112.</b> Rappelé <b>en tête de chaque formulaire</b> de demande et de "
     "signalement (« ce formulaire n'alerte pas les secours »), en pied de page, sur l'accueil, à la "
     "confirmation d'envoi, et dans les catégories concernées (« Départ de feu : appelez d'abord "
     "le 18 ou le 112 »)."],
    ["Arbre tombé, route coupée, toiture, inondation d'un bâtiment",
     "Signalement sur la plateforme, avec photo géolocalisée et orientée ; traité par la commune, "
     "confié à une équipe (RCSC, services techniques, bénévoles)."],
    ["Besoin d'aide (hébergement, évacuation, ravitaillement, animaux)",
     "Demande d'aide ; la commune la confie à l'équipe compétente."],
    ["« Je suis en sécurité », « je suis hors zone »",
     "Déclaration de sécurité : autant de recherches et d'appels en moins."],
    ["Appels reçus en mairie", "Le <b>standard de crise</b> saisit l'appel pour l'habitant, qui "
                               "entre dans le même circuit."],
], [L * 0.33, L * 0.67]))
f.append(Spacer(1, 6))
f += puces([
    "Chaque signalement a un <b>statut</b> (non traité, en cours, traité) ; la cellule filtre, "
    "affecte, et exporte.",
    "Les <b>dégâts</b> font l'objet d'une tournée à pied, maison par maison, avec dangers relevés "
    "(structure, électricité, gaz, eau) et photos scellées, pour le dossier de catastrophe naturelle.",
    "La <b>carte publique</b> montre aux habitants les crises et les centres d'accueil ouverts, "
    "jamais la position des signalements de leurs voisins.",
])
f.append(capture("mairie-signalements", "La liste des signalements et demandes d'une commune, filtrable "
                 "par statut, zone, distance et compétence.", "Les signalements reçus par la commune"))

# ---------------------------------------------------------------- 7
f += titre("7. Ce que le SDIS voit et reçoit")
f += puces([
    "<b>Une vue globale</b> : un compte SDIS voit toute la crise, toutes communes confondues, là "
    "où une mairie ne voit en détail que sa commune.",
    "<b>Des documents au format des sapeurs-pompiers</b> : message « Je suis, je vois, je prévois, "
    "je fais, je demande » (guide de doctrine opérationnelle 2020), compte rendu d'actions "
    "communales (guide PCS 2024), point de situation, demande FR-Alert.",
    "<b>La veille du territoire</b> : foyers de feu détectés par satellite (FIRMS, EFFIS, "
    "Meteosat de troisième génération toutes les 10 minutes), vigilances, Vigicrues par tronçon, "
    "foudre, radar de pluie, rafales. Ce sont des suivis, pas une détection précoce.",
    "<b>Le carroyage</b> des sapeurs-pompiers, importable sur la carte de la commune.",
    "<b>Des serveurs de secours sur site</b> (satellites) : une instance complète qui fonctionne "
    "sans Internet dans un PC de crise.",
])

# ---------------------------------------------------------------- 8
f += titre("8. Label JNR, protection des données et sécurité")
f.append(P("Label Journée nationale de la résilience", "h2"))
f.append(P("Le projet a été retenu à l'appel à projets 2026 et <b>labellisé le 1er octobre 2026</b> "
           "par la Direction générale de la sécurité civile et de la gestion des crises (bureau de "
           "la préparation des populations). Il avait été labellisé « Résilience Tour » en 2023 et "
           "présenté devant la chambre des départements du Sénat."))
f.append(P("Données personnelles (RGPD)", "h2"))
f += puces([
    "<b>Chiffrement en base</b> de toutes les données personnelles (noms, coordonnées, adresses, "
    "immatriculations).",
    "<b>Registre des personnes vulnérables</b> dans un coffre séparé : chaque ouverture exige un "
    "motif, est plafonnée et journalisée ; jamais ouvert aux associations.",
    "<b>Chacun ne voit que son périmètre</b> : le détail dans sa commune, une synthèse chez les "
    "voisins ; la vue globale aux services de l'État.",
    "<b>Position des intervenants</b> partagée seulement pendant une mission ou sur accord explicite.",
    "<b>Purge</b> des données personnelles à la clôture de la crise ; <b>export de réversibilité</b> "
    "pour chaque collectivité ; convention de sous-traitance (article 28) pour les mairies, EPCI et SDIS.",
])
f.append(P("Sécurité", "h2"))
f += puces([
    "<b>Second facteur</b> (code à usage unique) obligatoire pour les comptes à pouvoir.",
    "Pare-feu, <b>pare-feu applicatif</b> (ModSecurity, règles OWASP), bannissement automatique des "
    "attaques, détection des collectes massives, conteneurs durcis, sauvegardes quotidiennes.",
    "<b>Journal d'audit</b> des actions sensibles et des exports.",
    "Hébergement en France ; code source public, donc auditable.",
])

# ---------------------------------------------------------------- 9
f += titre("9. Ce que nous construirions avec le SDIS 40")
f.append(P("Par souci d'exactitude, voici ce qui <b>n'existe pas encore</b> et que le pilote "
           "permettrait de construire avec vos équipes :"))
f.append(tableau([
    ["Piste", "Principe", "Aujourd'hui"],
    ["<b>API de connexion</b> avec les systèmes du SDIS 40",
     "Échanges de machine à machine, authentifiés et journalisés : points d'eau, synthèses de crise, "
     "signalements utiles au SDIS. Périmètre et sens des échanges arrêtés ensemble.",
     "Échanges par courriel, lien et fichier au schéma national"],
    ["Regroupement des signalements en double",
     "Au dépôt, l'habitant voit qu'un arbre tombé est déjà signalé à 80 m et confirme « c'est le "
     "même » ; côté cellule, les signalements proches et de même nature sont proposés au "
     "regroupement en un seul incident, jamais d'office.",
     "Tri à la main ; regroupement déjà fait pour les dégâts"],
    ["Validation des points d'eau par le SDIS",
     "Les points transmis arrivent dans une file du SDIS du département : intégré à la base, "
     "refusé avec motif, ou indisponible signalé en retour aux communes.",
     "La commune valide, le SDIS reste la référence"],
    ["Synthèse automatique vers le CODIS et le COD de la préfecture",
     "Synthèse chiffrée par commune, sans aucun nom, envoyée à intervalle réglé ou à chaque "
     "fait marquant, avec accusé de réception et carte en direct ; disponible aussi par l'API.",
     "Courriel et carte pour les points d'eau ; documents à la demande"],
], [L * 0.24, L * 0.50, L * 0.26]))

# ---------------------------------------------------------------- 10
f += titre("10. Proposition de démarche pilote")
f.append(tableau([
    ["Étape", "Contenu"],
    ["1. Cadrage", "Démonstration sur une commune fictive, puis cadrage de l'<b>API de connexion</b> : "
                  "données échangées, sens, sécurité, systèmes du SDIS concernés."],
    ["2. Points d'eau", "Export de la base des PEI du SDIS 40 au schéma national (quel logiciel "
                        "DECI ?), import et contrôle."],
    ["3. Communes pilotes", "Deux ou trois communes landaises avec une réserve communale : plan "
                            "communal, fiches des réservistes, matériel."],
    ["4. Exercice", "Un exercice tempête et un exercice feu de forêt sur une crise d'essai : "
                    "signalements simulés, mobilisation, points d'eau, transmission au CODIS."],
    ["5. Retour d'expérience", "Priorisation des pistes de la section 9 avec le SDIS, puis "
                               "extension progressive."],
], [L * 0.22, L * 0.78]))
f.append(Spacer(1, 8))
f.append(P("<b>Contact</b> : Sylvain HAZERA, porteur du projet – www.assista-crise.fr – "
           "github.com/sylvain-hazera/assista-crise-code-bis"))

# ---------------------------------------------------------------- annexe
f.append(PageBreak())
f += titre("Annexe – Aperçu de la plateforme")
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
     "Coordonnées, disponibilités, justificatifs ; le secteur découle de l'adresse."),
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
