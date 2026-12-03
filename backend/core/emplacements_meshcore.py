"""Les emplacements de canal d'une radio de passerelle MeshCore, et leur ménage (03/12/2026).

Constat du 03/12/2026 : la radio FR33BORD-SH5 avait quatre canaux « Équipe Les Cuves Pompes »,
avec trois clés différentes, et aucune de ces clés n'existait plus en base : des restes de canaux
recréés, écrits sur la radio et jamais effacés. Les emplacements sont comptés ; depuis l'émission
brute (core/emission_meshcore.py), une passerelle n'a plus besoin d'y installer les canaux
d'équipe.

Le pont relit les emplacements à chaque session (`EmplacementCompagnonMeshCore`, empreinte de la
clé seulement). Ici, chacun est classé :

- **connu** : sa clé est celle d'un canal en base (installé par nous, ou repris) ;
- **public** : le canal Public d'usine, ou un `#nom` dont la clé est tirée du nom (#test, #meteo…),
  rejoint par n'importe qui et lisible par tous : jamais un orphelin ;
- **doublon** : même clé qu'un emplacement plus bas ;
- **orphelin** : ni l'un ni l'autre, une clé que personne ne connaît plus.

Libérer un emplacement se fait seulement à la demande d'un gestionnaire (décision de Sylvain
du 03/12/2026 : « sur confirmation »), jamais tout seul.
"""
import hashlib

CONNU = "connu"
PUBLIC = "public"
DOUBLON = "doublon"
ORPHELIN = "orphelin"
#: Statuts qu'un gestionnaire peut faire libérer.
LIBERABLES = {DOUBLON, ORPHELIN}


def empreinte_cle(cle):
    """Les 8 premiers octets du SHA-256 de la clé (hex) : assez pour reconnaître une clé connue,
    sans garder la clé d'un canal qu'on ne connaît pas."""
    return hashlib.sha256(cle).hexdigest()[:16]


def _cle_tiree_du_nom(nom):
    from .decodeur_meshcore import deriver_cle_canal

    nom = (nom or "").strip()
    if not nom:
        return None
    return deriver_cle_canal(nom if nom.startswith("#") else "#" + nom)


def cles_connues():
    """{empreinte de clé : canal} pour tous les canaux MeshCore actifs dont on connaît la clé."""
    from .models import CanalMeshCore
    from .views import _cle_canal_meshcore

    connues = {}
    for canal in CanalMeshCore.objects.filter(actif=True):
        cle = _cle_canal_meshcore(canal)
        if cle is not None:
            connues.setdefault(empreinte_cle(cle), canal)
    return connues


def classer(compagnon, connues=None):
    """Les emplacements relus de cette radio, classés, du plus bas au plus haut."""
    from .models import CanalMeshCore

    connues = cles_connues() if connues is None else connues
    public = empreinte_cle(bytes.fromhex(CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT))
    deja_vues = set()
    sortie = []
    for e in compagnon.emplacements.all().order_by("canal_idx"):
        canal = connues.get(e.empreinte_cle)
        tiree = _cle_tiree_du_nom(e.nom)
        if e.empreinte_cle in deja_vues:
            statut = DOUBLON
        elif canal is not None:
            statut = CONNU
        elif e.empreinte_cle == public or (tiree is not None and empreinte_cle(tiree) == e.empreinte_cle):
            statut = PUBLIC
        else:
            statut = ORPHELIN
        deja_vues.add(e.empreinte_cle)
        sortie.append({
            "canal_idx": e.canal_idx, "nom": e.nom, "statut": statut,
            "canal": str(canal.id) if canal is not None and statut != DOUBLON else None,
            "canal_nom": canal.nom if canal is not None else None,
            "liberation_demandee": e.liberation_demandee, "releve_le": e.releve_le,
        })
    return sortie


def enregistrer_releve(compagnon, emplacements, maintenant):
    """Remplace le relevé de la radio. `emplacements` : [{canal_idx, nom, empreinte_cle}], les
    emplacements vides absents. Une libération demandée et pas encore faite reste demandée."""
    from .models import EmplacementCompagnonMeshCore

    demandees = set(compagnon.emplacements.filter(liberation_demandee=True).values_list("canal_idx", flat=True))
    vus = set()
    for e in emplacements or []:
        try:
            idx = int(e.get("canal_idx"))
        except (TypeError, ValueError):
            continue
        if idx < 1 or idx > 255 or idx in vus:
            continue
        vus.add(idx)
        EmplacementCompagnonMeshCore.objects.update_or_create(
            compagnon=compagnon, canal_idx=idx,
            defaults={"nom": str(e.get("nom") or "")[:64], "empreinte_cle": str(e.get("empreinte_cle") or "")[:16],
                      "releve_le": maintenant, "liberation_demandee": idx in demandees},
        )
    compagnon.emplacements.exclude(canal_idx__in=vus).delete()
    return len(vus)
