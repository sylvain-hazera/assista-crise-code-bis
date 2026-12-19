"""Format canonique d'un numéro de téléphone, pour qu'il traverse n'importe quel fournisseur.

Demande de Sylvain du 12/11/2026 : « prévois un nouveau format d'enregistrement des numéros de
portable, et prévois le complet pour être compatible ensuite toutes solutions ».

**Le format retenu est E.164** — `+262692123456` : indicatif pays, puis le numéro national sans
son zéro de préfixe, sans espace ni ponctuation. C'est la seule écriture qu'acceptent sans
discuter Brevo, Twilio, OVH, Orange Contact Everyone et les autres. Chaque fournisseur a
ensuite sa manie (Brevo veut le même numéro **sans** le « + »), mais tous savent partir d'E.164 :
c'est au moment d'appeler l'API qu'on retire ce qu'il faut, pas au moment d'enregistrer.

**Pourquoi un format d'enregistrement et pas seulement de conversion.** Jusqu'ici chacun
saisissait « 06 12 34 56 78 » et la conversion se faisait à l'envoi. Trois ennuis :

1. on ne sait pas, en lisant la base, si « 0692… » est un portable réunionnais ou une erreur de
   saisie métropolitaine — l'information de pays est perdue à la saisie et devinée trop tard ;
2. un numéro étranger (un renfort belge, un prestataire suisse) n'avait aucune façon correcte
   d'être saisi ;
3. la même conversion devait être refaite par chaque fournisseur, avec ses propres bogues.

**L'outre-mer n'est pas en +33**, et c'est le piège qui a motivé tout ceci : un portable
réunionnais « 0692 12 34 56 » converti en « 33692… » part vers un numéro métropolitain qui
n'est pas le sien. Le projet a un satellite à La Réunion.

**On ne jette jamais ce qu'on ne sait pas lire.** Un numéro qui n'entre pas dans le moule est
conservé tel quel, et `est_canonique` dit simplement qu'il ne l'est pas : écraser la saisie de
quelqu'un par une interprétation hasardeuse ferait perdre le seul moyen de le joindre.
"""
import re

#: Indicatif pays par préfixe national français, pour les numéros saisis en dix chiffres.
#: Le préfixe est CONSERVÉ après l'indicatif (« 0692… » → « +262692… ») : le zéro initial est
#: le préfixe national, pas un chiffre du numéro.
INDICATIFS_OUTRE_MER = {
    "0590": "590", "0690": "590", "0691": "590",   # Guadeloupe, Saint-Martin, Saint-Barthélemy
    "0596": "596", "0696": "596", "0697": "596",   # Martinique
    "0594": "594", "0694": "594",                  # Guyane
    "0262": "262", "0692": "262", "0693": "262",   # La Réunion
    "0269": "262", "0639": "262",                  # Mayotte
}
INDICATIF_DEFAUT = "33"

#: Territoires à numéros locaux courts, saisis sans indicatif ni zéro (19/12/2026), et leur
#: longueur : six chiffres en Nouvelle-Calédonie (+687), à Wallis-et-Futuna (+681) et à
#: Saint-Pierre-et-Miquelon (+508), huit en Polynésie française (+689). Reconnus seulement sur
#: une instance de ces territoires (TERRITOIRE_INSTANCE) ou quand l'appelant passe leur
#: indicatif : ailleurs, six chiffres restent une saisie incomplète, conservée telle quelle,
#: plutôt qu'un numéro inventé à qui partirait une alerte.
NUMEROS_LOCAUX_COURTS = {"687": 6, "681": 6, "508": 6, "689": 8}
INDICATIFS_LOCAUX_COURTS = tuple(NUMEROS_LOCAUX_COURTS)
CHIFFRES_LOCAUX_PACIFIQUE = 6


def indicatif_selon(*codes):
    """L'indicatif à donner à un numéro local court d'après ce qu'on sait de la personne ou de
    la structure (19/12/2026) : un code de département, de commune ou un code postal en 988
    donne « 687 ». Sert sur le central, où rien d'autre ne dit qu'un numéro est calédonien.
    Rend INDICATIF_DEFAUT sinon (sans effet sur un numéro court : il reste tel quel)."""
    from .territoires import TERRITOIRES, departement_de_commune

    for code in codes:
        code = str(code or "").strip()
        if not code:
            continue
        dep = code if len(code) <= 3 else departement_de_commune(code)
        t = TERRITOIRES.get(dep)
        if t is not None and t.indicatif in NUMEROS_LOCAUX_COURTS:
            return t.indicatif
    return INDICATIF_DEFAUT


