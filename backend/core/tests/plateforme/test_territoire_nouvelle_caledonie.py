"""Adaptation à la Nouvelle-Calédonie (19/12/2026) : référentiel, fuseau, téléphone,
institutions, alertes déclarées par la sécurité civile, géographie, radio."""
import datetime
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from django.contrib.gis.geos import Point
from django.utils import timezone
from rest_framework.test import APIClient

from core import alertes_naturelles, alertes_territoire, telephone, territoires
from core.models import (
    AlerteNaturelle, AlerteTerritoriale, Commune, ContactInstitution, Departement, Institution,
    InstitutionType, Notification, RegleAlerte,
)

MIDI = timezone.make_aware(datetime.datetime(2026, 12, 19, 1, 0))


# ── Référentiel ───────────────────────────────────────────────────────────────────────────


def test_le_departement_d_une_commune_caledonienne_est_988():
    assert territoires.departement_de_commune("98818") == "988"
    assert territoires.departement_de_commune("97411") == "974"
    assert territoires.departement_de_commune("2A004") == "2A"
    assert territoires.departement_de_commune("33063") == "33"
    assert territoires.departement_de_commune("") is None


def test_les_33_communes_et_les_provinces():
    assert len(territoires.COMMUNES_NC) == 33
    assert {c[0] for c in territoires.COMMUNES_NC} == {f"988{n:02d}" for n in range(1, 34)}
    par_province = {}
    for _code, _nom, province, *_ in territoires.COMMUNES_NC:
        par_province[province] = par_province.get(province, 0) + 1
    assert par_province == {"NC-PS": 13, "NC-PN": 17, "NC-PIL": 3}


@pytest.mark.django_db
def test_la_migration_a_charge_le_referentiel():
    noumea = Commune.objects.get(code="98818")
    assert (noumea.nom, noumea.departement_code, noumea.epci_code) == ("Nouméa", "988", "NC-PS")
    assert noumea.aire_coutumiere == "Drubea-Kapumë"
    assert Commune.objects.filter(departement_code="988").count() == 33
    assert Departement.objects.get(code="988").nom == "Nouvelle-Calédonie"
    assert InstitutionType.objects.filter(code__iexact="dscgr").exists()


@pytest.mark.django_db
def test_une_commune_caledonienne_se_resout_sans_appel_reseau():
    from core import geo_lookup

    Commune.objects.filter(code="98814").delete()
    with mock.patch.object(geo_lookup, "_fetch_json", side_effect=AssertionError("appel réseau")):
        assert geo_lookup.commune_from_code("98814") == "Lifou"
        assert geo_lookup.commune_secteur_codes("98814") == {
            "epci_code": "NC-PIL", "departement_code": "988", "region_code": "988"}
        assert geo_lookup.epci_nom_from_code("NC-PN") == "Province Nord"


def _type(code, libelle=None):
    return InstitutionType.objects.filter(code__iexact=code).first() or \
        InstitutionType.objects.create(code=code, libelle=libelle or code)


@pytest.mark.django_db
def test_secteurs_des_institutions_caledoniennes():
    with mock.patch("core.geo_lookup._fetch_json", side_effect=AssertionError("appel réseau")):
        mairie = Institution.objects.create(nom="Ville de Nouméa essai", type=_type("MAIRIE"), commune_code="98818")
        province = Institution.objects.create(nom="Province Nord essai", type=_type("PROVINCE"), commune_code="98811")
        dscgr = Institution.objects.create(nom="DSCGR essai", type=_type("DSCGR"), commune_code="98818")
    assert (mairie.secteur_niveau_effectif, mairie.secteur_nom, mairie.departement_code) == ("commune", "Nouméa", "988")
    assert (province.secteur_niveau_effectif, province.secteur_nom) == ("epci", "Province Nord")
    assert (dscgr.secteur_niveau_effectif, dscgr.secteur_nom) == ("departement", "Nouvelle-Calédonie")


def test_codes_postaux_caledoniens():
    from core.departements import departement_depuis_code_postal

    assert departement_depuis_code_postal("98800") == ("988", None)
    assert departement_depuis_code_postal("98000")[0] is None   # Monaco


