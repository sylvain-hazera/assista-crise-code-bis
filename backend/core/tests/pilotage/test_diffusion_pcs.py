"""Partenaires prévenus automatiquement des pré-alertes et activations de PCS (05/12/2026,
core/diffusion_pcs.py).

Ce que ces tests verrouillent :
1. Le SDIS ou la préfecture du département reçoit, à ses adresses abonnées, la pré-alerte,
   l'activation et le suivi d'une commune de son secteur ; pas un autre département.
2. Chaque adresse choisit ce qu'elle reçoit ; une même nouvelle ne part qu'une fois.
3. Ni crise d'essai, ni zone de démonstration, ni institution qui n'est pas une commune.
4. L'email accompagne l'information de la préfecture sans la remplacer : la case
   « préfecture informée » reste à la cellule ; la main courante dit qui a été prévenu.
6. Le message est un point de situation daté (centres d'accueil, CRM, localisation, dernier
   point) ; chaque point de situation diffusé repart en suivi.
5. Chaque institution gère ses propres adresses.
"""
from unittest.mock import patch

import pytest
from django.contrib.gis.geos import Point
from django.core import mail
from django.urls import reverse
from rest_framework.test import APIClient

from core import diffusion_pcs
from core.models import (
    InterlocuteurAlertePCS,
    PointOperationnel, PointSituation, PointType, ContactActivationPCS, ContactInstitution, Crisis, EnvoiActivationPCS, EtatCellule, ImplicationInstitution,
    Institution, InstitutionType, JournalCollectivite, User,
)
from core.tests.outils_vues import patch_vues


def _client(u):
    c = APIClient()
    c.force_authenticate(user=u)
    return c


def _institution(nom, code_type, niveau, departement="42"):
    t, _ = InstitutionType.objects.get_or_create(code=code_type, defaults={"libelle": code_type})
    inst = Institution.objects.create(nom=nom, type=t)
    # Sans commune_code, save() ne calcule rien : on pose le secteur à la main.
    Institution.objects.filter(pk=inst.pk).update(secteur_niveau_effectif=niveau, departement_code=departement,
                                                  secteur_nom=f"Département {departement}")
    inst.refresh_from_db()
    return inst


def _agent(inst, nom):
    u = User.objects.create_user(username=f"{nom}@diff.fr", email=f"{nom}@diff.fr", password="x", type="AUT_LOCALE",
                                 first_name=nom, last_name="Test")
    u.institution = inst
    u.save()
    ContactInstitution.objects.create(institution=inst, utilisateur=u, actif=True)
    return u


@pytest.fixture
def terrain(db):
    mairie = _institution("Mairie de Diffusion", "MAIRIE", "commune")
    sdis = _institution("SDIS 42", "SDIS", "departement")
    prefecture = _institution("Préfecture de la Loire", "PREFECTURE", "departement")
    sdis_voisin = _institution("SDIS 69", "SDIS", "departement", departement="69")
    crise = Crisis.objects.create(name="Crue de diffusion", type="INONDATION", location=Point(4.3, 45.4, srid=4326))
    ImplicationInstitution.objects.create(crise=crise, institution=mairie, type_implication="ACTEUR")
    codis = ContactActivationPCS.objects.create(institution=sdis, libelle="CODIS", email="codis@sdis42.fr")
    ContactActivationPCS.objects.create(institution=sdis, libelle="Chef de groupement", email="chef@sdis42.fr",
                                        pre_alerte=False)
    ContactActivationPCS.objects.create(institution=prefecture, libelle="SIDPC", email="sidpc@loire.gouv.fr")
    ContactActivationPCS.objects.create(institution=sdis_voisin, email="codis@sdis69.fr")
    return {"mairie": mairie, "sdis": sdis, "prefecture": prefecture, "crise": crise, "codis": codis,
            "maire": _agent(mairie, "maire"), "chef_sdis": _agent(sdis, "chef")}


