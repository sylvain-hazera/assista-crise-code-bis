"""Documents de la cellule de crise (29/11/2026) : compte rendu d'actions communales, message de
compte rendu, demande de déclenchement de FR-Alert, kit papier du poste de commandement.

Chaque document suit un modèle publié, cité dans sa docstring :
- **compte rendu d'actions communales** : guide PCS/PICS 2024 (ministère de l'Intérieur et AMF),
  annexe 8 -- numéroté et horodaté ; bilan humain et matériel, situation actuelle, évolution
  possible, actions en cours, actions à prévoir, difficultés et besoins ; partagé avec la
  préfecture, le SDIS, les forces de l'ordre, l'intercommunalité. Il porte aussi, comme le relevé
  de décision de l'instruction de gestion de crise du ministère de la Justice (§ 2.3), les
  participants, le contexte et les décisions avec leur plan d'action ;
- **message de compte rendu** : guide de doctrine opérationnelle des sapeurs-pompiers
  « Exercice du commandement et conduite des opérations » (2020), § 5.8 -- « Je suis, je vois,
  je prévois, je fais, je demande » ;
- **demande FR-Alert** : guide PCS 2024, annexe 10 (fiche DGSCGC/SDPAGC/BASEP du 11/09/2024) ;
- **kit papier** : guide PCS 2024, annexe 8 (« préparer la structure du tableau de suivi et de la
  main courante à l'avance ») ; colonnes de la main courante de l'instruction Justice (annexe 4) ;
  recueil des faits de la même instruction (annexe 1).
"""
import io

from django.utils import timezone
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, SimpleDocTemplate, Spacer

from .rapports_pdf import _CORPS, _H1, _H2, _MENTION, _NOTE, _SOUS_TITRE, _TITRE, _fiche, _p, _tableau
from .registre_vulnerables_pdf import _CanevasNumerote

#: Limites de FR-Alert (fiche de l'annexe 10).
LIMITE_SMS = 160
LIMITE_DIFFUSION_CELLULAIRE = 600


def _formulaire(paires):
    """Un tableau libellé / valeur qui garde les lignes vides : sur un formulaire, une case vide
    est à remplir (rapports_pdf._fiche, elle, les retire)."""
    return _fiche([(libelle, valeur if valeur not in (None, "") else " ") for libelle, valeur in paires])


def _local(dt, format_="%d/%m/%Y %H:%M", institution=None) -> str:
    """L'heure de la collectivité qui écrit. Son fuseau est dit quand ce n'est pas celui de
    l'instance : le destinataire (préfecture, SDIS) peut lire depuis un autre territoire."""
    if not dt:
        return ""
    from .heure_locale import fuseau_pour, heure_pour

    fuseau = fuseau_pour(institution=institution)
    ailleurs = getattr(fuseau, "key", str(fuseau)) != getattr(timezone.get_default_timezone(), "key", "")
    return heure_pour(dt, format_, fuseau=fuseau, mention=ailleurs)


def _construire(blocs, titre, pied, paysage=False) -> bytes:
    tampon = io.BytesIO()
    taille = landscape(A4) if paysage else A4
    document = SimpleDocTemplate(tampon, pagesize=taille, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=14 * mm,
                                 bottomMargin=16 * mm, title=titre)
    document.build(blocs, canvasmaker=lambda *a, **k: _CanevasNumerote(*a, pied=pied[:150], **k))
    return tampon.getvalue()


# ── Compte rendu d'actions communales ────────────────────────────────────────────────────────

SECTIONS_COMPTE_RENDU = (
    ("bilan", "Bilan humain et matériel"),
    ("situation", "Situation actuelle"),
    ("evolution", "Évolution possible de la situation"),
    ("actions_en_cours", "Actions en cours"),
    ("actions_a_prevoir", "Actions à prévoir"),
    ("difficultes", "Difficultés"),
    ("besoins", "Besoins"),
    ("communication", "Communication — éléments de langage"),
    ("texte", "Observations"),
)


def titre_compte_rendu(point) -> str:
    return f"Compte rendu d'actions communales n° {point.numero or '—'}"


def message_compte_rendu(point, institution) -> str:
    """Le compte rendu au format des sapeurs-pompiers (guide de commandement, § 5.8) : ce que
    le maire dit au commandant des opérations de secours, au CODIS ou à la préfecture."""
    lignes = [f"{institution.nom} — {titre_compte_rendu(point)} — {_local(point.diffuse_le, institution=institution)}"]
    for etiquette, valeur in (
        ("Je suis", f"{institution.nom}, poste de commandement communal" + (f" ({point.crise.name})" if point.crise_id else "")),
        ("Je vois", " ".join(v for v in (point.bilan, point.situation) if v)),
        ("Je prévois", point.evolution),
        ("Je fais", " ".join(v for v in (point.actions_en_cours, point.actions_a_prevoir) if v)),
        ("Je demande", point.besoins),
    ):
        lignes.append(f"{etiquette} : {valeur.strip() if valeur and valeur.strip() else '—'}")
    return "\n".join(lignes)