@pytest.mark.django_db
def test_point_d_acces_public_du_territoire():
    reponse = APIClient().get("/api/territoire/")
    assert reponse.status_code == 200
    assert reponse.data["code"] == "FR"
    assert reponse.data["territoires"]["988"]["fuseau"] == "Pacific/Noumea"
    assert len([c for c in reponse.data["communes"] if c["codeDepartement"] == "988"]) == 33
    assert {"971", "974", "987", "975"} <= set(reponse.data["territoires"])
    noumea = next(c for c in reponse.data["communes"] if c["code"] == "98818")
    assert noumea["codesPostaux"] == ["98800"] and noumea["population"] > 80000
    with mock.patch.dict("os.environ", {"TERRITOIRE_INSTANCE": "988"}):
        reponse = APIClient().get("/api/territoire/")
    assert (reponse.data["code"], reponse.data["indicatif"], reponse.data["region_meshtastic"]) == ("988", "687", "ANZ")


@pytest.mark.django_db
def test_sur_le_central_le_territoire_est_celui_de_ma_structure(create_user):
    from rest_framework_simplejwt.tokens import RefreshToken

    with mock.patch("core.geo_lookup._fetch_json", side_effect=AssertionError("appel réseau")):
        mairie = Institution.objects.create(nom="Mairie de Koné essai", type=_type("MAIRIE"), commune_code="98811")
    agent = create_user(username="agent2@kone.nc", email="agent2@kone.nc", type="AUT_LOCALE")
    agent.institution = mairie
    agent.save()
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(agent).access_token}")
    reponse = client.get("/api/territoire/")
    assert (reponse.data["code"], reponse.data["instance"]) == ("988", "FR")
    # Un jeton périmé ou faux ne casse pas la page publique.
    client.credentials(HTTP_AUTHORIZATION="Bearer faux")
    assert client.get("/api/territoire/").data["code"] == "FR"


@pytest.mark.django_db
def test_cartes_hors_ligne_du_territoire(create_user, tmp_path):
    import json

    agent = create_user(username="agent3@test.nc", email="agent3@test.nc", type="AUT_LOCALE")
    client = APIClient()
    client.force_authenticate(agent)
    with mock.patch("core.cartes_territoire.DOSSIER", tmp_path):
        assert client.get("/api/territoire/cartes/", {"territoire": "988"}).status_code == 404
        (tmp_path / "cartes" / "988").mkdir(parents=True)
        (tmp_path / "cartes" / "988" / "courante.json").write_text(json.dumps({"version": "20261219", "fichiers": {
            "tuiles.pmtiles": {"octets": 23627000, "sha256": "a"}, "assets.zip": {"octets": 843049, "sha256": "b"}}}))
        reponse = client.get("/api/territoire/cartes/", {"territoire": "988"})
        assert reponse.status_code == 200
        assert reponse.data["adresses"]["tuiles.pmtiles"] == "territoire/cartes/988/20261219/tuiles.pmtiles"
        fichier = client.get("/api/territoire/cartes/988/20261219/tuiles.pmtiles")
        assert fichier["X-Accel-Redirect"] == "/itineraire-interne/cartes/988/20261219/tuiles.pmtiles"
        assert client.get("/api/territoire/cartes/988/20261101/tuiles.pmtiles").status_code == 404
    assert APIClient().get("/api/territoire/cartes/").status_code == 401


# ── Fuseau ────────────────────────────────────────────────────────────────────────────────


def test_fuseau_de_noumea():
    from core.meteo_france import fuseau_de, nom_departement

    assert fuseau_de("988") == ZoneInfo("Pacific/Noumea")
    assert nom_departement("988") == "Nouvelle-Calédonie"
    instant = datetime.datetime(2026, 12, 19, 0, 30, tzinfo=datetime.timezone.utc)
    assert instant.astimezone(fuseau_de("988")).strftime("%Hh%M") == "11h30"


def test_heure_locale_des_foyers():
    from core.foyers_actifs import texte_annonce

    instant = datetime.datetime(2026, 12, 19, 0, 30, tzinfo=datetime.timezone.utc)
    assert "11h30" in texte_annonce("Koné", 5, "N", 2, instant, departement="988")


# ── Téléphone ─────────────────────────────────────────────────────────────────────────────


