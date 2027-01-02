"""Le tableau « Qui est prévenu » des alertes automatiques (01/01/2027, core/destinataires_alerte.py)."""
import datetime

import pytest
from django.core import mail
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from core import alertes_naturelles as an
from core import destinataires_alerte as da
from core.models import (
    AlerteNaturelle, AstreintePCS, Commune, ContactInstitution, DestinataireAlerte, DossierPCS, Institution,
    InstitutionType, Notification, RegleAlerte, TitulaireAlerte, User, UserRole,
)

pytestmark = pytest.mark.django_db
URL = "/api/alertes-automatiques/destinataires/"


@pytest.fixture(autouse=True)
def _cache_vide():
    cache.clear()


@pytest.fixture
def mairie():
    type_, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    Commune.objects.update_or_create(code="40295", defaults={
        "nom": "Saugnac-et-Muret", "centre_latitude": 44.37, "centre_longitude": -0.86, "departement_code": "40"})
    institution = Institution.objects.create(nom="Mairie du tableau", type=type_, commune_code="40295", departement_code="40")
    RegleAlerte.objects.filter(institution=institution).delete()
    for code in ("PLUIE", "CUMUL_PLUIE"):
        RegleAlerte.objects.create(institution=institution, phenomene=code, actif=True)
    return institution


def compte(institution, nom, principal=False, role=UserRole.LOCAL_AUTHORITY):
    u = User.objects.create_user(username=f"{nom}@essai.test", email=f"{nom}@essai.test", password="x", first_name=nom.title(),
                                 last_name="Essai", type=role, institution=institution)
    ContactInstitution.objects.update_or_create(institution=institution, utilisateur=u,
                                                defaults={"actif": True, "contact_principal": principal})
    return u


def ligne(institution, titulaires=(), **champs):
    genre = champs.pop("genre", "PERSONNE")
    d = DestinataireAlerte.objects.create(institution=institution, genre=genre, **champs)
    for t in titulaires:
        TitulaireAlerte.objects.create(destinataire=d, **t)
    return d


def prevenir(institution, phenomene="PLUIE", niveau="ALERTE"):
    alerte = AlerteNaturelle.objects.create(institution=institution, phenomene=phenomene, niveau=niveau, cle=f"c-{phenomene}-{niveau}",
                                            titre="Pluie à Saugnac", detail="Détail.", emise_le=timezone.now())
    regle = RegleAlerte.objects.get(institution=institution, phenomene=phenomene)
    mail.outbox.clear()
    assert an.prevenir_alerte(alerte.pk, regle.pk)
    alerte.refresh_from_db()
    return alerte.bilan, sorted(a for m in mail.outbox for a in m.to)


def test_tableau_vide_rien_ne_change(mairie):
    compte(mairie, "maire", True)
    compte(mairie, "adjoint")
    bilan, adresses = prevenir(mairie)
    assert adresses == ["adjoint@essai.test", "maire@essai.test"]
    assert "rattrapage" not in bilan


def test_sans_reglage_tous_les_comptes_d_une_mairie(mairie):
    """Contacts, et comptes rattachés sans fiche de contact ; jamais quelqu'un qui est parti."""
    compte(mairie, "maire", True)
    seul, parti = compte(mairie, "agent", role=UserRole.SIMPLE_USER), compte(mairie, "parti")
    ContactInstitution.objects.filter(utilisateur=seul).delete()
    User.objects.filter(pk=seul.pk).update(institution=mairie)          # retirer la fiche détache le compte
    ContactInstitution.objects.filter(utilisateur=parti).update(actif=False)
    assert prevenir(mairie)[1] == ["agent@essai.test", "maire@essai.test"]


def test_ni_satellite_ni_compte_machine(mairie):
    """02/01/2027 : l'adresse interne d'un satellite faisait échouer un courriel à chaque alerte."""
    from core.models import Satellite
    from core.destinataires_alerte import comptes_de
    humain = compte(mairie, "humain")
    service, pont, machine = (compte(mairie, n) for n in ("service", "pont", "machine"))
    Satellite.objects.create(institution=mairie, nom="Satellite", profil="FULL", compte_service=service)
    type(pont).objects.filter(pk=pont.pk).update(compte_service_pont=True)
    type(machine).objects.filter(pk=machine.pk).update(compte_machine=True)
    assert set(comptes_de(mairie)) == {humain.pk}


