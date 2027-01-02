"""Petites mairies à l'adresse @wanadoo.fr (05/12/2026).

Beaucoup de petites communes publient dans l'annuaire de service-public une adresse chez un
fournisseur d'accès (mairie.x@wanadoo.fr). On ne comparait que le domaine : n'importe quelle
boîte @wanadoo.fr passait pour la mairie, et « wanadoo.fr » restait ensuite en base comme son
domaine, si bien que toute inscription @wanadoo.fr y aurait été rattachée.

Ce que ces tests verrouillent :
1. Messagerie publique : seule l'adresse exacte publiée par l'annuaire correspond.
2. Son domaine n'est jamais retenu comme celui d'une institution, ni lu comme tel.
3. Une mairie à domaine propre n'est pas touchée.
"""
from unittest.mock import patch

import pytest

from core.auth_validation import InstitutionEmailValidator, est_messagerie_publique
from core.institution_attachment import find_institution_by_known_domain, find_or_create_institution_from_annuaire
from core.models import Institution, InstitutionDomaine, InstitutionType, User

MAIRIE_WANADOO = {
    "fields": {
        "nom": "Mairie - Saint-Petit",
        "adresse_courriel": "mairie.saint-petit@wanadoo.fr",
        "site_internet": '[{"valeur": "http://saint-petit.pagesperso-orange.fr/"}]',
        "pivot": '[{"type_service_local": "mairie", "code_insee_commune": ["42999"]}]',
    }
}
RECHERCHE = "core.auth_validation.InstitutionEmailValidator._search_annuaire"


def _valider(email):
    with patch(RECHERCHE, return_value=[MAIRIE_WANADOO]):
        return InstitutionEmailValidator.validate_institution_account(
            email=email, institution_name="Mairie de Saint-Petit", institution_type="mairie",
            commune_name="Saint-Petit", commune_code="42999")


def test_messageries_publiques_reconnues():
    assert est_messagerie_publique("wanadoo.fr") and est_messagerie_publique("Orange.FR")
    assert est_messagerie_publique("saint-petit.pagesperso-orange.fr") is False
    assert est_messagerie_publique("mairie-saint-petit.fr") is False


def test_l_annuaire_rend_l_adresse_entiere_jamais_le_domaine():
    candidats = InstitutionEmailValidator._extract_domain_candidates(MAIRIE_WANADOO)
    assert "mairie.saint-petit@wanadoo.fr" in candidats
    assert "wanadoo.fr" not in candidats


@pytest.mark.django_db
def test_une_autre_boite_wanadoo_est_refusee():
    valide, _message, details = _valider("voisin.malin@wanadoo.fr")
    assert valide is False
    assert "annuaire" not in (details or {})


@pytest.mark.django_db
def test_l_adresse_exacte_de_la_mairie_passe_sans_domaine_a_retenir():
    valide, _message, details = _valider("Mairie.Saint-Petit@wanadoo.fr")
    assert valide is True
    assert details["annuaire"]["matched"] is True and details["annuaire"]["domain"] is None


@pytest.mark.django_db
def test_aucun_domaine_public_retenu_a_la_creation(create_user):
    user = create_user(username="mairie.saint-petit@wanadoo.fr", email="mairie.saint-petit@wanadoo.fr",
                       type="AUT_LOCALE")
    user.pending_commune_code = "42999"
    user.save()
    _v, _m, details = _valider(user.email)
    institution = find_or_create_institution_from_annuaire(user, details["annuaire"])
    assert institution.nom == "Mairie - Saint-Petit"
    assert not InstitutionDomaine.objects.exists()
    # Même un appel qui porterait le domaine public ne le retient pas.
    find_or_create_institution_from_annuaire(user, {"matched": True, "domain": "wanadoo.fr",
                                                    "nom": "Mairie - Saint-Petit"})
    assert not InstitutionDomaine.objects.exists()


@pytest.mark.django_db
def test_un_domaine_public_deja_en_base_ne_sert_jamais_de_raccourci():
    itype = InstitutionType.objects.create(code="MAIRIE_PUB", libelle="Mairie")
    mairie = Institution.objects.create(nom="Mairie - Saint-Petit", type=itype, email="")
    InstitutionDomaine.objects.create(institution=mairie, domaine="wanadoo.fr", valide=True)
    user = User.objects.create_user(username="x@wanadoo.fr", email="x@wanadoo.fr", password="x",
                                    type="AUT_LOCALE")
    assert find_institution_by_known_domain(user) is None
    with patch(RECHERCHE, return_value=[]):
        assert InstitutionEmailValidator._match_annuaire_domain(
            "wanadoo.fr", "N'importe quoi", email="x@wanadoo.fr") == {"matched": False}


@pytest.mark.django_db
def test_une_mairie_a_domaine_propre_inchangee():
    mairie = {"fields": {"nom": "Mairie - Bordeaux", "adresse_courriel": "contact@mairie-bordeaux.fr"}}
    with patch(RECHERCHE, return_value=[mairie]):
        match = InstitutionEmailValidator._match_annuaire_domain(
            "mairie-bordeaux.fr", "Mairie de Bordeaux", email="agent@mairie-bordeaux.fr")
    assert match["matched"] is True and match["domain"] == "mairie-bordeaux.fr"


def test_le_refus_donne_l_adresse_officielle_a_utiliser():
    """Morizès, 02/01/2027 : trois refus de suite sans savoir quelle adresse employer."""
    valide, message, _details = _valider("secretaire@gmail.com")
    assert valide is False and "mairie.saint-petit@wanadoo.fr" in message


def test_annuaire_en_panne_ou_sans_adresse_le_refus_le_dit():
    for reponse, attendu in ((None, "ne répond pas"), ([], "contact@assista-crise.fr")):
        with patch(RECHERCHE, return_value=reponse):
            valide, message, _d = InstitutionEmailValidator.validate_institution_account(
                email="secretaire@gmail.com", institution_name="Mairie de Saint-Petit", institution_type="mairie",
                commune_name="Saint-Petit", commune_code="42999")
        assert valide is False and attendu in message


def test_commune_de_x_trouve_la_mairie_dans_l_annuaire():
    demandes = []

    def annuaire(url):
        demandes.append(url)
        return {"records": [MAIRIE_WANADOO] if "q=mairie" in url else []}

    with patch("core.auth_validation.InstitutionEmailValidator._fetch_json", side_effect=annuaire):
        zone = {"level": "commune", "code": "42999"}
        assert InstitutionEmailValidator._search_annuaire("Commune de Saint-Petit", zone) == [MAIRIE_WANADOO]
        assert len(demandes) == 2
        # Un autre service de la commune ne se fait pas passer pour la mairie.
        assert InstitutionEmailValidator._search_annuaire("Police municipale", zone) == []
