"""Relecture du 21/12/2026, deuxième lot : ce qu'un compte citoyen, une mairie voisine ou un rôle de
démonstration ne doit ni lire ni écrire."""
import io
import json
import zipfile

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import (
    AffectationRoleOperationnel, CanalMeshtastic, Commune, CompagnonMeshtastic, ConnecteurSMTP, ContactInstitution,
    Crisis, DemandeMobilisation, Dossier, DossierCommentaire, DossierHistorique, Habitation,
    ImplicationInstitution, Institution, InstitutionType, InterlocuteurAlertePCS, MessageTerrain, Mission,
    PointOperationnel, PointType, RegistrePresence, Request, RequestType, RoleOperationnel, Team, User,
)

ICI, AILLEURS = "29027", "33229"


def _type(code, public=True):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})
    InstitutionType.objects.filter(pk=t.pk).update(est_public=public)
    t.refresh_from_db()
    return t


def _client(personne, demo=False):
    c = APIClient()
    c.force_authenticate(personne)
    if demo:
        c.credentials(HTTP_X_ENVIRONMENT="DEMO")
    return c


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
    m["asso_inst"] = Institution.objects.create(nom="Association essai", type=_type("aasc", False), commune_code=AILLEURS,
                                                departement_code="33")
    m["maire"] = compte("maire", "AUT_LOCALE", m["mairie_inst"])
    m["voisin"] = compte("voisin", "AUT_LOCALE", m["voisine_inst"])
    m["benevole"] = compte("benevole", "SECOURS", m["asso_inst"])
    m["bureau"] = compte("bureau", "SECOURS", m["asso_inst"], bureau=True)
    m["citoyen"] = compte("citoyen", "UTIL_SIMPLE")
    m["demo"] = compte("demo", "UTIL_SIMPLE", demo_role="ADMIN")
    m["admin"] = compte("admin", "ADMIN")
    m["crise"] = Crisis.objects.create(name="Crue", type="INONDATION", location="POINT (-3.8 48.18)",
                                       zone_communes=[ICI])
    ImplicationInstitution.objects.create(crise=m["crise"], institution=m["mairie_inst"], utilisateur=m["maire"],
                                          type_implication="ACTEUR", statut="VALIDEE", actif=True)
    rt, _ = RequestType.objects.get_or_create(type="Essai cloisonnement")
    demande = Request.objects.create(title="Toit envolé", request_type=rt, crisis=m["crise"], commune_code=ICI,
                                     departement_code="29", location="POINT (-3.8 48.18)",
                                     first_name_request="A", last_name_request="B", email_request="ab@test.fr")
    m["demande"] = demande
    m["dossier"] = Dossier.objects.filter(demande=demande).first() or Dossier.objects.create(
        titre="Toit", crise=m["crise"], demande=demande)
    m["commentaire"] = DossierCommentaire.objects.create(dossier=m["dossier"], auteur=m["maire"], commentaire="secret")
    m["evenement"] = DossierHistorique.objects.create(dossier=m["dossier"], evenement="Commentaire ajouté", commentaire="secret")
    return m


# ── Export de réversibilité ────────────────────────────────────────────────────────────────

def test_aucun_champ_secret_n_est_exportable():
    from core.views_delegation import champ_exportable, modeles_de_la_collectivite
    interdits = {("User", "password"), ("ConnecteurSMTP", "mot_de_passe"), ("ConnecteurSMTP", "identifiant"),
                 ("ConfigurationEnvoiInstitution", "brevo_cle_api"), ("ConfigurationEnvoiInstitution", "sms_cle_api"),
                 ("CompagnonMeshtastic", "mqtt_password"), ("CompagnonMeshtastic", "x25519_private_key_hex"),
                 ("CanalMeshtastic", "psk_hex"), ("CanalMeshCore", "cle_partagee_hex"), ("CanalAlerte", "cle_hex"),
                 ("CarteCarburant", "code"), ("InvitationCollectivite", "jeton"), ("InvitationAssociation", "jeton"),
                 ("RattachementNoeudRadio", "mot_de_passe"), ("SourceObservateurMeshCore", "mqtt_password"),
                 ("Satellite", "secret_recuperation_hash"), ("JetonEnrolementSatellite", "jeton"),
                 ("Offer", "deletion_token"), ("Offer", "reponse_token")}
    vus = set()
    for modele, _ in modeles_de_la_collectivite():
        for champ in modele._meta.concrete_fields:
            if (modele.__name__, champ.name) in interdits:
                vus.add((modele.__name__, champ.name))
                assert not champ_exportable(champ), (modele.__name__, champ.name)
    assert vus == interdits, interdits - vus


