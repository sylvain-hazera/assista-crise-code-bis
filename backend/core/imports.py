"""Import CSV/XLS de listes pour une institution — personnel communal et élus dans un premier
temps (voir ImportPersonnelCommunalView/ImportApercuView, core/views.py). Toujours ré-analysé à
chaque appel plutôt que mis en cache côté serveur entre l'aperçu et l'import réel (fichiers de
quelques centaines de lignes au plus pour une commune, coût de re-parsing négligeable — évite
toute gestion d'état serveur entre les deux étapes).

Garde-fou volontaire : cette app ne doit JAMAIS héberger de donnée de santé (voir le même principe
déjà posé sur DeclarationSecurite). Les champs cibles d'un import sont une liste FERMÉE
(CHAMPS_PERSONNEL_COMMUNAL) — aucune colonne du fichier source au-delà de ceux mappés
explicitement n'est jamais lue ni stockée, quelle que soit sa présence dans le fichier."""
import codecs
import csv
import io
import unicodedata

import openpyxl

CHAMPS_PERSONNEL_COMMUNAL = ["prenom", "nom", "email", "telephone", "fonction"]

# Import de BÉNÉVOLES d'une association (voir importer_benevoles_association). Liste fermée
# elle aussi, pour la même raison : aucune colonne au-delà n'est jamais lue ni stockée.
#
# `code_postal` en plus du personnel communal : c'est lui qui décide de l'équipe départementale
# d'accueil. `metier` plutôt que `fonction` -- « Assureur » n'est pas une fonction dans
# l'association, et le ranger dans `fonction` ferait afficher « Assureur » là où l'écran attend
# « Référent » ou « Membre du bureau ».
CHAMPS_BENEVOLES = [
    "prenom", "nom", "email", "telephone",
    "adresse", "code_postal", "ville",
    "metier", "situation", "disponibilite", "date_naissance",
    "diplome_premier_secours", "message", "date_adhesion", "competences",
]

LABELS_BENEVOLES = {
    "prenom": "Prénom",
    "nom": "Nom",
    "email": "Email",
    "telephone": "Téléphone",
    "adresse": "Adresse (géocodée — détermine l'équipe départementale)",
    "code_postal": "Code postal",
    "ville": "Ville",
    "metier": "Métier ou formation",
    "situation": "Situation (salarié, retraité…)",
    "disponibilite": "Disponibilité déclarée (volume annuel)",
    "date_naissance": "Date de naissance",
    "diplome_premier_secours": "Diplôme de premier secours déclaré (oui/non)",
    "message": "Message laissé à l'adhésion",
    "date_adhesion": "Date d'adhésion",
    "competences": "Compétences (noms du catalogue, séparés par « ; »)",
}

#: RACINES cherchées dans le texte normalisé, et non valeurs exactes. Les formulaires écrivent
#: en forme inclusive — « Salarié(e) », « Chef(fe) d'entreprise (artisan, profession
#: libérale, etc.) » — et la normalisation transforme les parenthèses en espaces : « Salarié(e) »
#: devient « salarie e ». Une table de valeurs exactes ne reconnaîtrait donc rien, ce qu'un
#: premier essai a confirmé. On cherche une racine distinctive, insensible à la forme.
#:
#: L'ordre compte : la première racine trouvée gagne. Elles sont choisies pour ne pas se
#: recouvrir.
RACINES_SITUATION = (
    ("retraite", "RETRAITE"),
    ("salarie", "SALARIE"),
    ("fonctionnaire", "FONCTIONNAIRE"),
    ("etudiant", "ETUDIANT"),
    ("emploi", "RECHERCHE_EMPLOI"),
    ("entreprise", "INDEPENDANT"),
    ("artisan", "INDEPENDANT"),
    ("liberale", "INDEPENDANT"),
    ("independant", "INDEPENDANT"),
)

#: La disponibilité est exportée sous la forme « 1 - Occasionnelle (- de 5 jours par an) » :
#: le CHIFFRE de tête est l'information stable, le libellé change au gré des reformulations du
#: formulaire. On lit donc le chiffre d'abord, le texte ensuite.
CORRESPONDANCES_DISPONIBILITE_RANG = {
    "1": "OCCASIONNELLE",
    "2": "REGULIERE",
    "3": "FREQUENTE",
}
CORRESPONDANCES_DISPONIBILITE_TEXTE = {
    "occasionnelle": "OCCASIONNELLE",
    "reguliere": "REGULIERE",
    "frequente": "FREQUENTE",
}

LABELS_PERSONNEL_COMMUNAL = {
    "prenom": "Prénom",
    "nom": "Nom",
    "email": "Email",
    "telephone": "Téléphone",
    "fonction": "Fonction (ex: Maire, 1er adjoint, DGS, agent technique...)",
}


# Bornes d'un fichier importé (23/12/2026) : rien ne bornait ni la taille, ni le nombre de
# lignes ou de colonnes, ni la taille décompressée d'un XLSX (quelques Mo sur le réseau peuvent
# en faire plusieurs Go en mémoire). Un import réel compte quelques centaines de lignes.
MAX_OCTETS_IMPORT = 10 * 1024 * 1024
MAX_OCTETS_DECOMPRESSES_XLSX = 100 * 1024 * 1024
MAX_LIGNES_IMPORT = 10000
MAX_COLONNES_IMPORT = 200


def _trop_de_lignes():
    return ValueError(f"Ce fichier dépasse {MAX_LIGNES_IMPORT} lignes : découpez-le en plusieurs imports.")


def parse_fichier(fichier):
    """Retourne (colonnes, lignes) où colonnes est la liste des en-têtes dans l'ordre du
    fichier et lignes une liste de dict {colonne: valeur}. Détecte CSV vs XLSX par extension ;
    lève ValueError si le format n'est pas reconnu ou si le fichier dépasse les bornes."""
    taille = getattr(fichier, "size", None)
    if taille is not None and taille > MAX_OCTETS_IMPORT:
        raise ValueError(f"Ce fichier dépasse {MAX_OCTETS_IMPORT // (1024 * 1024)} Mo.")
    nom = (fichier.name or "").lower()
    if nom.endswith(".xlsx"):
        return _parse_xlsx(fichier)
    if nom.endswith(".csv"):
        return _parse_csv(fichier)
    raise ValueError("Format de fichier non reconnu — utilisez un fichier .csv ou .xlsx.")


# Encodages essayés dans l'ordre pour un CSV. utf-8 d'abord (le bon cas), puis cp1252 :
# c'est ce qu'écrit Excel sous Windows avec « CSV (séparateur point-virgule) », de loin le
# chemin le plus courant pour une mairie, et le seul caractère accentué suffit à faire échouer
# un décodage utf-8 strict. latin-1 en dernier ne peut jamais lever (tout octet y est valide) :
# il sert de filet pour ne JAMAIS rejeter un fichier sur son encodage -- au pire un accent
# s'affiche de travers dans l'aperçu, ce que l'utilisateur voit et peut corriger, au lieu d'une
# erreur technique incompréhensible (constat terrain du 2026-10-25 : trois tentatives d'import
# refusées avec « 'utf-8' codec can't decode byte 0xe9 »).
ENCODAGES_CSV = ("utf-8", "cp1252", "latin-1")

# Séparateurs candidats, départagés sur la seule ligne d'en-têtes : compter sur tout le fichier
# faisait choisir la virgule dès qu'une seule cellule de données en contenait une (« Dupont,
# Jean » dans un commentaire, un montant « 1,5 »...).
SEPARATEURS_CSV = (";", ",", "\t")


