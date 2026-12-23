"""Animaux d'élevage, corrections du 22/12/2026 : l'ordre d'évacuation prévient les éleveurs
hors de la requête et se reprend, une crise d'essai ne touche pas les vrais troupeaux, un
transfert ne se réécrit pas après coup, les compteurs ne se doublent pas."""
from unittest import mock

import pytest
from django.contrib.gis.geos import Point
from django.core import mail
from rest_framework.test import APIClient

from core import elevage
from core.models import (
    Crisis, Institution, InstitutionType, LivraisonAnimaux, LotAnimaux, LotOrdreAnimaux,
    OrdreEvacuationAnimaux, SignalementAnimaux, Team, TransfertAnimaux,
)

A, B = "29026", "29027"
CHAMP_A = (-3.98, 48.19)
CHAMP_B = (-3.90, 48.25)


def _sans_alertes_admin():
    """Retire de la boîte des essais le courriel d'erreur aux administrateurs (`mail_admins`,
    journal racine) que l'essai provoque exprès : seuls comptent les envois du circuit."""
    from django.conf import settings
    admins = {adresse for _nom, adresse in getattr(settings, "ADMINS", [])}
    mail.outbox[:] = [m for m in mail.outbox if not (admins and set(m.to) <= admins)]


@pytest.fixture(autouse=True)
def geo():
    secteur = {"epci_code": "242900000", "departement_code": "29", "region_code": "53"}
    with mock.patch("core.geo_lookup.commune_code_from_point", side_effect=lambda p: A if p.x < -3.95 else B), \
            mock.patch("core.geo_lookup.commune_secteur_codes", return_value=secteur):
        yield


def _type(code):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})
    return t


@pytest.fixture
def crise(db):
    return Crisis.objects.create(name="Crue de l'Aulne", type="INONDATION", location="POINT (-3.98 48.19)",
                                 zone_communes=[A, B])


@pytest.fixture
def maire(create_user):
    mairie = Institution.objects.create(nom="Mairie A", type=_type("MAIRIE"), commune_code=A)
    u = create_user(username="maire@ordres.fr", email="maire@ordres.fr", type="AUT_LOCALE")
    u.institution = mairie
    u.save()
    return u


@pytest.fixture
def eleveur(create_user):
    return create_user(username="eleveur@ordres.fr", email="eleveur@ordres.fr", type="UTIL_SIMPLE")


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _lot(**kw):
    donnees = dict(espece="EQUIDES", nombre_tetes=6, location=Point(*CHAMP_A, srid=4326), commune_code=A,
                   detenteur_nom="Jeanne", detenteur_telephone="0611223344")
    donnees.update(kw)
    return LotAnimaux.objects.create(**donnees)


@pytest.fixture
def file_de_taches(monkeypatch):
    """La file de tâches, remplacée par une liste : ce qui lui est confié se rejoue à la main."""
    confies = []
    monkeypatch.setattr("core.tasks.prevenir_les_eleveurs_task.apply_async",
                        lambda args=None, **k: confies.append(args[0]))
    return confies


