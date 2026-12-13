"""Animaux d'élevage, ce qui entoure le circuit : radio ⚑ANI, purge RGPD, relance annuelle,
import des élevages classés, point opérationnel « Accueil d'animaux », point de situation."""
import datetime
from unittest import mock

import pytest
from django.contrib.gis.geos import Point
from django.core.management import call_command
from django.utils import timezone

from core import elevage, messages_terrain as mt, point_situation
from core.models import (
    AccueilAnimaux, Crisis, Institution, InstitutionType, LotAnimaux, OrdreEvacuationAnimaux,
    PointOperationnel, PointType, SignalementAnimaux, SiteSensible, TransfertAnimaux,
)

A = "29026"


@pytest.fixture(autouse=True)
def geo():
    with mock.patch("core.geo_lookup.commune_code_from_point", return_value=A), \
            mock.patch("core.geo_lookup.commune_secteur_codes", return_value={}):
        yield


@pytest.fixture
def crise(db):
    return Crisis.objects.create(name="Crue", type="INONDATION", location="POINT (-3.98 48.19)", zone_communes=[A])


def _lot(**kw):
    d = dict(espece="OVINS", nombre_tetes=40, location=Point(-3.98, 48.19, srid=4326), commune_code=A)
    d.update(kw)
    return LotAnimaux.objects.create(**d)


class TestRadio:

    def test_aller_retour(self):
        corps = mt.ecrire_animaux("DIVAGANT", "EQUIDES", 3, 48.19, -3.98, "route de Pleyben")
        assert corps == "DV·EQ 3 48.19000,-3.98000 route de Pleyben"
        lu = mt.lire_animaux("Animaux d'élevage signalés : " + corps)
        assert (lu["type_signalement"], lu["espece"], lu["nombre"], lu["latitude"]) == ("DIVAGANT", "EQUIDES", 3, 48.19)

    def test_illisible(self):
        assert mt.lire_animaux("ZZ·EQ 3") is None
        assert mt.lire_animaux("bonjour") is None

    def test_l_etiquette_est_reconnue(self):
        assert mt.lire_etiquette("⚑ANI ------.9c1e0b.a1b2c3 MO·BO 2")["type"] == "ANIMAUX"

    @pytest.mark.django_db
    def test_le_message_devient_un_signalement(self, create_user, crise):
        auteur = create_user(username="radio@elevage.fr", email="radio@elevage.fr")
        message, _ = mt.enregistrer(auteur, None, "ANIMAUX", texte="MO·BO 2 48.19000,-3.98000 fossé")
        s = SignalementAnimaux.objects.get()
        assert (s.type_signalement, s.espece, s.nombre, s.commune_code, s.signale_par) == ("MORT", "BOVINS", 2, A, auteur)


@pytest.mark.django_db
class TestPurge:

    def test_la_crise_close_emporte_voyages_et_ordres_pas_le_registre(self, crise):
        lot = _lot(crise=crise, etat="EVACUE", tetes_perdues=2)
        TransfertAnimaux.objects.create(lot=lot, crise=crise, tetes_prevues=10, tetes_chargees=10, statut="ARRIVE")
        OrdreEvacuationAnimaux.objects.create(crise=crise, niveau="EVACUER")
        crise.end_date = timezone.now() - datetime.timedelta(days=40)
        crise.save()
        call_command("cleanup_crises")
        lot.refresh_from_db()
        assert (lot.crise, lot.etat, lot.tetes_perdues) == (None, "EN_PLACE", 0)
        assert not TransfertAnimaux.objects.exists() and not OrdreEvacuationAnimaux.objects.exists()

    def test_un_lot_retire_depuis_un_an_est_efface(self):
        _lot(actif=False, desactive_le=timezone.now() - datetime.timedelta(days=400))
        garde = _lot(actif=False, desactive_le=timezone.now() - datetime.timedelta(days=10))
        assert elevage.purger_lots_inactifs() == 1
        assert list(LotAnimaux.objects.all()) == [garde]


@pytest.mark.django_db
class TestRelance:

    def test_une_fois_par_an(self, create_user):
        eleveur = create_user(username="relance@elevage.fr", email="relance@elevage.fr")
        _lot(detenteur=eleveur, date_verification=datetime.date(2025, 1, 1))
        _lot(date_verification=datetime.date(2026, 11, 1), detenteur_email="recent@elevage.fr")
        _lot(date_verification=None)  # ni compte ni adresse : reste « à vérifier » chez la mairie
        with mock.patch("core.notifications_application.notifier") as notif:
            assert elevage.relancer("PROD", datetime.date(2026, 12, 12)) == 1
            assert elevage.relancer("PROD", datetime.date(2026, 12, 13)) == 0
        notif.assert_called_once()


@pytest.mark.django_db
class TestPreparation:

    def test_import_des_elevages_classes(self):
        site = SiteSensible.objects.create(
            nom="EARL du Moulin", categorie="ELEVAGE", source="ICPE", source_id="0001", commune_code=A,
            location=Point(-3.98, 48.19, srid=4326),
            attributs={"especes": ["volailles", "bovins"],
                       "cheptel": [{"espece": "volailles", "quantite": 56000}, {"espece": "chiens", "quantite": 10}]})
        assert elevage.importer_elevages_icpe("PROD", [A]) == 2
        lots = {l.espece: l for l in LotAnimaux.objects.filter(site_sensible=site)}
        assert lots["VOLAILLES"].nombre_tetes == 56000 and lots["VOLAILLES"].autonomie == "NON_EVACUABLE"
        assert lots["BOVINS"].declare_par == "IMPORT"
        assert elevage.importer_elevages_icpe("PROD", [A]) == 0

    def test_un_point_accueil_animaux_devient_un_accueil_valide(self, crise):
        type_, _ = PointType.objects.get_or_create(code="ACCUEIL_ANIMAUX", defaults={"libelle": "Accueil d'animaux"})
        point = PointOperationnel.objects.create(nom="Foirail de Châteaulin", type=type_, crise=crise,
                                                 location=Point(-4.09, 48.20, srid=4326))
        accueil = AccueilAnimaux.objects.get(point=point)
        assert accueil.nom == "Foirail de Châteaulin" and accueil.valide_le is not None


@pytest.mark.django_db
def test_point_de_situation(crise):
    mairie = Institution.objects.create(nom="Mairie A", commune_code=A,
                                        type=InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "M"})[0])
    _lot(crise=crise, tetes_mortes=3)
    point = point_situation.construire(crise, mairie, "PROD")
    animaux = point["chiffres"]["animaux"]
    assert animaux[0]["libelle"] == "Ovins" and "3 mortes" in animaux[0]["valeur"]
    assert "CHEVAUX, TROUPEAUX ET BASSE-COUR" in point["texte"]
