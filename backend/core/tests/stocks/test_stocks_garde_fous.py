"""Stocks : un geste validé deux fois ne fait qu'un mouvement, et le stock d'un point ne se
décide que par ceux qui le tiennent (22/12/2026)."""
import datetime
from decimal import Decimal

import pytest

from core import stocks, stocks_echanges, stocks_logistique
from core.models import (
    CommandeStock, Crisis, DemandeTransfertStock, DepotStock, MaterielCatalogue, MouvementStock, PretMateriel,
    ReservationStock,
)
from core.tests.stocks.test_stocks import _mouvement, asso  # noqa: F401  (fabriques partagées)
from core.tests.stocks.test_stocks_echanges import _institution, _point, crise  # noqa: F401


def _deux_lectures(modele, pk):
    """Deux requêtes ont lu la même fiche avant que l'une n'agisse."""
    return modele.objects.get(pk=pk), modele.objects.get(pk=pk)


@pytest.mark.django_db
class TestUnSeulMouvement:

    def test_un_pret_rendu_deux_fois_ne_rentre_qu_une_fois(self, asso):
        _mouvement(asso, "ENTREE", 50)
        tiers = asso["client"].post("/api/stocks/tiers/", {"nom": "M. Bernard", "type": "PARTICULIER"}, format="json").data["id"]
        pret = asso["client"].post("/api/stocks/prets/", {
            "sens": "CONSENTI", "tiers": tiers, "article": str(asso["couvertures"].id), "depot": str(asso["local"].id),
            "quantite": 20, "date_debut": str(datetime.date.today()), "etat_depart": "BON"}, format="json")
        assert pret.status_code == 201, pret.data
        premier, second = _deux_lectures(PretMateriel, pret.data["id"])
        stocks_echanges.rendre(premier, etat_retour="BON", auteur=asso["agent"])
        with pytest.raises(stocks.ErreurStock):
            stocks_echanges.rendre(second, etat_retour="BON", auteur=asso["agent"])
        assert stocks.quantite_en_stock(asso["couvertures"], asso["local"]) == Decimal("50")

    def test_une_commande_recue_deux_fois_n_entre_qu_une_fois(self, asso):
        fournisseur = asso["client"].post("/api/stocks/tiers/", {"nom": "Protec SARL", "type": "PROFESSIONNEL",
                                                                  "est_fournisseur": True}, format="json").data
        commande = asso["client"].post("/api/stocks/commandes/", {
            "tiers": fournisseur["id"], "depot": str(asso["local"].id),
            "lignes": [{"article": str(asso["couvertures"].id), "quantite": 100, "prix_unitaire": "1,20"}]}, format="json").data
        asso["client"].post(f"/api/stocks/commandes/{commande['id']}/passer/")
        receptions = [{"ligne": commande["lignes"][0]["id"], "quantite": 100}]
        premiere, seconde = _deux_lectures(CommandeStock, commande["id"])
        stocks_echanges.recevoir(premiere, receptions, asso["local"], auteur=asso["agent"])
        with pytest.raises(stocks.ErreurStock):
            stocks_echanges.recevoir(seconde, receptions, asso["local"], auteur=asso["agent"])
        assert stocks.quantite_en_stock(asso["couvertures"], asso["local"]) == Decimal("100")

    def test_une_reservation_servie_deux_fois_ne_sort_qu_une_fois(self, asso):
        _mouvement(asso, "ENTREE", 50)
        reserve = asso["client"].post("/api/stocks/reservations/", {"article": str(asso["couvertures"].id),
                                                                     "depot": str(asso["local"].id), "quantite": 6}, format="json")
        premiere, seconde = _deux_lectures(ReservationStock, reserve.data["id"])
        stocks_logistique.servir(premiere, auteur=asso["agent"])
        with pytest.raises(stocks.ErreurStock):
            stocks_logistique.servir(seconde, auteur=asso["agent"])
        assert stocks.quantite_en_stock(asso["couvertures"], asso["local"]) == Decimal("44")

    def test_une_reservation_liberee_ne_se_sert_plus(self, asso):
        _mouvement(asso, "ENTREE", 50)
        reserve = asso["client"].post("/api/stocks/reservations/", {"article": str(asso["couvertures"].id),
                                                                     "depot": str(asso["local"].id), "quantite": 6}, format="json")
        premiere, seconde = _deux_lectures(ReservationStock, reserve.data["id"])
        stocks_logistique.servir(premiere, auteur=asso["agent"])
        with pytest.raises(stocks.ErreurStock):
            stocks_logistique.liberer(seconde)
        assert ReservationStock.objects.get(pk=reserve.data["id"]).statut == "SERVIE"

    def test_un_inventaire_illisible_est_un_refus_propre(self, asso):
        for comptes in ("tout", ["COUV"], {"article": "x"}):
            reponse = asso["client"].post("/api/stocks/inventaire/", {"depot": str(asso["local"].id), "comptes": comptes},
                                          format="json")
            assert reponse.status_code == 400, comptes


