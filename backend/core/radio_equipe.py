"""Canal radio et indicatif de chaque équipe (25/11/2026).

Demande de Sylvain : « chaque équipe doit avoir son canal d'équipe, son indicatif, créé par
défaut » ; « les canaux d'équipes doivent pouvoir être personnalisés (les ADRASEC ont souvent
déjà leurs canaux) », avec leur propre clé, ou en reprenant un canal déjà installé sur la
passerelle de l'entité.

- **Indicatif** : proposé depuis le nom à la création, unique dans l'environnement.
- **Canal par défaut** (règle du 03/12/2026) : `#ac-<dép>-<indicatif>` en MeshCore,
  `ac<dép><indicatif>` en Meshtastic, **clé tirée du nom** (SHA-256 de « #nom », 16 octets),
  chiffrée au repos quand même. Choix de Sylvain : « ça permet de s'ouvrir à d'autres dans
  l'urgence » ; qui connaît le nom rejoint le canal. Rien de personnel ne passe donc dessus.
  (Avant le 03/12 : `AC-<INDICATIF>` à clé aléatoire, converti par `assurer_canaux`.) Il vit sur les radios des membres (l'application
  l'installe) ; il ne prend **pas** d'emplacement sur les radios des passerelles
  (`sur_passerelle` faux), qui le lisent en décodage logiciel.
- **Personnalisé** : nom choisi, clé de la structure (`cle_fournie`, jamais régénérée par la
  plateforme) ou générée ; ou **repris** d'une passerelle de l'institution de l'équipe.

La clé ne sort que vers les radios des membres (`canaux_pour_membre`) et les ponts ; jamais dans
la liste des équipes ni dans un journal. Les noms de canaux et les indicatifs sont publics par
nature (ils passent en clair sur l'air) : on peut filtrer dessus en SQL.
"""
import base64
import hashlib
import re
import secrets
import unicodedata

from django.db import transaction

MESHTASTIC = "MESHTASTIC"
MESHCORE = "MESHCORE"
PROTOCOLES = (MESHTASTIC, MESHCORE)
NOM_MESHTASTIC_MAX = 11   # octets, limite du firmware (ChannelSettings.name)
NOM_MESHCORE_MAX = 31


class CanalInvalide(ValueError):
    """Saisie refusée : le message est montré tel quel à l'utilisateur."""


# ══ Indicatif ═════════════════════════════════════════════════════════════════

def indicatifs_pris(equipe):
    from .models import Team
    from .routage_canaux import ADRESSES_CELLULE

    pris = {(i or "").upper() for i in Team.objects.filter(environment=equipe.environment)
            .exclude(pk=equipe.pk).exclude(indicatif="").values_list("indicatif", flat=True)}
    return pris | ADRESSES_CELLULE


def equipe_de_l_indicatif(equipe, indicatif):
    """L'autre équipe de l'environnement qui porte déjà cet indicatif, ou None."""
    from .models import Team

    if not indicatif:
        return None
    return Team.objects.filter(environment=equipe.environment, indicatif__iexact=indicatif).exclude(pk=equipe.pk).first()


def assurer_indicatif(equipe):
    """Donne un indicatif à l'équipe qui n'en a pas (sans repasser par save : pas de signal)."""
    from .models import Team
    from .routage_canaux import proposer_indicatif

    if equipe.indicatif:
        return equipe.indicatif
    equipe.indicatif = proposer_indicatif(equipe.name, indicatifs_pris(equipe))
    Team.objects.filter(pk=equipe.pk).update(indicatif=equipe.indicatif)
    return equipe.indicatif


# ══ Canal par défaut ══════════════════════════════════════════════════════════

def _nom_radio(nom, maximum):
    ascii_ = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode()
    compact = "".join(ch for ch in ascii_ if ch.isalnum() or ch in "-_")
    return compact[:maximum]


def departement_de(equipe):
    """Le département de l'équipe (celui de son institution), en minuscules ; « fr » à défaut."""
    institution = getattr(equipe, "institution", None)
    dep = ((getattr(institution, "departement_code", None) or "") if institution else "").strip()
    if not dep and institution is not None and getattr(institution, "commune_code", None):
        code = institution.commune_code.strip()
        from .territoires import departement_de_commune
        dep = departement_de_commune(code) or ""
    return re.sub(r"[^0-9a-z]", "", dep.lower()) or "fr"


