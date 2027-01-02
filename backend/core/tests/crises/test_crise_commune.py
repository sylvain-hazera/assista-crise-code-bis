"""Une seule crise pour toutes les communes d'un événement (02/01/2027) : chacune la termine chez
elle, et l'administrateur qui l'ouvre n'active le plan de personne."""
import pytest
from rest_framework.test import APIClient

from core import diffusion_pcs
from core.besoins_ecoute import besoins_a_lecoute
from core.models import (
    Besoin, ContactInstitution, Crisis, Dossier, ImplicationInstitution, Institution, InstitutionType, Notification,
    PointOperationnel, PointType, RegistrePresence, Request, Team,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def annonces(monkeypatch):
    parties = []
    monkeypatch.setattr(diffusion_pcs, "annoncer", lambda crise, commune, *a, **k: parties.append(commune.nom))
    return parties


@pytest.fixture
def crise(db):
    return Crisis.objects.create(name="Tempete", type="INONDATION", location="POINT (4.3 45.4)")


def _compte(create_user, nom, type_="AUT_LOCALE", institution=None):
    user = create_user(username=f"{nom}@commune.fr", email=f"{nom}@commune.fr", type=type_)
    if institution is not None:
        user.institution = institution
        user.save()
        ContactInstitution.objects.create(institution=institution, utilisateur=user, actif=True)
    client = APIClient()
    client.force_authenticate(user=user)
    client.compte = user
    return client


def _mairie(create_user, code, type_code="MAIRIE"):
    itype, _ = InstitutionType.objects.get_or_create(code=type_code, defaults={"libelle": type_code, "est_public": True})
    inst = Institution.objects.create(nom=f"Mairie {code}", type=itype, commune_code=code)
    return inst, _compte(create_user, f"m{code}", institution=inst)


def _rejoindre(client, crise, inst, besoin):
    r = client.post("/api/implications-crises/", {
        "crise": str(crise.pk), "institution": str(inst.pk), "type_implication": "ACTEUR",
        "themes": [str(besoin.pk)], "responsable": str(client.compte.pk)}, format="json")
    assert (r.status_code, r.data.get("statut")) == (201, "VALIDEE"), r.data


@pytest.fixture
def deux(create_user, crise):
    besoin = Besoin.objects.create(nom="Pompage partagé")
    a, ca = _mairie(create_user, "42095")
    b, cb = _mairie(create_user, "42218")
    _rejoindre(ca, crise, a, besoin)
    _rejoindre(cb, crise, b, besoin)
    return a, ca, b, cb


def _clore(client, crise):
    return client.post(f"/api/crises/{crise.pk}/cloturer/")


def test_une_mairie_ne_termine_que_chez_elle(deux, crise):
    a, ca, b, cb = deux
    droits = ca.get(f"/api/crises/{crise.pk}/mes-droits/").data
    assert (droits["cloturer_pour_toutes"], droits["autres_collectivites"]) == (False, [b.nom])

    r = _clore(ca, crise)

    assert (r.status_code, r.data["status"]) == (200, "terminee_chez_nous")
    crise.refresh_from_db()
    assert crise.end_date is None
    assert not besoins_a_lecoute(crise, "42095").exists()      # plus personne n'y suit les demandes
    assert besoins_a_lecoute(crise, "42218").exists()
    assert any("a terminé" in n.titre for n in Notification.objects.filter(utilisateur=cb.compte))
    assert _clore(ca, crise).status_code == 400


def test_ce_qui_reste_est_celui_de_sa_commune(deux, crise):
    """Avant de terminer, on lit ses dossiers et ses accueillis, pas ceux des voisines."""
    a, ca, b, _cb = deux
    for inst, nombre in ((a, 3), (b, 40)):
        genre, _ = Request._meta.get_field("request_type").related_model.objects.get_or_create(
            type="Pompage commun", defaults={"description": ""})
        demande = Request.objects.create(crisis=crise, request_type=genre, title="Pompage", description="Cave inondée",
                                         location="POINT (4.3 45.4)", commune_code=inst.commune_code)
        if not Dossier.objects.filter(demande=demande).exists():
            Dossier.objects.create(crise=crise, demande=demande, titre="Pompage", numero=f"T-{inst.commune_code}")
        ptype, _ = PointType.objects.get_or_create(code="ACCUEIL_COMMUN", defaults={"libelle": "Accueil"})
        equipe = Team.objects.create(name=f"Accueil {inst.nom}", institution=inst)
        point = PointOperationnel.objects.create(crise=crise, type=ptype, nom="Salle", equipe=equipe,
                                                 location="POINT (4.3 45.4)")
        RegistrePresence.objects.create(point=point, type_personne="EVACUE", nombre=nombre)
    reste = ca.get(f"/api/crises/{crise.pk}/reste-en-cours/").data
    assert (reste["dossiers_ouverts"], reste["personnes_en_centre"]) == (1, 3)


def test_la_derniere_mairie_ferme_la_crise(deux, crise):
    a, ca, b, cb = deux
    _clore(ca, crise)
    assert _clore(cb, crise).data["status"] == "ok"
    crise.refresh_from_db()
    assert crise.end_date is not None


def test_une_mairie_reprend_la_crise(deux, crise):
    a, ca, _b, _cb = deux
    _clore(ca, crise)
    assert ca.post(f"/api/crises/{crise.pk}/reprendre/").status_code == 200
    crise.refresh_from_db()
    assert besoins_a_lecoute(crise, "42095").exists()


def test_ni_la_proposition_ni_une_modification_ne_contournent(deux, crise):
    a, ca, _b, _cb = deux
    assert ca.post(f"/api/crises/{crise.pk}/proposer-fermeture/").status_code == 403
    ca.patch(f"/api/crises/{crise.pk}/", {"end_date": "2027-01-02T08:00:00Z"}, format="json")
    crise.refresh_from_db()
    assert crise.end_date is None and crise.fermeture_proposee_le is None


def test_l_auteur_sans_commune_ne_ferme_pas_pour_les_autres(deux, crise, create_user):
    _, seul = _mairie(create_user, "29019")
    crise.author = seul.compte
    crise.save()
    assert _clore(seul, crise).status_code == 403
    crise.refresh_from_db()
    assert crise.end_date is None


@pytest.mark.parametrize("qui", ["ADMIN", "PREFECTURE"])
def test_administrateur_et_prefecture_ferment_pour_toutes(deux, crise, create_user, qui):
    if qui == "ADMIN":
        client = _compte(create_user, "admin", "ADMIN")
    else:
        pref, client = _mairie(create_user, "42001", "PREFECTURE")
        ImplicationInstitution.objects.create(crise=crise, institution=pref, type_implication="IMPLIQUE", actif=True)
    assert _clore(client, crise).data["status"] == "ok"
    crise.refresh_from_db()
    assert crise.end_date is not None


def test_rejoindre_retire_une_cloture_deja_proposee(create_user, crise):
    besoin = Besoin.objects.create(nom="Pompage proposé")
    a, ca = _mairie(create_user, "42095")
    _rejoindre(ca, crise, a, besoin)
    assert ca.post(f"/api/crises/{crise.pk}/proposer-fermeture/").status_code == 200
    b, cb = _mairie(create_user, "42218")
    _rejoindre(cb, crise, b, besoin)
    crise.refresh_from_db()
    assert crise.fermeture_prevue_le is None


def _ouvrir(client, **plus):
    r = client.post("/api/crises/", {"name": "Tempete Eric", "type": "INONDATION", "location": "POINT(4.3 45.4)",
                                     "status": "NON_TRAITEE", **plus}, format="multipart")
    assert r.status_code == 201, r.data


def test_l_administrateur_n_active_le_plan_de_personne(create_user, annonces):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie", "est_public": True})
    sienne = Institution.objects.create(nom="Mairie de rattachement", type=itype, commune_code="42095")
    admin = _compte(create_user, "admin", "ADMIN", sienne)
    _ouvrir(admin)
    assert annonces == []
    _ouvrir(admin, institution=str(sienne.pk))
    assert annonces == [sienne.nom]


def test_une_mairie_qui_declare_active_toujours_le_sien(create_user, annonces):
    inst, client = _mairie(create_user, "42095")
    _ouvrir(client)
    assert annonces == [inst.nom]
