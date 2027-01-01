"""L'import des installations classées ne s'ouvre pas aux structures à accès limité (31/12/2026)."""
from unittest.mock import patch

from core.tests.crises.test_depot_jusqu_au_responsable import PROD, _client, _structure, monde  # noqa: F401


def test_l_import_est_reserve_aux_collectivites(monde):  # noqa: F811
    _, club = _structure("Club", "ASSOCIATION", type_compte="AUT_LOCALE")
    url = "/api/animaux/lots/importer-installations-classees/"
    with patch("core.elevage.importer_elevages_icpe", return_value=0) as importer:
        for refuse in (monde["btp"], club, monde["auteur"]):
            assert _client(refuse).post(url, {}, format="json", **PROD).status_code == 403
        assert not importer.called
        assert _client(monde["maire"]).post(url, {}, format="json", **PROD).status_code == 200
