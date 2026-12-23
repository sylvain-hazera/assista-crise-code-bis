"""Combien de dispositifs puis-je armer ? (16/12/2026)

On donne un modèle de dispositif et une période — ou une manifestation — et l'on obtient,
ouverture par ouverture :

- le nombre de dispositifs **complets** : chaque poste tenu par des personnes disponibles sur
  toute l'ouverture, avec les titres exigés, et les véhicules libres ;
- le même calcul si l'on compte aussi les titres **déclarés** mais pas encore vérifiés ;
- avec des **relèves**, si le modèle fixe une présence minimale : on compte aussi ceux qui ne
  couvrent qu'une partie de l'ouverture. C'est une estimation : les relèves restent à organiser ;
- ce qui **bloque** le dispositif suivant : « il manque 2 PSE2, 1 VPSP ».

**Les ouvertures.** Un dispositif H24 s'ouvre chaque jour de 6 h à 6 h le lendemain (les
quatre créneaux du jour) ; sinon, chaque jour
sur sa plage (14 h → 23 h ; 20 h → 2 h passe minuit). Une manifestation donne une seule
ouverture : son début et sa fin.

**Les disponibilités** sont celles de la grille de l'association : quatre créneaux par jour
(`DisponibiliteOffre`), lus ici sur les heures de `HEURES_CRENEAUX`. Une ouverture de 14 h à
23 h demande donc les créneaux midi et soir, et la nuit pour sa dernière heure.

**Le calcul.** Les besoins sont regroupés par jeu de titres exigés (« PSE2 », « permis B +
PSE1 », « aucun »). Savoir si k dispositifs sont armables est un problème d'affectation —
chaque personne ne tient qu'un rôle, un PSE2 peut tenir un rôle de PSE1 — que l'on résout
exactement par un flot maximal, puis k se cherche par dichotomie. Compter titre par titre,
sans affectation, compterait deux fois la même personne : c'est l'erreur que ResOp signale dans
son propre code.
"""
import datetime
from collections import deque

from django.db.models import Q

#: Les heures conventionnelles des créneaux de la grille (début, fin), fin le lendemain pour
#: la nuit. Les mêmes repères que l'écran de recrutement (8 h, 12 h, 18 h, 22 h), élargis pour
#: couvrir la journée entière.
HEURES_CRENEAUX = {
    "MATIN": (6, 12),
    "MIDI": (12, 18),
    "SOIR": (18, 22),
    "NUIT": (22, 30),
}
#: Au-delà, ce n'est plus une prévision mais un export.
PLAFOND_OUVERTURES = 31


class ErreurPrevision(Exception):
    pass


# ── Les ouvertures ──────────────────────────────────────────────────────────────────────────

def ouvertures(modele, *, debut=None, fin=None, manifestation=None, heure_ouverture=None,
               heure_fermeture=None, h24=None):
    """[(début, fin)] en heure locale ; `tronquee` si la période dépassait le plafond."""
    # Les créneaux (matin, nuit…) se lisent à l'heure de la structure qui tient le dispositif.
    from .heure_locale import fuseau_pour

    tz = fuseau_pour(institution=getattr(modele, "institution", None))
    if manifestation is not None:
        return [(manifestation.debut.astimezone(tz), manifestation.fin.astimezone(tz))], False
    if debut is None or fin is None or fin < debut:
        raise ErreurPrevision("Indiquez une période : du … au …")
    h24 = modele.h24 if h24 is None else h24
    ouverture = heure_ouverture or modele.heure_ouverture
    fermeture = heure_fermeture or modele.heure_fermeture
    if not h24 and (ouverture is None or fermeture is None):
        raise ErreurPrevision("Le dispositif n'est pas H24 : indiquez ses heures d'ouverture.")
    jours = (fin - debut).days + 1
    resultat = []
    for i in range(min(jours, PLAFOND_OUVERTURES)):
        jour = debut + datetime.timedelta(days=i)
        if h24:
            # Calée sur les créneaux de la grille : la journée du bénévole va de 6 h à 6 h, sa
            # « nuit » du jour J finissant le lendemain matin. De minuit à minuit, il faudrait
            # la nuit de la veille pour couvrir 0 h – 6 h, et personne ne serait jamais complet.
            a = datetime.datetime.combine(jour, datetime.time(HEURES_CRENEAUX["MATIN"][0]), tz)
            b = a + datetime.timedelta(days=1)
        else:
            a = datetime.datetime.combine(jour, ouverture, tz)
            b = datetime.datetime.combine(jour, fermeture, tz)
            if b <= a:
                b += datetime.timedelta(days=1)
        resultat.append((a, b))
    return resultat, jours > PLAFOND_OUVERTURES


