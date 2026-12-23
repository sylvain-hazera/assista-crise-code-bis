"""Remplacer, le temps d'un test, un nom que les vues lisent : `patch_vues`.

core/views.py est découpé en modules (core/views_*.py et quelques autres) qu'il réexporte. Une
vue déplacée lit ses noms dans SON module : `patch("core.views.commune_code_from_point")` ne
remplacerait que l'attribut de la façade, et le test appellerait la vraie fonction sans le dire.
`patch_vues` pose donc le même remplaçant sur core.views et sur chaque module qui en est sorti
et qui porte ce nom. La liste de ces modules est dans core/tests/fractionnement.json.

    with patch_vues("commune_code_from_point", return_value="33001") as faux: ...

    @patch_vues("commune_code_from_point")
    def test_x(self, faux): ...

    poser_sur_vues(monkeypatch, "send_branded_mail", ma_fonction)
"""
import importlib
import json
from pathlib import Path
from unittest import mock

REGISTRE = Path(__file__).resolve().parent / "fractionnement.json"


def registre():
    return json.loads(REGISTRE.read_text(encoding="utf-8"))


def modules_des_vues():
    """core.views d'abord, puis les modules qui en sont sortis."""
    facade = importlib.import_module("core.views")
    return [facade] + [importlib.import_module(f"core.{nom}") for nom in registre()["modules_vues"]]


def _porteurs(nom):
    """Les modules des vues où `nom` désigne le même objet que dans core.views."""
    facade, *autres = modules_des_vues()
    origine = getattr(facade, nom)       # AttributeError si le nom n'existe pas : faute de frappe
    return facade, [m for m in autres if getattr(m, nom, None) is origine]


class _PatchVues(type(mock.patch.object(mock, "DEFAULT"))):
    """Le patch ordinaire de core.views.<nom>, étendu aux modules extraits. Hériter de la classe
    de unittest.mock garde tout son comportement (décorateur, `with`, start/stop, autospec…)."""

    def __enter__(self):
        _, autres = _porteurs(self.attribute)
        remplacant = super().__enter__()
        pose = getattr(self.getter(), self.attribute)
        self._ailleurs = [mock.patch.object(m, self.attribute, pose) for m in autres]
        for p in self._ailleurs:
            p.start()
        return remplacant

    def __exit__(self, *exc_info):
        for p in reversed(getattr(self, "_ailleurs", [])):
            p.stop()
        self._ailleurs = []
        return super().__exit__(*exc_info)

    def copy(self):
        copie = super().copy()
        copie.__class__ = _PatchVues
        return copie


def patch_vues(nom, *args, **kwargs):
    """Comme `unittest.mock.patch("core.views.<nom>", …)`, sur tous les modules des vues."""
    facade = importlib.import_module("core.views")
    p = mock.patch.object(facade, nom, *args, **kwargs)
    p.__class__ = _PatchVues
    return p


def poser_sur_vues(monkeypatch, nom, valeur):
    """Comme `monkeypatch.setattr(core.views, nom, valeur)`, sur tous les modules des vues."""
    facade, autres = _porteurs(nom)
    for module in [facade] + autres:
        monkeypatch.setattr(module, nom, valeur)
