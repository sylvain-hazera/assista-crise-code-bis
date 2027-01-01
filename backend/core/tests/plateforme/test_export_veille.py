"""Export PDF de la veille du territoire (01/01/2027)."""
import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

URL = "/api/veille/export-pdf/"
pytestmark = pytest.mark.django_db


def envoyer(client, blocs):
    return client.post(URL, {"page": SimpleUploadedFile("page.json", json.dumps(blocs).encode(), "application/json")}, format="multipart")


def test_la_page_en_pdf(create_user):
    client = APIClient()
    client.force_authenticate(create_user(username="v@essai.test", email="v@essai.test"))
    blocs = [{"genre": "titre", "niveau": 2, "texte": "Orages & pluie"}, {"genre": "texte", "texte": "≥ 30 mm/h <b>", "puce": True},
             {"genre": "tableau", "lignes": [["Commune", "Total"]] + [[f"Commune {i}", "177"] for i in range(1200)] + [["Seule"]]}]
    r = envoyer(client, blocs)
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf" and r.content[:5] == b"%PDF-"


@pytest.mark.parametrize("blocs", [None, [], ["x"], [{"genre": "image"}], [{"genre": "texte", "texte": 3}],
                                   [{"genre": "tableau", "lignes": [[]]}], [{"genre": "texte", "texte": "x" * 21000}]])
def test_refuse_ce_qui_n_est_pas_une_page(create_user, blocs):
    client = APIClient()
    client.force_authenticate(create_user(username="v@essai.test", email="v@essai.test"))
    assert envoyer(client, blocs).status_code == 400


def test_il_faut_un_compte(client):
    assert client.post(URL, {"blocs": []}, content_type="application/json").status_code in (401, 403)


def test_piece_jointe_absente_ou_illisible(create_user):
    client = APIClient()
    client.force_authenticate(create_user(username="v@essai.test", email="v@essai.test"))
    assert client.post(URL, {}, format="multipart").status_code == 400
    assert client.post(URL, {"page": SimpleUploadedFile("page.json", b"{pas du json")}, format="multipart").status_code == 400
