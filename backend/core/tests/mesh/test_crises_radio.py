"""Tablette de pilotage autonome (03/12/2026) : code radio des crises, annonces sur #ac-crises,
crises à proximité, rattachement au retour du réseau (core/crises_radio.py)."""
import pytest
from django.contrib.gis.geos import Point
from django.urls import reverse
from rest_framework.test import APIClient

from core import crises_radio as cr
from core.models import (
    CanalMeshCore, CompagnonMeshCore, ContactInstitution, Crisis, Institution, InstitutionType, MessageCanalMeshCore,
)


@pytest.fixture
def mairie(db):
    itype, _ = InstitutionType.objects.get_or_create(code="COMMUNE", defaults={"libelle": "Commune"})
    return Institution.objects.create(nom="Talence", type=itype, commune_code="33522")


@pytest.fixture
def pilote(create_user, mairie):
    u = create_user(username="pilote@talence.fr", email="pilote@talence.fr", type="AUT_LOCALE")
    ContactInstitution.objects.create(institution=mairie, utilisateur=u, actif=True)
    c = APIClient()
    c.force_authenticate(user=u)
    return c


@pytest.fixture
def crue(db):
    return Crisis.objects.create(name="Crue de l'Eau Bourde", type="INONDATION", location=Point(-0.59, 44.80, srid=4326))


@pytest.mark.django_db
class TestAnnonces:
    def test_code_stable_et_annonce_relue(self, crue):
        code = cr.assurer_code(crue)
        assert code == cr.assurer_code(crue) and code.startswith("C-") and len(code) == 6
        texte = cr.texte_annonce(crue, "PROD")
        lu = cr.lire_annonce("FR33BORD-SH5: " + texte)
        assert lu["code"] == code and lu["nom"] == "Crue de l'Eau Bourde"
        assert (lu["lat"], lu["lon"]) == (44.8, -0.59) and lu["canal"].startswith("#")
        assert len(texte.encode("utf-8")) < 130

    def test_annoncer_depose_sur_ac_crises_et_une_passerelle_l_emet_en_brut(self, crue, create_user):
        Crisis.objects.create(name="Exercice", type="AUTRE", location=Point(0, 45, srid=4326), essai=True)
        sh5 = CompagnonMeshCore.objects.create(nom="SH5", connexion_type="TCP", dernier_etat="CONNECTE", principal=True)
        assert cr.annoncer("PROD") == 1
        canal = CanalMeshCore.objects.get(nom="#ac-crises")
        assert canal.cle_partagee_hex == CanalMeshCore.derive_cle_publique("#ac-crises")
        pont = APIClient()
        pont.force_authenticate(user=create_user(username="pont-ac@x.fr", email="pont-ac@x.fr", type="ADMIN"))
        file = pont.get(reverse('messagecanalmeshcore-a-envoyer'), {"compagnon": str(sh5.id)}).data
        assert len(file) == 1 and "paquet_hex" in file[0]
        # Ni le canal de crise ni #ac-crises n'occupent d'emplacement sur une passerelle « brute ».
        a_installer = pont.get(reverse('compagnonmeshcore-canaux-a-provisionner', args=[sh5.id])).data
        assert not {c["nom"] for c in a_installer} & {"#ac-crises"}
        assert not any(c["nom"].startswith("#crise") for c in a_installer)


@pytest.mark.django_db
class TestProximiteEtRattachement:
    def test_proximite_trie_par_distance_avec_les_annonces_inconnues(self, pilote, crue):
        loin = Crisis.objects.create(name="Loin", type="AUTRE", location=Point(5.0, 45.0, srid=4326))
        canal = cr.canal_annonces("PROD")
        MessageCanalMeshCore.objects.create(canal=canal, direction="ENTRANT",
                                            contenu="TAB1: 🆘 C-ZZ99 · Feu de cuve · Incendie · 44.81,-0.58 · #ac-33-crise-talence")
        r = pilote.get(reverse("crisis-proximite"), {"lat": 44.80, "lon": -0.58, "rayon_km": 20})
        assert r.status_code == 200, r.data
        assert [c["id"] for c in r.data["crises"]] == [str(crue.id)]
        assert r.data["crises"][0]["distance_km"] < 2 and str(loin.id) not in str(r.data)
        assert [a["code"] for a in r.data["annonces_inconnues"]] == ["C-ZZ99"]

    def test_creer_hors_ligne_puis_rattacher_idempotent(self, pilote):
        corps = {"cle_client": "local-1234", "code_radio": "C-ZZ99", "nom": "Feu de cuve", "type": "AUTRE",
                 "lat": 44.81, "lon": -0.58}
        r = pilote.post(reverse("crisis-rattacher"), corps, format="json")
        assert r.status_code == 201, r.data
        assert r.data["code_radio"] == "C-ZZ99"
        assert pilote.post(reverse("crisis-rattacher"), corps, format="json").data["id"] == r.data["id"]
        assert Crisis.objects.filter(cle_client="local-1234").count() == 1

    def test_fusionner_avec_une_crise_existante(self, pilote, crue):
        r = pilote.post(reverse("crisis-rattacher"), {"cle_client": "local-9", "fusionner_avec": str(crue.id)}, format="json")
        assert r.status_code == 200 and r.data["id"] == str(crue.id)
        assert not Crisis.objects.filter(cle_client="local-9").exists()

    def test_citoyen_refuse(self, create_user):
        c = APIClient()
        c.force_authenticate(user=create_user(username="cit-cr@x.fr", email="cit-cr@x.fr", type="CITIZEN"))
        assert c.get(reverse("crisis-proximite"), {"lat": 44.8, "lon": -0.5}).status_code == 403
        assert c.post(reverse("crisis-rattacher"), {"cle_client": "x"}, format="json").status_code == 403
