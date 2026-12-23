"""Le rôle « administrateur » prêté pour la formation (23/12/2026).

En zone de démonstration, `get_effective_role` rend `demo_role`. Ce rôle prêté vaut sur les objets
de la formation ; il ne doit rien ouvrir sur un objet réel, un compte ou un envoi réel. Chaque essai
oppose un compte ordinaire placé en formation avec `demo_role` administrateur à un vrai
administrateur, qui passe toujours."""
from types import SimpleNamespace
from unittest import mock

import pytest
from rest_framework.request import Request
from rest_framework.test import APIClient
from core.tests.outils_vues import patch_vues

from core.models import (
    Commune, Crisis, Institution, InstitutionType, Plan, PointOperationnel,
    PointType, Team, User,
)

ICI = "29027"


def _type(code, public=True):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})
    InstitutionType.objects.filter(pk=t.pk).update(est_public=public)
    t.refresh_from_db()
    return t


def _client(personne, zone="DEMO"):
    c = APIClient()
    c.force_authenticate(personne)
    c.credentials(HTTP_X_ENVIRONMENT=zone)
    return c


def _requete(rf, personne, zone="DEMO"):
    r = Request(rf.get("/", HTTP_X_ENVIRONMENT=zone))
    r.user = personne
    return r


@pytest.fixture
def monde(db, create_user):
    Commune.objects.update_or_create(code=ICI, defaults={
        "nom": "Commune d'ici", "departement_code": "29", "centre_latitude": 48.0, "centre_longitude": -4.0})

    def compte(nom, type_, demo_role=None):
        u = create_user(username=f"{nom}@test.fr", email=f"{nom}@test.fr", type=type_)
        u.demo_role = demo_role
        u.save()
        return u

    m = {
        "stagiaire": compte("stagiaire-2312", "UTIL_SIMPLE", demo_role="ADMIN"),
        "admin": compte("admin-2312", "ADMIN", demo_role="ADMIN"),
        "citoyen": compte("citoyen-2312", "UTIL_SIMPLE"),
        "mairie": Institution.objects.create(nom="Mairie réelle", type=_type("MAIRIE"), commune_code=ICI,
                                             departement_code="29"),
        "asso": Institution.objects.create(nom="Association réelle", type=_type("aasc", False),
                                           commune_code=ICI, departement_code="29"),
        "mairie_demo": Institution.objects.create(nom="Mairie de formation", type=_type("MAIRIE"),
                                                  commune_code=ICI, departement_code="29", environment="DEMO"),
        "crise": Crisis.objects.create(name="Crue réelle", type="INONDATION", location="POINT (-4 48)",
                                       zone_communes=[ICI]),
        "crise_demo": Crisis.objects.create(name="Crue d'exercice", type="INONDATION", location="POINT (-4 48)",
                                            zone_communes=[ICI], environment="DEMO", essai=True),
    }
    return m


# --------------------------------------------------------------------------- fonctions de droits

@pytest.mark.django_db
class TestFonctionsDeDroits:
    def test_institution_agit_sur_un_objet_reel(self, monde, rf):
        from core.permissions import institution_agit_sur
        reel, formation = SimpleNamespace(environment="PROD"), SimpleNamespace(environment="DEMO")

        assert institution_agit_sur(_requete(rf, monde["stagiaire"]), reel) is False
        assert institution_agit_sur(_requete(rf, monde["stagiaire"]), formation) is True
        assert institution_agit_sur(_requete(rf, monde["admin"]), reel) is True

    def test_valider_une_declaration_sur_une_crise_reelle(self, monde, rf):
        from core.permissions import is_regulateur_aut_locale_de_la_crise

        assert is_regulateur_aut_locale_de_la_crise(_requete(rf, monde["stagiaire"]), monde["crise"]) is False
        assert is_regulateur_aut_locale_de_la_crise(_requete(rf, monde["stagiaire"]), monde["crise_demo"]) is True
        assert is_regulateur_aut_locale_de_la_crise(_requete(rf, monde["admin"], "PROD"), monde["crise"]) is True

    def test_la_fiche_d_une_personne_reelle(self, monde, rf):
        """`User` est commun aux deux zones : le rôle prêté n'ouvre la fiche de personne."""
        from core.views import _peut_voir_intervenant

        assert _peut_voir_intervenant(_requete(rf, monde["stagiaire"]), monde["citoyen"]) is False
        assert _peut_voir_intervenant(_requete(rf, monde["admin"]), monde["citoyen"]) is True

    def test_les_modeles_de_message_de_toutes_les_institutions(self, monde, rf):
        """Un modèle de message n'est pas cherché par zone à l'envoi : écrit en formation pour une
        vraie institution, il partait dans ses vrais courriels."""
        from core.views import ModeleMessageViewSet

        vue = ModeleMessageViewSet()
        vue.request = _requete(rf, monde["stagiaire"])
        assert vue._institutions_du_bureau() == []
        vue.request = _requete(rf, monde["admin"])
        assert vue._institutions_du_bureau() is None


