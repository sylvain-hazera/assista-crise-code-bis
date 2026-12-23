"""Amorçage d'un département sous convention départementale (21/11/2026).

L'Annuaire de l'administration n'est jamais appelé ici : on rejoue des enregistrements de la
forme réelle (relevée le 21/11/2026 sur Rive-de-Gier et Saint-Étienne).
"""
import json
from unittest import mock

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core.amorcage_departement import etape_annuaire, lire_enregistrement
from core.models import (
    AmorcageDepartement, Commune, ContactInstitution, DelegationGestion, Institution, InstitutionType,
    InterlocuteurAlertePCS, Team, User,
)


def _rec(type_service, nom, commune, email="contact@exemple.fr", tel="04 00 00 00 00"):
    return {"fields": {
        "pivot": json.dumps([{"type_service_local": type_service, "code_insee_commune": [commune]}]),
        "nom": nom, "adresse_courriel": email,
        "telephone": json.dumps([{"valeur": tel, "description": ""}]),
        "adresse": json.dumps([{"numero_voie": "Rue de l'Hôtel-de-Ville", "code_postal": "42800", "nom_commune": "Rive-de-Gier"}]),
        "site_internet": json.dumps([{"libelle": "", "valeur": "https://www.exemple.fr/"}]),
    }}


ANNUAIRE = {
    "42186": [_rec("mairie", "Mairie - Rive-de-Gier", "42186"), _rec("police_municipale", "Police municipale - Rive-de-Gier", "42186"),
              _rec("france_travail", "Agence France Travail", "42186")],
    "42218": [_rec("mairie", "Mairie - Saint-Étienne", "42218"), _rec("epci", "Métropole - Saint-Étienne", "42218"),
              _rec("prefecture", "Préfecture - Loire", "42218"), _rec("sdis", "SDIS - Loire", "42218")],
}


def _type(code):
    return InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})[0]


@pytest.fixture
def cg(db):
    Commune.objects.update_or_create(code="42186", defaults={"nom": "Rive-de-Gier", "departement_code": "42", "epci_code": "244200770"})
    Commune.objects.update_or_create(code="42218", defaults={"nom": "Saint-Étienne", "departement_code": "42", "epci_code": "244200770"})
    return Institution.objects.create(nom="Conseil départemental — Loire", type=_type("cg"), commune_code="42218",
                                      departement_code="42", secteur_override="departement")


def test_lecture_d_un_enregistrement_reel():
    fiche = lire_enregistrement(_rec("mairie", "Mairie - Rive-de-Gier", "42186", email="mairie@ville.fr", tel="04 77 83 07 80"))
    assert fiche == {"type": "mairie", "nom": "Mairie - Rive-de-Gier", "email": "mairie@ville.fr",
                     "telephone": "04 77 83 07 80", "adresse": "Rue de l'Hôtel-de-Ville 42800 Rive-de-Gier",
                     "site": "https://www.exemple.fr/", "siret": None, "id": ""}


@pytest.mark.django_db
def test_mairies_epci_et_annuaire_de_crise_sans_doublon(cg):
    existante = Institution.objects.create(nom="Mairie de Rive-de-Gier", type=_type("mairie"), commune_code="42186")
    for _ in range(2):  # relancer ne crée rien de plus
        resultat = etape_annuaire(cg, ["42186", "42218"], interroger=lambda c: ANNUAIRE[c], pause=0)
    assert Institution.objects.filter(type__code__iexact="mairie").count() == 2
    existante.refresh_from_db()
    assert existante.telephone == "04 00 00 00 00"  # complétée, pas recréée
    assert Institution.objects.get(type__code="epci").epci_code == "244200770"
    noms = sorted(i.nom for i in InterlocuteurAlertePCS.objects.filter(institutions=cg))
    assert noms == ["Police municipale - Rive-de-Gier", "Préfecture - Loire", "SDIS - Loire"]
    assert resultat["comptes"]["annuaire_ajoutes"] == 0  # second passage


