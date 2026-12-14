# Process d'onboarding de l'Ordre de Malte France, delegation de la Loire (42).
import sys
sys.path.insert(0, "/d")
from commun import *  # noqa: F401,F403

SORTIE = "/d/Assista-Crise-Onboarding-Ordre-de-Malte-42.pdf"
ENTETE = "Onboarding – Ordre de Malte, Loire (42)"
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
    c.drawString(72 * mm, H - 28 * mm, "Assista-Crise – Process d'onboarding")
    c.setFont("Helvetica", 10)
    c.drawString(72 * mm, H - 35 * mm, "Projet labellisé Journée nationale de la résilience 2026")
    logo_jnr(c, W - M - 48 * mm, H - 94 * mm)
    c.setFillColor(NUIT)
    c.setFont("Helvetica-Bold", 28)
    c.drawString(M, H - 110 * mm, "Ordre de Malte France")
    c.drawString(M, H - 122 * mm, "Délégation de la Loire (42)")
    c.setFillColor(TEAL)
    c.setFont("Helvetica", 13)
    c.drawString(M, H - 136 * mm, "Rejoindre Assista-Crise, gérer l'association, équiper le département")
    c.setFillColor(TEXTE)
    c.setFont("Helvetica", 10.5)
    y = H - 154 * mm
    for ligne in ["1. Cadrage et conventions",
                  "2. Création de l'association et du bureau",
                  "3. Gestion de l'association : bénévoles, équipes, disponibilités, mobilisations",
                  "4. Collaboration avec le Département de la Loire",
                  "5. Satellite complet : Assista-Crise sur place, même sans Internet",
                  "6. Exercice de validation et mise en service"]:
        c.drawString(M, y, ligne)
        y -= 7 * mm
    c.setFillColor(PALE)
    c.rect(0, 0, W, 30 * mm, stroke=0, fill=1)
    c.setFillColor(NUIT)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(M, 19 * mm, "Contact")
    c.setFont("Helvetica", 8.5)
    c.drawString(M, 14.5 * mm, "Sylvain HAZERA – www.assista-crise.fr")
    c.drawString(M, 10.5 * mm, "Édition du 14 décembre 2026 – document de travail")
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


def case(items):
    """Liste a cocher (case vide dessinee en texte)."""
    return [Paragraph(i, st["case"], bulletText="o") for i in items]


st["case"] = ParagraphStyle("case", parent=st["puce"], bulletFontName="ZapfDingbats", bulletFontSize=9, leftIndent=14)
f = [NextPageTemplate("std"), PageBreak()]

# ------------------------------------------------------------------ vue d'ensemble
f += titre("En une page")
f.append(P("La délégation de la Loire de l'Ordre de Malte France souhaite trois choses : "
           "<b>rejoindre Assista-Crise</b> comme association agréée de sécurité civile (AASC), "
           "<b>y gérer une partie de la vie de l'association</b> (bénévoles, équipes, qualifications, "
           "disponibilités, mobilisations), et, dans le cadre de sa collaboration avec le "
           "<b>Département de la Loire</b>, disposer d'un <b>satellite complet</b> : une instance "
           "Assista-Crise installée sur place, qui continue de fonctionner quand Internet tombe."))
f.append(chiffres([("6", "étapes"), ("≈ 6 semaines", "du cadrage à la mise en service"),
                   ("1", "référent Ordre de Malte"), ("0", "port entrant à ouvrir pour le satellite")]))
