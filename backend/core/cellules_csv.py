"""Cellules d'un export CSV : un texte saisi par un tiers ne doit pas devenir une formule quand
la collectivité ouvre le fichier dans un tableur."""
import re

_NOMBRE = re.compile(r"^[+-]?\d+(?:[.,]\d+)?$")
_DEBUTS_DE_FORMULE = ("=", "+", "-", "@", "\t", "\r")


def sans_formule(valeur):
    """La valeur telle qu'elle sera écrite : un texte qui commence comme une formule (=, +, -, @)
    est précédé d'une apostrophe, que le tableur affiche comme du texte. Les nombres, négatifs
    compris, restent des nombres."""
    if valeur is None:
        return ""
    if not isinstance(valeur, str):
        return valeur
    if valeur[:1] in _DEBUTS_DE_FORMULE and not _NOMBRE.match(valeur.strip()):
        return "'" + valeur
    return valeur


def ligne_sans_formule(valeurs) -> list:
    return [sans_formule(v) for v in valeurs]
