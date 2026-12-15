"""Candidatures d'une association copiées sur son satellite (15/12/2026) : le satellite est la
référence de son bureau. Le central les envoie avec les comptes ; une décision prise sur le
satellite remonte et le central rejoue le geste (accepter active le compte)."""
import pytest
from django.urls import reverse

from core.models import (
    CandidatureAssociation, ContactInstitution, EvenementSynchronisation, User,
)
from core.sync_comptes import appliquer_comptes
from core.tests.satellites import test_satellite_comptes as base

institution = base.institution   # la même fixture
_satellite_valide = base._satellite_valide


@pytest.fixture
def candidat(create_user):
    u = create_user(username="nico@exemple.fr", email="nico@exemple.fr", type="SECOURS")
    User.objects.filter(pk=u.pk).update(is_active=False, enabled=False)
    u.refresh_from_db()
    return u


def _evenement(objet_id, etape, auteur_email, action="MODIFICATION", institution_id=None, utilisateur_id=None):
    return {"id": "evt-cand", "modele": "CandidatureAssociation", "objet_id": str(objet_id),
            "action": action, "version_de_base": None, "auteur_local_email": auteur_email,
            "payload": {"institution_id": str(institution_id) if institution_id else None,
                        "utilisateur_id": str(utilisateur_id) if utilisateur_id else None,
                        "etape": etape, "message_candidat": "", "motif_refus": ""}}


@pytest.mark.django_db
class TestCentral:
    def test_les_candidatures_et_les_candidats_partent_avec_les_comptes(self, create_user, institution, candidat):
        satellite, service, maire = _satellite_valide(create_user, institution)
        c = CandidatureAssociation.objects.create(institution=institution, utilisateur=candidat)
        r = service.get(reverse("satellite-comptes", args=[satellite.id]))
        assert [x["id"] for x in r.data["candidatures"]] == [str(c.id)]
        assert [x["id"] for x in r.data["candidats"]] == [str(candidat.id)]

    def test_accepter_sur_le_satellite_active_le_compte_au_central(self, create_user, institution, candidat):
        satellite, service, maire = _satellite_valide(create_user, institution)
        ContactInstitution.objects.filter(utilisateur=maire).update(membre_bureau=True)
        c = CandidatureAssociation.objects.create(institution=institution, utilisateur=candidat)
        r = service.post(reverse("satellite-synchroniser", args=[satellite.id]),
                         {"evenements": [_evenement(c.id, "ACCEPTE", "maire-sat@test.fr")]}, format="json")
        assert r.data["resultats"][0]["resultat"] == "applique", r.data
        c.refresh_from_db(); candidat.refresh_from_db()
        assert c.etape == "ACCEPTE" and candidat.is_active and candidat.enabled
        assert ContactInstitution.objects.filter(institution=institution, utilisateur=candidat, actif=True).exists()

    def test_decision_d_une_personne_hors_bureau_refusee(self, create_user, institution, candidat):
        satellite, service, maire = _satellite_valide(create_user, institution)
        c = CandidatureAssociation.objects.create(institution=institution, utilisateur=candidat)
        r = service.post(reverse("satellite-synchroniser", args=[satellite.id]),
                         {"evenements": [_evenement(c.id, "ACCEPTE", "maire-sat@test.fr")]}, format="json")
        assert r.data["resultats"][0]["resultat"] == "erreur"
        c.refresh_from_db()
        assert c.etape == "DEMANDE"

    def test_deja_tranchee_au_central_devient_un_conflit(self, create_user, institution, candidat):
        satellite, service, maire = _satellite_valide(create_user, institution)
        ContactInstitution.objects.filter(utilisateur=maire).update(membre_bureau=True)
        c = CandidatureAssociation.objects.create(institution=institution, utilisateur=candidat, etape="REFUSE")
        r = service.post(reverse("satellite-synchroniser", args=[satellite.id]),
                         {"evenements": [_evenement(c.id, "ACCEPTE", "maire-sat@test.fr")]}, format="json")
        assert r.data["resultats"][0]["resultat"] == "conflit"


@pytest.mark.django_db
class TestSatellite:
    INSTITUTION = "11111111-2222-3333-4444-555555555555"

    def _donnees(self, candidatures, candidats):
        outil = base.TestComptesSatellite()
        donnees = outil._donnees([], self.INSTITUTION)
        donnees["candidatures"], donnees["candidats"] = candidatures, candidats
        return donnees

    def _candidat(self):
        compte = base.TestComptesSatellite()._compte("aaaaaaaa-0000-0000-0000-0000000000c1", "nico@asso.fr", "x")
        cand = {"id": "cccccccc-0000-0000-0000-0000000000c1", "utilisateur": compte["id"], "etape": "DEMANDE",
                "message_candidat": "Je suis secouriste", "motif_refus": "", "date_demande": None,
                "date_decision": None, "invitation_libelle": "", "environment": "PROD"}
        return compte, cand

    def test_copiee_avec_un_compte_inactif(self):
        compte, cand = self._candidat()
        appliquer_comptes(self._donnees([cand], [compte]))
        c = CandidatureAssociation.objects.get(pk=cand["id"])
        assert c.etape == "DEMANDE" and c.message_candidat == "Je suis secouriste"
        assert User.objects.get(pk=compte["id"]).is_active is False
        # Rien ne repart vers le central : c'est le central qui l'a envoyée.
        assert not EvenementSynchronisation.objects.filter(modele="CandidatureAssociation").exists()

    def test_une_decision_locale_en_attente_n_est_pas_ecrasee(self, settings):
        compte, cand = self._candidat()
        appliquer_comptes(self._donnees([cand], [compte]))
        settings.INSTANCE_SATELLITE_LOCALE = True
        c = CandidatureAssociation.objects.get(pk=cand["id"])
        c.etape = "PRISE_EN_CHARGE"
        c.save()
        assert EvenementSynchronisation.objects.filter(modele="CandidatureAssociation", objet_id=c.id).exists()
        appliquer_comptes(self._donnees([cand], [compte]))   # le central dit encore DEMANDE
        assert CandidatureAssociation.objects.get(pk=cand["id"]).etape == "PRISE_EN_CHARGE"


@pytest.mark.django_db
class TestValidationDesComptes:
    def test_une_candidature_en_cours_n_est_pas_dans_la_validation_des_comptes(self, create_user, institution, candidat):
        from core.notifications_admin import filtre_comptes_en_attente
        User.objects.filter(pk=candidat.pk).update(pending_institution_type="aasc")
        assert User.objects.filter(filtre_comptes_en_attente(), pk=candidat.pk).exists()
        CandidatureAssociation.objects.create(institution=institution, utilisateur=candidat)
        assert not User.objects.filter(filtre_comptes_en_attente(), pk=candidat.pk).exists()
