"""Mobilisation d'une association : ce qui ne doit pas arriver deux fois, ni après coup (22/12/2026).

- deux validations simultanées n'envoient qu'une série d'ordres de départ et ne sortent le
  matériel qu'une fois ;
- le bureau ne fait plus partir ses équipes quand la commune a retiré son accord ;
- on ne démobilise que les équipes de la mobilisation ;
- les attestations partent hors de la réponse à celui qui valide, une fois chacune ;
- un double appui sur « Lancer l'appel » ne sollicite pas les bénévoles deux fois.
"""
import types
from decimal import Decimal

import pytest
from django.core import mail

from core import accords_communes, mobilisations, stocks, tasks
from core.mobilisations import RefusMobilisation
from core.models import AuditLog, CampagneDisponibilite, Crisis, DemandeMobilisation, Mobilisation, Team
from core.tests.crises.test_mobilisation_association import (  # noqa: F401 -- fabriques partagées
    A, _accepter, _client, _post, _preparer, _url, association, autre_mairie, crise, hebergement, mairie, stock,
)


def _requete(utilisateur):
    return types.SimpleNamespace(user=utilisateur, META={})


@pytest.fixture
def acceptee(association, crise, stock, hebergement, mairie):
    mobilisation, equipe = _preparer(association, crise, stock, hebergement)
    _accepter(mairie, mobilisation)
    return mobilisation, equipe


@pytest.fixture
def attestations_sur_place(monkeypatch):
    """Sans file de tâches dans les essais : la tâche s'exécute à l'appel, et on compte ses appels."""
    appels = []

    def lancer(args=None, **options):
        appels.append(list(args[0]))
        return mobilisations.envoyer_attestations(*args)
    monkeypatch.setattr(tasks.envoyer_attestations_mobilisation_task, "apply_async", lancer)
    return appels


@pytest.mark.django_db
class TestValiderUneSeuleFois:

    def test_la_seconde_validation_simultanee_est_refusee(self, acceptee, association, stock, crise):
        mobilisation, _ = acceptee
        # Deux requêtes ont lu la mobilisation « acceptée » avant que l'une ne la valide.
        premiere, seconde = Mobilisation.objects.get(pk=mobilisation.pk), Mobilisation.objects.get(pk=mobilisation.pk)
        requete = _requete(association[1])
        mobilisations.valider(requete, premiere)
        with pytest.raises(RefusMobilisation):
            mobilisations.valider(requete, seconde)
        assert DemandeMobilisation.objects.filter(crise=crise, institution_emettrice=association[0]).count() == 2
        depot, _vehicule, sacs = stock
        assert stocks.quantite_en_stock(sacs, depot) == Decimal(150)

    def test_demobiliser_deux_fois_ne_rend_le_materiel_qu_une_fois(self, acceptee, association, stock):
        mobilisation, _ = acceptee
        _post(association[2], "valider", mobilisation)
        premiere, seconde = Mobilisation.objects.get(pk=mobilisation.pk), Mobilisation.objects.get(pk=mobilisation.pk)
        requete = _requete(association[1])
        mobilisations.demobiliser(requete, premiere)
        with pytest.raises(RefusMobilisation):
            mobilisations.demobiliser(requete, seconde)
        depot, _vehicule, sacs = stock
        assert stocks.quantite_en_stock(sacs, depot) == Decimal(200)

    def test_annuler_relit_le_statut(self, acceptee, association):
        mobilisation, _ = acceptee
        perimee = Mobilisation.objects.get(pk=mobilisation.pk)
        _post(association[2], "valider", mobilisation)
        with pytest.raises(RefusMobilisation):
            mobilisations.annuler(perimee)
        assert Mobilisation.objects.get(pk=mobilisation.pk).statut == "ENGAGEE"


