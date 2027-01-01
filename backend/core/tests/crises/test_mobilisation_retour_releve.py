"""Le retour d'une association et sa relève (31/12/2026) : les dossiers sont rendus à la
collectivité, chacun est prévenu, et l'accord déjà donné resservira sans jamais s'élargir."""
import pytest

from core import accords_communes
from core.models import (
    AffectationCompetence, Besoin, CampagneDisponibilite, CibleCampagne, Competence, Dossier, DossierHistorique,
    DossierParticipant, EtatCible, ImplicationInstitution, Mission, Mobilisation, Notification, Request, RequestType, Team,
)
from core.tests.crises.test_mobilisation_association import (  # noqa: F401 -- fixtures
    A, B, _accepter, _client, _post, _preparer, association, autre_mairie, crise, hebergement, mairie, stock,
)


def _recues(personne, debut):
    """Titres chiffrés : comparés en Python."""
    return [n for n in Notification.objects.filter(utilisateur=personne) if n.titre.startswith(debut)]


@pytest.fixture
def engagee(association, crise, mairie, stock, hebergement):  # noqa: F811
    mobilisation, equipe = _preparer(association, crise, stock, hebergement)
    _accepter(mairie, mobilisation)
    _post(association[2], "valider", mobilisation, {})
    mobilisation.refresh_from_db()
    return mobilisation, equipe


def _dossier(crise, equipe, statut, numero):  # noqa: F811
    demande = Request.objects.create(
        title="Cave inondée", crisis=crise, request_type=RequestType.objects.get_or_create(type="Pompage")[0],
        location="POINT (-3.8 48.2)", commune_code=A,
        first_name_request="Jeanne", last_name_request="Martin", email_request="j@mobil.fr", phone_request="0600000000")
    equipe.assigned_requests.add(demande)
    dossier = Dossier.objects.create(crise=crise, demande=demande, equipe=equipe, statut=statut, titre="Cave",
                                     numero=numero)
    for membre in equipe.members.all():
        DossierParticipant.objects.create(dossier=dossier, utilisateur=membre, role="EQUIPE")
    return dossier


@pytest.mark.django_db
class TestRetour:

    def test_les_dossiers_ouverts_sont_rendus_et_chacun_prevenu(
            self, engagee, association, mairie, crise, django_capture_on_commit_callbacks):  # noqa: F811
        mobilisation, equipe = engagee
        chef, membre = association[3]
        ouvert = _dossier(crise, equipe, "EN_COURS", "R-1")
        clos = _dossier(crise, equipe, "CLOTURE", "R-2")
        mission = Mission.objects.create(titre="Pompage", crise=crise, statut="EN_COURS")
        mission.equipes.add(equipe)
        equipe.mission_active = mission
        equipe.save(update_fields=["mission_active"])
        assert _client(chef).get(f"/api/dossiers/{clos.id}/").status_code == 200
        Notification.objects.all().delete()

        with django_capture_on_commit_callbacks(execute=True):
            _post(association[2], "demobiliser", mobilisation, {})

        ouvert.refresh_from_db(), clos.refresh_from_db(), mission.refresh_from_db(), equipe.refresh_from_db()
        assert (ouvert.statut, ouvert.equipe_id) == ("EN_ATTENTE_AFFECTATION", None)
        assert any("démobilisée" in h.evenement for h in DossierHistorique.objects.filter(dossier=ouvert))
        ouvert.demande.refresh_from_db()
        assert ouvert.demande.status == "NON_TRAITEE"
        assert not equipe.assigned_requests.filter(pk=ouvert.demande_id).exists()
        assert (clos.statut, clos.equipe_id) == ("CLOTURE", equipe.pk)      # l'historique reste
        assert mission.statut == "TERMINEE" and mission.date_cloture and equipe.mission_active_id is None
        for dossier in (ouvert, clos):
            assert _client(chef).get(f"/api/dossiers/{dossier.id}/").status_code == 404
            assert _client(membre).get(f"/api/dossiers/{dossier.id}/").status_code == 404

        a_la_mairie = _recues(mairie[1], "Casques d'essai : retour de mission")
        assert len(a_la_mairie) == 1 and "1 dossier ouvert" in a_la_mairie[0].message and "R-1" in a_la_mairie[0].message
        assert "R-2" not in a_la_mairie[0].message and "Martin" not in a_la_mairie[0].message
        assert len(_recues(chef, "Équipe démobilisée")) == 1 and len(_recues(membre, "Équipe démobilisée")) == 1

    def test_une_equipe_seule_rend_les_siens(self, association, crise, mairie, stock, hebergement,  # noqa: F811
                                             django_capture_on_commit_callbacks):
        asso, president, client, (un, deux) = association
        mobilisation, equipe = _preparer(association, crise, stock, hebergement)
        equipe.members.remove(deux)
        autre = Team.objects.create(name="Équipe 2", institution=asso, mobilisation=mobilisation, leader=deux)
        autre.members.add(deux)
        mobilisation.equipes.add(autre)
        _accepter(mairie, mobilisation)
        _post(client, "valider", mobilisation, {})
        rendu, garde = _dossier(crise, equipe, "AFFECTE", "S-1"), _dossier(crise, autre, "AFFECTE", "S-2")
        with django_capture_on_commit_callbacks(execute=True):
            _post(client, "demobiliser", mobilisation, {"equipe": str(equipe.id)})
        rendu.refresh_from_db(), garde.refresh_from_db(), mobilisation.refresh_from_db()
        assert rendu.statut == "EN_ATTENTE_AFFECTATION" and garde.equipe_id == autre.pk
        assert mobilisation.statut == "ENGAGEE"
        assert _recues(un, "Équipe démobilisée") and not _recues(deux, "Équipe démobilisée")
        assert _client(deux).get(f"/api/dossiers/{garde.id}/").status_code == 200

    def test_une_mission_dont_il_reste_du_travail_attend_une_autre_equipe(self, engagee, association, crise):  # noqa: F811
        mobilisation, equipe = engagee
        mission = Mission.objects.create(titre="Pompage", crise=crise, statut="EN_COURS")
        mission.equipes.add(equipe)
        dossier = _dossier(crise, equipe, "EN_COURS", "M-1")
        dossier.mission = mission
        dossier.save(update_fields=["mission"])
        _post(association[2], "demobiliser", mobilisation, {})
        mission.refresh_from_db()
        assert mission.statut == "EN_PREPARATION" and not mission.equipes.exists()

    def test_l_equipe_rentree_n_est_plus_suggeree(self, engagee, association, crise):  # noqa: F811
        mobilisation, equipe = engagee
        competence = Competence.objects.create(nom="Pompage (retour)")
        ligne = AffectationCompetence.objects.create(crise=crise, competence=competence, equipe=equipe)
        _post(association[2], "demobiliser", mobilisation, {})
        ligne.refresh_from_db()
        assert ligne.active is False


