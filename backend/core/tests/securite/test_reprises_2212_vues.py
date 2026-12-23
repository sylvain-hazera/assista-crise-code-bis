"""Relecture du 22/12/2026, zones « vues » : ce qu'une autre structure, la zone de démonstration ou
un simple lien de courriel ne doivent plus pouvoir faire."""
import pathlib
from unittest import mock

import pytest
from django.urls import reverse
from rest_framework.test import APIClient
from core.tests.outils_vues import patch_vues

from core.models import (
    Commune, ContactInstitution, Crisis, Dossier, EngagementRessource, Habitation,
    HabilitationRegistreVulnerables, ImplicationInstitution, Institution, InstitutionType, Mission, Offer,
    OfferType, Plan, PointOperationnel, PointType, QualiteDesignataire, Request, RequestType,
    RoleOperationnel, Team, User,
)

ICI, AILLEURS = "29027", "33229"


def _type(code, public=True):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})
    InstitutionType.objects.filter(pk=t.pk).update(est_public=public)
    t.refresh_from_db()
    return t


def _client(personne=None, demo=False):
    c = APIClient()
    if personne is not None:
        c.force_authenticate(personne)
    if demo:
        c.credentials(HTTP_X_ENVIRONMENT="DEMO")
    return c


def _compte(courriel):
    """Par l'index aveugle : `username` et `email` sont chiffrés, on ne les compare pas en base."""
    from core.crypto_fields import blind_index
    return User.objects.filter(email_bidx=blind_index(courriel)).first()


def _lignes(reponse):
    return reponse.data["results"] if isinstance(reponse.data, dict) and "results" in reponse.data else reponse.data


@pytest.fixture
def monde(db, create_user):
    for code, dep in ((ICI, "29"), (AILLEURS, "33")):
        Commune.objects.update_or_create(code=code, defaults={
            "nom": f"Commune {code}", "departement_code": dep, "epci_code": f"E{dep}", "region_code": f"R{dep}"[:3],
            "centre_latitude": 45.0, "centre_longitude": 0.0})

    def compte(nom, type_, institution=None, bureau=False, demo_role=None):
        u = create_user(username=f"{nom}@test.fr", email=f"{nom}@test.fr", type=type_)
        u.institution = institution
        u.demo_role = demo_role
        u.save()
        if institution:
            ContactInstitution.objects.create(institution=institution, utilisateur=u, actif=True, membre_bureau=bureau)
        return u

    m = {}
    m["mairie_inst"] = Institution.objects.create(nom="Mairie ici", type=_type("MAIRIE"), commune_code=ICI,
                                                  departement_code="29")
    m["voisine_inst"] = Institution.objects.create(nom="Mairie ailleurs", type=_type("MAIRIE"),
                                                   commune_code=AILLEURS, departement_code="33")
    m["asso_inst"] = Institution.objects.create(nom="Association essai", type=_type("aasc", False),
                                                commune_code=AILLEURS, departement_code="33")
    m["maire"] = compte("maire-vues", "AUT_LOCALE", m["mairie_inst"], bureau=True)
    m["voisin"] = compte("voisin-vues", "AUT_LOCALE", m["voisine_inst"], bureau=True)
    m["bureau"] = compte("bureau-vues", "SECOURS", m["asso_inst"], bureau=True)
    m["demo"] = compte("demo-vues", "UTIL_SIMPLE", demo_role="ADMIN")
    m["admin"] = compte("admin-vues", "ADMIN")
    m["crise"] = Crisis.objects.create(name="Crue", type="INONDATION", location="POINT (-3.8 48.18)",
                                       zone_communes=[ICI])
    ImplicationInstitution.objects.create(crise=m["crise"], institution=m["mairie_inst"], utilisateur=m["maire"],
                                          type_implication="ACTEUR", statut="VALIDEE", actif=True)
    m["equipe"] = Team.objects.create(name="Équipe d'ici", institution=m["mairie_inst"])
    m["equipe_voisine"] = Team.objects.create(name="Équipe d'ailleurs", institution=m["voisine_inst"])
    return m


# --------------------------------------------------------------------------- dossiers

@pytest.mark.django_db
class TestDossierParSesGestes:
    @pytest.fixture
    def dossier(self, monde):
        rt, _ = RequestType.objects.get_or_create(type="Essai vues")
        demande = Request.objects.create(title="Toit envolé", request_type=rt, crisis=monde["crise"],
                                         commune_code=ICI, departement_code="29", location="POINT (-3.8 48.18)",
                                         first_name_request="A", last_name_request="B", email_request="ab@test.fr")
        return Dossier.objects.filter(demande=demande).first() or Dossier.objects.create(
            titre="Toit", crise=monde["crise"], demande=demande)

    def test_le_statut_et_l_equipe_ne_se_changent_pas_par_la_fiche(self, monde, dossier):
        avant = dossier.statut
        r = _client(monde["maire"]).patch(reverse("dossier-detail", args=[dossier.id]),
                                          {"statut": Dossier.Statut.CLOTURE}, format="json")
        assert r.status_code in (400, 403), r.data
        r = _client(monde["maire"]).patch(reverse("dossier-detail", args=[dossier.id]),
                                          {"equipe": str(monde["equipe_voisine"].id)}, format="json")
        assert r.status_code in (400, 403), r.data
        dossier.refresh_from_db()
        assert dossier.statut == avant and dossier.equipe_id is None

    def test_seul_l_administrateur_supprime_un_dossier(self, monde, dossier):
        r = _client(monde["maire"]).delete(reverse("dossier-detail", args=[dossier.id]))
        assert r.status_code == 403
        assert Dossier.objects.filter(pk=dossier.pk).exists()
        r = _client(monde["admin"]).delete(reverse("dossier-detail", args=[dossier.id]))
        assert r.status_code == 204