def nom_par_defaut(equipe, protocole=MESHCORE):
    """Nom du canal par défaut (03/12/2026, décision de Sylvain) : `#ac-<dép>-<indicatif>` en
    MeshCore (31 octets au plus), `ac<dép><indicatif>` en Meshtastic (11 octets au plus). Le nom
    suffit pour rejoindre le canal : sa clé en est tirée (`cle_tiree_du_nom`)."""
    indicatif = _nom_radio((equipe.indicatif or "eq").lower(), NOM_MESHCORE_MAX).lower() or "eq"
    dep = departement_de(equipe)
    if protocole == MESHTASTIC:
        return _nom_radio(f"ac{dep}{indicatif.replace('-', '').replace('_', '')}", NOM_MESHTASTIC_MAX).lower()
    return f"#ac-{dep}-{indicatif}"[:NOM_MESHCORE_MAX]


def est_ouvert(canal):
    """Vrai si la clé du canal se déduit de son nom : lisible par qui connaît le nom."""
    if canal is None:
        return False
    k = (cle(canal) or "").lower()
    nom = canal.nom or ""
    return bool(k) and k in {cle_tiree_du_nom(nom), hashlib.sha256(nom.encode("utf-8")).hexdigest()[:32]}


def cle_tiree_du_nom(nom):
    """La clé d'un canal ouvert (03/12/2026) : les 16 premiers octets du SHA-256 de « #nom »,
    comme un canal `#nom` MeshCore (le firmware et CoreScope font de même). Même règle pour
    Meshtastic (option a de Sylvain) : qui connaît le nom rejoint le canal, sans clé à transmettre.
    Ces canaux sont donc lisibles par tous ceux qui connaissent le nom : rien de personnel dessus."""
    return hashlib.sha256(("#" + (nom or "").lstrip("#")).encode("utf-8")).hexdigest()[:32]


def modele(protocole):
    from .models import CanalMeshCore, CanalMeshtastic

    if protocole == MESHTASTIC:
        return CanalMeshtastic
    if protocole == MESHCORE:
        return CanalMeshCore
    raise CanalInvalide("Protocole inconnu : MESHTASTIC ou MESHCORE.")


def canal_de(equipe, protocole):
    from django.core.exceptions import ObjectDoesNotExist

    try:
        return getattr(equipe, "canal_meshtastic" if protocole == MESHTASTIC else "canal_meshcore")
    except ObjectDoesNotExist:
        return None


def cle(canal):
    """La clé du canal en hexadécimal, quel que soit le protocole."""
    from .models import CanalMeshtastic

    return (canal.psk_hex if isinstance(canal, CanalMeshtastic) else canal.cle_partagee_hex) or ""


def _champ_cle(protocole):
    return "psk_hex" if protocole == MESHTASTIC else "cle_partagee_hex"


def _creer_par_defaut(equipe, protocole):
    nom = nom_par_defaut(equipe, protocole)
    champs = dict(equipe=equipe, institution=equipe.institution, nom=nom,
                  actif=equipe.actif, environment=equipe.environment)
    champs[_champ_cle(protocole)] = cle_tiree_du_nom(nom)
    return modele(protocole).objects.create(**champs)


def assurer_canaux(equipe):
    """Crée les canaux manquants ; un canal par défaut suit l'indicatif, le département et l'état
    de l'équipe, et sa clé suit son nom (03/12/2026 : ancien `AC-INDICATIF` à clé aléatoire
    converti à la première occasion)."""
    for protocole in PROTOCOLES:
        canal = canal_de(equipe, protocole)
        if canal is None:
            _creer_par_defaut(equipe, protocole)
            continue
        if canal.personnalise:
            continue
        maj = {}
        nom = nom_par_defaut(equipe, protocole)
        if canal.nom != nom:
            maj["nom"] = nom
        if cle(canal) != cle_tiree_du_nom(nom):
            maj[_champ_cle(protocole)] = cle_tiree_du_nom(nom)
        if canal.actif != equipe.actif:
            maj["actif"] = equipe.actif
        if maj:
            if protocole == MESHCORE and (_champ_cle(protocole) in maj or "nom" in maj):
                _retirer_des_passerelles(canal)
            # Pas d'update() sur une clé chiffrée : on passe par save (le champ chiffre).
            for k, v in maj.items():
                setattr(canal, k, v)
            canal.save(update_fields=list(maj))


