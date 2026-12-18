"""Les alertes automatiques sur les canaux radio (18/12/2026, demande de Sylvain).

**Ce qui part.** Une alerte d'une structure qui l'a choisi (`MoyensAlerteRadio`, section
« Moyens d'alerte » de la page des alertes) part sur les canaux de sa région et de son
département : MeshCore `#fr-naq` et `#gironde`, Meshtastic `Gironde` (le canal départemental des
nœuds). Par défaut seulement les alertes exceptionnelles ; tout se règle par structure.

**Un seul message par canal et par événement** (`DiffusionAlerteRadio`) : vingt communes de
Gironde alertées du même orage ne font qu'un message sur `#gironde`.

**Par quelle passerelle.** Celles de la région, dans l'ordre (`PasserelleAlerte`, réglables dans
l'admin ; une structure peut ajouter la sienne en secours). À défaut, une passerelle connectée.

**Entendu ou réémis.** Une minute après l'émission, on regarde si le message a été entendu :
MeshCore, son écho revenu par les relais (core/echos_meshcore.py, entendu par nos passerelles ou
les observateurs) ; Meshtastic, une autre passerelle qui l'a reçu sur le canal. Sinon la
passerelle suivante le réémet, et ainsi de suite.
"""
import logging
import re
import unicodedata

from django.db import IntegrityError, transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

DELAI_CONFIRMATION_S = 60
LONGUEUR_CANAL = 150

#: Canal MeshCore de chaque région (convention communautaire, `#fr-naq` confirmé par Sylvain le
#: 18/12/2026 ; les autres suivent la même forme, modifiables par structure).
CANAUX_REGION_MESHCORE = {
    "84": "fr-ara", "27": "fr-bfc", "53": "fr-bre", "24": "fr-cvl", "94": "fr-cor", "44": "fr-ges",
    "32": "fr-hdf", "11": "fr-idf", "28": "fr-nor", "75": "fr-naq", "76": "fr-occ", "52": "fr-pdl",
    "93": "fr-pac",
}
#: Clé d'un canal Meshtastic inconnu des déclarations : la clé publique par défaut (AQ==).
PSK_PAR_DEFAUT = "01"


def _ascii(texte):
    return "".join(c for c in unicodedata.normalize("NFKD", texte or "")
                   if not unicodedata.combining(c) and ord(c) < 128)


def slug_canal(nom):
    """« Côte-d'Or » -> « cote-d-or » (nom d'un canal MeshCore `#…`)."""
    return re.sub(r"[^a-z0-9]+", "-", _ascii(nom).lower()).strip("-")


def _departement(institution):
    from .alertes_naturelles import departement_de
    from .models import Departement

    code = departement_de(institution)
    return Departement.objects.filter(code=code).first() if code else None


def region_de(institution):
    departement = _departement(institution)
    return (departement.region_code if departement and departement.region_code else
            (getattr(institution, "region_code", None) or ""))


def canaux_par_defaut(institution):
    """Région et département de la structure : MeshCore `#fr-naq`, `#gironde` ; Meshtastic
    `Gironde`."""
    departement, region = _departement(institution), region_de(institution)
    meshcore, meshtastic = [], []
    if region in CANAUX_REGION_MESHCORE:
        meshcore.append("#" + CANAUX_REGION_MESHCORE[region])
    if departement is not None:
        meshcore.append("#" + slug_canal(departement.nom))
        meshtastic.append(departement.nom)
    return {"MESHCORE": meshcore, "MESHTASTIC": meshtastic}


def moyens_de(institution, environment):
    """Les réglages de la structure (une ligne non enregistrée si elle n'en a pas)."""
    from .models import MoyensAlerteRadio

    return (MoyensAlerteRadio.objects.filter(institution=institution, environment=environment).first()
            or MoyensAlerteRadio(institution=institution, environment=environment))


def canaux(moyens, protocole):
    choisis = moyens.canaux_meshcore if protocole == "MESHCORE" else moyens.canaux_meshtastic
    return list(choisis) if choisis else canaux_par_defaut(moyens.institution)[protocole]


def normaliser_canal(protocole, nom):
    nom = (nom or "").strip()
    if not nom:
        return ""
    if protocole == "MESHCORE":
        return "#" + slug_canal(nom.lstrip("#"))[:30]
    return nom[:11]   # Meshtastic : 11 octets au plus pour un nom de canal


def texte_canal(alerte):
    """Le message du canal : la même ligne que le message direct, marquée si exceptionnelle."""
    from .alertes_naturelles import EXCEPTIONNEL, texte_radio

    texte = texte_radio(alerte)
    if alerte.niveau == EXCEPTIONNEL:
        texte = texte.replace("ALERTE ", "ALERTE EXCEPTIONNELLE ", 1)
    return _ascii(texte)[:LONGUEUR_CANAL]


# ── Passerelles ───────────────────────────────────────────────────────────────