# --------------------------------------------------------------------------- habitations

@pytest.mark.django_db
class TestHabitations:
    def test_la_liste_se_demande_pour_une_crise_ou_une_commune(self, monde):
        Habitation.objects.create(adresse="1 rue du Port", commune_code=ICI, location="POINT (-3.8 48.18)")
        Habitation.objects.create(adresse="2 rue du Bourg", commune_code=AILLEURS, location="POINT (-0.5 44.8)")

        assert len(_lignes(_client().get(reverse("habitation-list")))) == 0
        ici = _lignes(_client().get(reverse("habitation-list"), {"commune_code": ICI}))
        assert len(ici) == 1
        assert len(_lignes(_client(monde["admin"]).get(reverse("habitation-list")))) == 2

    def test_la_recherche_reste_dans_la_commune(self, monde):
        Habitation.objects.create(adresse="1 rue du Port", commune_code=ICI, location="POINT (-3.8 48.18)")
        Habitation.objects.create(adresse="9 rue du Port", commune_code=AILLEURS, location="POINT (-0.5 44.8)")

        vues = _lignes(_client().get(reverse("habitation-list"), {"commune_code": ICI, "recherche": "port"}))
        assert len(vues) == 1

    def test_un_identifiant_de_crise_mal_forme_ne_plante_pas(self, monde):
        r = _client().get(reverse("habitation-list"), {"crise": "pas-un-uuid"})
        assert r.status_code in (200, 400)

    def test_un_rattachement_ne_se_modifie_pas(self, monde):
        inconnu = "00000000-0000-0000-0000-000000000000"
        for chemin in ("rattachements-habitations", "habitations-commentaires"):
            for geste in ("patch", "put", "delete"):
                r = getattr(_client(monde["maire"]), geste)(f"/api/{chemin}/{inconnu}/", {}, format="json")
                assert r.status_code == 405, (chemin, geste, r.status_code)


# --------------------------------------------------------------------------- registre des vulnérables

@pytest.mark.django_db
class TestRegistreEtDemonstration:
    def test_une_designation_de_demonstration_ne_vaut_pas_en_reel(self, monde):
        from core.vulnerabilites import habilitation_active

        HabilitationRegistreVulnerables.objects.create(
            institution=monde["mairie_inst"], utilisateur=monde["maire"], accordee_par=monde["maire"],
            qualite_accordant=QualiteDesignataire.MAIRE, attestation_accordant=True, environment="DEMO")

        assert habilitation_active(monde["maire"], monde["mairie_inst"], "PROD") is None
        assert habilitation_active(monde["maire"], monde["mairie_inst"], "DEMO") is not None

    def test_une_designation_reelle_vaut_dans_les_deux_zones(self, monde):
        from core.vulnerabilites import habilitation_active

        HabilitationRegistreVulnerables.objects.create(
            institution=monde["mairie_inst"], utilisateur=monde["maire"], accordee_par=monde["maire"],
            qualite_accordant=QualiteDesignataire.MAIRE, attestation_accordant=True, environment="PROD")

        assert habilitation_active(monde["maire"], monde["mairie_inst"], "PROD") is not None
        assert habilitation_active(monde["maire"], monde["mairie_inst"], "DEMO") is not None


# --------------------------------------------------------------------------- équipes

@pytest.mark.django_db
class TestInviterUnMembre:
    def _inviter(self, client, equipe, courriel, role="EQUIPIER"):
        RoleOperationnel.objects.get_or_create(code=role, defaults={"libelle": role.title()})
        return client.post(reverse("team-inviter-membre", args=[equipe.id]), {
            "email": courriel, "first_name": "Camille", "last_name": "Essai", "role_code": role}, format="json")

    def test_pas_depuis_la_zone_de_demonstration(self, monde):
        equipe = Team.objects.create(name="Équipe de démonstration", institution=monde["mairie_inst"],
                                     environment="DEMO")
        r = self._inviter(_client(monde["demo"], demo=True), equipe, "invite-demo@test.fr")
        assert r.status_code == 403, r.data
        assert _compte("invite-demo@test.fr") is None

    def test_dans_une_association_le_compte_reste_simple(self, monde):
        equipe = Team.objects.create(name="Équipe de l'association", institution=monde["asso_inst"])
        r = self._inviter(_client(monde["bureau"]), equipe, "invite-asso@test.fr")
        assert r.status_code in (200, 201), r.data
        assert _compte("invite-asso@test.fr").type == "UTIL_SIMPLE"

    def test_dans_une_mairie_le_compte_est_autorite_locale(self, monde):
        r = self._inviter(_client(monde["maire"]), monde["equipe"], "invite-mairie@test.fr")
        assert r.status_code in (200, 201), r.data
        assert _compte("invite-mairie@test.fr").type == "AUT_LOCALE"