def test_sans_reglage_les_cadres_d_une_association(mairie):
    mairie.type, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    mairie.save()
    president = compte(mairie, "president")
    compte(mairie, "benevole", role=UserRole.SIMPLE_USER)
    # Aucun cadre désigné : tout le monde, plutôt que personne.
    assert len(prevenir(mairie)[1]) == 2
    ContactInstitution.objects.filter(utilisateur=president).update(membre_bureau=True)
    assert prevenir(mairie, niveau="EXCEPTIONNEL")[1] == ["president@essai.test"]


def test_sans_reglage_les_cadres_d_une_coordination(mairie):
    from core.models import Team
    mairie.type, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    mairie.save()
    cadre, membre, ailleurs = (compte(mairie, n) for n in ("cadre", "membre", "ailleurs"))
    equipe = Team.objects.create(name="CD 40", institution=mairie, echelon="DEPARTEMENTAL", territoire_code="40")
    equipe.members.add(cadre, membre)
    regle = RegleAlerte.objects.create(institution=mairie, equipe=equipe, phenomene="PLUIE", actif=True)
    assert {u.pk for u in an.destinataires(regle)} == {cadre.pk, membre.pk}
    equipe.membres_encadrement.add(cadre)
    assert [u.pk for u in an.destinataires(regle)] == [cadre.pk]
    # Le tableau de la coordination ne propose que les siens, et l'emporte.
    assert ailleurs.pk not in da.comptes_de(mairie, equipe)
    ligne(mairie, [{"utilisateur": membre}], equipe=equipe)
    joignables, rattraper = da.pour_alerte(regle, "ALERTE")
    assert [j.utilisateur.pk for j in joignables] == [membre.pk] and rattraper is False
    assert [u.pk for u in da.rattrapage(regle)] == [cadre.pk]


def test_chacun_ses_alertes(mairie):
    maire, adjoint = compte(mairie, "maire", True), compte(mairie, "adjoint")
    ligne(mairie, [{"utilisateur": maire}])
    ligne(mairie, [{"utilisateur": adjoint}], toutes=False, phenomenes=["CUMUL_PLUIE"])
    assert prevenir(mairie)[1] == ["maire@essai.test"]
    assert prevenir(mairie, "CUMUL_PLUIE")[1] == ["adjoint@essai.test", "maire@essai.test"]
    assert set(Notification.objects.values_list("utilisateur__email", flat=True)) >= {"maire@essai.test"}


def test_alerte_que_personne_n_a_choisie_va_aux_contacts(mairie):
    maire = compte(mairie, "maire", True)
    compte(mairie, "adjoint")
    ligne(mairie, [{"utilisateur": maire}], toutes=False, phenomenes=["CUMUL_PLUIE"])
    bilan, adresses = prevenir(mairie)
    assert adresses == ["adjoint@essai.test", "maire@essai.test"] and bilan["rattrapage"] == 2


def test_exceptionnel_seulement_est_un_choix_pas_un_oubli(mairie):
    maire = compte(mairie, "maire", True)
    ligne(mairie, [{"utilisateur": maire}], exceptionnel_seulement=True)
    bilan, adresses = prevenir(mairie)
    assert adresses == [] and bilan["personnes"] == 0 and "rattrapage" not in bilan
    assert prevenir(mairie, niveau="EXCEPTIONNEL")[1] == ["maire@essai.test"]


def test_role_tenu_par_periodes(mairie):
    compte(mairie, "maire", True)
    jour = timezone.localdate()
    un = datetime.timedelta(days=1)
    ligne(mairie, [
        {"nom": "Hier", "courriel": "hier@essai.test", "debut": jour - 7 * un, "fin": jour - un},
        {"nom": "Ce jour", "courriel": "jour@essai.test", "debut": jour, "fin": jour},
        {"nom": "Demain", "courriel": "demain@essai.test", "debut": jour + un}], genre="ROLE", libelle="Technicien")
    bilan, adresses = prevenir(mairie)
    assert adresses == ["jour@essai.test"] and bilan["personnes"] == 1


def test_role_tenu_par_personne_secours(mairie):
    compte(mairie, "maire", True)
    hier = timezone.localdate() - datetime.timedelta(days=1)
    ligne(mairie, [{"nom": "Hier", "courriel": "hier@essai.test", "fin": hier}], genre="ROLE", libelle="Technicien")
    bilan, adresses = prevenir(mairie)
    assert adresses == ["maire@essai.test"] and bilan["rattrapage"]