@pytest.mark.django_db
def test_l_administrateur_relance_l_amorcage_mais_pas_un_inconnu(cg):
    """22/11/2026 : l'administrateur engageait la délégation mais se voyait refuser la relance."""
    aasc = Institution.objects.create(nom="Réserve essai", type=_type("aasc"))
    d = DelegationGestion.objects.create(collectivite=cg, aasc=aasc, convention_signee_le="2026-10-01", environment="PROD")
    admin = User.objects.create_user(username="admin42@test.fr", email="admin42@test.fr", password="x", type="ADMIN")
    inconnu = User.objects.create_user(username="inconnu42@test.fr", email="inconnu42@test.fr", password="x", type="SECOURS")
    c = APIClient()
    c.force_authenticate(user=inconnu)
    assert c.post(reverse("delegationgestion-amorcer", args=[d.id]), {}, format="json").status_code in (403, 404)
    c.force_authenticate(user=admin)
    with mock.patch("core.tasks.amorcer_departement_task.delay"), \
         mock.patch("django.db.transaction.on_commit", lambda f: f()):
        assert c.post(reverse("delegationgestion-amorcer", args=[d.id]), {}, format="json").status_code == 202


@pytest.mark.django_db
def test_une_commune_en_panne_n_arrete_pas_le_departement(cg):
    def interroger(code):
        if code == "42186":
            raise TimeoutError("annuaire indisponible")
        return ANNUAIRE[code]
    resultat = etape_annuaire(cg, ["42186", "42218"], interroger=interroger, pause=0)
    assert resultat["comptes"]["echecs"] == 1 and resultat["comptes"]["communes"] == 1
    assert "42186" in resultat["erreurs"][0]


@pytest.mark.django_db
def test_l_amorcage_se_lance_depuis_la_delegation_departementale(cg):
    aasc = Institution.objects.create(nom="Réserve essai", type=_type("aasc"))
    cadre = User.objects.create_user(username="cadre42@test.fr", email="cadre42@test.fr", password="x", type="SECOURS")
    ContactInstitution.objects.create(institution=aasc, utilisateur=cadre, actif=True)
    equipe = Team.objects.create(name="Coordination Loire", institution=aasc, echelon="DEPARTEMENTAL",
                                 territoire_code="42", environment="PROD")
    equipe.membres_encadrement.add(cadre)
    d = DelegationGestion.objects.create(collectivite=cg, aasc=aasc, convention_signee_le="2026-10-01", environment="PROD")
    c = APIClient()
    c.force_authenticate(user=cadre)
    with mock.patch("core.tasks.amorcer_departement_task.delay") as tache:
        with mock.patch("django.db.transaction.on_commit", lambda f: f()):
            r = c.post(reverse("delegationgestion-amorcer", args=[d.id]), {"etapes": ["annuaire", "risques"]}, format="json")
    assert r.status_code == 202, r.data
    assert set(r.data["etapes"]) == {"annuaire", "risques"}
    assert tache.call_args.args[1] == ["annuaire", "risques"]
    assert c.post(reverse("delegationgestion-amorcer", args=[d.id]), {}, format="json").status_code == 409
    assert AmorcageDepartement.objects.count() == 1


def test_la_tache_de_la_simulation_garde_sa_signature():
    """La tâche du chargement départemental l'avait écrasée (même nom)."""
    import inspect
    from core import tasks
    assert list(inspect.signature(tasks.charger_adresses_task.run).parameters)[:2] == ["commune_code", "environment"]
    assert list(inspect.signature(tasks.charger_adresses_departement_task.run).parameters) == ["communes"]


@pytest.mark.django_db
def test_le_referentiel_recharge_le_departement(cg):
    from core.amorcage_departement import etape_referentiel
    with mock.patch("django.core.management.call_command") as commande:
        resultat = etape_referentiel(cg, ["42186"])
    commande.assert_called_once_with("import_communes", "42")
    assert resultat["comptes"]["communes_avant"] == 1


