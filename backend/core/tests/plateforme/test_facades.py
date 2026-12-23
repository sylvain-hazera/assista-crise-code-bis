"""Garde-fous du découpage de core/views.py et core/models.py en modules.

Les deux fichiers restent des façades : ils réexportent, nom par nom, ce qu'on en a sorti. Ces
tests tiennent les règles qui rendent ce découpage sûr. Aucun n'a besoin de la base.

Le registre (core/tests/fractionnement.json) liste les modules sortis de chaque façade et le
plafond de taille de chacune ; noms_facades.json fige les noms qu'elles exportaient au départ.
"""
import ast
import builtins
import importlib
import json
import re
import symtable
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
TESTS = CORE / "tests"
REGISTRE = json.loads((TESTS / "fractionnement.json").read_text(encoding="utf-8"))
NOMS_FIGES = json.loads((Path(__file__).resolve().parent / "noms_facades.json").read_text(encoding="utf-8"))
FACADES = {"views": REGISTRE["modules_vues"], "models": REGISTRE["modules_modeles"]}


def _definitions(chemin):
    """Noms définis au premier niveau d'un fichier (classes, fonctions, affectations), hors imports."""
    noms = []
    for noeud in ast.parse(chemin.read_text(encoding="utf-8")).body:
        if isinstance(noeud, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            noms.append(noeud.name)
        elif isinstance(noeud, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            cibles = noeud.targets if isinstance(noeud, ast.Assign) else [noeud.target]
            noms.extend(n.id for c in cibles for n in ast.walk(c) if isinstance(n, ast.Name))
    return noms


@pytest.mark.parametrize("facade", sorted(FACADES))
def test_la_facade_exporte_toujours_les_noms_du_depart(facade):
    """`from core.views import X` et `from core.models import X` doivent marcher comme avant le
    découpage, pour tout X d'alors : le reste du code, les migrations et les tests en dépendent."""
    module = importlib.import_module(f"core.{facade}")
    perdus = sorted(set(NOMS_FIGES[facade]) - set(vars(module)))
    assert perdus == [], (
        f"core.{facade} n'exporte plus : {perdus}. Un nom déplacé dans un module doit rester "
        f"réexporté par core/{facade}.py (bloc « Modules extraits de ce fichier »).")


@pytest.mark.parametrize("facade", sorted(FACADES))
def test_aucun_nom_n_est_defini_dans_deux_modules(facade):
    """Du code déplacé qui réapparaît dans la façade (fichier réécrit depuis une copie périmée) ne
    lève aucune erreur côté vues : la vieille définition masquerait la nouvelle en silence."""
    ou = {}
    doublons = []
    for nom_module in [facade] + FACADES[facade]:
        for nom in _definitions(CORE / f"{nom_module}.py"):
            if nom in ou:
                doublons.append(f"{nom} ({ou[nom]}.py et {nom_module}.py)")
            ou[nom] = nom_module
    assert doublons == [], f"Définis deux fois : {doublons}. Garder la définition du module extrait."


@pytest.mark.parametrize("facade", sorted(FACADES))
def test_un_module_extrait_n_importe_pas_sa_facade_au_premier_niveau(facade):
    """La façade importe ses modules ; l'inverse au premier niveau est un import circulaire, qui
    casse dès que le module extrait est importé le premier. Importer le module qui définit le nom
    (ou, à défaut, importer la façade à l'intérieur de la fonction)."""
    fautifs = []
    for nom_module in FACADES[facade]:
        for noeud in ast.parse((CORE / f"{nom_module}.py").read_text(encoding="utf-8")).body:
            if isinstance(noeud, ast.Import):
                cites = [a.name for a in noeud.names]
            elif isinstance(noeud, ast.ImportFrom):
                base = ("core." if noeud.level == 1 else "") + (noeud.module or "")
                cites = [base] + [f"{base}.{a.name}".strip(".") for a in noeud.names]
                if noeud.level == 1 and not noeud.module:
                    cites = [f"core.{a.name}" for a in noeud.names]
            else:
                continue
            if f"core.{facade}" in cites:
                fautifs.append(f"{nom_module}.py ligne {noeud.lineno}")
    assert fautifs == [], f"Import de core.{facade} au premier niveau : {fautifs}"


def test_les_modules_du_registre_existent_et_s_importent():
    """Un module extrait oublié au `git add` marche sur le poste et casse partout ailleurs."""
    for facade, modules in FACADES.items():
        for nom_module in modules:
            assert (CORE / f"{nom_module}.py").exists(), f"core/{nom_module}.py manque"
            importlib.import_module(f"core.{nom_module}")


# ── Noms globaux indéfinis ──────────────────────────────────────────────────────────────────

_INTEGRES = set(dir(builtins)) | {"__name__", "__file__", "__doc__", "__builtins__", "__spec__",
                                  "__package__", "__loader__", "__path__", "__class__"}


def _noms_globaux_lus(table):
    genre = str(table.get_type()).lower()
    noms = set()
    for s in table.get_symbols():
        if "module" in genre:
            if s.is_referenced():
                noms.add(s.get_name())
        elif s.is_global():
            noms.add(s.get_name())
    for enfant in table.get_children():
        noms |= _noms_globaux_lus(enfant)
    return noms


def _noms_indefinis(source):
    if re.search(r"^from\s+\S+\s+import\s+\*", source, re.M):
        return []
    table = symtable.symtable(source, "<module>", "exec")
    definis = {s.get_name() for s in table.get_symbols()
               if s.is_assigned() or s.is_imported() or s.is_namespace()}
    return sorted(_noms_globaux_lus(table) - definis - _INTEGRES)


def test_aucun_nom_global_indefini_dans_core():
    """Une fonction déplacée sans l'import dont elle se sert ne plante qu'à l'appel (NameError),
    donc en production si aucun test ne passe par là. Contrôle statique de tous les core/*.py :
    tout nom lu au niveau du module doit y être défini ou importé."""
    fautifs = {}
    for chemin in sorted(CORE.glob("*.py")):
        noms = _noms_indefinis(chemin.read_text(encoding="utf-8"))
        if noms:
            fautifs[chemin.name] = noms
    assert fautifs == {}, f"Noms lus sans être définis ni importés : {fautifs}"


# ── Cliquet de taille ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("fichier", sorted(REGISTRE["plafonds"]))
def test_les_facades_ne_regrossissent_pas(fichier):
    """core/views.py et core/models.py ne font plus que maigrir : le code nouveau s'écrit dans le
    module de son domaine (core/views_*.py, core/models_*.py). Le plafond est abaissé à chaque
    extraction, dans core/tests/fractionnement.json."""
    lignes = (CORE / fichier).read_text(encoding="utf-8").count("\n")
    plafond = REGISTRE["plafonds"][fichier]
    assert lignes <= plafond, (
        f"core/{fichier} fait {lignes} lignes pour un plafond de {plafond}. Écrire le code nouveau "
        "dans le module de son domaine plutôt que dans la façade.")


# ── Tests qui remplacent un nom des vues ────────────────────────────────────────────────────

def test_aucun_test_ne_remplace_un_nom_de_core_views_en_direct():
    """`patch("core.views.X")` ne touche que la façade : la vue déplacée lit X dans son module et
    le test appellerait la vraie fonction. Passer par core/tests/outils_vues.py (`patch_vues`,
    `poser_sur_vues`)."""
    motif = re.compile(r"""["']core\.views\.[A-Za-z_]|setattr\(\s*views\s*,""")
    fautifs = []
    for racine in (TESTS, CORE.parent / "platexco"):
        for chemin in sorted(racine.rglob("test*.py")):
            if chemin == Path(__file__).resolve():
                continue
            for i, ligne in enumerate(chemin.read_text(encoding="utf-8").split("\n"), 1):
                if motif.search(ligne):
                    fautifs.append(f"{chemin.relative_to(CORE.parent)}:{i}")
    assert fautifs == [], f"Remplacement direct d'un nom de core.views : {fautifs}"
