# Outils communs aux radios MeshCore et Meshtastic (SOS, débit, découpage des messages).
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.views import APIView
from rest_framework import status, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from django.conf import settings
from django.utils import timezone
import datetime
import re
import math
import unicodedata
from collections import Counter
from .audit import audit_log, send_mail_logged
from .permissions import (
    est_administrateur_reel,
    EstComptePont,
    IsInstitutionalActor,
    INSTITUTIONAL_TYPES,
    DenyInDemo,
    get_active_environment,
    get_effective_role,
    effective_role_or_none,
)
from .views_socle import logger
from .models import (
    UserRole,
    User,
    CompagnonMeshCore,
    DirectionMessageMesh,
    CanalMeshCore,
    AlerteMeshSOS,
    MeshCoreConnexionType,
    MeshtasticConnexionType,
    CompagnonMeshtastic,
    Satellite,
    StatutEnrolementSatellite,
)


# Files d'envoi et accusés des ponts radio (meshcore-bridge, meshtastic-bridge). Une seule
# radio physique sert PROD et DEMO -- companions et nœuds sont déjà lus sans filtre de zone, les
# canaux de démo déjà installés sur les vraies radios (CompagnonMeshCoreViewSet) et les messages
# de démo déjà préfixés « [Démo] » (_contenu_message_mesh_demo). Mais les ponts n'envoient pas
# d'en-tête X-Environment : filtrées sur PROD, ces files laissaient les messages de démo en
# attente pour toujours (constaté le 22/10/2026, équipe CAI). Le frontend n'appelle ni
# a_envoyer ni la mise à jour (PATCH du statut) : seuls les ponts sont concernés.
ACTIONS_PONTS_RADIO = ('a_envoyer', 'update', 'partial_update')


def _normaliser_texte_sos(texte: str) -> str:
    """Retire les accents et met en minuscules -- un message radio tapé vite ("URGENCE" vs
    "urgence", "a l'aide" vs "à l'aide") ne doit pas échapper à la détection de mots-clés SOS
    (voir _detecter_mot_cle_sos) pour une simple question de casse/accent."""
    texte = unicodedata.normalize('NFKD', texte or '')
    return ''.join(c for c in texte if not unicodedata.combining(c)).lower()


# Mots-clés déclenchant une alerte SOS sur un message mesh ENTRANT -- inspiré de la détection
# de mots-clés de Mesh-Bridge (github.com/IceNet-01/Mesh-Bridge), adapté au contexte
# francophone d'assista-crise, demande utilisateur du 10/10. Liste volontairement conservatrice
# (pas de simples "15"/"17"/"18" seuls, trop ambigus -- numéro de voie, heure de RDV...) : un
# faux positif a un vrai coût (alerte envoyée aux administrateurs), mieux vaut rater un message
# ambigu que spammer sur un détail de conversation ordinaire.
MOTS_CLES_SOS_MESH = [
    "sos", "mayday", "urgence", "au secours", "a l aide", "aidez moi", "aidez nous",
    "danger de mort", "blesse grave", "blessee grave", "112",
]


def _detecter_mot_cle_sos(contenu: str) -> str | None:
    """Premier mot-clé d'urgence détecté dans `contenu` (voir MOTS_CLES_SOS_MESH), ou None.
    Recherche sur le texte normalisé (_normaliser_texte_sos) avec limites de mot (\\b) : un
    mot-clé ne doit matcher qu'en tant que mot entier, jamais comme simple sous-chaîne d'un mot
    plus long sans rapport (ex: "112" ne doit pas matcher dans "1125", un numéro de voie)."""
    normalise = _normaliser_texte_sos(contenu)
    for mot_cle in MOTS_CLES_SOS_MESH:
        if re.search(r'\b' + re.escape(mot_cle) + r'\b', normalise):
            return mot_cle
    return None


def _sans_echos(messages, minutes: int = 60):
    """Retire d'un fil de canal radio (ordre chronologique) les messages REÇUS qui ne sont que
    l'écho d'un des nôtres : nos autres companions réentendent ce que nous venons d'émettre et
    le pont le redépose, préfixé du nom de l'émetteur (« Sylvain Moi : recois tu le mesh ? »).
    Même critère que _echo_de_nos_messages ; sans ce filtre, chaque message envoyé depuis la
    messagerie unifiée y apparaissait deux ou trois fois (constaté le 22/10/2026)."""
    fenetre = datetime.timedelta(minutes=minutes)
    emis = []
    resultat = []
    for m in messages:
        if m.direction == DirectionMessageMesh.SORTANT:
            emis.append(m)
            resultat.append(m)
            continue
        texte = (m.contenu or '').strip()
        echo = texte and any(
            e.contenu and texte.endswith(e.contenu.strip())
            and datetime.timedelta(0) <= m.date_creation - e.date_creation <= fenetre
            for e in emis
        )
        if not echo:
            resultat.append(m)
    return resultat


#: En dessous, un message sortant n'est reconnu en écho que s'il revient tel quel.
LONGUEUR_MIN_ECHO = 12