def _relever(association, crise, themes):  # noqa: F811
    asso, _president, client, benevoles = association
    data = _post(client, "list", None, {"institution": str(asso.id), "crise": str(crise.id)}, 201)
    releve = Mobilisation.objects.get(pk=data["id"])
    _post(client, "composer", releve, {"nom": "Relève", "membres": [str(benevoles[0].id)]})
    _post(client, "proposer", releve, {"themes": [str(t.id) for t in themes]})
    releve.refresh_from_db()
    return releve


@pytest.mark.django_db
class TestReleve:

    def test_l_accord_ressert_et_la_mairie_est_prevenue(self, engagee, association, mairie, autre_mairie, crise,  # noqa: F811
                                                        hebergement, django_capture_on_commit_callbacks):  # noqa: F811
        premiere, _ = engagee
        accord = premiere.implication_id
        _post(association[2], "demobiliser", premiere, {})
        with django_capture_on_commit_callbacks(execute=True):
            releve = _relever(association, crise, [hebergement])
        premiere.refresh_from_db()
        assert (releve.statut, releve.implication_id, premiere.implication_id) == ("ACCEPTEE", accord, None)
        assert ImplicationInstitution.objects.get(pk=accord).communes == [A]      # B n'a toujours pas répondu
        assert "Rien à valider" in _recues(mairie[1], "Relève de Casques d'essai")[0].message
        _post(association[2], "valider", releve, {})

    def test_un_besoin_nouveau_attend_la_mairie(self, engagee, association, mairie, crise, hebergement):  # noqa: F811
        nouveau = Besoin.objects.create(nom="Pompage (relève)")
        premiere, _ = engagee
        implication = premiere.implication
        implication.accords = {}                  # accord ancien, sans besoins précisés : valait « tous »
        implication.save(update_fields=["accords"])
        _post(association[2], "demobiliser", premiere, {})
        releve = _relever(association, crise, [hebergement, nouveau])
        implication = releve.implication
        assert releve.statut == "ACCEPTEE"
        assert accords_communes.themes_acceptes(implication, A) == {str(hebergement.id)}
        assert accords_communes.themes_en_attente(implication, A) == [str(nouveau.id)]

    def test_que_des_besoins_nouveaux_la_mairie_doit_repondre(self, engagee, association, mairie, crise):  # noqa: F811
        nouveau = Besoin.objects.create(nom="Pompage (relève)")
        premiere, _ = engagee
        _post(association[2], "demobiliser", premiere, {})
        releve = _relever(association, crise, [nouveau])
        assert releve.statut == "PROPOSEE"
        r = mairie[2].post(f"/api/implications-crises/{releve.implication_id}/regler/",
                           {"themes": [str(nouveau.id)]}, format="json")
        assert r.status_code == 200, r.data
        releve.refresh_from_db()
        assert releve.statut == "ACCEPTEE"

    def test_abandonner_la_releve_garde_l_accord(self, engagee, association, crise, hebergement):  # noqa: F811
        premiere, _ = engagee
        _post(association[2], "demobiliser", premiere, {})
        releve = _relever(association, crise, [hebergement])
        _post(association[2], "annuler", releve, {})
        accord = ImplicationInstitution.objects.get(pk=releve.implication_id)
        assert accord.actif and accord.communes == [A]
        assert _relever(association, crise, [hebergement]).statut == "ACCEPTEE"

    def test_un_accord_retire_ne_ressert_pas(self, engagee, association, mairie, crise, hebergement):  # noqa: F811
        premiere, _ = engagee
        _post(association[2], "demobiliser", premiere, {})
        ImplicationInstitution.objects.filter(pk=premiere.implication_id).update(communes=[], statut="REFUSEE")
        asso, _p, client, benevoles = association
        data = _post(client, "list", None, {"institution": str(asso.id), "crise": str(crise.id)}, 201)
        _post(client, "composer", data["id"], {"nom": "Relève", "membres": [str(benevoles[0].id)]})
        _post(client, "proposer", data["id"], {"themes": [str(hebergement.id)]}, 409)


