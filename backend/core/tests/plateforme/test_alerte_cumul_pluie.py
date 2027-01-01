"""L'alerte « Fort cumul de pluie » (01/01/2027) : pluie tombée en 24 h PLUS pluie attendue en 24 h."""
import datetime
import importlib

import numpy
import pytest
from django.apps import apps
from django.core.cache import cache

from core import alertes_naturelles as an
from core import cumuls_pluie as cp
from core.models import (
    AlerteNaturelle, Commune, CumulPluieCommune, CumulPluiePrevu, Institution, InstitutionType, PluieCommunesImage,
    RegleAlerte, ReleveSourceOuverte,
)

UTC = datetime.timezone.utc
DEBUT = datetime.datetime(2027, 1, 1, 14, tzinfo=UTC)                 # 15 h à Paris
MAINTENANT = DEBUT + datetime.timedelta(minutes=30)
SAUGNAC, MIOS = (44.37, -0.86), (44.60, -0.93)
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _cache_vide():
    cache.clear()


def attendre(h6, h12, h24, debut=DEBUT, ailleurs=None):
    """La même pluie attendue partout, sauf `ailleurs` : {(lat, lon): mm en 24 h}."""
    for heures, mm in ((6, h6), (12, h12), (24, h24)):
        grille = numpy.full((cp.HAUTEUR, cp.LARGEUR), float(mm))
        for (lat, lon), v in (ailleurs or {}).items():
            grille[round((cp.NORD - lat) / .025), round((lon - cp.OUEST) / .025)] = v
        CumulPluiePrevu.objects.update_or_create(heures=heures, defaults={
            "debut": debut, "fin": debut + datetime.timedelta(hours=heures), "calcul": debut, "grille": cp.coder(grille),
            "releve_le": debut})
    ReleveSourceOuverte.objects.update_or_create(source="CUMULS_PLUIE", defaults={"dernier_succes": MAINTENANT})


def tomber(code, mm_1h, mm_3h, mm_24h, heure=MAINTENANT):
    PluieCommunesImage.objects.get_or_create(heure=heure, defaults={"valeurs": {}})
    CumulPluieCommune.objects.update_or_create(commune_code=code, defaults={
        "mm_1h": mm_1h, "mm_3h": mm_3h, "mm_24h": mm_24h, "heure": heure})


@pytest.fixture
def mairie():
    type_, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    for code, nom, (lat, lon), dep in (("40295", "Saugnac-et-Muret", SAUGNAC, "40"), ("33284", "Mios", MIOS, "33")):
        Commune.objects.update_or_create(code=code, defaults={"nom": nom, "centre_latitude": lat, "centre_longitude": lon,
                                                              "departement_code": dep})
    institution = Institution.objects.create(nom="Mairie de l'épisode", type=type_, commune_code="40295", departement_code="40")
    RegleAlerte.objects.filter(institution=institution).delete()
    RegleAlerte.objects.create(institution=institution, phenomene="CUMUL_PLUIE", actif=True)
    return institution


def evaluer(maintenant=MAINTENANT):
    return an.evaluer(["CUMUL_PLUIE"], maintenant=maintenant)


def test_ni_le_tombe_ni_l_attendu_ne_suffisent_mais_leur_somme_oui(mairie):
    attendre(20, 40, 60)
    tomber("40295", 0, 0, 10)
    assert evaluer() == []                                            # 70 mm
    tomber("40295", 0, 0, 35)
    (alerte,) = evaluer()
    assert alerte.valeur == 95 and alerte.niveau == "ALERTE"
    assert alerte.titre == "Fort cumul de pluie à Saugnac-et-Muret (40) : 95 mm (35 tombés, 60 attendus)"
    assert alerte.declencheurs[0] == "Déjà tombé en 24 h, jusqu'à 15h00 : 35 mm (radar)."
    assert alerte.declencheurs[1] == "Attendu de 15h00 à demain 15h00 : 60 mm (Météo-France)."
    assert alerte.tempo["cause"].startswith("80 mm atteints d'ici demain 15h00")
    assert alerte.fin_le == DEBUT + datetime.timedelta(hours=24)
    regle = RegleAlerte.objects.get()
    assert an.pourquoi(regle, alerte).startswith("Prévu : 95 mm en 48 h, au-delà de votre seuil d'alerte (80 mm en 48 h)")
    assert "Ce qui a été relevé et prévu :" in an._corps_courriel(regle, alerte, "lien", False)


