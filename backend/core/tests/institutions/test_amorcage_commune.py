"""Amorçage d'une commune seule (core/amorcage_commune.py, 15/12/2026).

Ni l'Annuaire, ni Géorisques, ni les sources open data ne sont appelés : on rejoue des
enregistrements de la forme réelle et on remplace les étapes lourdes.
"""
import datetime
import json
from unittest import mock

import pytest
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.test import APIClient

from core import amorcage_commune
from core.models import AmorcageCommune, Commune, Institution, InstitutionType, InterlocuteurAlertePCS
from core.tests.outils_vues import patch_vues


def _rec(type_service, nom, servies, ident):
    return {"fields": {
        "id": ident, "nom": nom, "adresse_courriel": "contact@exemple.fr",
        "pivot": json.dumps([{"type_service_local": type_service, "code_insee_commune": servies}]),
        "telephone": json.dumps([{"valeur": "02 98 00 00 00", "description": ""}]),
    }}


# Châteauneuf-du-Faou (29027), une voisine (29111), Quimper chef-lieu du département (29232),
# Châteaulin chef-lieu de l'arrondissement (29026).
ANNUAIRE = {
    "29027": [_rec("mairie", "Mairie - Châteauneuf-du-Faou", ["29027"], "m-29027"),
              _rec("gendarmerie", "Brigade de Châteauneuf-du-Faou", ["29027", "29111"], "g-chf"),
              _rec("france_travail", "Agence France Travail", ["29027"], "ft")],
    "29111": [_rec("mairie", "Mairie - Landeleau", ["29111"], "m-29111"),
              _rec("gendarmerie", "Brigade d'ailleurs", ["29111"], "g-ailleurs")],
    "29232": [_rec("mairie", "Mairie - Quimper", ["29232"], "m-29232"),
              _rec("prefecture", "Préfecture du Finistère", [], "pref29"),
              _rec("sdis", "SDIS du Finistère", [], "sdis29"),
              _rec("gendarmerie", "Brigade de Quimper", ["29232"], "g-quimper")],
    "29026": [_rec("sous_pref", "Sous-préfecture de Châteaulin", [], "sp-chateaulin")],
}


def _type(code):
    return InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})[0]


@pytest.fixture
def mairie(db):
    Commune.objects.update_or_create(code="29027", defaults={"nom": "Châteauneuf-du-Faou", "departement_code": "29",
                                                             "epci_code": "242900645"})
    return Institution.objects.create(nom="Mairie - Châteauneuf-du-Faou", type=_type("mairie"), commune_code="29027")


def _annuaire(amorcage):
    return amorcage_commune.etape_annuaire(amorcage, interroger=lambda c: ANNUAIRE.get(c, []),
                                           voisines_de=lambda dep: {"29027": {"29111"}},
                                           chefs=("29232", "29026"), pause=0)


@pytest.mark.django_db
def test_l_annuaire_ne_garde_que_ce_qui_sert_la_commune(mairie):
    # Une fiche déjà créée par un amorçage départemental : rattachée, pas recopiée.
    existante = InterlocuteurAlertePCS.objects.create(nom="Préfecture du Finistère", organisme="prefecture",
                                                      categorie="PREFECTURE", cle_source="pref29",
                                                      prevenir_ouverture_crise=False)
    a = AmorcageCommune.objects.create(institution=mairie, commune_code="29027", etapes={})
    resultat = _annuaire(a)
    noms = sorted(i.nom for i in mairie.interlocuteurs_alerte_pcs.all())
    assert noms == ["Brigade de Châteauneuf-du-Faou", "Mairie - Landeleau", "Préfecture du Finistère",
                    "SDIS du Finistère", "Sous-préfecture de Châteaulin"]
    assert existante.institutions.filter(pk=mairie.pk).exists()
    assert InterlocuteurAlertePCS.objects.filter(cle_source="pref29").count() == 1
    assert not mairie.interlocuteurs_alerte_pcs.filter(prevenir_ouverture_crise=True).exists()
    mairie.refresh_from_db()
    assert mairie.telephone == "02 98 00 00 00"  # complétée depuis l'Annuaire
    assert resultat["comptes"]["voisines"] == 1
    # Relancer ne crée rien de plus.
    resultat = _annuaire(a)
    assert resultat["comptes"]["annuaire_ajoutes"] == 0 and resultat["comptes"]["annuaire_rattaches"] == 0
    assert mairie.interlocuteurs_alerte_pcs.count() == 5


