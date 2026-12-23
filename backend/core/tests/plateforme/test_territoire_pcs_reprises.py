"""Territoire et PCS, reprises du 23/12/2026 (relecture du 22/12) : amorçage départemental
cloisonné par zone, homonymes, reprise sans rejouer ; fiches d'annuaire partagées ; campagne
d'invitation reprenable ; zone d'une crise pour les marqueurs ; prix DVF."""
from unittest import mock

import pytest
from django.contrib.gis.geos import MultiPolygon, Point, Polygon
from django.core import mail
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from core import amorcage_departement, dvf, zones_marqueurs
from core.amorcage_departement import etape_annuaire, executer
from core.models import (
    AmorcageDepartement, CampagneInvitation, Commune, ContactInstitution, Crisis, DelegationGestion, Institution,
    InterlocuteurAlertePCS, Team, User, ZoneAjouteeCrise,
)
from core.tests.institutions.test_amorcage_departement import ANNUAIRE, _type
from core.tests.institutions.test_campagne_invitation import _campagne
from core.tests.institutions.test_invitation_collectivite import monde  # noqa: F401  (fixture)


def _cg(environment="PROD"):
    Commune.objects.update_or_create(code="42186", defaults={"nom": "Rive-de-Gier", "departement_code": "42",
                                                              "epci_code": "244200770"})
    Commune.objects.update_or_create(code="42218", defaults={"nom": "Saint-Étienne", "departement_code": "42",
                                                              "epci_code": "244200770"})
    return Institution.objects.create(nom=f"Conseil départemental — Loire ({environment})", type=_type("cg"),
                                      commune_code="42218", departement_code="42", secteur_override="departement",
                                      environment=environment)


def _amorcage(cg, etapes):
    aasc = Institution.objects.create(nom=f"Réserve {cg.environment}", type=_type("aasc"), environment=cg.environment)
    d = DelegationGestion.objects.create(collectivite=cg, aasc=aasc, convention_signee_le="2026-10-01",
                                         environment=cg.environment)
    return AmorcageDepartement.objects.create(delegation=d, environment=cg.environment, etapes=etapes)


