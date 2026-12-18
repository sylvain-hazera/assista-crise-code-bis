"""Une passerelle MeshCore tenue par un satellite (18/12/2026, SH3 et le satellite de BURDIGALA) :
le central ne s'y connecte pas tant que le satellite donne signe de vie, et la reprend s'il se tait
plus de cinq minutes (meshcore-bridge/superviseur.py lit `satellite_actif`)."""
import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import CompagnonMeshCore, Institution, InstitutionType, Satellite


@pytest.fixture
def sh3(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    institution = Institution.objects.create(nom="Mairie du satellite", type=itype, commune_code="33063")
    satellite = Satellite.objects.create(institution=institution, nom="burdigala", profil="FULL",
                                         statut_enrolement="APPROUVE", dernier_contact=timezone.now())
    return CompagnonMeshCore.objects.create(nom="FR40SAUG-SH3", connexion_type="TCP", tcp_host="10.255.255.48",
                                            satellite=satellite)


def test_vivant_puis_muet(sh3):
    assert CompagnonMeshCore.tenue_par_un_satellite_vivant(sh3)
    plus_tard = timezone.now() + datetime.timedelta(minutes=6)
    assert not CompagnonMeshCore.tenue_par_un_satellite_vivant(sh3, plus_tard)
    sh3.satellite.statut_enrolement = "REVOQUE"
    assert not CompagnonMeshCore.tenue_par_un_satellite_vivant(sh3)


def test_le_superviseur_lit_satellite_actif(create_user, sh3):
    admin = create_user(username="ponts@test.fr", email="ponts@test.fr", type="ADMIN")
    client = APIClient()
    client.force_authenticate(admin)
    fiches = client.get("/api/compagnons-meshcore/").json()
    fiches = fiches.get("results", fiches) if isinstance(fiches, dict) else fiches
    (fiche,) = [f for f in fiches if f["id"] == str(sh3.id)]
    assert fiche["satellite"] == str(sh3.satellite_id) and fiche["satellite_actif"] is True
    assert fiche["satellite_nom"] == "burdigala"
