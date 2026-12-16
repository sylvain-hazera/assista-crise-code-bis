"""Une association se mobilise sur une crise, de l'appel au retour (15/12/2026).

« Il y a telle crise, que pouvons-nous faire ? Qui est là ? » : l'appel part, le bureau
compose ses équipes et prend son matériel dans le stock, se propose, une commune accepte, le
bureau valide (ordres de départ), la mairie dispose des moyens, puis tout revient.
"""
import datetime
from decimal import Decimal

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core import stocks
from core.models import (
    ArticleStock, Besoin, Commune, ContactInstitution, Crisis, DemandeMobilisation, DepotStock,
    ImplicationInstitution, Institution, InstitutionType, Mobilisation, Notification,
    PointOperationnel, PointType, Team, TypeMouvementStock,
)

A, B = "29027", "29111"


def _type(code, public=False):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code, "est_public": public})
    return t


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def crise(db):
    for code in (A, B):
        Commune.objects.update_or_create(code=code, defaults={"nom": f"Commune {code}", "departement_code": "29"})
    return Crisis.objects.create(name="Crue d'essai", type="INONDATION", location="POINT (-3.8 48.2)",
                                 zone_communes=[A, B])


@pytest.fixture
def mairie(create_user, crise):
    m = Institution.objects.create(nom="Mairie A", type=_type("MAIRIE", True), commune_code=A)
    user = create_user(username="maire@mobil.fr", email="maire@mobil.fr", type="AUT_LOCALE")
    user.institution = m
    user.save()
    ContactInstitution.objects.create(institution=m, utilisateur=user, actif=True)
    ImplicationInstitution.objects.create(crise=crise, institution=m, type_implication="IMPLIQUE",
                                          utilisateur=user, actif=True)
    return m, user, _client(user)


@pytest.fixture
def autre_mairie(create_user, crise):
    m = Institution.objects.create(nom="Mairie B", type=_type("MAIRIE", True), commune_code=B)
    user = create_user(username="maire-b@mobil.fr", email="maire-b@mobil.fr", type="AUT_LOCALE")
    user.institution = m
    user.save()
    ContactInstitution.objects.create(institution=m, utilisateur=user, actif=True)
    ImplicationInstitution.objects.create(crise=crise, institution=m, type_implication="IMPLIQUE",
                                          utilisateur=user, actif=True)
    return m, user, _client(user)


@pytest.fixture
def association(create_user):
    a = Institution.objects.create(nom="Casques d'essai", type=_type("aasc"), commune_code=A,
                                   echelon_intervention="NATIONAL")
    president = create_user(username="president@mobil.fr", email="president@mobil.fr", type="UTIL_SIMPLE")
    ContactInstitution.objects.create(institution=a, utilisateur=president, actif=True, membre_bureau=True)
    benevoles = []
    for i in range(2):
        u = create_user(username=f"benevole{i}@mobil.fr", email=f"benevole{i}@mobil.fr", type="UTIL_SIMPLE")
        ContactInstitution.objects.create(institution=a, utilisateur=u, actif=True)
        benevoles.append(u)
    return a, president, _client(president), benevoles


@pytest.fixture
def stock(association):
    a = association[0]
    depot = DepotStock.objects.create(institution=a, nom="Local")
    vehicule = ArticleStock.objects.create(institution=a, reference="VTU", designation="Véhicule tout usage", unite="u")
    sacs = ArticleStock.objects.create(institution=a, reference="SAC", designation="Sacs de sable", unite="u")
    stocks.enregistrer(article=vehicule, depot=depot, type_mouvement=TypeMouvementStock.ENTREE, quantite=1)
    stocks.enregistrer(article=sacs, depot=depot, type_mouvement=TypeMouvementStock.ENTREE, quantite=200)
    return depot, vehicule, sacs


@pytest.fixture
def hebergement(db):
    return Besoin.objects.create(nom="Hébergement (mobilisation)")


def _url(nom, mobilisation=None):
    if mobilisation is None:
        return reverse(f"mobilisation-{nom}")
    return reverse(f"mobilisation-{nom}", args=[mobilisation.id if hasattr(mobilisation, "id") else mobilisation])