def equipe_enregistree(sender, instance, raw=False, **kwargs):
    """Signal post_save de Team : indicatif et canaux par défaut, dès la création."""
    from django.conf import settings

    if raw or not getattr(settings, "CANAUX_EQUIPE_AUTO", True):
        return
    try:
        with transaction.atomic():
            assurer_indicatif(instance)
            assurer_canaux(instance)
    except Exception:   # ne jamais empêcher l'enregistrement d'une équipe
        import logging
        logging.getLogger(__name__).exception("Canal radio de l'équipe %s non créé", instance.pk)


# ══ Clés saisies ══════════════════════════════════════════════════════════════

def _varint(donnees, i):
    valeur, decalage = 0, 0
    while True:
        if i >= len(donnees):
            raise CanalInvalide("Lien de canal Meshtastic illisible.")
        octet = donnees[i]
        i += 1
        valeur |= (octet & 0x7F) << decalage
        if not octet & 0x80:
            return valeur, i
        decalage += 7


def _champs_protobuf(donnees):
    """(numéro, valeur) des champs d'un message protobuf : varints et octets seulement."""
    i = 0
    while i < len(donnees):
        entete, i = _varint(donnees, i)
        numero, genre = entete >> 3, entete & 7
        if genre == 0:
            valeur, i = _varint(donnees, i)
        elif genre == 2:
            longueur, i = _varint(donnees, i)
            valeur, i = donnees[i:i + longueur], i + longueur
        elif genre == 5:
            valeur, i = donnees[i:i + 4], i + 4
        elif genre == 1:
            valeur, i = donnees[i:i + 8], i + 8
        else:
            raise CanalInvalide("Lien de canal Meshtastic illisible.")
        yield numero, valeur


def _b64(texte):
    texte = texte.strip().replace("-", "+").replace("_", "/")
    texte += "=" * (-len(texte) % 4)
    try:
        return base64.b64decode(texte, validate=True)
    except Exception:
        raise CanalInvalide("Clé illisible : base64, hexadécimal ou lien de canal Meshtastic.")


def lire_lien_meshtastic(lien):
    """Lien « https://meshtastic.org/e/#… » (ChannelSet) → [(nom, clé en octets)]."""
    fragment = lien.split("#", 1)[1] if "#" in lien else lien
    canaux = []
    for numero, valeur in _champs_protobuf(_b64(fragment)):
        if numero == 1 and isinstance(valeur, (bytes, bytearray)):   # ChannelSettings
            nom, psk = "", b""
            for n, v in _champs_protobuf(bytes(valeur)):
                if n == 2:
                    psk = bytes(v)
                elif n == 3:
                    nom = bytes(v).decode("utf-8", "replace")
            canaux.append((nom, psk))
    if not canaux:
        raise CanalInvalide("Ce lien ne contient aucun canal Meshtastic.")
    return canaux


def lire_cle(protocole, texte, *, en_clair=False):
    """Clé saisie (hexadécimal, base64, ou lien Meshtastic) → (hex, nom du lien ou None)."""
    texte = (texte or "").strip()
    nom_lien = None
    if "meshtastic.org/e/" in texte or texte.startswith("#") and protocole == MESHTASTIC:
        nom_lien, octets = lire_lien_meshtastic(texte)[0]
    elif re.fullmatch(r"(?:[0-9a-fA-F]{2})+", texte) and len(texte) in (32, 64):
        octets = bytes.fromhex(texte)
    else:
        octets = _b64(texte)
    if protocole == MESHTASTIC:
        if len(octets) in (16, 32):
            pass
        elif len(octets) <= 1:
            if not en_clair:
                raise CanalInvalide("Cette clé est la clé publique par défaut : le canal serait lisible par "
                                    "tous. Cochez « canal en clair » si c'est voulu.")
        else:
            raise CanalInvalide("Une clé Meshtastic fait 16 ou 32 octets (24 ou 44 caractères en base64).")
    elif len(octets) != 16:
        raise CanalInvalide("Une clé MeshCore fait 16 octets (32 caractères hexadécimaux).")
    return octets.hex(), nom_lien


def empreinte(cle_hex):
    """Empreinte courte d'une clé, pour vérifier qu'elle concorde sans la montrer."""
    if not cle_hex:
        return ""
    return hashlib.sha256(bytes.fromhex(cle_hex) if re.fullmatch(r"[0-9a-fA-F]*", cle_hex) else cle_hex.encode()).hexdigest()[:8].upper()


def version(canal):
    return hashlib.sha256(f"{canal.nom}|{cle(canal)}".encode()).hexdigest()[:12] if canal else ""


# ══ Personnaliser, reprendre, revenir au défaut ═══════════════════════════════