@pytest.mark.django_db
class TestRessourcesDEquipe:
    @pytest.fixture
    def offre_d_ailleurs(self, monde):
        ot, _ = OfferType.objects.get_or_create(type="Matériel essai vues")
        return Offer.objects.create(title="Groupe électrogène", offer_type=ot, commune_code=AILLEURS,
                                    departement_code="33", first_name_offer="Dominique", last_name_offer="Essai",
                                    email_offer="dominique-vues@test.fr")

    def test_une_offre_hors_de_son_perimetre_ne_se_prend_pas(self, monde, offre_d_ailleurs):
        r = _client(monde["maire"]).post(reverse("team-assigner-ressource", args=[monde["equipe"].id]),
                                         {"offer_id": str(offre_d_ailleurs.id)}, format="json")
        assert r.status_code == 403, r.data
        assert not monde["equipe"].assigned_offers.exists()

    def test_la_mairie_de_la_commune_la_prend(self, monde, offre_d_ailleurs):
        r = _client(monde["voisin"]).post(reverse("team-assigner-ressource", args=[monde["equipe_voisine"].id]),
                                          {"offer_id": str(offre_d_ailleurs.id)}, format="json")
        assert r.status_code == 200, r.data
        assert monde["equipe_voisine"].assigned_offers.filter(pk=offre_d_ailleurs.pk).exists()

    def test_le_statut_d_un_engagement_ne_se_change_que_par_son_equipe(self, monde, offre_d_ailleurs):
        monde["equipe_voisine"].assigned_offers.add(offre_d_ailleurs)
        engagement = EngagementRessource.objects.create(offer=offre_d_ailleurs, team=monde["equipe_voisine"])
        avant = engagement.statut

        r = _client(monde["maire"]).post(reverse("team-definir-statut-ressource", args=[monde["equipe"].id]),
                                         {"offer_id": str(offre_d_ailleurs.id), "statut": "ARRIVE"}, format="json")

        assert r.status_code == 403, r.data
        engagement.refresh_from_db()
        assert engagement.statut == avant

    def test_on_ne_retire_que_ce_que_l_equipe_tient(self, monde, offre_d_ailleurs):
        r = _client(monde["maire"]).post(reverse("team-retirer-ressource", args=[monde["equipe"].id]),
                                         {"offer_id": str(offre_d_ailleurs.id)}, format="json")
        assert r.status_code == 400, r.data


@pytest.mark.django_db
class TestLierUnPoint:
    def test_le_point_d_une_autre_institution_ne_se_rattache_pas(self, monde):
        pt = PointType.objects.create(code="ACCUEIL_VUES", libelle="Centre d'accueil")
        point = PointOperationnel.objects.create(nom="Gymnase d'ailleurs", type=pt, responsable=monde["voisin"])

        r = _client(monde["maire"]).post(reverse("team-lier-point", args=[monde["equipe"].id]),
                                         {"point_id": str(point.id)}, format="json")

        assert r.status_code == 403, r.data
        point.refresh_from_db()
        assert point.equipe_id is None

    def test_son_propre_point_se_rattache(self, monde):
        pt = PointType.objects.create(code="ACCUEIL_VUES_2", libelle="Centre d'accueil")
        point = PointOperationnel.objects.create(nom="Gymnase d'ici", type=pt, responsable=monde["maire"])

        r = _client(monde["maire"]).post(reverse("team-lier-point", args=[monde["equipe"].id]),
                                         {"point_id": str(point.id)}, format="json")

        assert r.status_code == 200, r.data


# --------------------------------------------------------------------------- plans

@pytest.mark.django_db
class TestPlans:
    def test_on_n_inscrit_pas_le_point_d_une_autre_institution(self, monde):
        pt = PointType.objects.create(code="ACCUEIL_PLAN", libelle="Centre d'accueil")
        point = PointOperationnel.objects.create(nom="Gymnase d'ailleurs", type=pt, responsable=monde["voisin"])

        r = _client(monde["maire"]).post(reverse("plan-list"), {
            "nom": "Plan inondation", "points_ids": [str(point.id)]}, format="json")

        assert r.status_code == 400, r.data
        assert not Plan.objects.filter(nom="Plan inondation").exists()

    def test_on_n_inscrit_pas_une_equipe_de_l_autre_zone(self, monde):
        equipe_demo = Team.objects.create(name="Équipe fictive", institution=monde["mairie_inst"], environment="DEMO")

        r = _client(monde["maire"]).post(reverse("plan-list"), {
            "nom": "Plan mêlé", "equipes_ids": [str(equipe_demo.id)]}, format="json")

        assert r.status_code == 400, r.data

    def test_un_plan_ancien_reste_enregistrable(self, monde):
        plan = Plan.objects.create(nom="Plan d'avant", institution=monde["mairie_inst"])
        plan.equipes.add(monde["equipe_voisine"])   # inscrite avant la règle

        r = _client(monde["maire"]).patch(reverse("plan-detail", args=[plan.id]), {
            "nom": "Plan d'avant, renommé", "equipes_ids": [str(monde["equipe_voisine"].id), str(monde["equipe"].id)],
        }, format="json")

        assert r.status_code == 200, r.data

    def test_activer_sur_une_nouvelle_crise_la_declare_comme_le_formulaire(self, monde):
        plan = Plan.objects.create(nom="Plan crue", institution=monde["mairie_inst"])
        plan.equipes.add(monde["equipe"])

        with patch_vues("preparer_checklist_pcs") as liste_pcs:
            r = _client(monde["maire"]).post(reverse("plan-activer", args=[plan.id]), {
                "nouvelle_crise": {"name": "Crue du plan", "type": "INONDATION",
                                   "location": "POINT (-3.8 48.18)"},
                "equipes": [{"team_id": str(monde["equipe"].id)}],
            }, format="json")

        assert r.status_code == 200, r.data
        assert liste_pcs.called
        assert "points_occupes" in r.data


