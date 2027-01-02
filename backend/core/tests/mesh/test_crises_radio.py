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

    @pytest.mark.parametrize("departements, attendu", [
        (["33"], "Gironde"), (["24", "33", "40"], "Dordogne, Gironde, Landes"),
        (["17", "33", "40", "64"], "dép. 17, 33, 40, 64"), (["17", "24", "33", "40", "47", "64"], "6 départements")])
    def test_un_territoire_remplace_la_position(self, crue, departements, attendu):
        crue.zone_departements, crue.type = departements, "TEMPETE"
        crue.save()
        texte = cr.texte_annonce(crue, "PROD")
        assert f" · Tempête · {attendu} · #" in texte and "44.80" not in texte
        assert len(texte.encode("utf-8")) < 130
        lu = cr.lire_annonce("FR33BORD-SH5: " + texte)
        assert (lu["lat"], lu["lon"], lu["territoire"]) == (None, None, attendu) and lu["canal"].startswith("#")

    def test_france_entiere(self, crue):
        from core.territoire_crise import metropole
        crue.zone_departements = sorted(metropole())
        assert cr.territoire_annonce(crue) == "France métropolitaine"
        assert cr.lire_annonce("🆘 C-ZZ98 · Crue · Inondation · #crisecrue") is None

    def test_un_territoire_entendu_ne_cree_pas_de_crise(self, db):
        canal = cr.canal_annonces("PROD")
        m = MessageCanalMeshCore.objects.create(canal=canal, direction="ENTRANT",
                                                contenu="X: 🆘 C-ZZ98 · Faux · Tempête · France métropolitaine · #faux")
        assert cr.declaration_entendue(m) is None and not Crisis.objects.filter(code_radio="C-ZZ98").exists()

    def test_proximite_donne_le_territoire_sans_distance(self, pilote, crue):
        from core.territoire_crise import contour
        crue.zone_departements, crue.zone_secteurs = ["33"], contour({"33"})
        crue.save()
        c = pilote.get(reverse("crisis-proximite"), {"lat": 44.80, "lon": -0.58, "rayon_km": 20}).data["crises"][0]
        assert c["territoire"] == "Gironde" and "distance_km" not in c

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

    def test_le_plafond_d_un_departement_ne_ferme_pas_les_autres(self, pont, talence):
        """Cinq annonces (vraies ou fausses) en Gironde ne font pas ignorer la déclaration d'un
        poste de commandement du Finistère (22/12/2026)."""
        from core.models import Commune

        Commune.objects.update_or_create(code="29027", defaults=dict(
            nom="Châteauneuf-du-Faou", centre_latitude=48.187, centre_longitude=-3.814, departement_code="29"))
        for i, code in enumerate(["C-AA22", "C-AA23", "C-AA24", "C-AA25", "C-AA26", "C-AA27"]):
            _entendu(pont, f"TAB{i}: 🆘 {code} · Essai {i} · Autre · 44.81,-0.58")
        _entendu(pont, "TAB9: 🆘 C-BB22 · Crue Aulne · Inondation · 48.19,-3.81")
        assert Crisis.objects.filter(code_radio="C-BB22").exists()
        assert not Crisis.objects.filter(code_radio="C-AA27").exists()


# ══ États sur la radio, Meshtastic, marqueurs ↔ signalements (03/12/2026) ═══════════════════

def _sortants(texte_contient):
    from core.models import MessageCanalMeshtastic
    mc = [m.contenu for m in MessageCanalMeshCore.objects.filter(direction="SORTANT", canal__nom="#ac-crises")]
    mt = [m.contenu for m in MessageCanalMeshtastic.objects.filter(direction="SORTANT", canal__nom="Fr_EMCOM")]
    return [t for t in mc if texte_contient in t], [t for t in mt if texte_contient in t]


