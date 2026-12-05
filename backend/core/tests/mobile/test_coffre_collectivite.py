"""Le coffre de la collectivité dans l'APK pilotage (04/12/2026, core/coffre_collectivite.py).

Ce que ces tests verrouillent :
1. Le coffre ne sert que la collectivité de l'appelant, à une tablette qui est la sienne.
2. Le registre des personnes vulnérables n'y entre qu'en comptes, jamais un nom ; une petite
   case s'affiche « moins de 3 ».
3. « Inchangé » quand la tablette a déjà la version ; l'échéance repart quand même.
4. Une tablette perdue reçoit « effacer », ici comme à sa présentation, même après une
   déconnexion ; les sessions du titulaire sont révoquées.
5. Chaque contenu servi laisse une ligne de main courante.
"""
import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import notifications_application as moteur
from core.models import (
    AppareilMobile, AuditLog, HabilitationRegistreVulnerables, Institution, InstitutionType, PersonneVulnerable,
    QualiteDesignataire, TypeVulnerabilite, VERSION_ENGAGEMENT_SECRET_REGISTRE, Zone,
)

COMMUNE = "38185"
URL = "/api/mon-coffre/"


@pytest.fixture
def mairie(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE_COFFRE", defaults={"libelle": "Mairie"})
    return Institution.objects.create(nom="Mairie du coffre", type=itype, commune_code=COMMUNE)


@pytest.fixture
def autre_mairie(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE_COFFRE", defaults={"libelle": "Mairie"})
    return Institution.objects.create(nom="Autre mairie", type=itype, commune_code="38000")


def _agent(create_user, institution, nom, type="AUT_LOCALE"):
    u = create_user(username=nom, email=nom, type=type)
    u.institution = institution
    u.save()
    return u


@pytest.fixture
def maire(create_user, mairie):
    u = _agent(create_user, mairie, "maire@coffre.fr")
    HabilitationRegistreVulnerables.objects.create(
        institution=mairie, utilisateur=u, accordee_par=u, qualite_accordant=QualiteDesignataire.MAIRE,
        attestation_accordant=True)
    u.engagement_secret_registre_le = timezone.now()
    u.engagement_secret_registre_version = VERSION_ENGAGEMENT_SECRET_REGISTRE
    u.save()
    return u


def _client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def _tablette(u, suffixe="a"):
    return moteur.enregistrer_appareil(u, f"tablette-{suffixe}-{u.id}"[:64], "ANDROID", "0.48.0")


def _inscrire(mairie, quartier, categorie, n):
    for i in range(n):
        p = PersonneVulnerable.objects.create(
            institution_declarante=mairie, commune_code=COMMUNE, zone=quartier, nom=f"Nom{i}", prenom="Prenom",
            adresse=f"{i} rue Secrète", telephone="0600000000", mode_consentement="VOLONTAIRE")
        p.categories.add(categorie)


@pytest.mark.django_db
class TestContenu:

    def test_le_plan_de_sa_collectivite_et_des_comptes_sans_nom(self, maire, mairie):
        centre = Zone.objects.create(nom="Centre", institution=mairie)
        mobilite, _ = TypeVulnerabilite.objects.get_or_create(nom="Mobilité réduite")
        _inscrire(mairie, centre, mobilite, 4)
        _inscrire(mairie, None, mobilite, 1)
        t = _tablette(maire)

        r = _client(maire).get(URL, {"installation": t.installation})

        assert r.status_code == 200, r.data
        assert r.data["institution"]["nom"] == "Mairie du coffre"
        assert "pcs" in r.data and r.data["version"] and r.data["expire_le"]
        assert {"quartier": "Centre", "categorie": "Mobilité réduite", "nombre": 4, "moins_de": None} in r.data["vulnerables"]
        assert {"quartier": "Sans quartier", "categorie": "Mobilité réduite", "nombre": None, "moins_de": 3} in r.data["vulnerables"]
        brut = str(r.data)
        assert "Nom0" not in brut and "rue Secrète" not in brut and "0600000000" not in brut
        assert AuditLog.objects.filter(objet_type="CoffreCollectivite", objet_id=str(t.id)).count() == 1

    def test_sans_droit_sur_le_registre_pas_de_comptes(self, create_user, mairie):
        agent = _agent(create_user, mairie, "agent@coffre.fr")
        t = _tablette(agent)
        r = _client(agent).get(URL, {"installation": t.installation})
        assert r.status_code == 200 and r.data["vulnerables"] is None

    def test_meme_version_inchange_sans_nouvelle_trace(self, maire):
        t = _tablette(maire)
        premiere = _client(maire).get(URL, {"installation": t.installation}).data
        r = _client(maire).get(URL, {"installation": t.installation, "version": premiere["version"]})
        assert r.data["inchange"] is True and r.data["expire_le"] and "pcs" not in r.data
        assert AuditLog.objects.filter(objet_type="CoffreCollectivite").count() == 1
        t.refresh_from_db()
        assert t.coffre_synchro_le is not None


@pytest.mark.django_db
class TestAcces:

    def test_citoyen_refuse(self, create_user):
        citoyen = create_user(username="citoyen@coffre.fr", email="citoyen@coffre.fr", type="CITIZEN")
        t = _tablette(citoyen)
        assert _client(citoyen).get(URL, {"installation": t.installation}).status_code == 403

    def test_tablette_d_un_autre_compte_refusee(self, maire, create_user, mairie):
        collegue = _agent(create_user, mairie, "collegue@coffre.fr")
        t = _tablette(collegue)
        assert _client(maire).get(URL, {"installation": t.installation}).status_code == 403


@pytest.mark.django_db
class TestTablettePerdue:

    def test_declaree_perdue_effacer_partout_et_sessions_revoquees(self, maire, create_user, mairie):
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
        from rest_framework_simplejwt.tokens import RefreshToken

        agent = _agent(create_user, mairie, "perdu@coffre.fr")
        t = _tablette(agent)
        RefreshToken.for_user(agent)

        r = _client(maire).post(f"/api/appareils-collectivite/{t.id}/perdu/")

        assert r.status_code == 200
        assert BlacklistedToken.objects.filter(token__user=agent).count() == 1
        assert _client(agent).get(URL, {"installation": t.installation}).data == {"effacer": True}
        presente = _client(agent).post("/api/mon-appareil/", {"installation": t.installation}, format="json")
        assert presente.data["effacer"] is True
        # La déconnexion ne fait pas oublier l'ordre.
        moteur.oublier_appareil(agent, t.installation)
        assert AppareilMobile.objects.filter(pk=t.pk).exists()
        assert AuditLog.objects.filter(objet_type="AppareilMobile", objet_id=str(t.id)).exists()

    def test_effacement_confirme_puis_plus_d_annulation(self, maire):
        t = _tablette(maire)
        _client(maire).post(f"/api/appareils-collectivite/{t.id}/perdu/")
        assert _client(maire).post(f"{URL}efface/", {"installation": t.installation}, format="json").status_code == 204
        lignes = _client(maire).get("/api/appareils-collectivite/").data
        assert [l["etat"] for l in lignes] == ["EFFACE"]
        assert _client(maire).delete(f"/api/appareils-collectivite/{t.id}/perdu/").status_code == 409

    def test_retrouvee_avant_effacement_annulable(self, maire):
        t = _tablette(maire)
        _client(maire).post(f"/api/appareils-collectivite/{t.id}/perdu/")
        assert _client(maire).delete(f"/api/appareils-collectivite/{t.id}/perdu/").status_code == 204
        t.refresh_from_db()
        assert t.perdu_le is None

    def test_tablette_d_une_autre_collectivite_introuvable(self, maire, create_user, autre_mairie):
        etranger = _agent(create_user, autre_mairie, "etranger@coffre.fr")
        t = _tablette(etranger)
        assert _client(maire).post(f"/api/appareils-collectivite/{t.id}/perdu/").status_code == 404
        assert _client(maire).get("/api/appareils-collectivite/").data == []


@pytest.mark.django_db
class TestListeDesTablettes:
    """05/12/2026 : la même tablette apparaissait plusieurs fois (APK intervenant et pilotage du
    même téléphone, réinstallation, navigateurs d'essai)."""

    def _presenter(self, u, installation, application="", plateforme="ANDROID"):
        return _client(u).post("/api/mon-appareil/", {
            "installation": installation, "plateforme": plateforme, "version": "0.48.3",
            "application": application}, format="json")

    def test_l_application_est_retenue_et_dit_le_poste(self, maire):
        self._presenter(maire, "pilotage-0123456789", "assista-crise.pilotage")
        self._presenter(maire, "intervenant-0123456789", "assista-crise.intervenant")
        self._presenter(maire, "navigateur-0123456789", "web.terrain", plateforme="WEB")
        # Une ancienne version, qui ne la dit pas, ne l'efface pas.
        self._presenter(maire, "pilotage-0123456789", "")
        postes = {l["application"]: l["poste"] for l in _client(maire).get("/api/appareils-collectivite/").data}
        assert postes == {"assista-crise.pilotage": "PILOTAGE", "assista-crise.intervenant": "INTERVENANT",
                          "web.terrain": "NAVIGATEUR"}

    def test_installation_remplacee_et_installation_muette_ne_sont_plus_actives(self, maire):
        ancienne = _tablette(maire, "ancienne")
        AppareilMobile.objects.filter(pk=ancienne.pk).update(dernier_contact=timezone.now() - datetime.timedelta(hours=2))
        neuve = _tablette(maire, "neuve")
        muette = moteur.enregistrer_appareil(maire, "muette-0123456789", "WEB", "pwa")
        AppareilMobile.objects.filter(pk=muette.pk).update(dernier_contact=timezone.now() - datetime.timedelta(days=40))
        lignes = {l["id"]: l for l in _client(maire).get("/api/appareils-collectivite/").data}
        assert lignes[neuve.id]["active"] is True
        assert lignes[ancienne.id]["active"] is False and lignes[ancienne.id]["remplacee"] is True
        assert lignes[muette.id]["active"] is False and lignes[muette.id]["remplacee"] is False

    def test_plan_efface_sans_echeance(self, maire):
        t = _tablette(maire)
        _client(maire).get(URL, {"installation": t.installation})
        _client(maire).post(f"/api/appareils-collectivite/{t.id}/perdu/")
        _client(maire).post(f"{URL}efface/", {"installation": t.installation}, format="json")
        assert _client(maire).get("/api/appareils-collectivite/").data[0]["coffre_expire_le"] is None

    def test_retirer_une_ancienne_installation_mais_pas_une_tablette_perdue(self, maire):
        vieille, perdue = _tablette(maire, "vieille"), _tablette(maire, "perdue")
        _client(maire).post(f"/api/appareils-collectivite/{perdue.id}/perdu/")
        assert _client(maire).delete(f"/api/appareils-collectivite/{vieille.id}/").status_code == 204
        assert _client(maire).delete(f"/api/appareils-collectivite/{perdue.id}/").status_code == 409
        assert list(AppareilMobile.objects.filter(utilisateur=maire)) == [perdue]
        assert AuditLog.objects.filter(objet_type="AppareilMobile", objet_id=str(vieille.id),
                                       action__code="SUPPRESSION").exists()

    def test_retirer_chez_une_autre_collectivite_introuvable(self, maire, create_user, autre_mairie):
        t = _tablette(_agent(create_user, autre_mairie, "loin@coffre.fr"))
        assert _client(maire).delete(f"/api/appareils-collectivite/{t.id}/").status_code == 404