def _modele(protocole):
    from .models import CompagnonMeshCore, CompagnonMeshtastic

    return CompagnonMeshCore if protocole == "MESHCORE" else CompagnonMeshtastic


def passerelles(region_code, protocole, environment, institution=None):
    """Les passerelles qui émettront, dans l'ordre : celles de la région, puis, en repli, les
    autres passerelles connectées (de la structure ou sans structure)."""
    from .models import PasserelleAlerte
    from .relais_navigateur import emetteurs

    modele = _modele(protocole)
    ordre = []
    for p in PasserelleAlerte.objects.filter(region_code=region_code, protocole=protocole, actif=True,
                                             environment=environment):
        c = p.compagnon
        if c is not None and c.actif and c not in ordre:
            ordre.append(c)
    actifs = emetteurs(modele.objects.filter(actif=True, environment=environment))
    repli = [c for c in actifs if getattr(c, "dernier_etat", "") == "CONNECTE" and c not in ordre
             and (c.institution_id is None or (institution is not None and c.institution_id == institution.pk))]
    repli.sort(key=lambda c: (not (institution is not None and c.institution_id == institution.pk),
                              not getattr(c, "principal", False), str(c.pk)))
    return ordre + repli


def _canal_meshcore(nom, environment):
    from .models import CanalMeshCore

    canal = CanalMeshCore.objects.filter(nom__iexact=nom, equipe__isnull=True, crise__isnull=True,
                                         environment=environment).order_by("institution", "date_creation").first()
    if canal is None:
        canal = CanalMeshCore.objects.create(nom=nom, environment=environment,
                                             cle_partagee_hex=CanalMeshCore.derive_cle_publique(nom))
    return canal


def _canal_meshtastic(nom, environment):
    """Le canal déclaré sous ce nom (sa clé en vient), sinon créé avec la clé publique par défaut."""
    from .models import CanalMeshtastic

    canal = CanalMeshtastic.objects.filter(nom__iexact=nom, equipe__isnull=True, crise__isnull=True,
                                           environment=environment).order_by("institution", "date_creation").first()
    if canal is None:
        canal = CanalMeshtastic.objects.create(nom=nom, environment=environment, psk_hex=PSK_PAR_DEFAUT)
    return canal


def _emettre(diffusion, compagnon):
    from .models import DirectionMessageMesh, MessageCanalMeshCore, MessageCanalMeshtastic

    if diffusion.protocole == "MESHCORE":
        message = MessageCanalMeshCore.objects.create(
            canal=_canal_meshcore(diffusion.canal, diffusion.environment), compagnon=compagnon,
            direction=DirectionMessageMesh.SORTANT, contenu=diffusion.texte, environment=diffusion.environment)
    else:
        message = MessageCanalMeshtastic.objects.create(
            canal=_canal_meshtastic(diffusion.canal, diffusion.environment), compagnon=compagnon,
            direction=DirectionMessageMesh.SORTANT, contenu=diffusion.texte, environment=diffusion.environment)
    diffusion.passerelles = [*diffusion.passerelles, {"id": str(compagnon.pk), "nom": compagnon.nom,
                                                      "le": timezone.now().isoformat()}]
    diffusion.messages = [*diffusion.messages, str(message.pk)]
    diffusion.save(update_fields=["passerelles", "messages"])
    return message


def _programmer(diffusion):
    from .tasks import verifier_diffusion_alerte_radio_task

    try:
        transaction.on_commit(lambda: verifier_diffusion_alerte_radio_task.apply_async(
            args=[str(diffusion.pk)], countdown=DELAI_CONFIRMATION_S))
    except Exception:
        logger.exception("Alerte radio : vérification non programmée (diffusion %s).", diffusion.pk)


def lancer(protocole, canal, cle, texte, region_code, environment, *, alerte=None, institution=None, essai=False):
    """Une diffusion sur un canal ; rien si ce canal a déjà eu cet événement. Rend la diffusion
    créée, ou None."""
    from .models import DiffusionAlerteRadio

    try:
        with transaction.atomic():
            diffusion = DiffusionAlerteRadio.objects.create(
                protocole=protocole, canal=canal, cle=cle[:160], texte=texte, region_code=region_code or "",
                alerte=alerte, essai=essai, environment=environment)
    except IntegrityError:
        return None
    candidates = passerelles(region_code, protocole, environment, institution)
    if not candidates:
        diffusion.statut = DiffusionAlerteRadio.NON_CONFIRMEE
        diffusion.save(update_fields=["statut"])
        logger.warning("Alerte radio : aucune passerelle %s pour la région %s.", protocole, region_code)
        return diffusion
    _emettre(diffusion, candidates[0])
    _programmer(diffusion)
    return diffusion