@pytest.mark.django_db
def test_l_export_est_reserve_et_sans_secret(monde):
    ConnecteurSMTP.objects.create(institution=monde["asso_inst"], nom="C", hote="smtp.test", port=587,
                                  identifiant="ident-secret", mot_de_passe="mdp-secret", expediteur_email="a@test.fr")
    url = f"/api/institutions/{monde['asso_inst'].pk}/export-donnees/"
    assert _client(monde["benevole"]).get(url).status_code == 403
    r = _client(monde["bureau"]).get(url)
    assert r.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    tout = "".join(archive.read(n).decode() for n in archive.namelist())
    assert "ident-secret" not in tout and "mdp-secret" not in tout and "pbkdf2" not in tout
    assert json.loads(archive.read("ConnecteurSMTP.json"))[0]["hote"] == "smtp.test"
    assert _client(monde["maire"]).get(f"/api/institutions/{monde['mairie_inst'].pk}/export-donnees/").status_code == 200


# ── DEMO et PROD ───────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_un_exercice_en_demo_n_ouvre_rien_en_prod(monde, rf):
    from core.zone_scoping import communes_accordees
    exercice = Crisis.objects.create(name="Exercice", type="INONDATION", location="POINT (0 45)", zone_communes=[ICI],
                                     environment="DEMO")
    ImplicationInstitution.objects.create(crise=exercice, institution=monde["asso_inst"], utilisateur=monde["benevole"],
                                          type_implication="ACTEUR", statut="VALIDEE", actif=True, communes=[ICI],
                                          environment="DEMO")

    def zones(env):
        r = rf.get("/", HTTP_X_ENVIRONMENT=env)
        r.user = monde["benevole"]
        return communes_accordees(r)
    assert ("commune", ICI) not in zones("PROD")
    User.objects.filter(pk=monde["benevole"].pk).update(demo_role="SECOURS")
    monde["benevole"].refresh_from_db()
    assert ("commune", ICI) in zones("DEMO")


@pytest.mark.django_db
def test_environment_ne_se_modifie_pas_par_l_api(monde):
    exercice = Crisis.objects.create(name="Exercice", type="INONDATION", location="POINT (0 45)", environment="DEMO",
                                     author=monde["demo"], zone_communes=[ICI])
    _client(monde["demo"], demo=True).patch(f"/api/crises/{exercice.pk}/", {"environment": "PROD", "name": "X"}, format="json")
    exercice.refresh_from_db()
    assert exercice.environment == "DEMO"


@pytest.mark.django_db
def test_un_administrateur_de_demonstration_ne_touche_pas_au_reel(monde):
    c = _client(monde["demo"], demo=True)
    vraie = monde["mairie_inst"]
    assert c.patch(f"/api/institutions/{vraie.pk}/", {"nom": "Piratée"}, format="json").status_code in (403, 404)
    r = c.post("/api/contacts-institutions/", {"institution": str(vraie.pk), "utilisateur": str(monde["demo"].pk),
                                               "membre_bureau": True, "fonction": "x"}, format="json")
    assert r.status_code == 403, r.data
    smtp = ConnecteurSMTP.objects.create(institution=vraie, nom="C", hote="smtp.test", port=587, identifiant="i",
                                         mot_de_passe="m", expediteur_email="a@test.fr")
    assert c.get("/api/connecteurs-smtp/").data == []
    assert c.patch(f"/api/connecteurs-smtp/{smtp.pk}/", {"hote": "pirate"}, format="json").status_code == 404
    from core import role_crise
    from django.test import RequestFactory
    r = RequestFactory().get("/", HTTP_X_ENVIRONMENT="DEMO")
    r.user = monde["demo"]
    assert role_crise.role(r, monde["crise"]) == role_crise.AUCUN
    assert c.get(f"/api/cellule/actions/?crise={monde['crise'].pk}").status_code in (400, 403)


@pytest.mark.django_db
def test_changer_de_serveur_smtp_redemande_le_mot_de_passe(monde):
    smtp = ConnecteurSMTP.objects.create(institution=monde["asso_inst"], nom="C", hote="smtp.test", port=587,
                                         identifiant="i", mot_de_passe="m", expediteur_email="a@test.fr")
    c, url = _client(monde["bureau"]), f"/api/connecteurs-smtp/{smtp.pk}/"
    assert c.patch(url, {"hote": "pirate.test"}, format="json").status_code == 400
    assert c.patch(url, {"nom": "Renommé"}, format="json").status_code == 200
    assert c.patch(url, {"hote": "autre.test", "mot_de_passe": "m"}, format="json").status_code == 200