def _decoder_csv(octets):
    """Texte décodé sans BOM, quel que soit l'encodage d'origine (voir ENCODAGES_CSV)."""
    if octets.startswith(codecs.BOM_UTF8):
        octets = octets[len(codecs.BOM_UTF8):]
    for encodage in ENCODAGES_CSV:
        try:
            return octets.decode(encodage)
        except UnicodeDecodeError:
            continue
    # Inatteignable tant que latin-1 est dans la liste, gardé pour que la fonction reste
    # correcte si ENCODAGES_CSV change un jour.
    raise ValueError(
        "Impossible de lire le texte de ce fichier — réenregistrez-le depuis votre tableur "
        "au format « CSV UTF-8 »."
    )


def _separateur_csv(premiere_ligne):
    occurrences = {sep: premiere_ligne.count(sep) for sep in SEPARATEURS_CSV}
    meilleur = max(occurrences, key=lambda sep: occurrences[sep])
    # Une seule colonne (aucun séparateur trouvé) : le choix est sans effet, on garde le
    # point-virgule, convention française.
    return meilleur if occurrences[meilleur] else ";"


def _parse_csv(fichier):
    brut = fichier.read(MAX_OCTETS_IMPORT + 1)
    if len(brut) > MAX_OCTETS_IMPORT:
        raise ValueError(f"Ce fichier dépasse {MAX_OCTETS_IMPORT // (1024 * 1024)} Mo.")
    contenu = _decoder_csv(brut)
    premiere_ligne = contenu.splitlines()[0] if contenu else ""
    reader = csv.reader(io.StringIO(contenu), delimiter=_separateur_csv(premiere_ligne))
    try:
        entetes = next(reader)
    except StopIteration:
        raise ValueError("Ce fichier est vide — la première ligne doit contenir les en-têtes de colonnes.")
    # En-têtes nettoyées : un espace de fin invisible (« Email » / « Email ») empêchait la
    # pré-sélection de la colonne et obligeait à tout remapper à la main.
    colonnes = [str(c).strip() for c in entetes]
    if len(colonnes) > MAX_COLONNES_IMPORT:
        raise ValueError(f"Ce fichier a plus de {MAX_COLONNES_IMPORT} colonnes.")
    lignes = []
    for row in reader:
        if not any((v or "").strip() for v in row):
            continue
        if len(lignes) >= MAX_LIGNES_IMPORT:
            raise _trop_de_lignes()
        lignes.append({colonnes[i]: row[i] if i < len(row) else None for i in range(len(colonnes))})
    return colonnes, lignes


def _parse_xlsx(fichier):
    # Taille décompressée lue dans le sommaire de l'archive AVANT de l'ouvrir.
    import zipfile
    try:
        with zipfile.ZipFile(fichier) as archive:
            decompresse = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile:
        raise ValueError("Ce fichier .xlsx est illisible.")
    if decompresse > MAX_OCTETS_DECOMPRESSES_XLSX:
        raise ValueError("Ce classeur est trop volumineux une fois ouvert : découpez-le.")
    fichier.seek(0)
    classeur = openpyxl.load_workbook(fichier, read_only=True, data_only=True)
    feuille = classeur.active
    lignes_brutes = feuille.iter_rows(values_only=True)
    entetes = next(lignes_brutes, [])
    colonnes = [str(c).strip() if c is not None else "" for c in entetes]
    if len(colonnes) > MAX_COLONNES_IMPORT:
        raise ValueError(f"Ce fichier a plus de {MAX_COLONNES_IMPORT} colonnes.")
    lignes = []
    for row in lignes_brutes:
        if all(v is None for v in row):
            continue
        if len(lignes) >= MAX_LIGNES_IMPORT:
            raise _trop_de_lignes()
        lignes.append({colonnes[i]: row[i] if i < len(row) else None for i in range(len(colonnes))})
    return colonnes, lignes


def _normaliser_entete(valeur) -> str:
    """Forme comparable d'un en-tête : sans accent, sans casse, sans espaces superflus, et
    tronquée avant une parenthèse explicative.

    Les fichiers d'exemple portent le libellé complet en en-tête, parenthèse comprise (« Fonction
    (ex: Maire, 1er adjoint, DGS, agent technique...) »). Quelqu'un qui le télécharge, le remplit
    et le renvoie doit être reconnu ; quelqu'un qui a raccourci l'en-tête en « Fonction » aussi,
    parce que c'est ce que fait n'importe qui en relisant son fichier."""
    texte = str(valeur or "")
    coupe = texte.split("(")[0]
    sans_accent = unicodedata.normalize("NFKD", coupe).encode("ascii", "ignore").decode("ascii")
    return " ".join(sans_accent.lower().replace("_", " ").split())


def mapping_depuis_entetes(colonnes, labels) -> dict:
    """Correspondance {champ_cible: colonne_source} déduite des seuls en-têtes du fichier.

    Raison d'être : l'étape de correspondance manuelle est le moment où un import se perd. Or
    dans le cas de loin le plus fréquent — la mairie télécharge le fichier d'exemple, le remplit
    et le renvoie — les en-têtes sont déjà les bons, et faire remapper six colonnes à la main
    n'apporte rien qu'une occasion de se tromper. Les en-têtes sont reconnus sur leur libellé
    (« Prénom ») comme sur le nom technique du champ (« prenom »), la casse et les accents étant
    ignorés.

    Ne devine rien au-delà : un en-tête non reconnu n'est pas rapproché « au plus proche », il
    est simplement laissé de côté et l'appelant retombe sur la correspondance manuelle. La liste
    des champs cibles reste FERMÉE (voir le docstring du module) — aucune colonne hors de
    `labels` n'est jamais lue."""
    index = {}
    for champ, libelle in labels.items():
        index.setdefault(_normaliser_entete(libelle), champ)
        index.setdefault(_normaliser_entete(champ), champ)

    mapping = {}
    for colonne in colonnes:
        champ = index.get(_normaliser_entete(colonne))
        # Première colonne reconnue gagne : un fichier qui aurait deux colonnes « Nom » ne doit
        # pas voir la seconde, souvent vide, écraser la première.
        if champ and champ not in mapping:
            mapping[champ] = colonne
    return mapping


def _valeur(ligne, mapping, champ):
    colonne_source = mapping.get(champ)
    if not colonne_source:
        return ""
    valeur = ligne.get(colonne_source)
    return str(valeur).strip() if valeur is not None else ""


