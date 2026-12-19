"""Plans de canaux radio et parc radio (17/12/2026).

Un plan = la liste des mémoires à charger dans les radios de la structure. Chaque canal est
contrôlé selon sa famille :

- **PMR446** : les 16 canaux analogiques autorisés (446,00625 à 446,19375 MHz), sans relais,
  0,5 W au plus ;
- **CB** : les 40 canaux CEPT, en FM, AM ou BLU ; le 9 (urgence) et le 19 (routiers) sont
  signalés ;
- **Radioamateur** : émission dans les bandes attribuées en France ;
- **PMR professionnel, DMR** : fréquences libres, la licence ANFR fait foi.

Radioamateur, pro et DMR portent un avertissement : réservés aux personnes titulaires d'un
certificat d'opérateur ou d'une autorisation. La plateforme le rappelle, elle ne l'interdit pas
(décision de Sylvain : « seuls le public averti / autorisé peut s'en servir »).

Le plan s'exporte au format CSV de CHIRP (le logiciel libre de programmation des radios) et
s'importe depuis lui.
"""
import csv
import io
from decimal import Decimal, InvalidOperation

from .phonie import CB_KHZ, CB_RESERVES, CTCSS_HZ

FAMILLES_LICENCE = ("AMATEUR", "PRO", "DMR")
AVERTISSEMENT_LICENCE = ("Canaux radioamateur, PMR professionnel ou DMR : réservés aux personnes titulaires "
                         "d'un certificat d'opérateur radioamateur ou d'une autorisation de l'ANFR. "
                         "Émettre sans autorisation est interdit.")
FAMILLES_RADIO = ("MESHTASTIC", "MESHCORE", "PMR446", "CB", "AMATEUR", "PRO", "DMR")
MODES = ("FM", "NFM", "AM", "USB", "LSB", "DMR")

PMR446_MHZ = [Decimal("446.00625") + Decimal("0.0125") * i for i in range(16)]
CB_MHZ = [Decimal(k) / 1000 for k in CB_KHZ]

#: Bandes radioamateur en France (MHz), émission comprise.
BANDES_AMATEUR = (
    (1.810, 1.850), (3.500, 3.800), (5.3515, 5.3665), (7.000, 7.200), (10.100, 10.150), (14.000, 14.350),
    (18.068, 18.168), (21.000, 21.450), (24.890, 24.990), (28.000, 29.700), (50.000, 52.000),
    (144.000, 146.000), (430.000, 440.000), (1240.000, 1300.000),
)

#: Codes DCS standard (octal, tels qu'écrits sur les radios).
DCS_CODES = (23, 25, 26, 31, 32, 36, 43, 47, 51, 53, 54, 65, 71, 72, 73, 74, 114, 115, 116, 122, 125, 131,
             132, 134, 143, 145, 152, 155, 156, 162, 165, 172, 174, 205, 212, 223, 225, 226, 243, 244, 245,
             246, 251, 252, 255, 261, 263, 265, 266, 271, 274, 306, 311, 315, 325, 331, 332, 343, 346, 351,
             356, 364, 365, 371, 411, 412, 413, 423, 431, 432, 445, 446, 452, 454, 455, 462, 464, 465, 466,
             503, 506, 516, 523, 526, 532, 546, 565, 606, 612, 624, 627, 631, 632, 654, 662, 664, 703, 712,
             723, 731, 732, 734, 743, 754)

#: ANZ (915-928 MHz) pour la Nouvelle-Calédonie (19/12/2026), bande à confirmer sur place.
MESHTASTIC_REGIONS = ("EU_868", "EU_433", "ANZ")
MESHTASTIC_PRESETS = ("LONG_FAST", "LONG_SLOW", "LONG_MODERATE", "VERY_LONG_SLOW", "MEDIUM_SLOW", "MEDIUM_FAST",
                      "SHORT_SLOW", "SHORT_FAST", "SHORT_TURBO")


class ErreurCanal(ValueError):
    pass