@pytest.fixture(autouse=True)
def sur_place():
    """La tâche du worker est jouée sur place."""
    with patch("core.tasks.diffuser_activation_pcs_task.delay", side_effect=diffusion_pcs.diffuser):
        yield


def _destinataires():
    return sorted(m.to[0] for m in mail.outbox)


def _posture(terrain, posture, capture):
    with capture(execute=True):
        r = _client(terrain["maire"]).post(reverse("cellule-etat-list"),
                                           {"crise": str(terrain["crise"].id), "posture": posture}, format="json")
    assert r.status_code == 200, r.data


@pytest.mark.django_db
class TestDiffusion:

    def test_pre_alerte_aux_adresses_abonnees_du_departement(self, terrain, django_capture_on_commit_callbacks):
        _posture(terrain, "VIGILANCE", django_capture_on_commit_callbacks)
        # Le chef de groupement n'a pas demandé les pré-alertes ; le SDIS 69 n'est pas concerné.
        assert _destinataires() == ["codis@sdis42.fr", "sidpc@loire.gouv.fr"]
        assert "Pré-alerte" in mail.outbox[0].subject and "Mairie de Diffusion" in mail.outbox[0].subject
        assert "Crue de diffusion" in mail.outbox[0].body

    def test_activation_previent_tous_sans_cocher_la_prefecture(self, terrain, django_capture_on_commit_callbacks):
        _posture(terrain, "VIGILANCE", django_capture_on_commit_callbacks)
        mail.outbox.clear()
        _posture(terrain, "ACTIVE", django_capture_on_commit_callbacks)
        assert _destinataires() == ["chef@sdis42.fr", "codis@sdis42.fr", "sidpc@loire.gouv.fr"]
        etat = EtatCellule.objects.get(crise=terrain["crise"], institution=terrain["mairie"])
        assert etat.prefecture_informee_le is None
        journal = [j.contenu for j in JournalCollectivite.objects.filter(crise=terrain["crise"])]
        assert any("Prévenus automatiquement" in c and "SDIS 42 (2 adresses)" in c for c in journal)

    def test_une_meme_nouvelle_ne_part_qu_une_fois(self, terrain):
        args = (str(terrain["crise"].pk), str(terrain["mairie"].pk), "ACTIVATION", "Activation du plan", "ACTIVATION:x")
        assert diffusion_pcs.diffuser(*args) == 3
        assert diffusion_pcs.diffuser(*args) == 0
        assert len(mail.outbox) == 3

    def test_un_envoi_en_echec_est_repris_et_l_echec_se_voit(self, terrain):
        """22/12/2026 : relais muet au moment de l'activation, le partenaire n'était jamais prévenu
        et la cellule le croyait prévenu."""
        from core import branding
        from core.models import EnvoiActivationPCS
        args = (str(terrain["crise"].pk), str(terrain["mairie"].pk), "ACTIVATION", "Activation du plan", "ACTIVATION:y")
        vrai_envoi = branding.send_branded_mail
        refuses = []

        def relais_capricieux(*a, **k):
            if not refuses:
                refuses.append(k["recipient_list"][0])
                raise OSError("relais muet")
            return vrai_envoi(*a, **k)

        with patch("core.branding.send_branded_mail", side_effect=relais_capricieux):
            assert diffusion_pcs.diffuser(*args) == 2
        assert diffusion_pcs.reste_a_envoyer(*args[:2], args[4]) == 1
        assert EnvoiActivationPCS.objects.filter(statut="ECHEC").count() == 1

        # Dernier essai manqué : la main courante nomme celui qui manque.
        assert diffusion_pcs.noter_les_echecs(*args[:2], args[4]) == 1
        journal = [j.contenu for j in JournalCollectivite.objects.filter(crise=terrain["crise"])]
        assert any("NON REMIS" in c and "téléphone" in c for c in journal)

        # Le relais répond de nouveau : seul l'envoi manqué repart.
        assert diffusion_pcs.diffuser(*args) == 1
        assert diffusion_pcs.reste_a_envoyer(*args[:2], args[4]) == 0
        assert len(mail.outbox) == 3 and refuses[0] in _destinataires()

    def test_declarer_la_crise_vaut_activation(self, terrain):
        with patch("core.diffusion_pcs.transaction.on_commit", side_effect=lambda f: f()):
            diffusion_pcs.annoncer(terrain["crise"], terrain["mairie"], "ACTIVATION", "Activation du plan",
                                   "ACTIVATION:declaration", auteur=terrain["maire"])
        assert len(mail.outbox) == 3

    def test_ni_essai_ni_demo_ni_autre_chose_qu_une_commune(self, terrain):
        crise = terrain["crise"]
        with patch("core.diffusion_pcs.transaction.on_commit", side_effect=lambda f: f()):
            crise.essai = True
            assert diffusion_pcs.annoncer(crise, terrain["mairie"], "ACTIVATION", "x", "k1") is False
            crise.essai, crise.environment = False, "DEMO"
            assert diffusion_pcs.annoncer(crise, terrain["mairie"], "ACTIVATION", "x", "k2") is False
            crise.environment = "PROD"
            assert diffusion_pcs.annoncer(crise, terrain["sdis"], "ACTIVATION", "x", "k3") is False
        assert mail.outbox == [] and not EnvoiActivationPCS.objects.exists()


