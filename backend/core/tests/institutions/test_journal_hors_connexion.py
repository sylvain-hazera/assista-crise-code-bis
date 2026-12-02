"""Main courante saisie hors connexion par l'APK pilotage (01/12/2026) : heure réelle de la saisie,
et un renvoi après coupure ne crée pas de doublon."""
from datetime import timedelta

import pytest
from django.contrib.gis.geos import Point
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import Crisis, ImplicationInstitution, Institution, InstitutionType, JournalCollectivite


@pytest.fixture
def poste(db, create_user):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "MAIRIE"})
    institution = Institution.objects.create(nom="Mairie hors ligne", type=itype)
    crise = Crisis.objects.create(name="Crise hors ligne", location=Point(-0.6, 44.8, srid=4326))
    ImplicationInstitution.objects.create(institution=institution, crise=crise, type_implication="IMPLIQUE", actif=True)
    user = create_user(email="cellule@exemple.fr", username="cellule@exemple.fr", type="AUT_LOCALE", institution=institution)
    client = APIClient()
    client.force_authenticate(user=user)
    return client, crise, institution


@pytest.mark.django_db
def test_heure_reelle_gardee_et_heure_de_reception_distincte(poste):
    client, crise, _ = poste
    saisie = timezone.now() - timedelta(hours=2)
    r = client.post(reverse("journal-collectivite-list"),
                    {"contenu": "Équipe Alpha jointe par radio.", "crise": str(crise.id), "origine": "radio",
                     "date_evenement": saisie.isoformat(), "cle_client": "apk-0001"}, format="json")
    assert r.status_code == 201
    entree = JournalCollectivite.objects.get(id=r.data["id"])
    assert abs((entree.date_evenement - saisie).total_seconds()) < 1
    assert entree.date_creation > entree.date_evenement
    assert "cle_client" not in r.data                      # écrite par l'appareil, jamais relue


@pytest.mark.django_db
def test_un_renvoi_rend_la_meme_entree(poste):
    client, crise, _ = poste
    corps = {"contenu": "Route coupée D10.", "crise": str(crise.id), "cle_client": "apk-0002"}
    premier = client.post(reverse("journal-collectivite-list"), corps, format="json")
    second = client.post(reverse("journal-collectivite-list"), corps, format="json")
    assert premier.status_code == 201 and second.status_code == 200
    assert premier.data["id"] == second.data["id"]
    assert JournalCollectivite.objects.filter(cle_client="apk-0002").count() == 1


@pytest.mark.django_db
def test_heure_dans_le_futur_refusee(poste):
    client, crise, _ = poste
    r = client.post(reverse("journal-collectivite-list"),
                    {"contenu": "x", "crise": str(crise.id), "date_evenement": (timezone.now() + timedelta(hours=1)).isoformat()},
                    format="json")
    assert r.status_code == 400


@pytest.mark.django_db
def test_un_citoyen_ne_peut_pas_ecrire(create_user, poste):
    _, crise, _ = poste
    citoyen = create_user(email="citoyen@exemple.fr", username="citoyen@exemple.fr", type="CITOYEN")
    c = APIClient(); c.force_authenticate(user=citoyen)
    r = c.post(reverse("journal-collectivite-list"), {"contenu": "x", "crise": str(crise.id), "cle_client": "k"}, format="json")
    assert r.status_code == 403