def diffuser(regle, alerte):
    """Les canaux radio d'une alerte, selon les réglages de la structure. Rend le nombre de
    diffusions lancées."""
    from .alertes_naturelles import EXCEPTIONNEL

    moyens = moyens_de(regle.institution, regle.environment)
    if not (moyens.meshcore or moyens.meshtastic):
        return 0
    if moyens.niveau != "TOUT" and alerte.niveau != EXCEPTIONNEL:
        return 0
    texte, region = texte_canal(alerte), region_de(regle.institution)
    cle = f"{alerte.phenomene}:{alerte.cle}:{alerte.niveau}"
    lancees = 0
    for protocole, actif in (("MESHCORE", moyens.meshcore), ("MESHTASTIC", moyens.meshtastic)):
        if not actif:
            continue
        for canal in canaux(moyens, protocole):
            canal = normaliser_canal(protocole, canal)
            if canal and lancer(protocole, canal, cle, texte, region, regle.environment, alerte=alerte,
                                institution=regle.institution):
                lancees += 1
    return lancees


def essai(institution, environment, protocole=None):
    """« Envoyer un essai » : un message marqué ESSAI sur chaque canal choisi. Rend les diffusions."""
    moyens = moyens_de(institution, environment)
    region = region_de(institution)
    maintenant = timezone.localtime()
    texte = _ascii(f"ESSAI Assista-Crise {maintenant:%d/%m %Hh%M} : diffusion des alertes de "
                   f"{institution.nom}. Aucune action.")[:LONGUEUR_CANAL]
    faites = []
    for p in ([protocole] if protocole else ["MESHCORE", "MESHTASTIC"]):
        for canal in canaux(moyens, p):
            canal = normaliser_canal(p, canal)
            if not canal:
                continue
            d = lancer(p, canal, f"essai:{institution.pk}:{maintenant:%Y%m%d%H%M%S}", texte, region, environment,
                       institution=institution, essai=True)
            if d is not None:
                faites.append(d)
    return faites


# ── Entendu, sinon réémis ─────────────────────────────────────────────────────

def _entendue(diffusion):
    from .models import DirectionMessageMesh, MessageCanalMeshCore, MessageCanalMeshtastic

    if diffusion.protocole == "MESHCORE":
        return MessageCanalMeshCore.objects.filter(pk__in=diffusion.messages, echo_le__isnull=False).exists()
    envoyes = list(MessageCanalMeshtastic.objects.filter(pk__in=diffusion.messages).select_related("canal"))
    if not envoyes:
        return False
    emetteurs = {str(m.compagnon_id) for m in envoyes}
    extrait = diffusion.texte[:30]
    for m in MessageCanalMeshtastic.objects.filter(
            canal=envoyes[0].canal, direction=DirectionMessageMesh.ENTRANT,
            date_creation__gte=diffusion.date_creation).select_related("compagnon")[:200]:
        if extrait in (m.contenu or "") and str(m.compagnon_id) not in emetteurs:
            return True
    return False


def verifier(diffusion_id):
    """Une minute après une émission : entendue, ou la passerelle suivante réémet."""
    from .models import DiffusionAlerteRadio, MessageCanalMeshCore, MessageCanalMeshtastic, StatutMessageMesh

    diffusion = DiffusionAlerteRadio.objects.filter(pk=diffusion_id).first()
    if diffusion is None or diffusion.statut != DiffusionAlerteRadio.EN_COURS:
        return None
    if _entendue(diffusion):
        diffusion.statut, diffusion.entendue_le = DiffusionAlerteRadio.ENTENDUE, timezone.now()
        diffusion.save(update_fields=["statut", "entendue_le"])
        return diffusion.statut
    # Le message précédent, s'il n'est pas parti, ne part plus : la suivante le remplace.
    modele = MessageCanalMeshCore if diffusion.protocole == "MESHCORE" else MessageCanalMeshtastic
    modele.objects.filter(pk__in=diffusion.messages, statut=StatutMessageMesh.EN_ATTENTE).update(
        statut=StatutMessageMesh.ECHEC, erreur="Non entendu en une minute : réémis par une autre passerelle.")
    deja = {p["id"] for p in diffusion.passerelles}
    institution = diffusion.alerte.institution if diffusion.alerte_id else None
    suivantes = [c for c in passerelles(diffusion.region_code, diffusion.protocole, diffusion.environment, institution)
                 if str(c.pk) not in deja]
    if not suivantes:
        diffusion.statut = DiffusionAlerteRadio.NON_CONFIRMEE
        diffusion.save(update_fields=["statut"])
        return diffusion.statut
    _emettre(diffusion, suivantes[0])
    _programmer(diffusion)
    return "REEMISE"


def diffusion_en_dict(d):
    return {"id": str(d.id), "protocole": d.protocole, "canal": d.canal, "statut": d.statut, "essai": d.essai,
            "texte": d.texte, "passerelles": d.passerelles, "date": d.date_creation.isoformat(),
            "entendue_le": d.entendue_le.isoformat() if d.entendue_le else None}