def _echo_de_nos_messages(modele_message, contenu: str, minutes: int = 60, canal=None) -> bool:
    """True si `contenu` reprend un message que NOUS avons émis récemment sur ce protocole :
    nos diffusions (alertes séisme sur le canal d'urgence, par exemple) sont entendues par nos
    autres companions et reviennent en ENTRANT, préfixées du nom de l'émetteur par la radio
    (« Assista-Crise : Seisme M3.0 ... »). Sans ce test, la détection se déclenchait sur nos
    propres alertes -- quatre fois chacune, une par companion (constaté le 22/10/2026)."""
    texte = (contenu or '').strip()
    if not texte:
        return False
    depuis = timezone.now() - datetime.timedelta(minutes=minutes)
    emis = modele_message.objects.filter(direction=DirectionMessageMesh.SORTANT, date_creation__gte=depuis)
    # Sur le MÊME canal (22/12/2026) : un « test » envoyé n'importe où faisait taire pendant une
    # heure, sur tous les canaux, tout message entrant qui finissait par « test ».
    if canal is not None:
        emis = emis.filter(canal=canal)
    for e in emis.values_list('contenu', flat=True):
        e = (e or '').strip()
        if not e:
            continue
        # Notre message tel quel, ou précédé du nom de l'émetteur par la radio (« Nom : texte »).
        # Un texte court (« ok », « reçu ») ne vaut que tel quel : il termine trop de phrases.
        if texte == e or (len(e) >= LONGUEUR_MIN_ECHO and texte.endswith(": " + e)):
            return True
    return False


def _canal_est_dedie_urgence(canal_nom: str) -> bool:
    """Convention communautaire Meshtastic (et reprise par certains réseaux MeshCore) : un
    canal nommé "EMCOM" (ex: "Fr_EMCOM" chez Gaulix/mqtt.gaulix.fr, voir docstring de
    CompagnonMeshtastic) est réservé par convention aux communications d'urgence -- signalé par
    l'utilisateur le 10/10. TOUT message qui y arrive est donc traité comme potentiellement
    urgent, indépendamment de son contenu."""
    return 'emcom' in (canal_nom or '').lower()


def _signaler_sos_mesh(
    request, protocole, contenu, mot_cle_detecte, institution=None, canal_nom=None,
    expediteur_identifiant=None, expediteur_nom='', environment=None,
) -> "AlerteMeshSOS":
    """Enregistre une détection SOS (voir docstring d'AlerteMeshSOS) et notifie les
    administrateurs assista-crise (email + application et site, demande utilisateur du 10/10) -- jamais
    les administrateurs d'une institution précise ici, contrairement à _alerter_panne_companion :
    une urgence détectée sur le mesh doit atteindre QUELQU'UN capable d'agir même si
    l'institution n'est pas encore identifiée (canal/contact inconnu).

    Anti-rafale : la ligne est TOUJOURS créée (trace complète pour l'historique), mais pas de
    nouvelle notification si le même expéditeur a déjà déclenché une alerte dans les dix
    dernières minutes -- une personne en détresse répète souvent son appel, inutile de spammer
    les administrateurs à chaque répétition du même message. Ne lève jamais d'exception : un
    échec d'email ou de Matrix ne doit jamais faire perdre le message original qui a déclenché
    la détection (voir les appelants, qui enveloppent déjà leur propre perform_create)."""
    from datetime import timedelta
    from .notifications_application import prevenir

    notification_recente = False
    if expediteur_identifiant:
        # L'identifiant est chiffré : comparé en Python, sur les dix dernières minutes seulement.
        notification_recente = any(
            a.expediteur_identifiant == expediteur_identifiant
            for a in AlerteMeshSOS.objects.filter(
                protocole=protocole, date_creation__gte=timezone.now() - timedelta(minutes=10)).only('expediteur_identifiant')
        )

    alerte = AlerteMeshSOS.objects.create(
        environment=environment or get_active_environment(request), protocole=protocole, institution=institution,
        canal_nom=canal_nom, expediteur_identifiant=expediteur_identifiant, expediteur_nom=expediteur_nom,
        contenu=contenu, mot_cle_detecte=mot_cle_detecte,
    )
    if notification_recente:
        return alerte

    sujet = f"[assista-crise] 🆘 Alerte SOS détectée sur le réseau mesh ({protocole})"
    corps = (
        f"Mot-clé détecté : « {mot_cle_detecte} »\n"
        f"Canal : {canal_nom or 'message privé (DM)'}\n"
        f"Expéditeur : {expediteur_nom or 'inconnu'} ({expediteur_identifiant or 'identifiant inconnu'})\n"
        f"Institution : {institution.nom if institution else 'non rattachée'}\n\n"
        f"Message :\n{contenu}\n\n"
        "Détection automatique par mot-clé -- à vérifier humainement avant toute action, un "
        "faux positif reste possible."
    )
    # `.exclude(email='')` ne filtrerait rien : User.email est chiffré (EncryptedEmailField,
    # Fernet non déterministe) depuis le chantier de chiffrement des colonnes sensibles --
    # comparer la colonne chiffrée à un littéral ne peut jamais matcher, il faut filtrer après
    # déchiffrement (u.email, lu via from_db_value), pas dans la requête SQL elle-même.
    admins = [u for u in User.objects.filter(type=UserRole.ADMINISTRATOR, is_active=True) if u.email]
    try:
        if admins:
            send_mail_logged(request, sujet, corps, settings.DEFAULT_FROM_EMAIL, [u.email for u in admins])
    except Exception:
        logger.exception("Échec de notification email pour l'alerte SOS mesh %s.", alerte.id)
    # Application et site (Matrix arrêté le 24/11/2026) : TOUS les administrateurs, y compris
    # ceux sans adresse email. `prevenir` ne lève jamais.
    for u in User.objects.filter(type=UserRole.ADMINISTRATOR, is_active=True):
        prevenir(u, f"🆘 Alerte SOS radio ({protocole})", corps, urgent=True, lien="/admin/radio",
                 institution=institution)
    alerte.notification_envoyee = True
    alerte.save(update_fields=['notification_envoyee'])
    return alerte


