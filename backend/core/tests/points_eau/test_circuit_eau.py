"""Circuit réflexe « feu → points d'eau → binômes → cellule → CODIS » (24/11/2026)."""
import uuid

import pytest
from django.contrib.gis.geos import Point
from django.core import mail
from django.db import connection
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import (
    ActionCellule, ActivationPointEau, Crisis, ImplicationInstitution, Institution, InstitutionType,
    InterlocuteurAlertePCS, JalonCrise, LienCodis, MessageConversation, Mission, NotificationAlertePCS,
    PointEauIncendie, StatutImplication, Team,
)

SAINT_ETIENNE = "42218"


def _sans_alertes_admin():
    """Retire de la boîte des essais le courriel d'erreur aux administrateurs (`mail_admins`,
    journal racine) que l'essai provoque exprès : seuls comptent les envois du circuit."""
    from django.conf import settings
    admins = {adresse for _nom, adresse in getattr(settings, "ADMINS", [])}
    mail.outbox[:] = [m for m in mail.outbox if not (admins and set(m.to) <= admins)]


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def scene(db, create_user):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE_CIRCUIT", defaults={"libelle": "Mairie"})
    mairie = Institution.objects.create(nom="Mairie de Saint-Étienne", type=itype, commune_code=SAINT_ETIENNE)
    feu = Crisis.objects.create(name="Feu du Pilat", type="INCENDIE", location=Point(4.387, 45.44, srid=4326), radius=5)
    ImplicationInstitution.objects.create(crise=feu, institution=mairie, type_implication="ACTEUR", actif=True,
                                          statut=StatutImplication.VALIDEE)
    cellule = create_user(username="cellule-eau@test.fr", email="cellule-eau@test.fr", type="AUT_LOCALE", institution=mairie)
    binome = create_user(username="binome-eau@test.fr", email="binome-eau@test.fr", type="UTIL_SIMPLE")
    autre = create_user(username="autre-eau@test.fr", email="autre-eau@test.fr", type="UTIL_SIMPLE")
    rcsc = Team.objects.create(name="RCSC Saint-Étienne", indicatif="RCSC", institution=mairie)
    rcsc.members.add(binome)
    rcsc.assigned_crises.add(feu)
    maintenant = timezone.now()
    borne = PointEauIncendie.objects.create(source="OSM", ref_source="77", departement_code="42", insee=SAINT_ETIENNE,
                                            type_pei="PI", ref_terrain="BI-12", debit=60, location=Point(4.388, 45.441, srid=4326),
                                            releve_le=maintenant)
    citerne = PointEauIncendie.objects.create(source="SDIS", ref_source="42-9", departement_code="42", insee=SAINT_ETIENNE,
                                              type_pei="CI", volume=120, location=Point(4.39, 45.445, srid=4326), releve_le=maintenant)
    loin = PointEauIncendie.objects.create(source="OSM", ref_source="78", departement_code="42", type_pei="PI",
                                           location=Point(5.5, 45.9, srid=4326), releve_le=maintenant)
    codis = InterlocuteurAlertePCS.objects.create(nom="Officier CODIS", organisme="SDIS 42 — CODIS", categorie="SDIS",
                                                  email="codis42@example.org", telephone="04 77 00 00 00")
    codis.institutions.add(mairie)
    return {"feu": feu, "mairie": mairie, "cellule": cellule, "binome": binome, "autre": autre, "rcsc": rcsc,
            "borne": borne, "citerne": citerne, "loin": loin}


def _activer(scene):
    return _client(scene["cellule"]).post(reverse("circuit-eau-activer"), {"crise": str(scene["feu"].id), "affectations": [
        {"pei": scene["borne"].pk, "equipe": str(scene["rcsc"].id)}, {"pei": scene["citerne"].pk, "equipe": str(scene["rcsc"].id)},
    ]}, format="json")


@pytest.mark.django_db
class TestProposition:
    def test_propose_pour_un_feu_avec_les_points_proches(self, scene):
        reponse = _client(scene["cellule"]).get(reverse("circuit-eau"), {"crise": str(scene["feu"].id)})
        assert reponse.status_code == 200, reponse.data
        assert reponse.data["propose"] is True and reponse.data["peut_piloter"] is True
        refs = [p["ref"] for p in reponse.data["candidats"]]
        assert refs == ["77", "42-9"] and "78" not in refs
        assert [e["indicatif"] for e in reponse.data["equipes"]] == ["RCSC"]

    def test_pas_de_proposition_hors_feu(self, scene):
        scene["feu"].type = "INONDATION"
        scene["feu"].save()
        assert _client(scene["cellule"]).get(reverse("circuit-eau"), {"crise": str(scene["feu"].id)}).data["propose"] is False

    def test_hors_crise_refuse(self, scene):
        assert _client(scene["autre"]).get(reverse("circuit-eau"), {"crise": str(scene["feu"].id)}).status_code == 403


