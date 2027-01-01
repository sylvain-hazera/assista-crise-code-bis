"""Niveau des nappes, radioactivité confirmée par trois mesures, double appui (01/01/2027)."""
import datetime
from types import SimpleNamespace
from unittest import mock

import pytest
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response

from core import alertes_naturelles, nappes, radioactivite
from core.models import MesureRadioactivite, OuvrageNappe
from core.une_seule_fois import une_seule_fois

UTC = datetime.timezone.utc
T = datetime.datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
H = datetime.timedelta(hours=1)


def _mesure(code, instant, profondeur, ngf=10.0, lon=-0.57, lat=44.84):
    return {"code_bss": code, "date_mesure": instant.strftime("%Y-%m-%dT%H:%M:%SZ"), "profondeur_nappe": profondeur,
            "niveau_eau_ngf": ngf, "longitude": lon, "latitude": lat}


class TestNappes:

    def test_une_profondeur_qui_diminue_est_une_montee(self):
        historique = nappes.fusionner([], {T - 24 * H: (3.5, 1), T: (3.1, 1)}, T)
        assert nappes.montee_cm(historique, datetime.timedelta(days=1)) == 40.0
        assert nappes.montee_cm(historique, datetime.timedelta(days=7)) is None

    def test_la_derniere_mesure_est_toujours_gardee(self):
        historique = nappes.fusionner([], {T - n * H: (float(n), 1) for n in range(30)}, T)
        assert historique[-1] == [T.isoformat(), 0.0] and len(historique) <= 6

    def test_une_ligne_sans_profondeur_est_ignoree(self):
        assert nappes.analyser([{**_mesure("A", T, 1.0), "profondeur_nappe": None}]) == {}

    @pytest.mark.django_db
    def test_le_releve_ne_decrit_que_les_ouvrages_inconnus(self, monkeypatch):
        monkeypatch.setattr(nappes, "MINIMUM_PLAUSIBLE", 1)
        monkeypatch.setattr(nappes, "ZONES", ((0, 0, 1, 1),))
        monkeypatch.setattr(nappes, "_mesures", lambda *a: [_mesure("A", T - 24 * H, 2.0), _mesure("A", T, 1.5)])
        demandes = []

        def pages(adresse, params):
            demandes.append(params["code_bss"])
            return [{"code_bss": "A", "nom_commune": "Lacanau", "code_departement": "33", "libelle_pe": None,
                     "profondeur_investigation": 12.0}]
        monkeypatch.setattr(nappes, "_pages", pages)

        assert nappes.relever(T) == 1
        assert nappes.relever(T) == 1
        ouvrage = OuvrageNappe.objects.get()
        assert (ouvrage.commune, ouvrage.profondeur_m, ouvrage.montee_24h_cm, ouvrage.niveau_ngf_m) == ("Lacanau", 1.5, 50.0, 10.0)
        assert demandes == ["A"]

    def test_une_zone_trop_chargee_est_coupee_en_deux(self, monkeypatch):
        """Constaté le 01/01/2027 : Hub'Eau refuse (400) d'aller au-delà de 20 000 lignes."""
        lues = []

        def repondre(adresse, params, timeout):
            ouest, _sud, est, _nord = map(float, params["bbox"].split(","))
            if params["size"] == 1:
                return mock.Mock(json=lambda: {"count": 30000 if est - ouest > 1 else 100})
            lues.append((ouest, est))
            return mock.Mock(json=lambda: {"data": [1]})
        monkeypatch.setattr(nappes.requests, "get", repondre)
        assert nappes._mesures((0.0, 0.0, 2.0, 1.0), "2027-01-01") == [1, 1]
        assert lues == [(0.0, 1.0), (1.0, 2.0)]

    @pytest.mark.django_db
    def test_un_releve_presque_vide_ne_remplace_pas_la_copie(self, monkeypatch):
        monkeypatch.setattr(nappes, "_mesures", lambda *a: [_mesure("A", T, 1.0)])
        with pytest.raises(ValueError):
            nappes.relever(T)

    @pytest.mark.django_db
    def test_la_lecture_met_les_nappes_profondes_a_la_fin_et_tait_les_mesures_anciennes(self, api_client):
        def ouvrage(code, profondeur, fond, age=H):
            OuvrageNappe.objects.create(code=code, commune=code, location=Point(-0.57, 44.84, srid=4326),
                                        profondeur_m=profondeur, profondeur_ouvrage_m=fond, mesure_le=timezone.now() - age)
        ouvrage("captive", -2.0, 200)
        ouvrage("basse", 6.0, 10)
        ouvrage("haute", 0.4, 10)
        ouvrage("ancienne", 0.1, 10, age=96 * H)

        r = api_client.get(reverse("nappes"), {"lat": 44.84, "lon": -0.57, "rayon_km": 20}).json()

        assert [o["code"] for o in r["resultats"]] == ["haute", "basse", "captive"]
        assert r["resultats"][2]["nappe_profonde"] is True