#: Une coupure de passerelle signalée au plus une fois par heure (voir _alerter_panne_companion).
FENETRE_ALERTE_PANNE_COMPANION_S = 3600


def _alerter_panne_companion(request, compagnon, en_panne: bool) -> None:
    """Notifie un changement d'état de connexion d'un companion -- appelé seulement sur un vrai
    changement d'état (edge-triggered, voir rapporter_etat des deux protocoles) pour ne jamais
    spammer pendant une boucle de reconnexion prolongée (le pont réessaie toutes les
    RECONNECT_DELAY_SECONDS indéfiniment tant que le companion reste inaccessible). `compagnon`
    accepte indifféremment un CompagnonMeshCore ou un CompagnonMeshtastic -- les deux partagent
    les champs utilisés ici (nom/connexion_type/institution/derniere_erreur). Inspiré du
    watchdog de santé radio de meshcore-bot (github.com/agessaman/meshcore-bot), demande
    utilisateur du 10/10."""
    from .notifications_application import prevenir
    from .une_fois import existe, oublier, premiere_fois

    # Passerelle qui décroche et raccroche en boucle (18/12/2026 : SH3, une alerte par minute) :
    # une coupure signalée au plus une fois par heure ; le retour, seulement si sa coupure l'a été.
    marque = f"panne-companion:{compagnon.connexion_type}:{compagnon.pk}"
    if en_panne and not premiere_fois(marque, FENETRE_ALERTE_PANNE_COMPANION_S):
        logger.info("Companion %s « %s » de nouveau hors ligne (déjà signalé dans l'heure).",
                    compagnon.connexion_type, compagnon.nom)
        return
    if not en_panne:
        if not existe(marque):
            logger.info("Companion %s « %s » reconnecté (coupure non signalée).", compagnon.connexion_type, compagnon.nom)
            return
        if not premiere_fois(marque + ":retour", FENETRE_ALERTE_PANNE_COMPANION_S):
            logger.info("Companion %s « %s » reconnecté (retour déjà signalé dans l'heure).",
                        compagnon.connexion_type, compagnon.nom)
            return

    if en_panne:
        logger.error(
            "Companion %s « %s » hors ligne : %s", compagnon.connexion_type, compagnon.nom,
            compagnon.derniere_erreur or "raison inconnue",
        )
        sujet = f"[assista-crise] Companion « {compagnon.nom} » hors ligne"
        corps = (
            f"Le companion « {compagnon.nom} » ({compagnon.connexion_type}) ne répond plus.\n"
            f"Raison rapportée : {compagnon.derniere_erreur or 'inconnue'}."
        )
    else:
        logger.info("Companion %s « %s » de nouveau connecté.", compagnon.connexion_type, compagnon.nom)
        sujet = f"[assista-crise] Companion « {compagnon.nom} » de nouveau connecté"
        corps = f"Le companion « {compagnon.nom} » ({compagnon.connexion_type}) est de nouveau connecté."

    # "Le cas échéant" (demande utilisateur du 10/10) : rien de plus à faire si le companion
    # n'est rattaché à aucune institution (phase de test, voir docstring de CompagnonMeshCore) --
    # l'alerte ops ci-dessus (logger.error/info, qui déclenche mail_admins/Matrix ops en cas de
    # panne, voir LOGGING dans config/settings.py) reste la seule notification dans ce cas.
    if compagnon.institution_id is None:
        return
    # Filtrage Python, pas SQL -- voir le commentaire équivalent dans _signaler_sos_mesh
    # (User.email est chiffré, `.exclude(email='')` ne filtrerait rien).
    membres = list(User.objects.filter(institution=compagnon.institution, type__in=INSTITUTIONAL_TYPES, is_active=True))
    destinataires = [u for u in membres if u.email]
    emails = {u.email for u in destinataires}
    if compagnon.institution.email:
        emails.add(compagnon.institution.email)
    try:
        if emails:
            send_mail_logged(request, sujet, corps, settings.DEFAULT_FROM_EMAIL, list(emails))
    except Exception:
        logger.exception("Échec de notification email de panne companion %s.", compagnon.id)
    for u in membres:
        prevenir(u, sujet.replace("[assista-crise] ", ""), corps, lien="/admin/radio",
                 institution=compagnon.institution)