@pytest.mark.django_db
class TestQuiTientLePoint:

    @pytest.fixture
    def centres(self, asso, crise, create_user):
        """Le gymnase est tenu par l'association ; une autre structure tient la salle voisine et
        a déposé un carton au gymnase."""
        autre, agent_autre, client_autre = _institution(create_user, "Autre structure", "autre-stock")
        gymnase = _point("Gymnase", crise, asso["institution"], asso["agent"])
        salle = _point("Salle des fêtes", crise, autre, agent_autre)
        eau = MaterielCatalogue.objects.create(nom="Pack d'eau")
        asso["client"].post(f"/api/stocks/points/{gymnase.id}/recevoir/", {"item": str(eau.id), "quantite": 200}, format="json")
        DepotStock.objects.create(institution=autre, point=gymnase, nom="Carton au gymnase")
        return {"gymnase": gymnase, "salle": salle, "eau": eau, "client_autre": client_autre, "autre": autre}

    def test_y_avoir_depose_un_article_ne_donne_pas_la_main_sur_le_transfert(self, asso, centres):
        client = centres["client_autre"]
        demande = client.post("/api/stocks/transferts/", {"source": str(centres["gymnase"].id), "destination": str(centres["salle"].id),
                                                          "item": str(centres["eau"].id), "quantite": 200}, format="json")
        assert demande.status_code == 201, demande.data
        assert demande.data["je_decide"] is False
        # Elle n'accepte pas sa propre demande : la réponse revient à qui tient le gymnase.
        assert client.post(f"/api/stocks/transferts/{demande.data['id']}/accepter/").status_code == 403
        assert DemandeTransfertStock.objects.get(pk=demande.data["id"]).statut == "DEMANDEE"
        assert not MouvementStock.objects.filter(depot__point=centres["salle"]).exists()
        assert asso["client"].post(f"/api/stocks/transferts/{demande.data['id']}/accepter/").status_code == 200

    def test_un_point_d_une_autre_zone_est_introuvable(self, asso, centres):
        from core.models import PointOperationnel
        PointOperationnel.objects.filter(pk=centres["gymnase"].pk).update(environment="DEMO")
        reponse = centres["client_autre"].post("/api/stocks/transferts/", {
            "source": str(centres["gymnase"].id), "destination": str(centres["salle"].id),
            "item": str(centres["eau"].id), "quantite": 1}, format="json")
        assert reponse.status_code == 400
        assert centres["client_autre"].post("/api/stocks/transferts/", {
            "source": "pas-un-uuid", "destination": str(centres["salle"].id),
            "item": str(centres["eau"].id), "quantite": 1}, format="json").status_code == 400

    def test_une_demande_refusee_ne_s_accepte_plus(self, asso, centres):
        demande = centres["client_autre"].post("/api/stocks/transferts/", {
            "source": str(centres["gymnase"].id), "destination": str(centres["salle"].id),
            "item": str(centres["eau"].id), "quantite": 5}, format="json").data
        premiere, seconde = _deux_lectures(DemandeTransfertStock, demande["id"])
        stocks_logistique.accepter(premiere, auteur=asso["agent"])
        with pytest.raises(stocks.ErreurStock):
            stocks_logistique.refuser(seconde, auteur=asso["agent"])
        assert DemandeTransfertStock.objects.get(pk=demande["id"]).statut == "ACCEPTEE"


@pytest.mark.django_db
class TestObjetsLies:

    def test_une_crise_d_une_autre_zone_n_est_pas_rattachee_au_mouvement(self, asso):
        formation = Crisis.objects.create(name="Exercice", type="INONDATION", location="POINT (4.51 45.47)", environment="DEMO")
        reponse = _mouvement(asso, "ENTREE", 5, crise=str(formation.id))
        assert reponse.status_code == 201, reponse.data
        mouvement = reponse.data["mouvements"][0]
        assert mouvement["crise"] is None and mouvement["crise_nom"] is None

    def test_un_identifiant_illisible_ne_fait_pas_d_erreur(self, asso):
        reponse = _mouvement(asso, "ENTREE", 5, crise="pas-un-uuid")
        assert reponse.status_code == 201, reponse.data

    def test_un_pret_ne_se_rattache_pas_a_la_crise_d_une_autre_zone(self, asso):
        formation = Crisis.objects.create(name="Exercice", type="INONDATION", location="POINT (4.51 45.47)", environment="DEMO")
        tiers = asso["client"].post("/api/stocks/tiers/", {"nom": "M. Bernard", "type": "PARTICULIER"}, format="json").data["id"]
        pret = asso["client"].post("/api/stocks/prets/", {
            "sens": "CONSENTI", "tiers": tiers, "designation": "Groupe électrogène", "quantite": 1,
            "date_debut": str(datetime.date.today()), "etat_depart": "BON", "crise": str(formation.id)}, format="json")
        assert pret.status_code == 400
