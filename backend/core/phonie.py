"""Plan de canaux phonie : talkies PMR446 et CB (13/12/2026).

Demande de Sylvain : pas de push-to-talk dans l'application (il dépend du réseau mobile, celui
qui tombe le premier), mais un plan de canaux pour les talkies que les réserves ont déjà.
Assista-Crise ne transmet rien en phonie : il attribue un canal à la cellule et à chaque équipe,
l'affiche sur les fiches et signale les conflits. L'écrit fait foi : ce qui est reçu en phonie
se porte à la main courante (origine « Phonie PMR446 / CB »).

- **PMR446** (analogique, sans licence, 0,5 W) : on s'en tient aux **8 premiers canaux**
  (446,00625 à 446,09375 MHz). Les talkies récents en ont 16, beaucoup de modèles grand public
  seulement 8 : demande de Sylvain, « reste simple ». Pas de code (CTCSS) par défaut : un canal
  par unité suffit ; un code n'est proposé que si deux unités doivent partager un canal, faute
  de place. Le code ne rend pas le canal privé : il coupe le haut-parleur sur les autres codes,
  mais le canal reste occupé. Le canal 1 est le réglage d'usine de tous les talkies : on l'évite.
- **CB** (27 MHz, sans licence en France) : 40 canaux CEPT. Le 9 est le canal d'urgence, le 19
  celui des routiers : jamais attribués d'office.

Le point de départ dans chaque liste dépend du code INSEE de la commune, pour que deux communes
voisines qui lancent la proposition automatique ne tombent pas sur les mêmes canaux.
"""
from collections import Counter, defaultdict

PMR446_CANAUX = range(1, 9)       # les 8 canaux que tous les talkies connaissent
#: En saisie manuelle (17/12/2026, demande des spécialistes) : les 16 canaux autorisés. La
#: proposition automatique reste sur les 8 premiers.
PMR446_CANAUX_MANUEL = range(1, 17)
PMR446_CODES = range(0, 39)       # 0 = sans code
CB_CANAUX = range(1, 41)
CB_MODULATIONS = ("FM", "AM", "USB", "LSB")
LIBELLES_MODULATION = {"FM": "FM", "AM": "AM", "USB": "BLU haute (USB)", "LSB": "BLU basse (LSB)"}

#: Tonalités CTCSS, numérotation commune à la plupart des talkies PMR446 (code 1 = 67,0 Hz).
CTCSS_HZ = (67.0, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5, 107.2,
            110.9, 114.8, 118.8, 123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 162.2,
            167.9, 173.8, 179.9, 186.2, 192.8, 203.5, 210.7, 218.1, 225.7, 233.6, 241.8, 250.3)

#: Fréquences CB CEPT en kHz (attention : le 23 est au-dessus du 24 et du 25).
CB_KHZ = (26965, 26975, 26985, 27005, 27015, 27025, 27035, 27055, 27065, 27075, 27085, 27105,
          27115, 27125, 27135, 27155, 27165, 27175, 27185, 27205, 27215, 27225, 27255, 27235,
          27245, 27265, 27275, 27285, 27295, 27305, 27315, 27325, 27335, 27345, 27355, 27365,
          27375, 27385, 27395, 27405)

CB_RESERVES = {9: "canal d'urgence", 19: "canal des routiers"}
PMR_DEFAUT = 1   # réglage d'usine


def frequence_pmr446(canal):
    """En MHz, à 5 décimales (446,00625 pour le canal 1)."""
    return round(446.00625 + (canal - 1) * 0.0125, 5)


def frequence_cb(canal):
    return CB_KHZ[canal - 1] / 1000


def _fr(nombre, decimales):
    return f"{nombre:.{decimales}f}".replace(".", ",")


def tonalite(code):
    return CTCSS_HZ[code - 1] if code else None


# ══ Lecture ══════════════════════════════════════════════════════════════════

def reglage(objet):
    """Le réglage phonie d'une équipe ou d'une institution (mêmes noms de champs)."""
    pmr = objet.phonie_pmr446_canal
    code = objet.phonie_pmr446_code or 0
    cb = objet.phonie_cb_canal
    modulation = objet.phonie_cb_modulation or "FM"
    return {
        "pmr446": None if pmr is None else {
            "canal": pmr, "code": code, "frequence_mhz": frequence_pmr446(pmr), "tonalite_hz": tonalite(code),
        },
        "cb": None if cb is None else {
            "canal": cb, "modulation": modulation, "frequence_mhz": frequence_cb(cb),
        },
        "libelle": libelle(objet),
    }