f.append(Spacer(1, 8))
f.append(tableau([
    ["Étape", "Ce qui se passe", "Qui", "Durée indicative"],
    ["1. Cadrage", "Réunion, choix d'organisation, conventions et avenant RGPD", "Ordre de Malte 42, Assista-Crise, Département", "Semaine 1"],
    ["2. Création", "Fred crée son compte puis l'association ; contrôle de l'agrément, bureau nommé", "Fred, puis Assista-Crise", "Semaine 1"],
    ["3. Gestion", "Import des bénévoles, équipes, qualifications, disponibilités", "Bureau et encadrement", "Semaines 2 à 4"],
    ["4. Département", "Convention, amorçage du territoire, invitation des communes", "Département, Ordre de Malte 42", "Semaines 2 à 5"],
    ["5. Satellite", "Matériel, installation, validation, cartes hors ligne", "Référent technique, Assista-Crise", "Semaines 3 à 5"],
    ["6. Exercice", "Crise d'essai, coupure d'Internet simulée, retour d'expérience", "Tous", "Semaine 6"],
], [24 * mm, 68 * mm, 46 * mm, L - 138 * mm]))
f.append(Spacer(1, 8))
f.append(encart("Principe constant : l'association et le Département restent propriétaires de leurs "
                "données. Tout peut être exporté à tout moment (export complet en ZIP), et le "
                "registre des personnes vulnérables du Département ou des communes n'est jamais "
                "ouvert à une association, quelle qu'elle soit."))

# ------------------------------------------------------------------ 1. cadrage
f.append(PageBreak())
f += titre("1. Cadrage et conventions")
f.append(P("Une réunion d'une heure et demie, avec Fred (référent de la délégation), un ou deux "
           "membres du bureau, le correspondant du Département et Assista-Crise. Elle tranche les "
           "points ci-dessous ; le reste du process en découle."))
f.append(P("Les décisions à prendre", "h2"))
f.append(tableau([
    ["Question", "Recommandation", "Pourquoi"],
    ["Comment l'Ordre de Malte apparaît sur la plateforme ?",
     "Une association « Ordre de Malte France » ; la délégation de la Loire en est l'équipe "
     "départementale, et chaque antenne locale une équipe fille.",
     "Une AASC est agréée au niveau national. D'autres délégations pourront rejoindre plus tard "
     "sans rien refaire. Les bénévoles sont rangés d'office dans leur section départementale."],
    ["Faut-il un site à ses couleurs (marque blanche) ?",
     "Pas au démarrage.",
     "Possible ensuite avec un nom de domaine de l'association ; cela ne change ni les données "
     "ni les droits."],
    ["Qui est au bureau sur la plateforme ?",
     "Le président de la délégation, Fred, et une à trois personnes de plus.",
     "Le bureau valide les adhésions, les qualifications et les étapes de recrutement, où que "
     "les candidats habitent dans le département."],
    ["À qui appartient le satellite ?",
     "À l'association s'il est opéré par elle ; au Département s'il est installé et exploité "
     "dans ses locaux par ses agents.",
     "Un satellite appartient à une seule institution : il porte sa charte et ses comptes. "
     "Voir l'étape 5."],
    ["Quelle forme prend la collaboration avec le Département ?",
     "Une convention de délégation de gestion si l'association exploite la plateforme pour le "
     "Département ; sinon, un simple compte du Département.",
     "Voir l'étape 4."],
], [45 * mm, 62 * mm, L - 107 * mm]))
f.append(P("Les documents", "h2"))
f += puces([
    "<b>Arrêté d'agrément de sécurité civile</b> de l'Ordre de Malte France (copie) : Fred crée "
    "l'association lui-même, mais ses droits de bureau ne s'ouvrent qu'après ce contrôle.",
    "<b>Conditions d'utilisation</b> de la plateforme, acceptées par l'association.",
    "<b>Avenant RGPD (article 28)</b> : Assista-Crise est sous-traitant des données des bénévoles ; "
    "l'association reste responsable du traitement. À signer avant l'import des bénévoles.",
    "<b>Convention avec le Département</b>, si la délégation de gestion est retenue (étape 4).",
])
f.append(P("Ce qu'Assista-Crise ne fait pas", "h2"))
f.append(P("La plateforme gère l'opérationnel et les ressources humaines utiles à l'opérationnel. "
           "Elle ne gère ni la <b>comptabilité</b>, ni les <b>cotisations</b> (l'adhésion y est "
           "enregistrée, sans cotisation), ni les <b>dons</b>, ni le <b>catalogue de formations</b>. "
           "Ces outils restent ceux que l'association utilise aujourd'hui."))