class TestRadioactiviteConfirmee:

    def _suite(self, *debits, pas=datetime.timedelta(minutes=10)):
        return [[(T + i * pas).isoformat(), d] for i, d in enumerate(debits)]

    def test_le_debit_confirme_est_celui_que_les_trois_mesures_atteignent(self):
        assert radioactivite.debit_confirme(self._suite(900, 100, 250, 300, 260)) == 250
        assert radioactivite.debit_confirme(self._suite(900, 900)) is None
        assert radioactivite.debit_confirme(self._suite(900, 900, 900, pas=2 * H)) is None

    def test_les_paquets_se_completent_sans_doublon(self):
        suite = self._suite(1, 2, 3)
        assert radioactivite.fusionner(suite[:2], suite[1:]) == suite

    @pytest.mark.django_db
    @pytest.mark.parametrize("debits,rapports", [((100, 100, 900), [1.0]), ((300, 320, 900), [3.0]), ((900,), [])])
    def test_une_mesure_isolee_ne_fait_jamais_l_alerte(self, debits, rapports):
        MesureRadioactivite.objects.create(
            station=1, nom="ESSAI", location=Point(-0.57, 44.84, srid=4326), debit_nsv_h=debits[-1], bruit_de_fond_nsv_h=100,
            recentes=self._suite(*debits), mesure_le=T, releve_le=T)
        perimetre = SimpleNamespace(
            polygone=lambda rayon: Point(-0.57, 44.84, srid=4326).buffer(1), distance_km=lambda lat, lon: 0,
            plus_proche=lambda lat, lon: ("33063", "Bordeaux", 44.84, -0.57))
        with mock.patch.object(alertes_naturelles, "_lieu", return_value="à Bordeaux"):
            trouves = alertes_naturelles._radioactivite(perimetre, SimpleNamespace(reglage=lambda n: 50), T, {})
        assert [e.valeur for e in trouves] == rapports


class TestUneSeuleFois:

    def _vue(self, statut=200):
        appels = []

        class Vue:
            @une_seule_fois(30)
            def agir(self, request):
                appels.append(1)
                return Response({}, status=statut)
        return Vue(), appels

    def _demande(self, compte="a", **donnees):
        return SimpleNamespace(user=SimpleNamespace(pk=compte), method="POST", data=donnees, headers={},
                               get_full_path=lambda: "/api/essai/")

    def setup_method(self):
        cache.clear()

    def test_le_second_appui_est_refuse_pas_une_autre_demande(self):
        vue, appels = self._vue()
        assert vue.agir(self._demande(x=1)).status_code == 200
        assert vue.agir(self._demande(x=1)).status_code == 409
        assert vue.agir(self._demande(x=2)).status_code == 200
        assert vue.agir(self._demande("b", x=1)).status_code == 200
        assert len(appels) == 3

    def test_une_demande_refusee_peut_etre_refaite(self):
        vue, appels = self._vue(400)
        vue.agir(self._demande())
        assert vue.agir(self._demande()).status_code == 400 and len(appels) == 2

    def test_la_protection_peut_ne_viser_que_certaines_demandes(self):
        class Vue:
            @une_seule_fois(30, quand=lambda request: request.data.get("nouvelle"))
            def agir(self, request):
                return Response({})
        statuts = [Vue().agir(self._demande(**d)).status_code for d in ({"x": 1}, {"x": 1}, {"nouvelle": 1}, {"nouvelle": 1})]
        assert statuts == [200, 200, 200, 409]

    def test_sans_cache_l_action_passe(self):
        vue, appels = self._vue()
        with mock.patch("core.une_seule_fois.cache.add", side_effect=OSError):
            vue.agir(self._demande())
            vue.agir(self._demande())
        assert len(appels) == 2