def libelle(objet):
    """« PMR446 canal 5 code 12 · CB 22 FM », ou "" : ce que lit un réserviste, sans unité."""
    morceaux = []
    if objet.phonie_pmr446_canal is not None:
        code = objet.phonie_pmr446_code or 0
        morceaux.append(f"PMR446 canal {objet.phonie_pmr446_canal}" + (f" code {code}" if code else " sans code"))
    if objet.phonie_cb_canal is not None:
        morceaux.append(f"CB canal {objet.phonie_cb_canal} {objet.phonie_cb_modulation or 'FM'}")
    return " · ".join(morceaux)


def libelle_detaille(objet):
    """Avec les fréquences, pour la fiche imprimée."""
    morceaux = []
    if objet.phonie_pmr446_canal is not None:
        canal, code = objet.phonie_pmr446_canal, objet.phonie_pmr446_code or 0
        texte = f"PMR446 canal {canal} ({_fr(frequence_pmr446(canal), 5)} MHz)"
        texte += f", code {code} ({_fr(tonalite(code), 1)} Hz)" if code else ", sans code"
        morceaux.append(texte)
    if objet.phonie_cb_canal is not None:
        canal = objet.phonie_cb_canal
        modulation = objet.phonie_cb_modulation or "FM"
        morceaux.append(f"CB canal {canal} {LIBELLES_MODULATION.get(modulation, modulation)} "
                        f"({_fr(frequence_cb(canal), 3)} MHz)")
    return " · ".join(morceaux)


# ══ Contrôles ════════════════════════════════════════════════════════════════

def avertissements_reglage(objet):
    """Ce qui gêne dans un réglage pris seul (canal d'usine, canaux CB réservés)."""
    messages = []
    if objet.phonie_pmr446_canal == PMR_DEFAUT:
        messages.append("PMR446 canal 1 : c'est le réglage d'usine de tous les talkies, "
                        "le canal le plus encombré.")
    if (objet.phonie_pmr446_canal or 0) > 8:
        messages.append(f"PMR446 canal {objet.phonie_pmr446_canal} : certains talkies n'ont que 8 canaux.")
    if objet.phonie_cb_canal in CB_RESERVES:
        messages.append(f"CB canal {objet.phonie_cb_canal} : {CB_RESERVES[objet.phonie_cb_canal]}, "
                        "à laisser libre.")
    return messages


def conflits(unites):
    """`unites` : liste de (nom, objet). Rend les conflits du plan, en phrases.

    - même canal PMR446 ET même code : les deux unités s'entendent, c'est une erreur ;
    - même canal PMR446, codes différents : elles ne s'entendent pas mais se gênent (une seule
      conversation à la fois) ;
    - même canal CB : elles s'entendent.
    """
    par_pmr = defaultdict(list)
    par_cb = defaultdict(list)
    for nom, o in unites:
        if o.phonie_pmr446_canal is not None:
            par_pmr[o.phonie_pmr446_canal].append((nom, o.phonie_pmr446_code or 0))
        if o.phonie_cb_canal is not None:
            par_cb[o.phonie_cb_canal].append(nom)
    resultat = []
    for canal, liste in sorted(par_pmr.items()):
        if len(liste) < 2:
            continue
        par_code = defaultdict(list)
        for nom, code in liste:
            par_code[code].append(nom)
        for code, noms in sorted(par_code.items()):
            if len(noms) > 1:
                resultat.append({"gravite": "erreur", "systeme": "PMR446", "canal": canal, "noms": noms,
                                 "texte": f"PMR446 canal {canal} " + (f"code {code}" if code else "sans code")
                                          + f" : {', '.join(noms)} s'entendent entre eux."})
        if len(par_code) > 1:
            noms = [n for n, _ in liste]
            resultat.append({"gravite": "attention", "systeme": "PMR446", "canal": canal, "noms": noms,
                             "texte": f"PMR446 canal {canal} partagé par {', '.join(noms)} : codes différents, "
                                      "mais une seule conversation à la fois."})
    for canal, noms in sorted(par_cb.items()):
        if len(noms) > 1:
            resultat.append({"gravite": "erreur", "systeme": "CB", "canal": canal, "noms": noms,
                             "texte": f"CB canal {canal} : {', '.join(noms)} s'entendent entre eux."})
    return resultat


