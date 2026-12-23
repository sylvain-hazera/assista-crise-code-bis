"""L'accès institutionnel limité (22/12/2026, core/acces_limite.py).

Une entreprise ou une association non agréée garde un compte d'institution, mais ne déclare pas
de crise et ne lit ni demandes, ni dossiers, ni personnes tant que personne ne lui a ouvert :
une commune qui accepte son aide, la collectivité qui lui confie un point, l'administrateur."""
import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core import acces_limite
from core.acces_limite import Domaine, Famille
from core.models import (
    ContactInstitution, Crisis, ImplicationInstitution, Institution, InstitutionType, OuvertureAcces,
    PointOperationnel, PointType, Team,
)


def _type(code, public=False):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code, "est_public": public})
    return t


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def monde(db, create_user):
    def compte(nom, type_, institution, principal=False):
        u = create_user(username=f"{nom}@test.fr", email=f"{nom}@test.fr", type=type_)
        u.institution = institution
        u.save()
        ContactInstitution.objects.create(institution=institution, utilisateur=u, actif=True,
                                          contact_principal=principal)
        return u

    m = {}
    m["mairie_inst"] = Institution.objects.create(nom="Mairie", type=_type("MAIRIE"), commune_code="29027")
    m["entreprise_inst"] = Institution.objects.create(nom="Traiteur du coin", type=_type("entreprise"),
                                                      commune_code="29027")
    m["aasc_inst"] = Institution.objects.create(nom="Secouristes", type=_type("aasc"), commune_code="29027")
    m["maire"] = compte("maire", "AUT_LOCALE", m["mairie_inst"], principal=True)
    m["agent"] = compte("agent", "AUT_LOCALE", m["mairie_inst"])
    m["patron"] = compte("patron", "AUT_LOCALE", m["entreprise_inst"], principal=True)
    m["secouriste"] = compte("secouriste", "SECOURS", m["aasc_inst"])
    m["admin"] = create_user(username="admin@test.fr", email="admin@test.fr", type="ADMIN")
    m["crise"] = Crisis.objects.create(name="Crue", type="INONDATION", location="POINT (-3.8 48.18)",
                                       zone_communes=["29027"], author=m["maire"])
    equipe = Team.objects.create(name="Accueil", institution=m["mairie_inst"], environment="PROD")
    ptype, _ = PointType.objects.get_or_create(code="CENTRE_ACCUEIL", defaults={"libelle": "Centre d'accueil"})
    m["point"] = PointOperationnel.objects.create(nom="Gymnase", type=ptype, crise=m["crise"], equipe=equipe,
                                                  location="POINT (-3.8 48.18)")
    return m


CRISE = {"name": "Feu", "type": "INCENDIE", "location": "POINT (-3.8 48.18)"}


@pytest.mark.django_db
def test_les_familles(monde):
    assert acces_limite.famille_de(monde["mairie_inst"]) == Famille.PUBLIQUE
    assert acces_limite.famille_de(monde["aasc_inst"]) == Famille.AGREEE
    assert acces_limite.famille_de(monde["entreprise_inst"]) == Famille.LIMITEE
    # Une association rangée sous une association agréée n'est pas agréée pour autant.
    fille = Institution.objects.create(nom="Amicale", type=_type("association"), institution_parente=monde["aasc_inst"])
    assert acces_limite.famille_de(fille) == Famille.LIMITEE


@pytest.mark.django_db
def test_une_entreprise_ne_declare_pas_de_crise(monde):
    r = _client(monde["patron"]).post("/api/crises/", CRISE, format="json")
    assert r.status_code == 403 and "accès limité" in str(r.data)
    # Les autres familles gardent leurs règles.
    assert _client(monde["secouriste"]).post("/api/crises/", CRISE, format="json").status_code == 201
    assert _client(monde["maire"]).post("/api/crises/", CRISE, format="json").status_code == 201


@pytest.mark.django_db
def test_l_administrateur_ouvre_un_domaine_entier(monde):
    assert _client(monde["maire"]).post("/api/acces-limite/ouvertures/", {
        "institution": str(monde["entreprise_inst"].id), "domaine": "DECLARER_CRISE",
        "motif": "Exploitant du barrage, convention 2026"}, format="json").status_code == 403
    r = _client(monde["admin"]).post("/api/acces-limite/ouvertures/", {
        "institution": str(monde["entreprise_inst"].id), "domaine": "DECLARER_CRISE",
        "motif": "Exploitant du barrage, convention 2026"}, format="json")
    assert r.status_code == 201, r.data
    assert _client(monde["patron"]).post("/api/crises/", CRISE, format="json").status_code == 201
    # Retirée : refermé.
    assert _client(monde["admin"]).post(f"/api/acces-limite/ouvertures/{r.data['id']}/retirer/").status_code == 200
    assert _client(monde["patron"]).post("/api/crises/", CRISE, format="json").status_code == 403