def importer_personnel_communal(request, institution, lignes, mapping, cle_invitation=None,
                                premiere_ligne=2):
    """mapping : {champ_cible: colonne_source}, champ_cible parmi CHAMPS_PERSONNEL_COMMUNAL.
    Crée ou rattache un compte complet par ligne (User + ContactInstitution +
    AffectationRoleOperationnel REFERENT + accès démo, voir
    institution_attachment.grant_institution_and_demo_access) — email et nom obligatoires, les
    lignes sans l'un des deux sont ignorées et reportées en erreur plutôt que d'échouer tout
    l'import. Un email déjà existant dans le système est simplement rattaché à `institution`
    (jamais recréé), pour que ré-importer le même fichier après correction soit sans risque.

    `cle_invitation` : nom d'une clé booléenne portée par chaque ligne, qui décide de l'envoi du
    mail d'invitation (None = on invite toujours, comportement d'un import de fichier).
    `premiere_ligne` : numéro de la première ligne de données dans les messages d'erreur (2 pour
    un fichier à en-têtes, 1 pour une saisie à la main)."""
    from .audit import audit_log
    from .crypto_fields import blind_index
    from .institution_attachment import grant_institution_and_demo_access
    from .models import AffectationRoleOperationnel, ContactInstitution, RoleOperationnel, User, UserRole
    from .views import send_institution_account_email

    from .institution_attachment import est_type_associatif
    # Les membres d'une association restent des comptes simples, sans rôle de référent
    # (règle du 11/11/2026, voir importer_benevoles_association) : la page Membres passe par
    # cet import (16/12/2026).
    associatif = est_type_associatif(getattr(getattr(institution, "type", None), "code", None))
    role_referent = None if associatif else RoleOperationnel.objects.filter(code="REFERENT").first()

    crees, rattaches, erreurs = [], [], []
    for numero, ligne in enumerate(lignes, start=premiere_ligne):
        email = _valeur(ligne, mapping, "email").lower()
        nom = _valeur(ligne, mapping, "nom")
        prenom = _valeur(ligne, mapping, "prenom")
        telephone = _valeur(ligne, mapping, "telephone")
        fonction = _valeur(ligne, mapping, "fonction")

        if not email or not nom:
            erreurs.append({"ligne": numero, "message": "Email et nom sont obligatoires."})
            continue

        inviter = True if cle_invitation is None else bool(ligne.get(cle_invitation, True))

        # email chiffré (voir core/crypto_fields.py) -- recherche exacte par index aveugle.
        user = User.objects.filter(email_bidx=blind_index(email)).first()
        if user is None:
            user = User.objects.create_user(
                username=email, email=email, password=None,
                first_name=prenom, last_name=nom, phone_number=telephone or None,
                type=UserRole.SIMPLE_USER if associatif else UserRole.LOCAL_AUTHORITY,
                enabled=False, is_active=False,   # activé par le lien reçu
            )
            crees.append(email)
            if inviter:
                try:
                    send_institution_account_email(request, user)
                except Exception:
                    pass
        else:
            rattaches.append(email)
            if user.type == UserRole.SIMPLE_USER and not associatif:
                # Compte déjà existant, inscrit en simple utilisateur (ex: élu avec son adresse
                # personnelle, une mairie ne pouvant pas toujours payer des boîtes pro -- demande
                # utilisateur du 08/10) : promu AUT_LOCALE comme pour une création, sinon le
                # rattachement ci-dessous reste sans effet (les permissions institutionnelles se
                # basent sur user.type, pas sur ContactInstitution). Jamais de rétrogradation
                # d'un compte déjà ADMIN/SECOURS/AUT_LOCALE/REGULATEUR.
                user.type = UserRole.LOCAL_AUTHORITY
                user.save(update_fields=['type'])

        ContactInstitution.objects.get_or_create(
            institution=institution, utilisateur=user,
            defaults={"fonction": fonction or "Membre", "actif": True},
        )
        grant_institution_and_demo_access(user, institution, request)
        if role_referent:
            AffectationRoleOperationnel.objects.get_or_create(
                utilisateur=user, institution=institution, competence=None, role=role_referent,
                defaults={"actif": True},
            )

    audit_log(
        request=request,
        action_code="IMPORT_LISTE",
        objet_type="Institution",
        objet_id=institution.id,
        commentaire=(
            f"Import personnel/élus pour {institution.nom} : "
            f"{len(crees)} compte(s) créé(s), {len(rattaches)} rattaché(s), {len(erreurs)} erreur(s)"
        ),
    )
    return {"crees": len(crees), "rattaches": len(rattaches), "erreurs": erreurs}


def importer_personnel_communal_saisie(request, institution, personnes):
    """Saisie à la main, ligne par ligne, du personnel communal — même traitement exactement
    qu'un import de fichier (importer_personnel_communal : compte complet, rattachement à
    l'institution, rôle REFERENT, accès démo), pour quelques personnes seulement : refaire un
    CSV pour deux agents n'a aucun sens (demande Nicolas Larvor du 2026-10-26).

    `personnes` : liste de dicts {prenom, nom, email, telephone, fonction, inviter}. `inviter`
    (vrai par défaut) décide du seul envoi du mail d'invitation : la personne est de toute façon
    rattachée à la collectivité, c'est le propre de cette page — on peut simplement l'enregistrer
    d'abord et lui écrire plus tard (bouton « Renvoyer l'activation » de la page Utilisateurs).
    Seuls les champs de CHAMPS_PERSONNEL_COMMUNAL sont lus, comme pour un fichier : aucune autre
    clé envoyée par le client n'est jamais regardée (même garde-fou « aucune donnée de santé »)."""
    lignes = []
    for personne in personnes:
        ligne = {champ: personne.get(champ) or "" for champ in CHAMPS_PERSONNEL_COMMUNAL}
        ligne["inviter"] = personne.get("inviter", True) is not False
        lignes.append(ligne)
    # mapping identité : les clés des lignes construites ci-dessus SONT les champs cibles.
    mapping = {champ: champ for champ in CHAMPS_PERSONNEL_COMMUNAL}
    return importer_personnel_communal(
        request, institution, lignes, mapping, cle_invitation="inviter", premiere_ligne=1,
    )


def exemple_csv_personnel_communal() -> str:
    """Fichier exemple téléchargeable à côté du formulaire d'import — mêmes en-têtes que
    LABELS_PERSONNEL_COMMUNAL, avec deux lignes d'exemple réalistes."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(list(LABELS_PERSONNEL_COMMUNAL.values()))
    writer.writerow(["Jeanne", "Martin", "jeanne.martin@mairie-exemple.fr", "0600000000", "Maire"])
    writer.writerow(["Paul", "Durand", "paul.durand@mairie-exemple.fr", "0600000001", "Secrétaire de mairie"])
    return buffer.getvalue()


CHAMPS_INSTITUTIONS = ["nom", "type", "description", "telephone", "email", "adresse", "commune_code"]

LABELS_INSTITUTIONS = {
    "nom": "Nom de l'institution",
    "type": "Type (libellé exact déjà existant, ex: Mairie)",
    "description": "Description",
    "telephone": "Téléphone",
    "email": "Email",
    "adresse": "Adresse",
    "commune_code": "Code INSEE de la commune (obligatoire pour une mairie)",
}


def importer_institutions(request, lignes, mapping):
    """mapping : {champ_cible: colonne_source}, champ_cible parmi CHAMPS_INSTITUTIONS. nom et
    type sont obligatoires ; type doit correspondre exactement (insensible à la casse) au
    libellé d'un InstitutionType déjà existant — jamais créé à la volée depuis un import,
    contrairement à Competence/InformationType : un type d'institution structure les
    permissions/le niveau de secteur (voir SECTEUR_NIVEAU_PAR_TYPE_INSTITUTION), pas un simple
    mot-clé. Une institution du même nom déjà existante (contrainte unique) est ignorée et
    reportée en erreur plutôt que dupliquée ou écrasée silencieusement. La commune se
    donne par son code INSEE, jamais par son nom (trop fragile à résoudre en masse) ; elle est
    obligatoire pour une mairie, qui n'a aucun périmètre sans elle (31/12/2026)."""
    from .audit import audit_log
    from .models import Institution, InstitutionType
    from .notifications_admin import notifications_institution_suspendues, notifier_administrateurs
    from .permissions import get_active_environment

    environment = get_active_environment(request)
    types_par_libelle = {t.libelle.strip().lower(): t for t in InstitutionType.objects.all()}

    # Alerte "nouvelle institution" (voir core/notifications_admin.py) suspendue pendant la
    # boucle : un seul récapitulatif après, plutôt qu'un email par ligne importée.
    with notifications_institution_suspendues():
        crees, erreurs = _importer_lignes_institutions(lignes, mapping, types_par_libelle, environment)

    if crees:
        notifier_administrateurs(
            f"{len(crees)} institution(s) importée(s)",
            "Import CSV d'institutions :\n\n" + "\n".join(f"- {nom}" for nom in crees),
            request=request,
        )

    audit_log(
        request=request,
        action_code="IMPORT_LISTE",
        objet_type="Institution",
        objet_id=None,
        commentaire=f"Import d'institutions : {len(crees)} créée(s), {len(erreurs)} erreur(s)",
    )
    return {"crees": len(crees), "erreurs": erreurs}


