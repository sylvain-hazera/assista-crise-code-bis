"""Liens entre le central et un satellite, et file de tâches absente (01/01/2027) : voir
core/sync_liens.py et core/instance.py. Les deux bases n'en font qu'une ici : on simule
l'autre en supprimant ce qu'elle ne connaît pas."""
import time
import uuid

import pytest
from kombu.exceptions import OperationalError

from core import sync_liens
from core.management.commands.synchroniser_entrant import Command
from core.models import (
    Competence, Dossier, EvenementSynchronisation, Institution, InstitutionType, Mission, Request, RequestType, Team,
)
from core.tests.satellites.test_synchronisation import (  # noqa: F401
    crisis, dossier, institution, satellite, satellite_client,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def partage(crisis, dossier):  # noqa: F811
    """Un dossier confié à l'équipe d'une association, une mission de l'association."""
    type_, _ = InstitutionType.objects.get_or_create(code="AASC", defaults={"libelle": "Association"})
    asso = Institution.objects.create(nom="Secouristes Sync", type=type_)
    equipe = Team.objects.create(name="Alpha Sync", institution=asso)
    mission = Mission.objects.create(titre="Digue", crise=crisis, institution=asso, statut="EN_COURS")
    competence = Competence.objects.create(nom="Pompage Sync")
    equipe.assigned_crises.add(crisis)
    type_demande, _ = RequestType.objects.get_or_create(type="Pompage")
    demande = Request.objects.create(title="Cave", first_name_request="A", last_name_request="B", email_request="a@b.exemple",
                                     phone_request="0600000000", crisis=crisis, request_type=type_demande, commune_code="38185",
                                     location=crisis.location)
    Dossier.objects.filter(demande=demande).delete()
    Dossier.objects.filter(pk=dossier.pk).update(demande=demande, equipe=equipe, mission=mission, competence=competence)
    dossier.refresh_from_db()
    return asso, equipe, mission, competence


def _vider(asso, equipe, mission, competence, dossier):  # noqa: F811
    Dossier.objects.filter(pk=dossier.pk).delete()
    Mission.objects.filter(pk=mission.pk).delete()
    Team.objects.filter(pk=equipe.pk).delete()
    Institution.objects.filter(pk=asso.pk).delete()
    Competence.objects.filter(pk=competence.pk).delete()


def test_mission_et_dossier_d_une_autre_structure_arrivent_sur_le_satellite(satellite_client, satellite, dossier, partage):  # noqa: F811
    asso, equipe, mission, competence = partage
    r = satellite_client.get(f"/api/satellites/{satellite.pk}/donnees/")
    assert r.status_code == 200
    donnees = r.json()
    # Un satellite pas encore à jour lit les dossiers tels quels : aucun champ nouveau dedans.
    assert set(donnees["dossiers"][0]) <= {f.attname for f in Dossier._meta.concrete_fields}
    assert "members" not in str(donnees["structures"])
    _vider(asso, equipe, mission, competence, dossier)
    locale = Competence.objects.create(nom="Pompage Sync")     # même nom, autre identifiant
    assert locale.pk != competence.pk
    for _ in range(2):     # le second passage ne double rien
        Command()._appliquer_donnees("PROD", donnees)
    d = Dossier.objects.get(pk=dossier.pk)
    assert d.equipe.name == "Alpha Sync" and d.equipe.institution.nom == "Secouristes Sync"
    assert d.mission.titre == "Digue" and d.mission.institution_id == asso.pk and d.competence == locale
    assert Institution.objects.filter(nom="Secouristes Sync").count() == 1


def test_institution_deja_la_sous_un_autre_identifiant(dossier, partage):  # noqa: F811
    asso, *_ = partage
    donnees = sync_liens.structures_citees([dossier], [dossier.mission])
    donnees["institutions"][0]["id"] = str(uuid.uuid4())
    sync_liens.inscrire_structures(donnees)
    assert Institution.objects.filter(nom=asso.nom).count() == 1
    champs = sync_liens.recevoir_sur_le_satellite("Mission", {"institution_id": str(uuid.uuid4()), "titre": "x"})
    assert champs == {"institution_id": None, "titre": "x"}


def _remonter(client, satellite, dossier, **payload):  # noqa: F811
    r = client.post(f"/api/satellites/{satellite.pk}/synchroniser/", {"evenements": [{
        "id": str(uuid.uuid4()), "modele": "Dossier", "objet_id": str(dossier.pk), "action": "MODIFICATION",
        "payload": payload, "version_de_base": dossier.modifie_le.isoformat()}]}, format="json")
    assert r.status_code == 200, r.data
    dossier.refresh_from_db()
    return r.data["resultats"][0]


def test_le_retour_du_satellite_n_efface_pas_un_lien_qu_il_ignore(satellite_client, satellite, dossier, partage, crisis):  # noqa: F811
    _asso, equipe, _mission, competence = partage
    base = {"crise_id": str(crisis.pk), "statut": "EN_COURS"}
    # Nouveau satellite : la compétence par son nom. L'identifiant local ne compte pas.
    assert _remonter(satellite_client, satellite, dossier, **base, competence_id=str(uuid.uuid4()), competence_nom="Pompage Sync")["resultat"] == "applique"
    assert dossier.statut == "EN_COURS" and dossier.competence == competence and dossier.equipe == equipe
    # Ancien satellite : un identifiant inconnu n'efface rien et ne fait plus refuser le dossier.
    assert _remonter(satellite_client, satellite, dossier, **base, competence_id=str(uuid.uuid4()))["resultat"] == "applique"
    assert dossier.competence == competence
    # Un nom inconnu ne crée rien au central.
    _remonter(satellite_client, satellite, dossier, **base, competence_nom="Inventée")
    assert dossier.competence == competence and not Competence.objects.filter(nom="Inventée").exists()
    # Retirée à la main sur le satellite : retirée au central. L'équipe aussi se retire.
    _remonter(satellite_client, satellite, dossier, **base, competence_id=None, competence_nom=None, equipe_id=None)
    assert dossier.competence is None and dossier.equipe is None


def test_une_mission_garde_son_institution_au_retour(partage):
    asso, _e, mission, _c = partage
    assert sync_liens.recevoir_au_central("Mission", {"institution_id": None, "titre": "x"}, mission)["institution_id"] == str(asso.pk)


def test_le_satellite_joint_le_nom_de_la_competence(settings, dossier, partage):  # noqa: F811
    settings.INSTANCE_SATELLITE_LOCALE = True
    dossier.statut = "EN_COURS"
    dossier.save()
    assert EvenementSynchronisation.objects.get(objet_id=dossier.pk).payload["competence_nom"] == "Pompage Sync"


def test_sur_un_satellite_une_tache_echoue_tout_de_suite(settings):
    from config.celery import app
    from core.tasks import charger_adresses_departement_task
    avant = app.conf.task_always_eager
    app.conf.task_always_eager = False
    settings.INSTANCE_SATELLITE_LOCALE, settings.SATELLITE_ID = False, "sat-1"     # service de synchronisation
    try:
        debut = time.monotonic()
        with pytest.raises(OperationalError):
            charger_adresses_departement_task.delay(["33063"])
        assert time.monotonic() - debut < 1
    finally:
        app.conf.task_always_eager = avant


def test_une_erreur_sur_un_satellite_ne_demande_pas_de_tache(settings, monkeypatch):
    import logging

    from core import logging_handlers, tasks
    settings.SATELLITE_ID = "sat-1"
    appels = []
    monkeypatch.setattr(tasks.alerter_administrateurs_erreur_task, "apply_async", lambda *a, **k: appels.append(1))
    logging_handlers.AlerteAdministrateursHandler().emit(
        logging.LogRecord("core.essai", logging.ERROR, "", 0, "panne", (), None))
    assert appels == []
