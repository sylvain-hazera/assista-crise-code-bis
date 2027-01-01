"""Un dépôt d'habitant atteint les bonnes personnes, et elles seules (31/12/2026)."""
import datetime
import sys
from unittest.mock import patch

import pytest
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.test import RequestFactory
from django.utils import timezone
from django.views.debug import ExceptionReporter
from rest_framework.test import APIClient

from core.models import (
    Commune, ContactInstitution, Crisis, DisponibiliteOffre, Dossier, ImplicationInstitution,
    Information, InformationType, Institution, InstitutionType, Notification, Offer, OfferType,
    Request, RequestType, StatutImplication, TypeImplication, User,
)

PROD = {"HTTP_X_ENVIRONMENT": "PROD"}


def _client(user=None):
    c = APIClient()
    if user:
        c.force_authenticate(user=user)
    return c


def _structure(nom, code_type, commune="33318", type_compte="AUT_LOCALE"):
    t, _ = InstitutionType.objects.get_or_create(code=code_type, defaults={"libelle": code_type})
    inst = Institution.objects.create(nom=nom, type=t, commune_code=commune, departement_code="33",
                                      environment="PROD")
    email = f"{nom.lower().replace(' ', '.')}@essai.test"
    u = User.objects.create_user(username=email, email=email, password="x", type=type_compte, institution=inst)
    ContactInstitution.objects.create(institution=inst, utilisateur=u, actif=True, membre_bureau=True,
                                      environment="PROD")
    return inst, u


@pytest.fixture
def monde(db):
    cache.clear()
    for code, nom in (("33318", "Pessac"), ("33281", "Merignac")):
        Commune.objects.update_or_create(code=code, defaults=dict(
            nom=nom, departement_code="33", epci_code="243300316", region_code="75"))
    mairie, maire = _structure("Mairie Pessac", "MAIRIE")
    _, btp = _structure("Btp", "ENTREPRISE")
    _, voisine = _structure("Mairie Merignac", "MAIRIE", "33281")
    crise = Crisis.objects.create(name="Crue", type="INONDATION", location=Point(-0.63, 44.8, srid=4326),
                                  zone_communes=["33318"], environment="PROD")
    ImplicationInstitution.objects.create(
        crise=crise, institution=mairie, type_implication=TypeImplication.ACTEUR,
        statut=StatutImplication.VALIDEE, responsable=maire, actif=True, environment="PROD")
    auteur = User.objects.create_user(username="b@essai.test", email="b@essai.test", password="x", type="UTIL_SIMPLE")
    genre, _ = OfferType.objects.get_or_create(type="Hebergement")
    offre = Offer.objects.create(title="Chambre", offer_type=genre, crisis=crise, author=auteur, commune_code="33318",
                                 environment="PROD", location=Point(-0.63, 44.8, srid=4326))
    return dict(maire=maire, btp=btp, voisine=voisine, crise=crise, auteur=auteur, offre=offre)


def _deposer_info(monde, **plus):
    t, _ = InformationType.objects.get_or_create(type="Danger")
    return _client().post("/api/informations/", {
        "title": "Mur effondre", "crisis": str(monde["crise"].id), "information_type": str(t.id),
        "commune_code": "33318", "location": '{"type":"Point","coordinates":[-0.63,44.8]}',
        "first_name_information": "Jean", "last_name_information": "D", "email_information": "j@essai.test",
        "phone_information": "0611223344", **plus}, format="json", **PROD)


def test_sans_regulateur_le_responsable_est_prevenu(monde):
    r = _deposer_info(monde)
    assert r.status_code == 201, r.data
    dossier = Dossier.objects.get(information_id=r.data["id"])
    assert Notification.objects.filter(dossier=dossier, utilisateur=monde["maire"]).count() == 1
    assert not Notification.objects.filter(utilisateur__in=[monde["btp"], monde["voisine"]]).exists()


def test_une_demande_avec_commune_porte_son_departement(monde):
    t, _ = RequestType.objects.get_or_create(type="Pompage")
    r = _client().post("/api/demandes/", {
        "title": "Cave", "crisis": str(monde["crise"].id), "request_type": str(t.id), "commune_code": "33318",
        "location": '{"type":"Point","coordinates":[-0.63,44.8]}', "first_name_request": "A",
        "last_name_request": "B", "email_request": "a@essai.test", "phone_request": "0611223344",
    }, format="json", **PROD)
    assert r.status_code == 201, r.data
    d = Request.objects.get(pk=r.data["id"])
    assert (d.commune_code, d.departement_code, d.epci_code, d.region_code) == ("33318", "33", "243300316", "75")


def test_une_offre_garde_sa_commune_si_le_geocodage_est_en_panne(monde):
    t, _ = OfferType.objects.get_or_create(type="Hebergement")
    with patch("core.views_soumissions.commune_code_from_point", return_value=None):
        r = _client().post("/api/offres/", {
            "title": "Lit", "crisis": str(monde["crise"].id), "offer_type": str(t.id), "commune_code": "33318",
            "location": '{"type":"Point","coordinates":[-0.63,44.8]}', "first_name_offer": "A",
            "last_name_offer": "B", "email_offer": "o@essai.test", "phone_offer": "0611223344",
        }, format="json", **PROD)
    assert r.status_code == 201, r.data
    assert Offer.objects.get(pk=r.data["id"]).departement_code == "33"


