"""Une mairie a toujours le code de sa commune : sans lui, aucun périmètre (31/12/2026)."""
from types import SimpleNamespace

import pytest
from django.core.exceptions import ValidationError
from rest_framework.test import APIClient

from core import commune_obligatoire
from core.models import Commune, Institution, InstitutionType, User

PROD = {"HTTP_X_ENVIRONMENT": "PROD"}


@pytest.fixture(autouse=True)
def _verrou(db, monkeypatch):
    monkeypatch.setattr(commune_obligatoire, "VERROU", True)
    monkeypatch.setattr(commune_obligatoire, "REFERENTIEL_COMPLET", 1)
    Commune.objects.update_or_create(code="40295", defaults={
        "nom": "Saugnac-et-Muret", "epci_code": "200069656", "departement_code": "40", "region_code": "75"})


def _type(code, libelle=None):
    return (InstitutionType.objects.filter(code__iexact=code).first()
            or InstitutionType.objects.create(code=code, libelle=libelle or code.title()))


@pytest.fixture
def admin():
    u = User.objects.create_user(username="a@t.test", email="a@t.test", password="x", type="ADMIN",
                                 is_staff=True, is_superuser=True)
    c = APIClient()
    c.force_authenticate(user=u)
    return c


@pytest.mark.parametrize("code", [None, "", "  "])
def test_le_modele_refuse_une_mairie_sans_commune(code):
    with pytest.raises(ValidationError):
        Institution.objects.create(nom="Mairie X", type=_type("MAIRIE"), commune_nom="X", commune_code=code)
    assert not Institution.objects.filter(nom="Mairie X").exists()


def test_une_association_reste_possible_sans_commune():
    assert Institution.objects.create(nom="Asso X", type=_type("association")).pk


@pytest.mark.parametrize("corps, motif", [
    ({}, commune_obligatoire.SANS_COMMUNE),
    ({"commune_nom": "Saugnac-et-Muret"}, commune_obligatoire.SANS_COMMUNE),
    ({"commune_code": "40410"}, commune_obligatoire.COMMUNE_INCONNUE),  # un code postal
])
def test_le_formulaire_refuse_et_dit_pourquoi(admin, corps, motif):
    r = admin.post("/api/institutions/", {"nom": "Mairie X", "type": str(_type("MAIRIE").pk), **corps},
                   format="json", **PROD)
    assert r.status_code == 400
    assert str(r.data["commune_code"][0]) == motif


def test_la_commune_ne_s_efface_plus_mais_le_reste_se_modifie(admin):
    r = admin.post("/api/institutions/", {"nom": "Mairie X", "type": str(_type("MAIRIE").pk), "commune_code": "40295",
                                          "commune_nom": "Saugnac-et-Muret"}, format="json", **PROD)
    assert r.status_code == 201, r.data
    url = f"/api/institutions/{r.data['id']}/"
    assert admin.patch(url, {"commune_code": None, "commune_nom": None}, format="json", **PROD).status_code == 400
    assert admin.patch(url, {"telephone": "0500000000"}, format="json", **PROD).status_code == 200
    assert Institution.objects.get(pk=r.data["id"]).departement_code == "40"


def test_une_association_sans_commune_ne_devient_pas_mairie(admin):
    asso = Institution.objects.create(nom="Asso X", type=_type("association"), environment="PROD")
    r = admin.patch(f"/api/institutions/{asso.pk}/", {"type": str(_type("MAIRIE").pk)}, format="json", **PROD)
    assert r.status_code == 400


def test_une_ancienne_fiche_sans_commune_se_corrige(admin, monkeypatch):
    monkeypatch.setattr(commune_obligatoire, "VERROU", False)
    vieille = Institution.objects.create(nom="Mairie X", type=_type("MAIRIE"), commune_nom="Saugnac-et-Muret",
                                         environment="PROD")
    monkeypatch.setattr(commune_obligatoire, "VERROU", True)
    url = f"/api/institutions/{vieille.pk}/"
    assert admin.patch(url, {"telephone": "0500000000"}, format="json", **PROD).status_code == 200
    assert admin.patch(url, {"commune_code": "40295"}, format="json", **PROD).status_code == 200


def test_completer_la_commune_seule_donne_aussi_le_perimetre(monkeypatch):
    """`update_fields` n'écrivait que le code : l'institution restait sans périmètre."""
    monkeypatch.setattr(commune_obligatoire, "VERROU", False)
    fiche = Institution.objects.create(nom="Mairie X", type=_type("MAIRIE"))
    fiche.commune_code, fiche.commune_nom = "40295", "Saugnac-et-Muret"
    fiche.save(update_fields=["commune_code", "commune_nom"])
    fiche.refresh_from_db()
    assert (fiche.epci_code, fiche.departement_code, fiche.secteur_niveau_effectif) == ("200069656", "40", "commune")


@pytest.mark.parametrize("commune, creee", [("", False), ("40295", True)])
def test_l_annuaire_ne_cree_pas_de_mairie_sans_commune(commune, creee):
    from core.institution_attachment import find_or_create_institution_from_annuaire
    u = SimpleNamespace(email="mairie@x.test", pending_commune_code=commune, pending_commune_name="Saugnac-et-Muret")
    trouvee = find_or_create_institution_from_annuaire(
        u, {"nom": "Mairie - X", "domain": "", "type_service_local": "mairie"})
    assert (trouvee is not None) is creee
    assert Institution.objects.filter(nom="Mairie - X").exists() is creee


def test_l_inscription_d_une_mairie_exige_la_commune(monkeypatch):
    from core.serializers import InstitutionEmailValidator
    monkeypatch.setattr(InstitutionEmailValidator, "validate_institution_account", lambda **k: (True, "", {}))
    from core.serializers import UserSerializer
    s = UserSerializer(data={"email": "maire@x.test", "username": "maire@x.test", "password": "Un-mot-2-passe!long",
                             "type": "AUT_LOCALE", "first_name": "A", "last_name": "B",
                             "institution_name": "Mairie de X", "institution_type": "mairie", "commune_name": "X"})
    assert not s.is_valid()
    assert "commune_code" in s.errors


def test_l_import_exige_le_code_insee_d_une_mairie():
    from core.imports import CHAMPS_INSTITUTIONS, _importer_lignes_institutions
    types = {"mairie": _type("MAIRIE"), "association": _type("association")}
    Commune.objects.update_or_create(code="01004", defaults={"nom": "Ambérieu-en-Bugey", "departement_code": "01"})
    lignes = [{"nom": n, "type": t, "commune_code": c} for n, t, c in (
        ("M1", "Mairie", ""), ("M2", "Mairie", "40410"), ("M3", "Mairie", "40295"), ("M4", "Mairie", "1004"),
        ("A1", "Association", ""), ("A2", "Association", "99999"))]
    crees, erreurs = _importer_lignes_institutions(lignes, {c: c for c in CHAMPS_INSTITUTIONS}, types, "PROD")
    assert crees == ["M3", "M4", "A1"]
    assert [e["ligne"] for e in erreurs] == [2, 3, 7]
    assert Institution.objects.get(nom="M4").commune_nom == "Ambérieu-en-Bugey"


def test_un_referentiel_partiel_ne_bloque_pas(monkeypatch):
    """Un satellite n'a que quelques communes : un code qu'il ignore n'est pas un code faux."""
    monkeypatch.setattr(commune_obligatoire, "REFERENTIEL_COMPLET", 30_000)
    assert commune_obligatoire.refus(_type("MAIRIE"), "38185") is None
    assert commune_obligatoire.refus(_type("MAIRIE"), "") == commune_obligatoire.SANS_COMMUNE