def test_numeros_caledoniens():
    assert telephone.normaliser("+687 79.12.34") == "+687791234"
    assert telephone.normaliser("00687791234") == "+687791234"
    # Six chiffres sans indicatif : seulement sur une instance du territoire, ou indicatif donné.
    assert telephone.normaliser("79 12 34") is None
    assert telephone.normaliser("79 12 34", indicatif_defaut="687") == "+687791234"
    with mock.patch.dict("os.environ", {"TERRITOIRE_INSTANCE": "988"}):
        assert telephone.normaliser("79.12.34") == "+687791234"
        assert telephone.pour_fournisseur("791234") == "687791234"
    assert telephone.afficher("+687791234") == "+687 79.12.34"
    assert telephone.normaliser("06 12 34 56 78") == "+33612345678"
    # Un portable de métropole reste français, même pour une structure calédonienne.
    assert telephone.normaliser("06 12 34 56 78", indicatif_defaut="687") == "+33612345678"
    assert telephone.indicatif_selon("988") == "687"
    assert telephone.indicatif_selon(None, "98818") == "687"
    assert telephone.indicatif_selon("33", "33063") == "33"


@pytest.mark.django_db
def test_sur_le_central_le_numero_court_d_un_agent_caledonien_devient_plus_687(create_user):
    with mock.patch("core.geo_lookup._fetch_json", side_effect=AssertionError("appel réseau")):
        mairie = Institution.objects.create(nom="Mairie de Koné essai", type=_type("MAIRIE"), commune_code="98811")
    agent = create_user(username="agent@kone.nc", email="agent@kone.nc", type="AUT_LOCALE")
    agent.institution = mairie
    agent.phone_number = "79 12 34"
    agent.save()
    agent.refresh_from_db()
    assert agent.phone_number == "+687791234"


# ── Institutions ──────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_validation_d_un_compte_de_la_ville_de_noumea():
    from core.auth_validation import InstitutionEmailValidator as V

    with mock.patch.object(V, "_fetch_json", return_value=None):
        ok, _message, details = V.validate_institution_account(
            "secretariat@ville-noumea.nc", "Ville de Nouméa", "mairie", "Nouméa")
        assert ok and details["validation_mode"] == "territoire"
        assert details["commune"]["code"] == "98818"
        assert V.validate_email_domain("agent@gouv.nc")[0]
        assert V.validate_email_domain("agent@province-sud.nc")[0]
        assert not V.validate_email_domain("quelquun@gmail.com")[0]


@pytest.mark.django_db
def test_le_partenaire_prefecture_d_une_commune_caledonienne_est_la_dscgr():
    from core import diffusion_pcs

    fiche = diffusion_pcs.partenaire("prefecture", "988", creer=True)
    assert fiche.type.code == "dscgr"
    assert "DSCGR" in fiche.nom
    assert diffusion_pcs.genre_de(fiche) == "prefecture"


@pytest.mark.django_db
def test_l_amorcage_saute_les_sources_nationales():
    from core.amorcage_departement import ETAPES_SANS_SOURCE

    assert "adresses" in ETAPES_SANS_SOURCE["988"] and "referentiel" not in ETAPES_SANS_SOURCE["988"]


# ── Alertes déclarées ─────────────────────────────────────────────────────────────────────


def _membre(create_user, institution, nom):
    personne = create_user(username=f"{nom}@test.nc", email=f"{nom}@test.nc", type="AUT_LOCALE")
    personne.institution = institution
    personne.save()
    ContactInstitution.objects.create(institution=institution, utilisateur=personne, actif=True,
                                      contact_principal=True)
    return personne


@pytest.fixture
def caledonie(db, create_user):
    with mock.patch("core.geo_lookup._fetch_json", side_effect=AssertionError("appel réseau")):
        dscgr = Institution.objects.create(nom="DSCGR essai", type=_type("dscgr"), commune_code="98818")
        noumea = Institution.objects.create(nom="Ville de Nouméa essai", type=_type("MAIRIE"), commune_code="98818")
        kone = Institution.objects.create(nom="Mairie de Koné essai", type=_type("MAIRIE"), commune_code="98811")
    Commune.objects.update_or_create(code="33229", defaults={
        "nom": "Lanton", "departement_code": "33", "region_code": "75", "epci_code": "243301504",
        "centre_latitude": 44.70, "centre_longitude": -1.04})
    lanton = Institution.objects.create(nom="Mairie de Lanton essai", type=_type("MAIRIE"),
                                        commune_code="33229", departement_code="33")
    return {
        "dscgr": _membre(create_user, dscgr, "dscgr"), "noumea": _membre(create_user, noumea, "noumea"),
        "kone": _membre(create_user, kone, "kone"), "lanton": _membre(create_user, lanton, "lanton"),
        "institutions": {"noumea": noumea, "kone": kone},
    }


def _client(personne):
    client = APIClient()
    client.force_authenticate(personne)
    return client


