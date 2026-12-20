"""Contrôle avant départ, anomalies et entretien des véhicules (16/12/2026).

Demande de Sylvain après lecture d'AmbuCheck : des listes de vérification par type de véhicule,
versionnées et tracées ; l'entretien par date ou par kilométrage, avec historique, coûts et
rappels ; des alertes. Ce module tient les règles, les vues ne font qu'appeler.

- **La liste se versionne.** La modifier en crée une nouvelle version ; un contrôle passé garde
  la sienne, et l'on peut relire ce qu'on demandait de vérifier le jour où il a été fait.
- **La dotation se lit dans le stock.** Un point lié à un article compare la quantité attendue
  à ce qui est à bord (le véhicule est un dépôt, voir `Vehicule.depot`) : l'équipier voit ce que
  le stock croit, et compte ce qu'il trouve.
- **Une anomalie a des suites.** Chaque point non conforme devient une anomalie suivie jusqu'à
  sa résolution. Sur un point bloquant, le véhicule devient indisponible jusqu'à ce qu'on la
  dise résolue, et le bureau est prévenu.
- **Le kilométrage suit les relevés.** Contrôles et entretiens le font avancer, jamais reculer.
"""
from __future__ import annotations

import datetime

from django.db import transaction
from django.utils import timezone

from .heure_locale import heure_pour

from .models import (
    AnomalieVehicule, ChecklistVehicule, ContactInstitution, ControleVehicule, EntretienVehicule,
    GraviteAnomalie, IndisponibiliteVehicule, MotifIndisponibiliteVehicule, PlanEntretien, PointChecklist,
    ReponseControle, ResultatPoint, StatutAnomalie, TypePointChecklist,
)

JOURS_RAPPEL = 30
#: Second rappel, plus pressant (16/12/2026, d'après StockPulse) : à une semaine de l'échéance.
JOURS_URGENT = 7
KM_RAPPEL = 1000


class ErreurParc(Exception):
    """Une demande refusée, avec un message pour l'utilisateur."""


# ── Listes de vérification ──────────────────────────────────────────────────────────────────

def checklist_en_vigueur(modele):
    return modele.checklists.filter(actif=True).order_by("-version").first()


@transaction.atomic
def enregistrer_checklist(modele, points: list[dict], par=None):
    """Nouvelle version de la liste du modèle. `points` : [{section, libelle, type, article,
    quantite_attendue, bloquant}], dans l'ordre. Rend la checklist créée."""
    from .models import ArticleStock

    if not points:
        raise ErreurParc("Une liste de vérification a au moins un point.")
    propres = []
    for i, p in enumerate(points):
        libelle = (p.get("libelle") or "").strip()
        if not libelle:
            raise ErreurParc(f"Le point n° {i + 1} n'a pas de libellé.")
        type_ = p.get("type") or TypePointChecklist.PRESENCE
        if type_ not in TypePointChecklist.values:
            raise ErreurParc(f"Type de point inconnu : {type_}.")
        article = None
        if p.get("article"):
            article = ArticleStock.objects.filter(pk=p["article"], institution=modele.institution).first()
            if article is None:
                raise ErreurParc(f"« {libelle} » : article du stock inconnu.")
        quantite = p.get("quantite_attendue")
        if type_ == TypePointChecklist.QUANTITE and not quantite:
            raise ErreurParc(f"« {libelle} » : indiquez la quantité attendue.")
        propres.append(PointChecklist(
            ordre=i, section=(p.get("section") or "").strip()[:80], libelle=libelle[:160], type=type_,
            article=article, quantite_attendue=int(quantite) if quantite else None, bloquant=bool(p.get("bloquant")),
        ))
    precedente = modele.checklists.order_by("-version").first()
    modele.checklists.filter(actif=True).update(actif=False)
    checklist = ChecklistVehicule.objects.create(
        modele=modele, version=(precedente.version + 1) if precedente else 1, cree_par=par,
        environment=modele.environment)
    for point in propres:
        point.checklist = checklist
    PointChecklist.objects.bulk_create(propres)
    return checklist


def _lots(depot_id) -> dict:
    """Les lots en stock dans un dépôt : {article: [{lot, date_peremption, quantite}]}, du plus
    tôt périmé au plus tard (les lots sans date à la fin)."""
    if not depot_id:
        return {}
    from django.db.models import Sum
    from .models import MouvementStock
    resultat: dict = {}
    for l in MouvementStock.objects.filter(depot_id=depot_id).values("article_id", "lot", "date_peremption") \
            .annotate(t=Sum("quantite")):
        if l["t"] and l["t"] > 0:
            resultat.setdefault(str(l["article_id"]), []).append(
                {"lot": l["lot"] or "", "date_peremption": l["date_peremption"], "quantite": l["t"]})
    for lots in resultat.values():
        lots.sort(key=lambda x: (x["date_peremption"] or datetime.date.max, x["lot"]))
    return resultat


def _recaler_a_bord(vehicule, article, compte: int, *, par, signe_nom: str) -> list:
    """Ce que le bénévole a compté à bord fait foi (16/12/2026) : le stock du véhicule est remis
    à ce chiffre. En moins : sortis lot par lot, le plus tôt périmé d'abord (c'est celui qu'on
    utilise) ; en plus : entrés sans lot. Rend les mouvements écrits."""
    from decimal import Decimal
    from . import stocks
    from .models import TypeMouvementStock
    depot = vehicule.depot
    if depot is None:
        return []
    lots = _lots(depot.id).get(str(article.id), [])
    ecart = Decimal(compte) - sum((l["quantite"] for l in lots), Decimal(0))
    motif = f"Compté au contrôle de {vehicule.indicatif} ({signe_nom})"[:255]
    mouvements = []
    if ecart > 0:
        mouvements.append(stocks.enregistrer(article=article, depot=depot, type_mouvement=TypeMouvementStock.ENTREE,
                                             quantite=ecart, auteur=par, motif=motif))
    for lot in lots:
        if ecart >= 0:
            break
        pris = min(lot["quantite"], -ecart)
        mouvements.append(stocks.enregistrer(article=article, depot=depot, type_mouvement=TypeMouvementStock.SORTIE,
                                             quantite=pris, auteur=par, lot=lot["lot"],
                                             date_peremption=lot["date_peremption"], motif=motif))
        ecart += pris
    return [m for m in mouvements if m is not None]