@pytest.mark.django_db
def test_pas_de_chargement_d_adresses_par_mairie_creee_pendant_l_annuaire(cg):
    with mock.patch("core.tasks.charger_adresses_departement_task.delay") as charger, \
         mock.patch("django.db.transaction.on_commit", lambda f: f()):
        etape_annuaire(cg, ["42186", "42218"], interroger=lambda c: ANNUAIRE[c], pause=0)
    charger.assert_not_called()


@pytest.mark.django_db
def test_une_commune_deja_chargee_n_est_pas_retelechargee():
    from core import tasks
    with mock.patch("core.referentiel_adresses.communes_manquantes", return_value=set()), \
         mock.patch("core.referentiel_adresses.charger_communes") as charger:
        tasks.charger_adresses_departement_task.run(["33063"])
    charger.assert_not_called()


@pytest.mark.django_db
def test_une_seule_notification_pour_tout_l_annuaire(cg):
    with mock.patch("core.notifications_admin.notifier_administrateurs") as notifier, \
         mock.patch("django.db.transaction.on_commit", lambda f: f()):
        etape_annuaire(cg, ["42186", "42218"], interroger=lambda c: ANNUAIRE[c], pause=0)
    assert notifier.call_count == 1
    assert "2 mairie(s)" in notifier.call_args.args[0]


@pytest.mark.django_db
def test_un_amorcage_interrompu_ne_bloque_pas_la_relance(cg):
    import datetime
    from django.utils import timezone
    from core.amorcage_departement import est_interrompu
    aasc = Institution.objects.create(nom="Réserve essai", type=_type("aasc"))
    d = DelegationGestion.objects.create(collectivite=cg, aasc=aasc, convention_signee_le="2026-10-01", environment="PROD")
    a = AmorcageDepartement.objects.create(delegation=d, environment="PROD", etapes={"risques": {"statut": "EN_COURS"}})
    assert not est_interrompu(a)
    AmorcageDepartement.objects.filter(pk=a.pk).update(debut=timezone.now() - datetime.timedelta(hours=6))
    a.refresh_from_db()
    assert est_interrompu(a)


def test_les_travaux_lourds_ont_leur_file():
    """Ils ne doivent jamais retarder les alertes et notifications de la file par défaut."""
    from core import tasks
    # Les imports de sites sensibles en font partie depuis le 22/12/2026 (jusqu'à 30 minutes).
    for tache in (tasks.amorcer_departement_task, tasks.enchainer_amorcage_task,
                  tasks.charger_adresses_departement_task, tasks.importer_sites_sensibles_task):
        assert tache.queue == tasks.FILE_LOURDE == "lourd"
    for tache in (tasks.pousser_notification_task, tasks.calculer_paliers_task):
        assert getattr(tache, "queue", None) is None


@pytest.mark.django_db
def test_les_sites_de_l_amorcage_partent_dans_la_file_lourde(cg):
    from core.amorcage_departement import etape_sites
    with mock.patch("core.tasks.importer_sites_sensibles_task.apply_async") as importer:
        etape_sites(cg, ["42186"])
    assert importer.call_count >= 1
    assert all(c.kwargs["queue"] == "lourd" for c in importer.call_args_list)
    assert all(c.kwargs["args"][1] != "SIRENE" for c in importer.call_args_list)


# ── Étapes longues : avancement en base, reprise après redéploiement (22/11/2026) ──

def _amorcage(cg, etapes=None):
    aasc = Institution.objects.create(nom="Réserve essai", type=_type("aasc"))
    d = DelegationGestion.objects.create(collectivite=cg, aasc=aasc, convention_signee_le="2026-10-01", environment="PROD")
    return AmorcageDepartement.objects.create(delegation=d, environment="PROD", etapes=etapes or {})


