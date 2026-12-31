"""Qui entre dans une collectivité, et à qui appartient sa liste d'alerte (31/12/2026)."""
import datetime
import re
from unittest.mock import patch

import pytest
from django.contrib.gis.geos import Point
from django.core import mail
from rest_framework.test import APIClient

from core.crypto_fields import blind_index
from core.models import (
    ContactInstitution, Crisis, DelegationGestion, Institution, InstitutionType, InterlocuteurAlertePCS,
    Notification, NotificationAlertePCS, RecherchePersonne, User,
)

PROD = {"HTTP_X_ENVIRONMENT": "PROD"}


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _structure(nom, code, commune):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})
    inst = Institution.objects.create(nom=nom, type=t, commune_code=commune, departement_code="29", environment="PROD")
    email = f"{nom.lower().replace(' ', '.')}@t.test"
    u = User.objects.create_user(username=email, email=email, password="x", type="AUT_LOCALE", institution=inst)
    ContactInstitution.objects.create(institution=inst, utilisateur=u, actif=True, membre_bureau=True, environment="PROD")
    return inst, u


SAISIE = {"personnes": [{"email": "agente@t.test", "nom": "Le Bras", "prenom": "A", "fonction": "Agente", "inviter": True}]}


def test_l_association_delegataire_n_ajoute_personne_a_la_mairie(db):
    mairie, maire = _structure("Mairie Quimper", "MAIRIE", "29232")
    asso, president = _structure("Secours 29", "AASC", None)
    DelegationGestion.objects.create(collectivite=mairie, aasc=asso, environment="PROD",
                                     convention_signee_le=datetime.date(2026, 1, 1))
    president.institution = mairie
    president.save()
    with patch("core.delegation_gestion.delegation_pour", return_value=DelegationGestion.objects.get()):
        r = _client(president).post("/api/imports/personnel-communal/saisie/", SAISIE, format="json", **PROD)
    assert r.status_code == 403
    assert not User.objects.filter(email_bidx=blind_index("agente@t.test")).exists()
    assert _client(maire).post("/api/imports/personnel-communal/saisie/", SAISIE, format="json", **PROD).status_code == 200


def test_le_lien_recu_par_un_agent_saisi_active_son_compte(db):
    _mairie, maire = _structure("Mairie Quimper", "MAIRIE", "29232")
    r = _client(maire).post("/api/imports/personnel-communal/saisie/", SAISIE, format="json", **PROD)
    assert r.status_code == 200, r.data
    texte = next(m.body for m in mail.outbox if "agente@t.test" in m.to)
    chemin = re.search(r"/activate-account/[^\s]+", texte).group(0)
    from core.liens_comptes import get_user_from_magic_link
    uid, jeton = [p for p in chemin.split("?")[0].split("/") if p][-2:]
    assert get_user_from_magic_link(uid, jeton, "activate-account") is not None


def test_chaque_commune_a_sa_liste_meme_avec_un_contact_commun(db):
    from core.views_cellule_guides import _preparer_liste_a_prevenir
    quimper, maire_q = _structure("Mairie Quimper", "MAIRIE", "29232")
    douarnenez, maire_d = _structure("Mairie Douarnenez", "MAIRIE", "29046")
    sdis = InterlocuteurAlertePCS.objects.create(nom="SDIS", categorie="SDIS", mode_alerte="EMAIL",
                                                 email="sdis@t.test", environment="PROD")
    sdis.institutions.add(quimper, douarnenez)
    crise = Crisis.objects.create(name="Odet", type="INONDATION", location=Point(-4.1, 48, srid=4326),
                                  environment="PROD", essai=True)
    _preparer_liste_a_prevenir(crise, quimper)
    ligne = NotificationAlertePCS.objects.get(institution=quimper)
    lire = lambda u: [str(n["id"]) for n in _client(u).get(f"/api/notifications-alerte-pcs/?crise={crise.id}", **PROD).data]
    assert lire(maire_d) == [] and lire(maire_q) == [str(ligne.id)]
    corps = {"crise": str(crise.id), "notification_ids": [str(ligne.id)], "message": "Texte d'une autre commune"}
    assert _client(maire_d).post("/api/notifications-alerte-pcs/envoyer_lot/", corps, format="json", **PROD).data["traitees"] == 0
    _preparer_liste_a_prevenir(crise, douarnenez)
    assert len(lire(maire_d)) == 1
    assert _client(maire_q).post("/api/notifications-alerte-pcs/envoyer_lot/", corps, format="json", **PROD).data["traitees"] == 1
    assert mail.outbox[-1].subject.count("EXERCICE") == 3 and "Mairie Quimper" in mail.outbox[-1].subject


def test_une_mairie_ne_se_cree_que_pour_la_commune_de_l_inscription(db):
    from core.liens_comptes import _refus_de_creer_son_institution
    t, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    u = User(username="i@mairie-x.fr", email="i@mairie-x.fr", pending_institution_type="MAIRIE", pending_commune_code="29232")
    with patch("core.liens_comptes._adresse_reconnue_pour", return_value=True):
        assert "commune" in _refus_de_creer_son_institution(u, t, "29170", "Mairie Plomelin")
        assert _refus_de_creer_son_institution(u, t, "29232", "Mairie Quimper") is None


def test_une_personne_recherchee_est_signalee_puis_comptee_retrouvee(db):
    from core.models import ImplicationInstitution
    mairie, maire = _structure("Mairie Quimper", "MAIRIE", "29232")
    crise = Crisis.objects.create(name="Odet", type="INONDATION", location=Point(-4.1, 48, srid=4326), environment="PROD")
    ImplicationInstitution.objects.create(crise=crise, institution=mairie, type_implication="IMPLIQUE",
                                          statut="VALIDEE", actif=True, environment="PROD")
    proche = User.objects.create_user(username="p@t.test", email="p@t.test", password="x", enabled=True)
    r = _client(proche).post("/api/recherches-personnes/", {"crise": str(crise.id), "nom": "Le Goff", "prenom": "Yann", "age": 40,
                              "source": "DOMICILE", "contact_nom": "Le Goff", "ville": "Quimper", "contact_email": "p@t.test",
                              "contact_telephone": "0600000000"},
                             format="json", **PROD)
    assert r.status_code == 201, r.data
    recues = [n for n in Notification.objects.filter(utilisateur=maire) if "recherchée" in n.titre]
    assert len(recues) == 1 and "Le Goff" not in recues[0].message
    fiche = RecherchePersonne.objects.get()
    assert _client(maire).post(f"/api/recherches-personnes/{fiche.pk}/retrouver/", {}, format="json", **PROD).status_code == 200
    fiche.refresh_from_db()
    assert fiche.date_retrouvee is not None