@pytest.mark.django_db
class TestEtatsSurLaRadio:
    def test_lire_les_etats(self):
        assert cr.lire_etat("✅ C-7K3Q confirmée") == {"etat": "CONFIRMEE", "code": "C-7K3Q", "cible": None, "canal": None}
        assert cr.lire_etat("SH5: 🔀 C-7K3Q → C-2B9F · #ac-33-crise-talence") == {
            "etat": "FUSIONNEE", "code": "C-7K3Q", "cible": "C-2B9F", "canal": "#ac-33-crise-talence"}
        assert cr.lire_etat("❌ C-7K3Q rejetée")["etat"] == "REJETEE"
        assert cr.lire_etat("🏁 C-7K3Q terminée")["etat"] == "TERMINEE"
        assert cr.lire_etat("S:✅:0:44.8,-0.5:axe libre") is None
        assert cr.lire_etat("🔀 C-7K3Q rejetée") is None

    def test_confirmer_annonce_sur_les_deux_protocoles(self, pont, pilote, talence, django_capture_on_commit_callbacks):
        _entendu(pont, ANNONCE)
        crise = Crisis.objects.get(code_radio="C-ZZ99")
        with django_capture_on_commit_callbacks(execute=True):
            pilote.post(reverse("crisis-declaration-radio", args=[crise.id]), {"decision": "CONFIRMER"}, format="json")
        assert _sortants("✅ C-ZZ99 confirmée") == (["✅ C-ZZ99 confirmée"], ["✅ C-ZZ99 confirmée"])

    def test_fusion_annonce_la_cible_et_son_canal(self, pont, pilote, talence, crue, django_capture_on_commit_callbacks):
        _entendu(pont, ANNONCE)
        crise = Crisis.objects.get(code_radio="C-ZZ99")
        with django_capture_on_commit_callbacks(execute=True):
            pilote.post(reverse("crisis-declaration-radio", args=[crise.id]), {"decision": "FUSIONNER", "cible": str(crue.id)},
                        format="json")
        crue.refresh_from_db()
        mc, mt = _sortants("🔀 C-ZZ99")
        assert len(mc) == 1 and len(mt) == 1
        lu = cr.lire_etat(mc[0])
        assert lu["cible"] == crue.code_radio and lu["canal"] == "#ac-33-crise-talence"

    def test_rejet_et_cloture_annonces(self, pont, pilote, talence, crue, django_capture_on_commit_callbacks):
        from core.cloture_crise import cloturer
        _entendu(pont, ANNONCE)
        crise = Crisis.objects.get(code_radio="C-ZZ99")
        with django_capture_on_commit_callbacks(execute=True):
            pilote.post(reverse("crisis-declaration-radio", args=[crise.id]), {"decision": "REJETER"}, format="json")
        assert _sortants("❌ C-ZZ99 rejetée")[0]
        cr.assurer_code(crue)
        cloturer(crue)
        assert _sortants(f"🏁 {crue.code_radio} terminée")[1]
        # Une crise jamais annoncée (sans code) ne dit rien.
        muette = Crisis.objects.create(name="Muette", type="AUTRE", location=Point(0, 45, srid=4326))
        cloturer(muette)
        assert not _sortants("Muette")[0]


@pytest.mark.django_db
class TestMeshtastic:
    def test_une_passerelle_meshtastic_entend_la_declaration(self, pont, talence):
        from core.models import MessageCanalMeshtastic
        canal = cr.canal_annonces_meshtastic("PROD")
        assert canal.nom == "Fr_EMCOM" and canal.psk_hex == "01"
        r = pont.post(reverse("messagecanalmeshtastic-list"), {"canal": str(canal.id), "direction": "ENTRANT",
                                                                "contenu": ANNONCE}, format="json")
        assert r.status_code in (200, 201), r.data
        crise = Crisis.objects.get(code_radio="C-ZZ99")
        assert crise.declaration_radio == "A_CONFIRMER"
        assert MessageCanalMeshtastic.objects.filter(canal=canal).exists()

    def test_les_annonces_partent_aussi_sur_meshtastic(self, crue):
        assert cr.annoncer("PROD") == 1
        assert len(_sortants("🆘")[1]) == 1

    def test_les_rappels_sont_espaces_sur_fr_emcom(self, crue):
        cr.annoncer("PROD")
        cr.annoncer("PROD")
        assert len(_sortants("🆘")[0]) == 2          # #ac-crises : à chaque tour
        assert len(_sortants("🆘")[1]) == 1          # Fr_EMCOM : une fois par RAPPEL_FR_EMCOM_HEURES

    def test_fr_emcom_existant_sans_cle_recoit_la_cle_gaulix(self, db):
        from core.models import CanalMeshtastic
        ancien = CanalMeshtastic.objects.create(nom="Fr_EMCOM", environment="PROD")
        assert cr.canal_annonces_meshtastic("PROD").pk == ancien.pk
        ancien.refresh_from_db()
        assert ancien.psk_hex == "01"

    def test_l_ancien_canal_accrises_reste_reconnu(self, db):
        from core.models import CanalMeshtastic
        assert cr.est_canal_annonces(CanalMeshtastic(nom="accrises"))
        assert cr.est_canal_annonces(CanalMeshtastic(nom="Fr_EMCOM"))

    def test_le_plan_d_une_passerelle_locale_sert_fr_emcom(self, mairie):
        from core.canaux_locaux import canaux_du_perimetre, plan_canaux
        from core.models import CompagnonMeshtastic
        compagnon = CompagnonMeshtastic.objects.create(nom="Relais mairie", institution=mairie, node_num=4242)
        cr.canal_annonces_meshtastic("PROD")
        plan = plan_canaux(compagnon, "PROD")
        emcom = [e for e in plan if e["nom"] == "Fr_EMCOM"][0]
        assert emcom["psk_hex"] == "01" and emcom["disponible"]
        assert not [e for e in plan if e["role"] == "annonces"]
        assert not canaux_du_perimetre(compagnon).filter(nom="Fr_EMCOM").exists()

    def test_une_passerelle_locale_n_emet_sur_fr_emcom_que_ses_crises(self, crue, mairie):
        from core.canaux_locaux import messages_a_diffuser
        from core.models import CompagnonMeshtastic, ImplicationInstitution, StatutImplication
        compagnon = CompagnonMeshtastic.objects.create(nom="Relais mairie", institution=mairie, node_num=4243)
        cr.annoncer("PROD")

        def sur_emcom():
            return [m.contenu for m in messages_a_diffuser(compagnon) if m.canal.nom == "Fr_EMCOM"]

        assert sur_emcom() == []                      # crise d'une autre commune : pas relayée
        ImplicationInstitution.objects.create(institution=mairie, crise=crue, actif=True,
                                              statut=StatutImplication.VALIDEE)
        assert len(sur_emcom()) == 1 and "🆘" in sur_emcom()[0]


