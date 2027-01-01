"""Il manque des sacs de sable : du terrain au PC, et retour au terrain (01/01/2027)."""
import uuid
from decimal import Decimal

import pytest

from core import besoins_moyens, stocks, sync_outbox
from core.models import (
    ArticleStock, BesoinDossier, DepotStock, Dossier, DossierParticipant, Institution, Mission, Request, ReservationStock, Team,
)
from core.tests.dossiers.test_suivi_jusqu_a_la_cloture import PROD, _client, _compte, _recues, _statut, monde  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def depot(monde):  # noqa: F811
    mairie = monde["dossier"].equipe.institution
    article = ArticleStock.objects.create(institution=mairie, reference="SAC", designation="Sac de sable 20 kg", unite="pièce")
    return dict(mairie=mairie, article=article, depot=DepotStock.objects.create(institution=mairie, nom="Atelier"))


def _entree(depot, quantite, execute):
    with execute(execute=True):
        stocks.enregistrer(article=depot["article"], depot=depot["depot"], type_mouvement="ENTREE", quantite=quantite)


def _declarer(compte, dossier, **champs):
    corps = {"libelle": "Sacs de sable", "quantite": 20, **champs}
    return _client(compte).post(f"/api/dossiers/{dossier.id}/besoins/", corps, format="json", **PROD)


def _tableau(monde, compte="maire"):  # noqa: F811
    r = _client(monde[compte]).get(f"/api/besoins-moyens/?crise={monde['crise'].id}", **PROD)
    assert r.status_code == 200, r.data
    return r.data


def _autre_dossier(monde, numero, **champs):  # noqa: F811
    demande = Request.objects.create(title=numero, crisis=monde["crise"], request_type=monde["demande"].request_type,
                                     location=monde["demande"].location, commune_code="33318", first_name_request="A",
                                     last_name_request="B", email_request="a@suivi.test", phone_request="0600000001")
    return Dossier.objects.create(crise=monde["crise"], demande=demande, equipe=monde["dossier"].equipe, statut="EN_COURS",
                                  titre=numero, numero=numero, **champs)


def _servir(monde, lignes, **champs):  # noqa: F811
    return _client(monde["maire"]).post("/api/besoins-moyens/servir/", {"lignes": lignes, **champs}, format="json", **PROD)


@pytest.mark.parametrize("a,b", [("Sacs de sable", "sac de SABLE"), ("Bâches", "bache"), ("Groupe électrogène", "groupes electrogenes")])
def test_un_meme_besoin_ecrit_autrement_s_additionne(a, b):
    assert besoins_moyens.cle_de(a) == besoins_moyens.cle_de(b)
    assert besoins_moyens.etiquette("Sacs de sable") == "#sacs-de-sable"


def test_du_besoin_au_sac_pose(monde, depot, django_capture_on_commit_callbacks):  # noqa: F811
    d = monde["dossier"]
    cle = str(uuid.uuid4())
    with django_capture_on_commit_callbacks(execute=True):
        for attendu in (201, 200):   # un membre, pas le chef ; renvoyé au retour du réseau
            r = _declarer(monde["membre"], d, identifiant_client=cle, precision="Porte du garage")
            assert r.status_code == attendu, r.data
    assert r.data["statut"] == "EN_ATTENTE_MOYENS"
    assert r.data["besoins_moyens"][0]["etiquette"] == "#sacs-de-sable"
    assert BesoinDossier.objects.count() == 1 and _statut(d) == "EN_ATTENTE_MOYENS"
    assert _statut(monde["demande"], "status") == "EN_COURS"
    assert len(_recues(monde["maire"], "Besoin relevé : Sacs de sable × 20")) == 1
    recue, = _recues(monde["habitant"], "Votre besoin est noté")
    assert recue.message == "Dossier D-1 : en attente de matériel."

    g, = _tableau(monde)["groupes"]
    assert (g["demande"], g["dossiers"], g["libre"], g["servables"]) == (20, 1, 0, 0)

    _entree(depot, 50, django_capture_on_commit_callbacks)
    alerte, = _recues(monde["maire"], "Stock disponible : Sacs de sable")
    assert "1 dossier(s) sur 1" in alerte.message and "onglet=besoins" in alerte.lien
    assert _statut(d) == "EN_ATTENTE_MOYENS"   # rien n'est affecté sans le PC

    g, = _tableau(monde)["groupes"]
    b, = g["besoins"]
    assert g["servables"] == 1 and b["proposition"]["depot_nom"] == "Atelier"
    poseurs = Team.objects.create(name="Sable", institution=depot["mairie"], leader=monde["chef"])
    ligne = {"besoin": b["id"], "article": b["proposition"]["article"], "depot": b["proposition"]["depot"]}
    r = _servir(monde, [ligne], equipe=str(poseurs.id), mission_titre="Poser les sacs de sable")
    assert r.status_code == 200, r.data
    d.refresh_from_db()
    assert (d.statut, d.equipe, d.mission.titre, d.mission.statut) == ("AFFECTE", poseurs, "Poser les sacs de sable", "EN_COURS")
    assert stocks.quantite_reservee(depot["article"]) == 20 and stocks.quantite_en_stock(depot["article"]) == 50
    assert _servir(monde, [ligne], equipe=str(poseurs.id)).status_code == 400   # double appui
    assert _tableau(monde)["a_mettre_en_place"] == 1

    r = _client(monde["chef"]).post(f"/api/dossiers/{d.id}/terminer-terrain/", {}, format="json", **PROD)
    assert r.status_code == 200 and r.data["statut"] == "RESOLU", r.data
    assert [b["statut"] for b in r.data["besoins_moyens"]] == ["SERVI"]
    assert stocks.quantite_en_stock(depot["article"]) == 30 and stocks.quantite_reservee(depot["article"]) == 0
    assert BesoinDossier.objects.get().statut == "SERVI"
    evenements = " | ".join(d.historique.values_list("evenement", flat=True))
    assert "Il manque : Sacs de sable × 20" in evenements and "Moyens trouvés" in evenements