# --------------------------------------------------------------------------- missions

@pytest.mark.django_db
class TestMissionLisible:
    def test_la_fiche_d_une_autre_structure_ne_s_ouvre_pas(self, monde):
        mission = Mission.objects.create(titre="Reconnaissance", institution=monde["voisine_inst"])

        assert _client(monde["maire"]).get(reverse("mission-detail", args=[mission.id])).status_code == 403
        assert _client(monde["maire"]).get(reverse("mission-rapport", args=[mission.id])).status_code == 403
        assert _client(monde["voisin"]).get(reverse("mission-detail", args=[mission.id])).status_code == 200

    def test_les_structures_de_la_crise_la_lisent(self, monde):
        mission = Mission.objects.create(titre="Pompage", institution=monde["voisine_inst"], crise=monde["crise"])

        assert _client(monde["maire"]).get(reverse("mission-detail", args=[mission.id])).status_code == 200


# --------------------------------------------------------------------------- liens de courriel

@pytest.mark.django_db
class TestLiensDeCourriel:
    @pytest.fixture
    def demande(self, monde):
        rt, _ = RequestType.objects.get_or_create(type="Essai liens")
        d = Request.objects.create(title="<script>alert(1)</script>", request_type=rt, crisis=monde["crise"],
                                   commune_code=ICI, departement_code="29", location="POINT (-3.8 48.18)",
                                   first_name_request="A", last_name_request="B", email_request="lien@test.fr",
                                   deletion_token="jeton-lien-vues-essai")
        return d

    def test_ouvrir_le_lien_ne_desactive_rien(self, demande):
        r = APIClient().get(reverse("delete_request", args=[demande.deletion_token]))

        assert r.status_code == 200
        assert b"<form method='post'>" in r.content
        demande.refresh_from_db()
        assert demande.actif is True

    def test_le_titre_est_echappe(self, demande):
        r = APIClient().get(reverse("delete_request", args=[demande.deletion_token]))

        assert b"<script>alert(1)</script>" not in r.content
        assert b"&lt;script&gt;" in r.content
        assert "default-src 'none'" in r["Content-Security-Policy"]

    def test_appuyer_desactive(self, demande):
        r = APIClient().post(reverse("delete_request", args=[demande.deletion_token]))

        assert r.status_code == 200
        demande.refresh_from_db()
        assert demande.actif is False
        assert b"<script>alert(1)</script>" not in r.content


# --------------------------------------------------------------------------- modèles

@pytest.mark.django_db
class TestRattachementRetire:
    def _habiliter(self, monde):
        return HabilitationRegistreVulnerables.objects.create(
            institution=monde["mairie_inst"], utilisateur=monde["maire"], accordee_par=monde["maire"],
            qualite_accordant=QualiteDesignataire.MAIRE, attestation_accordant=True)

    def test_desactive_il_perd_son_perimetre_et_le_registre(self, monde):
        habilitation = self._habiliter(monde)
        contact = ContactInstitution.objects.get(utilisateur=monde["maire"], institution=monde["mairie_inst"])

        contact.actif = False
        contact.save(update_fields=["actif"])

        monde["maire"].refresh_from_db()
        habilitation.refresh_from_db()
        assert monde["maire"].institution_id is None
        assert habilitation.actif is False and habilitation.date_retrait is not None

    def test_supprime_aussi(self, monde):
        habilitation = self._habiliter(monde)

        ContactInstitution.objects.filter(utilisateur=monde["maire"], institution=monde["mairie_inst"]).delete()

        monde["maire"].refresh_from_db()
        habilitation.refresh_from_db()
        assert monde["maire"].institution_id is None and habilitation.actif is False

    def test_le_raccourci_passe_sur_son_autre_institution(self, monde):
        ContactInstitution.objects.create(institution=monde["asso_inst"], utilisateur=monde["maire"], actif=True)
        contact = ContactInstitution.objects.get(utilisateur=monde["maire"], institution=monde["mairie_inst"])

        contact.actif = False
        contact.save(update_fields=["actif"])

        monde["maire"].refresh_from_db()
        assert monde["maire"].institution_id == monde["asso_inst"].id

    def test_un_rattachement_voisin_n_est_pas_touche(self, monde):
        habilitation = self._habiliter(monde)
        autre = ContactInstitution.objects.create(institution=monde["asso_inst"], utilisateur=monde["maire"], actif=True)

        autre.actif = False
        autre.save(update_fields=["actif"])

        monde["maire"].refresh_from_db()
        habilitation.refresh_from_db()
        assert monde["maire"].institution_id == monde["mairie_inst"].id and habilitation.actif is True


@pytest.mark.django_db
class TestJetonEnregistreSeul:
    def test_l_empreinte_suit_le_jeton(self, monde):
        from core.crypto_fields import empreinte_jeton

        ot, _ = OfferType.objects.get_or_create(type="Matériel essai jeton")
        offre = Offer.objects.create(title="Barque", offer_type=ot, first_name_offer="A", last_name_offer="B",
                                     email_offer="barque@test.fr")
        offre.reponse_token = "jeton-de-reponse-essai"
        offre.save(update_fields=["reponse_token"])

        assert Offer.objects.filter(reponse_token_empreinte=empreinte_jeton("jeton-de-reponse-essai")).exists()