def _sur_place():
    """Exécute aussitôt les tâches programmées, comme un worker, sans Redis."""
    from core import tasks
    file = []
    return file, mock.patch("core.tasks.enchainer_amorcage_task.apply_async", side_effect=lambda args, countdown=0: file.append(args))


@pytest.mark.django_db
def test_une_etape_longue_tient_son_avancement_en_base_et_va_jusqu_au_bout(cg):
    from core.amorcage_departement import executer
    from core.tasks import enchainer_amorcage_task
    a = _amorcage(cg)
    file, patch = _sur_place()
    with patch, mock.patch("django.db.transaction.on_commit", lambda f: f()), \
         mock.patch("core.releve_georisques.relever_tout") as relever:
        executer(a, ["risques"])
        a.refresh_from_db()
        assert a.etapes["risques"]["restantes"] == ["42186", "42218"] and a.etapes["risques"]["statut"] == "PROGRAMMEE"
        while file:
            enchainer_amorcage_task.run(*file.pop(0))
    a.refresh_from_db()
    assert [c.args[0] for c in relever.call_args_list] == ["42186", "42218"]
    assert a.etapes["risques"]["statut"] == "TERMINEE" and a.etapes["risques"]["restantes"] == []


@pytest.mark.django_db
def test_apres_un_redemarrage_on_reprend_la_ou_on_en_etait_et_l_ancien_message_est_ignore(cg):
    from core.amorcage_departement import reprendre
    from core.tasks import enchainer_amorcage_task
    a = _amorcage(cg, {"entreprises": {"statut": "PROGRAMMEE", "restantes": ["42218"], "jeton": "ancien",
                                       "battement": "2026-11-22T08:00:00+00:00", "comptes": {"total": 2, "faites": 1, "crees": 5}}})
    file, patch = _sur_place()
    with patch, mock.patch("django.db.transaction.on_commit", lambda f: f()), \
         mock.patch("core.sites_sensibles.executer_import", return_value={"crees": 3}) as importer:
        assert reprendre(0) == 1
        a.refresh_from_db()
        nouveau = a.etapes["entreprises"]["jeton"]
        assert nouveau != "ancien" and a.etapes["entreprises"]["reprises"] == 1
        # Le message d'avant le redémarrage, rendu plus tard par Redis : ignoré.
        enchainer_amorcage_task.run("entreprises", [], "PROD", str(a.id), "ancien")
        importer.assert_not_called()
        # Celui de la reprise : il fait la commune qui restait, et seulement elle.
        enchainer_amorcage_task.run(*file.pop(0))
    a.refresh_from_db()
    assert importer.call_args.args[2] == {"niveau": "commune", "code": "42218"}
    assert a.etapes["entreprises"]["statut"] == "TERMINEE"
    assert a.etapes["entreprises"]["comptes"]["faites"] == 2 and a.etapes["entreprises"]["comptes"]["crees"] == 8


@pytest.mark.django_db
def test_une_etape_vivante_n_est_pas_relancee_sauf_au_demarrage_du_worker(cg):
    from django.utils import timezone
    from core.amorcage_departement import reprendre
    a = _amorcage(cg, {"risques": {"statut": "PROGRAMMEE", "restantes": ["42218"], "jeton": "j1",
                                   "battement": timezone.now().isoformat()}})
    with mock.patch("core.tasks.enchainer_amorcage_task.apply_async"), mock.patch("django.db.transaction.on_commit", lambda f: f()):
        assert reprendre(30) == 0
        assert reprendre(0) == 1