def test_le_geste_d_android_renvoye_ne_cree_qu_un_besoin(monde):  # noqa: F811
    for attendu in (201, 200):
        assert _declarer(monde["chef"], monde["dossier"], identifiant_client="1767308400000-9f3ac2").status_code == attendu
    assert BesoinDossier.objects.count() == 1


def test_le_plus_urgent_d_abord_et_le_reste_attend(monde, depot, django_capture_on_commit_callbacks):  # noqa: F811
    tard = _autre_dossier(monde, "D-2")
    urgent = _autre_dossier(monde, "D-3", priorite="URGENTE")
    for d in (monde["dossier"], tard, urgent):
        assert _declarer(monde["chef"], d).status_code == 201
    _entree(depot, 45, django_capture_on_commit_callbacks)
    g, = _tableau(monde)["groupes"]
    assert (g["demande"], g["servables"]) == (60, 2)
    assert [b["numero"] for b in g["besoins"]] == ["D-3", "D-1", "D-2"]
    assert [bool(b["proposition"]) for b in g["besoins"]] == [True, True, False]


def test_servi_en_partie_puis_la_suite(monde, depot, django_capture_on_commit_callbacks):  # noqa: F811
    d = monde["dossier"]
    _declarer(monde["chef"], d)
    _declarer(monde["chef"], d, libelle="Électricien", genre="RENFORT", quantite=1)
    _entree(depot, 12, django_capture_on_commit_callbacks)
    sable = next(g for g in _tableau(monde)["groupes"] if g["genre"] == "MATERIEL")["besoins"][0]
    assert sable["proposition"] is None
    r = _servir(monde, [{"besoin": sable["id"], "article": str(depot["article"].id), "depot": str(depot["depot"].id), "quantite": 12}],
                equipe=str(d.equipe_id))
    assert r.status_code == 200, r.data
    assert sorted(BesoinDossier.objects.values_list("libelle", "quantite", "statut")) == [
        ("Sacs de sable", 8, "DEMANDE"), ("Sacs de sable", 12, "RESERVE"), ("Électricien", 1, "DEMANDE")]
    r = _client(monde["chef"]).post(f"/api/dossiers/{d.id}/terminer-terrain/", {}, format="json", **PROD)
    assert r.data["statut"] == "EN_ATTENTE_MOYENS"   # pas fini : il manque encore quelque chose
    assert stocks.quantite_en_stock(depot["article"]) == 0


def test_tout_ou_rien_quand_le_stock_manque(monde, depot, django_capture_on_commit_callbacks):  # noqa: F811
    autre = _autre_dossier(monde, "D-2")
    for d in (monde["dossier"], autre):
        _declarer(monde["chef"], d)
    _entree(depot, 30, django_capture_on_commit_callbacks)
    lignes = [{"besoin": str(b.pk), "article": str(depot["article"].id), "depot": str(depot["depot"].id)} for b in BesoinDossier.objects.all()]
    r = _servir(monde, lignes, equipe=str(autre.equipe_id), mission_titre="Poser")
    assert r.status_code == 400
    assert not ReservationStock.objects.exists() and not Mission.objects.exists()
    assert set(Dossier.objects.values_list("statut", flat=True)) == {"EN_ATTENTE_MOYENS"}