@pytest.mark.django_db
class TestFichierDeLaLigneSupprimee:
    def test_la_photo_part_avec_la_demande(self, monde, settings, tmp_path, django_capture_on_commit_callbacks):
        from django.core.files.base import ContentFile
        from core.models import RequestPhoto

        settings.MEDIA_ROOT = str(tmp_path)
        rt, _ = RequestType.objects.get_or_create(type="Essai fichiers")
        demande = Request.objects.create(title="Cave inondée", request_type=rt, crisis=monde["crise"],
                                         commune_code=ICI, departement_code="29", location="POINT (-3.8 48.18)",
                                         first_name_request="A", last_name_request="B", email_request="cave@test.fr")
        photo = RequestPhoto(request=demande)
        photo.image.save("cave.jpg", ContentFile(b"\xff\xd8\xff\xe0essai"), save=False)
        RequestPhoto.objects.bulk_create([photo])   # sans validation d'image : seul le fichier compte ici
        chemin = pathlib.Path(photo.image.path)
        assert chemin.exists()

        with django_capture_on_commit_callbacks(execute=True):
            Request.objects.filter(pk=demande.pk).delete()   # la photo part en cascade

        assert not RequestPhoto.objects.filter(pk=photo.pk).exists()
        assert not chemin.exists()

    def test_une_suppression_annulee_ne_perd_rien(self, monde, settings, tmp_path, django_capture_on_commit_callbacks):
        from django.core.files.base import ContentFile
        from core.models import RequestPhoto

        settings.MEDIA_ROOT = str(tmp_path)
        rt, _ = RequestType.objects.get_or_create(type="Essai fichiers")
        demande = Request.objects.create(title="Cave inondée", request_type=rt, crisis=monde["crise"],
                                         commune_code=ICI, departement_code="29", location="POINT (-3.8 48.18)",
                                         first_name_request="A", last_name_request="B", email_request="cave2@test.fr")
        photo = RequestPhoto(request=demande)
        photo.image.save("cave2.jpg", ContentFile(b"\xff\xd8\xff\xe0essai"), save=False)
        RequestPhoto.objects.bulk_create([photo])
        chemin = pathlib.Path(photo.image.path)

        with django_capture_on_commit_callbacks(execute=False):   # transaction jamais validée
            Request.objects.filter(pk=demande.pk).delete()

        assert chemin.exists()


# --------------------------------------------------------------------------- views-4 (23/12/2026)

def _relogement(monde, **kw):
    from core.models import DossierRelogement
    return DossierRelogement.objects.create(crise=monde["crise"], institution=monde["mairie_inst"],
                                            nom_referent="Famille Essai", nombre_adultes=2, environment="PROD", **kw)


@pytest.mark.django_db
class TestRelogementParSonInstitution:
    def test_une_autre_structure_de_la_crise_lit_sans_ecrire(self, monde):
        from core.models import DossierRelogement
        dossier = _relogement(monde)
        monde["crise"].assigned_teams.add(monde["equipe_voisine"])
        voisin = _client(monde["voisin"])

        assert voisin.get(reverse("dossierrelogement-detail", args=[dossier.id])).status_code == 200
        r = voisin.patch(reverse("dossierrelogement-detail", args=[dossier.id]), {"nom_referent": "X"}, format="json")
        assert r.status_code == 403
        assert voisin.delete(reverse("dossierrelogement-detail", args=[dossier.id])).status_code == 403
        assert voisin.post(reverse("dossierrelogement-cloturer-solution", args=[dossier.id]), {}, format="json").status_code == 403
        assert DossierRelogement.objects.get(pk=dossier.pk).nom_referent == "Famille Essai"

    def test_institution_et_crise_figees_suppression_tracee(self, monde):
        from core.models import AuditLog, DossierRelogement
        dossier = _relogement(monde)
        maire = _client(monde["maire"])
        r = maire.patch(reverse("dossierrelogement-detail", args=[dossier.id]),
                        {"institution": str(monde["voisine_inst"].id)}, format="json")
        assert r.status_code == 400
        assert maire.delete(reverse("dossierrelogement-detail", args=[dossier.id])).status_code == 204
        assert not DossierRelogement.objects.filter(pk=dossier.pk).exists()
        assert AuditLog.objects.filter(objet_type="DossierRelogement", objet_id=str(dossier.id),
                                       action__code="SUPPRESSION").exists()

    def test_creation_sans_rattachement_ni_crise_etrangere(self, monde, create_user):
        crise_ailleurs = Crisis.objects.create(name="Feu", type="INCENDIE", location="POINT (-0.5 44.8)",
                                               zone_communes=[AILLEURS])
        donnees = {"crise": str(crise_ailleurs.id), "institution": str(monde["voisine_inst"].id),
                   "nom_referent": "Famille", "nombre_adultes": 1}
        r = _client(monde["maire"]).post(reverse("dossierrelogement-list"), donnees, format="json")
        assert r.status_code == 403, r.data
        donnees["crise"] = str(monde["crise"].id)
        r = _client(monde["maire"]).post(reverse("dossierrelogement-list"), donnees, format="json")
        assert r.status_code == 201, r.data
        assert r.data["institution"] == monde["mairie_inst"].id or str(r.data["institution"]) == str(monde["mairie_inst"].id)