@pytest.mark.django_db
class TestAmorcageDepartemental:
    def test_un_amorcage_de_demonstration_ne_touche_pas_aux_mairies_reelles(self):
        cg = _cg("DEMO")
        reelle = Institution.objects.create(nom="Mairie de Rive-de-Gier", type=_type("mairie"), commune_code="42186")
        etape_annuaire(cg, ["42186", "42218"], interroger=lambda c: ANNUAIRE[c], pause=0)
        reelle.refresh_from_db()
        assert not reelle.telephone                                    # pas complétée
        assert set(Institution.objects.filter(type__code__iexact="mairie", environment="DEMO")
                   .values_list("commune_code", flat=True)) == {"42186", "42218"}
        assert Institution.objects.filter(type__code__iexact="mairie", environment="PROD").count() == 1
        assert not Institution.objects.filter(type__code__iexact="epci", environment="PROD").exists()

    def test_un_homonyme_d_un_autre_departement_ne_bloque_pas_l_etape(self):
        cg = _cg()
        Institution.objects.create(nom="Mairie - Rive-de-Gier", type=_type("mairie"), commune_code="33999")
        resultat = etape_annuaire(cg, ["42186", "42218"], interroger=lambda c: ANNUAIRE[c], pause=0)
        assert resultat["comptes"]["echecs"] == 0
        assert Institution.objects.get(commune_code="42186").nom == "Mairie - Rive-de-Gier (42)"

    def test_une_commune_en_erreur_n_arrete_pas_les_suivantes(self):
        cg = _cg()
        def nom_libre(nom, code):
            if code == "42186":
                raise RuntimeError("base indisponible")
            return nom

        with mock.patch.object(amorcage_departement, "nom_libre", side_effect=nom_libre):
            resultat = etape_annuaire(cg, ["42186", "42218"], interroger=lambda c: ANNUAIRE[c], pause=0)
        assert resultat["comptes"]["echecs"] == 1 and "42186" in resultat["erreurs"][0]
        saint_etienne = Institution.objects.get(commune_code="42218", type__code__iexact="mairie")
        prefecture = next(i for i in InterlocuteurAlertePCS.objects.all() if i.nom == "Préfecture - Loire")
        assert prefecture.institutions.filter(pk=saint_etienne.pk).exists()   # rattacher_services est passé

    def test_l_annuaire_bat_commune_par_commune(self):
        cg = _cg()
        a = _amorcage(cg, {"annuaire": {"statut": "EN_COURS"},
                           "_principal": {"jeton": "j", "battement": "2026-11-01T00:00:00+00:00"}})
        etape_annuaire(cg, ["42186"], interroger=lambda c: ANNUAIRE[c], pause=0)
        a.refresh_from_db()
        assert a.etapes["_principal"]["battement"] > "2026-12-01" and a.etapes["_principal"]["jeton"] == "j"

    def test_les_etapes_deja_menees_ne_sont_pas_rejouees(self):
        cg = _cg()
        a = _amorcage(cg, {"referentiel": {"statut": "TERMINEE"}, "annuaire": {"statut": "EN_ATTENTE"},
                           "_principal": {"jeton": "j"}})
        referentiel, annuaire = mock.Mock(return_value={}), mock.Mock(return_value={})
        with mock.patch.dict(amorcage_departement.FONCTIONS, {"referentiel": referentiel, "annuaire": annuaire}):
            executer(a, ["referentiel", "annuaire"], jeton="j")
        referentiel.assert_not_called()
        annuaire.assert_called_once()
        a.refresh_from_db()
        assert a.etapes["annuaire"]["statut"] == "TERMINEE" and a.fin is not None

    def test_une_tache_remplacee_par_une_reprise_s_arrete(self):
        cg = _cg()
        a = _amorcage(cg, {"annuaire": {"statut": "EN_ATTENTE"}, "_principal": {"jeton": "reprise"}})
        annuaire = mock.Mock(return_value={})
        with mock.patch.dict(amorcage_departement.FONCTIONS, {"annuaire": annuaire}):
            executer(a, ["annuaire"], jeton="ancienne")
        annuaire.assert_not_called()
        a.refresh_from_db()
        assert a.fin is None and a.etapes["_principal"]["jeton"] == "reprise"

    def test_le_lancement_pose_jeton_et_battement(self):
        cg = _cg()
        aasc = Institution.objects.create(nom="Réserve essai", type=_type("aasc"))
        cadre = User.objects.create_user(username="cadre-reprise@test.fr", email="cadre-reprise@test.fr",
                                         password="x", type="SECOURS")
        ContactInstitution.objects.create(institution=aasc, utilisateur=cadre, actif=True)
        equipe = Team.objects.create(name="Coordination Loire", institution=aasc, echelon="DEPARTEMENTAL",
                                     territoire_code="42", environment="PROD")
        equipe.membres_encadrement.add(cadre)
        d = DelegationGestion.objects.create(collectivite=cg, aasc=aasc, convention_signee_le="2026-10-01",
                                             environment="PROD")
        client = APIClient()
        client.force_authenticate(user=cadre)
        with mock.patch("core.tasks.amorcer_departement_task.delay") as tache, \
                mock.patch("django.db.transaction.on_commit", lambda f: f()):
            r = client.post(reverse("delegationgestion-amorcer", args=[d.id]), {"etapes": ["annuaire"]}, format="json")
        assert r.status_code == 202, r.data
        principal = AmorcageDepartement.objects.get().etapes["_principal"]
        assert principal["jeton"] and principal["battement"]
        assert tache.call_args.args[2] == principal["jeton"]

    def test_la_file_redis_ne_relivre_pas_une_tache_longue_au_bout_d_une_heure(self):
        from config.celery import app
        assert app.conf.broker_transport_options["visibility_timeout"] > 4 * 3600


@pytest.mark.django_db
def test_une_campagne_terminee_ou_deja_avancee_ne_renvoie_rien(monde):  # noqa: F811
    from core import tasks

    assert _campagne(monde).status_code in (200, 201, 202)
    campagne = CampagneInvitation.objects.get()
    envoyes, envoyees = len(mail.outbox), campagne.envoyees
    ids = [str(monde["mairie"].id), str(monde["muette"].id)]
    with mock.patch("core.tasks.PAUSE_CAMPAGNE_S", 0):
        tasks.envoyer_campagne_invitation_task.run(str(campagne.id), ids)     # relivrée : terminée
        CampagneInvitation.objects.filter(pk=campagne.pk).update(statut="EN_COURS")
        cache.delete(f"campagne-invitation:{campagne.pk}:verrou")
        tasks.envoyer_campagne_invitation_task.run(str(campagne.id), ids)     # coupée : reprend après
    campagne.refresh_from_db()
    assert len(mail.outbox) == envoyes and campagne.envoyees == envoyees