# ------------------------------------------------------------------ 2. creation
f.append(CondPageBreak(130 * mm))
f += titre("2. Création de l'association et du bureau")
f.append(P("Fred s'inscrit lui-même puis crée l'association, en libre-service. Assista-Crise "
           "n'intervient qu'une fois, pour contrôler l'agrément et ouvrir les droits du bureau."))
f.append(P("Parcours", "h2"))
f.append(tableau([
    ["Qui", "Geste", "Résultat"],
    ["Fred", "Sur www.assista-crise.fr, <b>Inscription</b> en compte institutionnel ; il déclare "
             "l'institution « Ordre de Malte France », type <b>AASC</b>.",
     "Compte créé, courriel d'activation envoyé."],
    ["Fred", "Clic sur le <b>lien d'activation</b>.",
     "Compte actif ; la plateforme cherche une institution existante (domaine de l'adresse "
     "électronique, annuaire officiel)."],
    ["Fred", "Écran <b>« Compléter l'inscription »</b> : si l'Ordre de Malte France n'existe pas "
             "encore, il le <b>crée</b> (nom, type AASC, adresse, téléphone, courriel) et choisit "
             "son rôle. S'il existe déjà (autre délégation), il le <b>rejoint</b>.",
     "Fred est « Créateur » et contact principal de l'association."],
    ["Assista-Crise", "Alerte « Nouvelle institution » reçue : contrôle de l'<b>arrêté "
                      "d'agrément</b>, puis Fred est nommé <b>membre du bureau</b>.",
     "La rubrique « Mon association » s'ouvre ; Fred peut valider les adhésions et gérer les membres."],
    ["Fred", "Crée l'équipe départementale <b>« Loire »</b> (échelon départemental, territoire 42).",
     "Les bénévoles de la Loire y sont rangés d'office, d'après leur adresse."],
], [28 * mm, 84 * mm, L - 112 * mm]))
f.append(Spacer(1, 6))
f.append(P("Ensuite", "h2"))
f += puces([
    "Fred <b>ajoute les autres membres du bureau</b> et crée les <b>antennes locales</b> comme "
    "équipes filles, chacune avec deux cadres (Intervenants, Encadrement).",
    "Les <b>salons de discussion</b> de chaque équipe naissent avec elle ; un salon d'annonces "
    "sert aux consignes descendantes.",
    "Le menu de l'administration fait apparaître la rubrique <b>« Mon association »</b> : "
    "Membres, Campagnes de disponibilité, Demandes de mobilisation.",
])
f.append(encart("Le rôle « bureau » est porté par le rattachement à l'association, pas par le compte : "
                "un membre du bureau de l'Ordre de Malte peut être simple bénévole ailleurs, ou agent "
                "d'une mairie, sans mélange des droits."))

# ------------------------------------------------------------------ 3. gestion
f += titre("3. Gestion de l'association")
f.append(P("3.1 Import des bénévoles", "h2"))
f.append(P("Le bureau fournit un fichier tableur (Excel ou CSV), une ligne par bénévole. Seules "
           "les colonnes ci-dessous sont lues ; toute autre colonne est ignorée et n'est jamais "
           "stockée. Les en-têtes peuvent garder leur nom d'origine : on les fait correspondre à "
           "l'import."))
