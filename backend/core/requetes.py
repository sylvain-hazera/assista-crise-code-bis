"""Filtrer sans DISTINCT (30/11/2026).

Un filtre qui traverse une relation multiple (membres d'une équipe, participants d'un dossier,
équipes d'une mission) multiplie les lignes ; on les dédoublonnait par `.distinct()`. Or ces
requêtes joignent aussi une dizaine de tables (select_related) et rapatrient une centaine de
colonnes : avec DISTINCT, Postgres passait 30 à 45 ms à PLANIFIER la requête (pour moins de
1 ms d'exécution), à chaque lecture de la relève de chaque téléphone. En sous-requête sur les
seuls identifiants, la planification tombe à 1 ou 2 ms, pour le même résultat.
"""


def sans_doublons(qs, *conditions, **filtres):
    """`qs` restreint aux objets qui vérifient `conditions` / `filtres`, sans doublon et sans
    DISTINCT : la jointure multiple ne vit que dans la sous-requête des identifiants."""
    return qs.filter(pk__in=qs.model._base_manager.filter(*conditions, **filtres).values('pk'))


def sans_doublons_de(qs, sous_ensemble):
    """`qs` restreint aux identifiants d'un queryset déjà filtré (qui peut contenir des doublons)."""
    return qs.filter(pk__in=sous_ensemble.values('pk'))