def _decimal(valeur, libelle, obligatoire=False):
    if valeur in (None, ""):
        if obligatoire:
            raise ErreurCanal(f"{libelle} : valeur attendue.")
        return None
    try:
        return Decimal(str(valeur).replace(",", ".").strip())
    except InvalidOperation:
        raise ErreurCanal(f"{libelle} : nombre attendu.")


def _entier(valeur, libelle):
    if valeur in (None, ""):
        return None
    try:
        return int(str(valeur).strip())
    except ValueError:
        raise ErreurCanal(f"{libelle} : nombre entier attendu.")


def canal_pmr446(frequence):
    """Le numéro du canal PMR446 (1 à 16), ou None."""
    return next((i + 1 for i, f in enumerate(PMR446_MHZ) if f == frequence), None)


def canal_cb(frequence):
    return next((i + 1 for i, f in enumerate(CB_MHZ) if f == frequence), None)


def en_bande_amateur(frequence):
    f = float(frequence)
    return any(a <= f <= b for a, b in BANDES_AMATEUR)


def frequence_emission(c):
    """La fréquence sur laquelle la radio émet, ou None (réception seule)."""
    if c["duplex"] == "off":
        return None
    if c["duplex"] == "split":
        return c["decalage"]
    if c["duplex"] in ("+", "-") and c["decalage"] is not None:
        return c["frequence"] + c["decalage"] if c["duplex"] == "+" else c["frequence"] - c["decalage"]
    return c["frequence"]


def deviner_famille(frequence, mode=""):
    if mode == "DMR":
        return "DMR"
    if canal_pmr446(frequence):
        return "PMR446"
    if canal_cb(frequence):
        return "CB"
    if en_bande_amateur(frequence):
        return "AMATEUR"
    return "PRO"