def _post(client, nom, mobilisation, data=None, attendu=200):
    reponse = client.post(_url(nom, mobilisation), data or {}, format="json")
    assert reponse.status_code == attendu, reponse.data
    return reponse.data


def _preparer(association, crise, stock, hebergement):
    """Mobilisation créée, une équipe avec son chef, un véhicule lié et des sacs à disposition, proposée."""
    asso, president, client, benevoles = association
    depot, vehicule, sacs = stock
    data = _post(client, "list", None, {"institution": str(asso.id), "crise": str(crise.id)}, 201)
    mobilisation = Mobilisation.objects.get(pk=data["id"])
    equipe = Team.objects.create(name="Équipe 1", institution=asso)
    equipe.members.set(benevoles)
    _post(client, "equipe", mobilisation, {"equipe": str(equipe.id), "chef": str(benevoles[0].id)})
    # L'équipe permanente ne part pas : c'est son équipe de mission qui est dans la mobilisation.
    equipe = mobilisation.equipes.get()
    _post(client, "materiel", mobilisation, {"article": str(vehicule.id), "depot": str(depot.id), "quantite": 1,
                                             "equipe": str(equipe.id)})
    _post(client, "materiel", mobilisation, {"article": str(sacs.id), "depot": str(depot.id), "quantite": 50})
    _post(client, "proposer", mobilisation, {"themes": [str(hebergement.id)]})
    mobilisation.refresh_from_db()
    return mobilisation, equipe


def _accepter(mairie, mobilisation):
    reponse = mairie[2].post(reverse("implicationinstitution-valider", args=[mobilisation.implication_id]), {},
                             format="json")
    assert reponse.status_code == 200, reponse.data
    mobilisation.refresh_from_db()


@pytest.mark.django_db
class TestPreparer:

    def test_hors_etendue_refuse(self, association, crise):
        asso, _, client, _ = association
        asso.echelon_intervention = "COMMUNE"
        asso.commune_code = "75056"
        asso.save()
        reponse = client.post(_url("list"), {"institution": str(asso.id), "crise": str(crise.id)}, format="json")
        assert reponse.status_code == 400
        assert reponse.data["hors_perimetre"] is True

    def test_hors_perimetre_a_titre_exceptionnel_avec_un_motif(self, association, crise, stock, hebergement, mairie):
        """Sylvain, 16/12/2026 : « de manière exceptionnelle on devrait pouvoir proposer son aide
        sur des crises hors périmètre ». Le motif est exigé, tracé, et la commune le voit."""
        asso, _, client, _ = association
        asso.echelon_intervention = "COMMUNE"
        asso.commune_code = "75056"
        asso.save()
        trop_court = client.post(_url("list"), {"institution": str(asso.id), "crise": str(crise.id),
                                                "motif_hors_perimetre": "svp"}, format="json")
        assert trop_court.status_code == 400
        situation = next(c for c in client.get("/api/crises/candidatures/").data["crises"]
                         if c["id"] == str(crise.id))["situation"]
        assert situation["dans_perimetre"] is False
        motif = "Renfort demandé par la coordination départementale"
        r = client.post(_url("list"), {"institution": str(asso.id), "crise": str(crise.id),
                                       "motif_hors_perimetre": motif}, format="json")
        assert r.status_code == 201, r.data
        assert r.data["hors_perimetre"] is True and r.data["motif_hors_perimetre"] == motif
        mobilisation = Mobilisation.objects.get(pk=r.data["id"])
        equipe = Team.objects.create(name="Équipe exceptionnelle", institution=asso)
        equipe.members.set(association[3])
        _post(client, "equipe", mobilisation, {"equipe": str(equipe.id), "chef": str(association[3][0].id)})
        _post(client, "proposer", mobilisation, {"themes": [str(hebergement.id)]})
        mobilisation.refresh_from_db()
        vue = mairie[2].get(f"/api/implications-crises/{mobilisation.implication_id}/").data
        assert vue["hors_perimetre"] is True and vue["motif_hors_perimetre"] == motif

    def test_dans_le_perimetre_rien_ne_change(self, association, crise):
        r = association[2].post(_url("list"), {"institution": str(association[0].id), "crise": str(crise.id)},
                                format="json")
        assert r.status_code == 201 and r.data["hors_perimetre"] is False

    def test_seul_le_bureau_mobilise(self, association, crise):
        benevole = association[3][0]
        reponse = _client(benevole).post(_url("list"), {"institution": str(association[0].id),
                                                         "crise": str(crise.id)}, format="json")
        assert reponse.status_code == 403

    def test_l_appel_est_une_campagne_liee_a_la_crise(self, association, crise):
        asso, _, client, benevoles = association
        data = _post(client, "list", None, {"institution": str(asso.id), "crise": str(crise.id)}, 201)
        debut = datetime.date.today()
        data = _post(client, "appel", data["id"], {"periode_debut": debut.isoformat(),
                                                   "periode_fin": (debut + datetime.timedelta(days=2)).isoformat()})
        mobilisation = Mobilisation.objects.get(pk=data["id"])
        assert mobilisation.campagne.crise_id == crise.id
        assert mobilisation.campagne.motif == "CRISE_EN_COURS"
        assert "bilan" in data
        # Les destinataires sont les bénévoles inscrits (fiches d'offre) : ici, aucun.
        presents = client.get(_url("presents", mobilisation)).data
        assert set(presents) == {"disponibles", "indisponibles", "sans_reponse"}

    def test_rien_n_est_engage_avant_la_proposition(self, association, crise, stock, hebergement):
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        assert mobilisation.statut == "PROPOSEE"
        assert not equipe.assigned_crises.exists()
        depot, vehicule, sacs = stock
        assert stocks.quantite_en_stock(sacs, depot) == Decimal(200)   # réservé, pas sorti
        assert mobilisation.implication.statut == "EN_ATTENTE"
        assert list(mobilisation.implication.equipes_engagees.all()) == [equipe]