f.append(tableau([
    ["Colonne", "Obligatoire", "Remarque"],
    ["Prénom, Nom, Email", "oui", "L'adresse électronique sert à l'activation du compte."],
    ["Téléphone", "conseillé", "Pour les mobilisations par SMS."],
    ["Adresse, Code postal, Ville", "conseillé", "L'adresse est géocodée : elle détermine l'équipe départementale."],
    ["Métier ou formation, Situation", "non", "Salarié, retraité, étudiant…"],
    ["Disponibilité déclarée", "non", "Occasionnelle, régulière ou fréquente (volume annuel, pas un planning)."],
    ["Date de naissance, Date d'adhésion", "non", ""],
    ["Diplôme de premier secours (oui/non)", "non", "Déclaratif ; le justificatif se dépose ensuite."],
    ["Compétences", "non", "Noms du catalogue séparés par « ; »."],
], [55 * mm, 22 * mm, L - 77 * mm]))
f.append(Spacer(1, 4))
f += puces([
    "Chaque bénévole reçoit un <b>courriel d'activation propre aux bénévoles</b> qui le mène à sa "
    "fiche : il relit ce que l'import a saisi, dépose ses justificatifs, et choisit un mot de "
    "passe s'il le souhaite.",
    "Les nouveaux venus s'inscrivent eux-mêmes en désignant l'Ordre de Malte : leur candidature "
    "attend la <b>validation du bureau</b>. Un membre accepté arrive au niveau « intervenant » ; "
    "le bureau l'élève quand il est formé.",
])
f.append(P("3.2 Qualifications et justificatifs", "h2"))
f += puces([
    "Le bénévole <b>dépose</b> ses diplômes (PSC1, PSE1, PSE2, permis…) depuis sa fiche ; sa "
    "hiérarchie les <b>valide</b>. Les pièces sont chiffrées.",
    "La conservation des pièces suit une politique annoncée et appliquée telle quelle.",
])
f.append(P("3.3 Équipes, disponibilités, mobilisations", "h2"))
f.append(tableau([
    ["Besoin", "Outil", "Ce qu'il apporte"],
    ["Organiser les antennes", "Arborescence des équipes", "Fiches, recherche, tri, sélection multiple pour composer une équipe terrain."],
    ["Savoir qui sera là", "Grille de l'association, en créneaux", "Un moteur de disponibilité unique, lu par la constitution des équipes."],
    ["Préparer un dispositif", "Campagnes de disponibilité", "Solliciter en masse sur critères (compétences, territoire) pour des dates précises."],
    ["Assurer une permanence", "Tours de garde", "Répartition automatique des rotations."],
    ["Partir en mission", "Demandes de mobilisation", "Attestation PDF prévisualisée, vérifiable par QR code ; extraction CSV."],
], [36 * mm, 46 * mm, L - 82 * mm]))
f.append(Spacer(1, 6))
f.append(P("3.4 Intervenir sur une crise", "h2"))
f += puces([
    "L'association <b>se déclare acteur</b> d'une crise ; <b>chaque mairie accepte ou refuse "
    "pour sa commune</b>. L'Ordre de Malte ne voit que les communes qui l'ont accepté.",
    "Les missions arrivent sur le téléphone des intervenants (application Android ou site "
    "/terrain sur iPhone) ; « Je pars », « Je rentre » tiennent la cellule informée.",
    "Une association n'a <b>jamais</b> accès au registre des personnes vulnérables : seulement "
    "des secteurs anonymisés et leur nombre.",
])

# ------------------------------------------------------------------ 4. departement
f += titre("4. Collaboration avec le Département de la Loire")
f.append(P("Deux formes sont possibles. Elles se décident à l'étape 1 et peuvent évoluer."))
f.append(tableau([
    ["", "Compte du Département", "Délégation de gestion à l'Ordre de Malte"],
    ["Principe", "Le Département a son propre compte et l'utilise lui-même.",
     "L'association exploite la plateforme pour le Département : elle crée le compte, saisit, tient à jour."],
    ["Convention", "Conditions d'utilisation seules.",
     "Convention signée hors plateforme ; référence, date, échéance et PDF chiffré enregistrés."],
    ["Qui agit", "Les agents du Département.",
     "Le bureau et l'encadrement des équipes qui couvrent la Loire, calculés automatiquement. "
     "Chaque action porte la mention « par délégation – Ordre de Malte »."],
    ["Registre des vulnérables", "Le Département, nominativement habilité.",
     "Jamais ouvert à l'association : présence non détaillée seulement."],
    ["Fin", "—",
     "Rupture possible au cas par cas ; pendant une crise, confirmation et motif exigés. "
     "Le Département garde l'export de ses données."],
], [32 * mm, 58 * mm, L - 90 * mm]))
f.append(P("L'amorçage du territoire", "h2"))
f.append(P("Une fois le Département créé, un <b>amorçage départemental</b> récupère à l'avance tout "
           "ce dont on aura besoin le jour J. Les étapes sont relançables et l'avancement se lit "
           "en direct :"))