def pdf_compte_rendu(point, institution, decisions, actions_precedentes, edite_par: str) -> bytes:
    """`decisions` : [(texte, [(intitule, responsable, echeance, priorite, statut)])] ;
    `actions_precedentes` : [(intitule, responsable, statut, en_retard)]."""
    blocs = [
        _p(titre_compte_rendu(point), _TITRE),
        _p(f"{institution.nom} — {point.crise.name} — diffusé le {_local(point.diffuse_le, institution=institution)}", _SOUS_TITRE),
        Spacer(1, 4 * mm),
        _fiche([("Participants", point.participants), ("Contexte de la réunion", point.contexte),
                ("Rédigé par", edite_par)]),
    ]
    for champ, libelle in SECTIONS_COMPTE_RENDU:
        valeur = getattr(point, champ, "")
        if valeur and valeur.strip():
            blocs += [_p(libelle, _H2), _p(valeur)]
    chiffres = (point.instantane or {}).get("chiffres") if isinstance(point.instantane, dict) else None
    if chiffres:
        blocs += [_p("Chiffres au moment du point", _H2),
                  _tableau(None, [[f"{chiffres.get('dossiers_ouverts', 0)} dossiers ouverts",
                                   f"{chiffres.get('dossiers_urgents', 0)} urgents ou importants",
                                   f"{chiffres.get('equipes_engagees', 0)} équipes engagées"]], [60, 60, 60])]
    if decisions:
        blocs.append(_p("Décisions et plan d'action", _H1))
        for texte, actions in decisions:
            blocs.append(_p(f"• {texte}"))
            if actions:
                blocs.append(_tableau(["Action", "Responsable", "Échéance", "Priorité", "État"], actions, [70, 40, 28, 18, 24]))
    if actions_precedentes:
        blocs += [_p("Suivi des actions décidées précédemment", _H1),
                  _tableau(["Action", "Responsable", "État", "En retard"], actions_precedentes, [90, 45, 25, 20])]
    blocs.append(_p("Document établi d'après le modèle du guide PCS/PICS 2024 (annexe 8). À partager avec la préfecture, "
                    "le SDIS, les forces de l'ordre et l'intercommunalité.", _NOTE))
    pied = f"{institution.nom} — {titre_compte_rendu(point)} — édité par {edite_par}"
    return _construire(blocs, titre_compte_rendu(point), pied)


# ── Demande de déclenchement de FR-Alert (guide PCS 2024, annexe 10) ─────────────────────────

def message_fr_alert(nature: str, commune: str, zone: str, consignes: list[str]) -> str:
    """Le message selon la nomenclature de la fiche : ALERTE [nature] / Message du maire de [X] /
    [zone] / consignes numérotées / formules finales imposées."""
    lignes = [f"ALERTE {nature.strip()}".strip(), f"Message du maire de {commune}".strip()]
    if zone.strip():
        lignes.append(zone.strip())
    lignes += [f"{rang}. {c.strip()}" for rang, c in enumerate([c for c in consignes if c and c.strip()][:3], start=1)]
    lignes += ["Respectez les consignes des autorités diffusées à la radio, la télévision, les médias sociaux "
               "et sur les sites institutionnels.", "Restez en lieu sûr jusqu'à la fin de l'alerte."]
    return "\n".join(lignes)


def pdf_demande_fr_alert(d: dict, edite_par: str) -> bytes:
    """`d` : saisine_le, demandeur, fonction, telephone, courriel, type_evenement, localisation,
    centre, rayon_m, vecteurs (liste), duree_min, message."""
    message = d.get("message", "")
    vecteurs = d.get("vecteurs") or []
    blocs = [
        _p("Fiche de déclenchement de l'alerte à la population FR-Alert par le préfet sur demande d'un maire", _TITRE),
        _p("Modèle DGSCGC/SDPAGC/BASEP — guide PCS/PICS 2024, annexe 10", _SOUS_TITRE),
        _p("Le déclenchement de l'alerte doit s'envisager strictement pour faire face à un danger imminent ou en cours, "
           "susceptible de porter atteinte à l'intégrité physique des personnes présentes sur la zone d'aléa. "
           "Une fois complétée, cette fiche doit être transmise par courriel (pour authentifier son auteur), et doublée "
           "d'un appel téléphonique pour s'assurer de sa bonne réception.", _MENTION),
        _p("I — Identification", _H1),
        _formulaire([("A/ Saisine effectuée", d.get("saisine_le", "")), ("B/ Demandeur", d.get("demandeur", "")),
                ("C/ Fonction", d.get("fonction", "")), ("D/ Téléphone", d.get("telephone", "")),
                ("E/ Courriel", d.get("courriel", ""))]),
        _p("II — Nature et lieu de l'évènement", _H1),
        _formulaire([("F/ Type d'évènement", d.get("type_evenement", "")), ("G/ Localisation", d.get("localisation", "")),
                ("H/ Zone d'alerte — centre", d.get("centre", "")),
                ("H/ Zone d'alerte — rayon", f"{d.get('rayon_m')} m" if d.get("rayon_m") else "")]),
        _p("III — Choix du vecteur", _H1),
        _formulaire([("I/ SMS géolocalisé (160 caractères, 2G à 5G, sans signal sonore)", "Oui" if "SMS" in vecteurs else "Non"),
                ("J/ Diffusion cellulaire (600 caractères, 4G et 5G, signal sonore possible)",
                 "Oui" if "DIFFUSION_CELLULAIRE" in vecteurs else "Non")]),
        _p("IV — Message d'alerte", _H1),
        _formulaire([("K/ Durée de diffusion souhaitée", f"{d.get('duree_min') or 60} minutes"),
                ("L/ Message", message), ("Longueur", f"{len(message)} caractères")]),
        _p("V — Partie réservée à la préfecture", _H1),
        _formulaire([("M/ Personnel ayant traité la fiche", " "), ("N/ Déclenchement de l'alerte — date et heure", " ")]),
        _p("Toute fiche doit faire l'objet d'une relecture par un membre du corps préfectoral. Le déclenchement ou non "
           "doit être mentionné sur Synergi, accompagné de la présente fiche.", _NOTE),
    ]
    return _construire(blocs, "Demande FR-Alert", f"Demande FR-Alert — éditée par {edite_par}")