@pytest.mark.django_db
class TestRadioParStructure:
    def test_passerelle_meshtastic_d_une_autre_structure(self, monde):
        from core.models import CompagnonMeshtastic
        passerelle = CompagnonMeshtastic.objects.create(nom="Pont mairie", node_num=4242,
                                                        institution=monde["mairie_inst"])
        voisin = _client(monde["voisin"])
        r = voisin.patch(reverse("compagnonmeshtastic-detail", args=[passerelle.id]),
                         {"broker_host": "mqtt.pirate.example"}, format="json")
        assert r.status_code == 403
        assert voisin.delete(reverse("compagnonmeshtastic-detail", args=[passerelle.id])).status_code == 403
        r = _client(monde["maire"], demo=True).patch(reverse("compagnonmeshtastic-detail", args=[passerelle.id]),
                                                     {"nom": "X"}, format="json")
        assert r.status_code in (403, 404)
        passerelle.refresh_from_db()
        assert passerelle.broker_host != "mqtt.pirate.example" and passerelle.nom == "Pont mairie"

    def test_canal_et_relais_d_une_autre_structure(self, monde):
        from core.models import CanalMeshCore, RelaisMeshCore
        canal = CanalMeshCore.objects.create(nom="Mairie ici", institution=monde["mairie_inst"])
        relais = RelaisMeshCore.objects.create(nom="Clocher", institution=monde["mairie_inst"])
        voisin = _client(monde["voisin"])
        assert voisin.delete(reverse("canalmeshcore-detail", args=[canal.id])).status_code == 403
        assert voisin.patch(reverse("relaismeshcore-detail", args=[relais.id]), {"nom": "X"},
                            format="json").status_code == 403
        r = voisin.post(reverse("canalmeshcore-list"), {"nom": "#usurpe", "institution": str(monde["mairie_inst"].id)},
                        format="json")
        assert r.status_code == 403, r.data
        r = voisin.post(reverse("canalmeshcore-list"), {"nom": "#le-mien"}, format="json")
        assert r.status_code == 201, r.data
        assert str(CanalMeshCore.objects.get(nom="#le-mien").institution_id) == str(monde["voisine_inst"].id)
        assert CanalMeshCore.objects.filter(pk=canal.pk).exists()

    def test_noeud_personnel_d_un_compte_d_une_autre_structure(self, monde):
        r = _client(monde["voisin"]).post(reverse("noeudmeshutilisateur-list"),
                                          {"utilisateur": str(monde["maire"].id), "pubkey_hex": "ab" * 32},
                                          format="json")
        assert r.status_code == 403


@pytest.mark.django_db
class TestCanauxRadioLienAvecLeCanal:
    def test_sortant_reserve_aux_comptes_lies_au_canal(self, monde, create_user):
        from core.models import CanalMeshCore, MessageCanalMeshCore
        canal = CanalMeshCore.objects.create(nom="Mairie ici", institution=monde["mairie_inst"])
        citoyen = create_user(username="citoyen-radio@test.fr", email="citoyen-radio@test.fr", type="UTIL_SIMPLE")
        donnees = {"canal": str(canal.id), "direction": "SORTANT", "contenu": "Bonjour"}
        assert _client(citoyen).post(reverse("messagecanalmeshcore-list"), donnees, format="json").status_code == 403
        assert _client(monde["voisin"]).post(reverse("messagecanalmeshcore-list"), donnees,
                                             format="json").status_code == 403
        r = _client(monde["maire"]).post(reverse("messagecanalmeshcore-list"), {**donnees, "statut": "ENVOYE"},
                                         format="json")
        assert r.status_code == 201, r.data
        message = MessageCanalMeshCore.objects.get(canal=canal)
        assert message.statut == "EN_ATTENTE" and message.contenu == "Bonjour"

    def test_lecture_bornee_aux_canaux_de_ses_structures(self, monde):
        from core.models import CanalMeshCore, MessageCanalMeshCore
        canal = CanalMeshCore.objects.create(nom="Mairie ici", institution=monde["mairie_inst"])
        MessageCanalMeshCore.objects.create(canal=canal, direction="ENTRANT", contenu="Chez nous")
        assert _lignes(_client(monde["voisin"]).get(reverse("messagecanalmeshcore-list"))) == []
        assert len(_lignes(_client(monde["maire"]).get(reverse("messagecanalmeshcore-list")))) == 1

    def test_une_lecture_ne_se_filtre_que_par_l_url(self):
        from rest_framework.test import APIRequestFactory
        from rest_framework.request import Request as DrfRequest
        from rest_framework.parsers import JSONParser
        from core.permissions import PeutAgirPourCompagnon

        brute = APIRequestFactory().generic("GET", "/x/?compagnon=b", '{"compagnon": "a"}',
                                            content_type="application/json")
        requete = DrfRequest(brute, parsers=[JSONParser()])
        assert PeutAgirPourCompagnon._compagnon_designe(requete, object()) == "b"


@pytest.mark.django_db
class TestRadioVivante:
    def test_la_radio_vue_recemment_passe_devant_un_connecte_fige(self, monde):
        import datetime
        from django.utils import timezone
        from core.models import CanalMeshCore, CompagnonMeshCore, ProvisionCanalMeshCore
        from core.views import _provision_designee

        canal = CanalMeshCore.objects.create(nom="Commun")
        figee = CompagnonMeshCore.objects.create(nom="A figée", connexion_type="TCP", dernier_etat="CONNECTE",
                                                 principal=True,
                                                 derniere_connexion=timezone.now() - datetime.timedelta(hours=3))
        vue = CompagnonMeshCore.objects.create(nom="B vue", connexion_type="TCP", dernier_etat="CONNECTE",
                                               derniere_connexion=timezone.now())
        for i, c in enumerate((figee, vue)):
            ProvisionCanalMeshCore.objects.create(canal=canal, compagnon=c, canal_idx=i + 1)
        assert _provision_designee(canal).compagnon_id == vue.id


