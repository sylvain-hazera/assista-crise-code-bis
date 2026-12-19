"""Tests de telecharger_tuiles.py — bbox_zone est vérifié contre le vrai fichier
data/departements_limitrophes.json (généré depuis des géométries officielles, pas un mock) ;
extraire() est vérifié avec subprocess.run mocké, aucun vrai téléchargement en test."""
from unittest.mock import patch

import pytest

import telecharger_tuiles as tt


def test_departements_limitrophes_charge_96_departements():
    # Plus les collectivités d'outre-mer (975, 977, 978, 986, 987, 988 ; 19/12/2026).
    departements = tt._charger_departements()
    assert len(departements) == 102
    assert len([c for c in departements if len(c) == 2]) == 96


def test_bbox_zone_sans_limitrophes_egale_la_bbox_du_departement():
    departements = tt._charger_departements()
    bbox = tt.bbox_zone("38", inclure_limitrophes=False, departements=departements)
    assert tuple(bbox) == tuple(departements["38"]["bbox"])


def test_bbox_zone_avec_limitrophes_est_plus_large():
    departements = tt._charger_departements()
    bbox_seule = tt.bbox_zone("38", inclure_limitrophes=False, departements=departements)
    bbox_large = tt.bbox_zone("38", inclure_limitrophes=True, departements=departements)
    assert bbox_large[0] <= bbox_seule[0]
    assert bbox_large[1] <= bbox_seule[1]
    assert bbox_large[2] >= bbox_seule[2]
    assert bbox_large[3] >= bbox_seule[3]


def test_bbox_zone_departement_inconnu_leve_une_erreur():
    with pytest.raises(ValueError):
        tt.bbox_zone("999", departements=tt._charger_departements())


def test_isere_a_les_bons_limitrophes_connus():
    # Sanity check contre la géographie réelle, pas juste contre le fichier lui-même — si ce
    # test casse après une régénération du fichier, c'est le fichier qu'il faut suspecter.
    departements = tt._charger_departements()
    assert departements["38"]["limitrophes"] == ["01", "05", "07", "26", "42", "69", "73"]


def test_paris_a_les_bons_limitrophes_connus():
    departements = tt._charger_departements()
    assert departements["75"]["limitrophes"] == ["92", "93", "94"]


def test_extraire_appelle_pmtiles_avec_la_bonne_bbox(tmp_path):
    sortie = str(tmp_path / "tuiles.pmtiles")
    with patch("telecharger_tuiles.subprocess.run") as mock_run:
        tt.extraire("38", sortie, source="https://example.test/build.pmtiles", maxzoom=12)

    mock_run.assert_called_once()
    commande = mock_run.call_args.args[0]
    assert commande[0] == "pmtiles"
    assert commande[1] == "extract"
    assert commande[2] == "https://example.test/build.pmtiles"
    assert commande[3] == sortie
    assert any(arg.startswith("--bbox=") for arg in commande)
    assert "--maxzoom=12" in commande


def test_extraire_sans_source_prend_le_dernier_build(monkeypatch):
    # Plus d'URL à recopier : sans source, le dernier build Protomaps est trouvé tout seul.
    monkeypatch.setattr(tt, "PMTILES_SOURCE_DEFAUT", None)
    monkeypatch.setattr(tt, "dernier_build", lambda: "https://build.protomaps.com/20261020.pmtiles")
    commandes = []
    monkeypatch.setattr(tt.subprocess, "run", lambda commande, **kw: commandes.append(commande))
    tt.extraire("38", "/tmp/sortie.pmtiles", source=None)
    assert commandes[0][2] == "https://build.protomaps.com/20261020.pmtiles"


def test_dernier_build_prend_la_cle_la_plus_recente():
    import json as _json
    from telecharger_tuiles import dernier_build
    liste = [{"key": "20260901.pmtiles"}, {"key": "20261020.pmtiles"}, {"key": "20250101.pmtiles"}, {"key": "notes.txt"}]
    assert dernier_build(lecteur=lambda url: _json.dumps(liste).encode()) == "https://build.protomaps.com/20261020.pmtiles"


def test_telecharger_assets_extrait_polices_et_pictogrammes(tmp_path):
    import io
    import zipfile
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("basemaps-assets-main/fonts/Noto Sans Regular/0-255.pbf", b"police")
        z.writestr("basemaps-assets-main/sprites/v4/light.json", b"{}")
        z.writestr("basemaps-assets-main/README.md", b"ignore")
        z.writestr("basemaps-assets-main/fonts/../../evasion.txt", b"jamais")
    dossier = str(tmp_path / "assets")
    nb = tt.telecharger_assets(dossier, lecteur=lambda url: tampon.getvalue())
    assert nb == 2
    assert (tmp_path / "assets" / "fonts" / "Noto Sans Regular" / "0-255.pbf").read_bytes() == b"police"
    assert (tmp_path / "assets" / "sprites" / "v4" / "light.json").exists()
    assert not (tmp_path / "evasion.txt").exists()


def test_la_nouvelle_caledonie_a_sa_zone_sans_voisin():
    # 19/12/2026 : un satellite en Nouvelle-Calédonie (SATELLITE_DEPARTEMENT=988).
    bbox = tt.bbox_zone("988", departements=tt._charger_departements())
    assert bbox[0] < 164 and bbox[2] > 168 and bbox[1] < -22.5 and bbox[3] > -20