@pytest.mark.parametrize("courriel, par_application", [("elu@essai.test", 1), ("", 1), ("dehors@essai.test", 0)])
def test_astreinte_du_plan(mairie, courriel, par_application):
    """Retrouvée par l'adresse, sinon par le nom ; sans compte, le courriel du planning."""
    elu = compte(mairie, "elu")
    compte(mairie, "maire", True)
    jour = timezone.localdate()
    dossier, _ = DossierPCS.objects.get_or_create(institution=mairie, environment="PROD")
    AstreintePCS.objects.create(dossier=dossier, personne=da.nom_de(elu), courriel=courriel, debut=jour, fin=jour)
    ligne(mairie, genre="ASTREINTE")
    bilan, adresses = prevenir(mairie)
    assert bilan["notifications"] == par_application
    assert adresses == [courriel or "elu@essai.test"]


def fonction(u, texte):
    c = ContactInstitution.objects.get(utilisateur=u)
    c.fonction = texte
    c.save()


def test_astreinte_vide_rattrapage_non_desactivable(mairie):
    """Élus et responsables, même s'ils ont tout coupé chez eux et si une autre personne est
    déjà prévenue ; ni l'employé, ni le bénévole."""
    from core.models import PreferencesAlertes
    simple = UserRole.SIMPLE_USER
    compte(mairie, "maire", True)
    fonction(compte(mairie, "elue", role=simple), "Conseillère municipale")
    fonction(compte(mairie, "secretariat", role=simple), "Adjoint administratif")
    fonction(compte(mairie, "magasinier"), "Magasinier")
    compte(mairie, "benevole", role=simple)
    agent = compte(mairie, "agent", role=simple)
    coupe = compte(mairie, "regulateur", role=UserRole.REGULATEUR)
    PreferencesAlertes.objects.create(utilisateur=coupe, application="RIEN", courriel="RIEN", radio="RIEN")
    ligne(mairie, [{"utilisateur": agent}])
    ligne(mairie, genre="ASTREINTE", email=False)
    RegleAlerte.objects.filter(institution=mairie).update(email=False)
    bilan, adresses = prevenir(mairie)
    assert adresses == ["elue@essai.test", "maire@essai.test", "regulateur@essai.test"]
    assert bilan["rattrapage"] == 3 and bilan["notifications"] == 4 and bilan["personnes"] == 4
    assert "Personne n'est d'astreinte" in mail.outbox[0].body


def test_l_astreinte_est_lue_a_chaque_envoi(mairie):
    compte(mairie, "maire", True)
    jour, un = timezone.localdate(), datetime.timedelta(days=1)
    dossier, _ = DossierPCS.objects.get_or_create(institution=mairie, environment="PROD")
    for nom, d in (("a", jour), ("b", jour + un)):
        AstreintePCS.objects.create(dossier=dossier, personne=nom, courriel=f"{nom}@essai.test", debut=d, fin=d)
    ligne(mairie, genre="ASTREINTE")
    regle = RegleAlerte.objects.get(institution=mairie, phenomene="PLUIE")
    midi = timezone.now().replace(hour=11)
    qui = [da.pour_alerte(regle, "ALERTE", midi + i * un) for i in range(3)]
    assert [([j.adresse for j in js], r) for js, r in qui] == [(["a@essai.test"], False), (["b@essai.test"], False), ([], True)]


@pytest.mark.parametrize("texte, attendu", [
    ("Maire", True), ("2e adjoint", True), ("Élue déléguée", True), ("Directrice générale des services", True), ("DGS", True),
    ("Chef d'atelier", True), ("Employé de mairie", False), ("Adjoint technique territorial", False), ("Agent", False), ("", False)])
def test_qui_a_des_responsabilites(mairie, texte, attendu):
    u = compte(mairie, "x", role=UserRole.SIMPLE_USER)
    fonction(u, texte)
    assert da.a_des_responsabilites(da.comptes_de(mairie)[u.pk]) is attendu


def test_personne_partie_n_est_plus_prevenue(mairie):
    maire, parti = compte(mairie, "maire", True), compte(mairie, "parti")
    ligne(mairie, [{"utilisateur": parti}])
    ContactInstitution.objects.filter(utilisateur=parti).update(actif=False)
    bilan, adresses = prevenir(mairie)
    assert adresses == [maire.email] and bilan["rattrapage"]


def test_deux_lignes_un_seul_envoi_et_sms(mairie, monkeypatch):
    maire = compte(mairie, "maire", True)
    partis = []
    monkeypatch.setattr(da, "sms_possible", lambda i: True)
    monkeypatch.setattr("core.envoi_sms.envoyer_sms_pour_institution", lambda i, n, m: partis.append((n, m)) or (True, "x"))
    ligne(mairie, [{"utilisateur": maire, "telephone": "06 11 22 33 44"}], email=False, sms=True)
    ligne(mairie, [{"utilisateur": maire}], genre="ROLE", libelle="Permanence")
    bilan, adresses = prevenir(mairie, niveau="EXCEPTIONNEL")
    assert adresses == ["maire@essai.test"] and bilan["sms"] == 1 and bilan["notifications"] == 1
    assert partis[0][0] == "0611223344" and partis[0][1].startswith("ALERTE EXCEPTIONNELLE - Pluie à Saugnac")
    assert len(partis[0][1]) <= 160