def _creneaux_touches(a, b):
    """[(jour, créneau, heures de recouvrement)] des créneaux qui recouvrent [a, b)."""
    tz = a.tzinfo
    touches = []
    jour = a.date() - datetime.timedelta(days=1)
    while jour <= b.date():
        for creneau, (h1, h2) in HEURES_CRENEAUX.items():
            c1 = datetime.datetime.combine(jour, datetime.time(0), tz) + datetime.timedelta(hours=h1)
            c2 = datetime.datetime.combine(jour, datetime.time(0), tz) + datetime.timedelta(hours=h2)
            recouvrement = (min(b, c2) - max(a, c1)).total_seconds() / 3600
            if recouvrement > 0:
                touches.append((jour, creneau, recouvrement))
        jour += datetime.timedelta(days=1)
    return touches


# ── Les besoins d'un modèle ─────────────────────────────────────────────────────────────────

def besoins(modele):
    """Ce qu'exige UN dispositif : personnel regroupé par jeu de titres, et véhicules.

    L'équipage des véhicules s'ajoute au personnel du poste."""
    groupes = {}       # frozenset(titres) -> {"nombre", "roles"}
    vehicules = {}     # modele_vehicule_id -> {"modele", "nombre"}

    def ajouter(role, titres, nombre):
        cle = frozenset(titres)
        groupe = groupes.setdefault(cle, {"nombre": 0, "roles": []})
        groupe["nombre"] += nombre
        if role not in groupe["roles"]:
            groupe["roles"].append(role)

    postes = modele.postes.prefetch_related(
        "besoins__qualifications", "vehicules__modele__equipage__qualifications")
    for poste in postes:
        for besoin in poste.besoins.all():
            ajouter(besoin.role, [q.id for q in besoin.qualifications.all()], besoin.nombre * poste.multiplicateur)
        for vp in poste.vehicules.all():
            total = vp.nombre * poste.multiplicateur
            ligne = vehicules.setdefault(vp.modele_id, {"modele": vp.modele, "nombre": 0})
            ligne["nombre"] += total
            for role in vp.modele.equipage.all():
                ajouter(f"{role.role} ({vp.modele.nom})", [q.id for q in role.qualifications.all()],
                        role.nombre * total)
    return groupes, vehicules


# ── Le flot ─────────────────────────────────────────────────────────────────────────────────

class _Flot:
    """Dinic, assez pour quelques centaines de personnes et une vingtaine de groupes."""

    def __init__(self, n):
        self.n = n
        self.adj = [[] for _ in range(n)]

    def arc(self, u, v, cap):
        self.adj[u].append([v, cap, len(self.adj[v])])
        self.adj[v].append([u, 0, len(self.adj[u]) - 1])
        return self.adj[u][-1]

    def maximal(self, s, t):
        total = 0
        while True:
            niveau = [-1] * self.n
            niveau[s] = 0
            file = deque([s])
            while file:
                u = file.popleft()
                for v, cap, _ in self.adj[u]:
                    if cap > 0 and niveau[v] < 0:
                        niveau[v] = niveau[u] + 1
                        file.append(v)
            if niveau[t] < 0:
                return total
            pointeur = [0] * self.n

            def pousser(u, f):
                if u == t:
                    return f
                while pointeur[u] < len(self.adj[u]):
                    a = self.adj[u][pointeur[u]]
                    v, cap, rev = a
                    if cap > 0 and niveau[v] == niveau[u] + 1:
                        d = pousser(v, min(f, cap))
                        if d:
                            a[1] -= d
                            self.adj[v][rev][1] += d
                            return d
                    pointeur[u] += 1
                return 0

            while True:
                f = pousser(s, float("inf"))
                if not f:
                    break
                total += f