@pytest.mark.django_db
class TestSynchronisationSituee:
    @pytest.fixture
    def satellite(self, monde, create_user):
        from core.models import Satellite
        service = create_user(username="sat-vues@service.test", email="sat-vues@service.test", type="UTIL_SIMPLE")
        return Satellite.objects.create(institution=monde["mairie_inst"], nom="Sat", profil="FULL",
                                        statut_enrolement="APPROUVE", compte_service=service)

    def test_rien_ne_situe_l_evenement(self, satellite):
        from core.views import _portee_evenement_satellite
        _, refus = _portee_evenement_satellite(satellite, "MessageMeshLog",
                                               {"direction": "SORTANT", "contenu": "x"}, None)
        assert refus

    def test_radio_d_une_autre_structure(self, monde, satellite):
        from core.models import CompagnonMeshCore
        from core.views import _portee_evenement_satellite
        autre = CompagnonMeshCore.objects.create(nom="Autre", connexion_type="TCP", institution=monde["voisine_inst"])
        _, refus = _portee_evenement_satellite(satellite, "MessageMeshLog",
                                               {"compagnon_id": str(autre.id), "direction": "SORTANT"}, None)
        assert refus
        sienne = CompagnonMeshCore.objects.create(nom="Sienne", connexion_type="TCP", institution=monde["mairie_inst"])
        _, refus = _portee_evenement_satellite(satellite, "MessageMeshLog",
                                               {"compagnon_id": str(sienne.id), "direction": "SORTANT"}, None)
        assert refus is None

    def test_auteur_hors_de_l_institution_remplace(self, monde, satellite):
        from core.views import _auteurs_du_satellite
        payload = _auteurs_du_satellite(satellite, "DossierCommentaire",
                                        {"auteur_id": str(monde["voisin"].id)})
        assert str(payload["auteur_id"]) == str(satellite.compte_service_id)
        payload = _auteurs_du_satellite(satellite, "DossierCommentaire", {"auteur_id": str(monde["maire"].id)})
        assert payload["auteur_id"] == str(monde["maire"].id)


@pytest.mark.django_db
class TestPositionsEnMission:
    def test_la_formation_ne_montre_pas_les_benevoles_de_production(self, monde):
        from django.utils import timezone
        from core.models import ContactMeshCore, CompagnonMeshCore, NoeudMeshUtilisateur
        mission = Mission.objects.create(titre="Ronde", institution=monde["mairie_inst"], statut="EN_COURS")
        equipe = monde["equipe"]
        equipe.mission_active = mission
        equipe.save(update_fields=["mission_active"])
        equipe.members.add(monde["maire"])
        NoeudMeshUtilisateur.objects.create(utilisateur=monde["maire"], pubkey_hex="cd" * 32)
        radio = CompagnonMeshCore.objects.create(nom="P", connexion_type="TCP")
        ContactMeshCore.objects.create(compagnon=radio, pubkey_hex="cd" * 32, nom="T", location="POINT (-3.8 48.18)",
                                       dernier_advert=timezone.now())
        url = reverse("noeudmeshutilisateur-positions-en-mission")
        assert len(_client(monde["maire"]).get(url).data) == 1
        assert _client(monde["voisin"]).get(url).data == []
        monde["maire"].demo_role = "AUT_LOCALE"
        monde["maire"].save(update_fields=["demo_role"])
        r = _client(monde["maire"], demo=True).get(url)
        assert r.status_code == 403 or r.data == []


# --------------------------------------------------------------------------- droits-auth (23/12/2026)

@pytest.mark.django_db
class TestCompteDeServiceNeSeChoisitPas:
    def test_l_adresse_de_service_ne_s_inscrit_pas(self):
        r = APIClient().post(reverse("auth_register"), {
            "email": "intrus@pont.assista-crise.local", "password": "Un-mot-de-passe-solide-42",
            "first_name": "A", "last_name": "B", "type": "UTIL_SIMPLE"}, format="json")
        assert r.status_code == 400
        assert _compte("intrus@pont.assista-crise.local") is None

    def test_l_identifiant_suit_l_adresse(self):
        r = APIClient().post(reverse("auth_register"), {
            "email": "habitant-ident@test.fr", "username": "x@service.assista-crise.local",
            "password": "Un-mot-de-passe-solide-42", "first_name": "A", "last_name": "B",
            "type": "UTIL_SIMPLE"}, format="json")
        assert r.status_code in (200, 201), r.data
        compte = _compte("habitant-ident@test.fr")
        assert compte.username == "habitant-ident@test.fr"
        r = _client(compte).patch(reverse("auth_me"), {"username": "y@service.assista-crise.local"}, format="json")
        compte.refresh_from_db()
        assert compte.username == "habitant-ident@test.fr"

    def test_l_adresse_seule_ne_fait_pas_un_compte_systeme(self, create_user):
        from core.tracabilite import est_compte_systeme
        faux = create_user(username="faux@service.assista-crise.local", email="faux@service.assista-crise.local",
                           type="UTIL_SIMPLE")
        assert est_compte_systeme(faux) is False
        faux.compte_service_pont = True
        assert est_compte_systeme(faux) is True