@pytest.mark.django_db
class TestAccordRetire:

    def test_le_bureau_ne_valide_plus_quand_la_commune_s_est_retiree(self, acceptee, association, crise):
        mobilisation, equipe = acceptee
        implication = mobilisation.implication
        accords_communes.decider(implication, refusees=[A])
        implication.refresh_from_db()
        assert implication.statut != "VALIDEE"
        data = _post(association[2], "valider", mobilisation, attendu=400)
        assert "commune" in data["error"]
        assert not equipe.assigned_crises.filter(pk=crise.pk).exists()
        assert not DemandeMobilisation.objects.filter(crise=crise).exists()

    def test_le_retrait_remet_la_mobilisation_en_attente_et_previent_le_bureau(self, acceptee, association, mairie):
        from core.models import Notification
        mobilisation, _ = acceptee
        implication = mobilisation.implication
        accords_communes.decider(implication, refusees=[A])
        implication.refresh_from_db()
        mobilisations.apres_decision(_requete(mairie[1]), implication, [])
        mobilisation.refresh_from_db()
        assert mobilisation.statut == "PROPOSEE"
        assert any("retiré" in n.titre for n in Notification.objects.filter(utilisateur=association[1]))

    def test_le_retrait_par_l_ecran_de_la_mairie(self, acceptee, mairie):
        from django.urls import reverse
        mobilisation, _ = acceptee
        reponse = mairie[2].post(reverse("implicationinstitution-refuser", args=[mobilisation.implication_id]), {},
                                 format="json")
        assert reponse.status_code == 200, reponse.data
        mobilisation.refresh_from_db()
        assert mobilisation.statut == "PROPOSEE"

    def test_une_nouvelle_acceptation_la_rend_validable(self, acceptee, association, mairie):
        mobilisation, _ = acceptee
        implication = mobilisation.implication
        accords_communes.decider(implication, refusees=[A])
        implication.refresh_from_db()
        mobilisations.apres_decision(_requete(mairie[1]), implication, [])
        accords_communes.decider(implication, acceptees=[A])
        implication.refresh_from_db()
        mobilisations.apres_decision(_requete(mairie[1]), implication, [A])
        mobilisation.refresh_from_db()
        assert mobilisation.statut == "ACCEPTEE"
        assert _post(association[2], "valider", mobilisation)["statut"] == "ENGAGEE"


@pytest.mark.django_db
class TestDemobiliserSesEquipes:

    def test_l_equipe_d_une_autre_structure_n_est_pas_touchee(self, acceptee, association, mairie, crise):
        mobilisation, equipe = acceptee
        _post(association[2], "valider", mobilisation)
        etrangere = Team.objects.create(name="Équipe de la mairie", institution=mairie[0])
        etrangere.assigned_crises.add(crise)
        data = _post(association[2], "demobiliser", mobilisation, {"equipe": str(etrangere.id)}, attendu=400)
        assert "ne fait pas partie" in data["error"]
        assert etrangere.assigned_crises.filter(pk=crise.pk).exists()
        # La sienne, oui.
        _post(association[2], "demobiliser", mobilisation, {"equipe": str(equipe.id)})
        assert not equipe.assigned_crises.filter(pk=crise.pk).exists()