@pytest.mark.django_db
def test_la_dscgr_declare_une_phase_cyclonique_et_toutes_les_communes_sont_prevenues(
        caledonie, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        reponse = _client(caledonie["dscgr"]).post("/api/territoire/alertes/", {
            "territoire": "988", "nature": "CYCLONE", "niveau": "ALERTE_1", "nom": "Essai",
            "message": "Cyclone à 300 km au nord-ouest."}, format="json")
    assert reponse.status_code == 201, reponse.data
    assert reponse.data["libelle"] == "Alerte cyclonique de niveau 1"
    titres = set(Notification.objects.values_list("utilisateur__username", "titre"))
    assert ("noumea@test.nc", "Alerte cyclonique de niveau 1 : Essai") in titres
    assert ("kone@test.nc", "Alerte cyclonique de niveau 1 : Essai") in titres
    assert not any(u == "lanton@test.nc" for u, _t in titres)


@pytest.mark.django_db
def test_une_alerte_limitee_a_des_communes_et_la_levee(caledonie, django_capture_on_commit_callbacks):
    client = _client(caledonie["dscgr"])
    with django_capture_on_commit_callbacks(execute=True):
        reponse = client.post("/api/territoire/alertes/", {
            "territoire": "988", "nature": "TSUNAMI", "niveau": "ALERTE", "communes": ["98811"]}, format="json")
    assert reponse.status_code == 201
    destinataires = set(Notification.objects.values_list("utilisateur__username", flat=True))
    assert "kone@test.nc" in destinataires and "noumea@test.nc" not in destinataires
    reponse = client.post("/api/territoire/alertes/", {
        "territoire": "988", "niveau": "LEVEE", "alerte": reponse.data["id"]}, format="json")
    assert reponse.status_code == 201 and reponse.data["levee_le"]
    assert not alertes_territoire.en_cours("988").exists()
    assert [h["niveau"] for h in AlerteTerritoriale.objects.get().historique] == ["ALERTE", "LEVEE"]


@pytest.mark.django_db
def test_une_mairie_ne_declare_pas(caledonie):
    reponse = _client(caledonie["noumea"]).post("/api/territoire/alertes/", {
        "territoire": "988", "nature": "CYCLONE", "niveau": "PRE_ALERTE"}, format="json")
    assert reponse.status_code == 403
    assert _client(caledonie["noumea"]).get("/api/territoire/alertes/").data["peut_declarer"] is False


@pytest.mark.django_db
def test_le_moteur_alerte_chaque_nouvelle_phase(caledonie):
    kone = caledonie["institutions"]["kone"]
    RegleAlerte.objects.create(institution=kone, phenomene="CYCLONE", actif=True,
                               seuils=alertes_naturelles.valeurs_conseillees(alertes_naturelles.PAR_CODE["CYCLONE"]))
    with mock.patch.object(alertes_territoire, "diffuser"):
        alerte = alertes_territoire.declarer(caledonie["dscgr"], "988", "CYCLONE", "PRE_ALERTE", nom="Essai",
                                             maintenant=MIDI)
    emises = alertes_naturelles.evaluer(("CYCLONE",), maintenant=MIDI)
    assert [(a.institution_id, a.niveau) for a in emises] == [(kone.pk, alertes_naturelles.ALERTE)]
    assert alertes_naturelles.evaluer(("CYCLONE",), maintenant=MIDI) == []      # déjà dit
    with mock.patch.object(alertes_territoire, "diffuser"):
        alertes_territoire.declarer(caledonie["dscgr"], "988", "CYCLONE", "ALERTE_2", alerte=alerte, maintenant=MIDI)
    emises = alertes_naturelles.evaluer(("CYCLONE",), maintenant=MIDI)
    assert [a.niveau for a in emises] == [alertes_naturelles.EXCEPTIONNEL]
    assert AlerteNaturelle.objects.filter(institution=kone).count() == 2


@pytest.mark.django_db
def test_le_catalogue_depend_du_territoire(caledonie):
    kone = caledonie["institutions"]["kone"]
    codes = {p.code for p in alertes_naturelles.catalogue_de(kone)}
    assert {"CYCLONE", "TSUNAMI", "SEISME"} <= codes and "VIGILANCE_METEO" not in codes
    lanton = Institution.objects.get(nom="Mairie de Lanton essai")
    codes = {p.code for p in alertes_naturelles.catalogue_de(lanton)}
    assert "CYCLONE" not in codes and "VIGILANCE_METEO" in codes


# ── Géographie ────────────────────────────────────────────────────────────────────────────


def test_projection_locale():
    from core.points_eau import lambert93, nom_projection

    noumea = Point(166.458, -22.276, srid=4326)
    x, y = lambert93(noumea)
    assert 400_000 < x < 500_000 and 150_000 < y < 300_000
    assert nom_projection(noumea) == "Lambert NC"
    assert nom_projection(Point(-0.58, 44.84, srid=4326)) == "Lambert 93"


def test_commune_d_un_point_par_son_contour():
    from core import geo_lookup

    with mock.patch("core.geo_lookup._fetch_json", return_value=[{"code": "98814"}]) as appel:
        assert geo_lookup.commune_contenant(167.26, -20.92) == "98814"   # Lifou
    assert "lat=-20.92&lon=167.26" in appel.call_args.args[0]
    with mock.patch("core.geo_lookup._fetch_json", return_value=[]):
        assert geo_lookup.commune_contenant(166.0, -24.0) is None       # en mer


def test_les_tribus_et_lieux_dits_se_cherchent():
    from core import lieux_territoire

    trouves = lieux_territoire.rechercher("tribu de Gohapin")
    assert trouves and trouves[0]["properties"]["name"] == "Gohapin"
    assert trouves[0]["properties"]["citycode"] == "98827"            # Poya
    assert trouves[0]["properties"]["label"] == "Gohapin, Poya"
    assert "OpenStreetMap" in trouves[0]["properties"]["attribution"]
    assert lieux_territoire.rechercher("tiendanite hienghene")[0]["properties"]["citycode"] == "98807"
    assert lieux_territoire.rechercher("tribu") == []
    assert len(lieux_territoire.lieux()) > 500


def test_le_lieu_nomme_le_plus_proche():
    from core import lieux_territoire

    pres_de_gohapin = lieux_territoire.le_plus_proche(-21.225, 165.272)
    assert pres_de_gohapin["properties"]["name"] == "Gohapin"
    assert pres_de_gohapin["properties"]["distance"] < 500
    assert lieux_territoire.le_plus_proche(44.84, -0.58) is None      # Bordeaux


@pytest.mark.django_db
def test_recherche_d_adresse_la_geoplateforme_puis_les_lieux():
    ban = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"label": "12 Rue de Sébastopol 98800 Nouméa", "citycode": "98818"}}]}
    with mock.patch("core.views_adresses._interroger", return_value=ban) as appel:
        reponse = APIClient().get("/api/adresses/recherche/", {"q": "12 rue de Sébastopol"})
    assert appel.call_args.args[0] == "search"
    assert reponse.data["features"][0]["properties"]["citycode"] == "98818"
    with mock.patch("core.views_adresses._interroger", return_value={"type": "FeatureCollection", "features": []}):
        reponse = APIClient().get("/api/adresses/recherche/", {"q": "tribu de Gohapin"})
    assert reponse.data["features"][0]["properties"]["label"] == "Gohapin, Poya"