def _a_bord(vehicule, valides=False, aujourd_hui=None) -> dict:
    """Quantité à bord par article (le stock du dépôt du véhicule). `valides` : sans les lots
    périmés, qui ne comptent pas dans la dotation (16/12/2026)."""
    aujourd_hui = aujourd_hui or timezone.localdate()
    resultat = {}
    for article, lots in _lots(vehicule.depot_id).items():
        resultat[article] = sum(l["quantite"] for l in lots
                                if not (valides and l["date_peremption"] and l["date_peremption"] < aujourd_hui))
    return resultat


def peremptions_a_bord(vehicule, aujourd_hui=None) -> dict:
    """Par article à bord : la première date de péremption, et ce qui est déjà périmé."""
    aujourd_hui = aujourd_hui or timezone.localdate()
    resultat = {}
    for article, lots in _lots(vehicule.depot_id).items():
        dates = [l["date_peremption"] for l in lots if l["date_peremption"]]
        perime = sum(l["quantite"] for l in lots if l["date_peremption"] and l["date_peremption"] < aujourd_hui)
        if dates:
            resultat[article] = {"premiere": min(dates), "perime": int(perime)}
    return resultat


def scelle_attendu(vehicule, point_libelle):
    s = vehicule.scelles.filter(point=point_libelle, rompu_le__isnull=True).first()
    return s.numero if s else None


def formulaire(vehicule, section: str = "") -> dict:
    """Ce qu'il faut vérifier sur CE véhicule, avec ce que le stock dit être à bord. `section` :
    un sac seul (ouvert par son QR)."""
    from .models import PhotoRangement
    checklist = checklist_en_vigueur(vehicule.modele)
    if checklist is None:
        return {"checklist": None, "version": None, "points": [], "rangements": {}, "section": section}
    a_bord = _a_bord(vehicule)
    dates = peremptions_a_bord(vehicule)
    points = []
    qs = checklist.points.select_related("article")
    if section:
        qs = qs.filter(section=section)
    rangements = {r.section: r.photo.url for r in PhotoRangement.objects.filter(modele=vehicule.modele) if r.photo}
    for p in qs:
        attendu = p.quantite_attendue
        stock = a_bord.get(str(p.article_id)) if p.article_id else None
        points.append({
            "id": str(p.id), "section": p.section, "libelle": p.libelle, "type": p.type,
            "quantite_attendue": attendu, "bloquant": p.bloquant,
            "article": str(p.article_id) if p.article_id else None,
            "a_bord": int(stock) if stock is not None else None,
            "scelle_attendu": scelle_attendu(vehicule, p.libelle) if p.type == TypePointChecklist.SCELLE else None,
            # Ce que le stock sait des dates à bord : la première, et ce qui est déjà périmé.
            "peremption": dates.get(str(p.article_id), {}).get("premiere") if p.article_id else None,
            "perime": dates.get(str(p.article_id), {}).get("perime", 0) if p.article_id else 0,
        })
    return {"checklist": str(checklist.id), "version": checklist.version, "points": points, "section": section,
            "sections": sorted({p.section for p in checklist.points.all() if p.section}),
            "rangements": {k: v for k, v in rangements.items() if not section or k == section}}


# ── Contrôle ───────────────────────────────────────────────────────────────────────────────

def _monter_kilometrage(vehicule, km):
    if km is not None and (vehicule.kilometrage is None or km > vehicule.kilometrage):
        vehicule.kilometrage = km
        vehicule.save(update_fields=["kilometrage"])