def _indicatif_local_court(indicatif_defaut):
    if indicatif_defaut in INDICATIFS_LOCAUX_COURTS:
        return indicatif_defaut
    from .territoires import territoire_instance

    t = territoire_instance()
    return t.indicatif if t.indicatif in NUMEROS_LOCAUX_COURTS else None

#: Longueurs admises pour la partie chiffrée d'un E.164 (recommandation UIT : 15 au plus).
LONGUEUR_MIN, LONGUEUR_MAX = 8, 15

_NON_CHIFFRE = re.compile(r"[^0-9+]")
_E164 = re.compile(r"^\+[1-9][0-9]{%d,%d}$" % (LONGUEUR_MIN - 1, LONGUEUR_MAX - 1))


def est_canonique(numero):
    """Vrai si ce numéro est déjà en E.164 (`+` suivi de 8 à 15 chiffres)."""
    return bool(numero) and bool(_E164.match(numero.strip()))


def normaliser(numero, indicatif_defaut=INDICATIF_DEFAUT):
    """Rend le numéro en E.164, ou `None` si rien d'exploitable n'en ressort.

    `indicatif_defaut` ne sert qu'aux saisies locales sans indicatif, et seulement quand le
    préfixe n'est pas celui d'un territoire d'outre-mer — qui a le sien.
    """
    if not numero:
        return None
    brut = _NON_CHIFFRE.sub("", str(numero))
    if not brut:
        return None

    if brut.startswith("+"):
        chiffres = brut[1:]
    elif brut.startswith("00"):
        chiffres = brut[2:]
    elif brut.startswith("0") and len(brut) == 10:
        # Dix chiffres en 0 : un numéro français, même pour une personne de Nouvelle-Calédonie
        # (un portable de métropole reste en +33).
        national = INDICATIF_DEFAUT if indicatif_defaut in INDICATIFS_LOCAUX_COURTS else indicatif_defaut
        chiffres = INDICATIFS_OUTRE_MER.get(brut[:4], national) + brut[1:]
    elif brut.startswith("0"):
        # Dix chiffres est la seule longueur nationale française interprétable sans risque.
        # Un « 0 » suivi d'autre chose est une saisie incomplète ou étrangère : on ne devine pas.
        return None
    elif brut.isdigit() and len(brut) in (6, 8) and NUMEROS_LOCAUX_COURTS.get(
            _indicatif_local_court(indicatif_defaut) or "") == len(brut):
        # Numéro local court du territoire (six ou huit chiffres selon le territoire).
        chiffres = _indicatif_local_court(indicatif_defaut) + brut
    elif brut.isdigit() and len(brut) == 6:
        # Six chiffres sans territoire connu : saisie incomplète, on ne devine pas.
        return None
    else:
        chiffres = brut

    if not chiffres.isdigit() or not LONGUEUR_MIN <= len(chiffres) <= LONGUEUR_MAX:
        return None
    if chiffres.startswith("0"):
        return None
    return "+" + chiffres


def pour_fournisseur(numero, avec_plus=False):
    """Le numéro tel que l'API d'un fournisseur l'attend.

    Brevo veut les chiffres seuls ; d'autres exigent le « + ». La différence se règle ici,
    une fois, plutôt que dans chaque adaptateur."""
    canonique = normaliser(numero)
    if canonique is None:
        return None
    return canonique if avec_plus else canonique[1:]


def afficher(numero):
    """Écriture lisible : « 06 12 34 56 78 » en France, l'E.164 tel quel ailleurs.

    Un numéro stocké en E.164 ne se lit pas à l'œil sur une fiche imprimée à 3 h du matin —
    c'est l'unique raison d'être de cette fonction. Elle n'est jamais utilisée pour envoyer."""
    canonique = normaliser(numero)
    if canonique is None:
        return numero or ""
    chiffres = canonique[1:]
    for prefixe, indicatif in (("33", "33"), *((v, v) for v in sorted(set(
            INDICATIFS_OUTRE_MER.values()), key=len, reverse=True))):
        if chiffres.startswith(indicatif):
            national = "0" + chiffres[len(indicatif):]
            if len(national) == 10:
                return " ".join(national[i:i + 2] for i in range(0, 10, 2))
            break
    # Nouvelle-Calédonie, Wallis-et-Futuna, Saint-Pierre-et-Miquelon, Polynésie : l'écriture
    # locale, « +687 79.12.34 », « +689 87.12.34.56 ».
    for indicatif, longueur in NUMEROS_LOCAUX_COURTS.items():
        if chiffres.startswith(indicatif) and len(chiffres) == len(indicatif) + longueur:
            local = chiffres[len(indicatif):]
            return f"+{indicatif} " + ".".join(local[i:i + 2] for i in range(0, longueur, 2))
    return canonique