# ── Contenu des dossiers ───────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_commentaires_et_chronologie_d_un_dossier(monde):
    d, ch = monde["dossier"].pk, "/api/dossier-historique/"
    for qui, voit in (("citoyen", False), ("voisin", False), ("benevole", False), ("maire", True), ("admin", True)):
        c = _client(monde[qui])
        for suffixe in ("", f"?dossier={d}"):
            assert bool(c.get(ch + suffixe).data) is voit, (qui, "historique", suffixe)
            assert bool(c.get("/api/dossier-commentaires/" + suffixe).data) is voit, (qui, "commentaires", suffixe)
    c = _client(monde["maire"])
    assert c.post(ch, {"dossier": str(d), "evenement": "faux"}, format="json").status_code == 405
    assert c.delete(f"{ch}{monde['evenement'].pk}/").status_code == 405
    assert _client(monde["voisin"]).post("/api/dossier-commentaires/", {"dossier": str(d), "commentaire": "x"},
                                         format="json").status_code == 403
    assert c.post("/api/dossier-commentaires/", {"dossier": str(d), "commentaire": "x"}, format="json").status_code == 201


@pytest.mark.django_db
def test_la_photo_d_un_dossier_ne_sort_pas_de_sa_zone(monde):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from core.models import Document
    doc = Document.objects.create(dossier=monde["dossier"], auteur=monde["maire"],
                                  fichier=SimpleUploadedFile("maison.jpg", b"\xff\xd8\xff"))
    for qui, attendu in (("citoyen", 403), ("voisin", 403), ("maire", 200)):
        c = _client(monde[qui])
        assert c.get(f"/api/documents/{doc.pk}/preview/").status_code == attendu, qui
        assert bool(c.get("/api/documents/").data) is (attendu == 200), qui
        if attendu == 403:
            assert c.delete(f"/api/documents/{doc.pk}/").status_code == 404
    assert _client(monde["maire"]).get("/api/documents/pas-un-uuid/preview/").status_code == 404


# ── Lectures et écritures ouvertes à tout compte ───────────────────────────────────────────

@pytest.mark.django_db
def test_un_citoyen_ne_lit_ni_astreintes_ni_registre(monde):
    InterlocuteurAlertePCS.objects.create(organisme="SIDPC", departement_code="29")
    type_point, _ = PointType.objects.get_or_create(code="CENTRE_ACCUEIL", defaults={"libelle": "Centre"})
    point = PointOperationnel.objects.create(nom="Gymnase", type=type_point, crise=monde["crise"],
                                             location="POINT (-3.8 48.18)")
    RegistrePresence.objects.create(point=point, nom="Personne accueillie", nombre=1, type_personne="EVACUE")
    c = _client(monde["citoyen"])
    assert c.get("/api/interlocuteurs-alerte-pcs/").status_code == 403
    assert c.get("/api/registre-presences/").data == []
    assert _client(monde["voisin"]).get("/api/registre-presences/").data == []
    assert len(_client(monde["maire"]).get("/api/registre-presences/").data) == 1
    for url in ("/api/salons-matrix/", "/api/noeuds-meshcore/", "/api/noeuds-meshtastic/"):
        assert c.get(url).status_code == 403, url


@pytest.mark.django_db
@pytest.mark.parametrize("qui", ["citoyen", "maire"])
@pytest.mark.parametrize("url", ["types-demande", "types-offre", "types-information", "institution-types", "point-types",
                                 "roles-operationnels", "competences", "besoins", "materiels-catalogue"])
def test_les_referentiels_se_modifient_par_l_administrateur_seul(monde, qui, url):
    from core.urls import router
    modele = next(v.queryset.model for p, v, _ in router.registry if p == url)
    objet = modele.objects.first()
    if objet is None:
        pytest.skip("référentiel vide")
    c = _client(monde[qui])
    assert c.patch(f"/api/{url}/{objet.pk}/", {"actif": False}, format="json").status_code == 403
    assert c.delete(f"/api/{url}/{objet.pk}/").status_code == 403
    assert modele.objects.filter(pk=objet.pk).exists()


@pytest.mark.django_db
def test_un_agent_ne_change_pas_le_territoire_de_sa_mairie(monde):
    c, url = _client(monde["maire"]), f"/api/institutions/{monde['mairie_inst'].pk}/"
    assert c.patch(url, {"type": str(_type("PREFECTURE").pk)}, format="json").status_code == 400
    assert c.patch(url, {"commune_code": AILLEURS}, format="json").status_code == 400
    assert c.patch(url, {"commune_code": ICI, "nom_affichage": "Ma mairie"}, format="json").status_code == 200


