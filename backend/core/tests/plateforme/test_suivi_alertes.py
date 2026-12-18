"""Suivi des alertes (18/12/2026) : l'orage avance et la carte de l'alerte le suit (contour
nouveau, ancien en traîne) ; le feu bouge ; l'alerte passe « terminée » à la fin de l'événement,
puis « ancienne » (grisée) deux heures après."""
import datetime

import pytest
from django.contrib.gis.geos import Point, Polygon
from django.utils import timezone
from rest_framework.test import APIClient

from core import alertes_naturelles, suivi_alertes
from core.models import (
    AlerteNaturelle, CelluleOrage, Commune, ContactInstitution, FeuSuivi, Institution, InstitutionType, RegleAlerte,
    ReleveSourceOuverte,
)

MIDI = timezone.make_aware(datetime.datetime(2026, 12, 18, 12, 0))
M = datetime.timedelta(minutes=1)


@pytest.fixture
def mairie(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    Commune.objects.update_or_create(code="33229", defaults={"nom": "Lanton", "centre_latitude": 44.70,
                                                              "centre_longitude": -1.04, "departement_code": "33"})
    for source in ("ORAGES_RADAR", "FEUX_MTG"):
        ReleveSourceOuverte.objects.update_or_create(pk=source, defaults={"dernier_succes": MIDI})
    return Institution.objects.create(nom="Mairie suivie", type=itype, commune_code="33229")


def _cellule(heure, ouest, **champs):
    valeurs = dict(identifiant="suivie1", heure_image=heure, centre=Point(ouest + 0.05, 44.70, srid=4326),
                   contour=Polygon.from_bbox((ouest, 44.65, ouest + 0.10, 44.75)),
                   couloir=Polygon.from_bbox((ouest, 44.65, ouest + 0.5, 44.80)), ligne=0, colonne=0, max_mmh=45,
                   moyenne_mmh=20, surface_km2=30, cap_deg=90, vitesse_kmh=50, releve_le=heure,
                   trace=[[heure.isoformat(), 44.70, ouest + 0.05, 45]],
                   communes_touchees=[{"code": "33229", "nom": "Lanton", "lat": 44.70, "lon": -1.04}])
    valeurs.update(champs)
    return CelluleOrage.objects.create(**valeurs)


def _alerte_orage(mairie):
    RegleAlerte.objects.create(institution=mairie, phenomene="ORAGES", actif=True, email=False)
    _cellule(MIDI, -1.10)
    (alerte,) = alertes_naturelles.evaluer(["ORAGES"], maintenant=MIDI)
    return alerte


class TestOrage:
    def test_la_carte_suit_la_cellule(self, mairie):
        alerte = _alerte_orage(mairie)
        assert alerte.fin_le == MIDI
        # Nouvelle image radar : la cellule a avancé vers l'est (seule la dernière image est gardée).
        CelluleOrage.objects.all().delete()
        _cellule(MIDI + 10 * M, -1.00, communes_touchees=[])
        assert suivi_alertes.suivre(MIDI + 12 * M) == 1
        alerte.refresh_from_db()
        assert alerte.fin_le == MIDI + 10 * M and alerte.suivi_le == MIDI + 12 * M
        roles = [f["properties"]["role"] for f in alerte.carte["features"]]
        assert roles.count("contour") == 1 and roles.count("passe") == 1
        contour = next(f for f in alerte.carte["features"] if f["properties"]["role"] == "contour")
        assert min(x for x, _ in contour["geometry"]["coordinates"][0]) == pytest.approx(-1.00)
        assert alerte.lieu.x == pytest.approx(-0.95)
        # Même image : rien à refaire.
        assert suivi_alertes.suivre(MIDI + 14 * M) == 0

    def test_la_traine_garde_les_douze_derniers_contours(self, mairie):
        alerte = _alerte_orage(mairie)
        for i in range(1, 16):
            CelluleOrage.objects.all().delete()
            _cellule(MIDI + 5 * i * M, -1.10 + 0.01 * i)
            suivi_alertes.suivre(MIDI + 5 * i * M)
        alerte.refresh_from_db()
        assert [f["properties"]["role"] for f in alerte.carte["features"]].count("passe") == suivi_alertes.PASSES_MAX

    def test_orage_passe_l_alerte_vieillit(self, mairie):
        alerte = _alerte_orage(mairie)
        CelluleOrage.objects.all().delete()
        assert suivi_alertes.suivre(MIDI + 10 * M) == 0
        alerte.refresh_from_db()
        assert alertes_naturelles.etat(alerte, MIDI + 10 * M)[0] == "en_cours"
        assert alertes_naturelles.etat(alerte, MIDI + 70 * M)[:3:2] == ("terminee", 70)
        assert alertes_naturelles.texte_etat(alerte, MIDI + 70 * M).startswith("Terminée depuis 1 h 10")
        assert alertes_naturelles.etat(alerte, MIDI + 121 * M)[0] == "ancienne"


def test_le_feu_bouge(mairie):
    RegleAlerte.objects.create(institution=mairie, phenomene="FEU_SUIVI", actif=True, email=False)
    feu = FeuSuivi.objects.create(identifiant="f1", premier_vu=MIDI, dernier_vu=MIDI, centre=Point(-1.04, 44.70),
                                  puissance_mw=40, puissance_max_mw=40, instant_max=MIDI, confirme=True,
                                  calcule_le=MIDI)
    (alerte,) = alertes_naturelles.evaluer(["FEU_SUIVI"], maintenant=MIDI)
    feu.centre, feu.dernier_vu, feu.puissance_mw = Point(-1.02, 44.71), MIDI + 10 * M, 80
    feu.save()
    assert suivi_alertes.suivre(MIDI + 11 * M) == 1
    alerte.refresh_from_db()
    assert alerte.fin_le == MIDI + 10 * M
    trace = next(f for f in alerte.carte["features"] if f["properties"]["role"] == "trace")
    assert trace["geometry"]["coordinates"] == [[-1.04, 44.70], [-1.02, 44.71]]
    assert suivi_alertes.suivre(MIDI + 13 * M) == 0


def test_la_prevision_se_termine_a_sa_fin(mairie):
    evenement = alertes_naturelles.Evenement(cle="x", valeur=1, titre="t", nature="prevu",
                                             attendu_le=MIDI + 60 * M, jusqu_le=MIDI + 180 * M)
    assert alertes_naturelles.fin_de(evenement, MIDI) == MIDI + 180 * M


def test_l_api_donne_l_etat(create_user, mairie):
    alerte = _alerte_orage(mairie)
    alerte.fin_le = timezone.now() - datetime.timedelta(hours=3)
    alerte.emise_le = timezone.now() - datetime.timedelta(hours=4)
    alerte.save()
    personne = create_user(username="suivi@test.fr", email="suivi@test.fr", type="AUT_LOCALE")
    personne.institution = mairie
    personne.save()
    ContactInstitution.objects.create(institution=mairie, utilisateur=personne, actif=True, contact_principal=True)
    client = APIClient()
    client.force_authenticate(personne)
    (donnee,) = client.get("/api/alertes-automatiques/carte/").json()["alertes"]
    assert donnee["etat"] == "ancienne" and donnee["etat_texte"].startswith("Terminée depuis 3 h")


def test_douze_heures_affichees_le_reste_dans_l_historique(create_user, mairie):
    """18/12/2026 : au-delà de 12 h, une alerte quitte la carte et la liste, et se lit dans l'historique."""
    from core.views_alertes_naturelles import HISTORIQUE_PAR_PAGE

    maintenant = timezone.now()
    for i in range(HISTORIQUE_PAR_PAGE + 5):
        AlerteNaturelle.objects.create(institution=mairie, phenomene="SEISME", cle=f"vieille-{i}", niveau="ALERTE",
                                       titre=f"Ancienne {i}", emise_le=maintenant - datetime.timedelta(hours=13 + i))
    AlerteNaturelle.objects.create(institution=mairie, phenomene="SEISME", cle="recente", niveau="ALERTE",
                                   titre="Récente", emise_le=maintenant - datetime.timedelta(hours=1),
                                   lieu=Point(-1.04, 44.70))
    personne = create_user(username="histo@test.fr", email="histo@test.fr", type="AUT_LOCALE")
    personne.institution = mairie
    personne.save()
    ContactInstitution.objects.create(institution=mairie, utilisateur=personne, actif=True, contact_principal=True)
    client = APIClient()
    client.force_authenticate(personne)

    matrice = client.get("/api/alertes-automatiques/").json()
    assert [a["titre"] for a in matrice["alertes"]] == ["Récente"]
    assert matrice["alertes_anciennes"] == HISTORIQUE_PAR_PAGE + 5
    assert [a["titre"] for a in client.get("/api/alertes-automatiques/carte/").json()["alertes"]] == ["Récente"]

    page = client.get("/api/alertes-automatiques/historique/").json()
    assert len(page["alertes"]) == HISTORIQUE_PAR_PAGE and page["alertes"][0]["titre"] == "Ancienne 0"
    suite = client.get("/api/alertes-automatiques/historique/", {"avant": page["suivant"]}).json()
    assert [a["titre"] for a in suite["alertes"]][-1] == f"Ancienne {HISTORIQUE_PAR_PAGE + 4}"
    assert len(suite["alertes"]) == 5 and suite["suivant"] is None
    # Une alerte de l'historique s'ouvre en entier (fiche, carte).
    ancienne = page["alertes"][3]["id"]
    assert client.get(f"/api/alertes-automatiques/{ancienne}/").status_code == 200