@transaction.atomic
def enregistrer_controle(vehicule, reponses: list[dict], *, par, signe_nom: str, kilometrage=None,
                         commentaire="", photos: dict | None = None, section: str = "", moment: str = "COURANT",
                         crise=None):
    """Enregistre un contrôle signé. `reponses` : [{point, resultat, quantite, commentaire}] — un
    point sans réponse vaut « non vérifié » et est refusé : on signe une liste entière ou rien.
    Rend (controle, anomalies créées)."""
    signe_nom = (signe_nom or "").strip()
    if not signe_nom:
        raise ErreurParc("Signez le contrôle : tapez votre nom pour le valider.")
    checklist = checklist_en_vigueur(vehicule.modele)
    if checklist is None:
        raise ErreurParc("Ce modèle de véhicule n'a pas encore de liste de vérification.")
    from .models import MomentControle
    if moment not in MomentControle.values:
        raise ErreurParc("Moment du contrôle inconnu.")
    tous = checklist.points.all()
    if section:
        tous = tous.filter(section=section)
        if not tous.exists():
            raise ErreurParc(f"La liste n'a pas de section « {section} ».")
    points = {str(p.id): p for p in tous}
    par_point = {str(r.get("point")): r for r in reponses or []}
    manquants = [p.libelle for i, p in points.items() if i not in par_point]
    if manquants:
        raise ErreurParc("Points non vérifiés : " + ", ".join(manquants[:5]) + ("…" if len(manquants) > 5 else "") + ".")
    km = kilometrage
    if km not in (None, ""):
        try:
            km = int(km)
        except (TypeError, ValueError):
            raise ErreurParc("Kilométrage : un nombre entier.")
        if km < 0:
            raise ErreurParc("Kilométrage : un nombre positif.")
    else:
        km = None

    controle = ControleVehicule.objects.create(
        vehicule=vehicule, checklist=checklist, fait_par=par, signe_nom=signe_nom[:120], kilometrage=km,
        commentaire=(commentaire or "").strip(), section=section[:80], moment=moment, crise=crise,
        environment=vehicule.environment)
    anomalies = []
    recales: list = []
    photos = photos or {}
    for pid, point in points.items():
        r = par_point[pid]
        resultat = r.get("resultat") or ResultatPoint.OK
        if resultat not in ResultatPoint.values:
            raise ErreurParc(f"« {point.libelle} » : résultat inconnu.")
        quantite = r.get("quantite")
        quantite = int(quantite) if quantite not in (None, "") else None
        if point.type == TypePointChecklist.KILOMETRAGE and km is None and quantite is not None:
            km = quantite
        if point.type == TypePointChecklist.QUANTITE and point.quantite_attendue and quantite is not None \
                and quantite < point.quantite_attendue and resultat == ResultatPoint.OK:
            resultat = ResultatPoint.INSUFFISANT
        numero = (r.get("scelle") or "").strip()[:40]
        detail_scelle = ""
        if point.type == TypePointChecklist.SCELLE:
            attendu = scelle_attendu(vehicule, point.libelle)
            if resultat == ResultatPoint.OK and not numero:
                raise ErreurParc(f"« {point.libelle} » : relevez le numéro du scellé.")
            if resultat != ResultatPoint.OK or (attendu and numero != attendu):
                # Rompu, ou un autre numéro : le sac a été ouvert depuis la dernière pose.
                resultat = ResultatPoint.DEFECTUEUX
                detail_scelle = ("rompu" if not numero or r.get("resultat") != ResultatPoint.OK else
                                 f"n° {numero} au lieu de {attendu}") + " : vérifiez le contenu puis posez un scellé neuf"
                vehicule.scelles.filter(point=point.libelle, rompu_le__isnull=True).update(rompu_le=timezone.now())
            elif not attendu and numero:
                poser_scelle(vehicule, point.libelle, numero, par=par)
        date_vue = None
        if point.type == TypePointChecklist.PEREMPTION:
            # La première date vue sur les boîtes : périmée, c'est à remplacer avant de partir.
            brute = r.get("peremption")
            if brute in (None, "") and resultat == ResultatPoint.OK:
                raise ErreurParc(f"« {point.libelle} » : relevez la date de péremption la plus proche.")
            if brute not in (None, ""):
                try:
                    date_vue = datetime.date.fromisoformat(str(brute)[:10])
                except ValueError:
                    raise ErreurParc(f"« {point.libelle} » : date illisible.")
                if date_vue < timezone.localdate():
                    resultat = ResultatPoint.DEFECTUEUX
                    detail_scelle = f"périmé depuis le {date_vue:%d/%m/%Y} : à remplacer"
        reponse = ReponseControle.objects.create(
            controle=controle, point=point, resultat=resultat, quantite=quantite, scelle=numero, peremption=date_vue,
            commentaire=(r.get("commentaire") or "").strip()[:300], photo=photos.get(pid))
        if point.type == TypePointChecklist.QUANTITE and point.article_id and quantite is not None:
            recales.extend(_recaler_a_bord(vehicule, point.article, quantite, par=par, signe_nom=signe_nom))
        if resultat != ResultatPoint.OK:
            detail = detail_scelle or {ResultatPoint.ABSENT: "absent", ResultatPoint.DEFECTUEUX: "défectueux",
                                       ResultatPoint.INSUFFISANT: f"{quantite} sur {point.quantite_attendue}"}.get(resultat, resultat)
            libelle = f"{point.libelle} : {detail}" + (f" — {reponse.commentaire}" if reponse.commentaire else "")
            anomalies.append(signaler_anomalie(
                vehicule, libelle, GraviteAnomalie.BLOQUANTE if point.bloquant else GraviteAnomalie.MINEURE,
                par=par, controle=controle, prevenir=False))
    if km is not None and km != controle.kilometrage:
        controle.kilometrage = km
    controle.conforme = not anomalies
    controle.save(update_fields=["kilometrage", "conforme"])
    controle.recales = recales   # pour la réponse : ce que le comptage a corrigé dans le stock de bord
    _monter_kilometrage(vehicule, km)
    if anomalies:
        _prevenir_bureau(vehicule, f"{vehicule.indicatif} : {len(anomalies)} anomalie(s) au contrôle",
                         "\n".join(a.libelle for a in anomalies)
                         + ("\nDépart interdit tant qu'elles ne sont pas résolues."
                            if any(a.gravite == GraviteAnomalie.BLOQUANTE for a in anomalies) else ""),
                         urgent=any(a.gravite == GraviteAnomalie.BLOQUANTE for a in anomalies))
    return controle, anomalies


# ── Anomalies ──────────────────────────────────────────────────────────────────────────────

def signaler_anomalie(vehicule, libelle, gravite=GraviteAnomalie.MINEURE, *, par=None, controle=None, prevenir=True,
                      zone="", photo=None):
    """`zone` : où, sur le schéma du véhicule (carrosserie, cabine, mécanique…) ; `photo` facultative."""
    from .models import ZoneVehicule
    libelle = (libelle or "").strip()
    if not libelle:
        raise ErreurParc("Décrivez l'anomalie.")
    if gravite not in GraviteAnomalie.values:
        raise ErreurParc("Gravité inconnue.")
    if zone and zone not in ZoneVehicule.values:
        raise ErreurParc("Zone du véhicule inconnue.")
    anomalie = AnomalieVehicule(vehicule=vehicule, controle=controle, libelle=libelle[:300], gravite=gravite,
                                zone=zone or "", photo=photo, signalee_par=par, environment=vehicule.environment)
    if zone:
        libelle = f"{ZoneVehicule(zone).label} — {libelle}"
    if gravite == GraviteAnomalie.BLOQUANTE:
        anomalie.indisponibilite = IndisponibiliteVehicule.objects.create(
            vehicule=vehicule, debut=timezone.now(), fin=None, motif=MotifIndisponibiliteVehicule.MAINTENANCE,
            commentaire=f"Anomalie : {libelle}"[:255], cree_par=par, environment=vehicule.environment)
    anomalie.save()
    if prevenir:
        _prevenir_bureau(vehicule, f"{vehicule.indicatif} : anomalie signalée", libelle
                         + ("\nDépart interdit tant qu'elle n'est pas résolue." if gravite == GraviteAnomalie.BLOQUANTE else ""),
                         urgent=gravite == GraviteAnomalie.BLOQUANTE)
    return anomalie