def valider_canal(d):
    """Contrôle un canal saisi ; rend {champ: valeur propre} ou lève ErreurCanal.

    Pour le PMR446 et la CB, `canal` (le numéro) suffit : la fréquence en est déduite."""
    famille = str(d.get("famille") or "").upper()
    mode = str(d.get("mode") or "FM").upper()
    if mode not in MODES:
        raise ErreurCanal("Mode : FM, NFM, AM, USB, LSB ou DMR.")
    frequence = _decimal(d.get("frequence"), "Fréquence")
    numero = _entier(d.get("canal"), "Canal")
    if frequence is None and numero is not None:
        if famille == "PMR446" and 1 <= numero <= 16:
            frequence = PMR446_MHZ[numero - 1]
        elif famille == "CB" and 1 <= numero <= 40:
            frequence = CB_MHZ[numero - 1]
    if frequence is None:
        raise ErreurCanal("Fréquence (MHz) attendue.")
    if not famille:
        famille = deviner_famille(frequence, mode)
    if famille not in ("PMR446", "CB", "AMATEUR", "PRO", "DMR"):
        raise ErreurCanal("Famille inconnue.")
    if not (Decimal("1") <= frequence <= Decimal("3000")):
        raise ErreurCanal("Fréquence hors des limites (1 à 3000 MHz).")
    c = {
        "famille": famille, "mode": mode, "frequence": frequence.quantize(Decimal("0.00001")),
        "nom": str(d.get("nom") or "").strip()[:16],
        "duplex": str(d.get("duplex") or "").strip().lower().replace("plus", "+").replace("moins", "-"),
        "decalage": _decimal(d.get("decalage"), "Décalage"),
        "tonalite_tx": _decimal(d.get("tonalite_tx"), "Tonalité d'émission"),
        "tonalite_rx": _decimal(d.get("tonalite_rx"), "Tonalité de réception"),
        "dcs_tx": _entier(d.get("dcs_tx"), "DCS d'émission"),
        "dcs_rx": _entier(d.get("dcs_rx"), "DCS de réception"),
        "dcs_polarite": str(d.get("dcs_polarite") or "NN").upper(),
        "puissance": str(d.get("puissance") or "").strip()[:10],
        "dmr_couleur": _entier(d.get("dmr_couleur"), "Code couleur DMR"),
        "dmr_slot": _entier(d.get("dmr_slot"), "Slot DMR"),
        "dmr_groupe": _entier(d.get("dmr_groupe"), "Groupe DMR"),
        "commentaire": str(d.get("commentaire") or "").strip()[:200],
    }
    if c["duplex"] not in ("", "+", "-", "split", "off"):
        raise ErreurCanal("Duplex : vide (simplex), +, -, split ou off.")
    if c["duplex"] in ("+", "-", "split") and c["decalage"] is None:
        raise ErreurCanal("Relais : indiquez le décalage (ou la fréquence d'émission en split).")
    if c["duplex"] == "":
        c["decalage"] = None
    for cle in ("tonalite_tx", "tonalite_rx"):
        if c[cle] is not None and float(c[cle]) not in CTCSS_HZ:
            raise ErreurCanal(f"Tonalité {c[cle]} Hz : ce n'est pas une tonalité CTCSS standard.")
    for cle in ("dcs_tx", "dcs_rx"):
        if c[cle] is not None and c[cle] not in DCS_CODES:
            raise ErreurCanal(f"Code DCS {c[cle]:03d} : ce n'est pas un code standard.")
    if c["tonalite_tx"] is not None and c["dcs_tx"] is not None or c["tonalite_rx"] is not None and c["dcs_rx"] is not None:
        raise ErreurCanal("Un code CTCSS ou un code DCS, pas les deux dans le même sens.")
    if c["dcs_polarite"] not in ("NN", "NR", "RN", "RR"):
        raise ErreurCanal("Polarité DCS : NN, NR, RN ou RR.")

    if famille == "PMR446":
        if canal_pmr446(c["frequence"]) is None:
            raise ErreurCanal("PMR446 : seuls les 16 canaux de 446,00625 à 446,19375 MHz sont autorisés.")
        if c["duplex"] not in ("", "off"):
            raise ErreurCanal("PMR446 : pas de relais.")
        if mode not in ("FM", "NFM"):
            raise ErreurCanal("PMR446 : en FM.")
        watts = _decimal(c["puissance"].lower().replace("w", ""), "Puissance") if any(ch.isdigit() for ch in c["puissance"]) else None
        if watts is not None and watts > Decimal("0.5"):
            raise ErreurCanal("PMR446 : 0,5 W au plus.")
    elif famille == "CB":
        if canal_cb(c["frequence"]) is None:
            raise ErreurCanal("CB : seuls les 40 canaux CEPT (26,965 à 27,405 MHz).")
        if mode not in ("FM", "AM", "USB", "LSB"):
            raise ErreurCanal("CB : FM, AM ou BLU.")
        if c["duplex"] not in ("", "off"):
            raise ErreurCanal("CB : pas de relais.")
    elif famille == "AMATEUR":
        emission = frequence_emission(c)
        if emission is not None and not en_bande_amateur(emission):
            raise ErreurCanal(f"Radioamateur : {emission} MHz est hors des bandes attribuées en France.")
    if famille == "DMR" or mode == "DMR":
        if c["dmr_couleur"] is None or not (0 <= c["dmr_couleur"] <= 15):
            raise ErreurCanal("DMR : code couleur de 0 à 15.")
        if c["dmr_slot"] not in (1, 2):
            raise ErreurCanal("DMR : slot 1 ou 2.")
    return c


def avertissements_canal(c):
    """Ce qui mérite d'être lu sans être une erreur."""
    messages = []
    if c["famille"] in FAMILLES_LICENCE:
        messages.append("Réservé aux personnes autorisées (certificat ou licence).")
    if c["famille"] == "PMR446":
        n = canal_pmr446(c["frequence"])
        if n == 1:
            messages.append("Canal 1 : réglage d'usine de tous les talkies, le plus encombré.")
        if n and n > 8:
            messages.append("Canal au-delà de 8 : certains talkies n'ont que 8 canaux.")
    if c["famille"] == "CB":
        n = canal_cb(c["frequence"])
        if n in CB_RESERVES:
            messages.append(f"CB {n} : {CB_RESERVES[n]}, à laisser libre.")
    return messages


