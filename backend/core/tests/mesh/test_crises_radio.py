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


# ── Crise déclarée par radio (03/12/2026, « 2 + 1 ») ─────────────────────────────────────────

ANNONCE = "TAB1: 🆘 C-ZZ99 · Inondation Talence · Inondation · 44.81,-0.58 · #ac-33-crise-talence"


@pytest.fixture
def talence(db):
    from core.models import Commune
    return Commune.objects.update_or_create(code="33522", defaults=dict(
        nom="Talence", centre_latitude=44.808, centre_longitude=-0.588, departement_code="33"))[0]


@pytest.fixture
def pont(create_user):
    c = APIClient()
    c.force_authenticate(user=create_user(username="pont-decl@x.fr", email="pont-decl@x.fr", type="ADMIN"))
    return c


def _entendu(pont, contenu):
    canal = cr.canal_annonces("PROD")
    r = pont.post(reverse("messagecanalmeshcore-list"), {"canal": str(canal.id), "direction": "ENTRANT", "contenu": contenu},
                  format="json")
    assert r.status_code in (200, 201), r.data          # 200 : doublon radio reconnu
    return r


@pytest.mark.django_db
class TestDeclarationRadio:
    def test_annonce_inconnue_cree_la_crise_a_confirmer_et_alerte_la_mairie(self, pont, pilote, talence):
        from core.models import Notification
        _entendu(pont, ANNONCE)
        crise = Crisis.objects.get(code_radio="C-ZZ99")
        assert crise.declaration_radio == Crisis.DeclarationRadio.A_CONFIRMER
        assert crise.type == "INONDATION" and crise.zone_communes == ["33522"]
        canal = CanalMeshCore.objects.get(crise=crise)
        assert canal.nom == "#ac-33-crise-talence"
        assert canal.cle_partagee_hex == CanalMeshCore.derive_cle_publique("#ac-33-crise-talence")
        moi = ContactInstitution.objects.get(institution__commune_code="33522").utilisateur
        note = Notification.objects.get(utilisateur=moi)
        assert "Crise déclarée par radio" in note.titre and crise == note.crise
        # Cachée du public, visible de la cellule.
        assert APIClient().get(reverse("crisis-detail", args=[crise.id])).status_code == 404
        assert pilote.get(reverse("crisis-detail", args=[crise.id])).status_code == 200
        # Réentendue (annonce répétée) : pas de seconde crise ; jamais relayée par les passerelles.
        _entendu(pont, ANNONCE)
        assert Crisis.objects.filter(code_radio="C-ZZ99").count() == 1
        assert crise not in cr.crises_a_annoncer("PROD")

    def test_marqueurs_cai_crm_rattaches_par_le_code(self, pont, talence):
        from core.models import MarqueurTerrain
        _entendu(pont, ANNONCE)
        _entendu(pont, "TAB1: S:🏠:4:44.81200,-0.59000:CAI · Talence · C-ZZ99")
        _entendu(pont, "TAB1: S:🚒:2:44.80100,-0.57000:CRM · Talence · C-ZZ99")
        crise = Crisis.objects.get(code_radio="C-ZZ99")
        assert sorted(MarqueurTerrain.objects.filter(crise=crise).values_list("genre", flat=True)) == ["CAI", "CRM"]

    def test_rejeter_ferme_sans_bruit_et_detache_les_marqueurs(self, pont, pilote, talence):
        from core.models import MarqueurTerrain
        _entendu(pont, ANNONCE)
        _entendu(pont, "TAB1: S:🚨:1:44.81000,-0.58000:Crise déclarée · Talence · C-ZZ99")
        crise = Crisis.objects.get(code_radio="C-ZZ99")
        r = pilote.post(reverse("crisis-declaration-radio", args=[crise.id]), {"decision": "REJETER"}, format="json")
        assert r.status_code == 200, r.data
        crise.refresh_from_db()
        assert crise.declaration_radio == "REJETEE" and crise.end_date is not None and crise.essai
        assert MarqueurTerrain.objects.get().crise is None
        assert not CanalMeshCore.objects.filter(crise=crise, actif=True).exists()
        # Plus rien à trancher.
        assert pilote.post(reverse("crisis-declaration-radio", args=[crise.id]), {"decision": "CONFIRMER"},
                           format="json").status_code in (400, 404)

    def test_fusionner_puis_la_tablette_retrouve_la_crise_cible(self, pont, pilote, talence, crue):
        from core.models import MarqueurTerrain
        _entendu(pont, ANNONCE)
        _entendu(pont, "TAB1: S:🏠:4:44.81200,-0.59000:CAI · Talence · C-ZZ99")
        crise = Crisis.objects.get(code_radio="C-ZZ99")
        r = pilote.post(reverse("crisis-declaration-radio", args=[crise.id]), {"decision": "FUSIONNER", "cible": str(crue.id)},
                        format="json")
        assert r.status_code == 200, r.data
        assert MarqueurTerrain.objects.get().crise == crue
        assert CanalMeshCore.objects.get(nom="#ac-33-crise-talence").crise == crue
        r = pilote.post(reverse("crisis-rattacher"), {"cle_client": "local-9", "code_radio": "C-ZZ99"}, format="json")
        assert r.data["id"] == str(crue.id)

    def test_la_tablette_qui_rattache_confirme(self, pont, pilote, talence):
        _entendu(pont, ANNONCE)
        r = pilote.post(reverse("crisis-rattacher"), {"cle_client": "local-1", "code_radio": "C-ZZ99"}, format="json")
        crise = Crisis.objects.get(code_radio="C-ZZ99")
        assert r.data["id"] == str(crise.id) and crise.declaration_radio == "CONFIRMEE" and crise.cle_client == "local-1"
        assert APIClient().get(reverse("crisis-detail", args=[crise.id])).status_code == 200

    def test_une_autre_commune_ne_tranche_pas(self, pont, talence, create_user):
        itype, _ = InstitutionType.objects.get_or_create(code="COMMUNE", defaults={"libelle": "Commune"})
        autre = Institution.objects.create(nom="Pessac", type=itype, commune_code="33318")
        u = create_user(username="p@pessac.fr", email="p@pessac.fr", type="AUT_LOCALE")
        ContactInstitution.objects.create(institution=autre, utilisateur=u, actif=True)
        c = APIClient(); c.force_authenticate(user=u)
        _entendu(pont, ANNONCE)
        crise = Crisis.objects.get(code_radio="C-ZZ99")
        assert c.post(reverse("crisis-declaration-radio", args=[crise.id]), {"decision": "CONFIRMER"},
                      format="json").status_code == 403

    def test_pas_plus_de_cinq_declarations_par_heure(self, pont, talence):
        for i, code in enumerate(["C-AA22", "C-AA23", "C-AA24", "C-AA25", "C-AA26", "C-AA27"]):
            _entendu(pont, f"TAB{i}: 🆘 {code} · Essai {i} · Autre · 44.81,-0.58")
        assert Crisis.objects.exclude(declaration_radio="").count() == cr.DECLARATIONS_PAR_HEURE