@pytest.mark.django_db
class TestOrdreHorsDeLaRequete:

    def test_la_requete_cree_l_ordre_et_confie_l_envoi(self, crise, maire, file_de_taches):
        for i in range(3):
            _lot(detenteur_email=f"e{i}@ordres.fr")
        r = _client(maire).post("/api/animaux/ordres/", {"crise": str(crise.id), "niveau": "EVACUER"}, format="json")
        assert r.status_code == 201, r.data
        ordre = OrdreEvacuationAnimaux.objects.get()
        assert file_de_taches == [str(ordre.id)]
        assert mail.outbox == []            # rien n'est parti dans la requête
        assert ordre.lignes.filter(prevenu_le__isnull=True).count() == 3

        assert elevage.prevenir_les_detenteurs(ordre.id) == 3
        assert len(mail.outbox) == 3
        assert ordre.lignes.filter(prevenu_le__isnull=False).count() == 3

    def test_la_reprise_ne_previent_que_ceux_qui_restent(self, crise, maire, file_de_taches):
        lots = [_lot(detenteur_email=f"e{i}@ordres.fr") for i in range(3)]
        ordre = elevage.emettre_ordre(crise, "EVACUER", auteur=maire, lots=[l.id for l in lots])
        # L'envoi est coupé après le premier éleveur.
        vrai = elevage._prevenir
        appels = []

        def coupe(lot, o):
            if appels:
                raise RuntimeError("worker tué")
            appels.append(lot.id)
            return vrai(lot, o)
        with mock.patch("core.elevage._prevenir", side_effect=coupe), pytest.raises(RuntimeError):
            elevage.prevenir_les_detenteurs(ordre.id)
        assert len(mail.outbox) == 1

        file_de_taches.clear()
        assert elevage.reprendre_les_ordres_muets() == 1
        assert file_de_taches == [str(ordre.id)]
        elevage.prevenir_les_detenteurs(ordre.id)
        assert len(mail.outbox) == 3        # les deux restants, pas le premier une seconde fois
        assert sorted(m.to[0] for m in mail.outbox) == ["e0@ordres.fr", "e1@ordres.fr", "e2@ordres.fr"]
        elevage.prevenir_les_detenteurs(ordre.id)
        assert len(mail.outbox) == 3

    def test_file_injoignable_l_envoi_se_fait_sur_place(self, crise, maire, monkeypatch):
        def en_panne(*a, **k):
            raise ConnectionError("file injoignable")
        monkeypatch.setattr("core.tasks.prevenir_les_eleveurs_task.apply_async", en_panne)
        _lot(detenteur_email="e@ordres.fr")
        r = _client(maire).post("/api/animaux/ordres/", {"crise": str(crise.id), "niveau": "PREPARER"}, format="json")
        assert r.status_code == 201, r.data
        _sans_alertes_admin()
        assert len(mail.outbox) == 1

    def test_le_meme_ordre_renvoye_aussitot_rend_le_premier(self, crise, maire, file_de_taches):
        _lot(detenteur_email="e@ordres.fr")
        corps = {"crise": str(crise.id), "niveau": "EVACUER"}
        premier = _client(maire).post("/api/animaux/ordres/", corps, format="json")
        second = _client(maire).post("/api/animaux/ordres/", corps, format="json")
        assert (premier.status_code, second.status_code) == (201, 200)
        assert second.data["id"] == premier.data["id"]
        assert OrdreEvacuationAnimaux.objects.count() == 1 and len(file_de_taches) == 1
        # Un autre niveau reste un autre ordre.
        r = _client(maire).post("/api/animaux/ordres/", {**corps, "niveau": "RETOUR"}, format="json")
        assert r.status_code == 201 and OrdreEvacuationAnimaux.objects.count() == 2

    def test_une_zone_de_l_autre_environnement_est_refusee(self, crise, maire, file_de_taches):
        from core.models import Zone
        zone = Zone.objects.create(institution=maire.institution, nom="Zone de formation", communes=[A],
                                   environment="DEMO")
        r = _client(maire).post("/api/animaux/ordres/", {"crise": str(crise.id), "niveau": "EVACUER",
                                                         "zone": str(zone.id)}, format="json")
        assert r.status_code == 400 and not OrdreEvacuationAnimaux.objects.exists()


@pytest.mark.django_db
class TestOrdreSurUneCriseDEssai:

    def test_un_vrai_troupeau_ne_change_pas_d_etat(self, crise, maire, eleveur, file_de_taches):
        Crisis.objects.filter(pk=crise.pk).update(essai=True)
        lot = _lot(detenteur=eleveur)
        le_mien = _lot(detenteur=maire, nom="lot de l'auteur")
        r = _client(maire).post("/api/animaux/ordres/", {"crise": str(crise.id), "niveau": "EVACUER"}, format="json")
        assert r.status_code == 201, r.data
        assert r.data["bilan"]["lots"] == 2      # la cellule voit la portée de son essai
        lot.refresh_from_db()
        le_mien.refresh_from_db()
        assert (lot.etat, lot.crise) == ("EN_PLACE", None)
        assert (le_mien.etat, le_mien.crise_id) == ("A_EVACUER", crise.id)

    def test_l_eleveur_ne_voit_pas_l_ordre_d_essai(self, crise, maire, eleveur, file_de_taches):
        Crisis.objects.filter(pk=crise.pk).update(essai=True)
        lot = _lot(detenteur=eleveur)
        _client(maire).post("/api/animaux/ordres/", {"crise": str(crise.id), "niveau": "EVACUER"}, format="json")
        assert LotOrdreAnimaux.objects.filter(lot=lot).exists()
        assert _client(eleveur).get(f"/api/animaux/lots/{lot.id}/").data["ordre_en_cours"] is None
        vu = _client(maire).get(f"/api/animaux/lots/{lot.id}/").data["ordre_en_cours"]
        assert vu is not None and vu["exercice"] is True

    def test_un_vrai_ordre_reste_visible_de_l_eleveur(self, crise, maire, eleveur, file_de_taches):
        lot = _lot(detenteur=eleveur)
        _client(maire).post("/api/animaux/ordres/", {"crise": str(crise.id), "niveau": "EVACUER"}, format="json")
        vu = _client(eleveur).get(f"/api/animaux/lots/{lot.id}/").data["ordre_en_cours"]
        assert vu["niveau"] == "EVACUER" and vu["exercice"] is False
        lot.refresh_from_db()
        assert lot.etat == "A_EVACUER"