# Débit maximal d'envoi SORTANT par expéditeur humain et par cible (canal, ou contact pour un
# DM) -- protège le temps d'antenne LoRa partagé contre un envoi en rafale depuis l'interface,
# inspiré du débit appliqué par meshcore-bot (github.com/agessaman/meshcore-bot) à ses propres
# réponses automatiques. Ne s'applique jamais à un message ENTRANT ni à un envoi fait par le
# compte de service du pont (expediteur=None) -- voir _verifier_debit_mesh_sortant.
MESH_DEBIT_FENETRE_SECONDES = 60
MESH_DEBIT_MAX_PAR_FENETRE = 5


def _verifier_debit_mesh_sortant(model_cls, expediteur, environment, **filtres_cible) -> None:
    """Lève une ValidationError DRF si `expediteur` a déjà créé MESH_DEBIT_MAX_PAR_FENETRE
    messages SORTANT sur cette cible dans les MESH_DEBIT_FENETRE_SECONDES dernières secondes --
    voir docstring de MESH_DEBIT_FENETRE_SECONDES. `expediteur=None` (compte de service/non
    authentifié) n'est jamais limité : seul un humain composant depuis l'interface peut
    saturer la file de cette façon."""
    if expediteur is None:
        return
    depuis = timezone.now() - datetime.timedelta(seconds=MESH_DEBIT_FENETRE_SECONDES)
    nombre = model_cls.objects.filter(
        expediteur=expediteur, direction=DirectionMessageMesh.SORTANT,
        date_creation__gte=depuis, environment=environment, **filtres_cible,
    ).count()
    if nombre >= MESH_DEBIT_MAX_PAR_FENETRE:
        raise ValidationError(
            f"Trop de messages envoyés sur cette cible en moins d'une minute (max "
            f"{MESH_DEBIT_MAX_PAR_FENETRE}) -- la portée radio est partagée, merci de patienter "
            "avant d'en renvoyer."
        )