@pytest.mark.django_db
class TestActivation:
    def test_un_clic_missions_et_jalon_puis_idempotent(self, scene):
        reponse = _activer(scene)
        assert reponse.status_code == 201, reponse.data
        assert ActivationPointEau.objects.count() == 2
        mission = ActivationPointEau.objects.get(pei=scene["borne"]).mission
        assert mission.titre.startswith("Pompe au point d'eau Poteau d'incendie n° BI-12")
        assert "Lambert 93 X" in mission.description
        assert list(mission.equipes.all()) == [scene["rcsc"]] and mission.statut == "EN_COURS"
        assert JalonCrise.objects.filter(crise=scene["feu"]).count() == 1
        assert _activer(scene).status_code == 201 and ActivationPointEau.objects.count() == 2
        assert Mission.objects.filter(activations_point_eau__isnull=False).distinct().count() == 2
        etat = _client(scene["cellule"]).get(reverse("circuit-eau"), {"crise": str(scene["feu"].id)}).data
        assert etat["propose"] is False and len(etat["activations"]) == 2
        # La mission porte son point, pour les boutons de l'application.
        missions = _client(scene["binome"]).get(reverse("mission-list")).data
        missions = missions["results"] if isinstance(missions, dict) else missions
        assert {m["point_eau"]["statut"] for m in missions if m.get("point_eau")} == {"DEMANDE"}

    def test_un_intervenant_n_active_pas(self, scene):
        reponse = _client(scene["binome"]).post(reverse("circuit-eau-activer"), {"crise": str(scene["feu"].id), "affectations": [
            {"pei": scene["borne"].pk, "equipe": str(scene["rcsc"].id)}]}, format="json")
        assert reponse.status_code == 403


@pytest.mark.django_db
class TestPointActif:
    def _etat(self, user, activation, etat):
        return _client(user).post(reverse("circuit-eau-etat", args=[activation.id]), {"etat": etat}, format="json")

    def test_reactiver_un_point_ferme_le_rouvre(self, scene):
        """Fermé le matin, réactivé l'après-midi : nouvelle mission, équipe rappelée."""
        from core.models import Notification

        _activer(scene)
        activation = ActivationPointEau.objects.get(pei=scene["borne"])
        for etat in ("EN_ROUTE", "ACTIF", "FERME"):
            assert self._etat(scene["binome"], activation, etat).status_code == 200
        activation.refresh_from_db()
        premiere = activation.mission
        assert activation.statut == "FERME" and premiere.statut == "TERMINEE"
        appels = Notification.objects.filter(crise=scene["feu"]).count()

        assert _activer(scene).status_code == 201

        activation.refresh_from_db()
        assert ActivationPointEau.objects.count() == 2
        assert activation.statut == "DEMANDE" and activation.ferme_le is None and activation.actif_le is None
        assert activation.mission_id != premiere.id and activation.mission.statut == "EN_COURS"
        assert Notification.objects.filter(crise=scene["feu"]).count() > appels

    def test_actif_previent_cellule_et_codis_puis_accuse_coche_la_tache(self, scene):
        _activer(scene)
        activation = ActivationPointEau.objects.get(pei=scene["borne"])
        assert self._etat(scene["autre"], activation, "ACTIF").status_code == 403
        assert self._etat(scene["binome"], activation, "EN_ROUTE").status_code == 200
        mail.outbox.clear()
        reponse = self._etat(scene["binome"], activation, "ACTIF")
        assert reponse.status_code == 200 and reponse.data["statut"] == "ACTIF"
        # Cellule : message dans sa conversation, jalon.
        textes = [m.texte for m in MessageConversation.objects.filter(conversation__genre="CELLULE")]
        assert any("ACTIF" in t and "RCSC" in t for t in textes)
        assert JalonCrise.objects.filter(crise=scene["feu"]).count() == 2
        # CODIS : email avec la carte en direct et l'accusé, tâche d'appel, lien créé.
        assert len(mail.outbox) == 1 and mail.outbox[0].to == ["codis42@example.org"]
        assert "/codis/" in mail.outbox[0].body and "confirmation-pcs" in mail.outbox[0].body
        lien = LienCodis.objects.get(crise=scene["feu"])
        action = ActionCellule.objects.get(crise=scene["feu"])
        assert action.statut == "A_FAIRE" and "477000000" in action.commentaire
        # Rejoué (file de l'application) : rien de plus.
        assert self._etat(scene["binome"], activation, "ACTIF").status_code == 200 and len(mail.outbox) == 1
        # Le point est vert sur la carte.
        points = _client(scene["cellule"]).get(reverse("points-eau"), {"bbox": "4.3,45.4,4.5,45.5"}).data["resultats"]
        assert {p["ref"]: p["actif_crise"] for p in points}["77"] is True
        # Le CODIS accuse réception : la tâche se coche.
        notification = NotificationAlertePCS.objects.get(motif="POINT_EAU")
        jeton = notification.token_confirmation
        accuse = APIClient().post(reverse("accuser_reception_alerte_pcs", args=[jeton]), {"reponse": "PAS_DE_RAPPEL"}, format="json")
        assert accuse.status_code == 200, accuse.data
        action.refresh_from_db()
        assert action.statut == "FAIT"
        # Fermé : retiré, cellule et CODIS prévenus.
        assert self._etat(scene["binome"], activation, "FERME").status_code == 200
        assert len(mail.outbox) == 2 and "FERMÉ" in mail.outbox[1].subject
        activation.refresh_from_db()
        assert activation.mission.statut == "TERMINEE"
        assert lien.revoque_le is None

    def test_transition_impossible(self, scene):
        _activer(scene)
        activation = ActivationPointEau.objects.get(pei=scene["borne"])
        assert self._etat(scene["binome"], activation, "FERME").status_code == 400
        assert self._etat(scene["binome"], activation, "ANNULE").status_code == 403
        assert self._etat(scene["cellule"], activation, "ANNULE").status_code == 200


