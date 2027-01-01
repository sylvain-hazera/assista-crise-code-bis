"""Une position illisible est refusée comme une erreur de saisie, pas par une erreur 500.

18/11/2026 : un objet GeoJSON envoyé à la place du texte attendu faisait planter le dépôt d'une
information (`Cannot set Information SpatialProxy (POINT) with value of type: dict`)."""
import pytest
from rest_framework import serializers

from core.models import Request
from core.serializers import (
    ChampGeometrie, CrisisSerializer, DeclarationSecuriteSerializer, HabitationSerializer, InformationSerializer,
    OfferSerializer, PointOperationnelSerializer, RequestSerializer, ZoneSerializer,
)

valider = ChampGeometrie(model_field=Request._meta.get_field("location"), allow_null=True).run_validation


@pytest.mark.parametrize("classe, champ", [
    (RequestSerializer, "location"), (OfferSerializer, "location"), (InformationSerializer, "location"),
    (CrisisSerializer, "location"), (CrisisSerializer, "zone"), (DeclarationSecuriteSerializer, "location"),
    (HabitationSerializer, "location"), (PointOperationnelSerializer, "location"), (ZoneSerializer, "zone_precise"),
])
def test_toute_geometrie_saisie_est_lue_avant_la_base(classe, champ):
    """31/12/2026 : `crises/` répondait encore 500."""
    assert isinstance(classe().fields[champ], ChampGeometrie)


@pytest.mark.django_db
@pytest.mark.parametrize("champs", [{"location": "n'importe quoi"}, {"location": ""}, {"location": "LINESTRING(0 0, 1 1)"},
                                    {"zone": "POLYGON(("}, {"zone": "POINT(1 2)"}])
def test_une_crise_mal_placee_est_refusee_sans_panne(champs, create_user):
    from rest_framework.test import APIClient
    client = APIClient()
    client.force_authenticate(user=create_user(username="mairie-pos@essai.test", email="mairie-pos@essai.test", type="AUT_LOCALE"))
    r = client.post("/api/crises/", {"name": "Crue", "type": "INONDATION", "location": "POINT(-0.6 44.8)", **champs},
                    format="json", HTTP_X_ENVIRONMENT="PROD")
    assert r.status_code == 400 and next(iter(champs)) in r.data


@pytest.mark.parametrize("valeur", [
    "POINT(4.6172 45.5291)",
    "SRID=4326;POINT(4.6172 45.5291)",
    '{"type": "Point", "coordinates": [4.6172, 45.5291]}',
    {"type": "Point", "coordinates": [4.6172, 45.5291]},
])
def test_ce_qui_se_lit_comme_un_point_est_accepte(valeur):
    point = valider(valeur)
    assert (round(point.x, 4), round(point.y, 4), point.srid) == (4.6172, 45.5291, 4326)


@pytest.mark.parametrize("valeur", [
    {"latitude": 45.5, "longitude": 4.6}, "n'importe quoi", 12, ["4.6", "45.5"],
    "LINESTRING(0 0, 1 1)", "POINT(445.0 45.5)",
])
def test_le_reste_est_une_erreur_de_saisie(valeur):
    with pytest.raises(serializers.ValidationError):
        valider(valeur)


def test_une_position_absente_reste_absente():
    assert valider(None) is None and valider("") is None
