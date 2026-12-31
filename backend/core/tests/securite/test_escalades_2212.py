"""Statuts et rattachements qui ne se prennent pas tout seuls (22/12/2026)."""
from unittest.mock import patch

import pytest
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient

from core.models import (
    Commune, ContactInstitution, DelegationGestion, Institution, InstitutionDomaine,
    InstitutionType, RoleOperationnel, User,
)

PROD = {"HTTP_X_ENVIRONMENT": "PROD"}


def _type(code):
    t, _ = InstitutionType.objects.get_or_create(code=code, defaults={"libelle": code})
    return t


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _compte(email, type_compte, institution=None, bureau=False, **extra):
    u = User.objects.create_user(username=email, email=email, password="x", type=type_compte,
                                 institution=institution, **extra)
    if institution is not None:
        ContactInstitution.objects.create(institution=institution, utilisateur=u, actif=True,
                                          membre_bureau=bureau)
    return u


def _activer(client, user):
    from core.liens_comptes import _signataire_lien
    uidb64 = urlsafe_base64_encode(force_bytes(str(user.pk)))
    r = client.get(reverse("activate_account", args=[uidb64, _signataire_lien(user, "activate-account").sign(uidb64)]))
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['token']}")
    return r


@pytest.fixture
def monde(db):
    Commune.objects.get_or_create(code="42186", defaults={"nom": "Rive-de-Gier", "departement_code": "42"})
    Commune.objects.get_or_create(code="42218", defaults={"nom": "Saint-Etienne", "departement_code": "42"})
    RoleOperationnel.objects.get_or_create(code="RESPONSABLE", defaults={"libelle": "Responsable"})
    mairie_a = Institution.objects.create(nom="Mairie - Rive-de-Gier", type=_type("mairie"), commune_code="42186")
    mairie_b = Institution.objects.create(nom="Mairie - Saint-Etienne", type=_type("mairie"), commune_code="42218")
    agent_a = _compte("agent@a.test", "AUT_LOCALE", mairie_a, postal_code="42800")
    maire_b = _compte("maire@b.test", "AUT_LOCALE", mairie_b, postal_code="42000")
    admin = _compte("admin@plateforme.test", "ADMIN", postal_code="42800")
    citoyen = _compte("citoyen@exemple.test", "UTIL_SIMPLE")
    return dict(mairie_a=mairie_a, mairie_b=mairie_b, agent_a=agent_a, maire_b=maire_b, admin=admin,
                citoyen=citoyen)


# -- le statut d'association agréée ------------------------------------------------------------

@pytest.mark.django_db
def test_un_agent_de_mairie_ne_se_cree_pas_une_association_agreee(monde):
    r = _client(monde["agent_a"]).post(reverse("institution-list"), {
        "nom": "Secours maison", "type": str(_type("aasc").id), "commune_code": "42186",
    }, format="json", **PROD)
    assert r.status_code in (400, 403), r.data
    assert not Institution.objects.filter(nom="Secours maison").exists()


@pytest.mark.django_db
def test_une_fausse_association_agreee_ne_prend_pas_une_mairie(monde):
    """Même si une institution de type AASC existait sous une mairie, elle n'engage rien."""
    fausse = Institution.objects.create(nom="Secours maison", type=_type("aasc"),
                                        institution_parente=monde["mairie_a"])
    ContactInstitution.objects.create(institution=fausse, utilisateur=monde["agent_a"], actif=True,
                                      membre_bureau=True)
    r = _client(monde["agent_a"]).post(reverse("delegationgestion-list"), {
        "aasc": str(fausse.id), "collectivite": str(monde["mairie_b"].id),
        "convention_signee_le": "2026-11-15",
    }, format="json", **PROD)
    assert r.status_code in (400, 403), r.data
    assert not DelegationGestion.objects.exists()


# -- la portée nationale -----------------------------------------------------------------------

@pytest.mark.django_db
def test_une_institution_fille_ne_recoit_pas_de_portee_nationale(monde):
    r = _client(monde["agent_a"]).post(reverse("institution-list"), {
        "nom": "CCAS de Rive-de-Gier", "type": str(_type("ccas").id), "commune_code": "42186",
        "secteur_override": "national",
    }, format="json", **PROD)
    if r.status_code == 201:
        assert Institution.objects.get(nom="CCAS de Rive-de-Gier").secteur_override in ("", None)


