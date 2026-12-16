"""Un titre qui en vaut d'autres : un PSE2 vaut un PSE1, un permis C vaut un permis B.

Les inclusions sont déclarées sur le catalogue (`Qualification.inclut`) et sont transitives :
PSE2 ⊃ PSE1 ⊃ PSC1, donc un PSE2 vaut aussi un PSC1. Le graphe est petit (quelques dizaines
de titres) : on le charge entier, une fois par appel, plutôt que de le parcourir en SQL.

Un titre périmé ou refusé n'inclut rien : l'inclusion suit le titre réellement détenu, et c'est
lui qui est filtré par ses dates et son statut avant d'être étendu (`titres_effectifs`).
"""
import datetime

from django.db.models import Q


def graphe():
    """{titre: {titres qu'il inclut directement}}."""
    from .models import Qualification

    liens = {}
    for haut, bas in Qualification.inclut.through.objects.values_list("from_qualification_id",
                                                                       "to_qualification_id"):
        liens.setdefault(haut, set()).add(bas)
    return liens


def fermeture(ids, liens=None) -> set:
    """Les titres donnés, et tout ce qu'ils valent, de proche en proche (boucles tolérées)."""
    liens = graphe() if liens is None else liens
    vus = set()
    pile = list(ids)
    while pile:
        courant = pile.pop()
        if courant in vus:
            continue
        vus.add(courant)
        pile.extend(liens.get(courant, ()))
    return vus


def equivalents(qualification_id, liens=None) -> set:
    """Les titres qui valent celui-ci : lui-même, et tous ceux qui l'incluent."""
    liens = graphe() if liens is None else liens
    inverse = {}
    for haut, bas_s in liens.items():
        for bas in bas_s:
            inverse.setdefault(bas, set()).add(haut)
    return fermeture([qualification_id], inverse)


def titres_effectifs(utilisateur_ids, environnement, *, a_la_date=None, verifies_seulement=False,
                     liens=None) -> dict:
    """{utilisateur: {titres valables à la date, inclusions comprises}}.

    Refusé : jamais. Déclaré : seulement si `verifies_seulement` est faux — une case cochée
    par son titulaire n'est pas un titre vérifié, et l'appelant doit pouvoir choisir."""
    from .models import QualificationMembre, StatutQualification

    a_la_date = a_la_date or datetime.date.today()
    titres = QualificationMembre.objects.filter(
        utilisateur_id__in=list(utilisateur_ids), environment=environnement,
    ).filter(Q(date_expiration__isnull=True) | Q(date_expiration__gte=a_la_date))
    if verifies_seulement:
        titres = titres.filter(statut=StatutQualification.VERIFIEE)
    else:
        titres = titres.exclude(statut=StatutQualification.REFUSEE)

    detenus = {}
    for utilisateur_id, qualification_id in titres.values_list("utilisateur_id", "qualification_id"):
        detenus.setdefault(utilisateur_id, set()).add(qualification_id)
    liens = graphe() if liens is None else liens
    return {u: fermeture(ids, liens) for u, ids in detenus.items()}
