"""Décisions du 31/12/2026 : territoire de responsabilité, vigilance de nuit, danger, journal, invitation."""
import datetime

import pytest
from django.contrib.gis.geos import Point
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import (
    AuditAction, AuditLog, Commune, ContactInstitution, Crisis, DernierePositionUtilisateur, Information,
    InformationType, Institution, InstitutionType, RecherchePersonne, RecherchePersonneCommentaire, Team, User,
)

PROD = {"HTTP_X_ENVIRONMENT": "PROD"}


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _structure(nom, code, commune, dep):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code, "est_public": True})
    inst = Institution.objects.create(nom=nom, type=t, commune_code=commune, departement_code=dep, environment="PROD")
    email = f"{nom.lower().replace(' ', '.')}@t.test"
    u = User.objects.create_user(username=email, email=email, password="x", type="AUT_LOCALE", institution=inst, enabled=True)
    ContactInstitution.objects.create(institution=inst, utilisateur=u, actif=True, environment="PROD")
    return inst, u


@pytest.fixture
def monde(db):
    for code, nom, dep in (("29232", "Quimper", "29"), ("33318", "Pessac", "33")):
        Commune.objects.update_or_create(code=code, defaults={"nom": nom, "departement_code": dep, "region_code": "0" + dep})
    quimper, maire_q = _structure("Mairie Quimper", "MAIRIE", "29232", "29")
    _pessac, maire_p = _structure("Mairie Pessac", "MAIRIE", "33318", "33")
    _pref, prefet = _structure("Prefecture 29", "PREFECTURE", "29232", "29")
    crise = Crisis.objects.create(name="Odet", type="INONDATION", location=Point(-4.1, 48, srid=4326),
                                  zone_communes=["29232"], environment="PROD")
    return dict(quimper=quimper, maire_q=maire_q, maire_p=maire_p, prefet=prefet, crise=crise)


def _fiche(createur, **champs):
    return RecherchePersonne.objects.create(**{
        "nom": "Le Goff", "prenom": "Yann", "age": 40, "source": "DOMICILE", "ville": "Quimper", "contact_nom": "Z",
        "contact_email": "z@t.test", "contact_telephone": "0600000000", "createur": createur, "environment": "PROD", **champs})


def test_positions_du_seul_territoire(monde):
    agent = User.objects.create_user(username="ag@t.test", email="ag@t.test", password="x", enabled=True)
    equipe = Team.objects.create(name="E", institution=monde["quimper"], environment="PROD")
    equipe.members.add(agent)
    equipe.assigned_crises.add(monde["crise"])
    DernierePositionUtilisateur.objects.create(utilisateur=agent, location=Point(-4.1, 48, srid=4326), environment="PROD")
    vues = {k: len(_client(monde[k]).get("/api/positions-equipes/", **PROD).data) for k in ("maire_q", "prefet", "maire_p")}
    assert vues == {"maire_q": 1, "prefet": 1, "maire_p": 0}


@pytest.mark.parametrize("avec_crise", [True, False])
def test_fiches_et_commentaires_du_seul_territoire(monde, avec_crise):
    proche = User.objects.create_user(username="p@t.test", email="p@t.test", password="x", enabled=True)
    fiche = _fiche(proche, crise=monde["crise"] if avec_crise else None)
    RecherchePersonneCommentaire.objects.create(recherche=fiche, auteur=proche, commentaire="Vu hier", environment="PROD")
    for qui, attendu in (("maire_q", 1), ("prefet", 1), ("maire_p", 0)):
        c = _client(monde[qui])
        assert len(c.get("/api/recherches-personnes/", **PROD).data) == attendu, qui
        assert len(c.get("/api/recherches-personnes-commentaires/", **PROD).data) == attendu, qui
        assert c.get(f"/api/recherches-personnes/{fiche.pk}/", **PROD).status_code == (200 if attendu else 404)


def test_ville_introuvable_reste_vue_du_departement(monde):
    _fiche(monde["maire_p"], ville="Kimper")
    assert len(_client(monde["prefet"]).get("/api/recherches-personnes/", **PROD).data) == 1
    assert len(_client(monde["maire_q"]).get("/api/recherches-personnes/", **PROD).data) == 0


def test_un_danger_imminent_nait_urgent(monde):
    from core.affectation_dossiers import _priorite_initiale
    danger = Information(information_type=InformationType(type="Danger imminent"))
    assert _priorite_initiale("information", danger) == "URGENTE"
    assert _priorite_initiale("information", Information(information_type=InformationType(type="Route barrée"))) == "NORMALE"


def test_la_main_courante_masque_les_echanges_radio(monde):
    lecture, _ = AuditAction.objects.get_or_create(code="LECTURE", defaults={"libelle": "Consultation"})
    for t in ("MessageCanalMeshCore", "Offer"):
        AuditLog.objects.create(action=lecture, objet_type=t, institution=monde["quimper"], utilisateur=monde["maire_q"], environment="PROD")
    c = _client(monde["maire_q"])
    types = lambda suffixe: {l["objet_type"] for l in c.get(f"/api/audit-logs/?page=1{suffixe}", **PROD).data["results"]}
    assert "MessageCanalMeshCore" in types("") and "MessageCanalMeshCore" not in types("&masquer_radio=1")
    assert "Offer" in types("&masquer_radio=1")


def test_une_mairie_invite_voit_l_attente_et_relance(monde):
    from django.core import mail
    c = _client(monde["maire_q"])
    r = c.post("/api/contacts-institutions/inviter/", {"institution": str(monde["quimper"].pk), "email": "neuf@t.test", "fonction": "Élu"},
               format="json", **PROD)
    assert r.status_code == 201, r.data
    ligne = next(x for x in c.get(f"/api/contacts-institutions/?institution={monde['quimper'].pk}", **PROD).data
                 if x["utilisateur_email"] == "neuf@t.test")
    assert ligne["compte_active"] is False and ligne["fonction"] == "Élu"
    mail.outbox.clear()
    assert c.post(f"/api/users/{ligne['utilisateur']}/renvoyer-activation/", {}, format="json", **PROD).status_code == 200
    assert any("neuf@t.test" in m.to for m in mail.outbox)