@pytest.mark.django_db
def test_geocodage_inverse_en_brousse_rend_le_lieu_le_plus_proche():
    vide = {"type": "FeatureCollection", "features": []}
    with mock.patch("core.views_adresses._interroger", return_value=vide):
        reponse = APIClient().get("/api/adresses/inverse/", {"lat": -21.225, "lon": 165.272})
    assert reponse.data["features"][0]["properties"]["name"] == "Gohapin"
    with mock.patch("core.views_adresses._interroger", return_value=vide):
        reponse = APIClient().get("/api/adresses/inverse/", {"lat": 44.84, "lon": -0.58})
    assert reponse.data["features"] == []


# ── Radio ─────────────────────────────────────────────────────────────────────────────────


def test_radio_du_pacifique():
    from core import emission_meshcore, plan_canaux
    from core.emplacements_plan import REGIONS_MESHTASTIC

    assert "ANZ" in plan_canaux.MESHTASTIC_REGIONS and REGIONS_MESHTASTIC["ANZ"] == 6
    assert emission_meshcore.region_par_defaut_du_canal("#caledonie", "988") == "nc"
    assert emission_meshcore.region_par_defaut_du_canal("#gironde", "33") == "fr-33"


def test_une_instance_caledonienne_ne_releve_pas_les_sources_metropolitaines():
    from core import sources_ouvertes

    with mock.patch.dict("os.environ", {"TERRITOIRE_INSTANCE": "988"}):
        assert sources_ouvertes.relever_source("VIGILANCE_CRUES") == "ignoré"


