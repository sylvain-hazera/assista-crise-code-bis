"""Suites de la relecture du 22/12/2026 : ce que les écrans et l'application ont demandé au serveur."""
import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import (
    CompagnonMeshtastic, ContactInstitution, Institution, Mission, ModeleMessage, RecherchePersonne,
    RecherchePersonneCommentaire, TacheAdminMeshtastic,
)
from core.tests.outils_droits import rattacher, type_public


def _client(utilisateur):
    client = APIClient()
    client.force_authenticate(user=utilisateur)
    return client


def _lignes(reponse):
    return reponse.data["results"] if isinstance(reponse.data, dict) else reponse.data


@pytest.fixture
def deux_mairies(create_user):
    a = Institution.objects.create(nom="Mairie A (reprises)", type=type_public())
    b = Institution.objects.create(nom="Mairie B (reprises)", type=type_public())
    agent_a = create_user(username="agent-a-reprises@test.fr", email="agent-a-reprises@test.fr", type="AUT_LOCALE")
    agent_b = create_user(username="agent-b-reprises@test.fr", email="agent-b-reprises@test.fr", type="AUT_LOCALE")
    rattacher(agent_a, a)
    rattacher(agent_b, b)
    return {"a": a, "b": b, "agent_a": agent_a, "agent_b": agent_b}


@pytest.mark.django_db
class TestJournalDesTachesRadio:
    def test_une_structure_ne_lit_pas_les_taches_d_une_autre(self, deux_mairies, create_user):
        m = deux_mairies
        radio_a = CompagnonMeshtastic.objects.create(nom="Radio A", node_num=0xA1, institution=m["a"], actif=True)
        radio_b = CompagnonMeshtastic.objects.create(nom="Radio B", node_num=0xB1, institution=m["b"], actif=True)
        chez_a = TacheAdminMeshtastic.objects.create(compagnon=radio_a, type_tache="LIRE_CONFIG", demande_par=m["agent_a"])
        chez_b = TacheAdminMeshtastic.objects.create(compagnon=radio_b, type_tache="LIRE_CONFIG", demande_par=m["agent_b"])

        vues = _lignes(_client(m["agent_a"]).get(reverse("tacheadminmeshtastic-list")))

        assert [t["id"] for t in vues] == [str(chez_a.id)]
        admin = create_user(username="admin-reprises@test.fr", email="admin-reprises@test.fr", type="ADMIN")
        toutes = {t["id"] for t in _lignes(_client(admin).get(reverse("tacheadminmeshtastic-list")))}
        assert toutes == {str(chez_a.id), str(chez_b.id)}


@pytest.mark.django_db
class TestMissionModifiable:
    def test_le_champ_dit_ce_que_le_serveur_acceptera(self, deux_mairies):
        m = deux_mairies
        mission = Mission.objects.create(titre="Reconnaissance", institution=m["a"])

        from core import role_crise
        from core.serializers import MissionSerializer

        def requete(utilisateur):
            return type("Requete", (), {"user": utilisateur, "session": {}, "META": {}, "headers": {},
                                        "query_params": {}})()

        assert role_crise.peut_modifier_mission(requete(m["agent_a"]), mission) is True
        assert role_crise.peut_modifier_mission(requete(m["agent_b"]), mission) is False
        assert MissionSerializer(mission, context={"request": requete(m["agent_a"])}).data["modifiable"] is True
        assert MissionSerializer(mission, context={"request": requete(m["agent_b"])}).data["modifiable"] is False


@pytest.mark.django_db
class TestModeleDeMessage:
    def test_le_bureau_cree_un_modele_pour_son_institution(self, deux_mairies):
        m = deux_mairies
        ContactInstitution.objects.filter(utilisateur=m["agent_a"], institution=m["a"]).update(membre_bureau=True)
        from core import modeles_messages
        cle = next(iter(modeles_messages.CATALOGUE))

        reponse = _client(m["agent_a"]).post(reverse("modelemessage-list"),
                                             {"institution": str(m["a"].id), "cle": cle, "corps": "Bonjour"}, format="json")

        assert reponse.status_code == 201, reponse.data
        assert ModeleMessage.objects.get().institution == m["a"]
        # Pas pour l'institution d'une autre.
        refus = _client(m["agent_a"]).post(reverse("modelemessage-list"),
                                           {"institution": str(m["b"].id), "cle": cle, "corps": "Bonjour"}, format="json")
        assert refus.status_code == 403


@pytest.mark.django_db
class TestCommentairesDUneRecherche:
    def test_le_filtre_ne_rend_que_les_commentaires_de_la_fiche(self, deux_mairies):
        m = deux_mairies
        fiches = [RecherchePersonne.objects.create(nom=f"Disparu {i}", prenom="Jean", age=40, createur=m["agent_a"])
                  for i in range(2)]
        for fiche in fiches:
            RecherchePersonneCommentaire.objects.create(recherche=fiche, auteur=m["agent_a"], commentaire="Vu hier")

        tous = _lignes(_client(m["agent_a"]).get(reverse("recherchepersonnecommentaire-list")))
        ceux_de_la_fiche = _lignes(_client(m["agent_a"]).get(reverse("recherchepersonnecommentaire-list"),
                                                              {"recherche": str(fiches[0].id)}))

        assert len(tous) == 2
        assert [c["recherche"] for c in ceux_de_la_fiche] == [fiches[0].id]
        assert _lignes(_client(m["agent_a"]).get(reverse("recherchepersonnecommentaire-list"),
                                                 {"recherche": "pas-un-identifiant"})) == []