def _normaliser(nom):
    return (nom or "").strip().lstrip("#").lower()


def _verifier_nom_libre(equipe, protocole, nom, exclure=None):
    for autre in modele(protocole).objects.filter(environment=equipe.environment, actif=True,
                                                  equipe__isnull=False, nom__iendswith=_normaliser(nom)):
        if _normaliser(autre.nom) == _normaliser(nom) and autre.pk != getattr(exclure, "pk", None) \
                and autre.equipe_id != equipe.pk:
            raise CanalInvalide(f"Le canal « {autre.nom} » est déjà celui d'une autre équipe.")


def _nom_saisi(protocole, nom):
    nom = (nom or "").strip()
    if protocole == MESHTASTIC:
        propre = _nom_radio(nom, NOM_MESHTASTIC_MAX)
        if not propre:
            raise CanalInvalide("Nom de canal vide (lettres, chiffres, - et _ ; 11 caractères au plus).")
        if propre != nom:
            raise CanalInvalide(f"Sur Meshtastic, le nom doit tenir en 11 caractères sans espace ni accent "
                                f"(par exemple « {propre} »).")
        return propre
    if not nom or len(nom.encode("utf-8")) > NOM_MESHCORE_MAX:
        raise CanalInvalide("Nom de canal MeshCore : 1 à 31 caractères.")
    return nom


def _liberer(equipe, protocole, garder=None):
    """Retire à l'équipe son canal actuel : un canal repris est rendu à l'entité, un canal
    à elle est supprimé (sa clé ne sert plus à rien)."""
    canal = canal_de(equipe, protocole)
    if canal is None or canal == garder:
        return
    if canal.repris:
        type(canal).objects.filter(pk=canal.pk).update(equipe=None, personnalise=False, repris=False)
    else:
        canal.delete()
    _oublier_cache(equipe, protocole)


def _oublier_cache(equipe, protocole):
    champ = "canal_meshtastic" if protocole == MESHTASTIC else "canal_meshcore"
    try:
        equipe._state.fields_cache.pop(champ, None)
    except AttributeError:
        pass


@transaction.atomic
def personnaliser(equipe, protocole, nom, cle_saisie=None, *, en_clair=False):
    """Nom choisi ; clé de la structure si fournie, sinon clé générée (ou dérivée pour un
    canal MeshCore public « #nom »)."""
    nom = _nom_saisi(protocole, nom)
    cle_hex, fournie = None, False
    if cle_saisie:
        cle_hex, _nom_lien = lire_cle(protocole, cle_saisie, en_clair=en_clair)
        fournie = True
    elif protocole == MESHCORE and nom.startswith("#"):
        from .models import CanalMeshCore
        cle_hex, fournie = CanalMeshCore.derive_cle_publique(nom), True
    else:
        cle_hex = secrets.token_hex(16)
    _verifier_nom_libre(equipe, protocole, nom, exclure=canal_de(equipe, protocole))

    canal = canal_de(equipe, protocole)
    if canal is not None and canal.repris:
        _liberer(equipe, protocole)
        canal = None
    if canal is None:
        canal = _creer_par_defaut(equipe, protocole)
    elif protocole == MESHCORE:
        _retirer_des_passerelles(canal)
    canal.nom = nom
    canal.personnalise = True
    canal.cle_fournie = fournie
    canal.actif = True
    if protocole == MESHTASTIC:
        canal.psk_hex = cle_hex
        canal.save(update_fields=["nom", "personnalise", "cle_fournie", "actif", "psk_hex"])
    else:
        canal.cle_partagee_hex = cle_hex
        canal.save(update_fields=["nom", "personnalise", "cle_fournie", "actif", "cle_partagee_hex"])
    return canal


def _retirer_des_passerelles(canal):
    """La clé ou le nom change : les emplacements des passerelles ne valent plus rien."""
    from datetime import timedelta

    from django.utils import timezone

    from .models import CanalMeshCoreObsolete

    for provision in canal.provisions.all():
        CanalMeshCoreObsolete.objects.create(
            canal=canal, compagnon_id=provision.compagnon_id, canal_idx=provision.canal_idx,
            supprimer_apres=timezone.now() + timedelta(hours=48), environment=canal.environment)
    canal.provisions.all().delete()


