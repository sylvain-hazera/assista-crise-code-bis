"""Ce que la commune partage avec l'association pour une manifestation (26/11/2026)."""
import datetime

import pytest
from django.db import connection
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core import partage_manifestation as pm
from core.models import (
    ContactInstitution, Crisis, ImplicationInstitution, Institution, InstitutionType, LignePartage, Notification,
    PartageManifestation,
)


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def scene(db, create_user):
    t_asso, _ = InstitutionType.objects.get_or_create(code="association", defaults={"libelle": "Association"})
    t_mairie, _ = InstitutionType.objects.get_or_create(code="mairie", defaults={"libelle": "Mairie"})
    asso = Institution.objects.create(nom="Radio-club essai", type=t_asso, commune_code="33167")
    mairie = Institution.objects.create(nom="Mairie de Floirac (essai)", type=t_mairie, commune_code="33167")
    sans_compte = Institution.objects.create(nom="Mairie de Cenon (essai)", type=t_mairie, commune_code="33119",
                                             email="mairie@cenon.exemple")
    bureau = create_user(username="b@asso.fr", email="b@asso.fr", type="SECOURS")
    lea = create_user(username="lea@asso.fr", email="lea@asso.fr", type="VOLUNTEER")
    agent = create_user(username="agent@floirac.fr", email="agent@floirac.fr", type="AUT_LOCALE")
    ContactInstitution.objects.create(institution=asso, utilisateur=bureau, actif=True, membre_bureau=True)
    ContactInstitution.objects.create(institution=asso, utilisateur=lea, actif=True)
    ContactInstitution.objects.create(institution=mairie, utilisateur=agent, actif=True)
    return {"asso": asso, "mairie": mairie, "sans_compte": sans_compte, "bureau": _client(bureau), "lea": _client(lea),
            "agent": _client(agent), "lea_user": lea}


def _publier(scene, communes=("33167",), demandes=None, debut=None):
    debut = debut or timezone.now() + datetime.timedelta(hours=2)
    corps = {"institution": str(scene["asso"].id), "type": "SIGNALISATION_RADIO", "titre": "Course de Floirac",
             "debut": debut.isoformat(), "fin": (debut + datetime.timedelta(hours=4)).isoformat(),
             "communes": list(communes), "postes": [{"intitule": "Carrefour", "places": 3}]}
    if demandes is not None:
        corps["demandes"] = demandes
    m = scene["bureau"].post(reverse("manifestations"), corps, format="json").data
    scene["bureau"].post(reverse("manifestation_geste", args=[m["id"]]), {"geste": "publier"}, format="json")
    return m