@pytest.mark.django_db
class TestAdresses:

    def test_le_sdis_gere_ses_adresses_et_voit_ce_qu_il_a_recu(self, terrain):
        c = _client(terrain["chef_sdis"])
        r = c.post("/api/activations-pcs/", {"libelle": "Astreinte", "email": "Astreinte@SDIS42.fr",
                                             "pre_alerte": False}, format="json")
        assert r.status_code == 201 and r.data["email"] == "astreinte@sdis42.fr" and r.data["pre_alerte"] is False
        assert c.post("/api/activations-pcs/", {"email": "astreinte@sdis42.fr"}, format="json").status_code == 409
        assert c.post("/api/activations-pcs/", {"email": "pas-une-adresse"}, format="json").status_code == 400
        assert c.patch(f"/api/activations-pcs/{r.data['id']}/", {"actif": False}, format="json").data["actif"] is False
        diffusion_pcs.diffuser(str(terrain["crise"].pk), str(terrain["mairie"].pk), "ACTIVATION", "Activation du plan", "k")
        page = c.get("/api/activations-pcs/").data
        assert page["secteur"]["niveau_libelle"] == "Départemental"
        assert len(page["contacts"]) == 3
        assert page["mode"] == "partenaire"
        assert [h["qui"] for h in page["historique"]] == ["Mairie de Diffusion"]
        assert c.delete(f"/api/activations-pcs/{r.data['id']}/").status_code == 204

    def test_les_adresses_d_une_autre_institution_sont_hors_de_portee(self, terrain):
        c = _client(terrain["maire"])
        assert c.patch(f"/api/activations-pcs/{terrain['codis'].id}/", {"actif": False}, format="json").status_code == 403
        assert c.delete(f"/api/activations-pcs/{terrain['codis'].id}/").status_code == 403
        assert c.get("/api/activations-pcs/").data["mode"] == "commune"