# ── Radio ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_les_gestes_de_pont_sont_au_pont(monde, create_user):
    radio = CompagnonMeshtastic.objects.create(nom="Passerelle", node_num=0x1234, institution=monde["mairie_inst"])
    pont = create_user(username="pont@test.fr", email="pont@test.fr", type="UTIL_SIMPLE")
    User.objects.filter(pk=pont.pk).update(compte_service_pont=True)
    pont.refresh_from_db()
    for qui, attendu in ((monde["citoyen"], 403), (monde["maire"], 403), (pont, 200)):
        c = _client(qui)
        assert c.post("/api/taches-admin-meshtastic/prendre/", {"compagnon": str(radio.pk)}, format="json").status_code == attendu
        assert c.post(f"/api/compagnons-meshtastic/{radio.pk}/rapporter-etat/", {"etat": "CONNECTE"},
                      format="json").status_code == attendu
    assert _client(monde["citoyen"]).post("/api/taches-admin-meshcore/prendre/", {"compagnon": "x"}, format="json").status_code == 403
    assert _client(monde["citoyen"]).post("/api/matrix/positions/", {}, format="json").status_code == 403


@pytest.mark.django_db
def test_un_etranger_ne_fabrique_pas_de_message_radio(monde):
    from core.models import MessageConversation
    CanalMeshtastic.objects.create(nom="AC-ALPHA", crise=monde["crise"], institution=monde["mairie_inst"], psk_hex="00" * 16)
    corps = {"messages": [{"identifiant": "1", "protocole": "MESHTASTIC", "canal": "AC-ALPHA", "texte": "repliez-vous",
                           "auteur": "PC"}]}
    url = "/api/radio/entendus/"
    r = _client(monde["citoyen"]).post(url, corps, format="json")
    assert r.status_code == 200, (r.status_code, r.data)
    assert not MessageConversation.objects.exists()
    _client(monde["maire"]).post(url, corps, format="json")
    assert MessageConversation.objects.exists()


# ── Crise d'une autre structure ────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_le_terrain_et_la_cellule_d_une_crise_sont_a_ses_membres(monde):
    message = MessageTerrain.objects.create(crise=monde["crise"], auteur=monde["citoyen"], type="DANGER", texte="aide",
                                          emis_le=timezone.now())
    cid = monde["crise"].pk
    for qui in ("voisin", "benevole"):
        c = _client(monde[qui])
        assert c.get(f"/api/messages-terrain/crise/?crise={cid}").status_code == 403, qui
        assert c.post(f"/api/messages-terrain/{message.pk}/prendre-en-compte/").status_code == 403, qui
        assert c.get(f"/api/crises/{cid}/cellule/").status_code == 403, qui
        assert c.get(f"/api/crises/{cid}/cellule/urgences/").status_code == 403, qui
    assert not PointOperationnel.objects.filter(crise=cid).exists()
    c = _client(monde["maire"])
    assert c.get(f"/api/messages-terrain/crise/?crise={cid}").status_code == 200
    assert c.get(f"/api/crises/{cid}/cellule/").status_code == 200
    assert c.post(f"/api/messages-terrain/{message.pk}/prendre-en-compte/").status_code == 200


@pytest.mark.django_db
def test_une_association_non_acceptee_ne_rattache_pas_son_equipe(monde):
    equipe = Team.objects.create(name="Alpha", institution=monde["asso_inst"], leader=monde["bureau"])
    c, crise = _client(monde["bureau"]), str(monde["crise"].pk)
    r = c.patch(f"/api/teams/{equipe.pk}/", {"assigned_crisis_ids": [crise]}, format="json")
    assert r.status_code == 403, r.data
    assert not equipe.assigned_crises.exists()
    c.post("/api/missions/", {"titre": "M", "crise": crise, "equipe_ids": [str(equipe.pk)], "equipes": [str(equipe.pk)]},
           format="json")
    assert not equipe.assigned_crises.exists()


@pytest.mark.django_db
def test_la_mission_et_la_demande_d_une_autre_structure(monde):
    mission = Mission.objects.create(titre="Pompage", crise=monde["crise"], institution=monde["mairie_inst"])
    v = _client(monde["voisin"])
    assert v.patch(f"/api/missions/{mission.pk}/", {"titre": "x"}, format="json").status_code == 403
    assert v.delete(f"/api/missions/{mission.pk}/").status_code == 403
    assert v.patch(f"/api/demandes/{monde['demande'].pk}/", {"title": "x"}, format="json").status_code == 403
    m = _client(monde["maire"])
    assert m.patch(f"/api/missions/{mission.pk}/", {"titre": "Pompage 2"}, format="json").status_code == 200
    assert m.patch(f"/api/demandes/{monde['demande'].pk}/", {"title": "Toit 2"}, format="json").status_code == 200


