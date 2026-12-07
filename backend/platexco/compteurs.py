"""Recapitulatifs par periode de l'annee civile : trimestre, semestre, annee.

Ce qu'une collectivite a fourni et ce dont elle a beneficie, cote a cote. Pas de solde, pas de
rang (decision du 06/12/2026 : les prets circulent, et une petite commune a faible budget ne
doit pas etre stigmatisee). Le quotidien et l'entraide de crise sont toujours comptes a part.
"""
import datetime
from collections import Counter

from django.db.models import Q
from rest_framework.exceptions import ValidationError

from .models import Categorie, EtatEchange, Echange, TypeAnnonce

LIBELLES_PERIODE = {
    "T1": "1er trimestre", "T2": "2e trimestre", "T3": "3e trimestre", "T4": "4e trimestre",
    "S1": "1er semestre", "S2": "2e semestre", "A": "Année",
}


def bornes(annee: int, periode: str):
    """(premier jour, lendemain du dernier jour) de la periode."""
    if periode == "A":
        return datetime.date(annee, 1, 1), datetime.date(annee + 1, 1, 1)
    if periode in ("S1", "S2"):
        mois = 1 if periode == "S1" else 7
        fin = datetime.date(annee, 7, 1) if periode == "S1" else datetime.date(annee + 1, 1, 1)
        return datetime.date(annee, mois, 1), fin
    if periode in ("T1", "T2", "T3", "T4"):
        n = int(periode[1])
        debut = datetime.date(annee, 3 * (n - 1) + 1, 1)
        fin = datetime.date(annee + 1, 1, 1) if n == 4 else datetime.date(annee, 3 * n + 1, 1)
        return debut, fin
    raise ValidationError({"periode": "T1 à T4, S1, S2 ou A."})


def periode_courante(aujourd_hui=None):
    d = aujourd_hui or datetime.date.today()
    return d.year, f"T{(d.month - 1) // 3 + 1}"


def _vide():
    return {"echanges": 0, "etoiles_fournies": 0, "etoiles_recues": 0,
            "par_type": {t: 0 for t in TypeAnnonce.values}, "partenaires": 0}


def _compter(echanges, institution):
    total = _vide()
    partenaires = set()
    for e in echanges:
        total["echanges"] += 1
        total["par_type"][e.type] += 1
        if e.fournisseur_id == institution.id:
            total["etoiles_fournies"] += e.etoiles
            total["etoiles_recues"] += e.etoiles_contrepartie
            partenaires.add(e.beneficiaire_id)
        else:
            total["etoiles_recues"] += e.etoiles
            total["etoiles_fournies"] += e.etoiles_contrepartie
            partenaires.add(e.fournisseur_id)
    total["partenaires"] = len(partenaires)
    return total


def echanges_valides(institution, environment, debut, fin):
    return (Echange.objects.filter(environment=environment, etat=EtatEchange.VALIDE,
                                   date_effet__gte=debut, date_effet__lt=fin)
            .filter(Q(fournisseur=institution) | Q(beneficiaire=institution))
            .select_related("fournisseur", "beneficiaire", "crise")
            .order_by("date_effet"))


def recap(institution, environment, annee: int, periode: str) -> dict:
    debut, fin = bornes(annee, periode)
    echanges = list(echanges_valides(institution, environment, debut, fin))
    quotidien = [e for e in echanges if not e.de_crise]
    crise = [e for e in echanges if e.de_crise]
    detail = []
    for e in echanges:
        fourni = e.fournisseur_id == institution.id
        partenaire = e.beneficiaire if fourni else e.fournisseur
        detail.append({
            "id": str(e.id), "date": e.date_effet.isoformat(), "titre": e.titre, "type": e.type,
            "nature": e.nature, "sens": "FOURNI" if fourni else "RECU",
            "partenaire": partenaire.nom, "etoiles": e.etoiles,
            "contrepartie": e.contrepartie, "etoiles_contrepartie": e.etoiles_contrepartie,
            "crise": e.crise.name if e.de_crise else None,
        })
    resultat = {
        "institution": {"id": str(institution.id), "nom": institution.nom},
        "annee": annee, "periode": periode, "libelle": f"{LIBELLES_PERIODE[periode]} {annee}",
        "debut": debut.isoformat(), "fin": (fin - datetime.timedelta(days=1)).isoformat(),
        "quotidien": _compter(quotidien, institution),
        "crise": _compter(crise, institution),
        "detail": detail,
    }
    # Pour une synthese (semestre, annee) : le meme compte trimestre par trimestre.
    if periode in ("S1", "S2", "A"):
        trimestres = {"S1": ("T1", "T2"), "S2": ("T3", "T4"), "A": ("T1", "T2", "T3", "T4")}[periode]
        resultat["trimestres"] = []
        for t in trimestres:
            d, f = bornes(annee, t)
            dans = [e for e in echanges if d <= e.date_effet < f]
            resultat["trimestres"].append({
                "periode": t, "libelle": LIBELLES_PERIODE[t],
                "quotidien": _compter([e for e in dans if not e.de_crise], institution),
                "crise": _compter([e for e in dans if e.de_crise], institution)})
    return resultat


def recap_reseau(departement_code, environment, annee: int, periode: str) -> dict:
    """Ce qui circule dans un departement : volumes et categories, jamais de collectivite
    designee ni classee."""
    debut, fin = bornes(annee, periode)
    echanges = list(Echange.objects.filter(
        environment=environment, etat=EtatEchange.VALIDE, date_effet__gte=debut, date_effet__lt=fin)
        .filter(Q(fournisseur__departement_code=departement_code)
                | Q(beneficiaire__departement_code=departement_code))
        .only("type", "categorie", "etoiles", "etoiles_contrepartie", "crise_id",
              "fournisseur_id", "beneficiaire_id"))
    actives = set()
    categories = Counter()
    for e in echanges:
        actives.update((e.fournisseur_id, e.beneficiaire_id))
        categories[e.categorie] += 1
    libelles = dict(Categorie.choices)

    def volumes(liste):
        return {"echanges": len(liste),
                "etoiles": sum(e.etoiles + e.etoiles_contrepartie for e in liste),
                "par_type": {t: sum(1 for e in liste if e.type == t) for t in TypeAnnonce.values}}

    return {
        "departement": departement_code, "annee": annee, "periode": periode,
        "libelle": f"{LIBELLES_PERIODE[periode]} {annee}",
        "quotidien": volumes([e for e in echanges if e.crise_id is None]),
        "crise": volumes([e for e in echanges if e.crise_id is not None]),
        "collectivites_actives": len(actives),
        "categories": [{"categorie": c, "libelle": libelles.get(c, c), "echanges": n}
                       for c, n in categories.most_common()],
    }