@pytest.mark.django_db
class TestFicheDeSituation:

    def test_le_message_dit_la_situation_a_date(self, terrain):
        crise = terrain["crise"]
        crise.zone_communes = []
        crise.save()
        for code, lib, nom, adresse, places in (
                ("HEBERGEMENT", "Centre d'accueil des personnes", "Gymnase Jean-Moulin", "3 rue des Écoles", 120),
                ("REGROUPEMENT_MOYENS", "Point de regroupement des moyens", "Parking de la salle des fêtes", "", None),
                ("CELLULE_CRISE", "Cellule de crise", "Salle du conseil", "Place de la mairie", None),
                ("DISTRIBUTION", "Point de distribution eau/nourriture", "Place du marché", "", None)):
            t, _ = PointType.objects.get_or_create(code=code, defaults={"libelle": lib})
            PointOperationnel.objects.create(nom=nom, type=t, crise=crise, adresse=adresse, capacite_accueil=places,
                                             actif=True)
        PointSituation.objects.create(crise=crise, institution=terrain["mairie"], numero=2,
                                      bilan="12 personnes évacuées", difficultes="Route D8 coupée")
        diffusion_pcs.diffuser(str(crise.pk), str(terrain["mairie"].pk), "ACTIVATION", "Activation du plan", "k")
        corps = mail.outbox[0].body
        for attendu in ("Gymnase Jean-Moulin", "120 places", "Parking de la salle des fêtes",
                        "Poste de commandement : Salle du conseil", "Point de distribution eau/nourriture : 1",
                        "openstreetmap.org", "n° 2", "12 personnes évacuées", "Route D8 coupée",
                        "il ne la remplace pas"):
            assert attendu in corps, attendu

    def test_un_point_de_situation_diffuse_repart_en_suivi(self, terrain, django_capture_on_commit_callbacks):
        with django_capture_on_commit_callbacks(execute=True):
            r = _client(terrain["maire"]).post(reverse("cellule-point-list"), {
                "crise": str(terrain["crise"].id), "bilan": "Aucune victime", "situation": "Décrue amorcée"},
                format="json")
        assert r.status_code in (200, 201), r.data
        sujets = {m.subject for m in mail.outbox}
        assert any("Suivi PCS" in s and "Point de situation" in s for s in sujets)
        assert any("Décrue amorcée" in m.body for m in mail.outbox)


def _annuaire(commune, categorie, email, organisme):
    i = InterlocuteurAlertePCS.objects.create(categorie=categorie, nom="Accueil", organisme=organisme, email=email)
    i.institutions.add(commune)
    return i


@pytest.fixture
def sans_fiche(db):
    """Une commune de l'Ain : ni préfecture ni SDIS inscrits, l'annuaire a l'accueil de la préfecture."""
    mairie = _institution("Mairie de Bourg", "MAIRIE", "commune", departement="01")
    voisine = _institution("Mairie de Voisine", "MAIRIE", "commune", departement="01")
    crise = Crisis.objects.create(name="Orage de Bourg", type="AUTRE", location=Point(5.2, 46.2, srid=4326))
    _annuaire(mairie, "PREFECTURE", "accueil@ain.gouv.fr", "Préfecture de l'Ain")
    _annuaire(mairie, "SOUS_PREFECTURE", "sp-nantua@ain.gouv.fr", "Sous-préfecture de Nantua")
    return {"mairie": mairie, "voisine": voisine, "crise": crise, "maire": _agent(mairie, "maire-bourg"),
            "maire_voisin": _agent(voisine, "maire-voisine")}


def _diffuser(crise, commune, cle="k", evenement="ACTIVATION"):
    return diffusion_pcs.diffuser(str(crise.pk), str(commune.pk), evenement, "Activation du plan", cle)