def _sur_passerelles_de(institution_id, protocole):
    """Les canaux installés sur une passerelle de l'institution, clé connue."""
    from .canaux_locaux import CANAUX_COMMUNAUTAIRES, PSK_PUBLIQUE
    from .models import CanalMeshCore, CanalMeshtastic

    communautaires = {c.lower() for c in CANAUX_COMMUNAUTAIRES}
    if protocole == MESHTASTIC:
        candidats = CanalMeshtastic.objects.filter(actif=True, crise__isnull=True,
                                                   compagnon__institution_id=institution_id).select_related("compagnon")
    else:
        candidats = CanalMeshCore.objects.filter(actif=True, crise__isnull=True,
                                                 provisions__compagnon__institution_id=institution_id).distinct()
    resultat = []
    for canal in candidats:
        cle_hex = cle(canal)
        if not cle_hex or _normaliser(canal.nom) in communautaires or _normaliser(canal.nom) == "public":
            continue
        if cle_hex in (PSK_PUBLIQUE, CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT):
            continue
        resultat.append(canal)
    return resultat


def canaux_passerelle(equipe):
    """Ce qu'on peut reprendre, par protocole : jamais la clé."""
    from .models import CanalMeshCoreDetecte

    if not equipe.institution_id:
        return {"canaux": [], "entendus_sans_cle": 0}
    canaux = []
    for protocole in PROTOCOLES:
        for canal in _sur_passerelles_de(equipe.institution_id, protocole):
            if canal.equipe_id and canal.equipe_id != equipe.pk:
                continue
            if protocole == MESHTASTIC:
                passerelle = canal.compagnon.nom if canal.compagnon_id else ""
            else:
                p = canal.provisions.select_related("compagnon").filter(compagnon__institution_id=equipe.institution_id).first()
                passerelle = p.compagnon.nom if p else ""
            canaux.append({
                "id": str(canal.pk), "protocole": protocole, "nom": canal.nom, "passerelle": passerelle,
                "public": protocole == MESHCORE and canal.nom.startswith("#"),
                "deja_le_notre": canal.equipe_id == equipe.pk,
                "empreinte": empreinte(cle(canal)),
            })
    entendus = CanalMeshCoreDetecte.objects.filter(compagnon__institution_id=equipe.institution_id).count()
    return {"canaux": canaux, "entendus_sans_cle": entendus}


@transaction.atomic
def reprendre(equipe, protocole, canal_id):
    """Le canal de la passerelle de l'entité devient celui de l'équipe."""
    canal = next((c for c in _sur_passerelles_de(equipe.institution_id, protocole) if str(c.pk) == str(canal_id)), None) \
        if equipe.institution_id else None
    if canal is None:
        raise CanalInvalide("Ce canal n'est pas sur une passerelle de votre structure.")
    if canal.equipe_id and canal.equipe_id != equipe.pk:
        raise CanalInvalide("Ce canal est déjà celui d'une autre équipe.")
    if canal.equipe_id == equipe.pk:
        return canal
    _liberer(equipe, protocole)
    champs = dict(equipe=equipe, personnalise=True, cle_fournie=True, repris=True)
    if protocole == MESHCORE:
        champs["sur_passerelle"] = True
    type(canal).objects.filter(pk=canal.pk).update(**champs)
    canal.refresh_from_db()
    _oublier_cache(equipe, protocole)
    return canal


@transaction.atomic
def revenir_au_defaut(equipe, protocole):
    _liberer(equipe, protocole)
    return _creer_par_defaut(equipe, protocole)


# ══ Ce que voient le site et l'application ════════════════════════════════════

def etat(equipe):
    """Pour la fiche équipe du site : jamais la clé."""
    sortie = {}
    for protocole in PROTOCOLES:
        canal = canal_de(equipe, protocole)
        sortie[protocole.lower()] = None if canal is None else {
            "nom": canal.nom, "personnalise": canal.personnalise, "cle_fournie": canal.cle_fournie,
            "repris": canal.repris, "empreinte": empreinte(cle(canal)), "actif": canal.actif,
            "sur_passerelle": bool(getattr(canal, "sur_passerelle", False) or getattr(canal, "compagnon_id", None)),
            "ouvert": est_ouvert(canal),
        }
    return sortie