def test_l_heure_en_cours_n_est_pas_comptee_deux_fois():
    mm = {"1h": 12.0, "3h": 20.0, "24h": 40.0}
    assert cp.tombe_avant(mm, DEBUT, DEBUT) == 40                      # le radar s'arrête où la prévision commence
    assert cp.tombe_avant(mm, DEBUT, DEBUT + datetime.timedelta(minutes=30)) == 34
    assert cp.tombe_avant(mm, DEBUT, DEBUT + datetime.timedelta(hours=2)) == 24
    assert cp.tombe_avant(mm, DEBUT, DEBUT - datetime.timedelta(minutes=10)) == 40
    total = cp.additionner({"mm": mm, "heure": MAINTENANT}, {"mm": 20.4, "debut": DEBUT, "fin": DEBUT})
    assert (total["mm"], total["tombe_mm"], total["attendu_mm"]) == (54, 34, 20)
    assert cp.additionner(None, {"mm": 20, "debut": DEBUT, "fin": DEBUT}) is None


def test_dite_une_fois_puis_de_nouveau_si_elle_devient_exceptionnelle(mairie):
    attendre(20, 40, 60)
    tomber("40295", 0, 0, 35)
    assert len(evaluer()) == 1 and evaluer() == []
    attendre(60, 100, 130)
    (alerte,) = evaluer()
    assert alerte.niveau == "EXCEPTIONNEL" and alerte.valeur == 165
    assert "80 mm atteints d'ici 21h00" in alerte.tempo["cause"]
    assert evaluer() == []


def test_un_gros_cumul_passe_sans_pluie_a_venir_n_annonce_rien(mairie):
    attendre(1, 3, 6)
    tomber("40295", 5, 20, 120)
    assert evaluer() == []
    attendre(5, 10, 15)
    (alerte,) = evaluer()
    assert "80 mm déjà dépassés" in alerte.tempo["cause"]


def test_radar_muet_la_prevision_compte_seule_et_c_est_dit(mairie):
    attendre(30, 60, 90)
    tomber("40295", 5, 20, 50, heure=MAINTENANT - datetime.timedelta(hours=2))
    (alerte,) = evaluer()
    assert alerte.valeur == 90 and alerte.titre.endswith("90 mm (90 mm attendus)")
    assert "inconnu" in alerte.declencheurs[0]


def test_prevision_absente_ou_perimee_aucune_alerte(mairie):
    tomber("40295", 5, 20, 200)
    ReleveSourceOuverte.objects.create(source="CUMULS_PLUIE", dernier_succes=MAINTENANT)
    assert evaluer() == []
    attendre(60, 100, 130, debut=DEBUT - datetime.timedelta(hours=5))
    assert evaluer() == []


def test_un_departement_recoit_une_seule_alerte_qui_nomme_les_communes(mairie, monkeypatch):
    Commune.objects.filter(code="33284").update(departement_code="40")
    monkeypatch.setattr(an, "niveau_de_secteur", lambda institution: "departement")
    attendre(20, 40, 60, ailleurs={MIOS: 110})
    tomber("40295", 0, 0, 35)
    (alerte,) = evaluer()
    assert alerte.titre.startswith("Fort cumul de pluie à Mios (40) : 110 mm (0 tombés, 110 attendus)")
    assert "2 communes à 80 mm ou plus : Mios (40) 110 mm, Saugnac-et-Muret (40) 95 mm." in alerte.detail
    assert AlerteNaturelle.objects.count() == 1


def test_proposee_en_metropole_seulement():
    assert "CUMUL_PLUIE" in {p.code for p in an.catalogue_du_departement("40")}
    for dep in ("974", "971", "988"):
        assert "CUMUL_PLUIE" not in {p.code for p in an.catalogue_du_departement(dep)}


def test_la_migration_suit_le_choix_fait_pour_la_pluie_intense(mairie):
    migration = importlib.import_module("core.migrations.0465_alerte_cumul_pluie")
    RegleAlerte.objects.all().delete()
    RegleAlerte.objects.create(institution=mairie, phenomene="PLUIE", actif=True, email=False, destinataires="PRINCIPAUX")
    RegleAlerte.objects.create(institution=mairie, phenomene="PLUIE", actif=False, portee="DEPARTEMENT")
    outre_mer = Institution.objects.create(nom="Saint-Denis", type=mairie.type, commune_code="97411", departement_code="974")
    RegleAlerte.objects.filter(institution=outre_mer).delete()
    RegleAlerte.objects.create(institution=outre_mer, phenomene="PLUIE", actif=True)
    migration.ajouter(apps, None)
    migration.ajouter(apps, None)                                     # sans doublon
    creees = {r.portee: r for r in RegleAlerte.objects.filter(phenomene="CUMUL_PLUIE")}
    assert set(creees) == {"SECTEUR", "DEPARTEMENT"}
    assert creees["SECTEUR"].actif and not creees["SECTEUR"].email and creees["SECTEUR"].destinataires == "PRINCIPAUX"
    assert not creees["DEPARTEMENT"].actif