@pytest.mark.django_db
class TestPartage:
    def test_publication_invite_les_communes_selon_qu_elles_ont_un_compte(self, scene):
        _publier(scene, communes=("33167", "33119", "33999"))
        etats = dict(PartageManifestation.objects.values_list("commune_code", "invitation"))
        assert etats == {"33167": "PREVENUE", "33119": "INVITEE", "33999": "INJOIGNABLE"}
        assert any("Manifestation sur votre commune" in n.titre for n in Notification.objects.all())
        # Les cinq demandes par défaut, répertoire de la commune compris (14/12/2026).
        assert LignePartage.objects.filter(partage__commune_code="33167").count() == 5

    def test_la_mairie_accepte_et_l_association_voit_le_contact(self, scene):
        m = _publier(scene)
        partage = PartageManifestation.objects.get()
        url = reverse("partage_commune", args=[partage.id])
        # L'association ne décide pas pour la mairie.
        assert scene["bureau"].post(url, {"geste": "accepter", "element": "CONTACT_JOUR_J"}, format="json").status_code == 403
        scene["agent"].post(url, {"geste": "accepter", "element": "CONTACT_JOUR_J"}, format="json")
        scene["agent"].patch(url, {"referent_nom": "Agent d'astreinte", "referent_telephone": "0556000000"}, format="json")
        fiche = scene["lea"].get(reverse("manifestation", args=[m["id"]])).data
        assert fiche["partages"][0]["ouvert"]["contact"]["telephone"] == "0556000000"
        # La liste de la mairie.
        liste = scene["agent"].get(reverse("manifestations_commune")).data["partages"]
        assert liste[0]["manifestation"]["titre"] == "Course de Floirac" and len(liste[0]["lignes"]) == 8

    def test_l_association_ne_peut_pas_s_offrir_le_pcs_mais_la_mairie_si(self, scene):
        m = _publier(scene, demandes=["PCS_LECTURE", "CONTACT_JOUR_J"])
        partage = PartageManifestation.objects.get()
        assert not partage.lignes.filter(element="PCS_LECTURE").exists()      # demande ignorée
        url_pcs = reverse("partage_pcs", args=[partage.id])
        assert scene["bureau"].get(url_pcs).status_code == 403
        scene["agent"].post(reverse("partage_commune", args=[partage.id]), {"geste": "offrir", "element": "PCS_LECTURE"}, format="json")
        assert scene["bureau"].get(url_pcs).status_code == 200
        assert scene["lea"].get(url_pcs).status_code == 403                  # pas du bureau
        # Une demande ne s'offre pas.
        refus = scene["agent"].post(reverse("partage_commune", args=[partage.id]), {"geste": "offrir", "element": "CONTACT_JOUR_J"}, format="json")
        assert refus.status_code == 400

    def test_fenetre_de_validite_et_annulation(self, scene):
        m = _publier(scene, debut=timezone.now() + datetime.timedelta(days=5))
        partage = PartageManifestation.objects.get()
        pm.decider(partage.lignes.get(element="CONTACT_JOUR_J"), partage.mairie.contacts.first().utilisateur, "accepter")
        assert not pm.accorde(partage, "CONTACT_JOUR_J")                     # pas encore la veille
        assert pm.accorde(partage, "CONTACT_JOUR_J", maintenant=timezone.now() + datetime.timedelta(days=4, hours=12))
        scene["bureau"].post(reverse("manifestation_geste", args=[m["id"]]), {"geste": "annuler"}, format="json")
        assert set(partage.lignes.values_list("statut", flat=True)) == {"RETIRE"}

    def test_alertes_de_la_commune_et_crise_sur_la_commune(self, scene):
        m = _publier(scene)
        partage = PartageManifestation.objects.get()
        scene["lea"].post(reverse("manifestation_poste", args=[m["postes"][0]["id"]]), {"geste": "inscrire"}, format="json")
        agent = partage.mairie.contacts.first().utilisateur
        for e in ("ALERTES_COMMUNE", "CRISE_COMMUNE"):
            pm.decider(partage.lignes.get(element=e), agent, "accepter")
        assert scene["lea_user"] in pm.personnes_alertees(partage.mairie)
        crise = Crisis.objects.create(name="Orage sur Floirac", type="AUTRE", location="POINT (-0.52 44.83)", zone_communes=["33167"])
        crise.save()                                                            # deuxième enregistrement : pas de doublon
        assert sum("Orage sur Floirac" in n.titre for n in Notification.objects.filter(utilisateur=scene["lea_user"])) == 1

    def test_intervenir_sur_une_crise_engage_l_association(self, scene):
        _publier(scene)
        partage = PartageManifestation.objects.get()
        crise = Crisis.objects.create(name="Crue", type="INONDATION", location="POINT (-0.52 44.83)", zone_communes=["33167"])
        r = scene["agent"].post(reverse("partage_commune", args=[partage.id]),
                                {"geste": "offrir", "element": "INTERVENTION_CRISE", "crise": str(crise.id)}, format="json")
        assert r.status_code == 200, r.data
        implication = ImplicationInstitution.objects.get(crise=crise, institution=scene["asso"])
        assert implication.statut == "VALIDEE" and implication.communes == ["33167"]

    def test_rien_en_clair(self, scene):
        _publier(scene)
        partage = PartageManifestation.objects.get()
        scene["agent"].patch(reverse("partage_commune", args=[partage.id]),
                             {"referent_nom": "Jeanne Astreinte", "consignes": "Parking interdit rue Pasteur"}, format="json")
        with connection.cursor() as c:
            c.execute("SELECT referent_nom, consignes FROM core_partagemanifestation")
            nom, consignes = c.fetchone()
        assert "Jeanne" not in nom and "Pasteur" not in consignes


