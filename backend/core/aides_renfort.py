"""Ce qu'une institution propose quand elle vient en renfort sur une crise (17/11/2026).

« Ma commune peut aider » ne dit rien à celle qui pilote : aider avec quoi ? Le catalogue est
court et fermé, pour que les propositions se comparent et se comptent ; le détail (combien de
places, à partir de quand) va dans le message libre de la proposition.

Distinct des « thèmes à l'écoute » (`Besoin`), qui disent sur quels besoins des sinistrés une
institution reçoit les demandes. Ici on dit quels MOYENS elle met à disposition.
"""

AIDES = [
    ("CENTRE_ACCUEIL", "Ouvrir un centre d'accueil des civils",
     "Salle, gymnase ou équipement communal pour héberger ou accueillir des sinistrés."),
    ("POINT_REGROUPEMENT", "Point de regroupement des moyens",
     "Un lieu où rassembler équipes, véhicules et matériel avant leur engagement."),
    ("PERSONNEL", "Mise à disposition de personnel",
     "Agents communaux, réserve communale de sécurité civile, bénévoles encadrés."),
    ("MATERIEL", "Prêt de matériel et d'engins",
     "Groupes électrogènes, pompes, tronçonneuses, véhicules, barrières…"),
    ("RESTAURATION", "Restauration",
     "Cuisine centrale, repas préparés, de quoi nourrir sinistrés ou intervenants."),
    ("STOCKAGE", "Stockage et logistique",
     "Local pour recevoir des dons ou du matériel, transport, manutention."),
    ("AUTRE", "Autre aide", "À préciser dans le message."),
]

CODES = {code for code, _, _ in AIDES}
LIBELLES = {code: libelle for code, libelle, _ in AIDES}


def catalogue() -> list:
    return [{"code": c, "libelle": l, "description": d} for c, l, d in AIDES]


def nettoyer(codes) -> list:
    """Les codes reconnus, dans l'ordre du catalogue. Lève ValueError sur un code inconnu :
    une aide qu'on ne sait pas nommer ne se range pas en silence."""
    if codes in (None, ""):
        return []
    if not isinstance(codes, (list, tuple)):
        raise ValueError("Liste de codes d'aide attendue.")
    demandes = {str(c).strip() for c in codes if str(c).strip()}
    inconnus = sorted(demandes - CODES)
    if inconnus:
        raise ValueError("Aide inconnue : " + ", ".join(inconnus))
    return [code for code, _, _ in AIDES if code in demandes]


def libelles(codes) -> list:
    return [LIBELLES[c] for c in (codes or []) if c in LIBELLES]


def nettoyer_materiel(lignes) -> list:
    """Le matériel qu'une association engage sur une crise (15/12/2026) : une liste de
    {designation, quantite, unite, commentaire}, décrite par elle et lue par la mairie. Lève
    ValueError sur une ligne sans désignation ou une quantité qui n'est pas un nombre."""
    if lignes in (None, ""):
        return []
    if not isinstance(lignes, list):
        raise ValueError("Liste de matériel attendue.")
    propres = []
    for ligne in lignes[:100]:
        if not isinstance(ligne, dict):
            raise ValueError("Chaque matériel est décrit par une désignation et une quantité.")
        designation = str(ligne.get("designation") or "").strip()[:120]
        if not designation:
            raise ValueError("Chaque matériel doit être nommé.")
        quantite = ligne.get("quantite")
        if quantite in (None, ""):
            quantite = None
        else:
            try:
                quantite = max(0, int(quantite))
            except (TypeError, ValueError):
                raise ValueError(f"Quantité illisible pour « {designation} ».")
        propres.append({"designation": designation, "quantite": quantite,
                        "unite": str(ligne.get("unite") or "").strip()[:30],
                        "commentaire": str(ligne.get("commentaire") or "").strip()[:300]})
    return propres