@pytest.mark.django_db
def test_les_demandes_s_ouvrent_quand_la_commune_accepte_l_aide(monde):
    c = _client(monde["patron"])
    assert c.get("/api/demandes/vue_mairie/").status_code == 403
    assert Domaine.DEMANDES.value in c.get("/api/acces-limite/").data["domaines_fermes"]
    ImplicationInstitution.objects.create(crise=monde["crise"], institution=monde["entreprise_inst"],
                                          type_implication="ACTEUR", statut="VALIDEE", actif=True)
    c = _client(monde["patron"])
    assert c.get("/api/demandes/vue_mairie/").status_code != 403
    assert Domaine.DEMANDES.value not in c.get("/api/acces-limite/").data["domaines_fermes"]


@pytest.mark.django_db
def test_le_responsable_de_la_collectivite_ouvre_un_point_precis(monde):
    from core.permissions import _peut_gerer_stock_point
    from rest_framework.request import Request
    from rest_framework.test import APIRequestFactory

    def peut(user):
        r = Request(APIRequestFactory().get("/"))
        r.user = user
        return _peut_gerer_stock_point(r, monde["point"])

    assert peut(monde["patron"]) is False
    corps = {"institution": str(monde["entreprise_inst"].id), "domaine": "POINT", "point": str(monde["point"].id),
             "motif": "Restauration du centre, marché 2026-14"}
    # Un simple agent de la mairie ne l'ouvre pas ; son responsable, oui.
    assert _client(monde["agent"]).post("/api/acces-limite/ouvertures/", corps, format="json").status_code == 403
    r = _client(monde["maire"]).post("/api/acces-limite/ouvertures/", corps, format="json")
    assert r.status_code == 201, r.data
    assert r.data["accordee_au_nom_de"] == "Mairie"
    assert peut(monde["patron"]) is True
    # Le point ouvert n'ouvre que lui : toujours pas de crise à déclarer, ni de demandes.
    assert _client(monde["patron"]).post("/api/crises/", CRISE, format="json").status_code == 403
    assert _client(monde["patron"]).get("/api/demandes/vue_mairie/").status_code == 403
    # La structure voit ce qu'on lui a ouvert, la mairie ce qu'elle a accordé.
    assert len(_client(monde["patron"]).get("/api/acces-limite/ouvertures/").data) == 1
    assert _client(monde["maire"]).post(f"/api/acces-limite/ouvertures/{r.data['id']}/retirer/").status_code == 200
    assert peut(monde["patron"]) is False


@pytest.mark.django_db
def test_on_n_ouvre_rien_a_qui_n_est_pas_limite_ni_ce_qui_ne_s_ouvre_pas(monde):
    a = _client(monde["admin"])
    assert a.post("/api/acces-limite/ouvertures/", {
        "institution": str(monde["aasc_inst"].id), "domaine": "DECLARER_CRISE",
        "motif": "Sans objet pour une AASC"}, format="json").status_code == 400
    for domaine in ("PCS", "REGISTRE", "SA_STRUCTURE"):
        assert a.post("/api/acces-limite/ouvertures/", {
            "institution": str(monde["entreprise_inst"].id), "domaine": domaine,
            "motif": "Ne s'ouvre pas sur accord"}, format="json").status_code == 400
    assert OuvertureAcces.objects.count() == 0


@pytest.mark.django_db
def test_le_profil_dit_ce_qui_est_ferme(monde):
    fermes = _client(monde["patron"]).get(reverse("auth_me")).data["acces_limite"]
    assert set(fermes) >= {"DECLARER_CRISE", "DEMANDES", "DOSSIERS", "PERSONNES", "PCS", "REGISTRE"}
    assert _client(monde["maire"]).get(reverse("auth_me")).data["acces_limite"] == []


@pytest.mark.django_db
def test_le_formulaire_ne_propose_que_ce_qu_on_peut_ouvrir(monde):
    """Le responsable de la mairie voit les structures limitées et les points que sa mairie
    tient ; l'agent sans responsabilité et l'entreprise elle-même ne voient rien à ouvrir."""
    autre = Institution.objects.create(nom="Mairie d'à côté", type=_type("MAIRIE"), commune_code="29036")
    ptype = PointType.objects.get(code="CENTRE_ACCUEIL")
    PointOperationnel.objects.create(
        nom="Salle des voisins", type=ptype, crise=monde["crise"], location="POINT (-3.7 48.2)",
        equipe=Team.objects.create(name="Voisins", institution=autre, environment="PROD"))

    choix = _client(monde["maire"]).get("/api/acces-limite/choix/").data
    assert [s["nom"] for s in choix["structures"]] == ["Traiteur du coin"]
    assert [p["nom"] for p in choix["points"]] == ["Gymnase"]
    for qui in ("agent", "patron"):
        assert _client(monde[qui]).get("/api/acces-limite/choix/").data == {"structures": [], "points": []}
    tout = _client(monde["admin"]).get("/api/acces-limite/choix/").data
    assert {p["nom"] for p in tout["points"]} == {"Gymnase", "Salle des voisins"}