@pytest.mark.django_db
class TestAccepterPuisValider:

    def test_l_acceptation_previent_le_bureau_sans_faire_partir(self, association, crise, stock, hebergement, mairie):
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        _accepter(mairie, mobilisation)
        assert mobilisation.statut == "ACCEPTEE"
        assert not equipe.assigned_crises.exists()
        assert any("acceptée" in n.titre for n in Notification.objects.filter(utilisateur=association[1]))

    def test_seul_le_bureau_valide(self, association, crise, stock, hebergement, mairie):
        mobilisation, _ = _preparer(association, crise, stock, hebergement)
        _accepter(mairie, mobilisation)
        reponse = _client(association[3][1]).post(_url("valider", mobilisation), {}, format="json")
        assert reponse.status_code in (403, 404)
        _post(mairie[2], "valider", mobilisation, attendu=403)

    def test_valider_envoie_les_ordres_et_sort_le_materiel(self, association, crise, stock, hebergement, mairie):
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        _accepter(mairie, mobilisation)
        point = PointOperationnel.objects.create(
            nom="Gymnase", crise=crise, type=PointType.objects.create(code="PRM_MOB", libelle="PRM"))
        data = _post(association[2], "valider", mobilisation, {"point": str(point.id)})
        assert data["statut"] == "ENGAGEE"
        assert data["bilan"]["ordres"] == 2
        assert equipe.assigned_crises.filter(pk=crise.pk).exists()
        assert DemandeMobilisation.objects.filter(crise=crise, institution_emettrice=association[0],
                                                  point_operationnel=point).count() == 2
        depot, vehicule, sacs = stock
        assert stocks.quantite_en_stock(sacs, depot) == Decimal(150)
        assert stocks.quantite_en_stock(vehicule, depot) == Decimal(0)