@pytest.mark.django_db
def test_le_membre_en_renfort_change_le_statut_de_la_mission_et_rien_d_autre(monde):
    """« Je commence » / « Terminé » depuis le terrain, pour un compte d'une autre structure
    venu en renfort dans une équipe de la mission."""
    mission = Mission.objects.create(titre="Pompage", crise=monde["crise"], institution=monde["mairie_inst"])
    equipe = Team.objects.create(name="Renfort pompage", institution=monde["mairie_inst"], environment="PROD")
    equipe.members.add(monde["benevole"])
    mission.equipes.add(equipe)
    c = _client(monde["benevole"])
    assert c.patch(f"/api/missions/{mission.pk}/", {"statut": "EN_COURS"}, format="json").status_code == 200
    assert c.patch(f"/api/missions/{mission.pk}/", {"titre": "x"}, format="json").status_code == 403
    assert c.patch(f"/api/missions/{mission.pk}/", {"statut": "TERMINEE", "titre": "x"}, format="json").status_code == 403
    assert _client(monde["voisin"]).patch(f"/api/missions/{mission.pk}/", {"statut": "TERMINEE"}, format="json").status_code == 403


@pytest.mark.django_db
def test_une_attestation_ne_se_reecrit_pas(monde):
    d = DemandeMobilisation.objects.create(crise=monde["crise"], institution_emettrice=monde["mairie_inst"],
                                           emetteur=monde["maire"], cible_institution=monde["voisine_inst"],
                                           type_demande="MISE_A_DISPOSITION", jeton_verification="j" * 20)
    c, url = _client(monde["voisin"]), f"/api/demandes-mobilisation/{d.pk}/"
    assert c.get(url).status_code == 200
    assert c.patch(url, {"institution_emettrice": str(monde["voisine_inst"].pk)}, format="json").status_code == 405
    assert c.delete(url).status_code == 405


@pytest.mark.django_db
def test_le_role_d_une_autre_institution(monde):
    role, _ = RoleOperationnel.objects.get_or_create(code="RESPONSABLE", defaults={"libelle": "Responsable"})
    sien = AffectationRoleOperationnel.objects.create(utilisateur=monde["maire"], institution=monde["mairie_inst"], role=role)
    mien = AffectationRoleOperationnel.objects.create(utilisateur=monde["voisin"], institution=monde["voisine_inst"], role=role)
    c = _client(monde["voisin"])
    assert c.delete(f"/api/affectations-roles/{sien.pk}/").status_code == 403
    assert c.patch(f"/api/affectations-roles/{mien.pk}/", {"institution": str(monde["mairie_inst"].pk)},
                   format="json").status_code == 403
    assert c.delete(f"/api/affectations-roles/{mien.pk}/").status_code == 204


@pytest.mark.django_db
def test_la_fiche_d_un_intervenant(monde):
    equipe = Team.objects.create(name="Bravo", institution=monde["mairie_inst"])
    equipe.members.add(monde["citoyen"])
    url = f"/api/fiche-intervenant/?user={monde['citoyen'].pk}&equipe={equipe.pk}"
    assert _client(monde["voisin"]).get(url).status_code == 403
    r = _client(monde["maire"]).get(url)   # répondait 500 dès qu'une équipe était précisée
    assert r.status_code == 200, r.data
    assert r.data["historique_activite"] == [] and r.data["historique_compte"] == []
    assert _client(monde["admin"]).get(url).status_code == 200


@pytest.mark.django_db
def test_le_public_ne_voit_pas_quel_logement_est_vide(monde):
    h = Habitation.objects.create(adresse="1 rue Haute", commune_code=ICI, location="POINT (-3.8 48.18)",
                                  personne_sur_place=False, a_reloger=True, dangers=["GAZ"])
    for client in (APIClient(), _client(monde["citoyen"])):
        d = client.get(f"/api/habitations/{h.pk}/").data
        assert d["adresse"] == "1 rue Haute"
        assert d["personne_sur_place"] is None and d["a_reloger"] is None and d["dangers"] == []
    assert _client(monde["maire"]).get(f"/api/habitations/{h.pk}/").data["a_reloger"] is True