def test_plus_necessaire_et_stock_rendu(monde, depot, django_capture_on_commit_callbacks):  # noqa: F811
    d = monde["dossier"]
    _declarer(monde["chef"], d)
    b = BesoinDossier.objects.get()
    chef, maire = _client(monde["chef"]), _client(monde["maire"])
    assert maire.post(f"/api/besoins-moyens/{b.id}/confirmer/", {}, format="json", **PROD).status_code == 200
    _entree(depot, 20, django_capture_on_commit_callbacks)
    ligne = {"besoin": str(b.id), "article": str(depot["article"].id), "depot": str(depot["depot"].id)}
    assert _servir(monde, [ligne], equipe=str(d.equipe_id)).status_code == 200
    # La réservation annulée depuis la page des stocks : le besoin est de nouveau à trouver.
    r = ReservationStock.objects.get()
    assert maire.post(f"/api/stocks/reservations/{r.id}/liberer/", {}, format="json", **PROD).status_code == 200
    assert _statut(b) == "DEMANDE"
    assert _servir(monde, [ligne], equipe=str(d.equipe_id)).status_code == 200
    assert chef.post(f"/api/besoins-moyens/{b.id}/annuler/", {"motif": "L'eau a baissé"}, format="json", **PROD).status_code == 200
    assert _statut(b) == "ANNULE" and stocks.quantite_reservee(depot["article"]) == 0 and _statut(d) == "AFFECTE"
    _declarer(monde["chef"], d)
    assert maire.post(f"/api/dossiers/{d.id}/cloturer/", {}, format="json", **PROD).status_code == 200
    assert not BesoinDossier.objects.filter(statut__in=["DEMANDE", "RESERVE"]).exists()
    assert _declarer(monde["chef"], d).status_code == 400   # clos


def test_qui_peut_quoi(monde, depot):  # noqa: F811
    d = monde["dossier"]
    DossierParticipant.objects.create(dossier=d, utilisateur=monde["habitant"], role="DEMANDEUR")
    assert _declarer(monde["habitant"], d).status_code in (403, 404)
    assert _declarer(_compte("passant"), d).status_code in (403, 404)
    assert _declarer(monde["chef"], d, libelle=" ").status_code == 400
    assert _declarer(monde["chef"], d, quantite=0.5).status_code == 400 or BesoinDossier.objects.get().quantite == 1
    BesoinDossier.objects.all().delete()
    _declarer(monde["chef"], d)
    b = BesoinDossier.objects.get()
    assert _client(monde["habitant"]).post(f"/api/besoins-moyens/{b.id}/annuler/", {}, format="json", **PROD).status_code == 404
    assert _client(monde["chef"]).get(f"/api/besoins-moyens/?crise={monde['crise'].id}", **PROD).status_code == 403
    # Une autre mairie ne voit ni ne sert ce dossier, et son stock ne se prend pas.
    ailleurs = Institution.objects.create(nom="Autre", type=depot["mairie"].type, commune_code="33063", departement_code="33")
    voisin = _compte("voisin", "AUT_LOCALE")
    from core.models import ContactInstitution
    ContactInstitution.objects.create(institution=ailleurs, utilisateur=voisin, actif=True)
    monde["voisin"] = voisin
    assert _tableau(monde, "voisin")["groupes"] == []
    corps = {"lignes": [{"besoin": str(b.id)}], "equipe": str(d.equipe_id)}
    assert _client(voisin).post("/api/besoins-moyens/servir/", corps, format="json", **PROD).status_code == 403
    autre_article = ArticleStock.objects.create(institution=ailleurs, reference="S", designation="Sacs de sable")
    autre_depot = DepotStock.objects.create(institution=ailleurs, nom="Chez eux")
    stocks.enregistrer(article=autre_article, depot=autre_depot, type_mouvement="ENTREE", quantite=Decimal(99))
    r = _servir(monde, [{"besoin": str(b.id), "article": str(autre_article.id), "depot": str(autre_depot.id)}], equipe=str(d.equipe_id))
    assert r.status_code == 400 and not ReservationStock.objects.exists()


def test_plusieurs_missions_pour_une_equipe(monde):  # noqa: F811
    equipe, maire = monde["dossier"].equipe, _client(monde["maire"])

    def poser(titre, **champs):
        return maire.post(f"/api/teams/{equipe.id}/definir-mission/", {"titre": titre, "crise_id": str(monde["crise"].id), **champs},
                          format="json", **PROD)
    assert poser("Reconnaître les habitations", ajouter=True).status_code == 200
    r = poser("Poser les sacs", ajouter=True)
    assert [(m["titre"], m["principale"]) for m in r.data["missions_ouvertes"]] == [
        ("Reconnaître les habitations", True), ("Poser les sacs", False)]
    premiere, seconde = (m["id"] for m in r.data["missions_ouvertes"])
    Dossier.objects.filter(pk=monde["dossier"].pk).update(mission=seconde)

    def retirer(mission):
        return maire.post(f"/api/teams/{equipe.id}/retirer-mission/", {"mission": mission}, format="json", **PROD)
    assert retirer(seconde).status_code == 400   # un dossier ouvert y attend l'équipe
    r = retirer(premiere)
    assert r.status_code == 200 and r.data["mission_active"] is not None
    assert [m["titre"] for m in r.data["missions_ouvertes"]] == ["Poser les sacs"]


def test_le_besoin_declare_hors_connexion_remonte(monde):  # noqa: F811
    _declarer(monde["chef"], monde["dossier"])
    b = BesoinDossier.objects.get()
    charge = sync_outbox.construire_payload(b, "BesoinDossier")
    assert charge["dossier_id"] == str(monde["dossier"].id) and charge["cle"] == "sac sable"
    assert "BesoinDossier" in sync_outbox.APPEND_ONLY