@pytest.mark.django_db
class TestFichePartagee:
    def test_modifier_une_fiche_partagee_n_atteint_pas_les_autres_communes(self, create_user):
        mairie_a = Institution.objects.create(nom="Mairie A (fiche)", type=_type("mairie"), commune_code="42186",
                                              departement_code="42")
        mairie_b = Institution.objects.create(nom="Mairie B (fiche)", type=_type("mairie"), commune_code="42218",
                                              departement_code="42")
        agent = create_user(username="agent-fiche@test.fr", email="agent-fiche@test.fr", type="AUT_LOCALE")
        agent.institution = mairie_a
        agent.save()
        ContactInstitution.objects.create(institution=mairie_a, utilisateur=agent, actif=True)
        fiche = InterlocuteurAlertePCS.objects.create(nom="Préfecture", organisme="prefecture", departement_code="42",
                                                      email="pref@exemple.fr", cle_source="annuaire:pref")
        fiche.institutions.add(mairie_a, mairie_b)
        client = APIClient()
        client.force_authenticate(user=agent)
        r = client.patch(f"/api/interlocuteurs-alerte-pcs/{fiche.pk}/", {"actif": False}, format="json")
        assert r.status_code == 200, r.data
        fiche.refresh_from_db()
        assert fiche.actif is True and list(fiche.institutions.all()) == [mairie_b]
        copie = InterlocuteurAlertePCS.objects.exclude(pk=fiche.pk).get()
        assert copie.actif is False and list(copie.institutions.all()) == [mairie_a]
        assert copie.email == "pref@exemple.fr" and copie.cle_source == ""
        # Fiche à soi seul : modifiée en place.
        r = client.patch(f"/api/interlocuteurs-alerte-pcs/{copie.pk}/", {"actif": True}, format="json")
        assert r.status_code == 200 and InterlocuteurAlertePCS.objects.count() == 2


@pytest.mark.django_db
class TestZoneDesMarqueurs:
    def test_une_commune_ou_une_zone_ajoutee_compte(self):
        crise = Crisis.objects.create(name="Crue", type="INONDATION", location=Point(4.05, 45.05, srid=4326),
                                      zone=Polygon.from_bbox((4.0, 45.0, 4.1, 45.1)),
                                      zone_secteurs=MultiPolygon(Polygon.from_bbox((5.0, 45.0, 5.1, 45.1)), srid=4326))
        assert zones_marqueurs.dans_la_crise(crise, 45.05, 4.05)
        assert zones_marqueurs.dans_la_crise(crise, 45.05, 5.05)              # commune ajoutée
        assert not zones_marqueurs.dans_la_crise(crise, 45.05, 6.05)
        ZoneAjouteeCrise.objects.create(crise=crise, geometrie=Polygon.from_bbox((6.0, 45.0, 6.1, 45.1)))
        assert zones_marqueurs.dans_la_crise(crise, 45.05, 6.05)              # zone ajoutée
        ouest, _sud, est, _nord = zones_marqueurs.contour_de_crise(crise).extent
        assert ouest == pytest.approx(4.0) and est == pytest.approx(6.1)
        assert zones_marqueurs.zone_effective(crise)["zone"] is not None


@pytest.mark.django_db
class TestPrixDvf:
    def test_un_code_commune_invalide_ne_telecharge_rien(self):
        with mock.patch.object(dvf, "_telecharger") as telecharger:
            assert dvf.prix_commune("33063.csv?a=1")["erreur"]
        telecharger.assert_not_called()

    def test_un_echec_est_garde_un_moment_et_seules_les_ventes_retenues_sont_en_cache(self):
        cache.delete("dvf:ventes-logement:99778")
        with mock.patch.object(dvf, "_telecharger", return_value=None) as telecharger:
            dvf.prix_commune("99778")
            appels = telecharger.call_count
            dvf.prix_commune("99778")
        assert telecharger.call_count == appels
        assert cache.get("dvf:ventes-logement:99778") == {"ventes": [], "annees": []}