# ── Liens magiques ─────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_un_lien_ne_sert_qu_a_son_usage_et_une_fois(monde, rf):
    from core.views import MAGIC_LINK_SIGNER, build_magic_link
    u = monde["citoyen"]

    def lien(action):
        return build_magic_link(rf.get("/"), u, action).split("?")[0].rstrip("/").split("/")[-2:]
    c = APIClient()
    nouveau = {"new_password": "Un-Autre-Secret-42"}
    uid, jeton = lien("magic-login")
    assert c.post(f"/api/reset-password/{uid}/{jeton}/", nouveau, format="json").status_code == 400
    assert c.post(f"/api/reset-password/{uid}/{MAGIC_LINK_SIGNER.sign(uid)}/", nouveau, format="json").status_code == 400
    # Un lien d'avant le 22/12, encore dans une boîte : il ouvre toujours une session.
    assert c.get(f"/api/magic-login/{uid}/{jeton}/").status_code == 200
    # 23/12/2026 : un lien de connexion ne sert qu'une fois ; toute connexion éteint ceux déjà envoyés.
    assert c.get(f"/api/magic-login/{uid}/{jeton}/").status_code == 400
    assert c.get(f"/api/magic-login/{uid}/{MAGIC_LINK_SIGNER.sign(uid)}/").status_code == 200
    uid, jeton = lien("reset-password")
    assert c.get(f"/api/magic-login/{uid}/{jeton}/").status_code == 400
    assert c.post(f"/api/reset-password/{uid}/{jeton}/", nouveau, format="json").status_code == 204
    assert c.post(f"/api/reset-password/{uid}/{jeton}/", nouveau, format="json").status_code == 400


@pytest.mark.django_db
def test_un_lien_ne_reactive_pas_un_compte_desactive(monde, rf):
    from core.views import build_magic_link
    u = monde["citoyen"]
    uid, jeton = build_magic_link(rf.get("/"), u, "magic-login").rstrip("/").split("/")[-2:]
    User.objects.filter(pk=u.pk).update(is_active=False)
    assert APIClient().get(f"/api/magic-login/{uid}/{jeton}/").status_code == 400
    u.refresh_from_db()
    assert u.is_active is False


# ── Ce que le durcissement ne doit pas casser (contre-relecture du 22/12/2026) ─────────────

@pytest.mark.django_db
def test_un_relais_marque_envoye_un_message_de_canal_sans_radio_attitree(monde, monkeypatch):
    from core import relais_navigateur
    from core.models import MessageCanalMeshtastic
    radio = CompagnonMeshtastic.objects.create(nom="USB", node_num=0x55, institution=monde["mairie_inst"])
    autre = CompagnonMeshtastic.objects.create(nom="Autre", node_num=0x56, institution=monde["voisine_inst"])
    canal = CanalMeshtastic.objects.create(nom="AC-BRAVO", crise=monde["crise"], institution=monde["mairie_inst"], psk_hex="00" * 16)
    monkeypatch.setattr(relais_navigateur, "session_active", lambda u, c: object() if c.pk == radio.pk else None)
    c = _client(monde["maire"])
    libre = MessageCanalMeshtastic.objects.create(canal=canal, direction="SORTANT", contenu="a", statut="EN_ATTENTE")
    vise = MessageCanalMeshtastic.objects.create(canal=canal, direction="SORTANT", contenu="b", statut="EN_ATTENTE",
                                                 compagnon=autre)
    url = "/api/messages-canal-meshtastic/{}/?compagnon=" + str(radio.pk)
    # Refusé, le relais le réémettait toutes les trois secondes.
    assert c.patch(url.format(libre.pk), {"statut": "ENVOYE"}, format="json").status_code == 200
    # Mais un relais ne réécrit pas le message, ni ne revient sur un envoi déjà fait.
    libre2 = MessageCanalMeshtastic.objects.create(canal=canal, direction="SORTANT", contenu="alerte", statut="EN_ATTENTE")
    assert c.patch(url.format(libre2.pk), {"statut": "ENVOYE", "contenu": "faux"}, format="json").status_code == 403
    libre2.refresh_from_db()
    assert libre2.contenu == "alerte" and libre2.statut == "EN_ATTENTE"
    # Celui d'une autre radio ne se marque pas en nommant la sienne.
    assert c.patch(url.format(vise.pk), {"statut": "ENVOYE"}, format="json").status_code == 403


@pytest.mark.django_db
def test_la_collectivite_lit_le_terrain_de_ses_equipes_hors_crise(monde):
    equipe = Team.objects.create(name="Charlie", institution=monde["mairie_inst"])
    mission = Mission.objects.create(titre="Ronde")
    mission.equipes.add(equipe)
    url = f"/api/messages-terrain/?mission={mission.pk}"
    assert _client(monde["maire"]).get(url).status_code == 200
    assert _client(monde["voisin"]).get(url).status_code == 403


@pytest.mark.django_db
def test_une_mission_se_modifie_avec_une_equipe_engagee_de_longue_date(monde):
    equipe = Team.objects.create(name="Delta", institution=monde["asso_inst"])
    equipe.assigned_crises.add(monde["crise"])   # avant la règle du 15/12
    mission = Mission.objects.create(titre="Pompage", crise=monde["crise"], institution=monde["mairie_inst"])
    mission.equipes.add(equipe)
    r = _client(monde["maire"]).patch(f"/api/missions/{mission.pk}/", {"titre": "Pompage nord"}, format="json")
    assert r.status_code == 200, r.data