# --------------------------------------------------------------------------- annuaires et grilles

@pytest.mark.django_db
class TestDonneesDesMembresReels:
    def test_grille_des_disponibilites_d_une_institution_reelle(self, monde):
        url = f"/api/disponibilites/grille/?institution={monde['asso'].id}"
        assert _client(monde["stagiaire"]).get(url).status_code == 403
        assert _client(monde["admin"]).get(url).status_code == 200

    def test_annuaire_d_une_association_reelle(self, monde):
        url = f"/api/contacts-institutions/annuaire-association/?institution={monde['asso'].id}"
        assert _client(monde["stagiaire"]).get(url).status_code == 403
        assert _client(monde["admin"]).get(url).status_code == 200

    def test_inviter_cree_ou_promeut_un_vrai_compte(self, monde):
        """L'invitation crée un compte, en promeut un et envoie un courriel : jamais par le rôle prêté."""
        corps = {"institution": str(monde["mairie_demo"].id), "email": "invite-2312@exemple.test"}
        with patch_vues("send_institution_account_email"):
            r = _client(monde["stagiaire"]).post("/api/contacts-institutions/inviter/", corps, format="json")
            assert r.status_code == 403, r.data
            assert not User.objects.filter(type="AUT_LOCALE").exclude(pk__in=[monde["admin"].pk]).exists()
            # Depuis la formation, celui qui en a réellement le droit invite (décision du
            # 23/12/2026) : le courriel dit alors qu'il part d'une formation.
            r = _client(monde["admin"]).post("/api/contacts-institutions/inviter/", corps, format="json")
            assert r.status_code == 201, r.data

    def test_le_courriel_parti_de_la_formation_le_dit(self, monde, mailoutbox):
        corps = {"institution": str(monde["mairie_demo"].id), "email": "invite-formation@exemple.test"}
        r = _client(monde["admin"]).post("/api/contacts-institutions/inviter/", corps, format="json")
        assert r.status_code == 201, r.data
        assert "dans le cadre de sa formation" in mailoutbox[-1].body

        reel = {"institution": str(monde["mairie"].id), "email": "invite-reel@exemple.test"}
        r = _client(monde["admin"], zone="PROD").post("/api/contacts-institutions/inviter/", reel, format="json")
        assert r.status_code == 201, r.data
        assert "formation" not in mailoutbox[-1].body


# --------------------------------------------------------------------------- institutions

@pytest.mark.django_db
class TestInstitutions:
    def test_rattacher_une_institution_a_une_autre_mere(self, monde):
        url = f"/api/institutions/{monde['mairie_demo'].id}/"
        corps = {"institution_parente": str(monde["mairie"].id)}
        r = _client(monde["stagiaire"]).patch(url, corps, format="json")
        assert r.status_code == 400, r.data
        monde["mairie_demo"].refresh_from_db()
        assert monde["mairie_demo"].institution_parente_id is None
        r = _client(monde["admin"]).patch(url, corps, format="json")
        assert r.status_code == 200, r.data

    def test_creer_une_institution_de_plein_exercice(self, monde):
        corps = {"nom": "Préfecture inventée", "type": str(_type("prefecture").id), "departement_code": "29"}
        r = _client(monde["stagiaire"]).post("/api/institutions/", corps, format="json")
        assert r.status_code in (400, 403), r.data
        assert not Institution.objects.filter(nom="Préfecture inventée").exists()


# --------------------------------------------------------------------------- objets de production