@pytest.mark.django_db
def test_un_inscrit_a_acces_limite_ne_se_cree_pas_une_prefecture_nationale(db, user_data):
    RoleOperationnel.objects.get_or_create(code="RESPONSABLE", defaults={"libelle": "Responsable"})
    _type("association")
    client = APIClient()
    payload = {**user_data, "email": "quelquun@gmail.com", "username": "quelquun@gmail.com",
               "type": "AUT_LOCALE", "institution_name": "Mon asso", "institution_type": "association"}
    with patch("core.auth_validation.InstitutionEmailValidator._search_annuaire", return_value=None):
        r = client.post(reverse("user-register"), payload, format="json")
    if r.status_code != 201:
        return  # l'inscription elle-même est refusée : rien à prendre
    user = User.objects.get(id=r.data["user"]["id"])
    _activer(client, user)
    r2 = client.post(reverse("user-creer-mon-institution"), {
        "nom": "Préfecture bidon", "type": str(_type("prefecture").id), "role_code": "RESPONSABLE",
        "secteur_override": "national", "commune_code": "42218", "convention_acceptee": True,
    }, format="json")
    creee = Institution.objects.filter(nom="Préfecture bidon").first()
    assert creee is None or (
        (creee.type.code or "").lower() != "prefecture" and creee.secteur_override in ("", None)
    ), (r2.status_code, r2.data)


@pytest.mark.django_db
def test_la_petite_mairie_a_l_adresse_publiee_a_l_annuaire_cree_son_institution(db):
    """Adresse chez Wanadoo : c'est l'adresse entière publiée à l'annuaire qui vaut, pas le domaine."""
    from core.views import _refus_de_creer_son_institution

    fiche = {"fields": {"nom": "Mairie - Saint-Petit", "adresse_courriel": "mairie.saint-petit@wanadoo.fr",
                        "pivot": '[{"type_service_local": "mairie", "code_insee_commune": ["42999"]}]'}}
    mairie = _type("mairie")
    officielle = _compte("mairie.saint-petit@wanadoo.fr", "AUT_LOCALE")
    voisin = _compte("un.voisin@wanadoo.fr", "AUT_LOCALE")
    for u in (officielle, voisin):
        u.pending_institution_type = "mairie"
    with patch("core.auth_validation.InstitutionEmailValidator._search_annuaire", return_value=[fiche]):
        assert _refus_de_creer_son_institution(officielle, mairie, "42999", "Mairie de Saint-Petit") is None
        assert _refus_de_creer_son_institution(voisin, mairie, "42999", "Mairie de Saint-Petit")
    with patch("core.auth_validation.InstitutionEmailValidator._search_annuaire", return_value=None):
        assert _refus_de_creer_son_institution(officielle, mairie, "42999", "Mairie de Saint-Petit")


@pytest.mark.django_db
def test_une_mairie_de_formation_n_existe_pas_en_production(db, rf):
    """Mairie d'essai posée sur le code d'une vraie commune : elle ne compte qu'en formation."""
    from rest_framework.request import Request

    from core import role_crise
    from core.partage_manifestation import mairie_de
    from core.views import _refus_de_creer_son_institution

    essai = Institution.objects.create(nom="Essai - Démoville", type=_type("MAIRIE"), commune_code="33039",
                                       environment="DEMO")
    agent = _compte("agent@essai.invalid", "UTIL_SIMPLE", essai, demo_role="AUT_LOCALE")

    def demande(zone):
        r = Request(rf.get("/", HTTP_X_ENVIRONMENT=zone))
        r.user = agent
        return r

    assert role_crise.institutions_de(demande("PROD")) == []
    assert role_crise.institutions_de(demande("DEMO")) == [essai.id]
    assert mairie_de("33039") is None
    vraie = _compte("dgs@mairie-begles.fr", "AUT_LOCALE")
    vraie.pending_institution_type = "mairie"
    assert _refus_de_creer_son_institution(vraie, _type("mairie"), "33039", "Mairie de Bègles") is None