@pytest.mark.django_db
class TestMarqueursEtSignalements:
    @pytest.fixture
    def types(self, db):
        from core.models import InformationType
        for t in ("Route barrée", "Départ de feu", "Inondation / montée des eaux", "Danger imminent", "Information utile"):
            InformationType.objects.get_or_create(type=t)

    def _marqueur(self, crue, emoji, note, lat=44.80, lon=-0.59, source="MESHCORE"):
        from core import marqueurs_terrain as mt
        return mt.enregistrer("PROD", emoji, lat, lon, note, crise=crue, source=source)[0]

    def test_un_feu_entendu_devient_un_signalement_sans_doublon_de_marqueur(self, crue, types, talence,
                                                                             django_capture_on_commit_callbacks):
        from core.models import Information, MarqueurTerrain
        with django_capture_on_commit_callbacks(execute=True):
            m = self._marqueur(crue, "🔥", "feu de broussailles")
        info = Information.objects.get()
        assert str(info.information_type) == "Départ de feu" and info.title == "Feu : feu de broussailles"
        assert info.crisis == crue and info.commune_code == "33522" and info.actif
        m.refresh_from_db()
        assert m.signalement_id == info.id and MarqueurTerrain.objects.count() == 1

    def test_objet_regroupement_et_cai_restent_des_marqueurs_seuls(self, crue, types):
        from core.models import Information
        self._marqueur(crue, "📦", "véhicule abandonné")
        self._marqueur(crue, "⛺", "", lat=44.81)
        self._marqueur(crue, "🏠", "CAI · Talence · C-ZZ99", lat=44.82)
        assert not Information.objects.exists()

    def test_une_route_garde_son_signalement_puis_l_axe_libere_le_ferme(self, crue, types,
                                                                         django_capture_on_commit_callbacks):
        from core.models import Information
        with django_capture_on_commit_callbacks(execute=True):
            self._marqueur(crue, "⛔", "2 sens · arbre en travers")
            self._marqueur(crue, "🚧", "1 file, 1 sens · arbre en travers")
        info = Information.objects.get()
        assert info.title.startswith("1 file fermée dans 1 sens") and info.actif
        with django_capture_on_commit_callbacks(execute=True):
            self._marqueur(crue, "✅", "")
        info.refresh_from_db()
        assert not info.actif and Information.objects.count() == 1

    def test_la_regulation_clot_le_marqueur_et_son_signalement(self, crue, types, create_user,
                                                                django_capture_on_commit_callbacks):
        from core.models import Information
        with django_capture_on_commit_callbacks(execute=True):
            m = self._marqueur(crue, "⚠️", "câble au sol", source="SITE")
        admin = create_user(username="regul-sig@x.fr", email="regul-sig@x.fr", type="ADMIN")
        c = APIClient(); c.force_authenticate(user=admin)
        r = c.patch(reverse("marqueur_terrain", args=[m.id]), {"decision": "CLOS"}, format="json")
        assert r.status_code == 200, r.data
        assert not Information.objects.get().actif

    def test_cai_deplace_remplace_puis_ferme(self, crue):
        from core.models import MarqueurTerrain
        a = self._marqueur(crue, "🏠", "CAI · Talence · C-ZZ99")
        b = self._marqueur(crue, "🏠", "CAI · Talence · C-ZZ99", lat=44.83)
        autre = self._marqueur(crue, "🏠", "CAI du lycée", lat=44.85)
        a.refresh_from_db()
        assert not a.actif and b.remplace == a and b.actif and autre.actif
        c = self._marqueur(crue, "🏠", "CAI · Talence · C-ZZ99 · fermé", lat=44.83)
        b.refresh_from_db()
        assert not b.actif and not c.actif
        assert list(MarqueurTerrain.objects.filter(genre="CAI", actif=True)) == [autre]

    def test_un_secours_entendu_leve_l_alerte_sos(self, crue):
        from core.models import AlerteMeshSOS
        self._marqueur(crue, "🆘", "personne bloquée sur le toit")
        alerte = AlerteMeshSOS.objects.get()
        assert alerte.environment == "PROD" and "personne bloquée" in alerte.contenu
        # Posé depuis le site : pas d'alerte SOS (la régulation est prévenue comme avant).
        self._marqueur(crue, "🆘", "autre", lat=44.9, source="SITE")
        assert AlerteMeshSOS.objects.count() == 1