@pytest.mark.django_db
def test_un_point_refuse_n_est_pas_cree_a_moitie(monde):
    equipe = Team.objects.create(name="Echo", institution=monde["asso_inst"])
    type_point, _ = PointType.objects.get_or_create(code="CENTRE_ACCUEIL", defaults={"libelle": "Centre"})
    r = _client(monde["maire"]).post("/api/points-operationnels/", {
        "nom": "Gymnase", "type": str(type_point.pk), "crise": str(monde["crise"].pk), "equipe": str(equipe.pk),
        "latitude": 48.18, "longitude": -3.8}, format="json")
    assert r.status_code == 403, r.data
    assert not PointOperationnel.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("champs", [{"zone_departements": ["29"]}, {}])
def test_une_crise_sans_commune_nommee_est_pilotee_par_son_territoire(monde, create_user, rf, champs):
    from core import role_crise
    from core.models import PointCommune
    PointCommune.objects.create(lat=48.18, lon=-3.8, commune_id=ICI)   # comme un point déjà géocodé
    prefecture = Institution.objects.create(nom="Préfecture 29", type=_type("PREFECTURE"), departement_code="29", commune_code=ICI)
    Institution.objects.filter(pk=prefecture.pk).update(secteur_niveau_effectif="departement")
    prefet = create_user(username="prefet@test.fr", email="prefet@test.fr", type="AUT_LOCALE")
    ContactInstitution.objects.create(institution=prefecture, utilisateur=prefet, actif=True)
    crise = Crisis.objects.create(name="Tempête", type="TEMPETE", location="POINT (-3.8 48.18)", **champs)

    def role(u):
        r = rf.get("/")
        r.user = u
        return role_crise.role(r, crise)
    assert role(prefet) == role_crise.GESTIONNAIRE
    # Par département : la mairie y intervient, sans pouvoir clôturer la crise de la préfecture.
    assert role(monde["maire"]) == (role_crise.ACTEUR if champs else role_crise.GESTIONNAIRE)
    assert role(monde["voisin"]) == role_crise.AUCUN
    assert role(monde["benevole"]) == role_crise.AUCUN


@pytest.mark.django_db
def test_un_membre_ne_sort_pas_de_l_export_seul_ni_n_elargit_son_secteur(monde):
    Institution.objects.filter(pk=monde["mairie_inst"].pk).update(acces_fourni_par=monde["asso_inst"])
    _client(monde["maire"]).patch(f"/api/institutions/{monde['mairie_inst'].pk}/", {
        "acces_fourni_par": None, "secteur_niveau_effectif": "national", "departement_code": "33"}, format="json")
    m = Institution.objects.get(pk=monde["mairie_inst"].pk)
    assert m.acces_fourni_par_id == monde["asso_inst"].pk
    assert m.secteur_niveau_effectif != "national" and m.departement_code == "29"


@pytest.mark.django_db
def test_transformer_ne_supprime_pas_la_demande_d_une_autre_commune(monde):
    Dossier.objects.filter(demande=monde["demande"]).delete()
    r = _client(monde["voisin"]).post(f"/api/demandes/{monde['demande'].pk}/transformer/", {"cible": "INFORMATION"}, format="json")
    assert r.status_code == 403
    assert Request.objects.filter(pk=monde["demande"].pk).exists()


@pytest.mark.django_db
def test_un_compte_refuse_ne_se_rouvre_pas_par_son_lien(monde, create_user, rf):
    from core.views import MAGIC_LINK_SIGNER, build_magic_link
    u = create_user(username="refuse@test.fr", email="refuse@test.fr", type="AUT_LOCALE")
    User.objects.filter(pk=u.pk).update(enabled=False, is_active=False)
    u.refresh_from_db()
    uid, jeton = build_magic_link(rf.get("/"), u, "activate-account").split("?")[0].rstrip("/").split("/")[-2:]
    r = _client(monde["admin"]).post(f"/api/users/{u.pk}/reject_account/", {"reason": "Inconnu"}, format="json")
    assert r.status_code == 200, r.data
    for j in (jeton, MAGIC_LINK_SIGNER.sign(uid)):
        assert APIClient().get(f"/api/activate-account/{uid}/{j}/").status_code == 400
    u.refresh_from_db()
    assert not u.is_active and not u.has_usable_password()
    # Refusé par erreur, puis approuvé : la personne retrouve son mot de passe.
    r = _client(monde["admin"]).post(f"/api/users/{u.pk}/approve_account/", {}, format="json")
    assert r.status_code == 200, r.data
    u.refresh_from_db()
    assert u.is_active and u.check_password("TestPass123!")