def _importer_lignes_institutions(lignes, mapping, types_par_libelle, environment):
    from .commune_obligatoire import COMMUNE_INCONNUE, commune_inconnue, refus
    from .models import Commune, Institution

    crees, erreurs = [], []
    for numero, ligne in enumerate(lignes, start=2):  # ligne 1 = en-têtes, données à partir de 2
        nom = _valeur(ligne, mapping, "nom")
        type_libelle = _valeur(ligne, mapping, "type")

        if not nom or not type_libelle:
            erreurs.append({"ligne": numero, "message": "Nom et type sont obligatoires."})
            continue

        itype = types_par_libelle.get(type_libelle.strip().lower())
        if itype is None:
            erreurs.append({"ligne": numero, "message": f"Type d'institution inconnu : « {type_libelle} »."})
            continue

        if Institution.objects.filter(nom__iexact=nom).exists():
            erreurs.append({"ligne": numero, "message": f"Une institution « {nom} » existe déjà."})
            continue

        # Un tableur retire le zéro de tête : « 1004 » est « 01004 ».
        code = (_valeur(ligne, mapping, "commune_code") or "").strip().upper()
        code = code.zfill(5) if code else ""
        commune = Commune.objects.filter(code=code).first() if code else None
        motif = refus(itype, code) or (COMMUNE_INCONNUE if code and commune_inconnue(code) else None)
        if motif:
            erreurs.append({"ligne": numero, "message": motif})
            continue

        Institution.objects.create(
            nom=nom, type=itype,
            commune_code=code or None, commune_nom=commune.nom if commune else None,
            description=_valeur(ligne, mapping, "description") or None,
            telephone=_valeur(ligne, mapping, "telephone") or None,
            email=_valeur(ligne, mapping, "email") or None,
            adresse=_valeur(ligne, mapping, "adresse") or None,
            environment=environment,
        )
        crees.append(nom)
    return crees, erreurs


def exemple_csv_institutions() -> str:
    """Fichier exemple téléchargeable à côté du formulaire d'import d'institutions."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(list(LABELS_INSTITUTIONS.values()))
    writer.writerow(["Mairie d'Exemple-sur-Loire", "Mairie", "", "0100000000", "mairie@exemple.fr", "1 place de la Mairie", "42218"])
    writer.writerow(["Croix-Rouge locale", "Association", "Antenne locale", "0100000001", "contact@croix-rouge-exemple.fr", "", ""])
    return buffer.getvalue()


CHAMPS_HABITATIONS = ["adresse", "latitude", "longitude", "parcelle_cadastrale", "commune_code", "commune_nom"]

LABELS_HABITATIONS = {
    "adresse": "Adresse postale",
    "latitude": "Latitude (optionnel, géocodée via la BAN si absente)",
    "longitude": "Longitude (optionnel, géocodée via la BAN si absente)",
    "parcelle_cadastrale": "Parcelle cadastrale (optionnel, complétée via le cadastre IGN si absente)",
    "commune_code": "Code commune INSEE (optionnel)",
    "commune_nom": "Commune (optionnel)",
}


def _geocoder_adresse(adresse: str):
    """Géocodage ponctuel d'une adresse texte via la BAN -- utilisé uniquement quand le CSV
    fourni n'a pas déjà latitude/longitude (cas normal : le partenaire fournit un export déjà
    géolocalisé). Best-effort : ne lève jamais, renvoie (None, None, None, None) en échec."""
    import json
    import urllib.parse
    import urllib.request

    try:
        # Par la Géoplateforme, comme tout le géocodage (core/adresses.py).
        from .adresses import premiere_adresse, url_recherche
        with urllib.request.urlopen(url_recherche(adresse), timeout=5) as response:
            trouvee = premiere_adresse(json.loads(response.read().decode("utf-8")))
        if not trouvee:
            return None, None, None, None
        return trouvee["latitude"], trouvee["longitude"], trouvee["citycode"], trouvee["commune"]
    except Exception:
        return None, None, None, None


def _parcelle_cadastrale_via_point(lat, lon):
    """Identifiant de parcelle (ex: 33333000BK0034) via IGN APICarto cadastre, par point GPS --
    best-effort, ne lève jamais."""
    import json
    import urllib.request

    try:
        payload = json.dumps({"geom": {"type": "Point", "coordinates": [lon, lat]}}).encode("utf-8")
        req = urllib.request.Request(
            "https://apicarto.ign.fr/api/cadastre/parcelle",
            data=payload, headers={"Content-Type": "application/json"}, method="GET",
        )
        with urllib.request.urlopen(req, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))
        feature = (data.get("features") or [None])[0]
        if not feature:
            return None
        return feature["properties"].get("idu")
    except Exception:
        return None


#: Adresses qu'un import d'habitations localise lui-même (voir importer_habitations).
GEOCODAGES_PAR_IMPORT = 200


def importer_habitations(request, lignes, mapping, crise=None, zone=None):
    """mapping : {champ_cible: colonne_source}, champ_cible parmi CHAMPS_HABITATIONS. adresse
    obligatoire ; latitude/longitude/parcelle_cadastrale géocodés au besoin (voir
    _geocoder_adresse/_parcelle_cadastrale_via_point) quand absents du fichier -- coûteux
    (appel externe par ligne manquante), mais un import se fait une fois pour quelques centaines
    de lignes au plus, pas à chaque lecture."""
    from django.contrib.gis.geos import Point

    from .audit import audit_log
    from .habitations import institution_accede_commune
    from .models import Habitation
    from .permissions import get_active_environment

    environment = get_active_environment(request)
    crees, erreurs = [], []
    a_geocoder = 0
    acces, connues = {}, {}

    def deja_la(commune, adresse):
        """Même adresse, même commune, même crise : la ligne a déjà été importée (fichier
        renvoyé après une erreur, double clic). L'adresse est chiffrée : comparée ici, pas en SQL."""
        if commune not in connues:
            connues[commune] = {" ".join((h.adresse or "").lower().split()) for h in Habitation.objects.filter(
                commune_code=commune, crise=crise, environment=environment).only("adresse")}
        cle = " ".join(adresse.lower().split())
        if cle in connues[commune]:
            return True
        connues[commune].add(cle)
        return False

    for numero, ligne in enumerate(lignes, start=2):
        adresse = _valeur(ligne, mapping, "adresse")
        if not adresse:
            erreurs.append({"ligne": numero, "message": "L'adresse est obligatoire."})
            continue

        lat_brut = _valeur(ligne, mapping, "latitude")
        lon_brut = _valeur(ligne, mapping, "longitude")
        commune_code = _valeur(ligne, mapping, "commune_code") or None
        commune_nom = _valeur(ligne, mapping, "commune_nom") or None
        parcelle = _valeur(ligne, mapping, "parcelle_cadastrale") or None

        try:
            lat = float(lat_brut) if lat_brut else None
            lon = float(lon_brut) if lon_brut else None
        except ValueError:
            lat, lon = None, None

        if lat is None or lon is None or not commune_code:
            # Chaque géocodage est un appel extérieur de plusieurs secondes, fait dans la
            # requête : au-delà du plafond, la ligne est rendue en erreur plutôt que de laisser
            # tout l'import mourir au délai du serveur.
            if a_geocoder >= GEOCODAGES_PAR_IMPORT:
                erreurs.append({"ligne": numero, "message": (
                    f"Adresse à localiser : pas plus de {GEOCODAGES_PAR_IMPORT} par import. "
                    "Réimportez cette ligne à part, ou donnez latitude, longitude et code de commune.")})
                continue
            a_geocoder += 1
            g_lat, g_lon, geocode_commune_code, geocode_commune_nom = _geocoder_adresse(adresse)
            if lat is None or lon is None:
                lat, lon = g_lat, g_lon
            commune_code = commune_code or geocode_commune_code
            commune_nom = commune_nom or geocode_commune_nom

        if lat is None or lon is None:
            erreurs.append({"ligne": numero, "message": "Coordonnées introuvables (ni fournies, ni géocodées)."})
            continue
        # Ligne par ligne (22/12/2026) : il suffisait d'avoir UNE commune pour créer des
        # habitations dans toutes les autres.
        if not commune_code:
            erreurs.append({"ligne": numero, "message": "Commune introuvable : donnez son code INSEE."})
            continue
        if commune_code not in acces:
            acces[commune_code] = bool(institution_accede_commune(request, commune_code, crise=crise))
        if not acces[commune_code]:
            erreurs.append({"ligne": numero, "message": f"La commune {commune_code} ne relève pas de vous."})
            continue
        if deja_la(commune_code, adresse):
            erreurs.append({"ligne": numero, "message": "Déjà au référencement (même adresse, même commune)."})
            continue

        if not parcelle:
            parcelle = _parcelle_cadastrale_via_point(lat, lon)

        habitation = Habitation.objects.create(
            adresse=adresse,
            location=Point(lon, lat, srid=4326),
            commune_code=commune_code,
            commune_nom=commune_nom,
            parcelle_cadastrale=parcelle,
            crise=crise,
            zone=zone,
            environment=environment,
        )
        crees.append(habitation.adresse)

    audit_log(
        request=request,
        action_code="IMPORT_LISTE",
        objet_type="Habitation",
        objet_id=None,
        commentaire=f"Import référencement des dégâts : {len(crees)} habitation(s) créée(s), {len(erreurs)} erreur(s)",
    )
    return {"crees": len(crees), "erreurs": erreurs}