@pytest.mark.django_db
class TestFichesTenuesParLesCommunes:

    def test_l_annuaire_sert_tant_que_la_fiche_est_vide(self, sans_fiche):
        _diffuser(sans_fiche["crise"], sans_fiche["mairie"], "k1")
        assert _destinataires() == ["accueil@ain.gouv.fr", "sp-nantua@ain.gouv.fr"]
        mail.outbox.clear()
        r = _client(sans_fiche["maire"]).post("/api/activations-pcs/", {
            "genre": "prefecture", "service": "SIDPC", "email": "sidpc@ain.gouv.fr"}, format="json")
        assert r.status_code == 201 and r.data["modifiable"] is True
        fiche = Institution.objects.get(nom="Préfecture — Ain")
        assert fiche.departement_code == "01" and fiche.secteur_niveau_effectif == "departement"
        _diffuser(sans_fiche["crise"], sans_fiche["mairie"], "k2")
        # L'accueil n'est plus le contact par défaut ; la sous-préfecture vient toujours de l'annuaire.
        assert _destinataires() == ["sidpc@ain.gouv.fr", "sp-nantua@ain.gouv.fr"]

    def test_ce_qu_une_commune_ajoute_sert_aux_autres(self, sans_fiche):
        _client(sans_fiche["maire"]).post("/api/activations-pcs/", {"genre": "sdis", "email": "codis@sdis01.fr"},
                                          format="json")
        crise = Crisis.objects.create(name="Feu de Voisine", type="AUTRE", location=Point(5.3, 46.1, srid=4326))
        _diffuser(crise, sans_fiche["voisine"])
        assert "codis@sdis01.fr" in _destinataires()
        page = _client(sans_fiche["maire_voisin"]).get("/api/activations-pcs/").data
        sdis = next(f for f in page["fiches"] if f["genre"] == "sdis")
        assert sdis["contacts"][0]["ajoutee_par"] == "Mairie de Bourg" and sdis["contacts"][0]["modifiable"] is False

    def test_une_adresse_du_partenaire_ne_se_modifie_pas_depuis_une_mairie(self, terrain):
        r = _client(terrain["maire"]).patch(f"/api/activations-pcs/{terrain['codis'].id}/", {"actif": False}, format="json")
        assert r.status_code == 403
        assert _client(terrain["maire"]).delete(f"/api/activations-pcs/{terrain['codis'].id}/").status_code == 403

    def test_le_partenaire_reprend_une_adresse_ajoutee_par_une_commune(self, terrain):
        ajout = _client(terrain["maire"]).post("/api/activations-pcs/", {"genre": "sdis", "email": "cta@sdis42.fr"},
                                               format="json").data
        assert ajout["modifiable"] is True
        _client(terrain["chef_sdis"]).patch(f"/api/activations-pcs/{ajout['id']}/", {"libelle": "CTA"}, format="json")
        assert _client(terrain["maire"]).patch(f"/api/activations-pcs/{ajout['id']}/", {"actif": False},
                                               format="json").status_code == 403


@pytest.mark.django_db
class TestLienDuMessage:

    def _jeton(self, email):
        return next(e.jeton for e in EnvoiActivationPCS.objects.all() if e.email == email)

    def test_bien_recu_sans_compte(self, terrain):
        _diffuser(terrain["crise"], terrain["mairie"])
        jeton = self._jeton("codis@sdis42.fr")
        assert f"/suivi-pcs/{jeton}" in next(m.body for m in mail.outbox if m.to == ["codis@sdis42.fr"])
        public = APIClient()
        assert public.get(f"/api/suivi-pcs/{jeton}/").data["destinataire"] == "SDIS 42"
        assert public.post(f"/api/suivi-pcs/{jeton}/bien-recu/").data["accuse_le"]
        journal = [j.contenu for j in JournalCollectivite.objects.filter(crise=terrain["crise"])]
        assert any("accusé réception" in c for c in journal)

    def test_compte_avec_une_adresse_institutionnelle_rattache_directement(self, sans_fiche):
        _diffuser(sans_fiche["crise"], sans_fiche["mairie"])
        jeton = self._jeton("accueil@ain.gouv.fr")
        with patch_vues("send_institution_account_email") as activation:
            r = APIClient().post(f"/api/suivi-pcs/{jeton}/compte/", {"prenom": "Anne", "nom": "Préfet"}, format="json")
        assert r.status_code == 201 and r.data["rattache"] is True
        user = next(u for u in User.objects.all() if u.email == "accueil@ain.gouv.fr")
        assert user.institution.nom == "Préfecture — Ain" and user.is_active is False
        assert activation.called
        assert APIClient().post(f"/api/suivi-pcs/{jeton}/compte/", {"prenom": "A", "nom": "B"},
                                format="json").status_code == 409

    def test_compte_avec_une_adresse_quelconque_attend_un_administrateur(self, sans_fiche):
        _annuaire(sans_fiche["mairie"], "GENDARMERIE_POLICE", "brigade.bourg@gmail.com", "Brigade de Bourg")
        _diffuser(sans_fiche["crise"], sans_fiche["mairie"])
        jeton = self._jeton("brigade.bourg@gmail.com")
        with patch_vues("send_institution_account_email"), \
                patch("core.notifications_admin.notifier_administrateurs") as admins:
            r = APIClient().post(f"/api/suivi-pcs/{jeton}/compte/", {"prenom": "Paul", "nom": "Gendarme"}, format="json")
        assert r.status_code == 201 and r.data["rattache"] is False
        user = next(u for u in User.objects.all() if u.email == "brigade.bourg@gmail.com")
        assert user.institution_id is None and admins.called


