"""Emplacements mesh d'un plan de canaux (17/12/2026).

Décision de Sylvain : chaque plan de canaux du Parc radio a sa grille d'emplacements Meshtastic
(0 à 7, 0 = canal primaire) et MeshCore (0 à 39) ; la structure a un plan par défaut (qui
reprend l'ancienne page « Canaux des radios des membres ») et peut s'aligner sur le plan d'une
autre structure qui le partage.

Ce qu'un emplacement peut porter :

- **ROLE** : rempli par l'application pour chaque personne (alertes crises, crise en cours, son
  équipe, sa commune) : la clé dépend de la personne, le plan ne dit que l'emplacement ;
- **COMMUNAUTAIRE** : les canaux connus de tous (Fr_Balise, Fr_EMCOM, le canal par défaut de
  Meshtastic, Public et #ac-crises en MeshCore) ;
- **OUVERT** : un « #nom » dont la clé se tire du nom (qui connaît le nom rejoint le canal) ;
- **PRIVE** : un nom et une clé, saisie ou générée, gardée chiffrée ;
- **CANAL** : un canal de la structure déjà en base (repris de sa passerelle, personnalisé).

Les clés ne sont montrées qu'à qui gère le parc de la structure et à qui détient une radio du
plan (voir views_parc_radio.PlanMeshView).
"""
import base64
import hashlib
import secrets
from urllib.parse import quote

from . import radio_equipe as re_
from .plan_canaux import ErreurCanal

MESHTASTIC = re_.MESHTASTIC
MESHCORE = re_.MESHCORE
PROTOCOLES = (MESHTASTIC, MESHCORE)
CLES_PROTOCOLE = {"meshtastic": MESHTASTIC, "meshcore": MESHCORE}
MAXIMUM = {MESHTASTIC: 7, MESHCORE: 39}
NOM_MAX = {MESHTASTIC: re_.NOM_MESHTASTIC_MAX, MESHCORE: re_.NOM_MESHCORE_MAX}

GENRES = ("ROLE", "COMMUNAUTAIRE", "OUVERT", "PRIVE", "CANAL")
ROLES = re_.ROLES_PLATEFORME
LIBELLES_ROLES = {"annonces": "Alertes crises", "crise": "Crise en cours", "equipe": "Équipe de la personne",
                  "commune": "Commune"}

SECRET_PUBLIC_MESHCORE = "8b3387e9c5cdea6ac9e5edbaa115cd72"

#: {protocole: {code: (nom sur la radio, clé hex, libellé)}}
COMMUNAUTAIRES = {
    MESHTASTIC: {
        "DEFAUT": ("", "01", "Canal par défaut (clé publique, nom du preset)"),
        "Fr_Balise": ("Fr_Balise", "01", "Fr_Balise (communauté)"),
        "Fr_EMCOM": ("Fr_EMCOM", "01", "Fr_EMCOM (urgences, communauté)"),
    },
    MESHCORE: {
        "Public": ("Public", SECRET_PUBLIC_MESHCORE, "Public (canal d'usine)"),
        "#ac-crises": ("#ac-crises", re_.cle_tiree_du_nom("#ac-crises"), "#ac-crises (alertes crises)"),
    },
}

#: Région et preset Meshtastic → valeurs des énumérations du firmware (config.proto).
REGIONS_MESHTASTIC = {"EU_433": 2, "EU_868": 3, "ANZ": 6}
PRESETS_MESHTASTIC = {"LONG_FAST": 0, "LONG_SLOW": 1, "VERY_LONG_SLOW": 2, "MEDIUM_SLOW": 3, "MEDIUM_FAST": 4,
                      "SHORT_SLOW": 5, "SHORT_FAST": 6, "LONG_MODERATE": 7, "SHORT_TURBO": 8}


def _octets(nom):
    return len((nom or "").encode("utf-8"))


def _cle_ouverte(protocole, nom):
    return re_.cle_tiree_du_nom(nom)


def _nom_ouvert(protocole, nom):
    nom = (nom or "").strip()
    if protocole == MESHCORE:
        return "#" + nom.lstrip("#")
    return nom.lstrip("#")


def generer_cle(protocole):
    """Une clé neuve : AES-256 pour Meshtastic, 16 octets pour MeshCore (taille imposée)."""
    return secrets.token_hex(32 if protocole == MESHTASTIC else 16)


