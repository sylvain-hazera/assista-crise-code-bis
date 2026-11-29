"""Tableau radio MeshCore (23/11/2026) : ce que les observateurs MQTT, le flux CoreScope, la
cartographie publique et nos companions ont recueilli, enfin affiché.

Rien n'est inventé ici : chaque bloc lit une table déjà remplie.
- **Trafic** : `CompteurPaquetsMeshCore` (trames décodées par type, par récepteur, par heure ;
  écrit par le service des observateurs et par nos companions, purgé à 30 jours).
- **Liaisons** : `LiaisonMeshCore` (réception directe avec SNR, relais consécutifs d'un chemin).
- **Relais publics** : `NoeudPublicMeshCore` (cartographie importée d'une instance CoreScope).
- **Observateurs** : `EtatObservateurMeshCore` (leurs messages d'état) et les sources
  configurées (`SourceObservateurMeshCore`, sans jamais leurs identifiants de connexion).
"""
import datetime
from collections import defaultdict

from django.db.models import Count, Max, Sum
from django.utils import timezone

FENETRES = {"6h": datetime.timedelta(hours=6), "24h": datetime.timedelta(hours=24), "7j": datetime.timedelta(days=7)}
#: Les valeurs d'état que l'écran sait nommer, si l'observateur les publie (voir EtatObservateurMeshCore).
MESURES_CONNUES = ("battery_mv", "noise_floor", "uptime_secs", "last_rssi", "last_snr", "recv", "sent")
SILENCE = datetime.timedelta(hours=1)


def _connues(mesures):
    """Les valeurs que l'écran sait nommer, au premier niveau ou dans un sous-objet
    (« stats.battery_mv » se lit comme « battery_mv »)."""
    connues = {}
    for cle, valeur in (mesures or {}).items():
        if cle == "_cles" or not isinstance(valeur, (int, float)):
            continue
        nom = cle.rsplit(".", 1)[-1]
        if nom in MESURES_CONNUES and nom not in connues:
            connues[nom] = valeur
    return connues


def _noms(cles, environment):
    """Le nom de chaque clé publique (ou préfixe) : cartographie publique, companions, contacts,
    observateurs qui se nomment eux-mêmes."""
    from .models import CompagnonMeshCore, ContactMeshCore, EtatObservateurMeshCore, NoeudPublicMeshCore

    cles = {c.lower() for c in cles if c}
    noms = {}
    for modele, champ in ((EtatObservateurMeshCore, "origine"), (ContactMeshCore, "nom"), (NoeudPublicMeshCore, "nom")):
        filtre = {"environment": environment} if hasattr(modele, "environment") else {}
        for cle, nom in modele.objects.filter(pubkey_hex__in=cles, **filtre).values_list("pubkey_hex", champ):
            if nom:
                noms.setdefault(cle.lower(), nom)
    for cle, nom in CompagnonMeshCore.objects.filter(pubkey_hex__in=cles).values_list("pubkey_hex", "nom"):
        if nom:
            noms[cle.lower()] = f"{nom} (companion)"
    return noms