@pytest.mark.django_db
def test_un_compte_jamais_active_puis_desactive_reste_ferme(monde, create_user, rf):
    from core.views import build_magic_link
    u = create_user(username="attente@test.fr", email="attente@test.fr", type="AUT_LOCALE")
    User.objects.filter(pk=u.pk).update(enabled=False, is_active=False)
    u.refresh_from_db()
    uid, jeton = build_magic_link(rf.get("/"), u, "activate-account").split("?")[0].rstrip("/").split("/")[-2:]
    admin = _client(monde["admin"])
    assert admin.delete(f"/api/users/{u.pk}/").status_code == 204
    assert APIClient().get(f"/api/activate-account/{uid}/{jeton}/").status_code == 400
    assert admin.post(f"/api/users/{u.pk}/reactiver/").status_code == 200
    u.refresh_from_db()
    assert u.check_password("TestPass123!")


@pytest.mark.django_db
def test_l_annuaire_d_astreinte_reste_au_departement(monde):
    fiche = InterlocuteurAlertePCS.objects.create(organisme="SIDPC", departement_code="29")
    fiche.institutions.add(monde["mairie_inst"])
    url = f"/api/interlocuteurs-alerte-pcs/{fiche.pk}/"
    assert _client(monde["voisin"]).get("/api/interlocuteurs-alerte-pcs/").data == []
    assert _client(monde["voisin"]).delete(url).status_code == 404
    assert _client(monde["maire"]).patch(url, {"organisme": "SIDPC 29"}, format="json").status_code == 200
    # Partagée : la supprimer ne la retire qu'à soi.
    fiche.institutions.add(monde["voisine_inst"])
    assert _client(monde["maire"]).delete(url).status_code == 204
    assert list(fiche.institutions.all()) == [monde["voisine_inst"]]


@pytest.mark.django_db
def test_perimetre_d_un_satellite(monde):
    from core.models import Satellite
    from core.sync_pieces import dans_le_perimetre, situation
    sat = Satellite(nom="S", institution=monde["mairie_inst"])
    ailleurs = Crisis.objects.create(name="Feu", type="INCENDIE", location="POINT (0 45)", zone_communes=[AILLEURS])
    assert dans_le_perimetre(sat, crise=monde["crise"].pk)
    assert not dans_le_perimetre(sat, crise=ailleurs.pk)
    assert dans_le_perimetre(sat, commune=ICI) and not dans_le_perimetre(sat, commune=AILLEURS)
    assert dans_le_perimetre(sat, institution=monde["mairie_inst"].pk)
    assert not dans_le_perimetre(sat, institution=monde["voisine_inst"].pk)
    assert dans_le_perimetre(sat)
    d = situation(monde["dossier"])
    assert d["crise"] == monde["crise"].pk and d["commune"] == ICI and d["environment"] == "PROD"


@pytest.mark.django_db
def test_satellite_mission_de_son_equipe_convention_et_sdis_en_exercice(monde):
    from core.models import Satellite
    from core.sync_pieces import dans_le_perimetre, situation
    mission = Mission.objects.create(titre="M", institution=monde["voisine_inst"])
    mission.equipes.add(Team.objects.create(name="Fox", institution=monde["mairie_inst"]))
    lieu = {c: v for c, v in situation(mission).items() if c != "environment"}
    assert dans_le_perimetre(Satellite(nom="S", institution=monde["mairie_inst"]), **lieu)
    assert not dans_le_perimetre(Satellite(nom="S", institution=monde["asso_inst"]), **lieu)
    sdis = Institution.objects.create(nom="SDIS", type=_type("SDIS"), departement_code="29", commune_code=ICI)
    loin = Crisis.objects.create(name="Exercice", type="INCENDIE", location="POINT (0 45)", zone_communes=[AILLEURS],
                                 environment="DEMO")
    assert dans_le_perimetre(Satellite(nom="S", institution=sdis), crise=loin.pk)
    assert not dans_le_perimetre(Satellite(nom="S", institution=monde["mairie_inst"]), crise=loin.pk)


@pytest.mark.django_db
def test_une_intercommunalite_ne_recoit_pas_les_crises_du_pays(monde):
    from core.views import _crisis_zone_resolver
    ici = Crisis.objects.filter(_crisis_zone_resolver("epci", "E29"))
    assert list(ici) == [monde["crise"]]
    assert not Crisis.objects.filter(_crisis_zone_resolver("region", "R33"[:3])).exists()
