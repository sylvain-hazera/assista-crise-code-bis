"""Personne recherchée et déclaration « en sécurité » au même nom ; ce que sait le proche (31/12/2026)."""
import pytest
from django.core import mail

from core.models import DeclarationSecurite, Notification, RecherchePersonne, User
from core.rapprochement_personnes import cle
from core.tests.crises.test_depot_jusqu_au_responsable import PROD, _client, monde  # noqa: F401


def _fiche(crise, nom="Le Goff", prenom="Yann", **champs):
    return {"crise": str(crise.id), "nom": nom, "prenom": prenom, "age": 40, "source": "DOMICILE", "contact_nom": "X",
            "ville": "Pessac", "contact_email": "p@t.test", "contact_telephone": "0600000000", **champs}


def _declarer(crise, prenom, nom):
    return DeclarationSecurite.objects.create(crise=crise, prenom_referent=prenom, nom_referent=nom,
                                              commune_code="33318", environment="PROD")


def _alertes(user):
    return [n for n in Notification.objects.filter(utilisateur=user) if "Correspondance" in n.titre]


def test_la_cle_ignore_accents_casse_et_ordre():
    assert cle("Yann", "Le Goff") == cle("LE GOFF", "yann") == cle("Yànn", "Le-Goff")
    assert cle("Yann", "Le Goff") != cle("Yves", "Le Goff")
    assert cle("", "Le Goff") is None


def test_une_recherche_signale_la_declaration_deja_faite_sans_conclure(monde):  # noqa: F811
    _declarer(monde["crise"], "LE GOFF", "Yànn")
    proche = monde["auteur"]
    r = _client(proche).post("/api/recherches-personnes/", _fiche(monde["crise"]), format="json", **PROD)
    assert r.status_code == 201, r.data
    recues = _alertes(monde["maire"])
    assert len(recues) == 1 and "goff" not in recues[0].message.lower()
    assert not Notification.objects.filter(utilisateur=proche).exists() and not mail.outbox
    fiche = RecherchePersonne.objects.get()
    assert fiche.statut == "RECHERCHE"
    url = f"/api/recherches-personnes/{fiche.pk}/correspondances/"
    vu = _client(monde["maire"]).get(url, **PROD)
    assert vu.status_code == 200 and len(vu.data["correspondances"]) + vu.data["hors_territoire"] == 1
    assert _client(proche).get(url, **PROD).status_code == 403


def test_une_declaration_signale_la_recherche_et_pas_un_autre_nom(monde):  # noqa: F811
    from core.rapprochement_personnes import apres_declaration
    RecherchePersonne.objects.create(crise=monde["crise"], nom="Le Goff", prenom="Yann", ville="Pessac", age=40,
                                     createur=monde["auteur"], environment="PROD")
    assert apres_declaration(_declarer(monde["crise"], "Anne", "Le Goff")) == 0
    assert apres_declaration(_declarer(monde["crise"], "Yann", "Le Goff")) == 1
    assert len(_alertes(monde["maire"])) == 1 and not _alertes(monde["voisine"])


def test_le_proche_est_prevenu_sans_detail_et_relit_sa_seule_fiche(monde):  # noqa: F811
    proche = monde["auteur"]
    autre = User.objects.create_user(username="z@t.test", email="z@t.test", password="x", type="UTIL_SIMPLE")
    r = _client(proche).post("/api/recherches-personnes/", _fiche(monde["crise"]), format="json", **PROD)
    url = f"/api/recherches-personnes/{r.data['id']}/"
    assert _client(monde["maire"]).post(url + "retrouver/", {}, format="json", **PROD).status_code == 200
    recue = Notification.objects.get(utilisateur=proche)
    courriels = [m for m in mail.outbox if proche.email in m.to]
    assert len(courriels) == 1
    for texte in (recue.titre, recue.message, courriels[0].subject, courriels[0].body):
        assert "Goff" not in texte and "Yann" not in texte
    # Rejoué : pas de second message.
    _client(monde["maire"]).post(url + "retrouver/", {}, format="json", **PROD)
    assert Notification.objects.filter(utilisateur=proche).count() == 1
    vue = _client(proche).get(url, **PROD)
    assert vue.status_code == 200 and vue.data["vue_proche"] is True and "commentaires" not in vue.data
    assert _client(autre).get(url, **PROD).status_code in (403, 404)
    assert [f["id"] for f in _client(proche).get("/api/recherches-personnes/mes-recherches/", **PROD).data] == [r.data["id"]]
    assert _client(autre).get("/api/recherches-personnes/mes-recherches/", **PROD).data == []


@pytest.mark.parametrize("geste", ["retrouver", "archiver"])
def test_le_proche_ne_decide_pas(monde, geste):  # noqa: F811
    fiche = RecherchePersonne.objects.create(crise=monde["crise"], nom="A", prenom="B", age=40, createur=monde["auteur"],
                                             environment="PROD")
    assert _client(monde["auteur"]).post(f"/api/recherches-personnes/{fiche.pk}/{geste}/", **PROD).status_code == 403
