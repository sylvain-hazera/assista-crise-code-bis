"""Alerte d'orage détaillée (18/12/2026) : ce qui l'a réellement déclenchée, nommé ; la carte de
l'orage gardée avec l'alerte ; le courriel avec le type, le pourquoi, la liste des faits et la
carte en pièce jointe ; la couche de la grande carte."""
import datetime
from unittest import mock

import pytest
from django.contrib.gis.geos import Point, Polygon
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from core import alerte_orage, alertes_naturelles, notifications_application
from core.models import (
    AlerteNaturelle, CelluleOrage, Commune, ContactInstitution, Institution, InstitutionType, RegleAlerte,
    ReleveSourceOuverte,
)

MIDI = timezone.make_aware(datetime.datetime(2026, 12, 18, 12, 0))
PNG = b"\x89PNG\r\n\x1a\nessai"


@pytest.fixture
def mairie(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    Commune.objects.update_or_create(code="33229", defaults={"nom": "Lanton", "centre_latitude": 44.70,
                                                              "centre_longitude": -1.04, "departement_code": "33"})
    return Institution.objects.create(nom="Mairie des orages", type=itype, commune_code="33229", email="mairie@test.fr")


@pytest.fixture
def agent(create_user, mairie):
    personne = create_user(username="agent-orages@test.fr", email="agent-orages@test.fr", type="AUT_LOCALE")
    personne.institution = mairie
    personne.save()
    ContactInstitution.objects.create(institution=mairie, utilisateur=personne, actif=True, contact_principal=True)
    notifications_application.enregistrer_appareil(personne, "installation-orages")
    return personne


@pytest.fixture(autouse=True)
def radar_a_jour(db):
    ReleveSourceOuverte.objects.update_or_create(pk="ORAGES_RADAR", defaults={"dernier_succes": MIDI})


def _cellule(**champs):
    contour = Polygon.from_bbox((-1.10, 44.65, -1.00, 44.75))
    valeurs = dict(
        identifiant="lanton1", heure_image=MIDI, centre=Point(-1.05, 44.70, srid=4326), contour=contour,
        couloir=Polygon.from_bbox((-1.10, 44.65, -0.60, 44.80)), ligne=0, colonne=0, max_mmh=43, moyenne_mmh=21,
        surface_km2=35, cap_deg=76, vitesse_kmh=57, releve_le=MIDI, tendance_mmh=6,
        trace=[["2026-12-18T10:50:00+00:00", 44.68, -1.20, 30], ["2026-12-18T10:55:00+00:00", 44.69, -1.12, 38]],
        communes_touchees=[{"code": "33229", "nom": "Lanton", "lat": 44.70, "lon": -1.04}],
        communes_estimees=[{"code": "33000", "nom": "Ailleurs", "lat": 44.75, "lon": -0.80, "dans_min": 20}])
    valeurs.update(champs)
    return CelluleOrage.objects.create(**valeurs)


class TestCeQuiDeclenche:
    def test_un_examen_doppler_sans_grele_n_est_pas_un_signe(self, db):
        # Le cas de Lanton (18/12/2026) : examiné, verdict « pas probable » -> ni grêle, ni exceptionnel.
        cellule = _cellule(doppler_grele={"radar": "Bordeaux", "probable": False, "z_max_dbz": 58.0,
                                          "sommet_45_m": 1600, "isotherme0_m": 1200},
                           doppler_polarimetrie={"grele": False, "debris": False, "portes_grele": 0, "radar": "Bordeaux"})
        assert alerte_orage.signes_violents(cellule) == []

    def test_chaque_signe_est_nomme_avec_sa_valeur_et_sa_source(self, db):
        cellule = _cellule(
            doppler_rotation={"vrot_ms": 21.4, "elevations": [0.4, 0.8], "lon": -1.05, "lat": 44.7, "radar": "Arcachon"},
            doppler_grele={"radar": "Bordeaux", "probable": True, "z_max_dbz": 62.0, "sommet_45_m": 3100, "isotherme0_m": 1500},
            grele_prevue=True, grele_diagnostic_kgm2=12.4)
        signes = alerte_orage.signes_violents(cellule)
        assert signes[0].startswith("Rotation vue par le radar Doppler d'Arcachon : 21 m/s sur 2 élévations")
        assert any("Grêle probable selon le radar de Bordeaux" in s and "1600 m au-dessus de l'isotherme 0 °C" in s
                   for s in signes)
        assert any("grosse grêle possible, diagnostic de 12.4 kg/m²" in s for s in signes)

    def test_le_detecteur_ne_dit_plus_grele_ou_rotation(self, mairie):
        _cellule(grele_prevue=True)
        (orage,) = alertes_naturelles._orages(alertes_naturelles.perimetre_de(mairie),
                                              RegleAlerte(institution=mairie, phenomene="ORAGES"), MIDI, {})
        assert "grêle ou rotation" not in orage.titre
        assert orage.titre == "Grêle prévue par Météo-France : orage sur Lanton (33), 43 mm/h"
        assert orage.au_moins == "EXCEPTIONNEL" and orage.cause.startswith("Grêle prévue par Météo-France (modèle AROME-PI)")
        assert orage.declencheurs[0].startswith("Pluie de 43 mm/h au plus fort")
        assert "Sous la pluie maintenant : Lanton (33)" in orage.declencheurs
        assert any(d.startswith("Se déplace vers l'est (76°) à 57 km/h") for d in orage.declencheurs)

    def test_sans_signe_l_orage_reste_une_alerte(self, mairie):
        _cellule(doppler_grele={"radar": "Bordeaux", "probable": False, "z_max_dbz": 40.0,
                                "sommet_45_m": None, "isotherme0_m": 1200})
        (orage,) = alertes_naturelles._orages(alertes_naturelles.perimetre_de(mairie),
                                              RegleAlerte(institution=mairie, phenomene="ORAGES"), MIDI, {})
        assert orage.au_moins is None and orage.titre == "Pluie intense : orage sur Lanton (33), 43 mm/h"


class TestLaCarteGardee:
    def test_l_alerte_garde_l_orage_tel_qu_il_etait(self, mairie, agent):
        RegleAlerte.objects.create(institution=mairie, phenomene="ORAGES", actif=True, email=False)
        _cellule()
        (alerte,) = alertes_naturelles.evaluer(("ORAGES",), maintenant=MIDI)
        CelluleOrage.objects.all().delete()          # l'image suivante ne la voit plus
        alerte.refresh_from_db()
        roles = {f["properties"]["role"] for f in alerte.carte["features"]}
        assert {"couloir", "contour", "trace", "centre", "sous_la_pluie", "atteinte"} <= roles
        assert alerte.carte["cellule"] == "lanton1"
        (lanton,) = [f for f in alerte.carte["features"] if f["properties"]["role"] == "sous_la_pluie"]
        assert lanton["properties"]["chez_nous"] is True
        assert alerte.declencheurs and alerte.declencheurs[0].startswith("Pluie de 43 mm/h")

    def test_la_carte_se_dessine_sans_fond(self, db):
        from core.carte_alerte import dessiner

        octets = dessiner(alerte_orage.instantane(_cellule()), titre="Essai", fond=False)
        assert octets.startswith(b"\x89PNG")
        assert dessiner({"type": "FeatureCollection", "features": []}) is None


class TestLeCourriel:
    def test_type_pourquoi_faits_et_carte_jointe(self, mairie, agent):
        RegleAlerte.objects.create(institution=mairie, phenomene="ORAGES", actif=True, email=True)
        _cellule(grele_prevue=True)
        with mock.patch("core.carte_alerte.dessiner", return_value=PNG):
            (alerte,) = alertes_naturelles.evaluer(("ORAGES",), maintenant=MIDI)
        (courriel,) = mail.outbox
        assert courriel.subject.startswith("ALERTE EXCEPTIONNELLE — Grêle prévue par Météo-France : orage sur Lanton (33), 43 mm/h")
        corps = courriel.body
        assert "Déclenchée par : Grêle prévue par Météo-France (modèle AROME-PI)" in corps
        assert "Type : Orages intenses (radar) — ALERTE EXCEPTIONNELLE" in corps
        assert "Relevé : 43 mm/h, au-dessus de votre seuil d'alerte (30 mm/h)" in corps
        assert "un signe de violence a été relevé" in corps
        assert "Ce qui a été relevé :\n- Pluie de 43 mm/h" in corps
        assert "- Grêle prévue par Météo-France (modèle AROME-PI)" in corps
        assert "pièce jointe" in corps
        ((nom, contenu, type_mime),) = courriel.attachments
        assert nom.startswith("carte-alerte-") and contenu == PNG and type_mime == "image/png"

    def test_sans_carte_le_courriel_part_quand_meme(self, mairie, agent):
        RegleAlerte.objects.create(institution=mairie, phenomene="ORAGES", actif=True, email=True)
        _cellule()
        with mock.patch("core.carte_alerte.dessiner", side_effect=RuntimeError("IGN en panne")):
            alertes_naturelles.evaluer(("ORAGES",), maintenant=MIDI)
        # (Le dessin en panne est journalisé : l'avis aux administrateurs part aussi.)
        (courriel,) = [m for m in mail.outbox if m.to == ["agent-orages@test.fr"]]
        assert courriel.attachments == [] and "pièce jointe" not in courriel.body
        assert "Relevé : 43 mm/h, au-delà de votre seuil d'alerte (30 mm/h) ; exceptionnel à partir de 60 mm/h." in courriel.body


class TestLAPI:
    def test_fiche_liste_et_couche_de_la_carte(self, mairie, agent):
        RegleAlerte.objects.create(institution=mairie, phenomene="ORAGES", actif=True, email=False)
        _cellule()
        (alerte,) = alertes_naturelles.evaluer(("ORAGES",), maintenant=MIDI)
        AlerteNaturelle.objects.filter(pk=alerte.pk).update(emise_le=timezone.now())
        client = APIClient()
        client.force_authenticate(user=agent)

        liste = client.get("/api/alertes-automatiques/").json()["alertes"]
        assert "carte" not in liste[0] and liste[0]["a_une_carte"] and liste[0]["declencheurs"]

        fiche = client.get(f"/api/alertes-automatiques/{alerte.id}/").json()
        assert fiche["carte"]["cellule"] == "lanton1"
        assert fiche["pourquoi"].startswith("Relevé : 43 mm/h")

        couche = client.get("/api/alertes-automatiques/carte/?heures=24").json()
        assert [a["id"] for a in couche["alertes"]] == [str(alerte.id)] and couche["alertes"][0]["carte"]

    def test_la_couche_ne_montre_pas_les_alertes_des_autres(self, mairie, agent, create_user):
        RegleAlerte.objects.create(institution=mairie, phenomene="ORAGES", actif=True, email=False)
        _cellule()
        (alerte,) = alertes_naturelles.evaluer(("ORAGES",), maintenant=MIDI)
        AlerteNaturelle.objects.filter(pk=alerte.pk).update(emise_le=timezone.now())
        autre = create_user(username="ailleurs@test.fr", email="ailleurs@test.fr", type="AUT_LOCALE")
        client = APIClient()
        client.force_authenticate(user=autre)
        assert client.get("/api/alertes-automatiques/carte/").json()["alertes"] == []


class TestLeTempo:
    def test_detecte_a_l_instant_ou_il_y_a_un_moment(self):
        observe = MIDI - datetime.timedelta(minutes=4)
        assert alertes_naturelles.texte_tempo(
            {"nature": "observe", "observe_le": observe.isoformat(), "ou": "sur Lanton en ce moment"}, MIDI
        ) == f"Détecté à l'instant (relevé de {timezone.localtime(observe):%Hh%M}), sur Lanton en ce moment"
        assert alertes_naturelles.texte_tempo(
            {"nature": "observe", "observe_le": (MIDI - datetime.timedelta(minutes=35)).isoformat()}, MIDI
        ).startswith("Détecté il y a 35 min")

    def test_prevu_dans_trois_heures(self):
        attendu = MIDI + datetime.timedelta(hours=3)
        texte = alertes_naturelles.texte_tempo(
            {"nature": "prevu", "attendu_le": attendu.isoformat(), "ou": "à Lanton"}, MIDI)
        assert texte == f"Prévu dans 3 h, vers {timezone.localtime(attendu):%Hh%M}, à Lanton (prévision)"
        demain = alertes_naturelles.texte_tempo({"nature": "prevu", "attendu_le": (MIDI + datetime.timedelta(hours=20)).isoformat(),
                                                 "jusqu_le": (MIDI + datetime.timedelta(hours=26)).isoformat()}, MIDI)
        assert demain.startswith("Prévu dans 20 h, vers demain") and "jusqu'à demain" in demain
        assert alertes_naturelles.texte_tempo({}, MIDI) == ""

    def test_l_orage_en_approche_dit_dans_combien_de_temps(self, mairie, agent):
        RegleAlerte.objects.create(institution=mairie, phenomene="ORAGES", actif=True, email=True)
        _cellule(communes_touchees=[],
                 communes_estimees=[{"code": "33229", "nom": "Lanton", "lat": 44.70, "lon": -1.04, "dans_min": 20}])
        with mock.patch("core.carte_alerte.dessiner", return_value=None):
            (alerte,) = alertes_naturelles.evaluer(("ORAGES",), maintenant=MIDI)
        assert alerte.titre == "Pluie intense : orage en approche de Lanton (33), dans ~20 min, 43 mm/h"
        assert alerte.cle == "orage-approche-lanton1" and alerte.tempo["nature"] == "estime"
        vers = timezone.localtime(MIDI + datetime.timedelta(minutes=20))
        attendu = (f"Quand : Détecté à l'instant (relevé de {timezone.localtime(MIDI):%Hh%M}) ; atteindrait Lanton (33) "
                   f"dans ~20 min, vers {vers:%Hh%M} (notre estimation, s'il garde sa trajectoire)")
        (courriel,) = mail.outbox
        assert attendu in courriel.body

    def test_l_orage_sur_la_commune_est_detecte_maintenant(self, mairie, agent):
        RegleAlerte.objects.create(institution=mairie, phenomene="ORAGES", actif=True, email=False)
        _cellule()
        (alerte,) = alertes_naturelles.evaluer(("ORAGES",), maintenant=MIDI + datetime.timedelta(minutes=3))
        assert alertes_naturelles.quand(alerte).endswith("sur Lanton (33) en ce moment")
        assert alertes_naturelles.quand(alerte).startswith("Détecté à l'instant")


def test_le_departement_suit_toujours_le_nom_de_la_commune():
    assert alertes_naturelles.nom_commune("Saint-Sauveur", "33471") == "Saint-Sauveur (33)"
    assert alertes_naturelles.nom_commune("Ajaccio", "2A004") == "Ajaccio (2A)"
    assert alertes_naturelles.nom_commune("Saint-Denis", "97411") == "Saint-Denis (974)"