f += puces([
    "référentiel des communes, puis <b>annuaire officiel</b> de toutes les mairies et "
    "intercommunalités de la Loire, versé à l'annuaire de crise du Département ;",
    "<b>adresses</b> (Base adresse nationale) commune par commune ;",
    "<b>risques</b> de chaque commune (Géorisques) et <b>sites sensibles</b> (open data) ;",
    "<b>entreprises</b> utiles en crise (SIRENE), commune par commune ;",
    "<b>pré-calcul des simulations</b> d'inondation et de ruissellement.",
])
f.append(P("Ensuite, la fenêtre « Préparer l'invitation » permet d'inviter les communes une à une, "
           "avec un aperçu exact du courriel avant tout envoi."))
f.append(encart("Pour un département entier, l'amorçage prend plusieurs heures à quelques jours "
                "(appels espacés pour ménager les services publics). Il se lance dès la semaine 2 "
                "pour être fini avant l'installation du satellite, qui en emporte les cartes."))

# ------------------------------------------------------------------ 5. satellite
f += titre("5. Satellite complet : Assista-Crise sur place")
f.append(P("Le profil <b>« complet »</b> installe sur une machine locale un site Assista-Crise "
           "entier, avec la passerelle radio et les <b>cartes hors ligne</b> de la Loire et des "
           "départements voisins. Si Internet tombe, la cellule continue de travailler sur le "
           "réseau local ; au retour de la connexion, le travail remonte au site central."))
f.append(P("5.1 Le matériel à prévoir", "h2"))
f.append(tableau([
    ["Élément", "Recommandation"],
    ["Machine", "Un PC sous Linux (Debian ou Ubuntu) ou un Raspberry Pi 5 de 8 Go. Prévoir un "
                "disque SSD : une carte SD s'use et peut être retirée."],
    ["Alimentation", "Onduleur, ou alimentation secourue du local de crise."],
    ["Réseau", "Une prise du réseau local du lieu de crise, et un accès Internet sortant. "
               "Aucun port entrant à ouvrir : c'est toujours le satellite qui appelle."],
    ["Radio (facultatif)", "Un nœud MeshCore ou Meshtastic branché en USB, détecté automatiquement."],
    ["Lieu", "Salle de crise ou PC départemental ; accès physique limité."],
], [32 * mm, L - 32 * mm]))
f.append(P("5.2 L'installation, en trois gestes", "h2"))
f += puces([
    "<b>Sur le site central</b>, un administrateur de l'institution propriétaire ouvre la page "
    "<b>Satellites</b>, choisit « Complet » et génère le jeton (valable 24 heures, usage unique).",
    "<b>Sur la machine</b>, le référent technique copie les deux commandes affichées "
    "(téléchargement du code, puis <font face='Courier'>./installer.sh installer &lt;jeton&gt;</font>). "
    "Le script installe Docker si besoin, enrôle le satellite et attend.",
    "<b>Sur le site central</b>, on clique <b>Valider</b>. Le satellite récupère seul ses "
    "identifiants, génère ses secrets, détecte les radios, télécharge les cartes et passe "
    "« Actif » environ une minute plus tard.",
])
f.append(P("5.3 Ce qu'il faut savoir", "h2"))
f += puces([
    "<b>Ce qui remonte au central</b> : dossiers et leur fil, missions, déclarations de sécurité, "
    "messages radio. Les demandes des habitants n'en font pas partie : elles arrivent par Internet.",
    "<b>Un objet modifié des deux côtés</b> pendant la coupure crée un conflit, signalé et "
    "jamais tranché automatiquement.",
    "<b>Les fichiers déposés sur le satellite y restent</b>, chiffrés par une clé propre au "
    "satellite. Le fichier de configuration <font face='Courier'>.env</font> doit être "
    "<b>sauvegardé</b> : sans lui, ces fichiers seraient perdus.",
    "<b>Mises à jour</b> depuis la page Satellites, d'un bouton ; seules des versions signées "
    "s'installent, et l'ancienne version tourne tant que la nouvelle n'est pas prête.",
    "La <b>première construction</b> est longue sur un Raspberry Pi (compter une heure ou plus).",
])