@pytest.mark.django_db
def test_une_collectivite_lointaine_ne_se_declare_pas_d_office(db):
    """Une mairie de Gironde sur une crise du Finistère : pas sinistrée, en renfort seulement,
    avec l'accord des communes. La voisine, elle, se déclare comme avant."""
    from core.models import Besoin, Crisis, Departement, ImplicationInstitution

    finistere, _ = Departement.objects.get_or_create(code="29", defaults={"nom": "Finistère"})
    morbihan, _ = Departement.objects.get_or_create(code="56", defaults={"nom": "Morbihan"})
    Departement.objects.get_or_create(code="33", defaults={"nom": "Gironde"})
    finistere.limitrophes.add(morbihan)
    crise = Crisis.objects.create(name="Crue", type="INONDATION", location="POINT (-3.8 48.18)",
                                  zone_communes=["29027"])

    def mairie(nom, commune):
        inst = Institution.objects.create(nom=nom, type=_type("MAIRIE"), commune_code=commune,
                                          departement_code=commune[:2])
        return inst, _client(_compte(f"maire@{commune}.fr", "AUT_LOCALE", inst))

    def declarer(client, inst, type_implication):
        return client.post(reverse("implicationinstitution-list"), {
            "crise": str(crise.id), "institution": str(inst.id), "type_implication": type_implication,
        }, format="json", **PROD)

    loin, c_loin = mairie("Mairie lointaine", "33039")
    r = declarer(c_loin, loin, "IMPLIQUE")
    assert r.status_code == 400 and "renfort" in str(r.data)
    assert not ImplicationInstitution.objects.filter(institution=loin).exists()

    # Proposer son aide sans rien préciser ne la rend pas pilote non plus : en attente, en renfort.
    r = c_loin.post(reverse("crisis-proposer-aide", args=[crise.id]), {"themes": [str(Besoin.objects.get_or_create(nom="Hébergement")[0].id)]},
                    format="json", **PROD)
    assert r.status_code == 201, r.data
    aide = ImplicationInstitution.objects.get(institution=loin)
    assert (aide.statut, aide.renfort) == ("EN_ATTENTE", True)

    voisine, c_voisine = mairie("Mairie voisine", "56001")
    r = declarer(c_voisine, voisine, "IMPLIQUE")
    assert r.status_code == 201, r.data
    assert ImplicationInstitution.objects.get(institution=voisine).statut == "VALIDEE"


# -- l'adresse fait foi : elle ne se change pas sans preuve --------------------------------------

@pytest.mark.django_db
def test_changer_son_adresse_ne_fait_pas_entrer_dans_une_mairie(monde):
    InstitutionDomaine.objects.create(institution=monde["mairie_b"], domaine="ville-b.fr")
    intrus = _compte("intrus@gmail.com", "AUT_LOCALE")
    intrus.pending_institution_name = "Mon asso"
    intrus.save(update_fields=["pending_institution_name"])
    c = _client(intrus)
    c.patch(reverse("auth_me"), {"email": "dgs@ville-b.fr"}, format="json")
    with patch("core.auth_validation.InstitutionEmailValidator._search_annuaire", return_value=None):
        r = c.post(reverse("user-confirmer-institution"),
                   {"role_code": "RESPONSABLE", "convention_acceptee": True}, format="json")
    assert not ContactInstitution.objects.filter(institution=monde["mairie_b"], utilisateur=intrus).exists(), r.data


# -- valider, refuser, relancer un compte ---------------------------------------------------------

@pytest.mark.django_db
def test_une_mairie_ne_coupe_pas_le_compte_d_un_administrateur(monde):
    r = _client(monde["agent_a"]).post(
        reverse("user-reject-account", kwargs={"pk": monde["admin"].id}), {"reason": "x"}, format="json")
    monde["admin"].refresh_from_db()
    assert r.status_code in (403, 404), r.data
    assert monde["admin"].is_active


@pytest.mark.django_db
def test_une_mairie_n_active_pas_un_compte_sans_son_lien(monde):
    faux = _compte("dgs@grande-ville.test", "AUT_LOCALE", postal_code="42800")
    faux.enabled = False
    faux.save(update_fields=["enabled"])
    r = _client(monde["agent_a"]).post(
        reverse("user-approve-account", kwargs={"pk": faux.id}), {}, format="json")
    faux.refresh_from_db()
    assert r.status_code in (400, 403, 404), r.data
    assert not faux.enabled


