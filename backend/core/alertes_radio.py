"""Les alertes automatiques sur les canaux radio (18/12/2026, demande de Sylvain).

**Ce qui part.** Une alerte d'une structure qui l'a choisi (`MoyensAlerteRadio`, section
« Moyens d'alerte » de la page des alertes) part sur les canaux de sa région et de son
département : MeshCore `#fr-naq` et `#gironde`, Meshtastic `Gironde` (le canal départemental des
nœuds). Par défaut seulement les alertes exceptionnelles ; tout se règle par structure.

**Un seul message par canal et par événement** (`DiffusionAlerteRadio`) : vingt communes de
Gironde alertées du même orage ne font qu'un message sur `#gironde`.

**Les canaux.** Un catalogue par région (`CanalAlerte`, page admin « Canaux d'alerte radio ») :
canaux publics (`#nom`, clé dérivée du nom) ou privés (clé collée), proposés par défaut ou non,
par département. Une structure y choisit les siens et peut en créer de propres.

**Par quelle passerelle.** Celles réglées pour le canal (`PasserelleAlerte.canal`) : celles de la
structure si elle les a choisies pour ses alertes, sinon celles de l'administrateur ; puis, si le
canal l'accepte (`repli`), celles de la région dans l'ordre (une structure peut y ajouter la
sienne en secours) ; à défaut, une passerelle connectée.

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
#: Sans autre passerelle, le message reste en file et la diffusion est revue à ce rythme, pendant
#: au plus ATTENTE_MAX (23/12/2026) : une alerte doit plutôt partir tard que pas du tout.
REVERIFICATION_S = 300
ATTENTE_MAX = __import__("datetime").timedelta(hours=12)
LONGUEUR_CANAL = 150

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


def departement_code_de(institution):
    departement = _departement(institution)
    return departement.code if departement else ""


# ── Les canaux ────────────────────────────────────────────────────────────────

def catalogue(region_code, environment, protocole=None):
    """Les canaux de la région réglés par l'administrateur (actifs ou non)."""
    from .models import CanalAlerte

    qs = CanalAlerte.objects.filter(institution__isnull=True, region_code=region_code, environment=environment)
    return qs.filter(protocole=protocole) if protocole else qs


def canaux_proposes(institution, environment, protocole=None):
    """Ce qu'une structure peut choisir : le catalogue de sa région (actif) et ses propres canaux."""
    from django.db.models import Q

    from .models import CanalAlerte

    qs = CanalAlerte.objects.filter(environment=environment, actif=True).filter(
        Q(institution__isnull=True, region_code=region_de(institution)) | Q(institution=institution))
    return qs.filter(protocole=protocole) if protocole else qs


def canaux_par_defaut(institution, environment, protocole=None):
    """Région et département de la structure (`#fr-naq`, `#gironde` ; `Gironde`), plus ses
    propres canaux."""
    from django.db.models import Q

    departement = departement_code_de(institution)
    return canaux_proposes(institution, environment, protocole).filter(par_defaut=True).filter(
        Q(institution=institution) | Q(departement_code="") | Q(departement_code=departement))


def radios_de(institution, environment, protocole):
    """Les passerelles de la structure : les siennes et celles que tient un de ses satellites."""
    from django.db.models import Q

    modele = _modele(protocole)
    qs = modele.objects.filter(environment=environment, actif=True)
    if protocole == "MESHCORE":
        return qs.filter(Q(institution=institution) | Q(satellite__institution=institution)).distinct()
    return qs.filter(institution=institution)


def _canal_general(canal_radio):
    """Un canal d'usage général (ni d'équipe, ni de crise)."""
    return canal_radio.equipe_id is None and canal_radio.crise_id is None and canal_radio.actif