def exemple_csv_habitations() -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(list(LABELS_HABITATIONS.values()))
    writer.writerow(["12 rue des Halliers, 33680 Le Porge", "44.874028", "-1.103645", "", "33333", "Le Porge"])
    writer.writerow(["4 lotissement Plein Soleil, 33680 Le Porge", "", "", "", "", ""])
    return buffer.getvalue()


CHAMPS_CORRESPONDANTS_PCS = ["prenom", "nom", "email", "telephone", "role", "responsabilite"]

LABELS_CORRESPONDANTS_PCS = {
    "prenom": "Prénom",
    "nom": "Nom",
    "email": "Email",
    "telephone": "Téléphone",
    "role": "Rôle PCS (libellé exact déjà existant, ex: Correspondant logistique — voir l'onglet « Rôles opérationnels »)",
    "responsabilite": "Titulaire ou Suppléant",
}


def importer_correspondants_pcs(request, institution, lignes, mapping):
    """mapping : {champ_cible: colonne_source}, champ_cible parmi CHAMPS_CORRESPONDANTS_PCS --
    même logique que importer_personnel_communal (get-or-create User par email,
    ContactInstitution) mais résout `role` contre les RoleOperationnel déjà existants (comme
    importer_institutions résout `type` contre InstitutionType -- jamais créé à la volée, un
    rôle PCS se crée depuis l'onglet « Rôles opérationnels », pas en masse par erreur de frappe)
    et crée l'AffectationRoleOperationnel correspondante, avec `responsabilite` (ex: "Titulaire"/
    "Suppléant") -- champ déjà existant sur ce modèle, jamais utilisé jusqu'ici."""
    from .audit import audit_log
    from .crypto_fields import blind_index
    from .institution_attachment import grant_institution_and_demo_access
    from .models import AffectationRoleOperationnel, ContactInstitution, RoleOperationnel, User, UserRole
    from .views import send_institution_account_email

    roles_par_libelle = {r.libelle.strip().lower(): r for r in RoleOperationnel.objects.all()}

    crees, rattaches, erreurs = [], [], []
    for numero, ligne in enumerate(lignes, start=2):
        email = _valeur(ligne, mapping, "email").lower()
        nom = _valeur(ligne, mapping, "nom")
        prenom = _valeur(ligne, mapping, "prenom")
        telephone = _valeur(ligne, mapping, "telephone")
        role_libelle = _valeur(ligne, mapping, "role")
        responsabilite = _valeur(ligne, mapping, "responsabilite")

        if not email or not nom:
            erreurs.append({"ligne": numero, "message": "Email et nom sont obligatoires."})
            continue

        role = roles_par_libelle.get(role_libelle.strip().lower()) if role_libelle else None
        if role_libelle and role is None:
            erreurs.append({"ligne": numero, "message": f"Rôle PCS inconnu : « {role_libelle} » (à créer d'abord dans « Rôles opérationnels »)."})
            continue

        user = User.objects.filter(email_bidx=blind_index(email)).first()
        if user is None:
            user = User.objects.create_user(
                username=email, email=email, password=None,
                first_name=prenom, last_name=nom, phone_number=telephone or None,
                type=UserRole.LOCAL_AUTHORITY, enabled=False, is_active=False,   # activé par le lien reçu
            )
            crees.append(email)
            try:
                send_institution_account_email(request, user)
            except Exception:
                pass
        else:
            rattaches.append(email)
            if user.type == UserRole.SIMPLE_USER:
                user.type = UserRole.LOCAL_AUTHORITY
                user.save(update_fields=['type'])

        ContactInstitution.objects.get_or_create(
            institution=institution, utilisateur=user,
            defaults={"fonction": role.libelle if role else "Correspondant PCS", "actif": True},
        )
        grant_institution_and_demo_access(user, institution, request)
        if role:
            AffectationRoleOperationnel.objects.get_or_create(
                utilisateur=user, institution=institution, competence=None, role=role,
                defaults={"actif": True, "responsabilite": responsabilite or ""},
            )

    audit_log(
        request=request,
        action_code="IMPORT_LISTE",
        objet_type="Institution",
        objet_id=institution.id,
        commentaire=(
            f"Import correspondants PCS pour {institution.nom} : "
            f"{len(crees)} compte(s) créé(s), {len(rattaches)} rattaché(s), {len(erreurs)} erreur(s)"
        ),
    )
    return {"crees": len(crees), "rattaches": len(rattaches), "erreurs": erreurs}