@pytest.mark.django_db
class TestLiensAUsageUnique:
    def test_le_lien_de_connexion_ne_sert_qu_une_fois(self, monde):
        from django.contrib.auth.models import update_last_login
        from core.views import build_magic_link, get_user_from_magic_link
        lien = build_magic_link(None, monde["maire"], "magic-login")
        uid, jeton = lien.rstrip("/").split("/")[-2:]
        assert get_user_from_magic_link(uid, jeton, "magic-login") == monde["maire"]
        update_last_login(None, monde["maire"])
        assert get_user_from_magic_link(uid, jeton, "magic-login") is None


class TestFreinDesPonts:
    def test_compteur_a_part_pour_un_service_sur_le_reseau_interne(self):
        from types import SimpleNamespace
        from core.connexion import _service_sur_le_reseau_interne
        pont = SimpleNamespace(is_authenticated=True, username="pont-1@assista-crise.local",
                               compte_service_pont=True, compte_machine=False, pk=1)
        interne = SimpleNamespace(META={"REMOTE_ADDR": "172.18.0.5"})
        dehors = SimpleNamespace(META={"HTTP_X_REAL_IP": "81.250.1.1", "REMOTE_ADDR": "172.18.0.2"})
        assert _service_sur_le_reseau_interne(pont, interne) is True
        assert _service_sur_le_reseau_interne(pont, dehors) is False


# --------------------------------------------------------------------------- personnes-rgpd (23/12/2026)

class TestFichiersImportesBornes:
    def test_trop_de_lignes(self, monkeypatch):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from core import imports
        monkeypatch.setattr(imports, "MAX_LIGNES_IMPORT", 3)
        contenu = "nom;prenom\n" + "".join(f"N{i};P{i}\n" for i in range(5))
        with pytest.raises(ValueError):
            imports.parse_fichier(SimpleUploadedFile("liste.csv", contenu.encode()))

    def test_xlsx_trop_gros_une_fois_decompresse(self, monkeypatch):
        import io
        import zipfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from core import imports
        monkeypatch.setattr(imports, "MAX_OCTETS_DECOMPRESSES_XLSX", 1000)
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("xl/sharedStrings.xml", "a" * 5000)
        with pytest.raises(ValueError):
            imports.parse_fichier(SimpleUploadedFile("liste.xlsx", tampon.getvalue()))


class TestExportsSansFormule:
    def test_la_main_courante_exportee(self):
        import io
        import zipfile
        from core.export import _write_csv
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w") as zf:
            _write_csv(zf, "x.csv", ["commentaire", "n"], [["=HYPERLINK(\"http://x\")", -3]])
        with zipfile.ZipFile(tampon) as zf:
            texte = zf.read("x.csv").decode()
        assert "'=HYPERLINK" in texte and ",-3" in texte


class TestLegendePdfEchappee:
    def test_un_commentaire_n_est_pas_du_balisage(self, monkeypatch):
        from core import rapports_pdf
        monkeypatch.setattr(rapports_pdf, "_vignette", lambda photo, largeur: rapports_pdf._p("image"))
        photo = {"champ": None, "legende": "<font name='x'>a</b> & <b>", "date": "", "empreinte": ""}
        # Balisage déséquilibré : ReportLab levait avant l'échappement, et le rapport tombait.
        sortie = rapports_pdf._annexe_photos([photo], None)
        assert len(sortie) >= 3


@pytest.mark.django_db
class TestImportDuPersonnelHorsFormation:
    def test_refuse_depuis_la_zone_de_formation(self, monde):
        r = _client(monde["maire"], demo=True).post(reverse("import_personnel_communal"), {}, format="multipart")
        assert r.status_code == 403


@pytest.mark.django_db
class TestFusionDeDeuxZones:
    def test_refusee(self, monde):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        Institution.objects.filter(pk=monde["voisine_inst"].pk).update(environment="DEMO", commune_code=ICI)
        with pytest.raises(CommandError):
            call_command("fusionner_institutions", garder=str(monde["mairie_inst"].id),
                         absorber=str(monde["voisine_inst"].id), a_blanc=True)


class TestAnonymisationEnFormation:
    def test_le_recit_ne_part_pas(self):
        from core.management.commands.migrer_crises_vers_demo import TEXTE_ANONYME, position_arrondie, valeur_anonyme
        from django.contrib.gis.geos import Point
        assert valeur_anonyme("title", "Ma maison au 3 rue X est inondée", 1) == TEXTE_ANONYME
        assert valeur_anonyme("description", "Récit", 1, max_length=5) == TEXTE_ANONYME[:5]
        p = position_arrondie(Point(-3.812345, 48.187654, srid=4326))
        assert (p.x, p.y) == (-3.81, 48.19)


@pytest.mark.django_db
class TestConversationsParZone:
    def test_un_canal_communautaire_a_sa_conversation_dans_chaque_zone(self):
        from core import conversations

        reelle = conversations.conversation_communautaire("Public", "PROD")
        fictive = conversations.conversation_communautaire("Public", "DEMO")

        assert reelle.pk != fictive.pk
        assert (reelle.environment, fictive.environment) == ("PROD", "DEMO")
        assert conversations.conversation_communautaire("Public", "PROD").pk == reelle.pk

    def test_la_conversation_d_une_equipe_est_de_la_zone_de_l_equipe(self, monde):
        from core import conversations

        equipe_demo = Team.objects.create(name="Équipe fictive (conversation)", institution=monde["mairie_inst"],
                                          environment="DEMO")
        c = conversations.conversation_equipe(equipe_demo, environment="PROD")

        assert c.environment == "DEMO"