@pytest.mark.django_db
def test_menu_signale_un_compte_d_association(scene, create_user):
    u = create_user(username="menu@asso.fr", email="menu@asso.fr", type="SECOURS")
    u.institution = scene["asso"]
    u.save()
    assert _client(u).get(reverse("compteurs-menu")).data["association"] is True


@pytest.mark.django_db
def test_le_bureau_place_un_point_et_la_mairie_le_voit(scene):
    m = _publier(scene)
    poste = m["postes"][0]
    assert poste["latitude"] is None
    # Placer seulement : l'intitulé et les horaires ne bougent pas.
    r = scene["bureau"].patch(reverse("manifestation_poste", args=[poste["id"]]),
                              {"latitude": 44.83, "longitude": -0.52, "type_point": "SIGNALISATION"}, format="json")
    assert r.status_code == 200, r.data
    apres = r.data["postes"][0]
    assert apres["intitule"] == "Carrefour" and apres["type_point"] == "SIGNALISATION"
    # Un simple inscrit ne déplace rien.
    assert scene["lea"].patch(reverse("manifestation_poste", args=[poste["id"]]), {"latitude": 1, "longitude": 1},
                              format="json").status_code == 403
    points = scene["agent"].get(reverse("manifestations_commune")).data["partages"][0]["points"]
    assert points == [{"intitule": "Carrefour", "type_point_libelle": "Point de signalisation", "type_point": "SIGNALISATION",
                       "latitude": pytest.approx(44.83), "longitude": pytest.approx(-0.52)}]


@pytest.mark.django_db
class TestInterventionRetiree:
    """« Intervenir sur une crise » retiré, annulé ou échu : l'association n'est plus acteur de
    la crise pour la commune (22/12/2026)."""

    def _offrir(self, scene, crise):
        partage = PartageManifestation.objects.get()
        r = scene["agent"].post(reverse("partage_commune", args=[partage.id]),
                                {"geste": "offrir", "element": "INTERVENTION_CRISE", "crise": str(crise.id)}, format="json")
        assert r.status_code == 200, r.data
        return partage

    def _crise(self, **kw):
        return Crisis.objects.create(name="Crue", type="INONDATION", location="POINT (-0.52 44.83)",
                                     zone_communes=["33167"], **kw)

    def test_retirer_retire_l_association_de_la_crise(self, scene):
        _publier(scene)
        crise = self._crise()
        partage = self._offrir(scene, crise)
        r = scene["agent"].post(reverse("partage_commune", args=[partage.id]),
                                {"geste": "retirer", "element": "INTERVENTION_CRISE"}, format="json")
        assert r.status_code == 200, r.data
        implication = ImplicationInstitution.objects.get(crise=crise, institution=scene["asso"])
        assert implication.communes == [] and implication.statut == "EN_ATTENTE"

    def test_l_association_garde_les_communes_obtenues_par_ailleurs(self, scene):
        _publier(scene)
        crise = self._crise()
        ImplicationInstitution.objects.create(crise=crise, institution=scene["asso"], type_implication="ACTEUR",
                                              statut="VALIDEE", communes=["33119"])
        partage = self._offrir(scene, crise)
        implication = ImplicationInstitution.objects.get(crise=crise, institution=scene["asso"])
        assert sorted(implication.communes) == ["33119", "33167"]
        scene["agent"].post(reverse("partage_commune", args=[partage.id]),
                            {"geste": "retirer", "element": "INTERVENTION_CRISE"}, format="json")
        implication.refresh_from_db()
        assert implication.communes == ["33119"] and implication.statut == "VALIDEE"

    def test_un_accord_pour_toute_la_crise_n_est_ni_reduit_ni_retire(self, scene):
        _publier(scene)
        crise = self._crise()
        ImplicationInstitution.objects.create(crise=crise, institution=scene["asso"], type_implication="ACTEUR",
                                              statut="VALIDEE", communes=[])
        partage = self._offrir(scene, crise)
        implication = ImplicationInstitution.objects.get(crise=crise, institution=scene["asso"])
        assert implication.communes == []
        scene["agent"].post(reverse("partage_commune", args=[partage.id]),
                            {"geste": "retirer", "element": "INTERVENTION_CRISE"}, format="json")
        implication.refresh_from_db()
        assert implication.communes == [] and implication.statut == "VALIDEE"

    def test_l_annulation_de_la_manifestation_retire_aussi(self, scene):
        m = _publier(scene)
        crise = self._crise()
        self._offrir(scene, crise)
        scene["bureau"].post(reverse("manifestation_geste", args=[m["id"]]), {"geste": "annuler"}, format="json")
        implication = ImplicationInstitution.objects.get(crise=crise, institution=scene["asso"])
        assert implication.communes == [] and implication.statut == "EN_ATTENTE"

    def test_la_fin_de_la_fenetre_retire_aussi(self, scene):
        _publier(scene)
        crise = self._crise()
        partage = self._offrir(scene, crise)
        assert pm.retirer_les_interventions_echues() == 0                    # manifestation en cours
        apres = timezone.now() + datetime.timedelta(days=3)
        assert pm.retirer_les_interventions_echues(maintenant=apres) == 1
        assert partage.lignes.get(element="INTERVENTION_CRISE").statut == "RETIRE"
        implication = ImplicationInstitution.objects.get(crise=crise, institution=scene["asso"])
        assert implication.communes == [] and implication.statut == "EN_ATTENTE"
        assert pm.retirer_les_interventions_echues(maintenant=apres) == 0

    def test_l_intervention_ne_s_ouvre_pas_avant_la_manifestation(self, scene):
        _publier(scene, debut=timezone.now() + datetime.timedelta(days=5))
        crise = self._crise()
        partage = PartageManifestation.objects.get()
        r = scene["agent"].post(reverse("partage_commune", args=[partage.id]),
                                {"geste": "offrir", "element": "INTERVENTION_CRISE", "crise": str(crise.id)}, format="json")
        assert r.status_code == 400
        assert not ImplicationInstitution.objects.filter(crise=crise, institution=scene["asso"]).exists()

    def test_une_crise_de_la_formation_ne_s_offre_pas(self, scene):
        _publier(scene)
        crise = self._crise(environment="DEMO")
        partage = PartageManifestation.objects.get()
        for identifiant in (str(crise.id), "pas-un-identifiant"):
            r = scene["agent"].post(reverse("partage_commune", args=[partage.id]),
                                    {"geste": "offrir", "element": "INTERVENTION_CRISE", "crise": identifiant}, format="json")
            assert r.status_code == 400
        assert not ImplicationInstitution.objects.filter(institution=scene["asso"]).exists()