# ── Tout l'outre-mer (19/12/2026) ──────────────────────────────────────────────────────────


def test_les_collectivites_d_outre_mer_et_leurs_communes():
    assert set(territoires.TERRITOIRES) == {"975", "977", "978", "986", "987", "988"}
    assert len(territoires.COMMUNES_PF) == 48
    par_archipel = {}
    for _code, _nom, archipel, *_ in territoires.COMMUNES_PF:
        par_archipel[archipel] = par_archipel.get(archipel, 0) + 1
    assert par_archipel == {"PF-IDV": 13, "PF-ISLV": 7, "PF-TG": 17, "PF-MQ": 6, "PF-AUS": 5}
    assert territoires.nom_niveau_intermediaire("PF-MQ") == "Marquises"
    assert territoires.territoire("987").fuseau == "Pacific/Tahiti"
    # Les départements d'outre-mer restent des départements : affichage seulement.
    assert "974" not in territoires.TERRITOIRES
    assert territoires.territoire_affichage("974").centre == (-21.13, 55.53)
    assert territoires.territoire_affichage("33") is None


def test_numeros_courts_de_l_outre_mer():
    assert telephone.normaliser("87 12 34 56", indicatif_defaut="689") == "+68987123456"
    assert telephone.normaliser("41 12 34", indicatif_defaut="508") == "+508411234"
    assert telephone.normaliser("72 12 34", indicatif_defaut="681") == "+681721234"
    # Une longueur qui n'est pas celle du territoire n'est pas complétée.
    assert telephone.normaliser("79 12 34", indicatif_defaut="689") is None
    assert telephone.indicatif_selon("98735") == "689"     # Papeete
    assert telephone.indicatif_selon("97502") == "508"     # Saint-Pierre
    assert telephone.indicatif_selon("97701") == "33"      # Saint-Barthélemy : numéros nationaux
    assert telephone.afficher("+68987123456") == "+689 87.12.34.56"
    assert telephone.normaliser("0690 12 34 56") == "+590690123456"   # Saint-Martin, Guadeloupe


def test_projection_de_chaque_outre_mer():
    from core.territoires import deviner_epsg, epsg_metrique

    assert epsg_metrique(-149.57, -17.54) == 3297      # Papeete
    assert epsg_metrique(55.45, -20.88) == 2975        # Saint-Denis de La Réunion
    assert epsg_metrique(-61.53, 16.24) == 5490        # Pointe-à-Pitre
    assert epsg_metrique(-0.58, 44.84) == 2154         # Bordeaux

    def xy(lon, lat, epsg):
        p = Point(lon, lat, srid=4326)
        p.transform(epsg)
        return p.x, p.y

    # Les X/Y de Guyane ressemblent à du Lambert NC : seul le lieu obtenu tranche.
    assert deviner_epsg(*xy(-52.33, 4.93, 2972)) == 2972     # Cayenne
    assert deviner_epsg(*xy(166.45, -22.27, 3163)) == 3163   # Nouméa
    assert deviner_epsg(*xy(-0.58, 44.84, 2154)) == 2154     # Bordeaux
    # La Réunion et la Polynésie (UTM sud) tombent chacune dans l'emprise de l'autre : le
    # département de la donnée tranche, sans lui rien n'est deviné.
    assert deviner_epsg(*xy(55.45, -20.88, 2975)) is None
    assert deviner_epsg(*xy(55.45, -20.88, 2975), departement="974") == 2975
    assert deviner_epsg(*xy(-149.57, -17.54, 3297), departement="987") == 3297
    assert deviner_epsg(1, 1) is None


@pytest.mark.django_db
def test_une_commune_polynesienne_se_resout_sans_appel_reseau():
    with mock.patch("core.geo_lookup._fetch_json", side_effect=AssertionError("appel réseau")):
        mairie = Institution.objects.create(nom="Mairie de Nuku-Hiva essai", type=_type("MAIRIE"),
                                            commune_code="98731")
    commune = Commune.objects.get(code="98731")
    assert (commune.departement_code, commune.epci_code) == ("987", "PF-MQ")
    assert mairie.departement_code == "987"


def test_le_haut_commissariat_est_le_partenaire_en_polynesie():
    from core.diffusion_pcs import PARTENAIRES_DU_TERRITOIRE

    assert PARTENAIRES_DU_TERRITOIRE[("987", "prefecture")][0] == "haut_commissariat"