@pytest.mark.django_db
class TestPoolEtRetour:

    @pytest.fixture
    def engagee(self, association, crise, stock, hebergement, mairie):
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        _accepter(mairie, mobilisation)
        _post(association[2], "valider", mobilisation)
        mobilisation.refresh_from_db()
        return mobilisation, equipe

    def test_le_pool_est_a_la_mairie_qui_a_accepte(self, engagee, mairie, autre_mairie, crise):
        pool = mairie[2].get(_url("pool"), {"crise": str(crise.id)}).data
        assert len(pool) == 1 and pool[0]["equipes"][0]["nom"] == "Équipe 1"
        assert pool[0]["equipes"][0]["materiel"][0]["designation"] == "Véhicule tout usage"
        assert pool[0]["materiel_disponible"][0]["designation"] == "Sacs de sable"
        assert autre_mairie[2].get(_url("pool"), {"crise": str(crise.id)}).data == []

    def test_rattacher_garde_le_chef(self, engagee, mairie, association):
        mobilisation, equipe = engagee
        accueil = Team.objects.create(name="Équipe secteur nord", institution=mairie[0])
        _post(mairie[2], "rattacher", mobilisation, {"equipe": str(equipe.id), "accueil": str(accueil.id)})
        equipe.refresh_from_db()
        assert equipe.equipe_parente_id == accueil.id
        assert equipe.leader_id == association[3][0].id
        assert equipe.institution_id == association[0].id

    def test_une_autre_mairie_ne_dispose_de_rien(self, engagee, autre_mairie):
        mobilisation, equipe = engagee
        accueil = Team.objects.create(name="Équipe B", institution=autre_mairie[0])
        _post(autre_mairie[2], "rattacher", mobilisation, {"equipe": str(equipe.id), "accueil": str(accueil.id)},
              attendu=403)

    def test_le_materiel_lie_ne_se_reaffecte_pas(self, engagee, mairie, crise):
        mobilisation, _ = engagee
        point = PointOperationnel.objects.create(
            nom="Digue", crise=crise, type=PointType.objects.create(code="DIG_MOB", libelle="Digue"))
        vehicule = mobilisation.materiel.get(equipe__isnull=False)
        sacs = mobilisation.materiel.get(equipe__isnull=True)
        _post(mairie[2], "affecter-materiel", mobilisation, {"ligne": str(vehicule.id), "point": str(point.id)},
              attendu=400)
        _post(mairie[2], "affecter-materiel", mobilisation, {"ligne": str(sacs.id), "point": str(point.id)})
        sacs.refresh_from_db()
        assert sacs.affecte_point_id == point.id

    def test_envoyer_une_equipe_en_mission(self, engagee, mairie):
        mobilisation, equipe = engagee
        _post(mairie[2], "mission", mobilisation, {"equipe": str(equipe.id), "titre": "Évacuer le quartier bas"})
        equipe.refresh_from_db()
        assert equipe.mission_active_id is not None

    def test_demobiliser_rend_tout(self, engagee, mairie, association, crise, stock):
        mobilisation, equipe = engagee
        accueil = Team.objects.create(name="Équipe secteur sud", institution=mairie[0])
        _post(mairie[2], "rattacher", mobilisation, {"equipe": str(equipe.id), "accueil": str(accueil.id)})
        data = _post(association[2], "demobiliser", mobilisation)
        assert data["statut"] == "DEMOBILISEE"
        equipe.refresh_from_db()
        assert equipe.equipe_parente_id is None
        assert not equipe.assigned_crises.filter(pk=crise.pk).exists()
        assert equipe.actif is False                     # équipe de mission archivée au retour
        assert not DemandeMobilisation.objects.filter(crise=crise, statut="ACTIVE").exists()
        depot, vehicule, sacs = stock
        assert stocks.quantite_en_stock(sacs, depot) == Decimal(200)
        assert stocks.quantite_en_stock(vehicule, depot) == Decimal(1)


