"""Relève groupée (core/releve_groupee.py, 30/11/2026) : plusieurs lectures en une requête, pour
soulager le pare-feu applicatif. Chaque lecture doit rendre exactement ce que rendrait la lecture
directe, avec la même ligne de main courante, et rien ne doit pouvoir passer par là qui ne passe
pas en direct."""
import json
import uuid
from unittest.mock import patch

import pytest
from django.urls import resolve
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from core.models import AuditLog, Crisis

URL = "/api/releve-groupee/"


def _client(user, **extra):
    """Un vrai jeton, comme l'application : les sous-requêtes s'authentifient elles-mêmes."""
    client = APIClient(raise_request_exception=False)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}", **extra)
    return client


def _lot(client, chemins):
    reponse = client.post(URL, {"chemins": chemins}, format="json")
    assert reponse.status_code == 200, reponse.content[:300]
    return json.loads(reponse.content)["reponses"]


@pytest.fixture
def lecteur(create_user):
    return create_user(username="releve@exemple.fr", email="releve@exemple.fr", type="UTIL_SIMPLE")


@pytest.fixture
def crises(db):
    return [
        Crisis.objects.create(name="Crue du Gier", type="INONDATION", location="POINT (4.5 45.5)"),
        Crisis.objects.create(name="Feu de la Barollière", type="INCENDIE", location="POINT (4.6 45.4)"),
    ]


@pytest.mark.django_db
class TestMemeReponseQuEnDirect:

    def test_chaque_lecture_rend_ce_que_rend_la_lecture_directe(self, lecteur, crises, request_type, offer_type,
                                                                 information_type):
        client = _client(lecteur)
        crise = crises[0].id
        chemins = [
            "me/", "missions/", "teams/mes-equipes/", "crises/", "types-demande/", "types-offre/",
            "types-information/", "informations/", "mes-notifications/", "mes-mobilisations/", "dossiers/",
            f"points-operationnels/?crise={crise}", "marqueurs-terrain/", "manifestations/",
            "satellites/acces-local/", "carte-terrain/perimetre/", "points-eau/signalements/",
            f"cellule/etat/?crise={crise}", f"messages-terrain/crise/?crise={crise}",
        ]
        reponses = _lot(client, chemins)
        assert [r["chemin"] for r in reponses] == chemins
        for chemin, r in zip(chemins, reponses):
            direct = client.get("/api/" + chemin)
            assert r["statut"] == direct.status_code, chemin
            attendu = json.loads(direct.content) if direct.content else None
            assert r["corps"] == attendu, chemin

    def test_la_zone_de_travail_suit_la_requete(self, create_user, crises):
        Crisis.objects.create(name="Exercice fictif", type="INONDATION", location="POINT (4.5 45.5)",
                              environment="DEMO")
        admin = create_user(username="formateur@exemple.fr", email="formateur@exemple.fr", type="ADMIN",
                            demo_role="ADMIN")
        demo = _client(admin, HTTP_X_ENVIRONMENT="DEMO")
        noms_demo = {c["name"] for c in _lot(demo, ["crises/"])[0]["corps"]}
        noms_prod = {c["name"] for c in _lot(_client(admin), ["crises/"])[0]["corps"]}
        assert "Exercice fictif" in noms_demo and "Crue du Gier" not in noms_demo
        assert "Crue du Gier" in noms_prod and "Exercice fictif" not in noms_prod

    def test_les_refus_et_absences_sont_rendus_tels_quels(self, lecteur):
        client = _client(lecteur)
        chemin = f"manifestations/{uuid.uuid4()}/"
        r = _lot(client, [chemin])[0]
        direct = client.get("/api/" + chemin)
        assert direct.status_code in (403, 404)
        assert r["statut"] == direct.status_code
        assert r["corps"] == json.loads(direct.content)

    def test_une_lecture_en_panne_n_empeche_pas_les_autres(self, lecteur, crises):
        vue = resolve("/api/types-demande/").func.cls
        with patch.object(vue, "list", side_effect=RuntimeError("panne simulée")):
            reponses = _lot(_client(lecteur), ["types-demande/", "crises/"])
        assert reponses[0]["statut"] == 500
        assert reponses[1]["statut"] == 200 and len(reponses[1]["corps"]) == 2


@pytest.mark.django_db
class TestMainCourante:

    def test_une_ligne_de_consultation_par_lecture_comme_en_direct(self, lecteur, crises):
        client = _client(lecteur)
        client.get("/api/crises/")
        directe = AuditLog.objects.filter(action__code="LECTURE", objet_type="Crisis").latest("date_action")
        avant = AuditLog.objects.count()

        _lot(client, ["crises/", "me/"])

        nouvelles = AuditLog.objects.order_by("date_action")[avant:]
        assert AuditLog.objects.count() == avant + 2   # deux lectures, rien pour la requête englobante
        groupee = [l for l in nouvelles if l.objet_type == "Crisis"][0]
        assert groupee.action.code == "LECTURE"
        assert groupee.utilisateur == lecteur
        assert sorted(groupee.objets_ids) == sorted(directe.objets_ids)
        assert groupee.commentaire.endswith("relève groupée")

    def test_les_lectures_d_un_compte_de_service_restent_hors_main_courante(self, create_user, crises):
        # Un compte de service se reconnaît à son drapeau, plus à sa seule adresse (23/12/2026).
        pont = create_user(username="pont-essai@assista-crise.local", email="pont-essai@assista-crise.local",
                           compte_service_pont=True)
        avant = AuditLog.objects.filter(action__code="LECTURE").count()
        _lot(_client(pont), ["crises/"])
        assert AuditLog.objects.filter(action__code="LECTURE").count() == avant


@pytest.mark.django_db
class TestGardeFous:

    def test_sans_compte(self, crises):
        assert APIClient().post(URL, {"chemins": ["crises/"]}, format="json").status_code == 401

    @pytest.mark.parametrize("chemin", [
        "users/", "../admin/", "crises/../users/", "audit-logs/", "releve-groupee/",
        "dossiers/?motif=export", "crises/?q=a b", "crises/#x", "", 12,
    ])
    def test_chemin_refuse_pour_lui_seul(self, lecteur, crises, chemin):
        reponses = _lot(_client(lecteur), [chemin, "crises/"])
        assert reponses[0]["statut"] == 400
        assert reponses[1]["statut"] == 200

    def test_trop_de_chemins(self, lecteur):
        reponse = _client(lecteur).post(URL, {"chemins": ["me/"] * 41}, format="json")
        assert reponse.status_code == 400

    @pytest.mark.parametrize("corps", [{}, {"chemins": []}, {"chemins": "me/"}])
    def test_demande_mal_formee(self, lecteur, corps):
        assert _client(lecteur).post(URL, corps, format="json").status_code == 400

    def test_debit_borne(self, lecteur, settings):
        from django.core.cache import cache
        cache.clear()
        client = _client(lecteur)
        codes = [client.post(URL, {"chemins": ["me/"]}, format="json").status_code for _ in range(31)]
        assert codes[:30] == [200] * 30
        assert codes[30] == 429