@pytest.mark.django_db
class TestObjetsReels:
    def test_un_modele_de_mission_sur_un_plan_reel(self, monde):
        plan = Plan.objects.create(nom="Plan réel", institution=monde["mairie"])
        equipe = Team.objects.create(name="Équipe réelle", institution=monde["mairie"])
        corps = {"plan": str(plan.id), "equipe": equipe.id, "titre": "Évacuer"}
        r = _client(monde["stagiaire"]).post("/api/plans-missions-modeles/", corps, format="json")
        assert r.status_code == 403, r.data
        r = _client(monde["admin"], "PROD").post("/api/plans-missions-modeles/", corps, format="json")
        assert r.status_code != 403, r.data


# --------------------------------------------------------------------------- courriels réels

@pytest.mark.django_db
class TestBenevoles:
    @pytest.fixture
    def point(self, monde):
        pt = PointType.objects.create(code="ACCUEIL_2312", libelle="Centre d'accueil")
        return PointOperationnel.objects.create(nom="Gymnase d'exercice", type=pt, crise=monde["crise_demo"],
                                                environment="DEMO")

    def test_valider_un_benevole_lui_ecrit(self, monde, point):
        url = f"/api/points-operationnels/{point.id}/valider-benevole/"
        assert _client(monde["stagiaire"]).post(url, {}, format="json").status_code == 403
        assert _client(monde["admin"]).post(url, {}, format="json").status_code == 400

    def test_recruter_un_benevole_lui_ecrit(self, monde, point):
        url = f"/api/points-operationnels/{point.id}/inviter-benevole/"
        assert _client(monde["stagiaire"]).post(url, {}, format="json").status_code == 403
        assert _client(monde["admin"]).post(url, {}, format="json").status_code != 403

    def test_les_candidats_restent_lisibles_en_formation(self, monde, point):
        """Lecture bornée à la zone de formation : le rôle prêté y vaut toujours."""
        url = f"/api/points-operationnels/{point.id}/candidats-benevoles/"
        assert _client(monde["stagiaire"]).get(url).status_code == 200


# --------------------------------------------------------------------------- la formation reste jouable

@pytest.mark.django_db
class TestFormation:
    def test_une_equipe_de_formation_se_gere_par_le_role_prete(self, monde):
        equipe = Team.objects.create(name="Équipe d'exercice", institution=monde["mairie"], environment="DEMO")
        r = _client(monde["stagiaire"]).get(f"/api/teams/{equipe.id}/institutions-liees/")
        assert r.status_code == 200, r.data

    def test_une_zone_ajoutee_a_une_crise_de_formation(self, monde, rf):
        from core.permissions import administre
        assert administre(_requete(rf, monde["stagiaire"]), monde["crise_demo"]) is True
        assert administre(_requete(rf, monde["stagiaire"]), monde["crise"]) is False
        assert administre(_requete(rf, monde["stagiaire"], "PROD"), monde["crise_demo"]) is False


# --------------------------------------------------------------------------- modèles de messages

@pytest.mark.django_db
class TestModeleDeMessageParZone:
    def _cle(self):
        from core.modeles_messages import modeles_personnalisables
        return next(iter(modeles_personnalisables())).cle

    def test_on_ne_reecrit_pas_les_messages_d_une_institution_reelle_depuis_la_formation(self, monde):
        from core.models import ModeleMessage

        corps = {"institution": str(monde["mairie"].id), "cle": self._cle(), "sujet": "Exercice", "corps": "Texte d'exercice"}
        r = _client(monde["admin"], zone="DEMO").post("/api/modeles-messages/", corps, format="json")
        assert r.status_code == 400, r.data
        assert not ModeleMessage.objects.exists()
        r = _client(monde["admin"], zone="PROD").post("/api/modeles-messages/", corps, format="json")
        assert r.status_code == 201, r.data
        assert ModeleMessage.objects.get().environment == "PROD"

    def test_un_modele_de_formation_ne_part_pas_dans_les_vrais_courriels(self, monde):
        from core.brouillons_envoi import resoudre_modele
        from core.models import ModeleMessage

        cle = self._cle()
        modele = ModeleMessage.objects.create(institution=monde["mairie"], cle=cle, sujet="Exercice",
                                              corps="Texte d'exercice", actif=True, environment="DEMO")
        assert resoudre_modele(monde["mairie"], cle)[2] is False
        ModeleMessage.objects.filter(pk=modele.pk).update(environment="PROD")
        sujet, texte, personnalise = resoudre_modele(monde["mairie"], cle)
        assert personnalise is True and sujet == "Exercice"