@pytest.mark.django_db
class TestCommeSesEquipes:
    """Sylvain, 15/12/2026 : « ses équipes doivent avoir les mêmes possibilités que toutes les
    autres, avec un hébergement d'équipe si nécessaire ». La mairie qui a accepté l'association
    en dispose comme des siennes pour le travail de terrain ; la composition reste à l'asso."""

    @pytest.fixture
    def engagee(self, association, crise, stock, hebergement, mairie):
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        _accepter(mairie, mobilisation)
        _post(association[2], "valider", mobilisation)
        return mobilisation, equipe

    def _point(self, crise, code="HEB_MOB"):
        return PointOperationnel.objects.create(
            nom="Gymnase", crise=crise, type=PointType.objects.create(code=code, libelle="Hébergement"))

    def test_mission_et_point_comme_une_equipe_de_la_mairie(self, engagee, mairie, crise):
        _, equipe = engagee
        client = mairie[2]
        r = client.post(f"/api/teams/{equipe.id}/definir-mission/", {"titre": "Distribution d'eau"}, format="json")
        assert r.status_code == 200, r.data
        point = self._point(crise)
        r = client.post(f"/api/teams/{equipe.id}/lier-point/", {"point_id": str(point.id)}, format="json")
        assert r.status_code == 200, r.data
        point.refresh_from_db()
        assert point.equipe_id == equipe.id

    def test_visible_dans_la_liste_et_les_ressources_mobilisees(self, engagee, mairie):
        _, equipe = engagee
        client = mairie[2]
        ids = {t["id"] for t in client.get("/api/teams/").data}
        assert str(equipe.id) in ids
        ligne = next(t for t in client.get("/api/teams/").data if t["id"] == str(equipe.id))
        assert ligne["peut_gerer"] is True and ligne["peut_administrer"] is False
        r = client.get("/api/teams/ressources-mobilisees/")
        assert r.status_code == 200
        assert str(equipe.id) in str(r.data)

    def test_la_composition_reste_a_l_association(self, engagee, mairie, create_user):
        _, equipe = engagee
        autre = create_user(username="intrus@mobil.fr", email="intrus@mobil.fr")
        r = mairie[2].post(f"/api/teams/{equipe.id}/ajouter-membres/", {"user_ids": [str(autre.id)]}, format="json")
        assert r.status_code in (400, 403)
        assert not equipe.members.filter(pk=autre.pk).exists()

    def test_une_autre_mairie_ne_peut_rien(self, engagee, autre_mairie):
        _, equipe = engagee
        r = autre_mairie[2].post(f"/api/teams/{equipe.id}/definir-mission/", {"titre": "X"}, format="json")
        assert r.status_code in (403, 404)

    def test_rien_avant_l_ordre_de_depart(self, association, crise, stock, hebergement, mairie):
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        _accepter(mairie, mobilisation)
        r = mairie[2].post(f"/api/teams/{equipe.id}/definir-mission/", {"titre": "Trop tôt"}, format="json")
        assert r.status_code in (403, 404)


@pytest.mark.django_db
class TestLeBureauSuffit:
    """Décision du 16/12/2026 (option A) : un membre du bureau dont le compte est un simple
    compte bénévole gère son association (Membres, Mobilisations) sans compte institutionnel."""

    def test_le_profil_le_dit(self, association):
        from core.serializers import UserSerializer
        _, president, _, benevoles = association
        assert UserSerializer(president).data["bureau_association"] is True
        assert UserSerializer(benevoles[0]).data["bureau_association"] is False

    def test_les_crises_ou_se_proposer(self, association, crise):
        r = association[2].get("/api/crises/candidatures/")
        assert r.status_code == 200, r.data

    def test_un_simple_membre_n_a_rien(self, association):
        client = _client(association[3][0])
        assert client.get("/api/crises/candidatures/").status_code == 403
        assert client.get("/api/teams/").status_code == 403

    def test_ses_equipes_et_ses_liens_d_invitation(self, association):
        asso, president, client, _ = association
        equipe = Team.objects.create(name="Équipe du bureau", institution=asso)
        r = client.get("/api/teams/")
        assert r.status_code == 200
        assert str(equipe.id) in {t["id"] for t in r.data}
        assert client.get("/api/invitations-association/").status_code == 200

    def test_inviter_un_membre_cree_un_compte_simple(self, association):
        from core.models import User
        from core.crypto_fields import blind_index
        asso, _, client, _ = association
        r = client.post("/api/contacts-institutions/inviter/",
                        {"institution": str(asso.id), "email": "nouveau@mobil.fr"}, format="json")
        assert r.status_code in (200, 201), r.data
        nouveau = User.objects.get(email_bidx=blind_index("nouveau@mobil.fr"))
        assert nouveau.type == "UTIL_SIMPLE"

    def test_pas_d_invitation_chez_une_autre(self, association, mairie):
        r = association[2].post("/api/contacts-institutions/inviter/",
                                {"institution": str(mairie[0].id), "email": "x@mobil.fr"}, format="json")
        assert r.status_code == 403

    def test_le_bureau_classe_un_titre_et_dit_ce_qu_il_vaut(self, association):
        """Depuis l'onglet Catalogue de la page Membres, avec un compte simple (16/12/2026)."""
        from core.models import Qualification
        pse2 = Qualification.objects.create(nom="M-PSE2")
        pse1 = Qualification.objects.create(nom="M-PSE1")
        client = association[2]
        r = client.patch(f"/api/qualifications/{pse2.id}/", {"categorie_piece": "SECOURISME"}, format="json")
        assert r.status_code == 200, r.data
        r = client.patch(f"/api/qualifications/{pse2.id}/", {"inclut": [str(pse1.id)]}, format="json")
        assert r.status_code == 200, r.data
        assert list(pse2.inclut.all()) == [pse1]
        assert client.patch(f"/api/qualifications/{pse2.id}/", {"nom": "Autre"}, format="json").status_code == 403