@transaction.atomic
def suivre_anomalie(anomalie, statut, *, par=None, garage=None, cout=None, resolution=None, rdv_garage=None):
    """Fait avancer une anomalie. Résolue, elle rend le véhicule disponible (si elle le bloquait)."""
    if statut not in StatutAnomalie.values:
        raise ErreurParc("Statut inconnu.")
    if anomalie.statut == StatutAnomalie.RESOLUE and statut != StatutAnomalie.RESOLUE:
        raise ErreurParc("Cette anomalie est déjà résolue : signalez-en une nouvelle si le défaut revient.")
    champs = ["statut"]
    anomalie.statut = statut
    if garage is not None:
        anomalie.garage = garage.strip()[:120]
        champs.append("garage")
    if cout not in (None, ""):
        from decimal import Decimal, InvalidOperation
        try:
            anomalie.cout = Decimal(str(cout).replace(",", "."))
        except InvalidOperation:
            raise ErreurParc("Coût : un nombre.")
        champs.append("cout")
    if resolution is not None:
        anomalie.resolution = resolution.strip()[:300]
        champs.append("resolution")
    if rdv_garage not in (None, ""):
        from django.utils.dateparse import parse_datetime
        quand = parse_datetime(str(rdv_garage))
        if quand is None:
            raise ErreurParc("Rendez-vous garage : date et heure illisibles.")
        anomalie.rdv_garage = timezone.make_aware(quand) if timezone.is_naive(quand) else quand
        champs.append("rdv_garage")
    if statut == StatutAnomalie.RESOLUE:
        anomalie.resolue_par, anomalie.resolue_le = par, timezone.now()
        champs += ["resolue_par", "resolue_le"]
        if anomalie.indisponibilite_id and anomalie.indisponibilite.fin is None:
            anomalie.indisponibilite.fin = timezone.now()
            anomalie.indisponibilite.save(update_fields=["fin"])
    anomalie.save(update_fields=champs)
    return anomalie


# ── Entretien ──────────────────────────────────────────────────────────────────────────────

def _ajouter_mois(jour: datetime.date, mois: int) -> datetime.date:
    m = jour.month - 1 + mois
    annee, mois_ = jour.year + m // 12, m % 12 + 1
    import calendar
    return datetime.date(annee, mois_, min(jour.day, calendar.monthrange(annee, mois_)[1]))


def echeance(plan, aujourd_hui=None) -> dict:
    """Prochaine échéance d'un plan : date et/ou kilométrage, et où on en est (`a_jour`,
    `proche`, `du`, ou `inconnu` tant qu'aucune réalisation ni point de départ n'est connu)."""
    aujourd_hui = aujourd_hui or timezone.localdate()
    km_actuel = plan.vehicule.kilometrage
    date = _ajouter_mois(plan.dernier_le, plan.tous_les_mois) if plan.tous_les_mois and plan.dernier_le else None
    km = plan.dernier_km + plan.tous_les_km if plan.tous_les_km and plan.dernier_km is not None else None
    etat = "inconnu"
    if date is not None or km is not None:
        etat = "a_jour"
        if (date and date <= aujourd_hui + datetime.timedelta(days=JOURS_RAPPEL)) or \
                (km is not None and km_actuel is not None and km_actuel >= km - KM_RAPPEL):
            etat = "proche"
        if (date and date <= aujourd_hui) or (km is not None and km_actuel is not None and km_actuel >= km):
            etat = "du"
    return {"date": date, "km": km, "etat": etat}


@transaction.atomic
def enregistrer_entretien(vehicule, *, libelle, date, plan=None, kilometrage=None, cout=None, garage="",
                          commentaire="", par=None):
    libelle = (libelle or (plan.libelle if plan else "")).strip()
    if not libelle:
        raise ErreurParc("Dites ce qui a été fait.")
    if date is None:
        raise ErreurParc("Indiquez la date de l'entretien.")
    entretien = EntretienVehicule.objects.create(
        vehicule=vehicule, plan=plan, libelle=libelle[:160], date=date, kilometrage=kilometrage, cout=cout,
        garage=(garage or "").strip()[:120], commentaire=(commentaire or "").strip(), saisi_par=par,
        environment=vehicule.environment)
    if plan is not None and (plan.dernier_le is None or date >= plan.dernier_le):
        plan.dernier_le = date
        if kilometrage is not None:
            plan.dernier_km = kilometrage
        plan.save(update_fields=["dernier_le", "dernier_km"])
    _monter_kilometrage(vehicule, kilometrage)
    return entretien


# ── Alertes (relevé quotidien, voir core/alertes_stock.py) ─────────────────────────────────