def valider(protocole, entrees, *, institutions_canaux, anciennes=None):
    """Contrôle les emplacements saisis ; rend la liste propre à enregistrer.

    `institutions_canaux` : les structures dont on peut référencer les canaux en base.
    `anciennes` : {(nom normalisé): clé} des canaux privés déjà enregistrés, pour garder une clé
    qu'on ne renvoie pas (le formulaire ne la reçoit pas forcément)."""
    if protocole not in PROTOCOLES:
        raise ErreurCanal("Protocole inconnu : Meshtastic ou MeshCore.")
    if not isinstance(entrees, list):
        raise ErreurCanal("Emplacements : liste attendue.")
    maximum = MAXIMUM[protocole]
    anciennes = anciennes or {}
    autorises = None
    propres, pris, roles = [], set(), set()
    for d in entrees:
        if not isinstance(d, dict):
            raise ErreurCanal("Emplacement illisible.")
        try:
            n = int(d.get("emplacement"))
        except (TypeError, ValueError):
            raise ErreurCanal("Numéro d'emplacement attendu.")
        if n < 0 or n > maximum:
            raise ErreurCanal(f"Emplacement {n} : de 0 à {maximum} en {protocole.title()}.")
        if n in pris:
            raise ErreurCanal(f"Emplacement {n} : deux canaux au même endroit.")
        pris.add(n)
        genre = str(d.get("genre") or "").upper()
        libelle = str(d.get("libelle") or "").strip()[:40]
        e = {"emplacement": n, "genre": genre, "role": "", "nom": "", "cle_hex": None, "canal_id": None, "libelle": libelle}
        quoi = f"Emplacement {n}"
        if genre == "ROLE":
            role = str(d.get("role") or "")
            if role not in ROLES:
                raise ErreurCanal(f"{quoi} : rôle inconnu.")
            if role in roles:
                raise ErreurCanal(f"{quoi} : « {LIBELLES_ROLES[role]} » est déjà placé.")
            roles.add(role)
            e["role"] = role
        elif genre == "COMMUNAUTAIRE":
            code = str(d.get("code") or d.get("nom") or "")
            if code not in COMMUNAUTAIRES[protocole]:
                # Le nom tel qu'il est sur la radio (« Fr_EMCOM », « » pour le canal par défaut).
                code = next((k for k, v in COMMUNAUTAIRES[protocole].items() if v[0] == code), code)
            if code not in COMMUNAUTAIRES[protocole]:
                raise ErreurCanal(f"{quoi} : canal communautaire inconnu.")
            e["nom"] = code
        elif genre == "OUVERT":
            nom = _nom_ouvert(protocole, d.get("nom"))
            if not nom.lstrip("#"):
                raise ErreurCanal(f"{quoi} : donnez le nom du canal.")
            if _octets(nom) > NOM_MAX[protocole]:
                raise ErreurCanal(f"{quoi} : nom trop long ({NOM_MAX[protocole]} octets au plus).")
            e["nom"] = nom
        elif genre == "PRIVE":
            nom = str(d.get("nom") or "").strip()
            if not nom:
                raise ErreurCanal(f"{quoi} : donnez le nom du canal.")
            if _octets(nom) > NOM_MAX[protocole]:
                raise ErreurCanal(f"{quoi} : nom trop long ({NOM_MAX[protocole]} octets au plus).")
            texte = str(d.get("cle") or "").strip()
            if d.get("generer"):
                cle = generer_cle(protocole)
            elif texte:
                try:
                    cle, _ = re_.lire_cle(protocole, texte)
                except re_.CanalInvalide as ex:
                    raise ErreurCanal(f"{quoi} : {ex}")
            else:
                cle = anciennes.get(re_._normaliser(nom))
                if not cle:
                    raise ErreurCanal(f"{quoi} : saisissez la clé du canal « {nom} » ou faites-la générer.")
            e["nom"], e["cle_hex"] = nom, cle
        elif genre == "CANAL":
            if autorises is None:
                autorises = {}
                for inst in institutions_canaux:
                    autorises.update({str(c.pk): c for c in re_.canaux_de_la_structure(inst, protocole)})
            c = autorises.get(str(d.get("canal") or ""))
            if c is None:
                raise ErreurCanal(f"{quoi} : canal inconnu ou pas à cette structure.")
            e["canal_id"], e["nom"] = c.pk, c.nom[:31]
        else:
            raise ErreurCanal(f"{quoi} : genre inconnu.")
        propres.append(e)
    return sorted(propres, key=lambda x: x["emplacement"])


def anciennes_cles(plan, protocole):
    return {re_._normaliser(e.nom): e.cle_hex for e in plan.emplacements_mesh.filter(protocole=protocole, genre="PRIVE")
            if e.cle_hex}


def ecrire(plan, protocole, propres):
    from .models import EmplacementMesh
    plan.emplacements_mesh.filter(protocole=protocole).delete()
    EmplacementMesh.objects.bulk_create([EmplacementMesh(plan=plan, protocole=protocole, **e) for e in propres])


def signature(plan, protocole):
    """Ce qui compte pour dire si le plan a changé (clés comprises)."""
    return [(e.emplacement, e.genre, e.role, e.nom, e.cle_hex or "", str(e.canal_id or ""))
            for e in plan.emplacements_mesh.filter(protocole=protocole).order_by("emplacement")]