def canaux_pour_membre(utilisateur, environnement):
    """Les canaux des équipes actives de l'utilisateur, AVEC leurs clés : pour sa radio."""
    from django.db.models import Q

    from .models import Team

    equipes = Team.objects.filter(environment=environnement, actif=True).filter(
        Q(members=utilisateur) | Q(leader=utilisateur) | Q(regulateur=utilisateur)).distinct()
    sortie = []
    for equipe in equipes:
        mt, mc = canal_de(equipe, MESHTASTIC), canal_de(equipe, MESHCORE)
        mt = mt if mt is not None and mt.actif else None
        mc = mc if mc is not None and mc.actif else None
        sortie.append({
            "equipe": str(equipe.pk), "nom_equipe": equipe.name, "indicatif": equipe.indicatif,
            "meshtastic": {"nom": mt.nom, "psk_hex": mt.psk_hex or "", "version": version(mt)} if mt else None,
            "meshcore": {"nom": mc.nom, "cle_hex": mc.cle_partagee_hex or "", "version": version(mc)} if mc else None,
        })
    return sortie


# ══ Plan d'urgence : emplacements 5, 6, 7 (25/11/2026) ════════════════════════
#
# Vision d'Olivier F4GLD et de Sylvain : sur la radio d'un intervenant, les emplacements 5, 6 et
# 7 servent en cas d'urgence — 5 = canal de la crise, 6 = canal de l'équipe, 7 = canal de la
# commune. L'application les propose (modifiables), sauvegarde ce qu'elle remplace et le
# restaure en fin de crise ; un canal déjà présent ailleurs sur la radio est utilisé tel quel.

ROLES_URGENCE = ("annonces", "crise", "equipe", "commune")


def _canal_commune_meshcore(institution):
    from .models import CanalMeshCore

    return CanalMeshCore.objects.filter(institution=institution, crise__isnull=True, equipe__isnull=True,
                                        actif=True, nom__startswith="#").order_by("date_creation").first()


# ══ Plan d'emplacements de la structure (03/12/2026) ═══════════════════════════

#: « annonces » (04/12/2026) : Alertes crises, Fr_EMCOM ou #ac-crises.
ROLES_PLATEFORME = ("annonces", "crise", "equipe", "commune")
EMPLACEMENT_MAX = {MESHTASTIC: 7, MESHCORE: 39}


class PlanInvalide(ValueError):
    pass


def plan_emplacements(institution_id, protocole):
    """{emplacements: {rôle: n}, supplementaires: [{libelle, emplacement, canal, canal_obj}]}.
    Un canal supplémentaire supprimé ou désactivé est simplement ignoré."""
    from .models import PlanEmplacements

    vide = {"emplacements": {}, "supplementaires": []}
    if not institution_id:
        return vide
    # Depuis le 17/12/2026, le plan de la structure (Parc radio) fait foi s'il existe.
    from .models import PlanCanaux
    defaut = PlanCanaux.objects.filter(institution_id=institution_id, par_defaut=True).first()
    if defaut is not None:
        from .emplacements_plan import decrire
        roles, supp = {}, []
        for d in decrire(defaut)[protocole]:
            if d["genre"] == "ROLE":
                if d["emplacement"]:
                    roles[d["role"]] = d["emplacement"]
            elif d["cle_hex"] is not None and d["emplacement"]:
                supp.append({"libelle": d["libelle"] or d["nom"] or "Canal", "emplacement": d["emplacement"],
                             "canal": d["canal"], "nom": d["nom"], "cle_hex": d["cle_hex"]})
        return {"emplacements": roles, "supplementaires": supp}
    plan = PlanEmplacements.objects.filter(institution_id=institution_id, protocole=protocole).first()
    if plan is None:
        return vide
    canaux = {str(c.pk): c for c in modele(protocole).objects.filter(
        pk__in=[s.get("canal") for s in plan.supplementaires or [] if s.get("canal")], actif=True)}
    supp = []
    for s in plan.supplementaires or []:
        c = canaux.get(str(s.get("canal")))
        if c is not None:
            supp.append({"libelle": s.get("libelle") or c.nom, "emplacement": s.get("emplacement"),
                         "canal": str(c.pk), "nom": c.nom, "cle_hex": cle(c)})
    return {"emplacements": {k: v for k, v in (plan.emplacements or {}).items() if k in ROLES_PLATEFORME and v},
            "supplementaires": supp}


def canaux_de_la_structure(institution, protocole):
    """Les canaux qu'une structure peut mettre dans son plan : les siens (repris de sa passerelle,
    personnalisés), hors canaux d'équipe."""
    m = modele(protocole)
    qs = m.objects.filter(institution=institution, actif=True, equipe__isnull=True)
    if any(f.name == "crise" for f in m._meta.get_fields()):
        qs = qs.filter(crise__isnull=True)
    return qs.order_by("nom")