@pytest.mark.django_db
def test_un_citoyen_ne_fait_pas_renvoyer_un_lien_d_activation(monde):
    from core.views import marquer_refus
    refuse = _compte("refuse@mairie-x.test", "AUT_LOCALE")
    refuse.enabled = False
    refuse.is_active = False
    marquer_refus(refuse)
    refuse.save()
    avant = refuse.password
    r = _client(monde["citoyen"]).post(f"/api/users/{refuse.pk}/renvoyer-activation/", {}, format="json")
    refuse.refresh_from_db()
    assert r.status_code in (403, 404), r.data
    assert refuse.password == avant


# -- le registre des personnes vulnérables ---------------------------------------------------------

@pytest.mark.django_db
def test_avoir_son_siege_dans_la_commune_n_ouvre_pas_le_registre(monde):
    """Une intercommunalité (ou une association) sise dans la commune ne se désigne pas « maire »."""
    epci = Institution.objects.create(nom="Communauté du Gier", type=_type("epci"), commune_code="42186")
    agent = _compte("agent@epci.test", "AUT_LOCALE", epci)
    r = _client(agent).post("/api/habilitations-registre-vulnerables/", {
        "utilisateur": str(agent.id), "qualite_accordant": "MAIRE", "attestation_accordant": True,
    }, format="json", **PROD)
    assert r.status_code == 403, r.data


@pytest.mark.django_db
def test_detient_le_registre():
    from core.vulnerabilites import detient_le_registre
    mairie = Institution.objects.create(nom="Mairie - X", type=_type("mairie"), commune_code="42186")
    autre = Institution.objects.create(nom="Mairie - Y", type=_type("mairie"), commune_code="42218")
    ccas = Institution.objects.create(nom="CCAS X", type=_type("ccas"), commune_code="42186",
                                      institution_parente=mairie)
    faux = Institution.objects.create(nom="CCAS ailleurs", type=_type("ccas"), commune_code="42186",
                                      institution_parente=autre)
    asso = Institution.objects.create(nom="Asso X", type=_type("association"), commune_code="42186")
    assert detient_le_registre(mairie) and detient_le_registre(ccas)
    assert not detient_le_registre(faux) and not detient_le_registre(asso)


# -- les fichiers servis ----------------------------------------------------------------------------

def test_un_fichier_html_repart_inerte():
    import io
    from django.http import FileResponse
    from core.middleware import FichiersInertesMiddleware

    reponse = FichiersInertesMiddleware(
        lambda r: FileResponse(io.BytesIO(b"%PDF-<script>1</script>"), filename="diplome.html"))(None)
    assert reponse["Content-Type"] == "application/octet-stream"
    assert reponse["Content-Disposition"].startswith("attachment")
    pdf = FichiersInertesMiddleware(
        lambda r: FileResponse(io.BytesIO(b"%PDF-1.4"), filename="diplome.pdf"))(None)
    assert pdf["Content-Type"] == "application/pdf"
    from django.http import HttpResponse
    brut = HttpResponse(b"<script>1</script>", content_type="text/html")
    brut["Content-Disposition"] = 'attachment; filename="facture.html"'
    assert FichiersInertesMiddleware(lambda r: brut)(None)["Content-Type"] == "application/octet-stream"
    page = FichiersInertesMiddleware(lambda r: HttpResponse("<p>page</p>", content_type="text/html; charset=utf-8"))(None)
    assert page["Content-Type"].startswith("text/html")


def _crise():
    from core.models import Crisis
    return Crisis.objects.create(name="Crue essai escalades", type="INONDATION", location="POINT (4.6 45.5)")


def _type_de_demande():
    from core.models import RequestType
    return RequestType.objects.get_or_create(type="Besoin (essai escalades)", defaults={"description": ""})[0]


# -- les régulateurs ----------------------------------------------------------------------------------