# ------------------------------------------------------------------ 6. exercice
f += titre("6. Exercice de validation et mise en service")
f.append(P("Avant la mise en service, un exercice sur une <b>crise d'essai</b> : elle est marquée "
           "comme exercice, n'envoie aucune alerte aux habitants et n'est jamais clôturée "
           "(la clôture déclenche la purge des données)."))
f.append(tableau([
    ["Scénario", "Ce qu'on vérifie"],
    ["Le Département ouvre la crise, l'Ordre de Malte se déclare acteur",
     "Les mairies concernées acceptent ; l'association ne voit que leurs communes."],
    ["Campagne de disponibilité, puis mobilisation d'une équipe",
     "Les bénévoles répondent depuis leur téléphone ; les attestations sont émises et vérifiées au QR."],
    ["Missions sur le terrain", "« Je pars », « Je rentre », comptes rendus, photos."],
    ["Coupure d'Internet du satellite (câble retiré)",
     "La cellule continue sur le satellite : cartes, dossiers, missions, radio."],
    ["Retour d'Internet", "Le travail local remonte ; les éventuels conflits sont listés."],
    ["Retour d'expérience", "Ajustements des équipes, des droits et du matériel."],
], [70 * mm, L - 70 * mm]))
f.append(P("Liste de contrôle", "h2"))
f.append(P("Ce que l'Ordre de Malte 42 prépare", "h2"))
f += case([
    "Inscription de Fred et création de l'association (section 2).",
    "Copie de l'arrêté d'agrément ; conditions d'utilisation et avenant RGPD signés.",
    "Noms et adresses électroniques des membres du bureau.",
    "Organigramme : délégation, antennes locales, responsables.",
    "Fichier des bénévoles (colonnes de la section 3.1).",
    "Liste des qualifications suivies (PSC1, PSE1, PSE2, conduite…).",
    "Un référent technique pour le satellite, et la machine décrite en 5.1.",
])
f.append(P("Ce que le Département prépare", "h2"))
f += case([
    "Choix entre compte propre et délégation de gestion ; convention signée le cas échéant.",
    "Correspondant(s) et lieu d'installation du satellite s'il l'héberge.",
    "Liste des communes à inviter en priorité.",
])
f.append(P("Ce qu'Assista-Crise fait", "h2"))
f += case([
    "Contrôle de l'arrêté d'agrément dès la création de l'association, puis nomination de Fred au bureau.",
    "Accompagnement de l'import, de l'amorçage départemental et de l'installation du satellite.",
    "Animation de l'exercice et du retour d'expérience.",
])

doc = BaseDocTemplate(SORTIE, pagesize=A4, title="Assista-Crise – " + ENTETE, author="Sylvain Hazera",
                      leftMargin=M, rightMargin=M, topMargin=16 * mm, bottomMargin=20 * mm)
cadre = Frame(M, 20 * mm, W - 2 * M, H - 36 * mm, id="c")
doc.addPageTemplates([PageTemplate("couv", [cadre], onPage=couverture),
                      PageTemplate("std", [cadre], onPage=courante)])
doc.build(f)
print("ok", SORTIE)