def test_la_formation_ne_sort_pas(mairie, monkeypatch):
    monkeypatch.setattr(da, "sms_possible", lambda i: True)
    monkeypatch.setattr("core.envoi_sms.envoyer_sms_pour_institution", lambda *a: pytest.fail("SMS depuis la formation"))
    RegleAlerte.objects.create(institution=mairie, phenomene="PLUIE", actif=True, environment="DEMO")
    d = ligne(mairie, [{"nom": "X", "courriel": "x@essai.test", "telephone": "0611223344"}], sms=True, environment="DEMO")
    alerte = AlerteNaturelle.objects.create(institution=mairie, phenomene="PLUIE", niveau="ALERTE", cle="d", titre="t", detail="d",
                                            emise_le=timezone.now(), environment="DEMO")
    mail.outbox.clear()
    an.prevenir_alerte(alerte.pk, RegleAlerte.objects.get(institution=mairie, phenomene="PLUIE", environment="DEMO").pk)
    assert not mail.outbox and d.environment == "DEMO"


# ── L'API ─────────────────────────────────────────────────────────────────────

def client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def test_api_creer_modifier_retirer(mairie):
    maire = compte(mairie, "maire", True)
    c = client(maire)
    vide = c.get(URL, {"institution": str(mairie.pk)}).json()
    assert vide["lignes"] == [] and vide["a_rattraper"] == []
    assert [x["id"] for x in vide["contacts"]] == [str(maire.pk)]
    corps = {"institution": str(mairie.pk), "genre": "PERSONNE", "toutes": False, "phenomenes": ["CUMUL_PLUIE"],
             "titulaires": [{"utilisateur": str(maire.pk)}]}
    r = c.post(URL, corps, format="json")
    assert r.status_code == 200, r.json()
    une = r.json()["lignes"][0]
    assert une["aujourd_hui"] == [{"nom": "Maire Essai", "compte": True, "application": True, "email": True, "sms": False}]
    assert r.json()["a_rattraper"] == ["PLUIE"]
    r = c.post(URL, {**corps, "id": une["id"], "toutes": True}, format="json").json()
    assert len(r["lignes"]) == 1 and r["a_rattraper"] == [] and r["lignes"][0]["phenomenes"] == []
    assert c.delete(f"{URL}?institution={mairie.pk}&id={une['id']}").json()["lignes"] == []


@pytest.mark.parametrize("changement", [
    {"genre": "AUTRE"}, {"toutes": False, "phenomenes": []}, {"toutes": False, "phenomenes": ["INCONNU"]},
    {"application": False, "email": False, "sms": False}, {"titulaires": []}, {"titulaires": [{"nom": "Sans moyen"}]},
    {"titulaires": [{"nom": "X", "courriel": "pas une adresse"}]}, {"genre": "ROLE", "libelle": " "},
    {"titulaires": [{"utilisateur": "00000000-0000-0000-0000-000000000000"}]}, {"toutes": "oui"},
    {"titulaires": [{"nom": "X", "telephone": "0611223344", "debut": "2027-02-02", "fin": "2027-01-01"}]},
    {"titulaires": [{"nom": "X", "telephone": "0611223344", "debut": "2027-02-31"}]},
])
def test_api_refuse(mairie, changement):
    maire = compte(mairie, "maire", True)
    corps = {"institution": str(mairie.pk), "genre": "PERSONNE", "titulaires": [{"utilisateur": str(maire.pk)}], **changement}
    assert client(maire).post(URL, corps, format="json").status_code == 400
    assert not DestinataireAlerte.objects.exists()


def test_api_ni_voisin_ni_simple_membre(mairie):
    autre = Institution.objects.create(nom="Mairie voisine", type=mairie.type, commune_code="40295", departement_code="40")
    voisin, benevole = compte(autre, "voisin", True), compte(mairie, "benevole", role=UserRole.SIMPLE_USER)
    de_la_mairie = ligne(mairie, [{"nom": "X", "telephone": "0611223344"}])
    for u in (voisin, benevole):
        assert client(u).get(URL, {"institution": str(mairie.pk)}).status_code == 403
    r = client(voisin).delete(f"{URL}?institution={autre.pk}&id={de_la_mairie.pk}")
    assert r.status_code == 404 and DestinataireAlerte.objects.count() == 1