@pytest.mark.django_db
def test_lancer_une_fois_et_pas_pour_une_autre_institution(mairie):
    with mock.patch("core.tasks.amorcer_commune_task.delay") as delay, \
            mock.patch("django.db.transaction.on_commit", side_effect=lambda f: f()):
        a = amorcage_commune.lancer(mairie)
        assert a is not None and delay.call_count == 1
        assert amorcage_commune.lancer(mairie) == a  # déjà en cours : le même
        a.fin = timezone.now()
        a.save()
        assert amorcage_commune.lancer(mairie, declenchement="CONVENTION", forcer=False) is None  # récent
        assert amorcage_commune.lancer(mairie) is not None  # le bouton relance
        sdis = Institution.objects.create(nom="SDIS 29", type=_type("sdis"), commune_code="29232")
        assert amorcage_commune.lancer(sdis) is None


@pytest.mark.django_db
def test_une_etape_en_echec_n_arrete_pas_les_autres(mairie):
    a = AmorcageCommune.objects.create(institution=mairie, commune_code="29027",
                                       etapes={"_principal": {"jeton": "j1"}})
    faites = []

    def ok(nom):
        return lambda am: faites.append(nom) or {"comptes": {"n": 1}}

    fonctions = {e: ok(e) for e in amorcage_commune.ETAPES}
    fonctions["risques"] = mock.Mock(side_effect=RuntimeError("Géorisques indisponible"))
    with mock.patch.dict(amorcage_commune.FONCTIONS, fonctions):
        amorcage_commune.executer(a, "autre-jeton")  # message périmé : ignoré
        assert faites == []
        amorcage_commune.executer(a, "j1")
    a.refresh_from_db()
    assert a.fin is not None
    assert a.etapes["risques"]["statut"] == "ECHEC"
    assert faites == ["annuaire", "adresses", "sites", "simulations"]
    etat = amorcage_commune.etat(a)
    assert [e["code"] for e in etat["etapes"]] == list(amorcage_commune.ETAPES)
    assert "jeton" not in json.dumps(etat, default=str)


@pytest.mark.django_db
def test_reprise_apres_redeploiement(mairie):
    vieux = (timezone.now() - datetime.timedelta(hours=1)).isoformat()
    a = AmorcageCommune.objects.create(institution=mairie, commune_code="29027", etapes={
        "_principal": {"jeton": "j1", "battement": vieux},
        "annuaire": {"statut": "TERMINEE"}, "adresses": {"statut": "EN_COURS"}})
    with mock.patch("core.tasks.amorcer_commune_task.apply_async") as relance, \
            mock.patch("django.db.transaction.on_commit", side_effect=lambda f: f()):
        assert amorcage_commune.reprendre(0) == 1
    a.refresh_from_db()
    assert a.etapes["adresses"]["statut"] == "EN_ATTENTE"
    assert a.etapes["annuaire"]["statut"] == "TERMINEE"
    nouveau = a.etapes["_principal"]["jeton"]
    assert nouveau != "j1" and relance.call_args.kwargs["args"] == [str(a.pk), nouveau]


@pytest.mark.django_db
def test_la_signature_de_la_convention_lance_l_amorcage(mairie, create_user):
    from core.views import _enregistrer_acceptation_convention
    user = create_user(username="maire@chf.fr", email="maire@chf.fr", type="AUT_LOCALE")
    requete = RequestFactory().post("/")
    requete.user = user
    with mock.patch("core.amorcage_commune.lancer") as lancer, patch_vues("send_mail_logged"), \
            patch_vues("audit_log"):
        _enregistrer_acceptation_convention(requete, mairie, user)
    lancer.assert_called_once_with(mairie, par=user, declenchement="CONVENTION", forcer=False)


@pytest.mark.django_db
def test_l_api_du_parcours(mairie, create_user):
    user = create_user(username="dgs@chf.fr", email="dgs@chf.fr", type="AUT_LOCALE")
    user.institution = mairie
    user.save()
    client = APIClient()
    client.force_authenticate(user)
    assert client.get("/api/demarrage-pcs/amorcage/").data == {"amorcage": None}
    with mock.patch("core.tasks.amorcer_commune_task.delay"):
        reponse = client.post("/api/demarrage-pcs/amorcage/")
    assert reponse.status_code == 202
    assert reponse.data["amorcage"]["etapes"][0]["statut"] == "EN_ATTENTE"
    assert client.get("/api/demarrage-pcs/amorcage/").data["amorcage"]["id"] == reponse.data["amorcage"]["id"]