@pytest.mark.django_db
def test_un_regulateur_ne_regule_que_chez_lui(monde):
    from core.models import AffectationRoleOperationnel, Competence, Dossier, Request
    from core.role_crise import regulateurs_de

    role, _ = RoleOperationnel.objects.get_or_create(code="REGULATEUR", defaults={"libelle": "Régulateur"})
    theme = Competence.objects.create(nom="Hébergement essai")
    for agent, mairie in ((monde["agent_a"], monde["mairie_a"]), (monde["maire_b"], monde["mairie_b"])):
        AffectationRoleOperationnel.objects.create(utilisateur=agent, institution=mairie, role=role,
                                                   competence=theme, actif=True)
    demande = Request.objects.create(title="Besoin d'un toit", description="x", commune_code="42218",
                                     request_type=_type_de_demande())
    dossier = Dossier.objects.create(numero="ESC-1", titre="x", description="x", demande=demande,
                                     crise=_crise(),
                                     competence=theme, statut=Dossier.Statut.EN_ATTENTE_AFFECTATION)
    assert list(regulateurs_de(dossier)) == [monde["maire_b"]]
    chez_a = _client(monde["agent_a"]).get("/api/dossiers/ma_file/", **PROD)
    chez_b = _client(monde["maire_b"]).get("/api/dossiers/ma_file/", **PROD)
    assert chez_a.status_code == 200 and [d["id"] for d in chez_a.data] == []
    assert [d["id"] for d in chez_b.data] == [str(dossier.id)]


@pytest.mark.django_db
def test_un_dossier_ne_livre_pas_une_demande_d_ailleurs(monde):
    from core.models import Request

    demande = Request.objects.create(title="Besoin", description="x", commune_code="42218",
                                     request_type=_type_de_demande())
    r = _client(monde["agent_a"]).post("/api/dossiers/", {
        "numero": "ESC-2", "titre": "x", "description": "x", "demande": str(demande.id),
        "crise": str(_crise().id),
    }, format="json", **PROD)
    assert r.status_code == 403, r.data


# -- la radio ------------------------------------------------------------------------------------------

@pytest.mark.django_db
def test_on_ne_declare_pas_comme_sien_le_noeud_d_une_passerelle(monde):
    """Déclarer le numéro de la passerelle de la mairie voisine donnait la main dessus."""
    from core import relais_navigateur
    from core.models import CompagnonMeshCore, NoeudMeshUtilisateur

    cle = "ab" * 32
    passerelle = CompagnonMeshCore.objects.create(
        nom="Passerelle de B", institution=monde["mairie_b"], pubkey_hex=cle, connexion_type="TCP")
    habitant = _compte("habitant@exemple.test", "UTIL_SIMPLE", None)
    r = _client(habitant).post("/api/noeuds-meshcore/reclamer/", {"pubkey_hex": cle},
                               format="json", **PROD)
    assert r.status_code == 403, r.data
    # Une déclaration plus ancienne ne donne pas non plus le relais de cette passerelle.
    NoeudMeshUtilisateur.objects.create(utilisateur=habitant, pubkey_hex=cle, environment="PROD")
    assert not relais_navigateur.peut_relayer(habitant, passerelle)
    assert relais_navigateur.peut_relayer(monde["maire_b"], passerelle)


@pytest.mark.django_db
def test_une_ecriture_ne_part_que_par_sa_propre_passerelle(monde):
    from core.acces_radio import passerelle_executante_permise
    from core.models import CompagnonMeshtastic, NoeudUtilisateurMeshtastic

    passerelle = CompagnonMeshtastic.objects.create(nom="Pont de B", node_num=4242, institution=monde["mairie_b"])
    NoeudUtilisateurMeshtastic.objects.create(utilisateur=monde["agent_a"], node_num=777, environment="PROD")
    assert not passerelle_executante_permise(monde["agent_a"], passerelle)
    assert passerelle_executante_permise(monde["maire_b"], passerelle)


# -- la zone de formation ---------------------------------------------------------------------------------

@pytest.mark.django_db
def test_un_visiteur_anonyme_n_ecrit_jamais_en_formation():
    """Navigateur resté en formation après une déconnexion : la demande d'aide part en réel."""
    from rest_framework.request import Request
    from rest_framework.test import APIRequestFactory
    from django.contrib.auth.models import AnonymousUser
    from core.permissions import get_active_environment

    brute = APIRequestFactory().get("/api/crises/", HTTP_X_ENVIRONMENT="DEMO")
    anonyme = Request(brute)
    anonyme.user = AnonymousUser()
    assert get_active_environment(anonyme) == "PROD"
    connecte = Request(APIRequestFactory().get("/api/crises/", HTTP_X_ENVIRONMENT="DEMO"))
    connecte.user = _compte("formation@exemple.test", "UTIL_SIMPLE", None)
    assert get_active_environment(connecte) == "DEMO"
