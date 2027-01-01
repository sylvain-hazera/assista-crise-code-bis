"""Export PDF de la veille du territoire (01/01/2027)."""
import pytest
from rest_framework.test import APIClient

URL = "/api/veille/export-pdf/"
pytestmark = pytest.mark.django_db


def test_la_page_en_pdf(create_user):
    client = APIClient()
    client.force_authenticate(create_user(username="v@essai.test", email="v@essai.test"))
    blocs = [{"genre": "titre", "niveau": 2, "texte": "Orages & pluie"}, {"genre": "texte", "texte": "≥ 30 mm/h <b>"},
             {"genre": "tableau", "lignes": [["Commune", "Total"]] + [[f"Commune {i}", "177"] for i in range(200)] + [["Seule"]]}]
    r = client.post(URL, {"blocs": blocs}, format="json")
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf" and r.content[:5] == b"%PDF-"


@pytest.mark.parametrize("blocs", [None, [], ["x"], [{"genre": "image"}], [{"genre": "texte", "texte": 3}],
                                   [{"genre": "tableau", "lignes": [[]]}], [{"genre": "texte", "texte": "x" * 7000}]])
def test_refuse_ce_qui_n_est_pas_une_page(create_user, blocs):
    client = APIClient()
    client.force_authenticate(create_user(username="v@essai.test", email="v@essai.test"))
    assert client.post(URL, {"blocs": blocs}, format="json").status_code == 400


def test_il_faut_un_compte(client):
    assert client.post(URL, {"blocs": []}, content_type="application/json").status_code in (401, 403)