@pytest.mark.django_db
class TestCOD:
    """Les adresses « COD » de la préfecture ne reçoivent que pendant une ouverture du COD."""

    @pytest.fixture
    def cod(self, terrain):
        ContactActivationPCS.objects.create(institution=terrain["prefecture"], service="COD", email="cod@loire.gouv.fr")
        return terrain

    def test_cod_ferme_ne_recoit_rien(self, cod):
        _diffuser(cod["crise"], cod["mairie"])
        assert "cod@loire.gouv.fr" not in _destinataires() and "sidpc@loire.gouv.fr" in _destinataires()

    def test_ouverture_envoie_la_situation_puis_les_activations(self, cod, django_capture_on_commit_callbacks):
        _posture(cod, "ACTIVE", django_capture_on_commit_callbacks)
        mail.outbox.clear()
        prefet = _agent(cod["prefecture"], "prefet")
        r = _client(prefet).post("/api/activations-pcs/cod/", {"ouvert": True}, format="json")
        assert r.status_code == 200 and r.data["ouvert"] is True and r.data["prevenues"] == 1
        recap = mail.outbox[0]
        assert recap.to == ["cod@loire.gouv.fr"] and "Mairie de Diffusion" in recap.body
        mail.outbox.clear()
        _diffuser(cod["crise"], cod["mairie"], "apres-ouverture")
        assert "cod@loire.gouv.fr" in _destinataires()
        assert _client(prefet).post("/api/activations-pcs/cod/", {"ouvert": False}, format="json").data["ouvert"] is False
        mail.outbox.clear()
        _diffuser(cod["crise"], cod["mairie"], "apres-fermeture")
        assert "cod@loire.gouv.fr" not in _destinataires()

    def test_une_commune_ne_bascule_pas_le_cod_d_une_prefecture_inscrite(self, cod):
        _agent(cod["prefecture"], "prefet2")
        r = _client(cod["maire"]).post("/api/activations-pcs/cod/", {"ouvert": True}, format="json")
        assert r.status_code == 403
        fiche = next(f for f in _client(cod["maire"]).get("/api/activations-pcs/").data["fiches"]
                     if f["genre"] == "prefecture")
        assert fiche["cod"]["ouvert"] is False and fiche["peut_basculer_cod"] is False

    def test_une_commune_bascule_le_cod_d_une_prefecture_sans_compte(self, cod):
        r = _client(cod["maire"]).post("/api/activations-pcs/cod/", {"ouvert": True}, format="json")
        assert r.status_code == 200 and r.data["ouvert"] is True

    def test_un_sdis_n_a_pas_de_cod(self, cod):
        assert _client(cod["chef_sdis"]).post("/api/activations-pcs/cod/", {"ouvert": True},
                                              format="json").status_code == 403

    def test_seules_des_adresses_cod_fermees_laissent_l_annuaire_servir(self, sans_fiche):
        _client(sans_fiche["maire"]).post("/api/activations-pcs/", {"genre": "prefecture", "service": "COD",
                                                                   "email": "cod@ain.gouv.fr"}, format="json")
        _diffuser(sans_fiche["crise"], sans_fiche["mairie"])
        assert "accueil@ain.gouv.fr" in _destinataires() and "cod@ain.gouv.fr" not in _destinataires()