def enregistrer_plan(institution, protocole, emplacements, supplementaires):
    """Valide puis enregistre le plan. Lève PlanInvalide avec un message lisible."""
    from .models import PlanEmplacements

    maximum = EMPLACEMENT_MAX[protocole]

    def numero(v, quoi):
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise PlanInvalide(f"{quoi} : numéro d'emplacement attendu.")
        if n < 1 or n > maximum:
            raise PlanInvalide(f"{quoi} : emplacement 1 à {maximum} (le 0 est le canal principal).")
        return n

    propres = {}
    for role, v in (emplacements or {}).items():
        if role not in ROLES_PLATEFORME:
            raise PlanInvalide(f"Rôle inconnu : {role}.")
        if v in (None, ""):
            continue
        propres[role] = numero(v, role)
    autorises = {str(c.pk): c for c in canaux_de_la_structure(institution, protocole)}
    supp = []
    for s in supplementaires or []:
        c = autorises.get(str(s.get("canal")))
        if c is None:
            raise PlanInvalide("Canal supplémentaire inconnu ou pas à cette structure.")
        libelle = str(s.get("libelle") or c.nom)[:40]
        supp.append({"libelle": libelle, "emplacement": numero(s.get("emplacement"), libelle), "canal": str(c.pk)})
    pris = list(propres.values()) + [s["emplacement"] for s in supp]
    if len(set(pris)) != len(pris):
        raise PlanInvalide("Deux canaux ne peuvent pas aller dans le même emplacement.")
    # Depuis le 17/12/2026 : écrit dans le plan de la structure (Parc radio), en gardant ses
    # autres emplacements (canaux communautaires, ouverts, privés).
    from . import emplacements_plan as ep
    defaut = ep.plan_par_defaut(institution)
    autres = [{"emplacement": e.emplacement, "genre": e.genre, "nom": e.nom, "libelle": e.libelle}
              for e in defaut.emplacements_mesh.filter(protocole=protocole).exclude(genre__in=("ROLE", "CANAL"))
              if e.emplacement not in pris]
    entrees = ([{"emplacement": n, "genre": "ROLE", "role": r} for r, n in propres.items()]
               + [{"emplacement": s["emplacement"], "genre": "CANAL", "canal": s["canal"], "libelle": s["libelle"]} for s in supp]
               + autres)
    try:
        nouveaux = ep.valider(protocole, entrees, institutions_canaux=[institution],
                              anciennes=ep.anciennes_cles(defaut, protocole))
    except ep.ErreurCanal as e:
        raise PlanInvalide(str(e))
    avant = ep.signature(defaut, protocole)
    ep.ecrire(defaut, protocole, nouveaux)
    if ep.signature(defaut, protocole) != avant:
        defaut.version += 1
        defaut.save(update_fields=["version", "date_modification"])
    plan, _ = PlanEmplacements.objects.update_or_create(
        institution=institution, protocole=protocole,
        defaults={"emplacements": propres, "supplementaires": supp})
    return plan


def plan_en_dict(institution, protocole):
    p = plan_emplacements(institution.pk, protocole)
    return {
        "protocole": protocole, "emplacement_max": EMPLACEMENT_MAX[protocole],
        "emplacements": p["emplacements"],
        "supplementaires": [{k: s[k] for k in ("libelle", "emplacement", "canal")} for s in p["supplementaires"] if s.get("canal")],
        "canaux_disponibles": [{"id": str(c.pk), "nom": c.nom, "ouvert": est_ouvert(c)}
                               for c in canaux_de_la_structure(institution, protocole)],
    }