@pytest.mark.django_db
class TestCarteCodis:
    def test_sans_compte_sans_nom_revocable_jeton_chiffre(self, scene):
        _activer(scene)
        activation = ActivationPointEau.objects.get(pei=scene["borne"])
        _client(scene["binome"]).post(reverse("circuit-eau-etat", args=[activation.id]), {"etat": "ACTIF"}, format="json")
        lien = LienCodis.objects.get(crise=scene["feu"])
        carte = APIClient().get(reverse("carte-codis", args=[lien.jeton]))
        assert carte.status_code == 200 and carte.data["actifs"] == 1
        point = next(p for p in carte.data["points"] if p["statut"] == "ACTIF")
        assert point["indicatif"] == "RCSC" and point["equipe"] is None and point["mission"] is None
        assert "binome" not in str(carte.data) and "cellule" not in str(carte.data)
        with connection.cursor() as curseur:
            curseur.execute("SELECT jeton FROM core_liencodis WHERE id = %s", [lien.id])
            assert lien.jeton not in curseur.fetchone()[0]
        assert APIClient().get(reverse("carte-codis", args=["inconnu"])).status_code == 404
        renouvele = _client(scene["cellule"]).post(reverse("circuit-eau-lien-codis"),
                                                   {"crise": str(scene["feu"].id), "geste": "renouveler"}, format="json")
        assert renouvele.status_code == 200 and lien.jeton not in renouvele.data["lien_codis"]
        assert APIClient().get(reverse("carte-codis", args=[lien.jeton])).status_code == 404
        scene["feu"].end_date = timezone.now()
        scene["feu"].save()
        nouveau = LienCodis.objects.get(crise=scene["feu"], revoque_le__isnull=True)
        assert APIClient().get(reverse("carte-codis", args=[nouveau.jeton])).status_code == 404