def importer_canaux_des_radios(institution, environment):
    """Le catalogue de la structure se nourrit des canaux installés sur ses passerelles : chacun
    devient un canal d'alerte de la structure (non proposé par défaut), relié au canal de la radio
    dont il garde la clé. Les canaux généralistes du catalogue régional ne sont pas doublés."""
    from .models import CanalAlerte, CanalMeshtastic, ProvisionCanalMeshCore

    region = region_de(institution)
    generaux = {(c.protocole, c.nom.lower()) for c in catalogue(region, environment)}
    existants = {(c.protocole, c.nom.lower()): c for c in CanalAlerte.objects.filter(
        institution=institution, environment=environment)}
    vus = []
    radios_mc = list(radios_de(institution, environment, "MESHCORE"))
    for prov in ProvisionCanalMeshCore.objects.filter(compagnon__in=radios_mc).select_related("canal"):
        if _canal_general(prov.canal) and prov.canal.environment == environment:
            vus.append(("MESHCORE", prov.canal))
    radios_mt = list(radios_de(institution, environment, "MESHTASTIC"))
    for c in CanalMeshtastic.objects.filter(environment=environment, compagnon__in=radios_mt):
        if _canal_general(c):
            vus.append(("MESHTASTIC", c))
    crees = 0
    for protocole, canal_radio in vus:
        nom = canal_radio.nom[:40]
        cle = (protocole, nom.lower())
        champ = "canal_meshcore" if protocole == "MESHCORE" else "canal_meshtastic"
        if cle in generaux:
            continue
        if cle in existants:
            ca = existants[cle]
            if getattr(ca, champ + "_id") is None and not ca.cle_hex:
                setattr(ca, champ, canal_radio)
                ca.save(update_fields=[champ])
            continue
        existants[cle] = CanalAlerte.objects.create(
            environment=environment, protocole=protocole, nom=nom, region_code=region, institution=institution,
            description="Installé sur vos passerelles", par_defaut=False, **{champ: canal_radio})
        crees += 1
    return crees


def _cle_de(canal_radio, protocole):
    return ((canal_radio.cle_partagee_hex if protocole == "MESHCORE" else canal_radio.psk_hex) or "").lower()


def radios_ou_installe(canal, institution, environment):
    """Les passerelles de la structure où ce canal est installé (même nom, même clé)."""
    from .models import CanalMeshtastic, ProvisionCanalMeshCore

    if institution is None:
        return []
    radios = list(radios_de(institution, environment, canal.protocole))
    if canal.protocole == "MESHCORE":
        cle = cle_meshcore(canal)
        trouvees = [p.compagnon for p in ProvisionCanalMeshCore.objects.filter(
            compagnon__in=radios, canal__nom__iexact=canal.nom).select_related("canal", "compagnon")
            if _cle_de(p.canal, "MESHCORE") == cle]
    else:
        cle = cle_meshtastic(canal)
        trouvees = [c.compagnon for c in CanalMeshtastic.objects.filter(
            environment=environment, compagnon__in=radios, nom__iexact=canal.nom).select_related("compagnon")
            if _cle_de(c, "MESHTASTIC") == cle]
    uniques = []
    for r in trouvees:
        if r not in uniques:
            uniques.append(r)
    return uniques


def cle_meshcore(canal):
    from .models import CanalMeshCore

    if canal.canal_meshcore_id:
        return _cle_de(canal.canal_meshcore, "MESHCORE")
    return (canal.cle_hex or CanalMeshCore.derive_cle_publique(canal.nom)).lower()


def cle_meshtastic(canal):
    if canal.canal_meshtastic_id:
        return _cle_de(canal.canal_meshtastic, "MESHTASTIC")
    return (canal.cle_hex or PSK_PAR_DEFAUT).lower()


def moyens_de(institution, environment):
    """Les réglages de la structure (une ligne non enregistrée si elle n'en a pas)."""
    from .models import MoyensAlerteRadio

    return (MoyensAlerteRadio.objects.filter(institution=institution, environment=environment).first()
            or MoyensAlerteRadio(institution=institution, environment=environment))


def canaux(moyens, protocole):
    """Les canaux où partent les alertes de la structure, pour un protocole."""
    if moyens.pk and moyens.canaux_choisis:
        return list(moyens.canaux.filter(protocole=protocole, actif=True))
    return list(canaux_par_defaut(moyens.institution, moyens.environment, protocole))