def plan_urgence(equipe, environnement):
    """Par protocole, les canaux d'urgence avec leurs clés (hex) et un libellé en clair :
    alertes crises, crise, équipe, commune, puis les canaux de la structure."""
    from .canaux_locaux import canal_commune, canaux_de_crise
    from .salons_de_crise import crise_du_contexte

    crise = crise_du_contexte(equipe)
    mt_crise = mc_crise = None
    if crise is not None:
        mt_crise, mc_crise = canaux_de_crise(crise, environnement)
    mt_commune = mc_commune = None
    if equipe.institution_id:
        mt_commune = canal_commune(equipe.institution, environnement)[0]
        mc_commune = _canal_commune_meshcore(equipe.institution)
    mt_equipe, mc_equipe = canal_de(equipe, MESHTASTIC), canal_de(equipe, MESHCORE)

    plans = {p: plan_emplacements(equipe.institution_id, p) for p in PROTOCOLES}

    def entree(protocole, role, canal, libelle=None, emplacement=None):
        if canal is None or not canal.actif:
            return None
        e = {"role": role, "nom": canal.nom, "cle_hex": cle(canal), "version": version(canal)}
        emplacement = emplacement or plans[protocole]["emplacements"].get(role)
        if emplacement:
            e["emplacement"] = emplacement
        if libelle:
            e["libelle"] = libelle
        return e

    def annonces(protocole):
        """« Alertes crises » (04/12/2026) : Fr_EMCOM en Meshtastic, #ac-crises en MeshCore. Clés
        publiques connues de tous : la radio entend les crises déclarées autour d'elle."""
        from .crises_radio import CANAL_ANNONCES, CANAL_ANNONCES_MESHTASTIC, PSK_FR_EMCOM

        nom, k = ((CANAL_ANNONCES_MESHTASTIC, PSK_FR_EMCOM) if protocole == MESHTASTIC
                  else (CANAL_ANNONCES, cle_tiree_du_nom(CANAL_ANNONCES)))
        e = {"role": "annonces", "nom": nom, "cle_hex": k, "version": "", "libelle": "Alertes crises"}
        if plans[protocole]["emplacements"].get("annonces"):
            e["emplacement"] = plans[protocole]["emplacements"]["annonces"]
        return e

    nom_commune = (equipe.institution.nom if equipe.institution_id else "") or ""
    libelles = {"crise": f"Crise {crise.name}" if crise else None, "equipe": f"Équipe {equipe.name}",
                "commune": f"Commune {nom_commune}".strip() if nom_commune else None}

    def liste(protocole, crise_, equipe_, commune_):
        sortie = [annonces(protocole),
                  entree(protocole, "crise", crise_, libelles["crise"]),
                  entree(protocole, "equipe", equipe_, libelles["equipe"]),
                  entree(protocole, "commune", commune_, libelles["commune"])]
        sortie = [e for e in sortie if e]
        for s in plans[protocole]["supplementaires"]:
            pareil = next((e for e in sortie if e["nom"] == s["nom"] and e["cle_hex"].lower() == (s["cle_hex"] or "").lower()), None)
            if pareil is not None:
                # Le plan range déjà ce canal (Fr_EMCOM pour les alertes, par exemple) : son emplacement.
                pareil.setdefault("emplacement", s["emplacement"])
                continue
            sortie.append({"role": "structure", "nom": s["nom"], "cle_hex": s["cle_hex"],
                           "version": hashlib.sha256(f"{s['nom']}|{s['cle_hex']}".encode()).hexdigest()[:12],
                           "emplacement": s["emplacement"], "libelle": s["libelle"]})
        return sortie

    meshtastic = liste(MESHTASTIC, mt_crise, mt_equipe, mt_commune)
    meshcore = liste(MESHCORE, mc_crise, mc_equipe, mc_commune)
    empreinte_plan = hashlib.sha256(repr((meshtastic, meshcore)).encode()).hexdigest()[:12]
    return {
        "equipe": str(equipe.pk), "nom_equipe": equipe.name, "indicatif": equipe.indicatif,
        "crise": str(crise.pk) if crise else None, "nom_crise": crise.name if crise else None,
        "version": empreinte_plan, "meshtastic": meshtastic, "meshcore": meshcore,
    }


# ══ Lien de canal Meshtastic (QR code) ════════════════════════════════════════

def _varint_octets(valeur):
    sortie = bytearray()
    while valeur >= 0x80:
        sortie.append((valeur & 0x7F) | 0x80)
        valeur >>= 7
    sortie.append(valeur)
    return bytes(sortie)


def _champ_octets(numero, donnees):
    return _varint_octets((numero << 3) | 2) + _varint_octets(len(donnees)) + donnees


def lien_meshtastic(canaux, ajouter=True):
    """[(nom, clé hex)] → lien « https://meshtastic.org/e/#… » (ChannelSet), lisible par
    l'application Meshtastic officielle. `ajouter` : mode « ajouter », qui n'efface pas les
    canaux de la radio de l'intervenant."""
    corps = b""
    for nom, cle_hex in canaux:
        reglages = b""
        if cle_hex:
            reglages += _champ_octets(2, bytes.fromhex(cle_hex))
        reglages += _champ_octets(3, nom.encode("utf-8"))
        corps += _champ_octets(1, reglages)
    fragment = base64.urlsafe_b64encode(corps).decode().rstrip("=")
    return "https://meshtastic.org/e/" + ("?add=true" if ajouter else "") + "#" + fragment
