"""Alertes automatiques, reprises du 31/12/2026 : une nouvelle mairie les reçoit d'office, une
source muette est dite en tête de page, une couleur de vigilance remplace la précédente."""
import datetime
from io import StringIO

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from core import alertes_naturelles
from core.models import (
    AlerteNaturelle, Commune, ContactInstitution, Institution, InstitutionType, NotificationApplication, RegleAlerte,
    ReleveSourceOuverte,
)
from core.notifications_admin import notifications_institution_suspendues
from core.tests.plateforme.test_veille import MAINTENANT, _domaine, _enregistrer

URL = "/api/alertes-automatiques/"
HEURE = datetime.timedelta(hours=1)


def _mairie(nom="Mairie des reprises", code="MAIRIE", commune="42218", environment="PROD"):
    itype, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code.title()})
    Commune.objects.update_or_create(code=commune, defaults={"nom": "Saint-Étienne", "centre_latitude": 45.43,
                                                             "centre_longitude": 4.39, "departement_code": commune[:2]})
    return Institution.objects.create(nom=nom, type=itype, commune_code=commune, environment=environment)


@pytest.fixture
def client_de(create_user):
    def _client(institution):
        agent = create_user(username="agent-reprises@test.fr", email="agent-reprises@test.fr", type="AUT_LOCALE",
                            demo_role="AUT_LOCALE")
        agent.institution = institution
        agent.save()
        ContactInstitution.objects.create(institution=institution, utilisateur=agent, actif=True)
        client = APIClient()
        client.force_authenticate(user=agent)
        return client
    return _client


@pytest.mark.django_db
class TestNouvelleMairie:
    @pytest.mark.parametrize("environment", ["PROD", "DEMO"])
    def test_elle_recoit_les_memes_regles_que_tout_activer(self, django_capture_on_commit_callbacks, client_de, environment):
        with django_capture_on_commit_callbacks(execute=True):
            nouvelle = _mairie(environment=environment)
        temoin = _mairie("Mairie témoin", commune="42207", environment=environment)
        client_de(temoin).post(f"{URL}toutes/", {"institution": str(temoin.pk), "actif": True}, format="json",
                               HTTP_X_ENVIRONMENT=environment)

        def regles(institution):
            return sorted((r.phenomene, r.actif, r.portee, str(sorted(r.seuils.items())), r.application, r.email,
                           r.radio_si_exceptionnel, r.silence_nuit, r.destinataires, r.environment)
                          for r in RegleAlerte.objects.filter(institution=institution))
        assert regles(nouvelle) and regles(nouvelle) == regles(temoin)

    def test_ni_une_association_ni_une_fiche_creee_en_nombre(self, django_capture_on_commit_callbacks):
        with django_capture_on_commit_callbacks(execute=True):
            _mairie("Association", code="AASC")
            with notifications_institution_suspendues():
                _mairie("Mairie versée par l'amorçage")
        assert not RegleAlerte.objects.exists()

    def test_une_mairie_amorcee_s_active_a_l_arrivee_du_premier_membre(self, django_capture_on_commit_callbacks, create_user):
        amorcee, deja_habitee = _mairie("Mairie amorcée"), _mairie("Mairie habitée", commune="42207")
        gens = [create_user(username=f"m{i}@test.fr", email=f"m{i}@test.fr", type="AUT_LOCALE") for i in range(3)]
        ContactInstitution.objects.create(institution=deja_habitee, utilisateur=gens[0], actif=True)
        with django_capture_on_commit_callbacks(execute=True):
            ContactInstitution.objects.create(institution=amorcee, utilisateur=gens[1], actif=True)
            ContactInstitution.objects.create(institution=deja_habitee, utilisateur=gens[2], actif=True)
        assert RegleAlerte.objects.filter(institution=amorcee, actif=True).exists()
        assert not RegleAlerte.objects.filter(institution=deja_habitee).exists()

    def test_la_commande_liste_puis_applique_sans_toucher_a_qui_a_tout_coupe(self, client_de):
        jamais, coupee = _mairie("Mairie jamais réglée"), _mairie("Mairie coupée", commune="42207")
        client_de(coupee).post(f"{URL}toutes/", {"institution": str(coupee.pk), "actif": False}, format="json")

        def lancer(*options):
            sortie = StringIO()
            call_command("activer_alertes_conseillees", *options, stdout=sortie)
            return sortie.getvalue()

        texte = lancer()
        assert "Mairie jamais réglée" in texte and "Mairie coupée" not in texte and "Rien n'a été écrit" in texte
        assert not RegleAlerte.objects.filter(institution=jamais).exists()

        lancer("--appliquer")
        assert RegleAlerte.objects.filter(institution=jamais, actif=True).count() == len(alertes_naturelles.catalogue_de(jamais))
        lancer("--appliquer", "--commune", "42207")
        assert not RegleAlerte.objects.filter(institution=coupee, actif=True).exists()


