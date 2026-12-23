"""Alertes naturelles, reprises du 23/12/2026 (relecture du 22/12) : anti-doublon par zone, par
portée et par souche de clé, échelles à plusieurs crans, séisme vu par deux catalogues, orage
qui change d'identifiant, fraîcheur des sources d'outre-mer, foudre comptée sur la dernière
tranche, feux et avalanches sur une donnée arrêtée, météo des forêts datée."""
import datetime
from unittest import mock

import pytest
from django.contrib.gis.geos import MultiPolygon, Point, Polygon

from core import alertes_naturelles, avalanche, meteo_forets, notifications_application
from core.models import (
    AlerteNaturelle, CelluleOrage, Commune, ContactInstitution, DangerFeuForet, FeuSuivi, ImpactFoudre, Institution,
    InstitutionType, ProduitFoudre, RegleAlerte, ReleveMeteoForets, ReleveSourceOuverte, RisqueAvalanche,
)

UTC = datetime.timezone.utc
MIDI = datetime.datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


@pytest.fixture
def mairie(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    Commune.objects.update_or_create(code="42218", defaults={"nom": "Saint-Étienne", "centre_latitude": 45.43,
                                                              "centre_longitude": 4.39, "departement_code": "42"})
    return Institution.objects.create(nom="Mairie des reprises", type=itype, commune_code="42218",
                                      email="reprises@test.fr")


@pytest.fixture
def agent(create_user, mairie):
    personne = create_user(username="agent-reprises@test.fr", email="agent-reprises@test.fr", type="AUT_LOCALE")
    personne.institution = mairie
    personne.save()
    ContactInstitution.objects.create(institution=mairie, utilisateur=personne, actif=True, contact_principal=True)
    notifications_application.enregistrer_appareil(personne, "installation-reprises")
    return personne


def _regle(mairie, phenomene="SEISME", **champs):
    return RegleAlerte.objects.create(institution=mairie, phenomene=phenomene, actif=True, email=False, **champs)


def _seisme(identifiant, magnitude, date, lat=45.50, lon=4.40):
    return {"event_id": identifiant, "magnitude": magnitude, "latitude": lat, "longitude": lon, "lieu": "France",
            "date": date}


def _alerte(mairie, phenomene, cle, valeur, niveau="ALERTE", emise_le=MIDI, **champs):
    return AlerteNaturelle.objects.create(institution=mairie, phenomene=phenomene, cle=cle, valeur=valeur,
                                          niveau=niveau, titre="t", emise_le=emise_le, bilan={"personnes": 1}, **champs)


@pytest.mark.django_db
class TestAntiDoublon:
    def test_la_regle_de_demonstration_ne_fait_pas_taire_la_regle_reelle(self, mairie, agent):
        _regle(mairie, environment="DEMO")
        _regle(mairie)
        alertes = alertes_naturelles.evaluer(["SEISME"], maintenant=MIDI,
                                             contexte={"seismes": [_seisme("a", 3.8, MIDI)]})
        assert sorted(a.environment for a in alertes) == ["DEMO", "PROD"]

    def test_la_regle_departement_ne_fait_pas_taire_la_regle_secteur(self, mairie):
        phenomene = alertes_naturelles.PAR_CODE["RAFALES"]
        _alerte(mairie, "RAFALES", "rafales-20261124", 80, portee="DEPARTEMENT")
        evenement = alertes_naturelles.Evenement(cle="rafales-20261124", souche="rafales-", valeur=80, titre="r",
                                                 par_portee=True)
        secteur = RegleAlerte(institution=mairie, phenomene="RAFALES", portee="SECTEUR")
        departement = RegleAlerte(institution=mairie, phenomene="RAFALES", portee="DEPARTEMENT")
        assert not alertes_naturelles._deja_dit(secteur, phenomene, evenement, "ALERTE", MIDI)
        assert alertes_naturelles._deja_dit(departement, phenomene, evenement, "ALERTE", MIDI)

    def test_minuit_utc_ne_redit_pas_l_alerte_de_la_veille(self, mairie):
        """Rafales dites à 23 h 30 UTC : la clé change à minuit UTC (1 h à Paris), pas l'événement."""
        phenomene = alertes_naturelles.PAR_CODE["RAFALES"]
        soir = datetime.datetime(2026, 11, 24, 23, 30, tzinfo=UTC)
        _alerte(mairie, "RAFALES", "rafales-20261124", 80, emise_le=soir)
        regle = RegleAlerte(institution=mairie, phenomene="RAFALES")
        apres_minuit = alertes_naturelles.Evenement(cle="rafales-20261125", souche="rafales-", valeur=80, titre="r")
        assert alertes_naturelles._deja_dit(regle, phenomene, apres_minuit, "ALERTE", soir + datetime.timedelta(hours=1))
        # Passé la mémoire du phénomène (12 h), il est redit.
        assert not alertes_naturelles._deja_dit(regle, phenomene, apres_minuit, "ALERTE",
                                                soir + datetime.timedelta(hours=13))

    def test_la_foudre_de_14_h_58_n_est_pas_redite_a_15_h(self, mairie):
        phenomene = alertes_naturelles.PAR_CODE["FOUDRE"]
        _alerte(mairie, "FOUDRE", "foudre-2026112414", 6, emise_le=MIDI)
        regle = RegleAlerte(institution=mairie, phenomene="FOUDRE")
        evenement = alertes_naturelles.Evenement(cle="foudre-2026112415", souche="foudre-", valeur=6, titre="f")
        assert alertes_naturelles._deja_dit(regle, phenomene, evenement, "ALERTE", MIDI + datetime.timedelta(minutes=5))

    @pytest.mark.parametrize("valeur, niveau, deja", [(5, "EXCEPTIONNEL", False), (4, "EXCEPTIONNEL", True),
                                                      (3, "ALERTE", True)])
    def test_vigilance_un_cran_de_plus_est_redit(self, mairie, valeur, niveau, deja):
        """Rouge (4) déjà dit : violet (5) est redit ; rouge ou orange, non."""
        phenomene = alertes_naturelles.PAR_CODE["VIGILANCE_METEO"]
        souche = "vigilance-42-1-2026-11-24-"
        _alerte(mairie, "VIGILANCE_METEO", souche + "4", 4, niveau="EXCEPTIONNEL")
        regle = RegleAlerte(institution=mairie, phenomene="VIGILANCE_METEO")
        evenement = alertes_naturelles.Evenement(cle=f"{souche}{valeur}", souche=souche, valeur=valeur, titre="v")
        assert alertes_naturelles._deja_dit(regle, phenomene, evenement, niveau, MIDI) is deja

    def test_vigilance_orange_puis_rouge_redit_avec_un_seuil_exceptionnel_au_violet(self, mairie):
        phenomene = alertes_naturelles.PAR_CODE["VIGILANCE_METEO"]
        souche = "vigilance-42-1-2026-11-24-"
        _alerte(mairie, "VIGILANCE_METEO", souche + "3", 3)
        regle = RegleAlerte(institution=mairie, phenomene="VIGILANCE_METEO", seuils={"alerte": 3, "exceptionnel": 5})
        rouge = alertes_naturelles.Evenement(cle=souche + "4", souche=souche, valeur=4, titre="v")
        assert not alertes_naturelles._deja_dit(regle, phenomene, rouge, "ALERTE", MIDI)


@pytest.mark.django_db
class TestSeismes:
    def test_le_meme_seisme_sous_l_identifiant_de_l_autre_catalogue_n_est_pas_redit(self, mairie, agent):
        _regle(mairie)
        (premiere,) = alertes_naturelles.evaluer(["SEISME"], maintenant=MIDI,
                                                 contexte={"seismes": [_seisme("emsc-1", 3.8, MIDI)]})
        plus_tard = MIDI + datetime.timedelta(minutes=6)
        relu = _seisme("fr2026abc", 3.9, MIDI + datetime.timedelta(seconds=20), lat=45.52, lon=4.41)
        assert alertes_naturelles.evaluer(["SEISME"], maintenant=plus_tard, contexte={"seismes": [relu]}) == []
        # Devenu exceptionnel sous l'autre identifiant : redit, sous la même clé.
        (redit,) = alertes_naturelles.evaluer(["SEISME"], maintenant=plus_tard,
                                              contexte={"seismes": [{**relu, "magnitude": 4.8}]})
        assert redit.niveau == "EXCEPTIONNEL" and redit.cle == premiere.cle

    def test_un_autre_seisme_proche_dans_le_temps_mais_loin_est_dit(self, mairie, agent):
        _regle(mairie, seuils={"rayon_km": 300})
        alertes_naturelles.evaluer(["SEISME"], maintenant=MIDI, contexte={"seismes": [_seisme("emsc-1", 3.8, MIDI)]})
        loin = _seisme("fr-x", 3.8, MIDI + datetime.timedelta(seconds=30), lat=46.5, lon=4.40)
        assert len(alertes_naturelles.evaluer(["SEISME"], maintenant=MIDI, contexte={"seismes": [loin]})) == 1


@pytest.mark.django_db
class TestOrages:
    def _cellule(self, identifiant, heure):
        contour = Polygon.from_bbox((4.3, 45.4, 4.5, 45.5))
        return CelluleOrage.objects.create(
            identifiant=identifiant, heure_image=heure, centre=Point(4.4, 45.45, srid=4326), contour=contour,
            couloir=contour, ligne=0, colonne=0, max_mmh=42, moyenne_mmh=20, surface_km2=30, releve_le=heure,
            communes_touchees=[{"code": "42218", "nom": "Saint-Étienne"}])

    def test_le_meme_orage_sous_un_nouvel_identifiant_n_est_pas_reannonce(self, mairie, agent):
        _regle(mairie, phenomene="ORAGES")
        ReleveSourceOuverte.objects.update_or_create(pk="ORAGES_RADAR", defaults={"dernier_succes": MIDI})
        self._cellule("c1", MIDI)
        (alerte,) = alertes_naturelles.evaluer(["ORAGES"], maintenant=MIDI)
        assert alerte.tempo["communes"] == ["42218"]

        CelluleOrage.objects.all().delete()
        plus_tard = MIDI + datetime.timedelta(minutes=10)
        ReleveSourceOuverte.objects.filter(pk="ORAGES_RADAR").update(dernier_succes=plus_tard)
        self._cellule("c2", plus_tard)
        assert alertes_naturelles.evaluer(["ORAGES"], maintenant=plus_tard) == []

        # Passé la mémoire (3 h), il est redit.
        CelluleOrage.objects.all().delete()
        bien_plus_tard = MIDI + datetime.timedelta(hours=4)
        ReleveSourceOuverte.objects.filter(pk="ORAGES_RADAR").update(dernier_succes=bien_plus_tard)
        self._cellule("c3", bien_plus_tard)
        assert len(alertes_naturelles.evaluer(["ORAGES"], maintenant=bien_plus_tard)) == 1


class TestFraicheurOutreMer:
    def _perimetre(self, code, departement):
        return alertes_naturelles.Perimetre(niveau="commune", code=code,
                                            communes=[(code, "Commune", -20.9, 55.45, departement)])

    @pytest.mark.parametrize("departement, phenomene, source", [
        ("974", "ORAGES", "ORAGES_RADAR_REUNION"), ("972", "PLUIE", "ORAGES_RADAR_ANTILLES"),
        ("988", "ORAGES", "ORAGES_RADAR_CALEDONIE"), ("42", "ORAGES", "ORAGES_RADAR"),
        ("972", "VIGILANCE_METEO", "VIGILANCE_OUTRE_MER"), ("42", "VIGILANCE_METEO", "VIGILANCE_METEO"),
    ])
    def test_la_source_qui_couvre_le_perimetre(self, departement, phenomene, source):
        perimetre = self._perimetre(departement + "01", departement)
        assert alertes_naturelles.source_de(alertes_naturelles.PAR_CODE[phenomene], perimetre) == source

    def test_les_territoires_a_vigilance_relevent_le_produit_outre_mer(self):
        from core.territoires import TERRITOIRES
        for code in ("975", "977", "978"):
            assert "VIGILANCE_OUTRE_MER" in TERRITOIRES[code].sources


@pytest.mark.django_db
class TestDetecteurs:
    def _perimetre(self, mairie):
        return alertes_naturelles.perimetre_de(mairie)

    def test_la_foudre_compte_la_derniere_tranche_recue(self, mairie):
        """Produit paru 18 minutes après sa fin : ses éclairs ont plus de 15 minutes à l'horloge."""
        fin = MIDI - datetime.timedelta(minutes=18)
        ProduitFoudre.objects.create(identifiant="p1", debut=fin - datetime.timedelta(minutes=10), fin=fin,
                                     eclairs=6, releve_le=MIDI)
        for minute in range(6):
            ImpactFoudre.objects.create(instant=fin - datetime.timedelta(minutes=minute + 1),
                                        location=Point(4.39, 45.43, srid=4326))
        regle = RegleAlerte(institution=mairie, phenomene="FOUDRE")
        (foudre,) = alertes_naturelles._foudre(self._perimetre(mairie), regle, MIDI, {})
        assert foudre.valeur == 6 and "heure locale" in foudre.titre and foudre.souche == "foudre-"
        # Plus de produit depuis trois quarts d'heure : plus d'alerte sur de vieux éclairs.
        assert alertes_naturelles._foudre(self._perimetre(mairie), regle, MIDI + datetime.timedelta(hours=1), {}) == []

    def test_un_feu_non_revu_n_alerte_plus(self, mairie):
        vieux = MIDI - datetime.timedelta(hours=2)
        FeuSuivi.objects.create(identifiant="f1", premier_vu=vieux, dernier_vu=vieux, centre=Point(4.39, 45.43),
                                puissance_mw=40, puissance_max_mw=40, instant_max=vieux, confirme=True,
                                calcule_le=MIDI, statut="actif")
        regle = RegleAlerte(institution=mairie, phenomene="FEU_SUIVI")
        assert alertes_naturelles._feu_suivi(self._perimetre(mairie), regle, MIDI, {}) == []
        FeuSuivi.objects.filter(pk="f1").update(dernier_vu=MIDI - datetime.timedelta(minutes=10))
        assert len(alertes_naturelles._feu_suivi(self._perimetre(mairie), regle, MIDI, {})) == 1

    def test_avalanche_pour_une_commune_seule_et_bulletin_perime(self, mairie):
        assert self._perimetre(mairie).polygone().area > 0
        massif = RisqueAvalanche.objects.create(
            massif_code=1, nom="Pilat", geometrie=MultiPolygon(Polygon.from_bbox((4.2, 45.3, 4.6, 45.6)), srid=4326),
            risque=4, publie_le=MIDI, valide_jusqu_a=MIDI + datetime.timedelta(hours=12), releve_le=MIDI)
        regle = RegleAlerte(institution=mairie, phenomene="AVALANCHE")
        (alerte,) = alertes_naturelles._avalanche(self._perimetre(mairie), regle, MIDI, {})
        assert alerte.valeur == 4
        massif.valide_jusqu_a = MIDI - datetime.timedelta(hours=1)
        massif.save()
        assert alertes_naturelles._avalanche(self._perimetre(mairie), regle, MIDI, {}) == []

    def test_danger_de_feu_date_le_jour_reel(self, mairie):
        """Carte de 17 h 30 (heure de Paris) : vaut pour le lendemain ; lue le lendemain matin,
        c'est « aujourd'hui »."""
        DangerFeuForet.objects.create(departement_code="42", niveau_demain=4,
                                      releve_le=datetime.datetime(2026, 7, 10, 15, 30, tzinfo=UTC))
        regle = RegleAlerte(institution=mairie, phenomene="DANGER_FEU")
        soir = datetime.datetime(2026, 7, 10, 16, 0, tzinfo=UTC)
        (veille,) = alertes_naturelles._danger_feu(self._perimetre(mairie), regle, soir, {})
        assert "le 11/07 (demain)" in veille.titre and veille.cle.endswith("-20260711")
        matin = datetime.datetime(2026, 7, 11, 6, 0, tzinfo=UTC)
        (jour,) = alertes_naturelles._danger_feu(self._perimetre(mairie), regle, matin, {})
        assert "le 11/07 (aujourd'hui)" in jour.titre and jour.cle == veille.cle


@pytest.mark.django_db
class TestReleves:
    def test_meteo_des_forets_un_404_en_plein_ete_est_une_panne(self, monkeypatch):
        monkeypatch.setattr(meteo_forets.meteo_france, "lire_cle", lambda: "cle")
        DangerFeuForet.objects.create(departement_code="13", niveau_demain=4, releve_le=MIDI)
        reponse = mock.Mock(status_code=404, content=b"", headers={})
        juillet = datetime.datetime(2026, 7, 15, 9, 0, tzinfo=UTC)
        with mock.patch("core.meteo_forets.requests.get", return_value=reponse), pytest.raises(RuntimeError):
            meteo_forets.relever(juillet)
        assert DangerFeuForet.objects.count() == 1 and not ReleveMeteoForets.objects.exists()

    def test_avalanche_aucun_bulletin_lu_n_est_pas_un_releve_reussi(self, monkeypatch):
        import requests

        massifs = {1: {"nom": "A", "chaine": "", "departement_nom": "",
                       "geometrie": MultiPolygon(Polygon.from_bbox((6, 45, 7, 46)), srid=4326)}}
        monkeypatch.setattr(avalanche, "MINIMUM_MASSIFS", 1)
        monkeypatch.setattr(avalanche, "PAUSE_ENTRE_MASSIFS_S", 0)
        monkeypatch.setattr(avalanche, "telecharger_massifs", lambda: b"")
        monkeypatch.setattr(avalanche, "analyser_massifs", lambda _contenu: massifs)
        monkeypatch.setattr(avalanche, "telecharger_bulletin", mock.Mock(side_effect=requests.ReadTimeout()))
        with pytest.raises(RuntimeError):
            avalanche.relever(MIDI)
        assert RisqueAvalanche.objects.count() == 1           # les contours restent


class TestOrdreDesReleves:
    def test_les_sources_d_alerte_passent_avant_les_sources_de_confort(self):
        from core import sources_ouvertes
        from core.management.commands.relever_sources_ouvertes import ordre_de_releve

        ordre = ordre_de_releve([c for c in sources_ouvertes.SOURCES if c not in sources_ouvertes.SOURCES_EN_CONTINU])
        for alerte in ("RAFALES_PREVISION", "PRECIPITATIONS_HIVER", "POTENTIEL_ORAGE_FEU"):
            assert ordre.index(alerte) < ordre.index("ARRETES_CIRCULATION") < ordre.index("ADRESSES_BAN")
        assert ordre[0] == "VIGILANCE_METEO"

    @pytest.mark.django_db
    def test_passe_le_budget_les_sources_de_confort_attendent(self, monkeypatch, tmp_path):
        import io
        import tempfile

        from django.core.management import call_command

        from core.management.commands import relever_sources_ouvertes as commande

        monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
        monkeypatch.setattr(commande, "BUDGET_S", -1)
        relevees = []
        with mock.patch("core.sources_ouvertes.relever_source", side_effect=lambda code, forcer=False: relevees.append(code)
                        or "réussi"), mock.patch("core.alertes_naturelles.evaluer", return_value=[]):
            call_command("relever_sources_ouvertes", stdout=io.StringIO())
        assert "RAFALES_PREVISION" in relevees and "VIGILANCE_METEO" in relevees
        assert "ARRETES_CIRCULATION" not in relevees and "ADRESSES_BAN" not in relevees