# ══ Résolution : ce qui s'écrit vraiment sur la radio ════════════════════════

def _canaux_en_base(entrees):
    ids = {}
    for e in entrees:
        if e.genre == "CANAL" and e.canal_id:
            ids.setdefault(e.protocole, set()).add(e.canal_id)
    trouves = {}
    for protocole, pks in ids.items():
        trouves.update({c.pk: c for c in re_.modele(protocole).objects.filter(pk__in=pks, actif=True)})
    return trouves


def decrire(plan, roles_resolus=None):
    """{protocole: [emplacement]} avec, pour chacun : nom, clé hex (None si inconnue ou rôle à
    remplir), libellé, ouvert (clé connue de tous), a_remplir.

    `roles_resolus` : {protocole: {rôle: (nom, clé hex, libellé)}} pour une personne donnée."""
    entrees = list(plan.emplacements_mesh.all())
    en_base = _canaux_en_base(entrees)
    sortie = {MESHTASTIC: [], MESHCORE: []}
    for e in sorted(entrees, key=lambda x: (x.protocole, x.emplacement)):
        d = {"emplacement": e.emplacement, "genre": e.genre, "role": e.role, "nom": e.nom, "libelle": e.libelle,
             "cle_hex": None, "ouvert": False, "a_remplir": False, "canal": str(e.canal_id) if e.canal_id else None}
        if e.genre == "ROLE":
            r = (roles_resolus or {}).get(e.protocole, {}).get(e.role)
            d["libelle"] = d["libelle"] or LIBELLES_ROLES.get(e.role, e.role)
            if r:
                d["nom"], d["cle_hex"] = r[0], r[1]
                d["ouvert"] = r[1] in ("01",) or r[1] == re_.cle_tiree_du_nom(r[0]) or r[1] == SECRET_PUBLIC_MESHCORE
            else:
                d["a_remplir"] = True
        elif e.genre == "COMMUNAUTAIRE":
            nom, cle, lib = COMMUNAUTAIRES[e.protocole].get(e.nom, ("", "", e.nom))
            d.update(nom=nom, code=e.nom, cle_hex=cle, ouvert=True, libelle=d["libelle"] or lib)
        elif e.genre == "OUVERT":
            d.update(cle_hex=_cle_ouverte(e.protocole, e.nom), ouvert=True)
        elif e.genre == "PRIVE":
            d["cle_hex"] = e.cle_hex or None
        elif e.genre == "CANAL":
            c = en_base.get(e.canal_id)
            if c is None:
                d["a_remplir"] = True
                d["libelle"] = d["libelle"] or "Canal supprimé"
            else:
                d.update(nom=c.nom, cle_hex=re_.cle(c) or None, ouvert=re_.est_ouvert(c))
        sortie[e.protocole].append(d)
    return sortie


def roles_pour(equipe, environnement):
    """Les canaux des rôles pour une équipe : {protocole: {rôle: (nom, clé, libellé)}}."""
    if equipe is None:
        return {}
    plan = re_.plan_urgence(equipe, environnement)
    return {p: {e["role"]: (e["nom"], e["cle_hex"], e.get("libelle") or "") for e in plan[p.lower()] if e["role"] in ROLES}
            for p in PROTOCOLES}


def masquer(description):
    """Sans les clés : une empreinte courte, sauf pour les canaux connus de tous."""
    sortie = {}
    for p, liste in description.items():
        sortie[p] = []
        for d in liste:
            d = dict(d)
            if not d["ouvert"]:
                d["empreinte"] = re_.empreinte(d["cle_hex"]) if d["cle_hex"] else ""
                d["cle_hex"] = None
            sortie[p].append(d)
    return sortie


# ══ Liens à scanner ══════════════════════════════════════════════════════════

def _varint(valeur):
    return re_._varint_octets(valeur)


def _champ_varint(numero, valeur):
    return _varint(numero << 3) + _varint(valeur)


