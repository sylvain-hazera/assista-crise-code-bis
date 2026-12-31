"""Le circuit d'une association sur une crise, joué avec des comptes simples (31/12/2026)."""
import pytest
from django.contrib.gis.geos import Point
from rest_framework.test import APIClient

from core.models import (
    ContactInstitution, Crisis, Dossier, EngagementRessource, ImplicationInstitution, Institution,
    InstitutionType, Mission, Notification, Offer, OfferType, Request, RequestType, StatutImplication, Team,
    TypeImplication, User,
)

PROD = {"HTTP_X_ENVIRONMENT": "PROD"}


def _client(user=None):
    c = APIClient()
    if user:
        c.force_authenticate(user=user)
    return c


def _compte(nom, type_compte="UTIL_SIMPLE", institution=None, bureau=False):
    u = User.objects.create_user(username=f"{nom}@t.test", email=f"{nom}@t.test", password="x", type=type_compte,
                                 institution=institution)
    if institution:
        ContactInstitution.objects.create(institution=institution, utilisateur=u, actif=True,
                                          membre_bureau=bureau, environment="PROD")
    return u


def _institution(nom, code):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})
    return Institution.objects.create(nom=nom, type=t, commune_code="33318", departement_code="33", environment="PROD")


def _recue(personne, titre):
    """La notification reçue. Le titre est chiffré : on compare en Python."""
    return next((n for n in Notification.objects.filter(utilisateur=personne) if n.titre.startswith(titre)), None)


@pytest.fixture
def monde(db):
    mairie, asso, btp = _institution("Mairie", "MAIRIE"), _institution("PC33", "AASC"), _institution("Btp", "ENTREPRISE")
    maire = _compte("maire", "AUT_LOCALE", mairie)
    president, membre = _compte("president", institution=asso, bureau=True), _compte("membre", institution=asso)
    crise = Crisis.objects.create(name="Crue", type="INONDATION", location=Point(-0.63, 44.8, srid=4326),
                                  zone_communes=["33318"], environment="PROD")
    commun = dict(crise=crise, type_implication=TypeImplication.ACTEUR, statut=StatutImplication.VALIDEE,
                  actif=True, environment="PROD")
    ImplicationInstitution.objects.create(institution=mairie, responsable=maire, **commun)
    engagement = ImplicationInstitution.objects.create(institution=asso, communes=["33318"], **commun)
    equipe = Team.objects.create(name="Eq", institution=mairie, environment="PROD")
    equipe.members.add(membre)
    return dict(mairie=mairie, asso=asso, maire=maire, president=president, membre=membre, crise=crise,
                engagement=engagement, equipe=equipe, btp=_compte("btp", "AUT_LOCALE", btp), citoyen=_compte("citoyen"))


def test_un_equipier_fait_avancer_sa_mission_et_rien_d_autre(monde):
    mission = Mission.objects.create(titre="Digue", crise=monde["crise"], institution=monde["mairie"], environment="PROD")
    mission.equipes.add(monde["equipe"])
    url, c = f"/api/missions/{mission.id}/", _client(monde["membre"])
    assert c.patch(url, {"statut": "EN_COURS"}, format="json", **PROD).status_code == 200
    assert c.patch(url, {"titre": "Autre"}, format="json", **PROD).status_code == 403
    assert _client(monde["citoyen"]).patch(url, {"statut": "EN_COURS"}, format="json", **PROD).status_code in (403, 404)


def test_un_simple_membre_n_engage_pas_son_association(monde):
    url, c = f"/api/implications-crises/{monde['engagement'].id}/", _client(monde["membre"])
    assert c.patch(url, {"responsable": str(monde["membre"].id)}, format="json", **PROD).status_code == 403
    assert c.delete(url, **PROD).status_code == 403
    bureau = _client(monde["president"])
    exterieur = {"responsable": str(monde["citoyen"].id)}
    assert bureau.patch(url, exterieur, format="json", **PROD).status_code == 400
    assert bureau.delete(url, **PROD).status_code == 204
    assert _recue(monde["maire"], "Renfort retiré")


@pytest.mark.parametrize("reponse,reste", [("decliner", False), ("confirmer", True)])
def test_qui_decline_quitte_l_equipe(monde, reponse, reste):
    genre, _ = OfferType.objects.get_or_create(type="Aide")
    offre = Offer.objects.create(title="Bras", offer_type=genre, author=monde["citoyen"], crisis=monde["crise"],
                                 status="INDISPONIBLE", environment="PROD")
    monde["equipe"].assigned_offers.add(offre)
    monde["equipe"].members.add(monde["citoyen"])
    EngagementRessource.objects.create(offer=offre, team=monde["equipe"], token_confirmation="jeton", environment="PROD")
    from django.urls import reverse
    r = _client().post(reverse("engagement_ressource_public", args=["jeton"]), {"action": reponse}, format="json", **PROD)
    assert r.status_code == 200, r.data
    offre.refresh_from_db()
    assert monde["equipe"].members.filter(pk=monde["citoyen"].pk).exists() is reste
    assert (offre.status == "INDISPONIBLE") is reste
    assert _recue(monde["maire"], "Eq : une ressource")


def test_l_equipe_apprend_le_dossier_qu_on_lui_confie(monde):
    genre, _ = RequestType.objects.get_or_create(type="Pompage")
    demande = Request.objects.create(title="Cave", request_type=genre, crisis=monde["crise"], commune_code="33318",
                                     location=Point(-0.63, 44.8, srid=4326), environment="PROD")
    dossier = Dossier.objects.create(numero="DOS-1", crise=monde["crise"], demande=demande, titre="Cave",
                                     environment="PROD")
    url = f"/api/dossiers/{dossier.id}/"
    r = _client(monde["maire"]).post(url + "affecter-equipe/", {"equipe": str(monde["equipe"].id)}, format="json", **PROD)
    assert r.status_code == 200, r.data
    assert "Cave" not in _recue(monde["membre"], "Nouveau dossier pour votre équipe").message


def test_la_fiche_d_equipe_n_est_pas_publique(monde):
    url = f"/api/teams/{monde['equipe'].id}/"
    for refuse in (monde["citoyen"], monde["btp"]):
        assert _client(refuse).get(url, **PROD).status_code == 404
    for admis in (monde["membre"], monde["maire"]):
        assert _client(admis).get(url, **PROD).status_code == 200


def test_une_entreprise_ne_suit_pas_les_intervenants(monde):
    _client(monde["membre"]).post("/api/ma-position/", {"latitude": 44.8, "longitude": -0.63}, format="json", **PROD)
    lire = lambda u: _client(u).get("/api/positions-equipes/", **PROD).data
    assert len(lire(monde["maire"])) == 1 and len(lire(monde["btp"])) == 0