def alertes(institution, environment, aujourd_hui=None) -> list[str]:
    """Ce qui demande une action sur le parc, une ligne par sujet, dans un ordre stable."""
    from .models import Vehicule

    aujourd_hui = aujourd_hui or timezone.localdate()
    bientot = aujourd_hui + datetime.timedelta(days=JOURS_RAPPEL)
    lignes = []
    vehicules = Vehicule.objects.filter(institution=institution, environment=environment, actif=True) \
        .select_related("modele").order_by("indicatif")
    for v in vehicules:
        genre = v.modele.genre if v.modele_id else "VEHICULE"
        echeances = (("Contrôle technique", v.echeance_controle_technique), ("Assurance", v.echeance_assurance))
        if genre == "LOT":
            echeances = ()                       # une valise n'a ni contrôle technique ni assurance auto
        for libelle, quand in echeances:
            if quand and quand < aujourd_hui:
                lignes.append(f"{v.indicatif} — {libelle} dépassé depuis le {quand:%d/%m/%Y}.")
            elif quand and quand <= aujourd_hui + datetime.timedelta(days=JOURS_URGENT):
                lignes.append(f"{v.indicatif} — {libelle} à renouveler cette semaine, avant le {quand:%d/%m/%Y}.")
            elif quand and quand <= bientot:
                lignes.append(f"{v.indicatif} — {libelle} à renouveler avant le {quand:%d/%m/%Y}.")
        for plan in v.plans_entretien.filter(actif=True):
            e = echeance(plan, aujourd_hui)
            quand = " / ".join(x for x in (f"le {e['date']:%d/%m/%Y}" if e["date"] else "",
                                           f"à {e['km']} km" if e["km"] is not None else "") if x)
            if e["etat"] == "du":
                lignes.append(f"{v.indicatif} — Entretien dû : {plan.libelle} ({quand}).")
            elif e["etat"] == "proche" and e["date"] and e["date"] <= aujourd_hui + datetime.timedelta(days=JOURS_URGENT):
                lignes.append(f"{v.indicatif} — Entretien à faire cette semaine : {plan.libelle} ({quand}).")
            elif e["etat"] == "proche":
                lignes.append(f"{v.indicatif} — Entretien à prévoir : {plan.libelle} ({quand}).")
        for a in v.anomalies.exclude(statut=StatutAnomalie.RESOLUE).order_by("date_signalement"):
            gravite = "bloquante" if a.gravite == GraviteAnomalie.BLOQUANTE else "à traiter"
            lignes.append(f"{v.indicatif} — Anomalie {gravite} ({a.get_statut_display().lower()}) : {a.libelle}.")
        for proto in v.protocoles_hygiene.filter(actif=True):
            e = echeance_hygiene(proto, aujourd_hui)
            if e["etat"] == "du":
                lignes.append(f"{v.indicatif} — Hygiène en retard : {proto.libelle}"
                              + (f" (dernière le {e['dernier']:%d/%m/%Y})." if e["dernier"] else " (jamais faite)."))
        for b in bouteilles(v):
            if b.etat == "EN_SERVICE" and b.pression_bar is not None and b.pression_bar < b.pression_min:
                lignes.append(f"{v.indicatif} — Bouteille {b.get_gaz_display()} {b.numero or b.designation} à échanger : "
                              f"{b.pression_bar} bar.")
        for a in v.anomalies.exclude(statut=StatutAnomalie.RESOLUE).filter(
                rdv_garage__date__gte=aujourd_hui, rdv_garage__date__lte=aujourd_hui + datetime.timedelta(days=2)):
            lignes.append(f"{v.indicatif} — Garage le {heure_pour(a.rdv_garage, '%d/%m à %H:%M', institution=institution)}"
                          + (f", {a.garage}" if a.garage else "") + f" : {a.libelle}.")
        for carte in v.cartes_carburant.filter(actif=True, expire_le__isnull=False, expire_le__lte=bientot):
            lignes.append(f"{v.indicatif} — Carte carburant {carte.fournisseur} …{carte.fin_numero} "
                          f"{'expirée' if carte.expire_le < aujourd_hui else 'expire'} le {carte.expire_le:%d/%m/%Y}.")
        for m in manques(v):
            lignes.append(f"{v.indicatif} — Dotation incomplète : {m['libelle']}, {m['a_bord']} à bord sur "
                          f"{m['attendu']} attendu(s).")
        lignes += _alertes_peremption(v, aujourd_hui)
        pret = v.prets.filter(statut="EN_COURS", retour_prevu__lt=aujourd_hui).select_related("tiers").first()
        if pret is not None:
            lignes.append(f"{v.indicatif} — Prêt à {pret.tiers.nom} : retour attendu le {pret.retour_prevu:%d/%m/%Y}.")
    return lignes


def _alertes_peremption(v, aujourd_hui) -> list[str]:
    """Les dates à bord : celles du stock (lots), et celles relevées au dernier contrôle sur les
    points « péremption » (ce qui n'est pas suivi au stock)."""
    from .models import ArticleStock
    lignes, bientot = [], aujourd_hui + datetime.timedelta(days=JOURS_RAPPEL)
    lots = _lots(v.depot_id)
    noms = {str(a.id): a for a in ArticleStock.objects.filter(pk__in=list(lots))}
    for article, liste in sorted(lots.items(), key=lambda x: noms[x[0]].designation.lower() if x[0] in noms else ""):
        a = noms.get(article)
        if a is None:
            continue
        perime = sum(l["quantite"] for l in liste if l["date_peremption"] and l["date_peremption"] < aujourd_hui)
        proches = [l for l in liste if l["date_peremption"] and aujourd_hui <= l["date_peremption"] <= bientot]
        if perime:
            lignes.append(f"{v.indicatif} — Périmé à bord : {a.designation}, {int(perime)} {a.unite} à remplacer.")
        if proches:
            lignes.append(f"{v.indicatif} — Bientôt périmé à bord : {a.designation}, "
                          f"{int(sum(l['quantite'] for l in proches))} {a.unite} le {proches[0]['date_peremption']:%d/%m/%Y}.")
    vus = set()
    for c in v.controles.prefetch_related("reponses__point")[:10]:
        for r in c.reponses.all():
            if r.point.type != TypePointChecklist.PEREMPTION or r.point_id in vus:
                continue
            vus.add(r.point_id)
            if r.peremption and r.peremption < aujourd_hui:
                lignes.append(f"{v.indicatif} — Périmé : {r.point.libelle}"
                              + (f" ({r.point.section})" if r.point.section else "") + f", depuis le {r.peremption:%d/%m/%Y}.")
            elif r.peremption and r.peremption <= bientot:
                lignes.append(f"{v.indicatif} — Bientôt périmé : {r.point.libelle}"
                              + (f" ({r.point.section})" if r.point.section else "") + f", le {r.peremption:%d/%m/%Y}.")
    return lignes


# ── Réarmement (16/12/2026, d'après StockPulse) ────────────────────────────────────────────
# Après une sortie, remettre la dotation à niveau d'un geste : ce qui manque à bord (d'après la
# liste en vigueur) passe du local du véhicule (ou d'un autre dépôt) dans le véhicule.

def manques(vehicule) -> list[dict]:
    """Ce qui manque à bord par rapport aux points de la liste liés à un article du stock."""
    checklist = checklist_en_vigueur(vehicule.modele)
    if checklist is None:
        return []
    a_bord = _a_bord(vehicule, valides=True)        # un périmé ne compte pas : il faut le remplacer
    resultat = []
    for p in checklist.points.filter(article__isnull=False, quantite_attendue__isnull=False).select_related("article"):
        present = int(a_bord.get(str(p.article_id), 0) or 0)
        if present < p.quantite_attendue:
            resultat.append({"point": str(p.id), "libelle": p.libelle, "article": str(p.article_id),
                             "designation": p.article.designation, "unite": p.article.unite,
                             "attendu": p.quantite_attendue, "a_bord": present, "manque": p.quantite_attendue - present})
    return resultat