def exemple_csv_correspondants_pcs() -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(list(LABELS_CORRESPONDANTS_PCS.values()))
    writer.writerow(["Jeanne", "Martin", "jeanne.martin@mairie-exemple.fr", "0600000000", "Correspondant logistique", "Titulaire"])
    writer.writerow(["Paul", "Durand", "paul.durand@mairie-exemple.fr", "0600000001", "Correspondant logistique", "Suppléant"])
    return buffer.getvalue()


CHAMPS_INTERLOCUTEURS_PCS = ["nom", "organisme", "categorie", "email", "telephone", "mode_alerte"]

LABELS_INTERLOCUTEURS_PCS = {
    "nom": "Nom du contact",
    "organisme": "Organisme (ex: Préfecture de la Gironde)",
    "categorie": "Catégorie (ex: Préfecture, Gendarmerie / Police, SDIS, ARS, Élu ou personnel communal...)",
    "email": "Email",
    "telephone": "Téléphone",
    "mode_alerte": "Mode d'alerte (Email, Téléphone (manuel uniquement), Aucun envoi automatique)",
}


def importer_interlocuteurs_pcs(request, institution, lignes, mapping):
    """mapping : {champ_cible: colonne_source}, champ_cible parmi CHAMPS_INTERLOCUTEURS_PCS --
    crée/rattache un InterlocuteurAlertePCS (même esprit que
    InterlocuteurAlertePCSViewSet.perform_create : departement_code depuis l'institution,
    rattachement M2M direct -- jamais de doublon si le même nom+organisme existe déjà pour une
    autre commune, on le rattache au lieu d'en recréer un). `categorie`/`mode_alerte` résolus
    par libellé français (insensible à la casse), jamais par code technique -- une mairie ne
    connaît pas les codes internes."""
    from .audit import audit_log
    from .models import CategorieInterlocuteurPCS, InterlocuteurAlertePCS, ModeAlertePCS

    categories_par_libelle = {c.label.strip().lower(): c.value for c in CategorieInterlocuteurPCS}
    modes_par_libelle = {m.label.strip().lower(): m.value for m in ModeAlertePCS}

    crees, rattaches, erreurs = [], [], []
    for numero, ligne in enumerate(lignes, start=2):
        nom = _valeur(ligne, mapping, "nom")
        organisme = _valeur(ligne, mapping, "organisme")
        categorie_libelle = _valeur(ligne, mapping, "categorie")
        email = _valeur(ligne, mapping, "email")
        telephone = _valeur(ligne, mapping, "telephone")
        mode_libelle = _valeur(ligne, mapping, "mode_alerte")

        if not nom:
            erreurs.append({"ligne": numero, "message": "Le nom du contact est obligatoire."})
            continue

        categorie = categories_par_libelle.get(categorie_libelle.strip().lower(), CategorieInterlocuteurPCS.AUTRE) if categorie_libelle else CategorieInterlocuteurPCS.AUTRE
        mode_alerte = modes_par_libelle.get(mode_libelle.strip().lower(), ModeAlertePCS.EMAIL) if mode_libelle else ModeAlertePCS.EMAIL

        existant = None
        if organisme:
            # Le nom est chiffré : comparé en Python (le filtre SQL ne trouvait jamais rien).
            existant = next((i for i in InterlocuteurAlertePCS.objects.filter(organisme__iexact=organisme)
                             if (i.nom or "").strip().lower() == nom.strip().lower()), None)
        if existant:
            existant.institutions.add(institution)
            rattaches.append(nom)
            continue

        interlocuteur = InterlocuteurAlertePCS.objects.create(
            nom=nom, organisme=organisme, categorie=categorie,
            email=email or None, telephone=telephone or None, mode_alerte=mode_alerte,
            departement_code=institution.departement_code,
            environment=institution.environment,
        )
        interlocuteur.institutions.add(institution)
        crees.append(nom)

    audit_log(
        request=request,
        action_code="IMPORT_LISTE",
        objet_type="Institution",
        objet_id=institution.id,
        commentaire=(
            f"Import annuaire PCS pour {institution.nom} : "
            f"{len(crees)} créé(s), {len(rattaches)} rattaché(s), {len(erreurs)} erreur(s)"
        ),
    )
    return {"crees": len(crees), "rattaches": len(rattaches), "erreurs": erreurs}


def exemple_csv_interlocuteurs_pcs() -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(list(LABELS_INTERLOCUTEURS_PCS.values()))
    writer.writerow(["SIDPC", "Préfecture de la Gironde", "Préfecture", "sidpc@gironde.gouv.fr", "0500000000", "Email"])
    writer.writerow(["Standard", "SDIS 33", "SDIS (secours)", "", "0500000001", "Téléphone (manuel uniquement)"])
    return buffer.getvalue()


CHAMPS_MATERIEL_POINT = ["nom_item", "niveau_stock", "quantite", "unite", "commentaire"]

LABELS_MATERIEL_POINT = {
    "nom_item": "Nom du matériel (ex: Tatamis, Lits de camp, Couvertures...)",
    "niveau_stock": "Niveau de stock (Nul, Faible, OK, En trop)",
    "quantite": "Quantité",
    "unite": "Unité (ex: unité, kg, L...)",
    "commentaire": "Précision (ex: utilisable comme lit d'urgence)",
}

_NIVEAUX_STOCK_PAR_LIBELLE = {"nul": "NUL", "faible": "FAIBLE", "ok": "OK", "en trop": "EN_TROP"}


def importer_materiel_point(request, point, lignes, mapping):
    """mapping : {champ_cible: colonne_source}, champ_cible parmi CHAMPS_MATERIEL_POINT -- cible
    TOUJOURS un seul point (passé en paramètre, jamais une colonne du fichier) : importer le
    matériel d'une salle omnisports déclarée comme centre d'accueil potentiel, par exemple.
    Résout/crée l'item catalogue par nom (même dédoublonnage casse-insensible que
    TagLikeViewSetMixin.create, voir views.py) puis crée/MAJ la ligne MaterielPoint."""
    from .audit import audit_log
    from .models import MaterielCatalogue, MaterielPoint, NiveauStock
    from .permissions import get_active_environment

    environment = get_active_environment(request)
    crees, maj, erreurs = [], [], []
    for numero, ligne in enumerate(lignes, start=2):
        nom_item = _valeur(ligne, mapping, "nom_item")
        if not nom_item:
            erreurs.append({"ligne": numero, "message": "Le nom du matériel est obligatoire."})
            continue

        niveau_libelle = _valeur(ligne, mapping, "niveau_stock")
        niveau = _NIVEAUX_STOCK_PAR_LIBELLE.get(niveau_libelle.strip().lower(), NiveauStock.NUL) if niveau_libelle else NiveauStock.NUL
        quantite_brut = _valeur(ligne, mapping, "quantite")
        try:
            quantite = int(float(quantite_brut)) if quantite_brut else 1
        except ValueError:
            quantite = 1
        unite = _valeur(ligne, mapping, "unite") or "unité"
        commentaire = _valeur(ligne, mapping, "commentaire") or None

        item = MaterielCatalogue.objects.filter(nom__iexact=nom_item).first()
        if item is None:
            from .permissions import est_administrateur_reel
            item = MaterielCatalogue.objects.create(
                nom=nom_item, a_valider=not est_administrateur_reel(request), crise_origine=point.crise,
                institution_origine=getattr(request.user, "institution", None))

        materiel_point, created = MaterielPoint.objects.update_or_create(
            point=point, item=item,
            defaults={
                "niveau_stock": niveau, "quantite": quantite, "unite": unite,
                "commentaire": commentaire, "environment": environment,
            },
        )
        (crees if created else maj).append(nom_item)

    audit_log(
        request=request,
        action_code="IMPORT_LISTE",
        objet_type="PointOperationnel",
        objet_id=point.id,
        commentaire=f"Import matériel pour {point.nom} : {len(crees)} créé(s), {len(maj)} mis à jour, {len(erreurs)} erreur(s)",
    )
    return {"crees": len(crees), "rattaches": len(maj), "erreurs": erreurs}