def normaliser_canal(protocole, nom, prive=False):
    """MeshCore public : `#nom` en minuscules ; privé : le nom tel quel. Meshtastic : 11 octets."""
    nom = (nom or "").strip()
    if not nom:
        return ""
    if protocole == "MESHCORE":
        if prive:
            return nom.lstrip("#")[:30]
        return "#" + slug_canal(nom.lstrip("#"))[:30]
    return _ascii(nom)[:11]   # Meshtastic : 11 octets au plus pour un nom de canal


def lire_cle(protocole, texte):
    """La clé d'un canal privé, collée en hexadécimal ou en base64 (comme l'affichent les
    applications) -> hexadécimal. Vide = canal public. ValueError si illisible."""
    import base64
    import binascii

    texte = re.sub(r"\s+", "", texte or "")
    if not texte:
        return ""
    octets = None
    if re.fullmatch(r"(?:[0-9a-fA-F]{2})+", texte):
        octets = bytes.fromhex(texte)
    else:
        try:
            octets = base64.b64decode(texte + "=" * (-len(texte) % 4), validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("Clé illisible : hexadécimal ou base64.")
    tailles = (16,) if protocole == "MESHCORE" else (1, 16, 32)
    if len(octets) not in tailles:
        raise ValueError("Clé de 16 octets attendue." if protocole == "MESHCORE"
                         else "Clé de 1, 16 ou 32 octets attendue.")
    return octets.hex()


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


def _chaine(qs):
    ordre = []
    for p in qs.select_related("compagnon_meshcore", "compagnon_meshtastic").order_by("ordre", "date_creation"):
        c = p.compagnon
        if c is not None and c.actif and c not in ordre:
            ordre.append(c)
    return ordre


def passerelles_reglees(canal, institution, environment):
    """Les passerelles réglées pour ce canal : celles de la structure si elle en a choisi, sinon
    celles de l'administrateur. Rend (liste, "STRUCTURE" | "REGION" | None)."""
    from .models import PasserelleAlerte

    base = PasserelleAlerte.objects.filter(canal=canal, actif=True, environment=environment)
    if institution is not None:
        siennes = _chaine(base.filter(institution=institution))
        if siennes:
            return siennes, "STRUCTURE"
    reglees = _chaine(base.filter(institution__isnull=True))
    return reglees, ("REGION" if reglees else None)


def chaine(region_code, protocole, environment, institution=None, canal=None):
    """Les passerelles qui émettront, dans l'ordre, avec la raison de chacune : [(radio, origine)].

    1. celles réglées pour le canal (« STRUCTURE » : choisies par la structure pour ses alertes,
       sinon « CANAL » : par l'administrateur) ; si le canal refuse le repli, rien d'autre ;
    2. « REGION » : la chaîne de la région (avec les radios de secours des structures) ;
    3. « INSTALLE » : les radios de la structure où le canal est installé (en tête, avant la
       région, pour un canal propre à la structure) ;
    4. « REPLI » : les autres passerelles connectées, de la structure ou sans structure.

    La chaîne de la région passe avant les radios de la structure (19/12/2026) : elle est réglée
    par l'administrateur, passerelle la mieux relayée d'abord (SH5, relayée par SH2). Une radio
    isolée de la structure (SH3, à 89 km, seule dans sa zone) ne doit pas émettre en premier :
    elle n'émet qu'ensuite, si elle n'a pas entendu le message (voir `verifier`)."""
    from .models import PasserelleAlerte
    from .relais_navigateur import emetteurs

    ordre = []

    def ajouter(radios, origine):
        for c in radios:
            if all(c != o for o, _ in ordre):
                ordre.append((c, origine))

    if canal is not None:
        reglees, qui = passerelles_reglees(canal, institution, environment)
        ajouter(reglees, "STRUCTURE" if qui == "STRUCTURE" else "CANAL")
        if reglees and not canal.repli:
            return ordre
    # Le canal propre d'une structure (le sien, souvent privé) part d'abord par ses radios.
    propre = canal is not None and canal.institution_id is not None
    if propre:
        ajouter(radios_ou_installe(canal, institution, environment), "INSTALLE")
    region = PasserelleAlerte.objects.filter(region_code=region_code, protocole=protocole, actif=True,
                                             environment=environment, canal__isnull=True)
    ajouter(_chaine(region.filter(institution__isnull=True)), "REGION")
    if institution is not None:
        ajouter(_chaine(region.filter(institution=institution)), "REGION")
    if canal is not None and not propre:
        ajouter(radios_ou_installe(canal, institution, environment), "INSTALLE")
    modele = _modele(protocole)
    actifs = emetteurs(modele.objects.filter(actif=True, environment=environment))
    deja = [o for o, _ in ordre]
    repli = [c for c in actifs if getattr(c, "dernier_etat", "") == "CONNECTE" and c not in deja
             and (c.institution_id is None or (institution is not None and c.institution_id == institution.pk))]
    repli.sort(key=lambda c: (not (institution is not None and c.institution_id == institution.pk),
                              not getattr(c, "principal", False), str(c.pk)))
    ajouter(repli, "REPLI")
    return ordre


def passerelles(region_code, protocole, environment, institution=None, canal=None):
    """Les passerelles qui émettront, dans l'ordre (voir `chaine`)."""
    return [c for c, _ in chaine(region_code, protocole, environment, institution, canal)]


def _canal_meshcore(nom, environment, cle_hex=""):
    """Le canal MeshCore de ce nom et de cette clé, créé au besoin. Les clés sont chiffrées en
    base : comparées ici, jamais dans la requête."""
    from .models import CanalMeshCore

    cle = (cle_hex or CanalMeshCore.derive_cle_publique(nom)).lower()
    for canal in CanalMeshCore.objects.filter(nom__iexact=nom, equipe__isnull=True, crise__isnull=True,
                                              environment=environment).order_by("institution", "date_creation"):
        if _cle_de(canal, "MESHCORE") == cle:
            return canal
    return CanalMeshCore.objects.create(nom=nom, environment=environment, cle_partagee_hex=cle)


def _canal_meshtastic(nom, environment, cle_hex=""):
    """Le canal Meshtastic de ce nom et de cette clé (la clé publique par défaut si aucune)."""
    from .models import CanalMeshtastic

    cle = (cle_hex or PSK_PAR_DEFAUT).lower()
    for canal in CanalMeshtastic.objects.filter(nom__iexact=nom, equipe__isnull=True, crise__isnull=True,
                                                environment=environment).order_by("institution", "date_creation"):
        if _cle_de(canal, "MESHTASTIC") == cle:
            return canal
    return CanalMeshtastic.objects.create(nom=nom, environment=environment, psk_hex=cle)


def canal_radio(canal, environment):
    """Le canal radio où émettre une alerte de ce canal d'alerte."""
    if canal.protocole == "MESHCORE":
        return canal.canal_meshcore or _canal_meshcore(canal.nom, environment, canal.cle_hex or "")
    return canal.canal_meshtastic or _canal_meshtastic(canal.nom, environment, canal.cle_hex or "")


def _emettre(diffusion, compagnon):
    from .models import DirectionMessageMesh, MessageCanalMeshCore, MessageCanalMeshtastic

    if diffusion.canal_alerte_id:
        radio = canal_radio(diffusion.canal_alerte, diffusion.environment)
    elif diffusion.protocole == "MESHCORE":
        radio = _canal_meshcore(diffusion.canal, diffusion.environment)
    else:
        radio = _canal_meshtastic(diffusion.canal, diffusion.environment)
    if diffusion.protocole == "MESHCORE":
        message = MessageCanalMeshCore.objects.create(
            canal=radio, compagnon=compagnon, region_radio=getattr(diffusion.canal_alerte, "region_radio", "") or "",
            direction=DirectionMessageMesh.SORTANT, contenu=diffusion.texte, environment=diffusion.environment)
    else:
        message = MessageCanalMeshtastic.objects.create(
            canal=radio, compagnon=compagnon,
            direction=DirectionMessageMesh.SORTANT, contenu=diffusion.texte, environment=diffusion.environment)
    diffusion.passerelles = [*diffusion.passerelles, {"id": str(compagnon.pk), "nom": compagnon.nom,
                                                      "le": timezone.now().isoformat()}]
    diffusion.messages = [*diffusion.messages, str(message.pk)]
    diffusion.save(update_fields=["passerelles", "messages"])
    return message


def _programmer(diffusion, delai=DELAI_CONFIRMATION_S):
    from .tasks import verifier_diffusion_alerte_radio_task

    try:
        transaction.on_commit(lambda: verifier_diffusion_alerte_radio_task.apply_async(
            args=[str(diffusion.pk)], countdown=delai))
    except Exception:
        logger.exception("Alerte radio : vérification non programmée (diffusion %s).", diffusion.pk)


def lancer(canal, cle, texte, region_code, environment, *, alerte=None, institution=None, essai=False,
           compagnon=None):
    """Une diffusion sur un canal (CanalAlerte) ; rien si ce canal a déjà eu cet événement. Rend
    la diffusion créée, ou None. `compagnon` : émettre par cette passerelle-là (essai)."""
    from .models import DiffusionAlerteRadio

    try:
        with transaction.atomic():
            diffusion = DiffusionAlerteRadio.objects.create(
                protocole=canal.protocole, canal=canal.nom, canal_alerte=canal, cle=cle[:160], texte=texte,
                region_code=region_code or "", alerte=alerte, institution=institution, essai=essai,
                environment=environment)
    except IntegrityError:
        return None
    candidates = ([compagnon] if compagnon is not None else
                  passerelles(region_code, canal.protocole, environment, institution, canal))
    if not candidates:
        diffusion.statut = DiffusionAlerteRadio.NON_CONFIRMEE
        diffusion.save(update_fields=["statut"])
        logger.warning("Alerte radio : aucune passerelle %s pour %s (région %s).", canal.protocole, canal.nom,
                       region_code)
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
            if lancer(canal, cle, texte, region, regle.environment, alerte=alerte, institution=regle.institution):
                lancees += 1
    return lancees


def texte_essai(institution):
    maintenant = timezone.localtime()
    return _ascii(f"ESSAI Assista-Crise {maintenant:%d/%m %Hh%M} : diffusion des alertes de "
                  f"{institution.nom}. Aucune action.")[:LONGUEUR_CANAL]


def essai(institution, environment, protocole=None, canal=None, compagnon=None):
    """« Envoyer un essai » : un message marqué ESSAI sur chaque canal choisi (ou sur un seul,
    éventuellement par une passerelle précise). Rend les diffusions."""
    moyens = moyens_de(institution, environment)
    region = region_de(institution)
    texte = texte_essai(institution)
    maintenant = timezone.localtime()
    if canal is not None:
        liste = [canal]
    else:
        liste = [c for p in ([protocole] if protocole else ["MESHCORE", "MESHTASTIC"]) for c in canaux(moyens, p)]
    faites = []
    for c in liste:
        d = lancer(c, f"essai:{institution.pk}:{maintenant:%Y%m%d%H%M%S%f}", texte, region, environment,
                   institution=institution, essai=True, compagnon=compagnon)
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


def _a_entendu(diffusion, compagnon):
    """Cette passerelle a-t-elle reçu elle-même le message ? MeshCore : l'écho d'un de nos
    paquets entendu par sa radio (`echo_entendu_par`, core/echos_meshcore.py). Meshtastic : le
    message reçu sur sa radio."""
    from .models import DirectionMessageMesh, MessageCanalMeshCore, MessageCanalMeshtastic

    if diffusion.protocole == "MESHCORE":
        prefixe = (getattr(compagnon, "pubkey_hex", "") or "").lower()[:16]
        if len(prefixe) < 16:
            return False
        return any(prefixe in (entendu or []) for entendu in MessageCanalMeshCore.objects.filter(
            pk__in=diffusion.messages).values_list("echo_entendu_par", flat=True))
    envoyes = list(MessageCanalMeshtastic.objects.filter(pk__in=diffusion.messages).select_related("canal"))
    if not envoyes:
        return False
    extrait = diffusion.texte[:30]
    return any(extrait in (m.contenu or "") for m in MessageCanalMeshtastic.objects.filter(
        canal=envoyes[0].canal, compagnon=compagnon, direction=DirectionMessageMesh.ENTRANT,
        date_creation__gte=diffusion.date_creation)[:200])


def verifier(diffusion_id):
    """Une minute après une émission, la passerelle suivante de la chaîne réémet si ELLE-MÊME
    n'a pas reçu le message (19/12/2026) : une radio seule dans sa zone (SH3) le répète pour sa
    zone, une radio qui l'a déjà reçu se tait. Ainsi de suite jusqu'au bout de la chaîne ;
    la diffusion est alors « entendue » si un écho est revenu, sinon « non confirmée »."""
    from .models import DiffusionAlerteRadio, MessageCanalMeshCore, MessageCanalMeshtastic, StatutMessageMesh

    diffusion = DiffusionAlerteRadio.objects.filter(pk=diffusion_id).first()
    if diffusion is None or diffusion.statut != DiffusionAlerteRadio.EN_COURS:
        return None
    champs = []
    if diffusion.entendue_le is None and _entendue(diffusion):
        diffusion.entendue_le = timezone.now()
        champs.append("entendue_le")
    modele = MessageCanalMeshCore if diffusion.protocole == "MESHCORE" else MessageCanalMeshtastic
    en_attente = modele.objects.filter(pk__in=diffusion.messages, statut=StatutMessageMesh.EN_ATTENTE)
    deja = {p["id"] for p in diffusion.passerelles}
    institution = diffusion.institution or (diffusion.alerte.institution if diffusion.alerte_id else None)
    for suivante in passerelles(diffusion.region_code, diffusion.protocole, diffusion.environment, institution,
                                diffusion.canal_alerte):
        if str(suivante.pk) in deja:
            continue
        if _a_entendu(diffusion, suivante):
            diffusion.passerelles = [*diffusion.passerelles, {
                "id": str(suivante.pk), "nom": suivante.nom, "le": timezone.now().isoformat(), "a_entendu": True}]
            champs.append("passerelles")
            continue
        if champs:
            diffusion.save(update_fields=sorted(set(champs)))
        # Le message précédent, s'il n'est pas parti en une minute, ne part plus : une autre
        # passerelle prend le relais.
        en_attente.update(statut=StatutMessageMesh.ECHEC,
                          erreur="Pas parti en une minute : la passerelle suivante prend le relais.")
        _emettre(diffusion, suivante)
        _programmer(diffusion)
        return "REEMISE"
    if en_attente.exists():
        # Plus d'autre passerelle (23/12/2026) : l'alerte était abandonnée au bout d'une minute,
        # même si la seule passerelle revenait 70 secondes après. Elle reste en file, sauf si
        # elle a déjà été entendue.
        if diffusion.entendue_le is None and timezone.now() - diffusion.date_creation < ATTENTE_MAX:
            if champs:
                diffusion.save(update_fields=sorted(set(champs)))
            _programmer(diffusion, REVERIFICATION_S)
            return "EN_ATTENTE"
        en_attente.update(statut=StatutMessageMesh.ECHEC,
                          erreur="Déjà entendu sur le réseau." if diffusion.entendue_le
                          else "Aucune passerelle n'a relevé ce message en 12 heures.")
    diffusion.statut = DiffusionAlerteRadio.ENTENDUE if diffusion.entendue_le else DiffusionAlerteRadio.NON_CONFIRMEE
    diffusion.save(update_fields=sorted({"statut", *champs}))
    return diffusion.statut


def diffusion_en_dict(d):
    return {"id": str(d.id), "protocole": d.protocole, "canal": d.canal, "canal_id": str(d.canal_alerte_id or "") or None,
            "statut": d.statut, "essai": d.essai,
            "texte": d.texte, "passerelles": d.passerelles, "date": d.date_creation.isoformat(),
            "entendue_le": d.entendue_le.isoformat() if d.entendue_le else None}
