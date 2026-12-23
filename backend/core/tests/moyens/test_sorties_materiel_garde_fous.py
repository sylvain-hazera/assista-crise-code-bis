"""Sorties de matériel radio : un appareil perdu ne retient pas la manifestation, un bon de retour
envoyé deux fois ne compte qu'une fois (22/12/2026)."""
import pytest
from django.utils import timezone

from core import sorties_materiel as sm
from core.models import LigneSortieMateriel, Manifestation, RetourMateriel
from core.tests.moyens.test_parc_radio import _client, asso  # noqa: F401


def _materiel(client, asso, designation):
    reponse = client.post("/api/parc-radio/radios/", {"institution": str(asso["asso"].id), "designation": designation,
                                                      "radio_genre": "PORTABLE"}, format="json")
    assert reponse.status_code == 201, reponse.content
    return reponse.json()


@pytest.fixture
def sortie(asso):
    client = _client(asso["pres"])
    a, b = _materiel(client, asso, "Portable 1"), _materiel(client, asso, "Portable 2")
    m = Manifestation.objects.create(institution=asso["asso"], titre="Course", debut=timezone.now(),
                                     fin=timezone.now() + timezone.timedelta(hours=4), statut="PUBLIEE")
    reponse = client.post("/api/parc-radio/sorties/", {
        "institution": str(asso["asso"].id), "appareils": [a["id"], b["id"]], "equipe": str(asso["equipe"].id),
        "manifestation": str(m.id)}, format="json")
    assert reponse.status_code == 201, reponse.content
    lignes = {l["appareil"]: l["id"] for l in reponse.json()["lignes"]}
    return {"client": client, "manifestation": m, "sortie": reponse.json(), "ligne_a": lignes[a["id"]], "ligne_b": lignes[b["id"]]}


@pytest.mark.django_db
class TestMaterielManquant:

    def test_un_appareil_declare_manquant_ne_retient_plus_la_manifestation(self, asso, sortie):
        client, m = sortie["client"], sortie["manifestation"]
        terminer = lambda: client.post(f"/api/manifestations/{m.id}/geste/", {"geste": "terminer"}, format="json")  # noqa: E731
        assert terminer().status_code == 400            # rien n'est rentré

        retour = client.post("/api/parc-radio/retours/", {
            "institution": str(asso["asso"].id), "sortie": sortie["sortie"]["id"],
            "etats": {sortie["ligne_b"]: "MANQUANT"}}, format="json")

        assert retour.status_code == 201, retour.content
        assert retour.json()["bilan"] == "PROBLEME"
        # L'appareil perdu reste « dehors » au tableau, mais la manifestation se termine.
        assert LigneSortieMateriel.objects.get(pk=sortie["ligne_b"]).rendu_le is None
        assert terminer().status_code == 200

    def test_un_appareil_simplement_dehors_la_retient_toujours(self, asso, sortie):
        client, m = sortie["client"], sortie["manifestation"]
        client.post("/api/parc-radio/retours/", {"institution": str(asso["asso"].id), "lignes": [sortie["ligne_b"]],
                                                 "etats": {sortie["ligne_b"]: "MANQUANT"}}, format="json")

        fin = client.post(f"/api/manifestations/{m.id}/geste/", {"geste": "terminer"}, format="json")

        assert fin.status_code == 400 and "Portable 1" in fin.json()["detail"]


@pytest.mark.django_db
class TestRetourUneSeuleFois:

    def test_le_meme_bon_envoye_deux_fois(self, asso, sortie):
        # Deux envois partis du même écran : chacun a lu les lignes encore ouvertes.
        premier = list(sm.lignes_ouvertes().select_related("sortie", "appareil"))
        second = list(sm.lignes_ouvertes().select_related("sortie", "appareil"))
        sm.rentrer(asso["asso"], "PROD", premier, asso["pres"])

        with pytest.raises(sm.ErreurSortie):
            sm.rentrer(asso["asso"], "PROD", second, asso["pres"])

        assert RetourMateriel.objects.count() == 1

    def test_declarer_manquant_deux_fois_ne_fait_pas_deux_bons(self, asso, sortie):
        client = sortie["client"]
        corps = {"institution": str(asso["asso"].id), "lignes": [sortie["ligne_b"]], "etats": {sortie["ligne_b"]: "MANQUANT"}}

        assert client.post("/api/parc-radio/retours/", corps, format="json").status_code == 201
        assert client.post("/api/parc-radio/retours/", corps, format="json").status_code == 400
        assert RetourMateriel.objects.count() == 1

    def test_un_appareil_manquant_retrouve_se_rentre(self, asso, sortie):
        client = sortie["client"]
        corps = {"institution": str(asso["asso"].id), "lignes": [sortie["ligne_b"]], "etats": {sortie["ligne_b"]: "MANQUANT"}}
        client.post("/api/parc-radio/retours/", corps, format="json")

        retrouve = client.post("/api/parc-radio/retours/", {**corps, "etats": {}}, format="json")

        assert retrouve.status_code == 201, retrouve.content
        assert LigneSortieMateriel.objects.get(pk=sortie["ligne_b"]).rendu_le is not None