@pytest.mark.django_db
class TestGardeFousDu2212:
    """22/12/2026 : crise d'essai, requête coupée pendant l'annonce, équipe d'une autre structure,
    heure d'un territoire d'outre-mer."""

    def _etat(self, user, activation, etat, **plus):
        return _client(user).post(reverse("circuit-eau-etat", args=[activation.id]), {"etat": etat, **plus}, format="json")

    def test_une_crise_d_essai_n_ecrit_pas_au_codis(self, scene):
        Crisis.objects.filter(pk=scene["feu"].pk).update(essai=True)
        _activer(scene)
        activation = ActivationPointEau.objects.get(pei=scene["borne"])
        mail.outbox.clear()
        assert self._etat(scene["binome"], activation, "ACTIF").status_code == 200
        # Rien au CODIS : le message revient à celui qui déclare, marqué comme exercice.
        assert [m.to for m in mail.outbox] == [["binome-eau@test.fr"]]
        assert mail.outbox[0].subject.startswith("[EXERCICE]") and "n'a PAS été envoyé" in mail.outbox[0].body
        assert ActionCellule.objects.get(crise=scene["feu"]).intitule.startswith("[EXERCICE]")

    def test_annonce_coupee_la_tache_existe_et_le_renvoi_termine(self, scene, monkeypatch):
        from core import circuit_eau

        _activer(scene)
        activation = ActivationPointEau.objects.get(pei=scene["borne"])
        mail.outbox.clear()
        vrai_envoi = circuit_eau.envoyer_codis

        def coupure(*args, **kwargs):
            raise RuntimeError("requête coupée pendant l'envoi")

        monkeypatch.setattr(circuit_eau, "envoyer_codis", coupure)
        with pytest.raises(RuntimeError):
            self._etat(scene["binome"], activation, "ACTIF")
        _sans_alertes_admin()
        activation.refresh_from_db()
        assert activation.statut == "ACTIF" and activation.codis_prevenu_le is None
        # La cellule a déjà sa tâche d'appel, bien que rien ne soit parti.
        assert ActionCellule.objects.filter(crise=scene["feu"]).count() == 1 and mail.outbox == []
        # L'application renvoie le même état : l'annonce se termine, sans redire la cellule.
        monkeypatch.setattr(circuit_eau, "envoyer_codis", vrai_envoi)
        messages = MessageConversation.objects.filter(conversation__genre="CELLULE").count()
        assert self._etat(scene["binome"], activation, "ACTIF").status_code == 200
        activation.refresh_from_db()
        assert activation.codis_prevenu_le is not None
        assert [m.to for m in mail.outbox] == [["codis42@example.org"]]
        assert ActionCellule.objects.filter(crise=scene["feu"]).count() == 1
        assert MessageConversation.objects.filter(conversation__genre="CELLULE").count() == messages
        # Un troisième envoi ne refait plus rien.
        assert self._etat(scene["binome"], activation, "ACTIF").status_code == 200 and len(mail.outbox) == 1

    def test_la_fermeture_coupee_est_reprise_elle_aussi(self, scene, monkeypatch):
        from core import circuit_eau

        _activer(scene)
        activation = ActivationPointEau.objects.get(pei=scene["borne"])
        assert self._etat(scene["binome"], activation, "ACTIF").status_code == 200
        mail.outbox.clear()
        vrai_envoi = circuit_eau.envoyer_codis
        monkeypatch.setattr(circuit_eau, "envoyer_codis", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("coupée")))
        with pytest.raises(RuntimeError):
            self._etat(scene["binome"], activation, "FERME")
        _sans_alertes_admin()
        monkeypatch.setattr(circuit_eau, "envoyer_codis", vrai_envoi)
        assert self._etat(scene["binome"], activation, "FERME").status_code == 200
        assert len(mail.outbox) == 1 and "FERMÉ" in mail.outbox[0].subject

    def test_l_equipe_d_une_autre_structure_ne_s_envoie_pas(self, scene):
        itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE_CIRCUIT", defaults={"libelle": "Mairie"})
        ailleurs = Institution.objects.create(nom="Mairie d'ailleurs", type=itype, commune_code="69123")
        etrangere = Team.objects.create(name="Équipe d'ailleurs", institution=ailleurs)
        reponse = _client(scene["cellule"]).post(reverse("circuit-eau-activer"), {"crise": str(scene["feu"].id), "affectations": [
            {"pei": scene["borne"].pk, "equipe": str(etrangere.id)}]}, format="json")
        assert reponse.status_code == 400, reponse.data
        assert ActivationPointEau.objects.count() == 0 and Mission.objects.filter(equipes=etrangere).count() == 0
        # Un identifiant d'équipe mal formé est refusé proprement, lui aussi.
        reponse = _client(scene["cellule"]).post(reverse("circuit-eau-activer"), {"crise": str(scene["feu"].id), "affectations": [
            {"pei": scene["borne"].pk, "equipe": "pas-un-identifiant"}]}, format="json")
        assert reponse.status_code == 400

    def test_identifiant_de_crise_mal_forme(self, scene):
        assert _client(scene["cellule"]).get(reverse("circuit-eau"), {"crise": "pas-un-identifiant"}).status_code == 400

    def test_l_heure_annoncee_est_celle_de_la_commune(self, scene):
        import datetime

        # La mairie est à La Réunion (UTC+4) : 08 h 12 UTC se lit 12 h 12 sur place.
        Institution.objects.filter(pk=scene["mairie"].pk).update(departement_code="974")
        _activer(scene)
        activation = ActivationPointEau.objects.get(pei=scene["borne"])
        observe = (timezone.now() - datetime.timedelta(days=1)).replace(hour=8, minute=12, second=0, microsecond=0,
                                                                         tzinfo=datetime.timezone.utc)
        assert self._etat(scene["binome"], activation, "ACTIF", observe_le=observe.isoformat()).status_code == 200
        textes = [m.texte for m in MessageConversation.objects.filter(conversation__genre="CELLULE")]
        assert any("ACTIF depuis 12 h 12" in t for t in textes), textes