# ── Kit papier du poste de commandement (mode dégradé) ───────────────────────────────────────

def pdf_kit_papier(institution_nom: str) -> bytes:
    lignes_main_courante = [[str(n), "", "", "", "", "", "", ""] for n in range(1, 23)]
    lignes_suivi = [["", "", "", "", "", "", ""] for _ in range(18)]
    blocs = [
        _p(f"Kit papier du poste de commandement communal — {institution_nom}", _TITRE),
        _p("À imprimer à l'avance : si le courant ou le réseau tombe, la cellule continue sur papier (guide PCS 2024, "
           "annexe 8, « fonctionnement en mode dégradé »). Les pages se recopient ensuite dans l'application.", _SOUS_TITRE),
        _p("Main courante", _H1),
        _p("Crise : ____________________   Rédacteur : ____________________   Page ____", _CORPS),
        _tableau(["N°", "Heure", "Origine", "Descriptif", "Catégorie (I/D/A)", "Priorité", "Statut", "Échéance"],
                 lignes_main_courante, [10, 16, 40, 110, 28, 18, 22, 22]),
        _p("Catégorie : I = information, D = décision, A = action. Chaque information porte au minimum son heure et "
           "son origine.", _NOTE),
        PageBreak(),
        _p("Tableau de suivi des actions", _H1),
        _tableau(["Action décidée", "Chargé de", "Moyens", "Priorité", "Délai", "État", "Fait à"],
                 lignes_suivi, [90, 40, 50, 18, 25, 25, 18]),
        PageBreak(),
        _p("Compte rendu d'actions communales n° ____", _H1),
        _p("Date et heure : ____________   Participants : ______________________________________________", _CORPS),
        _formulaire([(libelle, "\n\n\n") for _, libelle in SECTIONS_COMPTE_RENDU[:-1]] + [("Décisions et plan d'action", "\n\n\n\n")]),
        PageBreak(),
        _p("Recueil des faits à l'alerte", _H1),
        _p("Indiquer les sources de l'information et les incertitudes (instruction Justice, annexe 1).", _NOTE),
        _formulaire([(libelle, "\n\n") for libelle in (
            "Appelant, fonction, date et heure de l'appel", "Quoi ? Nature de l'évènement", "Qui ? Entités concernées",
            "Quand ?", "Où ? Localisation", "Comment ? Origine, causes, facteur déclenchant", "Mesures prises",
            "Premier impact humain", "Premier impact sur les activités", "Premier impact image",
            "Présents sur site (internes)", "Présents sur site (secours, forces de l'ordre, médias)",
            "Sources et incertitudes")]),
        PageBreak(),
        _p("Demande de déclenchement de FR-Alert (à envoyer par courriel au préfet, puis appeler)", _H1),
        _formulaire([(libelle, "\n") for libelle in (
            "Saisine (date, heure)", "Demandeur, fonction, téléphone, courriel", "Type d'évènement", "Localisation",
            "Zone d'alerte : centre (adresse ou GPS) et rayon en mètres",
            "Vecteur : SMS géolocalisé (160 car.) / diffusion cellulaire (600 car.)", "Durée de diffusion (60 min par défaut)")]
               + [("Message", "ALERTE [nature]\nMessage du maire de [commune]\n[zone]\n1. \n2. \n3. \n"
                   "Respectez les consignes des autorités diffusées à la radio, la télévision, les médias sociaux et sur "
                   "les sites institutionnels.\nRestez en lieu sûr jusqu'à la fin de l'alerte.")]),
    ]
    return _construire(blocs, "Kit papier du PCC", f"Kit papier du poste de commandement — {institution_nom}", paysage=True)