@pytest.mark.django_db
class TestAppelEtBureau:

    def test_canaux_de_l_appel(self, association, crise):  # noqa: F811
        asso, _p, client, _b = association
        data = _post(client, "list", None, {"institution": str(asso.id), "crise": str(crise.id)}, 201)
        _post(client, "appel", data["id"], {"canaux": ["PIGEON"]}, 400)
        _post(client, "appel", data["id"], {})
        campagne = CampagneDisponibilite.objects.get(mobilisations=data["id"])
        assert campagne.canaux == ["APPLICATION", "BREVO_EMAIL"]

    def test_un_indisponible_place_est_signale_et_la_commune_nommee(self, association, crise, mairie, stock,  # noqa: F811
                                                                    hebergement):  # noqa: F811
        asso, president, client, (un, deux) = association
        data = _post(client, "list", None, {"institution": str(asso.id), "crise": str(crise.id)}, 201)
        _post(client, "appel", data["id"], {})
        campagne = CampagneDisponibilite.objects.get(mobilisations=data["id"])
        CibleCampagne.objects.update_or_create(campagne=campagne, utilisateur=un,
                                               defaults={"etat": EtatCible.A_REPONDU, "creneaux_declares": 0})
        r = _post(client, "composer", data["id"], {"nom": "Équipe 1", "membres": [str(un.id)]})
        assert "indisponible" in r["avertissement"]
        _post(client, "proposer", data["id"], {"themes": [str(hebergement.id)]})
        mobilisation = Mobilisation.objects.get(pk=data["id"])
        _accepter(mairie, mobilisation)
        assert f"Commune {A} :" in _recues(president, "Mobilisation acceptée")[0].message
        bilan = _post(client, "valider", mobilisation, {"lieu": "Caserne"})["bilan"]
        assert bilan["equipes_sans_competence"] == ["Équipe 1"]

    def test_le_lieu_de_rendez_vous_est_dans_le_courriel(self, association, crise, mairie, stock, hebergement,  # noqa: F811
                                                         mailoutbox):  # noqa: F811
        from core.mobilisations import envoyer_attestations
        from core.models import DemandeMobilisation
        mobilisation, _ = _preparer(association, crise, stock, hebergement)
        _accepter(mairie, mobilisation)
        _post(association[2], "valider", mobilisation, {"lieu": "Caserne du port"})
        mailoutbox.clear()
        envoyer_attestations(DemandeMobilisation.objects.values_list("pk", flat=True))
        assert mailoutbox and all("Rendez-vous : Caserne du port." in m.body for m in mailoutbox)