def lien_meshtastic_plan(emplacements, reglages=None):
    """Le plan entier en un lien « https://meshtastic.org/e/#… » (ChannelSet) : les canaux dans
    l'ordre des emplacements, plus la configuration LoRa (région, preset, slot) si le plan la
    donne. L'application Meshtastic remplace alors les canaux de la radio par ceux-ci.
    Le format range les canaux à la suite : un emplacement vide décale les suivants."""
    corps = b""
    for d in sorted(emplacements, key=lambda x: x["emplacement"]):
        if not d.get("cle_hex") and d["genre"] != "COMMUNAUTAIRE":
            continue
        reglages_canal = b""
        if d["cle_hex"]:
            reglages_canal += re_._champ_octets(2, bytes.fromhex(d["cle_hex"]))
        reglages_canal += re_._champ_octets(3, (d["nom"] or "").encode("utf-8"))
        corps += re_._champ_octets(1, reglages_canal)
    if not corps:
        return None
    r = reglages or {}
    if r.get("region") in REGIONS_MESHTASTIC and r.get("preset") in PRESETS_MESHTASTIC:
        lora = (_champ_varint(1, 1) + _champ_varint(2, PRESETS_MESHTASTIC[r["preset"]])
                + _champ_varint(7, REGIONS_MESHTASTIC[r["region"]]) + _champ_varint(8, 3) + _champ_varint(9, 1))
        if r.get("slot"):
            lora += _champ_varint(11, int(r["slot"]))
        corps += re_._champ_octets(2, lora)
    return "https://meshtastic.org/e/#" + base64.urlsafe_b64encode(corps).decode().rstrip("=")


def lien_meshcore(nom, cle_hex):
    """« meshcore://channel/add?name=…&secret=… », que l'application MeshCore sait lire."""
    if not cle_hex or len(cle_hex) != 32:
        return None
    return f"meshcore://channel/add?name={quote(nom or '', safe='#')}&secret={cle_hex.lower()}"


def avec_liens(description, mesh):
    """Ajoute les liens à scanner (avec clés : réservé à qui peut les voir)."""
    mt = description.get(MESHTASTIC, [])
    liens = {"meshtastic": lien_meshtastic_plan(mt, (mesh or {}).get("meshtastic")),
             "meshtastic_decale": any(d["emplacement"] != i for i, d in enumerate(
                 sorted([x for x in mt if x["cle_hex"] or x["genre"] == "COMMUNAUTAIRE"], key=lambda x: x["emplacement"])))}
    for d in description.get(MESHCORE, []):
        d["lien"] = lien_meshcore(d["nom"], d["cle_hex"])
    return liens


# ══ Plan par défaut, alignement ══════════════════════════════════════════════

def plan_par_defaut(institution, environnement=None, creer=True):
    """Le plan de la structure ; créé au besoin, avec les emplacements de l'ancienne page."""
    from .models import PlanCanaux
    env = environnement or institution.environment
    plan = PlanCanaux.objects.filter(institution=institution, environment=env, par_defaut=True).first()
    if plan is not None or not creer:
        return plan
    nom = "Plan de la structure"
    n = 2
    while PlanCanaux.objects.filter(institution=institution, environment=env, nom__iexact=nom).exists():
        nom = f"Plan de la structure ({n})"
        n += 1
    plan = PlanCanaux.objects.create(institution=institution, environment=env, nom=nom, par_defaut=True,
                                     description="Le rangement des canaux sur les radios des membres.")
    _reprendre_ancien_plan(plan)
    return plan


def _reprendre_ancien_plan(plan):
    """L'ancienne page « Canaux des radios des membres » (PlanEmplacements) devient ce plan."""
    from .models import PlanEmplacements
    for ancien in PlanEmplacements.objects.filter(institution=plan.institution):
        entrees = [{"emplacement": n, "genre": "ROLE", "role": r} for r, n in (ancien.emplacements or {}).items()
                   if r in ROLES and n]
        entrees += [{"emplacement": s.get("emplacement"), "genre": "CANAL", "canal": s.get("canal"),
                     "libelle": s.get("libelle") or ""} for s in ancien.supplementaires or []]
        try:
            propres = valider(ancien.protocole, entrees, institutions_canaux=[plan.institution])
        except ErreurCanal:
            continue
        ecrire(plan, ancien.protocole, propres)


def aligner(plan, source):
    """Recopie le plan suivi : canaux analogiques, réglages mesh et emplacements."""
    from .models import CanalPlan, EmplacementMesh
    if source.pk == plan.pk:
        raise ErreurCanal("Un plan ne peut pas s'aligner sur lui-même.")
    plan.canaux.all().delete()
    CanalPlan.objects.bulk_create([CanalPlan(**{f.name: getattr(c, f.name) for f in CanalPlan._meta.concrete_fields
                                                if f.name not in ("id", "plan")}, plan=plan) for c in source.canaux.all()])
    plan.emplacements_mesh.all().delete()
    EmplacementMesh.objects.bulk_create([EmplacementMesh(**{f.name: getattr(e, f.name) for f in EmplacementMesh._meta.concrete_fields
                                                            if f.name not in ("id", "plan")}, plan=plan)
                                         for e in source.emplacements_mesh.all()])
    plan.mesh = dict(source.mesh or {})
    plan.aligne_sur = source
    plan.aligne_version = source.version
    plan.version += 1
    plan.save()
    return plan


def empreinte_plan(plan):
    return hashlib.sha256(repr([signature(plan, p) for p in PROTOCOLES]).encode()).hexdigest()[:12]