@pytest.mark.django_db
class TestAttestationsEnTacheDeFond:

    def test_une_seule_tache_pour_toute_la_mobilisation(self, acceptee, association, attestations_sur_place,
                                                        django_capture_on_commit_callbacks):
        mobilisation, _ = acceptee
        mail.outbox.clear()
        with django_capture_on_commit_callbacks(execute=True):
            _post(association[2], "valider", mobilisation)
        assert len(attestations_sur_place) == 1 and len(attestations_sur_place[0]) == 2
        ordres = [m for m in mail.outbox if m.subject.startswith("Ordre de départ")]
        assert len(ordres) == 2 and all(m.attachments for m in ordres)

    def test_la_reprise_ne_renvoie_pas_ce_qui_est_parti(self, acceptee, association, attestations_sur_place,
                                                        django_capture_on_commit_callbacks):
        mobilisation, _ = acceptee
        with django_capture_on_commit_callbacks(execute=True):
            _post(association[2], "valider", mobilisation)
        ids = attestations_sur_place[0]
        assert AuditLog.objects.filter(objet_type="DemandeMobilisation", objet_id__in=ids).count() == 2
        mail.outbox.clear()
        # La tâche est relancée (worker redémarré en route) : rien ne repart.
        assert mobilisations.envoyer_attestations(ids) == {"envoyees": 0, "echecs": []}
        assert mail.outbox == []

    def test_un_envoi_rate_est_rendu_pour_etre_retente(self, acceptee, association, monkeypatch):
        mobilisation, _ = acceptee
        monkeypatch.setattr(tasks.envoyer_attestations_mobilisation_task, "apply_async", lambda *a, **k: None)
        _post(association[2], "valider", mobilisation)
        ids = [str(i) for i in DemandeMobilisation.objects.values_list("pk", flat=True)]
        monkeypatch.setattr(mobilisations, "_envoyer_attestation", lambda requete, demande: False)
        bilan = mobilisations.envoyer_attestations(ids)
        assert bilan["envoyees"] == 0 and sorted(bilan["echecs"]) == sorted(ids)

    def test_la_carte_du_point_n_est_calculee_qu_une_fois(self, monkeypatch):
        import io

        from django.core.cache import cache

        from core import attestation_mobilisation as am
        cache.clear()
        appels = []
        monkeypatch.setattr(am, "generer_mini_carte", lambda lat, lon: appels.append((lat, lon)) or io.BytesIO(b"png"))
        for _ in range(30):
            assert am.mini_carte_du_point(48.2, -3.8).getvalue() == b"png"
        assert appels == [(48.2, -3.8)]
        cache.clear()

    def test_un_nom_de_crise_avec_chevrons_ne_casse_pas_le_pdf(self, acceptee, association, crise):
        from core.attestation_mobilisation import generer_pdf_demande_mobilisation
        Crisis.objects.filter(pk=crise.pk).update(name="Crue <Loire> & affluents <b déc. 2026")
        mobilisation, _ = acceptee
        _post(association[2], "valider", mobilisation, {"lieu": "Salle <des fêtes> & annexe"})
        demande = DemandeMobilisation.objects.filter(crise=crise).first()
        assert generer_pdf_demande_mobilisation(demande, "https://exemple.test").startswith(b"%PDF")


@pytest.mark.django_db
class TestAppelUneFois:

    def test_un_second_appel_dans_la_foulee_est_refuse(self, association, crise):
        asso, _president, client, _benevoles = association
        data = _post(client, "list", None, {"institution": str(asso.id), "crise": str(crise.id)}, 201)
        mobilisation = Mobilisation.objects.get(pk=data["id"])
        _post(client, "appel", mobilisation)
        refus = _post(client, "appel", mobilisation, attendu=400)
        assert "vient de partir" in refus["error"]
        assert CampagneDisponibilite.objects.filter(crise=crise).count() == 1

    def test_passe_le_delai_un_nouvel_appel_part(self, association, crise):
        import datetime

        from django.utils import timezone
        asso, _president, client, _benevoles = association
        data = _post(client, "list", None, {"institution": str(asso.id), "crise": str(crise.id)}, 201)
        mobilisation = Mobilisation.objects.get(pk=data["id"])
        _post(client, "appel", mobilisation)
        CampagneDisponibilite.objects.filter(crise=crise).update(
            date_creation=timezone.now() - datetime.timedelta(minutes=10))
        _post(client, "appel", mobilisation)
        assert CampagneDisponibilite.objects.filter(crise=crise).count() == 2


@pytest.mark.django_db
class TestZoneEtIdentifiants:

    def test_pas_de_mobilisation_de_formation_sur_une_vraie_crise(self, association, crise):
        asso, _president, client, _benevoles = association
        reponse = client.post(_url("list"), {"institution": str(asso.id), "crise": str(crise.id)}, format="json",
                              HTTP_X_ENVIRONMENT="DEMO")
        assert reponse.status_code in (400, 403)
        assert not Mobilisation.objects.filter(crise=crise).exists()

    def test_un_identifiant_mal_forme_est_un_refus_propre(self, association, crise):
        asso, _president, client, _benevoles = association
        reponse = client.post(_url("list"), {"institution": str(asso.id), "crise": "pas-un-uuid"}, format="json")
        assert reponse.status_code == 400