def construire(environment, fenetre="24h", maintenant=None):
    from .models import (
        CompteurPaquetsMeshCore, EtatObservateurMeshCore, LiaisonMeshCore, NoeudPublicMeshCore,
        SourceObservateurMeshCore,
    )

    maintenant = maintenant or timezone.now()
    duree = FENETRES.get(fenetre, FENETRES["24h"])
    debut = maintenant - duree
    pas = datetime.timedelta(hours=6) if duree > datetime.timedelta(days=1) else datetime.timedelta(hours=1)

    # ── Trafic ──
    compteurs = CompteurPaquetsMeshCore.objects.filter(environment=environment, heure__gte=debut)
    par_type = {t: n for t, n in compteurs.values_list("type_paquet").annotate(n=Sum("nombre")).values_list("type_paquet", "n")}
    series = defaultdict(int)
    for heure, n in compteurs.values_list("heure").annotate(n=Sum("nombre")).values_list("heure", "n"):
        seau = debut + ((heure - debut) // pas) * pas if heure >= debut else debut
        series[seau] += n
    courbe = []
    t = debut
    while t < maintenant:
        courbe.append({"debut": t.isoformat(), "trames": series.get(t, 0)})
        t += pas
    recepteurs = list(compteurs.values("recepteur_pubkey_hex").annotate(n=Sum("nombre"), derniere=Max("heure"))
                      .order_by("-n")[:15])

    # ── Liaisons ──
    liaisons = LiaisonMeshCore.objects.filter(environment=environment, dernier_vu__gte=debut)
    par_source = dict(liaisons.values_list("source").annotate(n=Count("id")).values_list("source", "n"))
    entendus = liaisons.values("emetteur_prefixe_hex").distinct().count()
    ecoutants = liaisons.values("recepteur_pubkey_hex").distinct().count()

    # ── Relais publics (CoreScope) ──
    publics = NoeudPublicMeshCore.objects.filter(environment=environment)
    repeteurs = publics.filter(role__iexact="repeater")
    meilleurs = list(repeteurs.exclude(score_utilite=None).order_by("-score_utilite")
                     .values("pubkey_hex", "nom", "score_utilite", "note_utilite", "dernier_vu", "relais_actif")[:10])
    instances = sorted({i for i in publics.values_list("instance", flat=True).distinct() if i})
    derniere_import = publics.aggregate(m=Max("date_import"))["m"]

    # ── Observateurs ──
    etats = list(EtatObservateurMeshCore.objects.filter(environment=environment).order_by("-recu_le")[:100])
    trames_par = dict(compteurs.values_list("recepteur_pubkey_hex").annotate(n=Sum("nombre")).values_list("recepteur_pubkey_hex", "n"))

    noms = _noms([r["recepteur_pubkey_hex"] for r in recepteurs] + [e.pubkey_hex for e in etats], environment)

    return {
        "fenetre": fenetre if fenetre in FENETRES else "24h",
        "calcule_le": maintenant.isoformat(),
        "noeuds_bilan": noeuds_a_bilan(environment),
        "trafic": {
            "total": sum(par_type.values()),
            "par_type": sorted(({"type": t or "INCONNU", "trames": n} for t, n in par_type.items()), key=lambda x: -x["trames"]),
            "courbe": courbe,
            "pas_heures": int(pas.total_seconds() // 3600),
            "recepteurs": [{
                "pubkey": r["recepteur_pubkey_hex"], "nom": noms.get(r["recepteur_pubkey_hex"].lower(), r["recepteur_pubkey_hex"][:12]),
                "trames": r["n"], "derniere_heure": r["derniere"].isoformat() if r["derniere"] else None,
            } for r in recepteurs],
        },
        "liaisons": {
            "reception_directe": par_source.get("RF", 0), "chemins": par_source.get("CHEMIN", 0),
            "voisinage": par_source.get("VOISINAGE", 0), "emetteurs_entendus": entendus, "recepteurs": ecoutants,
        },
        "relais_publics": {
            "repeteurs": repeteurs.count(),
            "repeteurs_vus": repeteurs.filter(dernier_vu__gte=debut).count(),
            "rooms": publics.filter(role__iexact="room").count(),
            "instances": instances,
            "derniere_import": derniere_import.isoformat() if derniere_import else None,
            "plus_utiles": [{
                "pubkey": m["pubkey_hex"], "nom": m["nom"] or m["pubkey_hex"][:12], "score": round(m["score_utilite"], 2),
                "note": m["note_utilite"], "actif": m["relais_actif"],
                "dernier_vu": m["dernier_vu"].isoformat() if m["dernier_vu"] else None,
            } for m in meilleurs],
        },
        "observateurs": [{
            "pubkey": e.pubkey_hex, "nom": e.origine or noms.get(e.pubkey_hex, e.pubkey_hex[:12]), "iata": e.iata,
            "recu_le": e.recu_le.isoformat(), "silencieux": maintenant - e.recu_le > SILENCE,
            "mesures": _connues(e.mesures),
            "autres_mesures": len([k for k in e.mesures if k != "_cles" and k.rsplit(".", 1)[-1] not in MESURES_CONNUES]),
            "trames": trames_par.get(e.pubkey_hex, 0),
        } for e in etats],
        "sources": [{
            "nom": s.nom, "type": s.type_source, "actif": s.actif, "etat": s.dernier_etat,
            "derniere_connexion": s.derniere_connexion.isoformat() if s.derniere_connexion else None,
        } for s in SourceObservateurMeshCore.objects.filter(environment=environment).order_by("nom")],
    }


# ── Bilan d'UN nœud (29/11/2026) ────────────────────────────────────────────────────────────
# Comme le tableau d'une passerelle Meshtastic (core/tableau_radio.py), pour un companion ou un
# observateur MQTT : sa santé dans le temps (MesureRadioMeshCore), son trafic, ce qu'il entend,
# et ses traceroutes s'il est l'un de nos companions.

#: fenêtre -> pas de regroupement des séries
PAS_NOEUD = {"6h": datetime.timedelta(minutes=10), "24h": datetime.timedelta(minutes=30),
             "7j": datetime.timedelta(hours=3)}


def _seau(instant, debut, pas):
    return debut + ((instant - debut) // pas) * pas


def _moyennes(points, debut, pas, facteur=1.0):
    seaux = {}
    for instant, valeur in points:
        if valeur is not None and instant >= debut:
            seaux.setdefault(_seau(instant, debut, pas), []).append(valeur * facteur)
    return [{"t": t.isoformat(), "v": round(sum(v) / len(v), 2)} for t, v in sorted(seaux.items())]


def _ecarts(points, debut, pas):
    """Compteurs cumulés -> quantité par pas. Un compteur qui redescend = redémarrage."""
    seaux, precedent = {}, None
    for instant, valeur in points:
        if valeur is None:
            continue
        if precedent is not None and instant >= debut:
            cle = _seau(instant, debut, pas)
            seaux[cle] = seaux.get(cle, 0) + (valeur - precedent if valeur >= precedent else valeur)
        precedent = valeur
    return [{"t": t.isoformat(), "v": v} for t, v in sorted(seaux.items())]


def _taux(points, debut, pas):
    """Secondes d'antenne cumulées -> pourcentage du temps, moyenné par pas."""
    taux, precedent = [], None
    for instant, valeur in points:
        if valeur is None:
            continue
        if precedent is not None:
            duree = (instant - precedent[0]).total_seconds()
            if duree > 0 and valeur >= precedent[1]:
                taux.append((instant, min(100.0, (valeur - precedent[1]) / duree * 100)))
        precedent = (instant, valeur)
    return _moyennes(taux, debut, pas)


def _identites(prefixes, environment):
    """préfixe -> {nom, role} quand UN seul nœud connu porte ce préfixe ; sinon absent (on ne
    choisit pas au hasard entre deux homonymes de préfixe)."""
    from django.db.models import Q

    from .models import CompagnonMeshCore, ContactMeshCore, EtatObservateurMeshCore, NoeudPublicMeshCore

    prefixes = sorted({p.lower() for p in prefixes if p})[:400]
    if not prefixes:
        return {}
    filtre = Q()
    for p in prefixes:
        filtre |= Q(pubkey_hex__startswith=p)
    connus = {}  # clé complète -> (nom, rôle)
    for cle, nom, role in NoeudPublicMeshCore.objects.filter(filtre, environment=environment).values_list(
            "pubkey_hex", "nom", "role"):
        connus.setdefault(cle.lower(), (nom, (role or "").upper()))
    for c in ContactMeshCore.objects.filter(filtre, environment=environment).only("pubkey_hex", "nom", "type_contact"):
        ancien = connus.get(c.pubkey_hex.lower())
        if ancien is None or not ancien[0]:
            connus[c.pubkey_hex.lower()] = (c.nom, c.type_contact)
    for cle, nom in EtatObservateurMeshCore.objects.filter(filtre, environment=environment).values_list("pubkey_hex", "origine"):
        connus.setdefault(cle.lower(), (nom, "OBSERVATEUR"))
    for cle, nom in CompagnonMeshCore.objects.filter(filtre).values_list("pubkey_hex", "nom"):
        connus[cle.lower()] = (nom, "PASSERELLE")
    resultat = {}
    for p in prefixes:
        candidats = [v for cle, v in connus.items() if cle.startswith(p)]
        if len(candidats) == 1:
            resultat[p] = {"nom": candidats[0][0] or "", "role": candidats[0][1] or ""}
    return resultat


def noeuds_a_bilan(environment):
    """Les nœuds dont on peut faire le bilan : nos companions (clé connue) et les observateurs
    qui publient leur état, réunis par clé (un companion peut aussi être observateur)."""
    from .models import CompagnonMeshCore, EtatObservateurMeshCore

    noeuds = {}
    for c in CompagnonMeshCore.objects.filter(environment=environment, actif=True).exclude(pubkey_hex=None).exclude(pubkey_hex=""):
        noeuds[c.pubkey_hex.lower()] = {"pubkey": c.pubkey_hex.lower(), "nom": c.nom, "passerelle": True,
                                        "observateur": False, "etat": c.dernier_etat}
    for e in EtatObservateurMeshCore.objects.filter(environment=environment).order_by("-recu_le")[:100]:
        n = noeuds.setdefault(e.pubkey_hex, {"pubkey": e.pubkey_hex, "nom": e.origine or e.pubkey_hex[:12],
                                             "passerelle": False, "observateur": False, "etat": None})
        n["observateur"] = True
    return sorted(noeuds.values(), key=lambda n: (not n["passerelle"], n["nom"].lower()))


def bilan_noeud(environment, pubkey, fenetre="24h", maintenant=None):
    from .models import (
        CompagnonMeshCore, CompteurPaquetsMeshCore, ContactMeshCore, EtatObservateurMeshCore, LiaisonMeshCore,
        MesureRadioMeshCore, SourceLiaisonMeshtastic, StatutTraceroute, TracerouteMeshCore,
    )

    cle = (pubkey or "").lower()[:64]
    maintenant = maintenant or timezone.now()
    fenetre = fenetre if fenetre in FENETRES else "24h"
    duree, pas = FENETRES[fenetre], PAS_NOEUD[fenetre]
    debut = maintenant - duree

    compagnon = CompagnonMeshCore.objects.filter(environment=environment, pubkey_hex__iexact=cle).first()
    etat = EtatObservateurMeshCore.objects.filter(environment=environment, pubkey_hex=cle).first()
    if compagnon is None and etat is None:
        return None

    # ── Santé dans le temps ──
    # Un nœud à la fois companion et observateur : les mesures du pont, plus fréquentes et
    # complètes, priment ; à défaut, celles de l'observateur.
    mesures = MesureRadioMeshCore.objects.filter(environment=environment, pubkey_hex=cle,
                                                 horodatage__gte=debut - pas).order_by("horodatage")
    if compagnon is not None and mesures.filter(source=MesureRadioMeshCore.Source.COMPAGNON).exists():
        mesures = mesures.filter(source=MesureRadioMeshCore.Source.COMPAGNON)
    lignes = list(mesures.values("horodatage", "batterie_mv", "bruit_de_fond", "antenne_tx_s", "antenne_rx_s",
                                 "paquets_recus", "paquets_emis", "erreurs_reception", "en_marche_s"))
    serie = lambda champ: [(m["horodatage"], m[champ]) for m in lignes]  # noqa: E731
    derniere = lignes[-1] if lignes else None

    compteurs = CompteurPaquetsMeshCore.objects.filter(environment=environment, recepteur_pubkey_hex=cle,
                                                       heure__gte=debut - datetime.timedelta(hours=1))
    par_type, par_heure = defaultdict(int), defaultdict(int)
    for c in compteurs.values("type_paquet", "nombre", "heure"):
        par_type[c["type_paquet"] or "INCONNU"] += c["nombre"]
        par_heure[c["heure"]] += c["nombre"]

    series = {
        "batterie": _moyennes(serie("batterie_mv"), debut, pas, 0.001),
        "bruit_de_fond": _moyennes(serie("bruit_de_fond"), debut, pas),
        "antenne_tx": _taux(serie("antenne_tx_s"), debut, pas),
        "antenne_rx": _taux(serie("antenne_rx_s"), debut, pas),
        "paquets_recus": _ecarts(serie("paquets_recus"), debut, pas),
        "paquets_emis": _ecarts(serie("paquets_emis"), debut, pas),
        "trames_par_heure": [{"t": h.isoformat(), "v": n} for h, n in sorted(par_heure.items())],
    }

    # ── Ce qu'il entend en direct (SNR mesuré) ──
    liaisons = list(LiaisonMeshCore.objects.filter(
        environment=environment, recepteur_pubkey_hex=cle, source=SourceLiaisonMeshtastic.RF,
        dernier_vu__gte=maintenant - datetime.timedelta(days=7)).order_by("-dernier_vu")[:300])
    contacts = {}
    if compagnon is not None:
        for c in ContactMeshCore.objects.filter(compagnon=compagnon).only(
                "pubkey_hex", "nom", "type_contact", "nombre_sauts", "dernier_advert", "tension_batterie_v"):
            contacts[c.pubkey_hex.lower()] = c
    identites = _identites([l.emetteur_prefixe_hex for l in liaisons], environment)
    entendus, vus = [], set()
    for l in liaisons:
        p = l.emetteur_prefixe_hex.lower()
        contact = next((c for k, c in contacts.items() if k.startswith(p)), None)
        ident = identites.get(p, {})
        if contact is not None:
            vus.add(contact.pubkey_hex.lower())
        entendus.append({
            "prefixe": p, "nom": (contact.nom if contact else ident.get("nom")) or "",
            "role": (contact.type_contact if contact else ident.get("role")) or "",
            "snr": l.snr, "receptions": l.nombre, "dernier_entendu": l.dernier_vu.isoformat(),
            "sauts": contact.nombre_sauts if contact else None,
            "tension": contact.tension_batterie_v if contact else None,
        })
    # Les contacts du companion jamais entendus en direct : connus par relais seulement.
    for k, c in contacts.items():
        if k in vus or c.dernier_advert is None or c.dernier_advert < maintenant - datetime.timedelta(days=7):
            continue
        entendus.append({"prefixe": k[:8], "nom": c.nom or "", "role": c.type_contact, "snr": None, "receptions": None,
                         "dernier_entendu": c.dernier_advert.isoformat(), "sauts": c.nombre_sauts,
                         "tension": c.tension_batterie_v})

    # ── Traceroutes (nos companions seulement) ──
    traceroutes = []
    if compagnon is not None:
        hashes = set()
        traces = list(TracerouteMeshCore.objects.filter(compagnon=compagnon).exclude(
            statut=StatutTraceroute.EN_ATTENTE).order_by("-date_creation")[:15])
        for t in traces:
            for saut in t.chemin or []:
                if isinstance(saut, dict) and saut.get("hash"):
                    hashes.add(str(saut["hash"]).lower())
        noms_hash = _identites(hashes, environment)
        for t in traces:
            sauts = [{"hash": str(s.get("hash") or "").lower(), "snr": s.get("snr"),
                      "nom": noms_hash.get(str(s.get("hash") or "").lower(), {}).get("nom", "")}
                     for s in (t.chemin or []) if isinstance(s, dict)]
            traceroutes.append({"date": (t.date_reponse or t.date_creation).isoformat(), "statut": t.statut,
                                "erreur": t.erreur or "", "sauts": sauts})

    return {
        "fenetre": fenetre, "pas_s": int(pas.total_seconds()), "debut": debut.isoformat(),
        "calcule_le": maintenant.isoformat(),
        "noeud": {
            "pubkey": cle,
            "nom": compagnon.nom if compagnon else (etat.origine or cle[:12]),
            "passerelle": None if compagnon is None else {
                "id": str(compagnon.id), "connexion": compagnon.connexion_type, "etat": compagnon.dernier_etat,
                "derniere_connexion": compagnon.derniere_connexion.isoformat() if compagnon.derniere_connexion else None,
                "erreur": compagnon.derniere_erreur or "",
            },
            "observateur": None if etat is None else {
                "iata": etat.iata, "nom": etat.origine, "recu_le": etat.recu_le.isoformat(),
                "silencieux": maintenant - etat.recu_le > SILENCE,
            },
            "derniere_mesure": None if derniere is None else {
                "horodatage": derniere["horodatage"].isoformat(), "batterie_mv": derniere["batterie_mv"],
                "bruit_de_fond": derniere["bruit_de_fond"], "en_marche_s": derniere["en_marche_s"],
                "erreurs_reception": derniere["erreurs_reception"],
            },
        },
        "nombre_mesures": len(lignes),
        "series": series,
        "types": sorted(({"type": t, "trames": n} for t, n in par_type.items()), key=lambda x: -x["trames"]),
        "entendus": entendus,
        "traceroutes": traceroutes,
    }