def rearmement(vehicule, depuis=None) -> dict:
    """L'aperçu : ce qui manque, et ce que le dépôt source peut fournir (hors périmés)."""
    depot = depuis or vehicule.base
    dispo = {}
    if depot is not None:
        aujourd_hui = timezone.localdate()
        dispo = {article: sum(l["quantite"] for l in lots if not (l["date_peremption"] and l["date_peremption"] < aujourd_hui))
                 for article, lots in _lots(depot.id).items()}
    lignes = manques(vehicule)
    for m in lignes:
        m["disponible"] = int(dispo.get(m["article"], 0) or 0) if depot is not None else None
    return {"depuis": str(depot.id) if depot else None, "depuis_nom": depot.nom if depot else None, "lignes": lignes}


@transaction.atomic
def rearmer(vehicule, *, depuis=None, par=None) -> dict:
    """Transfère du dépôt source vers le véhicule ce qui manque, dans la limite du disponible.
    Rend {transfere: [...], restant: [...]} : le restant est à commander ou à chercher ailleurs."""
    from . import stocks
    from .models import ArticleStock, TypeMouvementStock
    from .stocks import ErreurStock, transferer
    depot = depuis or vehicule.base
    if depot is None:
        raise ErreurParc("Indiquez d'où prendre le matériel : le véhicule n'a pas de local de rattachement.")
    if vehicule.depot_id is None:
        raise ErreurParc("Rien n'est encore suivi à bord de ce véhicule.")
    aujourd_hui = timezone.localdate()
    # 1. Les périmés à bord sortent du véhicule : ils ne soignent plus personne.
    retire = []
    for article_id, lots in _lots(vehicule.depot_id).items():
        for l in lots:
            if l["date_peremption"] and l["date_peremption"] < aujourd_hui:
                article = ArticleStock.objects.get(pk=article_id)
                stocks.enregistrer(article=article, depot=vehicule.depot, type_mouvement=TypeMouvementStock.SORTIE,
                                   quantite=l["quantite"], auteur=par, lot=l["lot"], date_peremption=l["date_peremption"],
                                   motif=f"Périmé, retiré de {vehicule.indicatif}")
                retire.append({"designation": article.designation, "unite": article.unite, "quantite": int(l["quantite"]),
                               "lot": l["lot"], "date_peremption": l["date_peremption"]})
    # 2. Ce qui manque monte à bord, le lot qui périme le plus tôt d'abord, jamais un périmé.
    apercu = rearmement(vehicule, depot)
    lots_local = _lots(depot.id)
    transfere, restant = [], []
    for m in apercu["lignes"]:
        reste = min(m["manque"], m["disponible"] or 0)
        quantite = reste
        article = ArticleStock.objects.get(pk=m["article"]) if reste > 0 else None
        for l in lots_local.get(m["article"], []):
            if reste <= 0:
                break
            if l["date_peremption"] and l["date_peremption"] < aujourd_hui:
                continue
            prise = min(reste, l["quantite"])
            try:
                transferer(article=article, source=depot, destination=vehicule.depot, quantite=prise, auteur=par,
                           lot=l["lot"], date_peremption=l["date_peremption"], motif=f"Réarmement {vehicule.indicatif}")
            except ErreurStock as e:
                raise ErreurParc(str(e))
            reste -= prise
        if quantite > 0:
            transfere.append({**m, "quantite": quantite})
        if quantite < m["manque"]:
            restant.append({**m, "quantite": m["manque"] - quantite})
    return {"transfere": transfere, "restant": restant, "retire": retire, "depuis_nom": depot.nom}


# ── Carnet de bord ─────────────────────────────────────────────────────────────────────────

def enregistrer_carnet(vehicule, *, date, par=None, conducteur_nom="", km_depart=None, km_arrivee=None, motif="",
                       litres=None, montant=None, commentaire="", carte=None):
    from .models import CarnetBord
    if date is None:
        raise ErreurParc("Indiquez la date.")
    if km_depart is not None and km_arrivee is not None and km_arrivee < km_depart:
        raise ErreurParc("Le kilométrage d'arrivée précède celui du départ.")
    if not (km_arrivee is not None or litres is not None or (motif or "").strip()):
        raise ErreurParc("Saisissez un trajet (kilométrage, motif) ou un plein (litres).")
    ligne = CarnetBord.objects.create(
        vehicule=vehicule, date=date, conducteur=par,
        conducteur_nom=((conducteur_nom or "").strip() or (par.get_full_name() if par else ""))[:120],
        km_depart=km_depart, km_arrivee=km_arrivee, motif=(motif or "").strip()[:160], litres=litres, montant=montant,
        carte=carte,
        commentaire=(commentaire or "").strip()[:300], environment=vehicule.environment)
    _monter_kilometrage(vehicule, km_arrivee if km_arrivee is not None else km_depart)
    return ligne


def _prevenir_bureau(vehicule, titre, corps, *, urgent=False):
    from .notifications_application import prevenir
    destinataires = ContactInstitution.objects.filter(institution=vehicule.institution, actif=True,
                                                      membre_bureau=True).select_related("utilisateur")
    for c in destinataires:
        prevenir(c.utilisateur, titre, corps, urgent=urgent, lien="/admin/dispositifs?onglet=vehicules",
                 institution=vehicule.institution, environment=vehicule.environment)



# ── Scellés (16/12/2026) ──────────────────────────────────────────────────────────────────

def poser_scelle(vehicule, point_libelle, numero, *, par=None):
    """Un scellé neuf sur le sac ou le coffre : l'ancien est réputé rompu."""
    from .models import ScelleVehicule
    numero = (numero or "").strip()[:40]
    if not numero:
        raise ErreurParc("Indiquez le numéro du scellé.")
    vehicule.scelles.filter(point=point_libelle, rompu_le__isnull=True).update(rompu_le=timezone.now())
    return ScelleVehicule.objects.create(vehicule=vehicule, point=point_libelle[:160], numero=numero, pose_par=par,
                                         environment=vehicule.environment)


# ── Départ et retour de renfort (16/12/2026) ──────────────────────────────────────────────

