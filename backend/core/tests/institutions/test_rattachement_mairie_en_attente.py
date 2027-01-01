"""Le second agent d'une mairie déjà inscrite obtient une demande à valider (31/12/2026)."""
from unittest.mock import patch

import pytest
from django.core import mail

from core.models import (
    AffectationRoleOperationnel, ContactInstitution, InstitutionType, Notification, RoleOperationnel, User,
)
from core.tests.institutions.test_entrees_institution_3112 import PROD, _client, _structure

URL = "/api/rattachements-mairie/"


@pytest.fixture
def scene(db):
    mairie, maire = _structure("Mairie Quimper", "MAIRIE", "29232")
    _, voisin = _structure("Mairie Douarnenez", "MAIRIE", "29046")
    agent = User.objects.create_user(username="a@mairie-q.fr", email="a@mairie-q.fr", password="x", type="AUT_LOCALE",
                                     first_name="Alix", last_name="Morvan", pending_institution_name="Mairie Quimper",
                                     pending_institution_type="MAIRIE", pending_commune_code="29232")
    RoleOperationnel.objects.get_or_create(code="REGULATEUR", defaults={"libelle": "Régulateur"})
    return dict(mairie=mairie, maire=maire, voisin=voisin, agent=agent)


def _demander(scene):
    mairie = InstitutionType.objects.get(code="MAIRIE")
    with patch("core.liens_comptes._adresse_reconnue_pour", return_value=True):
        # Le nom est celui de la mairie en place : déjà pris, il ne doit pas faire échouer la demande.
        return _client(scene["agent"]).post("/api/users/creer-mon-institution/", {
            "nom": "Mairie Quimper", "type": str(mairie.pk), "commune_code": "29232", "commune_nom": "Quimper",
            "role_code": "REGULATEUR", "convention_acceptee": True}, format="json", **PROD)


def _rattache(scene):
    scene["agent"].refresh_from_db()
    return ContactInstitution.objects.filter(institution=scene["mairie"], utilisateur=scene["agent"]).exists()


def test_la_demande_attend_et_ne_revele_personne(scene):
    r = _demander(scene)
    assert r.status_code == 202, r.data
    assert "maire" not in r.data["message"].lower() and scene["maire"].email not in str(r.data)
    assert not _rattache(scene) and scene["agent"].institution_id is None
    recues = Notification.objects.filter(utilisateur=scene["maire"])
    assert recues.count() == 1 and "Morvan" not in recues[0].message
    assert [m.to for m in mail.outbox] == [[scene["maire"].email]]
    assert _demander(scene).status_code == 202
    assert recues.count() == 1 and len(mail.outbox) == 1
    etat = _client(scene["agent"]).get("/api/users/institution_suggestion/", **PROD)
    assert etat.data["rattachement_en_attente"] is True and etat.data["institution"] is None


def test_seul_un_responsable_de_cette_mairie_decide(scene):
    _demander(scene)
    simple = User.objects.create_user(username="s@t.test", email="s@t.test", password="x", type="AUT_LOCALE",
                                      institution=scene["mairie"])
    ContactInstitution.objects.create(institution=scene["mairie"], utilisateur=simple, actif=True, environment="PROD")
    corps = {"utilisateur": str(scene["agent"].pk), "accepter": True, "role_code": "REGULATEUR"}
    for intrus in (scene["voisin"], simple, scene["agent"]):
        assert _client(intrus).get(URL, **PROD).data == []
        assert _client(intrus).post(URL, corps, format="json", **PROD).status_code == 404
    assert not _rattache(scene)
    assert [d["utilisateur"] for d in _client(scene["maire"]).get(URL, **PROD).data] == [corps["utilisateur"]]
    assert _client(scene["maire"]).post(URL, {**corps, "role_code": ""}, format="json", **PROD).status_code == 400
    assert _client(scene["maire"]).post(URL, corps, format="json", **PROD).status_code == 200
    assert _rattache(scene) and scene["agent"].institution_id == scene["mairie"].pk
    assert AffectationRoleOperationnel.objects.filter(utilisateur=scene["agent"], role__code="REGULATEUR").exists()
    assert scene["agent"].pending_institution_id is None
    assert Notification.objects.filter(utilisateur=scene["agent"]).count() == 1
    assert _client(scene["maire"]).post(URL, corps, format="json", **PROD).status_code == 404


def test_l_administrateur_peut_refuser(scene):
    _demander(scene)
    admin = User.objects.create_user(username="adm@t.test", email="adm@t.test", password="x", type="ADMIN")
    assert len(_client(admin).get(URL, **PROD).data) == 1
    assert _client(admin).post(URL, {"utilisateur": str(scene["agent"].pk), "accepter": False}, format="json",
                               **PROD).status_code == 200
    assert not _rattache(scene) and scene["agent"].pending_institution_id is None
    assert any(scene["agent"].email in m.to for m in mail.outbox)


def test_l_association_delegataire_ne_decide_pas(scene):
    _demander(scene)
    _, president = _structure("Secours 29", "AASC", None)
    president.institution = scene["mairie"]
    president.save()
    assert _client(president).get(URL, **PROD).data == []