@pytest.mark.django_db
class TestTransfert:

    def test_un_transfert_ne_se_modifie_pas_apres_coup(self, maire, eleveur):
        lot = _lot(detenteur=eleveur)
        autre = _lot(nom="lot d'une autre commune", location=Point(*CHAMP_B, srid=4326), commune_code=B,
                     detenteur_nom="Voisin", detenteur_telephone="0699999999")
        t = TransfertAnimaux.objects.create(lot=lot, tetes_prevues=2, cree_par=eleveur)
        r = _client(eleveur).patch(f"/api/animaux/transferts/{t.id}/", {"lot": str(autre.id), "tetes_prevues": 10000},
                                   format="json")
        assert r.status_code == 405
        t.refresh_from_db()
        assert (t.lot_id, t.tetes_prevues) == (lot.id, 2)

    def test_une_equipe_de_la_formation_ne_se_rattache_pas(self, maire):
        lot = _lot()
        equipe = Team.objects.create(name="Équipe de formation", description="", color="#000000", environment="DEMO")
        r = _client(maire).post("/api/animaux/transferts/", {"lot": str(lot.id), "tetes_prevues": 2,
                                                             "equipe": str(equipe.id)}, format="json")
        assert r.status_code == 400, r.data
        assert not TransfertAnimaux.objects.exists()

    def test_pas_de_tetes_negatives_ni_plus_d_arrivees_que_de_chargees(self):
        t = TransfertAnimaux.objects.create(lot=_lot(), tetes_prevues=4)
        with pytest.raises(elevage.TransfertRefuse):
            elevage.avancer_transfert(t, "CHARGE", tetes=-12)
        elevage.avancer_transfert(t, "CHARGE", tetes=4)
        with pytest.raises(elevage.TransfertRefuse):
            elevage.avancer_transfert(t, "ARRIVE", tetes=5)
        t.refresh_from_db()
        assert (t.statut, t.tetes_arrivees) == ("CHARGE", None)

    def test_l_etape_se_juge_sur_l_etat_en_base(self):
        """Deux « arrivé » envoyés ensemble : le second, parti d'une copie périmée, est refusé."""
        t = TransfertAnimaux.objects.create(lot=_lot(), tetes_prevues=4)
        copie = TransfertAnimaux.objects.get(pk=t.pk)
        elevage.avancer_transfert(t, "ARRIVE", tetes=4)
        with pytest.raises(elevage.TransfertRefuse):
            elevage.avancer_transfert(copie, "ARRIVE", tetes=1)
        t.refresh_from_db()
        assert t.tetes_arrivees == 4

    def test_pas_de_livraison_negative(self, maire):
        lot = _lot()
        r = _client(maire).post("/api/animaux/livraisons/", {"lot": str(lot.id), "nature": "EAU", "quantite": -500},
                                format="json")
        assert r.status_code == 400, r.data
        livraison = LivraisonAnimaux.objects.create(lot=lot, nature="EAU", quantite=500)
        with pytest.raises(elevage.LivraisonRefusee):
            elevage.avancer_livraison(livraison, "LIVREE", quantite=-500)


@pytest.mark.django_db
class TestSignalementRapproche:

    def test_les_morts_ne_se_comptent_qu_une_fois(self, maire, eleveur):
        lot = _lot(nombre_tetes=10)
        s = SignalementAnimaux.objects.create(type_signalement="MORT", espece="EQUIDES", nombre=3,
                                              location=Point(*CHAMP_A, srid=4326), commune_code=A, signale_par=eleveur)
        for _ in range(2):
            r = _client(maire).post(f"/api/animaux/signalements/{s.id}/traiter/", {"lot": str(lot.id)}, format="json")
            assert r.status_code == 200, r.data
        lot.refresh_from_db()
        assert lot.tetes_mortes == 3

    def test_le_lot_d_une_autre_commune_n_est_pas_rapproche(self, maire, eleveur):
        ailleurs = _lot(nombre_tetes=10, location=Point(*CHAMP_B, srid=4326), commune_code=B)
        s = SignalementAnimaux.objects.create(type_signalement="MORT", espece="EQUIDES", nombre=3,
                                              location=Point(*CHAMP_A, srid=4326), commune_code=A, signale_par=eleveur)
        r = _client(maire).post(f"/api/animaux/signalements/{s.id}/traiter/", {"lot": str(ailleurs.id)}, format="json")
        assert r.status_code == 400
        r = _client(maire).post(f"/api/animaux/signalements/{s.id}/traiter/", {"lot": "pas-un-identifiant"}, format="json")
        assert r.status_code == 400
        ailleurs.refresh_from_db()
        assert ailleurs.tetes_mortes == 0