@pytest.mark.django_db
class TestVehiculesDuParc:
    """Un véhicule du parc part avec une équipe (16/12/2026) : équipage signalé, engagé au
    départ, libéré au retour, jamais sur deux mobilisations à la fois."""

    @pytest.fixture
    def vpsp(self, association):
        from core.models import ModeleVehicule, Qualification, Vehicule
        permis = Qualification.objects.create(nom="V-Permis B")
        modele = ModeleVehicule.objects.create(institution=association[0], nom="VPSP", environment="PROD")
        modele.equipage.create(role="Conducteur", nombre=1).qualifications.set([permis])
        vehicule = Vehicule.objects.create(institution=association[0], modele=modele, indicatif="VPSP 1",
                                           environment="PROD")
        return vehicule, permis

    def test_l_equipage_manquant_est_signale(self, association, crise, stock, hebergement, vpsp):
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        data = _post(association[2], "vehicule", mobilisation, {"vehicule": str(vpsp[0].id), "equipe": str(equipe.id)})
        assert data["equipage_manquant"] == [{"role": "Conducteur", "qualifications": ["V-Permis B"], "manque": 1}]
        from core.models import QualificationMembre
        QualificationMembre.objects.create(utilisateur=association[3][0], qualification=vpsp[1], statut="VERIFIEE",
                                           environment="PROD")
        lu = association[2].get(_url("detail", mobilisation)).data
        assert lu["vehicules"][0]["equipage_manquant"] == []
        assert any(l["unite"] == "véhicule" for l in Mobilisation.objects.get(pk=mobilisation.pk).implication.materiel_engage)

    def test_engage_au_depart_libre_au_retour(self, association, crise, stock, hebergement, mairie, vpsp):
        from core.models import IndisponibiliteVehicule
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        _post(association[2], "vehicule", mobilisation, {"vehicule": str(vpsp[0].id), "equipe": str(equipe.id)})
        _accepter(mairie, mobilisation)
        _post(association[2], "valider", mobilisation)
        engagement = IndisponibiliteVehicule.objects.get(vehicule=vpsp[0])
        assert engagement.motif == "ENGAGE" and engagement.fin is None
        pool = mairie[2].get(_url("pool"), {"crise": str(crise.id)}).data
        assert pool[0]["equipes"][0]["vehicules"] == [{"indicatif": "VPSP 1", "modele": "VPSP"}]
        _post(association[2], "demobiliser", mobilisation)
        engagement.refresh_from_db()
        assert engagement.fin is not None

    def test_pas_sur_deux_mobilisations(self, association, crise, stock, hebergement, vpsp):
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        _post(association[2], "vehicule", mobilisation, {"vehicule": str(vpsp[0].id), "equipe": str(equipe.id)})
        autre_crise = Crisis.objects.create(name="Autre", type="INONDATION", location="POINT (-3.8 48.2)",
                                            zone_communes=[A])
        autre = _post(association[2], "list", None, {"institution": str(association[0].id),
                                                      "crise": str(autre_crise.id)}, 201)
        equipe2 = Team.objects.create(name="Équipe 2", institution=association[0])
        equipe2.members.set(association[3][:1])
        _post(association[2], "equipe", autre["id"], {"equipe": str(equipe2.id)})
        equipe2 = Mobilisation.objects.get(pk=autre["id"]).equipes.get()
        _post(association[2], "vehicule", autre["id"], {"vehicule": str(vpsp[0].id), "equipe": str(equipe2.id)}, 400)