@pytest.mark.django_db
def test_la_tache_principale_coupee_en_route_reprend_ses_etapes_restantes(cg):
    from core.amorcage_departement import reprendre
    from core.tasks import amorcer_departement_task
    a = _amorcage(cg, {"annuaire": {"statut": "EN_COURS"}, "adresses": {"statut": "EN_ATTENTE"}, "referentiel": {"statut": "TERMINEE"}})
    with mock.patch("core.tasks.amorcer_departement_task.apply_async") as relance, mock.patch("django.db.transaction.on_commit", lambda f: f()):
        assert reprendre(0) == 1
    args = relance.call_args.kwargs["args"]
    assert args[0] == str(a.id) and args[1] == ["annuaire", "adresses"]
    a.refresh_from_db()
    # L'ancien message de la tâche principale (sans le jeton) ne refait rien.
    with mock.patch("core.amorcage_departement.executer") as executer:
        amorcer_departement_task.run(str(a.id), ["annuaire"])
        executer.assert_not_called()
        amorcer_departement_task.run(str(a.id), ["annuaire"], args[2])
        executer.assert_called_once()


def test_le_worker_lourd_reprend_au_demarrage():
    from types import SimpleNamespace
    from core import tasks
    with mock.patch("core.tasks.reprendre_amorcages_task.apply_async") as reprise, \
            mock.patch("core.tasks.reprendre_alertes_population_task.apply_async") as alertes, \
            mock.patch("core.tasks.reprendre_ordres_animaux_task.apply_async") as ordres:
        tasks._reprise_au_demarrage(SimpleNamespace(hostname="celery@abc"))
        reprise.assert_not_called()
        # Le worker des alertes, lui, reprend ce qui était en cours d'envoi (22/12/2026).
        alertes.assert_called_once()
        ordres.assert_called_once()
        tasks._reprise_au_demarrage(SimpleNamespace(hostname="lourd@abc"))
        assert reprise.call_args.kwargs["args"] == [0]


@pytest.mark.django_db
def test_l_ecran_ne_recoit_ni_la_liste_des_communes_ni_le_jeton(cg):
    from core.views_delegation import _etapes_lisibles
    lisibles = _etapes_lisibles({"risques": {"statut": "PROGRAMMEE", "restantes": ["1", "2"], "jeton": "x", "comptes": {"a": 1}},
                                 "_principal": {"jeton": "y"}})
    assert lisibles == {"risques": {"statut": "PROGRAMMEE", "comptes": {"a": 1, "restantes": 2}}}


@pytest.mark.django_db
def test_un_ancien_amorcage_sans_communes_restantes_reprend_seul(cg):
    """Lancé avant la reprise automatique : ses communes restantes se retrouvent d'après la base,
    et seule la relance la plus récente d'une étape reprend."""
    import datetime
    from django.utils import timezone
    from core.amorcage_departement import reprendre
    from core.models import ReleveGeorisques
    ancien = _amorcage(cg, {"risques": {"statut": "PROGRAMMEE", "comptes": {"communes_programmees": 2}}})
    AmorcageDepartement.objects.filter(pk=ancien.pk).update(debut=timezone.now() - datetime.timedelta(hours=3))
    relance = AmorcageDepartement.objects.create(delegation=ancien.delegation, environment="PROD",
                                                 etapes={"risques": {"statut": "PROGRAMMEE"},
                                                         "entreprises": {"statut": "PROGRAMMEE", "comptes": {"total": 2, "faites": 1}}})
    ReleveGeorisques.objects.create(commune_code="42186", rubrique="risques", donnees=[], environment="PROD")
    with mock.patch("core.tasks.enchainer_amorcage_task.apply_async") as chaine, mock.patch("django.db.transaction.on_commit", lambda f: f()):
        assert reprendre(0) == 2
    ancien.refresh_from_db(); relance.refresh_from_db()
    assert ancien.etapes["risques"]["statut"] == "REMPLACEE"
    assert relance.etapes["risques"]["restantes"] == ["42218"]
    assert relance.etapes["entreprises"]["restantes"] == ["42218"]
    assert {c.kwargs["args"][0] for c in chaine.call_args_list} == {"risques", "entreprises"}
