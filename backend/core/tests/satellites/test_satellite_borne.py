"""Le compte d'un satellite ne tient que ses radios (22/12/2026).

Une institution enrôle et valide seule son satellite : c'est voulu, elle doit rester autonome.
Mais son compte de service passait pour le pont central. Il lisait la clé privée et le mot de
passe MQTT de n'importe quelle passerelle, les clés de canal de toutes les structures, et prenait
les tâches d'administration des radios des autres."""
import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import (
    CandidatureAssociation, CanalMeshCore, CanalMeshtastic, CompagnonMeshCore, CompagnonMeshtastic,
    Institution, InstitutionType, Satellite, StatutEnrolementSatellite, TacheAdminMeshtastic, Team, User,
)


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def monde(db, create_user):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    ici = Institution.objects.create(nom="Mairie d'ici", type=itype)
    ailleurs = Institution.objects.create(nom="Mairie d'ailleurs", type=itype)
    compte = create_user(username="sat-ici@service.fr", email="sat-ici@service.fr", type="UTIL_SIMPLE",
                         institution=ici)
    satellite = Satellite.objects.create(institution=ici, nom="Sat ici", profil="FULL",
                                         statut_enrolement=StatutEnrolementSatellite.APPROUVE,
                                         compte_service=compte)
    m = {"ici": ici, "ailleurs": ailleurs, "satellite": satellite, "service": _client(compte)}
    m["mt_ici"] = CompagnonMeshtastic.objects.create(
        nom="Radio d'ici", node_num=0x5001, institution=ici, satellite=satellite,
        connexion_type="SERIE", serie_device="/dev/ttyACM0", actif=True)
    m["mt_ailleurs"] = CompagnonMeshtastic.objects.create(
        nom="Radio d'ailleurs", node_num=0x5002, institution=ailleurs, mqtt_password="secret-d-ailleurs",
        x25519_private_key_hex="ab" * 32, actif=True)
    m["mc_ici"] = CompagnonMeshCore.objects.create(nom="MC d'ici", connexion_type="TCP", satellite=satellite)
    m["mc_ailleurs"] = CompagnonMeshCore.objects.create(nom="MC d'ailleurs", connexion_type="TCP",
                                                        institution=ailleurs)
    m["canal_ici"] = CanalMeshtastic.objects.create(nom="Equipe ici", psk_hex="01" * 16, institution=ici, actif=True)
    m["canal_ailleurs"] = CanalMeshtastic.objects.create(nom="Equipe ailleurs", psk_hex="02" * 16,
                                                         institution=ailleurs, actif=True)
    m["canal_commun"] = CanalMeshtastic.objects.create(nom="Fr_EMCOM", psk_hex="03" * 16, actif=True)
    equipe = Team.objects.create(name="Equipe d'ailleurs", institution=ailleurs)
    m["mc_canal_ailleurs"] = CanalMeshCore.objects.create(equipe=equipe, nom="Equipe ailleurs", institution=ailleurs,
                                                          cle_partagee_hex="cd" * 16)
    m["mc_canal_commun"] = CanalMeshCore.objects.create(nom="#entraide", cle_partagee_hex="ef" * 16)
    pont = create_user(username="pont-central@service.fr", email="pont-central@service.fr", type="UTIL_SIMPLE")
    User.objects.filter(pk=pont.pk).update(compte_service_pont=True)
    pont.refresh_from_db()
    m["pont"] = _client(pont)
    return m


@pytest.mark.django_db
def test_la_cle_privee_d_une_autre_passerelle_reste_fermee(monde):
    s = monde["service"]
    assert s.get(reverse("compagnonmeshtastic-avec-cle-privee", args=[monde["mt_ailleurs"].id])).status_code == 404
    assert s.get(reverse("compagnonmeshtastic-avec-cle-privee", args=[monde["mt_ici"].id])).status_code == 200
    # Le pont central, lui, tient tout.
    assert monde["pont"].get(
        reverse("compagnonmeshtastic-avec-cle-privee", args=[monde["mt_ailleurs"].id])).status_code == 200


@pytest.mark.django_db
def test_les_cles_de_canal_des_autres_structures_restent_fermees(monde):
    noms = {c["nom"] for c in monde["service"].get(reverse("canalmeshtastic-avec-cle")).data}
    assert noms == {"Equipe ici", "Fr_EMCOM"}
    assert {c["nom"] for c in monde["pont"].get(reverse("canalmeshtastic-avec-cle")).data} >= {
        "Equipe ici", "Equipe ailleurs", "Fr_EMCOM"}


@pytest.mark.django_db
def test_le_decodage_logiciel_ne_livre_que_ses_canaux(monde):
    s = monde["service"]
    assert s.get(reverse("compagnonmeshcore-canaux-pour-decodage-logiciel",
                         args=[monde["mc_ailleurs"].id])).status_code == 404
    r = s.get(reverse("compagnonmeshcore-canaux-pour-decodage-logiciel", args=[monde["mc_ici"].id]))
    assert r.status_code == 200
    assert {c["nom"] for c in r.data} == {"#entraide"}


@pytest.mark.django_db
def test_les_taches_d_une_autre_passerelle_ne_se_prennent_pas(monde):
    TacheAdminMeshtastic.objects.create(compagnon=monde["mt_ailleurs"], type_tache="LIRE_CONFIGURATION",
                                        statut="EN_ATTENTE")
    r = monde["service"].post("/api/taches-admin-meshtastic/prendre/",
                              {"compagnon": str(monde["mt_ailleurs"].id)}, format="json")
    assert r.status_code == 200 and r.data == []
    assert TacheAdminMeshtastic.objects.get().statut == "EN_ATTENTE"


@pytest.mark.django_db
def test_une_radio_deja_tenue_ne_change_pas_de_main(monde):
    r = monde["service"].post(reverse("compagnonmeshtastic-enregistrer-depuis-satellite"),
                              {"node_num": 0x5002, "nom": "Prise"}, format="json")
    assert r.status_code == 409
    monde["mt_ailleurs"].refresh_from_db()
    assert monde["mt_ailleurs"].institution_id == monde["ailleurs"].id and monde["mt_ailleurs"].satellite_id is None
    # La sienne se réenregistre comme avant.
    r = monde["service"].post(reverse("compagnonmeshtastic-enregistrer-depuis-satellite"),
                              {"node_num": 0x5001, "nom": "Radio d'ici"}, format="json")
    assert r.status_code == 200


@pytest.mark.django_db
def test_les_empreintes_qui_ne_voyagent_pas(monde, create_user):
    admin = create_user(username="admin-rattache@x.fr", email="admin-rattache@x.fr", type="ADMIN",
                        institution=monde["ici"])
    agent = create_user(username="agent-ici@x.fr", email="agent-ici@x.fr", type="AUT_LOCALE",
                        institution=monde["ici"])
    candidat = create_user(username="candidat@x.fr", email="candidat@x.fr", type="SECOURS")
    CandidatureAssociation.objects.create(institution=monde["ici"], utilisateur=candidat)
    url = reverse("satellite-comptes", args=[monde["satellite"].id])

    r = monde["service"].get(url)
    assert r.status_code == 200
    ids = {c["id"] for c in r.data["comptes"]}
    assert str(agent.id) in ids and str(admin.id) not in ids
    assert [c["password"] for c in r.data["candidats"]] == ["!"]

    # Validé par un administrateur : l'administrateur rattaché s'y connecte hors ligne.
    Satellite.objects.filter(pk=monde["satellite"].pk).update(valide_par_administrateur=True)
    assert str(admin.id) in {c["id"] for c in monde["service"].get(url).data["comptes"]}