@pytest.mark.django_db
class TestEquipesDeMission:
    """Les équipes de mission ne sont pas les équipes permanentes de l'association (16/12/2026)."""

    def _mobilisation(self, association, crise):
        data = _post(association[2], "list", None, {"institution": str(association[0].id), "crise": str(crise.id)}, 201)
        return Mobilisation.objects.get(pk=data["id"])

    def test_l_equipe_permanente_ne_change_pas(self, association, crise):
        asso, president, client, benevoles = association
        permanente = Team.objects.create(name="Secours A", institution=asso)
        permanente.members.set(benevoles[:2])
        mobilisation = self._mobilisation(association, crise)
        _post(client, "equipe", mobilisation, {"equipe": str(permanente.id), "chef": str(benevoles[1].id)})
        mission = mobilisation.equipes.get()
        assert mission.pk != permanente.pk and mission.mobilisation == mobilisation
        assert set(mission.members.all()) == set(benevoles[:2]) and mission.leader == benevoles[1]
        permanente.refresh_from_db()
        assert permanente.leader is None and permanente.mobilisation is None
        assert not permanente.assigned_crises.exists()

    def test_composer_depuis_une_equipe_en_ajustant(self, association, crise):
        asso, president, client, benevoles = association
        permanente = Team.objects.create(name="Secours A", institution=asso, color="#ff0000")
        permanente.members.set(benevoles[:2])
        mobilisation = self._mobilisation(association, crise)
        _post(client, "composer", mobilisation, {"depuis": str(permanente.id), "nom": "",
                                                  "membres": [str(benevoles[0].id), str(president.id)]})
        mission = mobilisation.equipes.get()
        assert mission.name == "Secours A" and mission.color == "#ff0000"
        assert set(mission.members.all()) == {benevoles[0], president}
        assert set(permanente.members.all()) == set(benevoles[:2])

    def test_une_personne_dans_une_seule_equipe_de_mission(self, association, crise):
        _, president, client, benevoles = association
        mobilisation = self._mobilisation(association, crise)
        _post(client, "composer", mobilisation, {"nom": "Binôme 1", "membres": [str(benevoles[0].id), str(benevoles[1].id)]})
        refus = _post(client, "composer", mobilisation, {"nom": "Binôme 2", "membres": [str(benevoles[1].id)]}, 400)
        assert "Déjà dans une autre équipe" in refus["error"]
        _post(client, "composer", mobilisation, {"nom": "Binôme 2", "membres": [str(president.id)]})
        binome2 = mobilisation.equipes.get(name="Binôme 2")
        r = client.post(f"/api/teams/{binome2.id}/ajouter-membres/", {"utilisateurs": [str(benevoles[0].id)]}, format="json")
        assert r.status_code == 400 and "Déjà dans une autre équipe" in r.data["error"]

    def test_hors_association_refuse(self, association, crise, create_user):
        _, _, client, _ = association
        etranger = create_user(username="x@mission.fr", email="x@mission.fr", type="UTIL_SIMPLE")
        mobilisation = self._mobilisation(association, crise)
        refus = _post(client, "composer", mobilisation, {"nom": "B", "membres": [str(etranger.id)]}, 400)
        assert "Pas membres" in refus["error"]

    def test_retiree_avant_le_depart_elle_disparait(self, association, crise):
        _, _, client, benevoles = association
        mobilisation = self._mobilisation(association, crise)
        _post(client, "composer", mobilisation, {"nom": "B", "membres": [str(benevoles[0].id)]})
        mission = mobilisation.equipes.get()
        _post(client, "retirer-equipe", mobilisation, {"equipe": str(mission.id)})
        assert not Team.objects.filter(pk=mission.pk).exists()

    def test_annulee_elle_est_archivee(self, association, crise):
        _, _, client, benevoles = association
        mobilisation = self._mobilisation(association, crise)
        _post(client, "composer", mobilisation, {"nom": "B", "membres": [str(benevoles[0].id)]})
        mission = mobilisation.equipes.get()
        _post(client, "annuler", mobilisation)
        mission.refresh_from_db()
        assert mission.actif is False and mission.mobilisation == mobilisation