def valider_mesh(mesh):
    """{"meshtastic": {region, preset, slot}, "meshcore": {frequence, bw, sf, cr}} ; parties facultatives."""
    if not mesh:
        return {}
    if not isinstance(mesh, dict):
        raise ErreurCanal("Réglages mesh invalides.")
    propre = {}
    mt = mesh.get("meshtastic") or {}
    if any(v not in (None, "") for v in mt.values()):
        from .territoires import territoire_instance
        region = str(mt.get("region") or territoire_instance().region_meshtastic).upper()
        preset = str(mt.get("preset") or "LONG_FAST").upper()
        if region not in MESHTASTIC_REGIONS:
            raise ErreurCanal("Meshtastic : région EU_868, EU_433 ou ANZ.")
        if preset not in MESHTASTIC_PRESETS:
            raise ErreurCanal("Meshtastic : preset inconnu.")
        slot = _entier(mt.get("slot"), "Meshtastic : emplacement de fréquence")
        if slot is not None and not (0 <= slot <= 200):
            raise ErreurCanal("Meshtastic : emplacement de fréquence de 0 à 200 (0 = celui par défaut).")
        propre["meshtastic"] = {"region": region, "preset": preset, "slot": slot}
    mc = mesh.get("meshcore") or {}
    if any(v not in (None, "") for v in mc.values()):
        frequence = _decimal(mc.get("frequence"), "MeshCore : fréquence", obligatoire=True)
        if not (Decimal("433") <= frequence <= Decimal("435") or Decimal("863") <= frequence <= Decimal("870")):
            raise ErreurCanal("MeshCore : fréquence en 433 ou 863-870 MHz.")
        bw = _decimal(mc.get("bw") or "62.5", "MeshCore : largeur de bande")
        if bw not in (Decimal("62.5"), Decimal("125"), Decimal("250"), Decimal("500")):
            raise ErreurCanal("MeshCore : largeur 62,5, 125, 250 ou 500 kHz.")
        sf = _entier(mc.get("sf") or 8, "MeshCore : SF")
        cr = _entier(mc.get("cr") or 8, "MeshCore : CR")
        if not (5 <= sf <= 12) or not (5 <= cr <= 8):
            raise ErreurCanal("MeshCore : SF de 5 à 12, CR de 5 à 8.")
        propre["meshcore"] = {"frequence": str(frequence), "bw": str(bw), "sf": sf, "cr": cr}
    return propre


# ══ CHIRP ════════════════════════════════════════════════════════════════════

COLONNES_CHIRP = ["Location", "Name", "Frequency", "Duplex", "Offset", "Tone", "rToneFreq", "cToneFreq",
                  "DtcsCode", "DtcsPolarity", "RxDtcsCode", "CrossMode", "Mode", "TStep", "Skip", "Power",
                  "Comment", "URCALL", "RPT1CALL", "RPT2CALL", "DVCODE"]


def _pas(frequence):
    khz = frequence * 1000
    for pas in (Decimal("12.5"), Decimal("6.25"), Decimal("5"), Decimal("2.5")):
        if khz % pas == 0:
            return f"{pas:.2f}"
    return "5.00"