@pytest.mark.django_db
class TestCriseSurLaCommune:
    """Le signal « crise sur la commune » ne part ni pour une crise d'essai, ni d'une zone à l'autre."""

    def _accorder(self, scene):
        m = _publier(scene)
        partage = PartageManifestation.objects.get()
        scene["lea"].post(reverse("manifestation_poste", args=[m["postes"][0]["id"]]), {"geste": "inscrire"}, format="json")
        pm.decider(partage.lignes.get(element="CRISE_COMMUNE"), partage.mairie.contacts.first().utilisateur, "accepter")
        return partage

    def _prevenus(self, scene, nom):
        return sum(nom in n.titre for n in Notification.objects.filter(utilisateur=scene["lea_user"]))

    def test_une_crise_de_la_formation_ne_previent_pas_une_vraie_manifestation(self, scene):
        partage = self._accorder(scene)
        Crisis.objects.create(name="Exercice de formation", type="AUTRE", location="POINT (-0.52 44.83)",
                              zone_communes=["33167"], environment="DEMO")
        assert self._prevenus(scene, "Exercice de formation") == 0
        partage.refresh_from_db()
        assert partage.crises_signalees in ([], None)

    def test_une_crise_d_essai_ne_previent_personne(self, scene):
        self._accorder(scene)
        Crisis.objects.create(name="Crise d'essai", type="AUTRE", location="POINT (-0.52 44.83)",
                              zone_communes=["33167"], essai=True)
        assert self._prevenus(scene, "Crise d'essai") == 0

    def test_une_vraie_crise_previent_toujours(self, scene):
        self._accorder(scene)
        Crisis.objects.create(name="Orage réel", type="AUTRE", location="POINT (-0.52 44.83)", zone_communes=["33167"])
        assert self._prevenus(scene, "Orage réel") == 1