# ══ Proposition automatique ══════════════════════════════════════════════════

def _decalage(commune_code, modulo):
    chiffres = "".join(ch for ch in (commune_code or "") if ch.isdigit())
    return int(chiffres) % modulo if chiffres else 0


def proposer(unites, commune_code=""):
    """Donne un canal PMR446 (sans code s'il reste un canal libre) et un canal CB FM à chaque unité qui n'en a pas.

    `unites` : objets (équipe ou institution), dans l'ordre de priorité ; ceux qui ont déjà un
    canal le gardent. Modifie les objets sans les enregistrer ; rend la liste des modifiés.
    """
    pool_pmr = [c for c in PMR446_CANAUX if c != PMR_DEFAUT]
    d = _decalage(commune_code, len(pool_pmr))
    pool_pmr = pool_pmr[d:] + pool_pmr[:d]
    pool_cb = [c for c in CB_CANAUX if c not in CB_RESERVES]
    d = _decalage(commune_code, len(pool_cb))
    pool_cb = pool_cb[d:] + pool_cb[:d]
    premier_code = 1 + _decalage(commune_code, 38)

    usage_pmr = Counter(o.phonie_pmr446_canal for o in unites if o.phonie_pmr446_canal is not None)
    codes_pris = defaultdict(set)
    for o in unites:
        if o.phonie_pmr446_canal is not None:
            codes_pris[o.phonie_pmr446_canal].add(o.phonie_pmr446_code or 0)
    usage_cb = Counter(o.phonie_cb_canal for o in unites if o.phonie_cb_canal is not None)

    modifies = []
    for o in unites:
        change = False
        if o.phonie_pmr446_canal is None:
            canal = min(pool_pmr, key=lambda c: (usage_pmr[c], pool_pmr.index(c)))
            # Sans code tant que le canal est libre ; un code seulement pour le partager.
            code = 0 if not usage_pmr[canal] else next(
                ((premier_code - 1 + i) % 38 + 1 for i in range(38)
                 if ((premier_code - 1 + i) % 38 + 1) not in codes_pris[canal]), 0)
            o.phonie_pmr446_canal, o.phonie_pmr446_code = canal, code
            usage_pmr[canal] += 1
            codes_pris[canal].add(code)
            change = True
        if o.phonie_cb_canal is None:
            canal = min(pool_cb, key=lambda c: (usage_cb[c], pool_cb.index(c)))
            o.phonie_cb_canal, o.phonie_cb_modulation = canal, "FM"
            usage_cb[canal] += 1
            change = True
        if change:
            modifies.append(o)
    return modifies


CHAMPS = ("phonie_pmr446_canal", "phonie_pmr446_code", "phonie_cb_canal", "phonie_cb_modulation")


def valider(donnees):
    """Contrôle une saisie {champ: valeur} ; rend {champ: valeur propre} ou lève ValueError."""
    propre = {}
    for champ in CHAMPS:
        if champ not in donnees:
            continue
        v = donnees[champ]
        if champ == "phonie_cb_modulation":
            v = (v or "FM").upper()
            if v not in CB_MODULATIONS:
                raise ValueError("Modulation CB : FM, AM, USB ou LSB.")
        else:
            if v in ("", None):
                v = 0 if champ == "phonie_pmr446_code" else None
            else:
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    raise ValueError("Un numéro de canal ou de code est attendu.")
                bornes = {"phonie_pmr446_canal": PMR446_CANAUX_MANUEL, "phonie_pmr446_code": PMR446_CODES,
                          "phonie_cb_canal": CB_CANAUX}[champ]
                if v not in bornes:
                    raise ValueError({"phonie_pmr446_canal": "Canal PMR446 : de 1 à 16.",
                                      "phonie_pmr446_code": "Code CTCSS : de 0 (sans code) à 38.",
                                      "phonie_cb_canal": "Canal CB : de 1 à 40."}[champ])
        propre[champ] = v
    return propre