def exemple_csv_materiel_point() -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(list(LABELS_MATERIEL_POINT.values()))
    writer.writerow(["Tatamis", "OK", "40", "unité", "utilisables comme lits d'urgence"])
    writer.writerow(["Couvertures", "Faible", "15", "unité", ""])
    return buffer.getvalue()


def importer_benevoles_association(request, institution, lignes, mapping,
                                   premiere_ligne=2, inviter=True, geolocaliser=True):
    """Importe des bénévoles d'une association et les place dans leur équipe départementale.

    **Distinct d'`importer_personnel_communal`, et pas un paramètre de plus.** Les deux créent
    des comptes, mais pour des gens qui n'ont rien à voir :

    | | personnel communal | bénévole d'association |
    |---|---|---|
    | type de compte | `AUT_LOCALE` (acteur institutionnel) | **`UTIL_SIMPLE`** |
    | rôle opérationnel | `REFERENT` | **aucun** |
    | accès zone DEMO | oui | **non** |
    | équipe | celle de l'institution | **celle de son département** |

    Le choix du type est l'arbitrage central (11/11/2026) : un bénévole n'est pas un agent.
    `AUT_LOCALE` passe `IsInstitutionalActor` et ouvre une grande partie de la plateforme ; le
    donner à deux mille adhérents pour exprimer « il est membre de l'association » confond ce
    qu'on peut faire sur la PLATEFORME avec ce qu'on est dans l'ASSOCIATION. L'appartenance vit
    dans `ContactInstitution`, le territoire dans l'équipe, le niveau dans
    `Team.membres_encadrement` — et le type de compte ne dit que les droits plateforme.

    Un bénévole promu encadrement devient `SECOURS` à ce moment-là, et à ce moment-là seulement
    (voir `TeamViewSet.definir_encadrement`).

    **Une ligne dont le département n'est pas déterminable est importée quand même**, mais sans
    équipe, et signalée. Le compte existe et la personne reçoit son activation ; c'est son
    rattachement territorial qui attend une correction. Refuser la ligne entière punirait le
    bénévole d'une imprécision de fichier.
    """
    from .audit import audit_log
    from .crypto_fields import blind_index
    from .fiches_benevoles import (
        departement_de_la_fiche, geolocaliser_fiche, ressource_du_benevole,
    )
    import re

    from .institution_attachment import _affecter_role, nom_comparable
    from .models import (
        Competence, ContactInstitution, EchelonEquipe, Environment, FicheBenevole, Team, User,
        UserRole,
    )
    from .permissions import get_active_environment
    from .views import send_benevole_account_email

    environnement = (get_active_environment(request) if request is not None
                     else Environment.PROD)

    # Équipes départementales de CETTE institution, indexées par territoire : une requête pour
    # tout l'import plutôt qu'une par ligne.
    equipes = {
        t.territoire_code: t
        for t in Team.objects.filter(institution=institution,
                                     echelon=EchelonEquipe.DEPARTEMENTAL)
    }

    crees, rattaches, erreurs, sans_equipe = [], [], [], []
    for numero, ligne in enumerate(lignes, start=premiere_ligne):
        email = _valeur(ligne, mapping, "email").lower()
        nom = _valeur(ligne, mapping, "nom")
        prenom = _valeur(ligne, mapping, "prenom")
        telephone = _valeur(ligne, mapping, "telephone")
        code_postal = _valeur(ligne, mapping, "code_postal")
        metier = _valeur(ligne, mapping, "metier")

        if not email or not nom:
            erreurs.append({"ligne": numero, "message": "Email et nom sont obligatoires."})
            continue

        user = User.objects.filter(email_bidx=blind_index(email)).first()
        if user is None:
            user = User.objects.create_user(
                username=email, email=email, password=None,
                first_name=prenom, last_name=nom,
                phone_number=telephone or None,
                postal_code=code_postal or None,
                # UTIL_SIMPLE : voir la docstring. C'est la décision qui distingue cet import.
                type=UserRole.SIMPLE_USER,
                enabled=False, is_active=False,   # activé par le lien reçu
            )
            crees.append(email)
            if inviter:
                try:
                    # Envoi dédié aux bénévoles : le texte des comptes institutionnels ne
                    # correspond pas à leur situation, et surtout son lien n'emmène pas sur la
                    # fiche à compléter (voir send_benevole_account_email).
                    send_benevole_account_email(request, user, institution)
                except Exception:
                    # Tracé, pas avalé : avant le 11/11/2026 l'import de personnel enveloppait
                    # cet envoi dans un `except: pass` muet, et un échec laissait croire que
                    # tout était parti.
                    erreurs.append({
                        "ligne": numero,
                        "message": f"Compte créé, mais l'email d'activation n'est pas parti "
                                   f"pour {email}. À renvoyer depuis la fiche du compte.",
                    })
        else:
            rattaches.append(email)
            # JAMAIS de rétrogradation : un compte déjà institutionnel (agent de mairie
            # également bénévole) garde son type.

        # `fonction` porte le métier déclaré quand il y en a un : c'est l'information la plus
        # utile à côté du nom dans la liste des membres, et l'alternative serait de la perdre.
        ContactInstitution.objects.get_or_create(
            institution=institution, utilisateur=user,
            defaults={"fonction": metier or "Bénévole", "actif": True},
        )

        # INTERVENANT, exactement comme le fait le circuit de recrutement à l'acceptation
        # (recrutement_association.accepter) : c'est le même événement — quelqu'un devient
        # membre de l'association — et il n'y a aucune raison que la voie « import » produise
        # un membre d'une autre nature que la voie « candidature ».
        #
        # Et c'est surtout le CROCHET dont le moteur de disponibilité a besoin :
        # `DisponibiliteOperationnelle` pend à une AffectationRoleOperationnel. Sans elle, un
        # bénévole importé ne pouvait RIEN déclarer et sa ligne restait un silence permanent
        # dans la grille de mobilisation — un effectif invisible, c'est-à-dire inutilisable.
        _affecter_role(user, institution, "INTERVENANT")

        # FICHE : tout ce que le fichier d'adhésion porte et que `User` ne sait pas tenir.
        # Rattachée à l'utilisateur et non au rattachement associatif (voir FicheBenevole) :
        # une adresse appartient à la personne, pas à l'association.
        fiche, _ = FicheBenevole.objects.get_or_create(
            utilisateur=user, defaults={"environment": environnement},
        )
        fiche.adresse = _valeur(ligne, mapping, "adresse") or fiche.adresse
        fiche.code_postal = code_postal or fiche.code_postal
        fiche.ville = _valeur(ligne, mapping, "ville") or fiche.ville
        fiche.metier = metier or fiche.metier
        fiche.situation = _situation(_valeur(ligne, mapping, "situation")) or fiche.situation
        # La colonne du fichier s'appelle « Disponibilité » chez le partenaire, mais ce
        # qu'elle porte est un VOLUME ANNUEL (« environ 10 jours par an ») : il va dans
        # `frequence_engagement`, jamais dans le moteur de disponibilité, qui ne connaît que
        # des périodes datées (voir FrequenceEngagement).
        fiche.frequence_engagement = (
            _frequence_engagement(_valeur(ligne, mapping, "disponibilite"))
            or fiche.frequence_engagement)
        fiche.date_naissance = _date(_valeur(ligne, mapping, "date_naissance")) or fiche.date_naissance
        fiche.date_adhesion = _date(_valeur(ligne, mapping, "date_adhesion")) or fiche.date_adhesion
        fiche.message = _valeur(ligne, mapping, "message") or fiche.message
        fiche.diplome_premier_secours = (
            _booleen(_valeur(ligne, mapping, "diplome_premier_secours"))
            or fiche.diplome_premier_secours
        )

        # Le GÉOCODAGE donne le département, pas le code postal : `commune_code` tranche
        # exactement là où un préfixe postal se trompe (Corse 2A/2B, outre-mer, zéro initial
        # mangé par un tableur). Best-effort : un échec laisse la fiche exploitable.
        if geolocaliser:
            geocode, motif_geo = geolocaliser_fiche(fiche)
            if not geocode and motif_geo:
                erreurs.append({"ligne": numero,
                                "message": f"Adresse non géolocalisée : {motif_geo}"})
        fiche.save()

        # Compétences : rapprochées du catalogue par leur nom (sans accents ni casse). Une
        # compétence inconnue n'est JAMAIS créée en douce — le catalogue est partagé par toute
        # la plateforme — mais signalée, pour que le bureau la corrige ou l'ajoute.
        noms = [n.strip() for n in re.split(r"[;,]", _valeur(ligne, mapping, "competences") or "") if n.strip()]
        if noms:
            catalogue = {nom_comparable(c.nom): c for c in Competence.objects.filter(active=True)}
            trouvees = [catalogue[nom_comparable(n)] for n in noms if nom_comparable(n) in catalogue]
            inconnues = [n for n in noms if nom_comparable(n) not in catalogue]
            if trouvees:
                fiche.competences.add(*trouvees)
            if inconnues:
                erreurs.append({"ligne": numero, "message": "Compétence(s) absente(s) du catalogue, "
                                                            "non reprise(s) : " + ", ".join(inconnues)})

        # La RESSOURCE : une offre « Bénévolat » INTERNE à l'association. C'est elle qui porte
        # les créneaux de disponibilité (DisponibiliteOffre), donc c'est elle qui fait entrer
        # le bénévole dans la constitution d'équipe. Interne, parce que `Offer` alimente la
        # carte publique (voir VisibiliteOffre).
        ressource_du_benevole(fiche, institution)

        departement, origine, motif = departement_de_la_fiche(fiche)
        equipe = equipes.get(departement) if departement else None
        if equipe is not None:
            equipe.members.add(user)
            if origine == "code_postal":
                # Signalé sans être une erreur : le rattachement a eu lieu, mais il repose sur
                # une déduction moins sûre qu'un géocodage.
                erreurs.append({"ligne": numero, "message": f"Rattaché au {departement}. {motif}"})
        else:
            sans_equipe.append(email)
            erreurs.append({
                "ligne": numero,
                "message": (
                    f"Compte créé, mais sans équipe départementale : "
                    f"{motif or f'aucune équipe pour le département {departement}.'}"
                ),
            })

    audit_log(
        request=request,
        action_code="IMPORT_LISTE",
        objet_type="Institution",
        objet_id=institution.id,
        commentaire=(
            f"Import de bénévoles pour {institution.nom} : {len(crees)} compte(s) créé(s), "
            f"{len(rattaches)} rattaché(s), {len(sans_equipe)} sans équipe, "
            f"{len(erreurs)} signalement(s)"
        ),
    )
    return {
        "crees": len(crees), "rattaches": len(rattaches),
        "sans_equipe": len(sans_equipe), "erreurs": erreurs,
    }