def test_une_entreprise_non_verifiee_ne_touche_pas_aux_signalements(monde):
    pk = _deposer_info(monde).data["id"]
    c = _client(monde["btp"])
    assert c.patch(f"/api/informations/{pk}/", {"title": "X"}, format="json", **PROD).status_code == 403
    assert c.delete(f"/api/informations/{pk}/", **PROD).status_code == 403
    assert not c.get(f"/api/informations/{pk}/", **PROD).data.get("phone_information")
    assert _client(monde["maire"]).patch(
        f"/api/informations/{pk}/", {"title": "Mur"}, format="json", **PROD).status_code == 200
    assert Information.objects.get(pk=pk).actif


def test_les_creneaux_d_une_offre_ne_se_touchent_pas_de_l_exterieur(monde):
    jour = datetime.date(2027, 1, 2)
    creneau = DisponibiliteOffre.objects.create(offer=monde["offre"], date=jour, creneau="MATIN", environment="PROD")
    url, corps = f"/api/disponibilites-offres/{creneau.id}/", {"creneau": "SOIR"}
    neuf = {"offer": str(monde["offre"].id), "date": "2027-01-03", "creneau": "MATIN"}
    for intrus in (monde["btp"], monde["voisine"]):
        assert _client(intrus).patch(url, corps, format="json", **PROD).status_code == 403
        assert _client(intrus).delete(url, **PROD).status_code == 403
        assert _client(intrus).post("/api/disponibilites-offres/", neuf, format="json", **PROD).status_code == 403
    assert _client().post("/api/disponibilites-offres/", neuf, format="json", **PROD).status_code in (401, 403)
    assert _client(monde["auteur"]).post("/api/disponibilites-offres/", neuf, format="json", **PROD).status_code == 201
    assert _client(monde["maire"]).patch(url, corps, format="json", **PROD).status_code == 200


def test_le_formulaire_public_pose_encore_ses_creneaux(monde):
    from core import jeton_depot
    genre = monde["offre"].offer_type
    corps = {"title": "Bras", "description": "Aide", "offer_type": str(genre.pk), "crisis": str(monde["crise"].pk),
             "commune_code": "33318", "first_name_offer": "H", "last_name_offer": "B",
             "email_offer": "h@essai.test", "phone_offer": "0600000000",
             "identifiant_client": "6f0b7a53-1f0e-4a0e-8f55-1c0f6b9e0a11"}
    depot = _client().post("/api/offres/", corps, format="json", **PROD)
    assert depot.status_code == 201, depot.data
    jeton = depot.data["jeton_depot"]
    assert _client().post("/api/offres/", corps, format="json", **PROD).data["jeton_depot"]
    neuf = {"offer": depot.data["id"], "date": "2027-01-03", "creneau": "MATIN"}

    def poser(**champs):
        return _client().post("/api/disponibilites-offres/", {**neuf, **champs}, format="json", **PROD).status_code
    # Sans jeton, avec un faux, avec celui d'un autre dépôt, ou dans l'adresse : refusé.
    autre = Offer.objects.create(title="Autre", offer_type=genre, crisis=monde["crise"], environment="PROD")
    assert {poser(), poser(jeton_depot="faux"), poser(jeton_depot=jeton_depot.emettre(autre))} <= {401, 403}
    assert _client().post(f"/api/disponibilites-offres/?jeton_depot={jeton}", neuf, format="json",
                          **PROD).status_code in (401, 403)
    assert poser(jeton_depot=jeton) == 201
    with patch("django.core.signing.time.time", return_value=timezone.now().timestamp() + 2 * 3600):
        assert poser(jeton_depot=jeton, creneau="SOIR") in (401, 403)
    # Le jeton ne ressort d'aucune lecture, et un dépôt avec compte n'en reçoit pas.
    assert "jeton_depot" not in str(_client(monde["maire"]).get(f"/api/offres/{depot.data['id']}/", **PROD).data)
    avec_compte = _client(monde["auteur"]).post("/api/offres/", {**corps, "identifiant_client": "6f0b7a53-1f0e-4a0e-8f55-1c0f6b9e0a12"},
                                                format="json", **PROD)
    assert avec_compte.status_code == 201 and "jeton_depot" not in avec_compte.data


def test_la_supervision_ne_donne_pas_les_coordonnees_a_une_entreprise(monde):
    assert _client(monde["btp"]).get("/api/satellites/supervision/", **PROD).status_code == 403
    assert _client(monde["voisine"]).get("/api/satellites/supervision/", **PROD).status_code == 200


def test_le_mail_d_erreur_ne_contient_pas_la_saisie():
    requete = RequestFactory().post("/api/demandes/", {"phone_request": "0611223399"})
    try:
        raise ValueError("essai")
    except ValueError:
        texte = ExceptionReporter(requete, *sys.exc_info(), is_email=True).get_traceback_text()
    assert "phone_request" in texte and "0611223399" not in texte