def _affecter(personnes, groupes, k):
    """Déficit par groupe pour armer k dispositifs ({} : c'est armable).

    `personnes` : {utilisateur: titres}. `groupes` : [(titres exigés, nombre par dispositif)]."""
    p = list(personnes.items())
    n = 2 + len(p) + len(groupes)
    s, t = 0, n - 1
    flot = _Flot(n)
    for i, (_, titres) in enumerate(p):
        flot.arc(s, 1 + i, 1)
        for j, (exiges, _) in enumerate(groupes):
            if exiges <= titres:
                flot.arc(1 + i, 1 + len(p) + j, 1)
    sorties = [flot.arc(1 + len(p) + j, t, nombre * k) for j, (_, nombre) in enumerate(groupes)]
    flot.maximal(s, t)
    # Ce qui reste sur l'arc vers le puits est ce qui manque.
    return {j: arc[1] for j, arc in enumerate(sorties) if arc[1] > 0}


def combien(personnes, groupes, vehicules_dispo, vehicules_requis):
    """Le plus grand k armable, et ce qui manque pour k + 1."""
    besoin_personnes = sum(n for _, n in groupes)
    plafond = len(personnes) // besoin_personnes if besoin_personnes else 10_000
    for modele_id, requis in vehicules_requis.items():
        plafond = min(plafond, vehicules_dispo.get(modele_id, 0) // requis)
    if not groupes and not vehicules_requis:
        return 0, {}, {}
    bas, haut = 0, min(plafond, 10_000)
    while bas < haut:
        milieu = (bas + haut + 1) // 2
        if _affecter(personnes, groupes, milieu):
            haut = milieu - 1
        else:
            bas = milieu
    manque_personnes = _affecter(personnes, groupes, bas + 1) if groupes else {}
    manque_vehicules = {m: requis * (bas + 1) - vehicules_dispo.get(m, 0)
                        for m, requis in vehicules_requis.items()
                        if requis * (bas + 1) > vehicules_dispo.get(m, 0)}
    return bas, manque_personnes, manque_vehicules


# ── Les données ─────────────────────────────────────────────────────────────────────────────

def _membres(institution, environnement):
    from .models import ContactInstitution

    return list(ContactInstitution.objects.filter(institution=institution, actif=True).exclude(
        statut__in=[ContactInstitution.StatutMembre.SORTI, ContactInstitution.StatutMembre.CONGE],
    ).values_list("utilisateur_id", "aptitude_valide_jusquau"))


def _declarations(institution, environnement, utilisateurs, jour_min, jour_max):
    """{utilisateur: {(jour, créneau)}} : le moteur de la grille (core/grille_disponibilites.py)."""
    from .fiches_benevoles import TYPE_OFFRE_BENEVOLE
    from .models import DisponibiliteOffre, Offer

    ressources = dict(Offer.objects.filter(
        author_id__in=utilisateurs, institution=institution,
        offer_type__type=TYPE_OFFRE_BENEVOLE, environment=environnement,
    ).values_list("id", "author_id"))
    resultat = {}
    for jour, creneau, offre in DisponibiliteOffre.objects.filter(
            offer_id__in=ressources.keys(), date__gte=jour_min, date__lte=jour_max,
    ).values_list("date", "creneau", "offer_id"):
        resultat.setdefault(ressources[offre], set()).add((jour, creneau))
    return resultat


def _vehicules_libres(institution, environnement, a, b):
    """{modèle: nombre de véhicules actifs sans indisponibilité sur [a, b)}."""
    from django.db.models import Count
    from .models import IndisponibiliteVehicule, Vehicule

    occupes = IndisponibiliteVehicule.objects.filter(
        vehicule__institution=institution, debut__lt=b,
    ).filter(Q(fin__isnull=True) | Q(fin__gt=a)).values_list("vehicule_id", flat=True)
    return dict(Vehicule.objects.filter(institution=institution, environment=environnement, actif=True)
                .exclude(id__in=occupes).values("modele").annotate(n=Count("id")).values_list("modele", "n"))


def prevoir(modele, environnement, **periode) -> dict:
    """La prévision complète, telle que l'API la rend."""
    from .models import Qualification
    from .qualifications_incluses import graphe, titres_effectifs

    fenetres, tronquee = ouvertures(modele, **periode)
    groupes, vehicules_requis = besoins(modele)
    liste_groupes = list(groupes.items())
    exigences = [(titres, g["nombre"]) for titres, g in liste_groupes]
    requis = {m: v["nombre"] for m, v in vehicules_requis.items()}
    tous_titres = set().union(*groupes.keys()) if groupes else set()
    noms = dict(Qualification.objects.filter(id__in=tous_titres).values_list("id", "nom"))

    membres = _membres(modele.institution, environnement)
    utilisateurs = [u for u, _ in membres]
    aptitude = dict(membres)
    jour_min = fenetres[0][0].date() - datetime.timedelta(days=1)
    jour_max = fenetres[-1][1].date()
    declares = _declarations(modele.institution, environnement, utilisateurs, jour_min, jour_max)
    liens = graphe()
    minimum = modele.duree_minimale_heures

    def decrire_groupe(j):
        titres, g = liste_groupes[j]
        return {"roles": g["roles"], "qualifications": sorted(noms.get(q, "?") for q in titres)}

    resultats = []
    for a, b in fenetres:
        touches = _creneaux_touches(a, b)
        complets, partiels = [], []
        for u in utilisateurs:
            if aptitude[u] is not None and aptitude[u] < a.date():
                continue      # aptitude échue : pas de terrain
            siens = declares.get(u, set())
            if not siens:
                continue
            heures = sum(h for jour, c, h in touches if (jour, c) in siens)
            if all((jour, c) in siens for jour, c, _ in touches):
                complets.append(u)
            elif minimum and heures >= minimum:
                partiels.append(u)
        verifies = titres_effectifs(complets + partiels, environnement, a_la_date=b.date(),
                                    verifies_seulement=True, liens=liens)
        declares_titres = titres_effectifs(complets + partiels, environnement, a_la_date=b.date(), liens=liens)
        libres = _vehicules_libres(modele.institution, environnement, a, b)

        def pool(gens, titres):
            return {u: titres.get(u, set()) for u in gens}

        k, manque_p, manque_v = combien(pool(complets, verifies), exigences, libres, requis)
        k_declares, _, _ = combien(pool(complets, declares_titres), exigences, libres, requis)
        k_releves = None
        if minimum:
            k_releves, _, _ = combien(pool(complets + partiels, verifies), exigences, libres, requis)
        resultats.append({
            "debut": a, "fin": b,
            "presents_toute_l_ouverture": len(complets),
            "presents_en_partie": len(partiels),
            "complets": k,
            "complets_si_titres_declares": k_declares,
            "avec_releves": k_releves,
            "vehicules_libres": [{"modele": v["modele"].nom, "libres": libres.get(m, 0), "par_dispositif": v["nombre"]}
                                 for m, v in vehicules_requis.items()],
            "manque": ([dict(decrire_groupe(j), manque=n) for j, n in manque_p.items()]
                       + [{"roles": [vehicules_requis[m]["modele"].nom], "qualifications": [], "vehicule": True,
                           "manque": n} for m, n in manque_v.items()]),
        })

    return {
        "modele": {"id": str(modele.id), "nom": modele.nom},
        "par_dispositif": {
            "personnes": sum(g["nombre"] for g in groupes.values()),
            "groupes": [dict(decrire_groupe(j), nombre=g["nombre"]) for j, (_, g) in enumerate(liste_groupes)],
            "vehicules": [{"modele": v["modele"].nom, "nombre": v["nombre"]} for v in vehicules_requis.values()],
        },
        "duree_minimale_heures": minimum,
        "ouvertures": resultats,
        "tronquee": tronquee,
    }


# ── L'équipage d'une équipe ─────────────────────────────────────────────────────────────────

def equipage_manquant(modele_vehicule, membres, environnement) -> list:
    """Ce qui manque à ces personnes pour armer ce véhicule : [{role, qualifications, manque}].

    Même affectation que la prévision : une personne ne tient qu'un rôle."""
    from .models import Qualification
    from .qualifications_incluses import titres_effectifs

    roles = list(modele_vehicule.equipage.prefetch_related("qualifications"))
    if not roles:
        return []
    titres = titres_effectifs(membres, environnement)
    personnes = {u: titres.get(u, set()) for u in membres}
    exigences = [(frozenset(q.id for q in r.qualifications.all()), r.nombre) for r in roles]
    deficit = _affecter(personnes, exigences, 1)
    noms = dict(Qualification.objects.values_list("id", "nom"))
    return [{"role": roles[j].role, "qualifications": sorted(noms.get(q, "?") for q in exigences[j][0]),
             "manque": n} for j, n in deficit.items()]