@pytest.mark.django_db
class TestPCEtAppareils:
    """Équipe au poste de commandement, appareils suivis à l'unité (16/12/2026)."""

    def test_equipe_au_pc(self, association, crise):
        _, president, client, benevoles = association
        data = _post(client, "list", None, {"institution": str(association[0].id), "crise": str(crise.id)}, 201)
        m = Mobilisation.objects.get(pk=data["id"])
        r = _post(client, "composer", m, {"nom": "Liaison PC", "nature": "PC", "membres": [str(president.id)]})
        assert r["equipes"][0]["nature"] == "PC"
        refus = _post(client, "composer", m, {"nom": "Terrain", "membres": [str(president.id), str(benevoles[0].id)]}, 400)
        assert "Déjà dans une autre équipe" in refus["error"]

    def test_une_radio_part_avec_une_seule_equipe_et_se_pointe_au_retour(self, association, crise, stock, hebergement, mairie):
        from core.models import AppareilStock
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        client = association[2]
        radio = AppareilStock.objects.create(institution=association[0], designation="Radio VHF", numero="12")
        _post(client, "appareil", mobilisation, {"appareil": str(radio.id), "equipe": str(equipe.id)})
        assert _post(client, "appareil", mobilisation, {"appareil": str(radio.id)}, 400)["error"].startswith("Radio VHF 12")
        dispo = client.get(_url("appareils-disponibles", mobilisation)).data
        assert [a["pris"] for a in dispo] == [True]
        _accepter(mairie, mobilisation)
        _post(client, "valider", mobilisation)
        _post(client, "demobiliser", mobilisation)
        ligne = Mobilisation.objects.get(pk=mobilisation.pk).appareils.get()
        assert ligne.rendu_le is None                         # pas pointée : toujours dehors
        _post(client, "pointer-appareil", mobilisation, {"ligne": str(ligne.id), "retour": "HS"})
        radio.refresh_from_db()
        assert radio.etat == "EN_PANNE"


@pytest.mark.django_db
class TestDeplacerAuPC:

    def test_un_equipier_appele_au_pc_quitte_son_equipe_et_la_carte_le_dit(self, association, crise, stock, hebergement, mairie):
        from core.models import DernierePositionUtilisateur
        from django.contrib.gis.geos import Point
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        client, president, benevoles = association[2], association[1], association[3]
        _post(client, "composer", mobilisation, {"nom": "Liaison PC", "nature": "PC", "membres": [str(president.id)]})
        pc = mobilisation.equipes.get(nature_mission="PC")
        _accepter(mairie, mobilisation)
        _post(client, "valider", mobilisation)
        _post(client, "deplacer-membre", mobilisation, {"membre": str(benevoles[0].id), "vers": str(pc.id)})
        equipe.refresh_from_db()
        assert benevoles[0] not in equipe.members.all() and equipe.leader is None
        assert benevoles[0] in pc.members.all() and benevoles[1] in equipe.members.all()
        DernierePositionUtilisateur.objects.create(utilisateur=benevoles[0], location=Point(-3.8, 48.2))
        DernierePositionUtilisateur.objects.create(utilisateur=benevoles[1], location=Point(-3.7, 48.3))
        from core.serializers import DernierePositionUtilisateurSerializer
        lignes = {str(p.utilisateur_id): DernierePositionUtilisateurSerializer(p).data
                  for p in DernierePositionUtilisateur.objects.all()}
        assert lignes[str(benevoles[0].id)]["au_pc"] is True and lignes[str(benevoles[0].id)]["team_noms"][0].endswith("(PC)")
        assert lignes[str(benevoles[1].id)]["au_pc"] is False