def _tonalites_chirp(c):
    """(Tone, rToneFreq, cToneFreq, DtcsCode, RxDtcsCode, CrossMode) selon la convention CHIRP."""
    ttx, trx, dtx, drx = c.tonalite_tx, c.tonalite_rx, c.dcs_tx, c.dcs_rx
    r, cc, dc, rdc = "88.5", "88.5", "023", "023"
    if ttx is None and trx is None and dtx is None and drx is None:
        return "", r, cc, dc, rdc, "Tone->Tone"
    if dtx is not None and drx is not None and dtx == drx and ttx is None and trx is None:
        return "DTCS", r, cc, f"{dtx:03d}", f"{drx:03d}", "Tone->Tone"
    if ttx is not None and trx is None and dtx is None and drx is None:
        return "Tone", f"{ttx:.1f}", cc, dc, rdc, "Tone->Tone"
    if ttx is not None and trx is not None and ttx == trx:
        return "TSQL", f"{ttx:.1f}", f"{trx:.1f}", dc, rdc, "Tone->Tone"
    # Le reste : réglages croisés.
    emission = "Tone" if ttx is not None else "DTCS" if dtx is not None else ""
    reception = "Tone" if trx is not None else "DTCS" if drx is not None else ""
    return ("Cross", f"{ttx:.1f}" if ttx is not None else r, f"{trx:.1f}" if trx is not None else cc,
            f"{dtx:03d}" if dtx is not None else dc, f"{drx:03d}" if drx is not None else rdc, f"{emission}->{reception}")


def exporter_chirp(plan):
    sortie = io.StringIO()
    ecrivain = csv.writer(sortie, lineterminator="\r\n")
    ecrivain.writerow(COLONNES_CHIRP)
    for c in plan.canaux.all().order_by("position"):
        tone, r, cc, dc, rdc, croise = _tonalites_chirp(c)
        decalage = ""
        if c.duplex in ("+", "-", "split") and c.decalage is not None:
            decalage = f"{c.decalage:.6f}"
        ecrivain.writerow([c.position, c.nom, f"{c.frequence:.6f}", c.duplex, decalage or "0.000000", tone, r, cc, dc,
                           c.dcs_polarite or "NN", rdc, croise, c.mode, _pas(c.frequence), "", c.puissance,
                           c.commentaire, "", "", "", ""])
    return sortie.getvalue()


def _depuis_chirp(ligne):
    """Une ligne CHIRP -> données de canal (avant validation)."""
    def v(cle):
        return (ligne.get(cle) or "").strip()
    tone, croise = v("Tone"), v("CrossMode") or "Tone->Tone"
    d = {"nom": v("Name"), "frequence": v("Frequency"), "duplex": v("Duplex"), "mode": v("Mode") or "FM",
         "puissance": v("Power"), "commentaire": v("Comment"), "dcs_polarite": v("DtcsPolarity") or "NN"}
    if d["duplex"] in ("+", "-", "split"):
        d["decalage"] = v("Offset")
    if tone == "Tone":
        d["tonalite_tx"] = v("rToneFreq")
    elif tone == "TSQL":
        d["tonalite_tx"] = d["tonalite_rx"] = v("cToneFreq") or v("rToneFreq")
    elif tone == "DTCS":
        d["dcs_tx"] = d["dcs_rx"] = v("DtcsCode")
    elif tone == "Cross":
        emission, _, reception = croise.partition("->")
        if emission == "Tone":
            d["tonalite_tx"] = v("rToneFreq")
        elif emission == "DTCS":
            d["dcs_tx"] = v("DtcsCode")
        if reception == "Tone":
            d["tonalite_rx"] = v("cToneFreq")
        elif reception == "DTCS":
            d["dcs_rx"] = v("RxDtcsCode")
    if d["mode"] not in MODES:
        d["mode"] = "FM"
    return d


def lire_chirp(contenu):
    """Rend ([(position, canal propre)], [(numéro de ligne, message)])."""
    texte = contenu.lstrip("\ufeff")
    lecteur = csv.DictReader(io.StringIO(texte))
    if not lecteur.fieldnames or "Frequency" not in lecteur.fieldnames:
        raise ErreurCanal("Ce n'est pas un fichier CHIRP : la colonne « Frequency » manque.")
    bons, erreurs = [], []
    for numero, ligne in enumerate(lecteur, start=2):
        if not (ligne.get("Frequency") or "").strip():
            continue
        try:
            position = int((ligne.get("Location") or "").strip() or 0)
            canal = valider_canal(_depuis_chirp(ligne))
            bons.append((position, canal))
        except (ErreurCanal, ValueError) as e:
            erreurs.append((numero, str(e)))
    return bons, erreurs