def _texte_comparable(valeur):
    """Minuscules, sans accents ni ponctuation : les exports d'adhésion rendent « Retraité(e) »,
    « retraite » ou « RETRAITE » selon l'outil, et une comparaison brute en ferait trois valeurs
    distinctes."""
    texte = unicodedata.normalize('NFD', (valeur or '').strip())
    texte = ''.join(c for c in texte if unicodedata.category(c) != 'Mn')
    garde = [c if c.isalnum() or c.isspace() else ' ' for c in texte.lower()]
    return ' '.join(''.join(garde).split())


def _liste_echappee(valeur):
    """Première valeur d'un champ exporté comme une liste Python en texte.

    Les formulaires d'adhésion rendent `['2 - Régulière (env. 10 jours par an)']` — crochets,
    apostrophes et tout. Les lire tels quels mettrait ce littéral dans la base. On prend le
    premier élément : ces champs sont des choix uniques, et un second élément signalerait un
    export cassé plutôt qu'une réponse multiple."""
    texte = (valeur or '').strip()
    if texte.startswith('[') and texte.endswith(']'):
        texte = texte[1:-1]
    for separateur in ("','", '","'):
        if separateur in texte:
            texte = texte.split(separateur)[0]
            break
    return texte.strip().strip("'\"").strip()


def _situation(valeur):
    """Choix de situation professionnelle, ou AUTRE si la valeur est renseignée mais inconnue.

    AUTRE plutôt que vide : « on ne sait pas classer » et « la personne n'a pas répondu » ne
    sont pas la même information, et les confondre ferait disparaître une réponse donnée."""
    brut = _liste_echappee(valeur)
    if not brut:
        return ""
    comparable = _texte_comparable(brut)
    for racine, choix in RACINES_SITUATION:
        if racine in comparable:
            return choix
    return "AUTRE"


def _frequence_engagement(valeur):
    """Volume d'engagement annonce a l'adhesion. Le chiffre de tete fait foi ; le libelle
    est le repli. **Pas une disponibilite** : voir FrequenceEngagement."""
    brut = _liste_echappee(valeur)
    if not brut:
        return ""
    premier = brut.strip()[:1]
    if premier in CORRESPONDANCES_DISPONIBILITE_RANG:
        return CORRESPONDANCES_DISPONIBILITE_RANG[premier]
    comparable = _texte_comparable(brut)
    for cle, choix in CORRESPONDANCES_DISPONIBILITE_TEXTE.items():
        if cle in comparable:
            return choix
    return ""


def _date(valeur):
    """Date tolérante aux formats des exports : JJ-MM-AAAA, JJ/MM/AAAA, AAAA-MM-JJ.

    Renvoie None plutôt que de lever : une date mal formée ne doit pas faire échouer la ligne
    entière — le reste de la fiche est exploitable sans elle."""
    import datetime

    texte = (valeur or '').strip()
    if not texte:
        return None
    for format_date in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.datetime.strptime(texte, format_date).date()
        except ValueError:
            continue
    return None


def _booleen(valeur):
    """« YES »/« NO »/« oui »/« 1 » → booléen. Tout le reste est faux : pour un diplôme
    déclaré, l'absence de réponse claire vaut non — l'inverse ferait croire à une compétence
    que personne n'a affirmée."""
    return _texte_comparable(valeur) in {"yes", "y", "oui", "o", "1", "true", "vrai"}