def _analyser_cle_pubkey(pubkey_hex: str) -> str | None:
    """Heuristique de détection d'une clé publique anormalement non-aléatoire (génération
    ratée, clé de test/placeholder restée en place, firmware buggé) -- inspirée de la
    fonctionnalité "low-entropy key" de MeshMonitor (github.com/Yeraze/meshmonitor, demande
    utilisateur du 10/10), adaptée aux clés MeshCore (`ContactMeshCore.pubkey_hex`, 32 octets
    habituellement). Ne détecte PAS un clonage de clé entre deux appareils, voir
    _detecter_cles_dupliquees pour ça -- seulement une clé qui, à elle seule, n'a
    statistiquement pas pu être générée aléatoirement.

    Purement passive : aucune requête mesh, analyse de données déjà synchronisées. Retourne
    une description du problème si suspect, sinon None -- heuristique, pas une preuve
    cryptographique : un faux positif reste possible (une vraie clé aléatoire peut par pure
    chance présenter un motif), à traiter comme une piste à vérifier, pas un verdict
    automatique."""
    try:
        valeur = bytes.fromhex(pubkey_hex)
    except (ValueError, TypeError):
        return None
    if len(valeur) < 8:
        return None
    if len(set(valeur)) == 1:
        return f"Clé constituée d'un seul octet répété (0x{valeur[0]:02x})."
    pas = (valeur[1] - valeur[0]) % 256
    if pas != 0 and all((valeur[i] - valeur[i - 1]) % 256 == pas for i in range(1, len(valeur))):
        return "Clé constituée d'une séquence arithmétique régulière (ex: 00,01,02…) -- pas aléatoire."
    distincts = len(set(valeur))
    if distincts <= max(4, len(valeur) // 8):
        return f"Seulement {distincts} octet(s) distinct(s) sur {len(valeur)} -- entropie anormalement basse."
    compteur = Counter(valeur)
    entropie = -sum((n / len(valeur)) * math.log2(n / len(valeur)) for n in compteur.values())
    if entropie < 3.5:
        return f"Entropie de {entropie:.1f} bit/octet (clé aléatoire attendue proche de 8) -- motif suspect."
    return None


def _detecter_cles_dupliquees(contacts) -> dict:
    """Même pubkey_hex vu sous des noms différents -- signe possible de clonage/usurpation
    d'identité (deux appareils physiques distincts ne devraient jamais partager la même paire
    de clés MeshCore). Nécessite plusieurs companions actifs pour produire un vrai signal (voir
    docstring de CompagnonMeshCore : un seul companion actif en phase de test actuellement --
    cette fonction ne trouvera donc rien tant qu'un second n'est pas déployé, c'est attendu et
    pas un bug)."""
    noms_par_pubkey: dict = {}
    for contact in contacts:
        noms_par_pubkey.setdefault(contact.pubkey_hex, set()).add(contact.nom or '(sans nom)')
    return {pubkey: noms for pubkey, noms in noms_par_pubkey.items() if len(noms) > 1}


# Marges de repli prudentes sous la limite réelle de charge utile de chaque firmware -- aucune
# des deux bibliothèques/ponts ne tronque ni ne découpe `contenu` de son côté (voir
# boucle_envoi_canaux, meshtastic-bridge/bridge.py, et send_chan_msg, meshcore-bridge/bridge.py/
# lib meshcore_py) : un message trop long est silencieusement rejeté ou corrompu par le
# firmware si on ne le découpe pas nous-mêmes AVANT l'envoi.
# Meshtastic : ~200-228 octets de charge utile TEXT_MESSAGE_APP selon le preset radio/la
# version -- 200 est la valeur de repli déjà utilisée par les clients officiels.
MESHTASTIC_MAX_OCTETS = 200
# MeshCore : paquet LoRa nettement plus contraint que Meshtastic (demande utilisateur du
# 10/10 : "encore plus limité") -- pas de constante publiée côté lib meshcore_py (elle envoie
# le texte tel quel sans aucune validation de taille, voir MessagingCommands.send_chan_msg),
# 130 est une marge prudente sous le payload utile réel d'un message de canal (chiffré, donc
# avec l'overhead du MAC/hash de canal en plus de l'en-tête) -- à resserrer si un dépassement
# constaté sur le terrain montre qu'il faut descendre encore.
MESHCORE_MAX_OCTETS = 130


def _prefixe_expediteur_mesh_sortant(user, institution=None) -> str:
    """Nom à préfixer dans le TEXTE envoyé sur le réseau mesh lui-même (pas l'affichage web,
    voir _resoudre_expediteur_mesh ci-dessus) -- sans lui, le réseau mesh n'affiche QUE
    l'identité du compagnon radio (le boîtier physique, ex: "Mesh"), identique pour tous les
    membres qui écrivent depuis l'app, puisque c'est LUI qui relaie le message, jamais la
    personne qui l'a tapé (demande utilisateur du 10/10). `institution` : repli si le message
    est émis par la plateforme pour son compte plutôt que par une personne précise (ex: `user`
    None/anonyme) -- jamais la mention technique "Mesh" seule."""
    if user is not None and getattr(user, 'is_authenticated', False):
        # nom-reel-assume: texte émis SUR la radio par la personne elle-même, pas un affichage
        return f"{user.first_name} {user.last_name}".strip() or user.email
    if institution is not None:
        return institution.nom
    return "Assista-Crise"


def _decouper_message_mesh(texte: str, max_octets: int) -> list:
    """Découpe `texte` (préfixe expéditeur déjà inclus) en plusieurs messages si besoin, aucun
    ne dépassant `max_octets` une fois encodé en UTF-8 -- jamais de coupe au milieu d'un
    caractère multioctet (accents) ni, si possible, au milieu d'un mot. Un seul morceau renvoyé
    sans suffixe de pagination si le texte tient déjà en un message ; plusieurs morceaux
    reçoivent un suffixe " (i/N)" (demande utilisateur du 10/10 : "quitte à envoyer le message
    en plusieurs fois"). Utilisée pour Meshtastic ET MeshCore -- seule la limite diffère (voir
    MESHTASTIC_MAX_OCTETS/MESHCORE_MAX_OCTETS)."""
    texte = texte.strip()
    if len(texte.encode('utf-8')) <= max_octets:
        return [texte]

    morceaux = []
    reste = texte
    while reste:
        # Marge fixe pour le suffixe " (i/N)" à ajouter après coup, une fois N connu -- large
        # au-delà de ce qu'un message réel produira de morceaux.
        budget = max_octets - 10
        morceau = reste
        while len(morceau.encode('utf-8')) > budget:
            morceau = morceau[:-1]
        if len(morceau) < len(reste):
            coupe = morceau.rfind(' ')
            if coupe > 0:
                morceau = morceau[:coupe]
        morceaux.append(morceau)
        reste = reste[len(morceau):].lstrip()

    total = len(morceaux)
    return [f"{m} ({i}/{total})" for i, m in enumerate(morceaux, start=1)]


# Limite du firmware Meshtastic pour un nom de canal (ChannelSettings.name : 11 octets). Un nom
# plus long ne peut pas être saisi tel quel sur la radio, et le hash du canal (nom + clé) ne
# correspond alors plus à celui du pont : messages jamais déchiffrés (constaté le 22/10/2026,
# « EquipeLes Cuves Pomp », 20 caractères).
MESHTASTIC_NOM_CANAL_MAX_OCTETS = 11


def nom_canal_meshtastic_valide(nom: str) -> str:
    """`nom` ramené à ce que la radio accepte : sans accents ni espaces, 11 octets au plus."""
    import unicodedata
    ascii_ = unicodedata.normalize('NFKD', nom).encode('ascii', 'ignore').decode()
    compact = ''.join(ch for ch in ascii_ if ch.isalnum() or ch in '-_')
    return compact[:MESHTASTIC_NOM_CANAL_MAX_OCTETS]


def psk_meshtastic_base64(psk_hex: str) -> str:
    """Clé d'un canal telle que l'application Meshtastic la demande : en base64 (24 caractères
    finissant par « == »). Envoyée jusqu'ici en hexadécimal, que l'application relisait comme du
    base64 -- une autre clé, canal jamais déchiffré (constaté le 22/10/2026)."""
    import base64
    return base64.b64encode(bytes.fromhex(psk_hex)).decode()


def message_cle_canal_meshtastic(canal) -> str:
    """Texte du message privé qui transmet un canal d'équipe : clé d'abord (copier-coller)."""
    return f"{psk_meshtastic_base64(canal.psk_hex)} - {canal.nom}"



def _detecter_meshtastic_local(ip, port, delai):
    """Tente une vraie connexion Meshtastic (lib officielle `meshtastic`, TCPInterface) — le
    firmware gère lui-même le PSK/PKI, aucun chiffrement fait maison ici contrairement au
    chemin MQTT (voir CompagnonMeshtastic.chiffrement_supporte). Bornée dans un thread : la
    lib bloque potentiellement très longtemps (timeout par défaut 300s) si l'appareil en face
    ne parle pas ce protocole (cas attendu si c'est en fait un nœud MeshCore)."""
    import threading
    from meshtastic.tcp_interface import TCPInterface

    resultat = {}

    def _essai():
        iface = None
        try:
            iface = TCPInterface(hostname=ip, portNumber=port, timeout=delai)
            info = iface.myInfo
            if info is not None and getattr(info, 'my_node_num', None):
                user = (iface.getMyUser() or {}) if hasattr(iface, 'getMyUser') else {}
                resultat['node_num'] = info.my_node_num
                resultat['long_name'] = user.get('longName', '') if isinstance(user, dict) else ''
                resultat['short_name'] = user.get('shortName', '') if isinstance(user, dict) else ''
        except Exception:
            pass
        finally:
            if iface is not None:
                try:
                    iface.close()
                except Exception:
                    pass

    thread = threading.Thread(target=_essai, daemon=True)
    thread.start()
    thread.join(timeout=delai)
    return resultat if resultat.get('node_num') else None


def _detecter_meshcore_local(ip, port, delai):
    """Même principe côté MeshCore : lib officielle `meshcore`, async — voir
    meshcore-bridge/bridge.py:obtenir_pubkey pour le précédent exact (send_appstart /
    EventType.SELF_INFO)."""
    import asyncio
    from meshcore import MeshCore, EventType

    async def _essai():
        mc = await MeshCore.create_tcp(ip, port, default_timeout=delai)
        try:
            resultat = await mc.commands.send_appstart()
            if resultat and resultat.type == EventType.SELF_INFO:
                payload = resultat.payload or {}
                pubkey = payload.get('public_key') or payload.get('pubkey')
                if pubkey:
                    return {'pubkey_hex': pubkey}
        finally:
            await mc.disconnect()
        return None

    try:
        return asyncio.run(asyncio.wait_for(_essai(), timeout=delai + 2))
    except Exception:
        return None


class MeshLocalDetecterView(APIView):
    """Auto-service admin (page Companions MeshCore/Meshtastic, usage offline sans internet
    prévu) : on saisit juste IP + port d'un VRAI appareil sur le réseau local, cette vue
    détecte tout seule s'il parle Meshtastic ou MeshCore (essaie les deux vraies connexions,
    dans cet ordre, chacune bornée dans le temps) et crée directement le bon Companion —
    jamais besoin de savoir soi-même de quel protocole il s'agit. Contrairement au mode MQTT
    Meshtastic (broker tiers, ex: Gaulix), ce mode ne nécessite aucun accès internet : la
    connexion est directe, locale, gérée par les libs officielles (le firmware de l'appareil
    fait le chiffrement lui-même, voir MeshtasticConnexionType.TCP).

    C'est le serveur qui se connecte à l'adresse donnée : sur le central, le geste est donc
    réservé à l'administrateur ; sur un satellite (le réseau local de la structure), aux
    acteurs de la structure. Une adresse seulement, pas de nom d'hôte ; ni la machine elle-même
    ni le réseau interne des conteneurs ; une réponse unique en cas d'échec, pour que la vue ne
    serve pas à dresser la carte des services voisins (22/12/2026)."""
    permission_classes = [IsInstitutionalActor, DenyInDemo]
    ECHEC = "Aucune radio Meshtastic ou MeshCore n'a répondu à cette adresse et ce port."

    @staticmethod
    def _adresse_permise(ip) -> bool:
        import ipaddress
        import socket as socket_module

        try:
            adresse = ipaddress.ip_address(ip)
        except ValueError:
            return False
        if (adresse.is_loopback or adresse.is_link_local or adresse.is_multicast
                or adresse.is_unspecified or adresse.is_reserved):
            return False
        # Le réseau des conteneurs : celui où ce serveur a lui-même une adresse.
        try:
            miennes = socket_module.gethostbyname_ex(socket_module.gethostname())[2]
        except OSError:
            miennes = []
        for mienne in miennes:
            try:
                reseau = ipaddress.ip_network(f"{mienne}/16", strict=False)
            except ValueError:
                continue
            if adresse.version == 4 and adresse in reseau:
                return False
        return True

    def post(self, request):
        if not getattr(settings, "INSTANCE_SATELLITE_LOCALE", False) and not est_administrateur_reel(request):
            raise PermissionDenied(
                "Sur le serveur central, une radio se branche par son pont ou par un satellite ; "
                "cette détection est réservée à l'administrateur.")
        ip = (request.data.get('ip') or '').strip()
        try:
            port = int(request.data.get('port'))
        except (TypeError, ValueError):
            port = 0
        nom = (request.data.get('nom') or '').strip()[:100] or f"{ip}:{port}"
        if not ip or not (0 < port < 65536):
            return Response({'detail': "ip et port requis."}, status=status.HTTP_400_BAD_REQUEST)
        if not self._adresse_permise(ip):
            return Response({'detail': "Donnez l'adresse IP d'une radio de votre réseau local."},
                            status=status.HTTP_400_BAD_REQUEST)
        # Une détection à la fois par compte : chacune occupe un processus jusqu'à 15 secondes.
        from django.core.cache import cache
        verrou = f"detection-radio:{request.user.pk}"
        if not cache.add(verrou, 1, 30):
            return Response({'detail': "Une détection est déjà en cours : patientez quelques secondes."},
                            status=status.HTTP_429_TOO_MANY_REQUESTS)

        import socket as socket_module
        try:
            with socket_module.create_connection((ip, port), timeout=3):
                pass
        except OSError:
            cache.delete(verrou)
            return Response({'detail': self.ECHEC}, status=status.HTTP_400_BAD_REQUEST)

        environment = get_active_environment(request)

        meshtastic_info = _detecter_meshtastic_local(ip, port, delai=6)
        if meshtastic_info:
            compagnon = CompagnonMeshtastic.objects.create(
                nom=nom, connexion_type=MeshtasticConnexionType.TCP, tcp_host=ip, tcp_port=port,
                node_num=meshtastic_info['node_num'],
                long_name=meshtastic_info.get('long_name', ''), short_name=meshtastic_info.get('short_name', ''),
                environment=environment,
            )
            audit_log(
                request=request, action_code="CREATION", objet_type="CompagnonMeshtastic", objet_id=compagnon.id,
                commentaire=f"Companion Meshtastic créé par détection locale ({ip}:{port})",
            )
            return Response({'type': 'meshtastic', 'id': str(compagnon.id), 'nom': compagnon.nom}, status=status.HTTP_201_CREATED)

        meshcore_info = _detecter_meshcore_local(ip, port, delai=6)
        if meshcore_info:
            compagnon = CompagnonMeshCore.objects.create(
                nom=nom, connexion_type=MeshCoreConnexionType.TCP, tcp_host=ip, tcp_port=port,
                pubkey_hex=meshcore_info.get('pubkey_hex') or None,
                # La structure de qui la branche (19/12/2026) : sans elle, personne d'autre
                # qu'un administrateur ne pourrait s'en servir.
                institution=getattr(request.user, 'institution', None),
                environment=environment,
            )
            audit_log(
                request=request, action_code="CREATION", objet_type="CompagnonMeshCore", objet_id=compagnon.id,
                commentaire=f"Companion MeshCore créé par détection locale ({ip}:{port})",
            )
            return Response({'type': 'meshcore', 'id': str(compagnon.id), 'nom': compagnon.nom}, status=status.HTTP_201_CREATED)

        return Response({'detail': self.ECHEC}, status=status.HTTP_400_BAD_REQUEST)


def _satellite_appelant_ou_403(request):
    """Résout le Satellite dont le compte de service authentifie CETTE requête — utilisé par
    les actions d'auto-enregistrement de companion (CompagnonMeshCoreViewSet/
    CompagnonMeshtasticViewSet.enregistrer_depuis_satellite, voir satellite/
    detecter_noeud_serie.py) : seul le compte de service d'un satellite APPROUVE peut
    s'auto-enregistrer un companion pour SA PROPRE institution, jamais un acteur institutionnel
    humain (qui utilise déjà le POST générique, IsInstitutionalActor) ni un satellite pas
    encore validé."""
    satellite = Satellite.objects.filter(
        compte_service=request.user, statut_enrolement=StatutEnrolementSatellite.APPROUVE,
    ).select_related('institution').first()
    if satellite is None:
        raise PermissionDenied("Cette action est réservée au compte de service d'un satellite approuvé.")
    return satellite


def _noeuds_visibles(vue, queryset):
    """Un opérateur radio non institutionnel ouvre les pages radio, mais n'apprend pas qui porte
    les autres nœuds : il ne voit que les siens."""
    if vue.action not in ('list', 'retrieve'):
        return queryset
    if EstComptePont().has_permission(vue.request, vue) or get_effective_role(vue.request) in INSTITUTIONAL_TYPES:
        return queryset
    return queryset.filter(utilisateur=vue.request.user)


# Un message MeshCore sortant composé depuis la zone DEMO part vers du vrai matériel radio tenu
# par de vraies personnes (voir CompagnonMeshCoreViewSet) — jamais un message long ou ambigu :
# toujours préfixé (le destinataire sait immédiatement qu'il ne s'agit pas d'une vraie
# communication de crise) et gardé court (les messages MeshCore réels le sont de toute façon,
# la radio LoRa a un payload limité). Demande explicite du 14/09.
DEMO_MESH_MESSAGE_PREFIX = "[démo] "
DEMO_MESH_MESSAGE_MAX_LEN = 100


#: Émission brute (03/12/2026) : seulement les messages récents. Un message resté bloqué des
#: jours (canal jamais installé, avant l'émission brute) ne part pas d'un coup sur l'air.
FRAICHEUR_EMISSION_BRUTE = datetime.timedelta(minutes=30)


def _environnement_message_canal(request, direction, canal):
    """Zone d'un message de canal radio : celle du canal pour un message REÇU (le pont qui le
    dépose ne précise pas de zone, voir ACTIONS_PONTS_RADIO -- sans ça, une réponse radio sur le
    canal d'une équipe de démo atterrissait en PROD, invisible de la démo) ; celle de la requête
    pour un message composé dans l'interface."""
    if direction == DirectionMessageMesh.ENTRANT and canal is not None:
        return canal.environment
    return get_active_environment(request)


def _contenu_message_mesh_demo(contenu: str) -> str:
    contenu = (contenu or "").strip()
    prefix = "" if contenu.lower().startswith("[démo]") else DEMO_MESH_MESSAGE_PREFIX
    disponible = DEMO_MESH_MESSAGE_MAX_LEN - len(prefix)
    if len(contenu) > disponible:
        contenu = contenu[:max(disponible - 1, 0)].rstrip() + "…"
    return prefix + contenu


def _messages_de_canal_du_satellite(queryset, utilisateur):
    """Les messages de canal qu'un satellite peut lire, émettre ou marquer : ceux des canaux de
    sa structure, des canaux généralistes et de ce qui est installé sur ses radios, et ceux qui
    lui sont adressés (22/12/2026). Intact pour tout autre appelant."""
    from .acces_radio import borner_canaux_au_satellite, satellite_du_compte

    if satellite_du_compte(utilisateur) is None:
        return queryset
    canal = queryset.model._meta.get_field("canal").related_model
    canaux = borner_canaux_au_satellite(canal.objects.all(), utilisateur, meshcore=canal is CanalMeshCore)
    return queryset.filter(canal__in=canaux.values("pk"))


class _EstAdministrateurReel(permissions.BasePermission):
    """Rôle PROD réel, pas le rôle effectif de la zone démo — même choix que
    core/grafana.py:IsAdministrator et pour la même raison : un compte à qui on a prêté un
    `demo_role=ADMIN` pour une démonstration ne doit pas pouvoir créer un compte sur le broker
    radio de production, ni lire le mot de passe d'une passerelle existante."""

    message = "La gestion des comptes MQTT est réservée aux administrateurs."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.type == UserRole.ADMINISTRATOR)


def _marquer_envoi(vue, serializer):
    """Le PATCH d'un message de canal. Un pont écrit ce qu'il rapporte ; un relais (navigateur, APK)
    ne fait que marquer envoyé, ou en échec, un message qui attend : il pouvait réécrire le texte
    d'une alerte, ou changer son canal (22/12/2026)."""
    if EstComptePont().has_permission(vue.request, vue):
        serializer.save()
        return
    if set(serializer.validated_data) - {'statut', 'erreur'}:
        raise PermissionDenied("Un relais ne modifie que l'état d'envoi d'un message.")
    message = serializer.instance
    if message.direction == DirectionMessageMesh.SORTANT and message.statut == 'EN_ATTENTE':
        serializer.save()


class _EstAdministrateur(permissions.BasePermission):
    message = "Réservé aux administrateurs."

    def has_permission(self, request, view):
        return effective_role_or_none(request) == UserRole.ADMINISTRATOR


# Nombre maximal de tâches servies en un seul appel du pont : une administration se fait à la
# main, pas par rafales, et une passerelle ne doit pas se retrouver avec cent opérations à
# enchaîner sur la radio.
LOT_MAX_TACHES_ADMIN = 10
