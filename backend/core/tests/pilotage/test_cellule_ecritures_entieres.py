"""Cellule de crise : une écriture refusée ne laisse rien à moitié enregistré, et une action ne se
rattache qu'à une décision de sa propre cellule (22/12/2026)."""
import pytest
from django.urls import reverse

from core.models import ActionCellule, DecisionCellule, ImplicationInstitution, PointSituation
from core.tests.pilotage.test_cellule_guides import _client, _journal, cellule  # noqa: F401


@pytest.mark.django_db
def test_un_point_dont_une_decision_est_illisible_n_est_pas_enregistre(cellule):  # noqa: F811
    client = _client(cellule["maire"])
    avant = len(_journal(cellule))
    r = client.post(reverse("cellule-point-list"), {"crise": str(cellule["crise"].id), "situation": "Décrue",
                                                    "decisions": ["pas-un-identifiant"]}, format="json")
    assert r.status_code == 400, r.data
    assert not PointSituation.objects.exists() and len(_journal(cellule)) == avant
    # Le même point, bien formé, prend le numéro 1 : rien n'avait été consommé.
    r = client.post(reverse("cellule-point-list"), {"crise": str(cellule["crise"].id), "situation": "Décrue"}, format="json")
    assert r.status_code == 201 and r.data["numero"] == 1


@pytest.mark.django_db
def test_une_action_ne_se_rattache_pas_a_la_decision_d_une_autre_cellule(cellule):  # noqa: F811
    ImplicationInstitution.objects.create(crise=cellule["crise"], institution=cellule["autre"].institution,
                                          type_implication="ACTEUR")
    chez_eux = _client(cellule["autre"]).post(reverse("cellule-decision-list"), {
        "crise": str(cellule["crise"].id), "texte": "DECISION-DES-VOISINS"}, format="json")
    assert chez_eux.status_code == 201, chez_eux.data
    client = _client(cellule["maire"])
    action = client.post(reverse("cellule-action-list"), {"crise": str(cellule["crise"].id), "intitule": "Sacs de sable"},
                         format="json").data
    r = client.patch(reverse("cellule-action-detail", args=[action["id"]]), {"decision": chez_eux.data["id"]}, format="json")
    assert r.status_code == 400 and "DECISION-DES-VOISINS" not in str(r.data)
    assert ActionCellule.objects.get(pk=action["id"]).decision_id is None


@pytest.mark.django_db
def test_retenir_avec_des_actions_mal_formees_ne_cree_pas_de_decision(cellule):  # noqa: F811
    client = _client(cellule["maire"])
    s = client.post(reverse("cellule-situation-list"), {"crise": str(cellule["crise"].id), "situation": "Rupture de digue",
                                                        "idee_manoeuvre": "Évacuer le quartier bas"}, format="json")
    assert s.status_code == 201, s.data
    r = client.post(reverse("cellule-situation-retenir", args=[s.data["id"]]), {"actions": ["Ouvrir le gymnase"]}, format="json")
    assert r.status_code == 400, r.data
    assert not DecisionCellule.objects.exists()
    r = client.post(reverse("cellule-situation-retenir", args=[s.data["id"]]),
                    {"actions": [{"intitule": "Ouvrir le gymnase"}]}, format="json")
    assert r.status_code in (200, 201), r.data
    assert DecisionCellule.objects.count() == 1 and ActionCellule.objects.count() == 1