@pytest.mark.django_db
def test_une_source_muette_est_dite_seulement_si_une_alerte_en_depend(client_de):
    mairie = _mairie()
    client = client_de(mairie)
    muette_depuis = datetime.datetime(2026, 1, 1, 8, 0, tzinfo=datetime.timezone.utc)
    ReleveSourceOuverte.objects.update_or_create(pk="VIGILANCE_METEO", defaults={"dernier_succes": muette_depuis})
    assert client.get(URL).data["sources_muettes"] == []
    regle = RegleAlerte.objects.create(institution=mairie, phenomene="VIGILANCE_METEO", actif=True)
    (muette,) = client.get(URL).data["sources_muettes"]
    assert muette["phenomenes"] == ["Vigilance Météo-France"] and muette["depuis"] == muette_depuis
    regle.actif = False
    regle.save()
    assert client.get(URL).data["sources_muettes"] == []


def _vent(couleur, departement="42", phenomene=1):
    return _domaine(departement, couleur, [(phenomene, couleur, "2026-11-15T09:00:00Z", "2026-11-15T22:00:00Z")])


@pytest.mark.django_db
class TestUneCouleurRemplaceLAutre:
    @pytest.fixture(autouse=True)
    def scene(self, monkeypatch):
        monkeypatch.setattr("core.sources_ouvertes.est_perime", lambda *a, **k: False)
        self.mairie = _mairie()
        RegleAlerte.objects.create(institution=self.mairie, phenomene="VIGILANCE_METEO", actif=True, silence_nuit=False)

    def _passer(self, *domaines, a=MAINTENANT):
        _enregistrer(*domaines, maintenant=a)
        return alertes_naturelles.evaluer(["VIGILANCE_METEO"], maintenant=a)

    def _etat(self, couleur, a):
        return alertes_naturelles.etat(AlerteNaturelle.objects.get(valeur=couleur), a)[0]

    def test_le_rouge_remplace_l_orange_qui_reste_dans_l_historique(self):
        (orange,) = self._passer(_vent(3))
        assert self._etat(3, MAINTENANT) == "en_cours"
        (rouge,) = self._passer(_vent(4), a=MAINTENANT + HEURE)
        assert rouge.niveau == "EXCEPTIONNEL"
        assert (self._etat(3, MAINTENANT + HEURE), self._etat(4, MAINTENANT + HEURE)) == ("terminee", "en_cours")
        orange.refresh_from_db()
        assert alertes_naturelles.texte_etat(orange, MAINTENANT + HEURE).startswith("Remplacée par la vigilance rouge (")

    def test_a_la_baisse_l_orange_redevient_en_cours_sans_etre_redit(self):
        self._passer(_vent(3))
        self._passer(_vent(4), a=MAINTENANT + HEURE)
        assert self._passer(_vent(3), a=MAINTENANT + 2 * HEURE) == []
        apres = MAINTENANT + 2 * HEURE
        assert (self._etat(3, apres), self._etat(4, apres)) == ("en_cours", "terminee")
        assert "redescendue à orange" in alertes_naturelles.texte_etat(AlerteNaturelle.objects.get(valeur=4), apres)
        assert self._passer(_domaine("42", 1, []), a=MAINTENANT + 3 * HEURE) == []      # retour au vert
        assert self._etat(3, MAINTENANT + 3 * HEURE) == "terminee"
        assert AlerteNaturelle.objects.count() == 2

    def test_un_autre_phenomene_ne_remplace_rien(self):
        self._passer(_domaine("42", 3, [(1, 3, "2026-11-15T09:00:00Z", "2026-11-15T22:00:00Z")]))
        self._passer(_domaine("42", 4, [(1, 3, "2026-11-15T09:00:00Z", "2026-11-15T22:00:00Z"),
                                        (2, 4, "2026-11-15T09:00:00Z", "2026-11-15T22:00:00Z")]), a=MAINTENANT + HEURE)
        assert (self._etat(3, MAINTENANT + HEURE), self._etat(4, MAINTENANT + HEURE)) == ("en_cours", "en_cours")

    def test_un_autre_departement_ne_remplace_rien(self):
        regle = RegleAlerte.objects.get()
        phenomene = alertes_naturelles.PAR_CODE["VIGILANCE_METEO"]
        self._passer(_vent(3))
        voisin = alertes_naturelles.Evenement(cle="vigilance-43-1-x", valeur=4, titre="", suite="vigilance-43-1-")
        assert alertes_naturelles._tenir_a_jour_les_couleurs(regle, phenomene, [voisin], MAINTENANT) == 0
        assert self._etat(3, MAINTENANT) == "en_cours"

    def test_l_orange_retenu_la_nuit_puis_remplace_n_est_pas_dit_au_matin(self, create_user):
        from core import notifications_application
        RegleAlerte.objects.update(silence_nuit=True)
        agent = create_user(username="nuit@test.fr", email="nuit@test.fr", type="AUT_LOCALE")
        ContactInstitution.objects.create(institution=self.mairie, utilisateur=agent, actif=True)
        notifications_application.enregistrer_appareil(agent, "installation-nuit")
        nuit = datetime.datetime(2026, 11, 15, 1, 0, tzinfo=datetime.timezone.utc)
        assert self._passer(_vent(3), a=nuit) == []
        assert len(self._passer(_vent(4), a=nuit + HEURE)) == 1
        assert self._passer(_vent(4), a=nuit + 8 * HEURE) == []
        assert NotificationApplication.objects.filter(utilisateur=agent).count() == 1


@pytest.mark.django_db
def test_une_crue_qui_dure_reste_en_cours_puis_se_termine():
    mairie = _mairie()
    regle = RegleAlerte.objects.create(institution=mairie, phenomene="CRUES", actif=True, silence_nuit=False)
    alerte = AlerteNaturelle.objects.create(
        institution=mairie, phenomene="CRUES", cle="crue-LO12-3", valeur=3, titre="Vigilance crues orange",
        environment=regle.environment, niveau="ALERTE", emise_le=MAINTENANT, fin_le=MAINTENANT)
    phenomene = alertes_naturelles.PAR_CODE["CRUES"]

    def _releve(couleur, a):
        evenement = alertes_naturelles.Evenement(cle=f"crue-LO12-{couleur}", valeur=couleur, titre="", suite="crue-LO12-")
        alertes_naturelles._tenir_a_jour_les_couleurs(regle, phenomene, [evenement], a)
        alerte.refresh_from_db()
        return alertes_naturelles.etat(alerte, a)[0]

    assert _releve(3, MAINTENANT + 5 * HEURE) == "en_cours"
    assert _releve(2, MAINTENANT + 6 * HEURE) == "terminee"