def ecart_renfort(vehicule) -> dict | None:
    """Le dernier inventaire de retour comparé à l'inventaire de départ qui le précède : ce qui
    a été consommé, perdu ou abîmé pendant le renfort."""
    from .models import MomentControle
    retour = vehicule.controles.filter(moment=MomentControle.RETOUR).first()
    if retour is None:
        return None
    depart = vehicule.controles.filter(moment=MomentControle.DEPART, date__lt=retour.date).first()
    if depart is None:
        return {"depart": None, "retour": retour.date, "ecarts": []}
    avant = {r.point.libelle: r for r in depart.reponses.select_related("point")}
    ecarts = []
    for r in retour.reponses.select_related("point"):
        a = avant.get(r.point.libelle)
        if a is None:
            continue
        if a.quantite is not None and r.quantite is not None and r.quantite < a.quantite \
                and r.point.type == TypePointChecklist.QUANTITE:
            ecarts.append({"point": r.point.libelle, "depart": a.quantite, "retour": r.quantite,
                           "texte": f"{a.quantite - r.quantite} en moins"})
        elif a.resultat == ResultatPoint.OK and r.resultat != ResultatPoint.OK:
            ecarts.append({"point": r.point.libelle, "depart": a.get_resultat_display(), "retour": r.get_resultat_display(),
                           "texte": r.get_resultat_display().lower()})
    return {"depart": depart.date, "retour": retour.date, "crise": retour.crise.name if retour.crise_id else "",
            "ecarts": ecarts}


# ── Hygiène (16/12/2026) ──────────────────────────────────────────────────────────────────

def echeance_hygiene(protocole, aujourd_hui=None) -> dict:
    aujourd_hui = aujourd_hui or timezone.localdate()
    dernier = protocole.passages.first()
    dernier_le = timezone.localtime(dernier.fait_le).date() if dernier else None
    if not protocole.tous_les_jours:
        return {"dernier": dernier_le, "prochain": None, "etat": "a_la_demande"}
    if dernier_le is None:                       # jamais faite : à faire maintenant
        return {"dernier": None, "prochain": aujourd_hui, "etat": "du"}
    prochain = dernier_le + datetime.timedelta(days=protocole.tous_les_jours)
    etat = "du" if prochain <= aujourd_hui else ("proche" if prochain == aujourd_hui + datetime.timedelta(days=1) else "a_jour")
    return {"dernier": dernier_le, "prochain": prochain, "etat": etat}


def enregistrer_hygiene(protocole, *, par, signe_nom, produits="", commentaire=""):
    from .models import HygieneFaite
    signe_nom = (signe_nom or "").strip()
    if not signe_nom:
        raise ErreurParc("Signez : tapez votre nom.")
    return HygieneFaite.objects.create(protocole=protocole, fait_par=par, signe_nom=signe_nom[:120],
                                       produits=(produits or "").strip()[:200], commentaire=(commentaire or "").strip()[:300],
                                       environment=protocole.environment)


# ── Bouteilles de gaz médical (16/12/2026) ────────────────────────────────────────────────

def bouteilles(vehicule):
    """Les bouteilles à bord : les appareils « gaz » rangés dans le dépôt du véhicule."""
    from .models import AppareilStock
    if not vehicule.depot_id:
        return AppareilStock.objects.none()
    return AppareilStock.objects.filter(depot_id=vehicule.depot_id).exclude(gaz="").exclude(etat="REFORME")


def relever_pression(appareil, bar):
    try:
        bar = int(bar)
    except (TypeError, ValueError):
        raise ErreurParc("Pression : un nombre de bars.")
    if not 0 <= bar <= 400:
        raise ErreurParc("Pression : entre 0 et 400 bars.")
    appareil.pression_bar, appareil.pression_le = bar, timezone.now()
    appareil.save(update_fields=["pression_bar", "pression_le"])
    return appareil


@transaction.atomic
def echanger_bouteille(vide, pleine, vehicule):
    """La bouteille vide quitte le véhicule pour le local ; la pleine prend sa place."""
    if pleine.institution_id != vehicule.institution_id or not pleine.gaz:
        raise ErreurParc("Choisissez une bouteille de l'institution.")
    if vide.depot_id != vehicule.depot_id:
        raise ErreurParc("Cette bouteille n'est pas à bord.")
    retour = pleine.depot or vehicule.base
    pleine.depot_id, vide.depot = vehicule.depot_id, retour
    pleine.save(update_fields=["depot"])
    vide.save(update_fields=["depot"])
    return pleine


# ── Prise de garde et supervision (16/12/2026) ────────────────────────────────────────────

def etat_vehicule(v, aujourd_hui=None) -> dict:
    """Ce que l'équipe montante doit savoir d'un véhicule, en une ligne."""
    aujourd_hui = aujourd_hui or timezone.localdate()
    en_cours = next((i for i in v.indisponibilites.all() if i.debut <= timezone.now() and (i.fin is None or i.fin > timezone.now())), None)
    dernier = v.controles.filter(section="").first()
    ouvertes = v.anomalies.exclude(statut=StatutAnomalie.RESOLUE)
    return {
        "id": str(v.id), "indicatif": v.indicatif, "modele": v.modele.nom if v.modele_id else "",
        "base": v.base.nom if v.base_id else "",
        "disponible": en_cours is None, "etat": en_cours.get_motif_display() if en_cours else "Disponible",
        "controle_du_jour": bool(dernier and timezone.localtime(dernier.date).date() == aujourd_hui),
        "dernier_controle": dernier.date if dernier else None,
        "anomalies": ouvertes.count(), "bloquantes": ouvertes.filter(gravite=GraviteAnomalie.BLOQUANTE).count(),
        "hygiene_due": sum(1 for p in v.protocoles_hygiene.filter(actif=True) if echeance_hygiene(p, aujourd_hui)["etat"] == "du"),
        "bouteilles_basses": sum(1 for b in bouteilles(v) if b.pression_bar is not None and b.pression_bar < b.pression_min),
        "dotation_incomplete": len(manques(v)),
    }


