"""Un texte saisi par un tiers ne devient pas une formule dans un export ouvert au tableur
(22/12/2026)."""
import csv
import io
from types import SimpleNamespace

import pytest
from django.contrib.gis.geos import Point
from django.urls import reverse
from django.utils import timezone

from core import formulaires_terrain, points_eau
from core.cellules_csv import sans_formule
from core.models import ContactInstitution, PointEauIncendie
from core.tests.institutions.test_organisation_revue_droits import _client, porge  # noqa: F401


@pytest.mark.parametrize("valeur, attendu", [
    ("=CMD|'/c calc'!A1", "'=CMD|'/c calc'!A1"), ("+33 6 00 00 00 00", "'+33 6 00 00 00 00"),
    ("-2+3", "'-2+3"), ("@SOMME(A1)", "'@SOMME(A1)"), ("\t=1+1", "'\t=1+1"),
    # Ce qui n'est pas une formule ne change pas : texte, nombres (négatifs compris), vide.
    ("Mairie", "Mairie"), ("-12", "-12"), ("-3,5", "-3,5"), ("+4.25", "+4.25"), ("", ""), (None, ""), (7, 7), (-2.5, -2.5),
])
def test_sans_formule(valeur, attendu):
    assert sans_formule(valeur) == attendu


def _lignes(texte):
    return list(csv.reader(io.StringIO(texte.lstrip("\ufeff")), delimiter=";"))


@pytest.mark.django_db
def test_l_export_de_la_revue_des_droits_neutralise_les_formules(porge):
    fiche = ContactInstitution.objects.get(pk=porge["fiche"].pk)
    fiche.fonction = "=HYPERLINK(\"http://exemple.invalid\";\"Réserviste\")"
    fiche.save()

    reponse = _client(porge["maire"]).get(reverse("revue-droits-export"))

    assert reponse.status_code == 200
    cellules = [c for ligne in _lignes(reponse.content.decode("utf-8-sig")) for c in ligne]
    assert any(c.startswith("'=HYPERLINK") for c in cellules)
    assert not any(c.startswith("=") for c in cellules)


@pytest.mark.django_db
def test_l_export_d_un_questionnaire_neutralise_les_reponses():
    formulaire = SimpleNamespace(institution=None, questions=[{"cle": "q1", "libelle": "Observation", "type": "TEXTE"}])
    tableau = [{"saisie_le": timezone.now(), "auteur": "=1+1", "institution": "Mairie", "latitude": -21.1, "longitude": 55.5,
                "donnees": {"q1": "@SOMME(A1:A9)"}, "photos": {}}]

    entete, ligne = _lignes(formulaires_terrain.en_csv(formulaire, tableau))

    assert ligne[1] == "'=1+1" and ligne[5] == "'@SOMME(A1:A9)"
    assert ligne[3] == "-21.1"            # une latitude négative reste un nombre


@pytest.mark.django_db
def test_l_export_des_points_d_eau_neutralise_la_source():
    PointEauIncendie.objects.create(source="TERRAIN", ref_source="T-1", departement_code="42", insee="42218", type_pei="PA",
                                    source_eau="=cmd|' /c calc'!A1", location=Point(4.387, 45.44, srid=4326),
                                    releve_le=timezone.now(), environment="PROD")

    lignes = _lignes(points_eau.export_csv("42218", "PROD"))

    assert "'=cmd|' /c calc'!A1" in lignes[1] and not any(c.startswith("=") for c in lignes[1])