def synthese_garde(institution, environment) -> dict:
    from .models import ConsigneParc, Vehicule
    aujourd_hui = timezone.localdate()
    vehicules = Vehicule.objects.filter(institution=institution, environment=environment, actif=True) \
        .select_related("modele", "base").prefetch_related("indisponibilites").order_by("indicatif")
    consignes = ConsigneParc.objects.filter(institution=institution, environment=environment, close=False) \
        .exclude(jusqu_au__lt=aujourd_hui).select_related("auteur")
    return {
        "date": aujourd_hui,
        "vehicules": [etat_vehicule(v, aujourd_hui) for v in vehicules],
        "consignes": [{"id": str(c.id), "texte": c.texte, "date": c.date, "jusqu_au": c.jusqu_au,
                       "auteur": c.auteur.get_full_name() if c.auteur_id else ""} for c in consignes],
    }


def supervision(institution, environment) -> list[dict]:
    """L'état du parc de l'institution et de celles qui en dépendent (comité départemental,
    antennes) : de quoi voir d'un coup d'œil où ça manque."""
    from .models import Institution, Vehicule
    ids, front = [institution.id], [institution.id]
    while front:                                     # descend toute l'arborescence
        front = list(Institution.objects.filter(institution_parente_id__in=front).values_list("id", flat=True))
        ids += [i for i in front if i not in ids]
    lignes = []
    for inst in Institution.objects.filter(id__in=ids):
        vs = Vehicule.objects.filter(institution=inst, environment=environment, actif=True) \
            .select_related("modele", "base").prefetch_related("indisponibilites")
        etats = [etat_vehicule(v) for v in vs]
        if not etats and inst.id != institution.id:
            continue
        lignes.append({
            "institution": str(inst.id), "nom": inst.nom, "vehicules": len(etats),
            "disponibles": sum(1 for e in etats if e["disponible"]),
            "bloquantes": sum(e["bloquantes"] for e in etats), "anomalies": sum(e["anomalies"] for e in etats),
            "non_controles": sum(1 for e in etats if not e["controle_du_jour"]),
            "alertes": len(alertes(inst, environment)),
        })
    return sorted(lignes, key=lambda l: (l["institution"] != str(institution.id), l["nom"].lower()))



# ── Dossier PDF du véhicule (16/12/2026) ──────────────────────────────────────────────────

def dossier_pdf(vehicule, du: datetime.date, au: datetime.date) -> dict:
    """Ce que dit le PDF (core/rapports_pdf.py, nature « vehicule ») sur la période."""
    j = lambda d: d.strftime("%d/%m/%Y") if d else ""               # noqa: E731
    # Heures dans le fuseau du parc, nommé une fois dans la période (20/12/2026).
    from .heure_locale import fuseau_pour, libelle
    fuseau = fuseau_pour(institution=vehicule.institution)
    h = lambda d: d.astimezone(fuseau).strftime("%d/%m/%Y %H:%M") if d else ""   # noqa: E731
    dans = {"date__date__gte": du, "date__date__lte": au}
    controles = []
    for c in vehicule.controles.filter(**dans).prefetch_related("reponses__point"):
        defauts = [f"{r.point.libelle} : {r.get_resultat_display().lower()}" + (f" (scellé {r.scelle})" if r.scelle else "")
                   for r in c.reponses.all() if r.resultat != ResultatPoint.OK]
        controles.append([h(c.date), c.get_moment_display() + (f" — {c.section}" if c.section else ""), c.signe_nom,
                          "Conforme" if c.conforme else "; ".join(defauts)])
    anomalies = [[h(a.date_signalement), a.get_zone_display() if a.zone else "", a.libelle, a.get_gravite_display(),
                  a.get_statut_display() + (f" le {h(a.resolue_le)}" if a.resolue_le else ""), f"{a.cout} €" if a.cout else ""]
                 for a in vehicule.anomalies.filter(date_signalement__date__gte=du, date_signalement__date__lte=au)]
    from .models import HygieneFaite
    hygiene = [[h(x.fait_le), x.protocole.libelle, x.signe_nom, x.produits]
               for x in HygieneFaite.objects.filter(protocole__vehicule=vehicule, fait_le__date__gte=du, fait_le__date__lte=au)
               .select_related("protocole")]
    carnet = [[j(l.date), l.conducteur_nom, l.motif,
               f"{l.km_depart or '?'} → {l.km_arrivee or '?'}" if (l.km_depart or l.km_arrivee) else "",
               f"{l.litres} L" if l.litres else "", f"{l.montant} €" if l.montant else ""]
              for l in vehicule.carnet.filter(date__gte=du, date__lte=au)]
    entretiens = [[j(e.date), e.libelle, f"{e.kilometrage} km" if e.kilometrage else "", e.garage, f"{e.cout} €" if e.cout else ""]
                  for e in vehicule.entretiens.filter(date__gte=du, date__lte=au)]
    prets = [[j(p.date_debut), p.tiers.nom, j(p.date_retour), p.get_statut_display()]
             for p in vehicule.prets.filter(date_debut__lte=au).exclude(date_retour__lt=du).select_related("tiers")]
    return {
        "indicatif": vehicule.indicatif, "periode": f"du {j(du)} au {j(au)} ({libelle(fuseau)})",
        "modele": vehicule.modele.nom if vehicule.modele_id else "", "immatriculation": vehicule.immatriculation,
        "institution": vehicule.institution.nom,
        "kilometrage": f"{vehicule.kilometrage} km" if vehicule.kilometrage is not None else "",
        "ct": j(vehicule.echeance_controle_technique), "assurance": j(vehicule.echeance_assurance),
        "sections": [
            ("Contrôles signés", ["Date", "Contrôle", "Signé par", "Résultat"], controles, [28, 38, 36, 78]),
            ("Anomalies", ["Signalée", "Zone", "Défaut", "Gravité", "Suite", "Coût"], anomalies, [26, 20, 60, 22, 34, 18]),
            ("Hygiène et désinfection", ["Fait le", "Protocole", "Signé par", "Produits"], hygiene, [30, 55, 45, 50]),
            ("Carnet de bord", ["Date", "Conducteur", "Motif", "Compteur", "Plein", "Montant"], carnet, [20, 34, 50, 34, 20, 22]),
            ("Entretien", ["Date", "Entretien", "Kilométrage", "Garage", "Coût"], entretiens, [22, 60, 28, 50, 20]),
            ("Prêts", ["Depuis le", "À", "Rendu le", "Suite"], prets, [30, 80, 30, 40]),
        ],
    }
