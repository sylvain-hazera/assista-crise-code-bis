"""Platexco : qui entre, ce que chacun voit, la double validation, les recapitulatifs."""
import datetime
import io

import pytest
from django.test import override_settings
from PIL import Image
from rest_framework.test import APIClient

from core.models import Commune, ContactInstitution, Crisis, Institution, InstitutionType
from platexco import compteurs
from platexco.models import Annonce, Echange, EtatAnnonce, EtatEchange, PhotoAnnonce, Referent

pytestmark = pytest.mark.django_db

COMMUNES = {
    # code: (nom, lat, lon, departement, region)
    "33243": ("Libourne", 44.915, -0.243, "33", "75"),
    "33063": ("Bordeaux", 44.837, -0.579, "33", "75"),
    "24999": ("Voisine-sur-Isle", 44.95, -0.10, "24", "75"),   # ~12 km de Libourne, en Dordogne
    "24322": ("Perigueux", 45.184, 0.721, "24", "75"),          # loin
    "59350": ("Lille", 50.63, 3.06, "59", "32"),
}


@pytest.fixture(autouse=True)
def communes(db):
    for code, (nom, lat, lon, dep, reg) in COMMUNES.items():
        Commune.objects.update_or_create(code=code, defaults=dict(
            nom=nom, centre_latitude=lat, centre_longitude=lon, departement_code=dep, region_code=reg))


@pytest.fixture
def types(db):
    mairie, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    asso, _ = InstitutionType.objects.get_or_create(code="association", defaults={"libelle": "Association"})
    cg, _ = InstitutionType.objects.get_or_create(code="cg", defaults={"libelle": "Conseil departemental"})
    return {"mairie": mairie, "asso": asso, "cg": cg}


def _collectivite(nom, code, type_):
    inst = Institution.objects.create(nom=nom, type=type_, commune_code=code)
    # Codes poses a la main : le test ne depend pas de la resolution du referentiel.
    nom_c, _, _, dep, reg = COMMUNES[code]
    Institution.objects.filter(pk=inst.pk).update(departement_code=dep, region_code=reg, commune_nom=nom_c)
    inst.refresh_from_db()
    return inst


compteur = iter(range(10_000))


def _agent(create_user, institution, principal=False, type_="AUT_LOCALE"):
    n = next(compteur)
    user = create_user(username=f"agent{n}@platexco.test", email=f"agent{n}@platexco.test", type=type_)
    ContactInstitution.objects.create(institution=institution, utilisateur=user, contact_principal=principal)
    user.refresh_from_db()
    user.institution = institution
    user.save()
    return user


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def monde(types, create_user):
    libourne = _collectivite("Mairie de Libourne", "33243", types["mairie"])
    bordeaux = _collectivite("Mairie de Bordeaux", "33063", types["mairie"])
    voisine = _collectivite("Mairie de Voisine-sur-Isle", "24999", types["mairie"])
    perigueux = _collectivite("Mairie de Perigueux", "24322", types["mairie"])
    lille = _collectivite("Mairie de Lille", "59350", types["mairie"])
    return {
        "libourne": libourne, "bordeaux": bordeaux, "voisine": voisine, "perigueux": perigueux, "lille": lille,
        "maire_libourne": _agent(create_user, libourne, principal=True),
        "agent_libourne": _agent(create_user, libourne),
        "maire_bordeaux": _agent(create_user, bordeaux, principal=True),
        "agent_bordeaux": _agent(create_user, bordeaux),
        "maire_voisine": _agent(create_user, voisine, principal=True),
        "maire_perigueux": _agent(create_user, perigueux, principal=True),
        "maire_lille": _agent(create_user, lille, principal=True),
    }


def _annonce(client, **kw):
    data = {"type": "PRET", "nature": "OBJET", "categorie": "ENGINS", "titre": "Tracteur avec epareuse",
            "description": "Disponible en semaine.", "etoiles": 5, "contact_nom": "Services techniques",
            "contact_telephone": "05 57 00 00 00", "publier": True}
    data.update(kw)
    r = client.post("/api/platexco/annonces/", data, format="json")
    assert r.status_code == 201, r.content
    return r.json()


def _titres(client, **params):
    r = client.get("/api/platexco/annonces/", params)
    assert r.status_code == 200, r.content
    return {a["titre"] for a in r.json()}


class TestAcces:
    def test_une_association_n_entre_pas(self, monde, types, create_user):
        asso = Institution.objects.create(nom="Les Amis du Patrimoine", type=types["asso"], commune_code="33243")
        membre = _agent(create_user, asso, type_="SECOURS")
        c = _client(membre)
        assert c.get("/api/platexco/moi/").json()["admis"] is False
        assert c.get("/api/platexco/annonces/").status_code == 403

    def test_un_agent_de_mairie_entre(self, monde):
        moi = _client(monde["agent_libourne"]).get("/api/platexco/moi/").json()
        assert moi["admis"] is True
        assert moi["collectivite"]["nom"] == "Mairie de Libourne"
        assert moi["est_referent"] is False

    def test_l_institution_active_ne_suffit_pas_sans_rattachement(self, monde, create_user):
        intrus = create_user(username="intrus@platexco.test", email="intrus@platexco.test", type="AUT_LOCALE")
        intrus.institution = monde["libourne"]
        intrus.save()
        assert _client(intrus).get("/api/platexco/moi/").json()["admis"] is False

    def test_un_conseil_departemental_entre(self, types, create_user):
        cd = _collectivite("Departement de la Gironde", "33063", types["cg"])
        agent = _agent(create_user, cd)
        assert _client(agent).get("/api/platexco/moi/").json()["admis"] is True


class TestVisibilite:
    def test_departement_et_voisins_proches_par_defaut(self, monde):
        _annonce(_client(monde["maire_bordeaux"]), titre="Barrieres Vauban")
        _annonce(_client(monde["maire_voisine"]), titre="Podium mobile")
        _annonce(_client(monde["maire_perigueux"]), titre="Broyeur de branches")
        _annonce(_client(monde["maire_lille"]), titre="Chapiteau")
        vus = _titres(_client(monde["agent_libourne"]))
        assert vus == {"Barrieres Vauban", "Podium mobile"}

    def test_elargir_a_la_region_puis_a_la_france(self, monde):
        _annonce(_client(monde["maire_perigueux"]), titre="Broyeur de branches")
        _annonce(_client(monde["maire_lille"]), titre="Chapiteau")
        c = _client(monde["agent_libourne"])
        assert _titres(c, portee="region") == {"Broyeur de branches"}
        assert _titres(c, portee="france") == {"Broyeur de branches", "Chapiteau"}

    @override_settings(PLATEXCO_RAYON_LIMITROPHE_KM=5)
    def test_le_rayon_se_regle(self, monde):
        _annonce(_client(monde["maire_voisine"]), titre="Podium mobile")
        assert _titres(_client(monde["agent_libourne"])) == set()

    def test_un_brouillon_reste_chez_soi(self, monde):
        a = _annonce(_client(monde["maire_bordeaux"]), titre="Panneaux 30", publier=False)
        assert a["etat"] == "BROUILLON"
        assert _titres(_client(monde["agent_libourne"])) == set()
        assert _client(monde["agent_libourne"]).get(f"/api/platexco/annonces/{a['id']}/").status_code == 404
        assert "Panneaux 30" in _titres(_client(monde["agent_bordeaux"]), mes="1")

    def test_distance_et_filtres(self, monde):
        _annonce(_client(monde["maire_bordeaux"]), titre="Panneau limite 30", etoiles=1, categorie="SIGNALISATION")
        _annonce(_client(monde["maire_bordeaux"]), titre="Tracteur", etoiles=5)
        c = _client(monde["agent_libourne"])
        assert _titres(c, etoiles_max=2) == {"Panneau limite 30"}
        assert _titres(c, categorie="SIGNALISATION") == {"Panneau limite 30"}
        assert _titres(c, q="tracteur") == {"Tracteur"}
        annonce = c.get("/api/platexco/annonces/").json()[0]
        assert 25 < annonce["distance_km"] < 35

    def test_recherche_texte_sans_injection(self, monde):
        """Le texte cherche reste du texte : ni guillemet, ni joker, ni SQL ne changent la requete."""
        _annonce(_client(monde["maire_bordeaux"]), titre="Tracteur")
        c = _client(monde["agent_libourne"])
        for q in ("' OR '1'='1", "x' OR 1=1 --", "%", "_", "'; SELECT pg_sleep(3); --", '") OR 1=1 --'):
            assert _titres(c, q=q) == set(), q

    def test_parametres_numeriques_invalides_400(self, monde):
        c = _client(monde["agent_libourne"])
        for params in ({"etoiles_max": "abc"}, {"etoiles_min": "1'"}, {"etoiles_max": "-1"},
                       {"distance_max": "nan"}, {"distance_max": "1e999"}, {"distance_max": "x"}):
            r = c.get("/api/platexco/annonces/", params)
            assert r.status_code == 400, (params, r.status_code)
        assert c.get("/api/platexco/annonces/", {"distance_max": ""}).status_code == 200

    def test_position_au_centre_de_la_commune(self, monde):
        """La carte place l'annonce au centre de la commune (referentiel public), [lon, lat]."""
        _annonce(_client(monde["maire_bordeaux"]), titre="Tracteur")
        c = _client(monde["agent_libourne"])
        lon, lat = c.get("/api/platexco/annonces/").json()[0]["position"]
        _, lat_b, lon_b, _, _ = COMMUNES[monde["bordeaux"].commune_code]
        assert (lat, lon) == (lat_b, lon_b)
        moi = c.get("/api/platexco/moi/").json()
        _, lat_l, lon_l, _, _ = COMMUNES[monde["libourne"].commune_code]
        assert moi["position"] == [lon_l, lat_l]

    def test_on_ne_modifie_pas_l_annonce_d_un_autre(self, monde):
        a = _annonce(_client(monde["maire_bordeaux"]))
        r = _client(monde["maire_libourne"]).patch(f"/api/platexco/annonces/{a['id']}/", {"titre": "X"}, format="json")
        assert r.status_code == 403

    def test_un_don_de_service_est_refuse(self, monde):
        r = _client(monde["maire_bordeaux"]).post("/api/platexco/annonces/", {
            "type": "DON", "nature": "SERVICE", "titre": "Balayage", "etoiles": 2}, format="json")
        assert r.status_code == 400


def _jpeg_avec_gps():
    image = Image.new("RGB", (2400, 1200), (230, 90, 20))
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (44.0, 55.0, 0.0)}   # GPSInfo
    exif[0x010F] = "Fabricant"
    tampon = io.BytesIO()
    image.save(tampon, "JPEG", exif=exif)
    tampon.seek(0)
    tampon.name = "photo.jpg"
    return tampon


class TestPhotos:
    def test_les_metadonnees_sont_retirees(self, monde, settings, tmp_path):
        settings.MEDIA_ROOT = str(tmp_path)
        c = _client(monde["maire_bordeaux"])
        a = _annonce(c)
        r = c.post(f"/api/platexco/annonces/{a['id']}/photos/", {"fichier": _jpeg_avec_gps()}, format="multipart")
        assert r.status_code == 201, r.content
        photo = PhotoAnnonce.objects.get(pk=r.json()["id"])
        with Image.open(photo.fichier.path) as stockee:
            assert not stockee.getexif()
            assert max(stockee.size) == 1600
        lecture = _client(monde["agent_libourne"]).get(r.json()["url"])
        assert lecture.status_code == 200
        assert lecture["Content-Type"] == "image/jpeg"

    def test_photo_d_un_brouillon_invisible_ailleurs(self, monde, settings, tmp_path):
        settings.MEDIA_ROOT = str(tmp_path)
        c = _client(monde["maire_bordeaux"])
        a = _annonce(c, publier=False)
        r = c.post(f"/api/platexco/annonces/{a['id']}/photos/", {"fichier": _jpeg_avec_gps()}, format="multipart")
        assert _client(monde["agent_libourne"]).get(r.json()["url"]).status_code == 404

    def test_un_fichier_qui_n_est_pas_une_image(self, monde, settings, tmp_path):
        settings.MEDIA_ROOT = str(tmp_path)
        c = _client(monde["maire_bordeaux"])
        a = _annonce(c)
        faux = io.BytesIO(b"%PDF-1.4 pas une image")
        faux.name = "photo.jpg"
        r = c.post(f"/api/platexco/annonces/{a['id']}/photos/", {"fichier": faux}, format="multipart")
        assert r.status_code == 400


class TestEchanges:
    def _proposer(self, monde, **kw):
        par = kw.pop("par", None) or monde["agent_libourne"]
        a = _annonce(_client(monde["maire_bordeaux"]), **kw.pop("annonce", {}))
        data = {"annonce_id": a["id"], "debut": "2026-11-03", "fin": "2026-11-04", "message": "Pour la fete."}
        data.update(kw)
        r = _client(par).post("/api/platexco/echanges/", data, format="json")
        assert r.status_code == 201, r.content
        return r.json()

    def test_notification_envoyee_par_la_boite_platexco(self, monde, settings, mailoutbox):
        settings.PLATEXCO_EMAIL_HOST_PASSWORD = "mot-de-passe-de-test"
        self._proposer(monde)
        assert mailoutbox, "le referent du fournisseur doit etre prevenu"
        assert mailoutbox[-1].from_email == settings.PLATEXCO_DEFAULT_FROM_EMAIL
        assert mailoutbox[-1].subject.startswith("[Platexco]")

    def test_sans_mot_de_passe_repli_sur_le_compte_assista_crise(self, monde, settings, mailoutbox):
        settings.PLATEXCO_EMAIL_HOST_PASSWORD = ""
        self._proposer(monde)
        assert mailoutbox
        assert mailoutbox[-1].from_email != settings.PLATEXCO_DEFAULT_FROM_EMAIL

    def test_double_validation(self, monde):
        e = self._proposer(monde)
        assert e["etat"] == "PROPOSE"
        assert e["fournisseur"]["nom"] == "Mairie de Bordeaux"
        assert e["beneficiaire"]["nom"] == "Mairie de Libourne"
        assert e["etoiles"] == 5
        # L'agent qui propose n'est pas referent : sa collectivite n'a pas encore valide.
        assert e["nous_avons_valide"] is False

        r = _client(monde["maire_libourne"]).post(f"/api/platexco/echanges/{e['id']}/valider/")
        assert r.status_code == 200 and r.json()["etat"] == "PROPOSE"
        assert _client(monde["maire_bordeaux"]).get("/api/platexco/moi/").json()["a_valider"] == 1

        r = _client(monde["maire_bordeaux"]).post(f"/api/platexco/echanges/{e['id']}/valider/")
        assert r.json()["etat"] == "VALIDE"
        assert r.json()["date_effet"] == "2026-11-03"

    def test_le_referent_qui_propose_valide_d_office(self, monde):
        e = self._proposer(monde, par=monde["maire_libourne"])
        assert e["nous_avons_valide"] is True

    def test_un_agent_non_referent_ne_valide_pas(self, monde):
        e = self._proposer(monde)
        r = _client(monde["agent_bordeaux"]).post(f"/api/platexco/echanges/{e['id']}/valider/")
        assert r.status_code == 403

    def test_un_referent_designe_remplace_le_contact_principal(self, monde):
        Referent.objects.create(institution=monde["bordeaux"], utilisateur=monde["agent_bordeaux"])
        e = self._proposer(monde)
        assert _client(monde["maire_bordeaux"]).post(f"/api/platexco/echanges/{e['id']}/valider/").status_code == 403
        assert _client(monde["agent_bordeaux"]).post(f"/api/platexco/echanges/{e['id']}/valider/").status_code == 200

    def test_le_contact_principal_designe_les_referents(self, monde):
        c = _client(monde["maire_bordeaux"])
        r = c.post("/api/platexco/referents/", {"utilisateur": str(monde["agent_bordeaux"].id), "referent": True}, format="json")
        assert r.status_code == 200
        assert r.json()["par_defaut"] is False
        refus = _client(monde["agent_bordeaux"]).post(
            "/api/platexco/referents/", {"utilisateur": str(monde["agent_bordeaux"].id), "referent": False}, format="json")
        assert refus.status_code == 403

    def test_refus_puis_plus_de_validation(self, monde):
        e = self._proposer(monde)
        r = _client(monde["maire_bordeaux"]).post(f"/api/platexco/echanges/{e['id']}/refuser/", {"motif": "Deja prete"}, format="json")
        assert r.json()["etat"] == "REFUSE"
        assert _client(monde["maire_libourne"]).post(f"/api/platexco/echanges/{e['id']}/valider/").status_code == 400

    def test_le_fournisseur_declare_l_echange_en_nommant_le_beneficiaire(self, monde):
        a = _annonce(_client(monde["maire_bordeaux"]), type="DON", titre="Tas de sable", etoiles=1, categorie="VOIRIE")
        r = _client(monde["maire_bordeaux"]).post("/api/platexco/echanges/", {
            "annonce_id": a["id"], "beneficiaire_id": str(monde["libourne"].id)}, format="json")
        assert r.status_code == 201, r.content
        assert r.json()["beneficiaire"]["nom"] == "Mairie de Libourne"

    def test_un_echange_exige_une_contrepartie(self, monde):
        a = _annonce(_client(monde["maire_bordeaux"]), type="ECHANGE", titre="Tables", etoiles=2, categorie="MOBILIER")
        c = _client(monde["agent_libourne"])
        assert c.post("/api/platexco/echanges/", {"annonce_id": a["id"]}, format="json").status_code == 400
        r = c.post("/api/platexco/echanges/", {"annonce_id": a["id"], "contrepartie": "Pret de la sono",
                                               "etoiles_contrepartie": 2}, format="json")
        assert r.status_code == 201

    def test_on_ne_voit_que_ses_echanges(self, monde):
        e = self._proposer(monde)
        assert _client(monde["maire_lille"]).get(f"/api/platexco/echanges/{e['id']}/").status_code == 404

    def test_documents(self, monde):
        for kw in ({}, {"annonce": {"nature": "SERVICE", "titre": "Fauchage avec agent"}},
                   {"annonce": {"type": "DON", "titre": "Panneau 30", "etoiles": 1}}):
            e = self._proposer(monde, **kw)
            r = _client(monde["agent_libourne"]).get(f"/api/platexco/echanges/{e['id']}/document/")
            assert r.status_code == 200
            assert r["Content-Type"] == "application/pdf"
            assert r.content[:4] == b"%PDF"


def _valide(fournisseur, beneficiaire, etoiles, date, type_="PRET", crise=None, contre=0):
    return Echange.objects.create(
        fournisseur=fournisseur, beneficiaire=beneficiaire, titre="x", type=type_, etoiles=etoiles,
        etoiles_contrepartie=contre, etat=EtatEchange.VALIDE, date_effet=date, crise=crise,
        contrepartie="retour" if contre else "")


class TestRecaps:
    def test_bornes(self):
        assert compteurs.bornes(2026, "T4") == (datetime.date(2026, 10, 1), datetime.date(2027, 1, 1))
        assert compteurs.bornes(2026, "S1") == (datetime.date(2026, 1, 1), datetime.date(2026, 7, 1))
        assert compteurs.bornes(2026, "T2") == (datetime.date(2026, 4, 1), datetime.date(2026, 7, 1))

    def test_fourni_recu_et_crise_a_part(self, monde):
        lib, bdx, voi = monde["libourne"], monde["bordeaux"], monde["voisine"]
        crise = Crisis.objects.create(name="Crue de la Dordogne", type="INONDATION", location="POINT (-0.24 44.92)")
        _valide(bdx, lib, 5, datetime.date(2026, 11, 3))                     # Libourne recoit 5
        _valide(lib, voi, 1, datetime.date(2026, 12, 1), type_="DON")        # Libourne fournit 1
        _valide(lib, bdx, 2, datetime.date(2026, 10, 9), type_="ECHANGE", contre=3)  # fournit 2, recoit 3
        _valide(voi, lib, 4, datetime.date(2026, 11, 20), crise=crise)       # crise : recoit 4
        _valide(bdx, lib, 3, datetime.date(2026, 2, 1))                      # autre trimestre
        Echange.objects.create(fournisseur=bdx, beneficiaire=lib, titre="en attente", type="PRET", etoiles=5)

        r = _client(monde["agent_libourne"]).get("/api/platexco/recap/", {"annee": 2026, "periode": "T4"}).json()
        assert r["quotidien"]["echanges"] == 3
        assert r["quotidien"]["etoiles_fournies"] == 3
        assert r["quotidien"]["etoiles_recues"] == 8
        assert r["quotidien"]["partenaires"] == 2
        assert r["crise"]["echanges"] == 1
        assert r["crise"]["etoiles_recues"] == 4
        assert "solde" not in r["quotidien"]

        annee = _client(monde["agent_libourne"]).get("/api/platexco/recap/", {"annee": 2026, "periode": "A"}).json()
        assert [t["quotidien"]["echanges"] for t in annee["trimestres"]] == [1, 0, 0, 3]

    def test_recap_pdf(self, monde):
        _valide(monde["bordeaux"], monde["libourne"], 5, datetime.date(2026, 11, 3))
        r = _client(monde["agent_libourne"]).get("/api/platexco/recap/pdf/", {"annee": 2026, "periode": "S2"})
        assert r.status_code == 200 and r.content[:4] == b"%PDF"

    def test_le_reseau_ne_nomme_personne(self, monde):
        _valide(monde["bordeaux"], monde["libourne"], 5, datetime.date(2026, 11, 3))
        r = _client(monde["agent_libourne"]).get("/api/platexco/reseau/", {"annee": 2026, "periode": "T4"})
        corps = r.content.decode()
        assert r.json()["quotidien"]["echanges"] == 1
        assert r.json()["collectivites_actives"] == 2
        assert "Bordeaux" not in corps and "Libourne" not in corps


class TestCrise:
    def test_entraide_des_voisins_pour_la_cellule_de_crise(self, monde):
        _annonce(_client(monde["maire_bordeaux"]), titre="Groupe electrogene", categorie="ENGINS")
        _annonce(_client(monde["maire_voisine"]), titre="Pompe de relevage", type="DON", etoiles=2)
        _annonce(_client(monde["maire_lille"]), titre="Chapiteau")
        crise = Crisis.objects.create(name="Crue a Libourne", type="INONDATION", location="POINT (-0.243 44.915)",
                                      zone_departements=["33"])
        r = _client(monde["maire_libourne"]).get("/api/platexco/entraide-crise/", {"crise": str(crise.id)})
        assert r.status_code == 200, r.content
        titres = [a["titre"] for a in r.json()]
        assert set(titres) == {"Groupe electrogene", "Pompe de relevage"}
        assert titres[0] == "Pompe de relevage"   # la plus proche d'abord

    def test_le_materiel_des_voisines_reste_visible_malgre_la_synthese(self, monde):
        """Decision du 12/12/2026 : une mairie ne voit plus le detail des communes voisines d'une
        crise (core/visibilite_communes.py), MAIS le materiel qu'elles mettent a disposition sur
        Platexco, avec le contact a appeler, reste visible : c'est fait pour etre demande."""
        from core.models import ImplicationInstitution, StatutImplication, TypeImplication
        _annonce(_client(monde["maire_bordeaux"]), titre="Groupe electrogene", contact_telephone="05 56 10 20 30")
        crise = Crisis.objects.create(name="Crue de la Dordogne", type="INONDATION", location="POINT (-0.243 44.915)",
                                      zone_communes=["33243", "33063"])
        ImplicationInstitution.objects.create(crise=crise, institution=monde["libourne"], actif=True,
                                              type_implication=TypeImplication.ACTEUR, statut=StatutImplication.VALIDEE)
        r = _client(monde["maire_libourne"]).get("/api/platexco/entraide-crise/", {"crise": str(crise.id)})
        assert r.status_code == 200, r.content
        annonce = next(a for a in r.json() if a["titre"] == "Groupe electrogene")
        assert annonce["contact_telephone"] == "05 56 10 20 30"
        assert annonce["institution"]["nom"] == "Mairie de Bordeaux"

    def test_un_echange_de_crise(self, monde):
        a = _annonce(_client(monde["maire_bordeaux"]), titre="Groupe electrogene")
        crise = Crisis.objects.create(name="Crue a Libourne", type="INONDATION", location="POINT (-0.243 44.915)")
        r = _client(monde["maire_libourne"]).post("/api/platexco/echanges/", {
            "annonce_id": a["id"], "crise_id": str(crise.id)}, format="json")
        assert r.status_code == 201
        assert r.json()["crise_nom"] == "Crue a Libourne"


class TestMobilisableEtLieuStockage:
    def test_filtre_mobilisable_en_crise(self, monde):
        c = _client(monde["maire_libourne"])
        _annonce(c, titre="Groupe electrogene", mobilisable_crise=True)
        _annonce(c, titre="Podium")
        assert _titres(c, mobilisable="1") == {"Groupe electrogene"}
        assert _titres(c) == {"Groupe electrogene", "Podium"}

    def test_creer_un_lieu_partage_avec_les_stocks(self, monde):
        from core.models import DepotStock
        c = _client(monde["maire_libourne"])
        r = c.post("/api/platexco/lieux-stockage/", {"nom": "Centre technique", "adresse": "2 rue des Ateliers",
                                                     "latitude": 44.91, "longitude": -0.24}, format="json")
        assert r.status_code == 201, r.content
        lieu = DepotStock.objects.get(pk=r.json()["id"])
        assert lieu.institution == monde["libourne"] and lieu.point is None
        assert (round(lieu.location.y, 2), round(lieu.location.x, 2)) == (44.91, -0.24)
        # Le meme lieu, vu depuis la gestion des stocks d'Assista-Crise.
        assert c.get("/api/stocks/depots/").status_code == 200
        assert [l["nom"] for l in c.get("/api/platexco/lieux-stockage/").json()] == ["Centre technique"]
        doublon = c.post("/api/platexco/lieux-stockage/", {"nom": "centre technique"}, format="json")
        assert doublon.status_code == 400

    def test_reutiliser_un_lieu_existant_adresse_privee(self, monde):
        from core.models import DepotStock
        a_libourne = _annonce(_client(monde["maire_libourne"]), titre="Sable")
        env = Annonce.objects.get(pk=a_libourne["id"]).environment
        lieu = DepotStock.objects.create(institution=monde["libourne"], environment=env, nom="Garage municipal",
                                         adresse="1 avenue de la Gare")
        c = _client(monde["maire_libourne"])
        a = _annonce(c, titre="Tracteur", lieu_stockage=str(lieu.id))
        assert a["lieu_stockage_nom"] == "Garage municipal"
        assert a["lieu_stockage_adresse"] == "1 avenue de la Gare"
        vu = _client(monde["maire_bordeaux"]).get(f"/api/platexco/annonces/{a['id']}/").json()
        assert vu["lieu_stockage_nom"] == "Garage municipal"
        assert vu["lieu_stockage_adresse"] is None

    def test_pas_le_lieu_d_une_autre_collectivite(self, monde):
        from core.models import DepotStock
        a = _annonce(_client(monde["maire_bordeaux"]), titre="Barrieres")
        env = Annonce.objects.get(pk=a["id"]).environment
        lieu = DepotStock.objects.create(institution=monde["bordeaux"], environment=env, nom="Depot Bordeaux")
        r = _client(monde["maire_libourne"]).post("/api/platexco/annonces/", {
            "type": "PRET", "titre": "Tracteur", "etoiles": 3, "lieu_stockage": str(lieu.id)}, format="json")
        assert r.status_code == 400
        assert "lieu_stockage" in r.json()


class TestContacts:
    def test_annuaire_de_la_collectivite(self, monde):
        c = _client(monde["maire_libourne"])
        r = c.get("/api/platexco/contacts/")
        assert r.status_code == 200
        ids = {x["id"] for x in r.json()}
        assert ids == {str(monde["maire_libourne"].id), str(monde["agent_libourne"].id)}

    def test_choisir_un_contact_recopie_sa_fiche(self, monde):
        from core.models import ContactInstitution
        agent = monde["agent_libourne"]
        agent.first_name, agent.last_name, agent.phone_number = "Jeanne", "Martin", "0557000001"
        agent.save()
        ContactInstitution.objects.filter(utilisateur=agent).update(fonction="Chef du centre technique")
        a = _annonce(_client(monde["maire_libourne"]), titre="Tracteur", contact=str(agent.id),
                     contact_nom="", contact_telephone="")
        assert a["contact"] == str(agent.id)
        assert "Martin" in a["contact_nom"] and "Jeanne" in a["contact_nom"]
        assert a["contact_fonction"] == "Chef du centre technique"
        assert a["contact_telephone"].replace(" ", "").endswith("557000001")
        assert a["contact_email"] == agent.email

    def test_pas_un_contact_d_une_autre_collectivite(self, monde):
        r = _client(monde["maire_libourne"]).post("/api/platexco/annonces/", {
            "type": "PRET", "titre": "Tracteur", "etoiles": 3,
            "contact": str(monde["agent_bordeaux"].id)}, format="json")
        assert r.status_code == 400 and "contact" in r.json()

    def test_nouveau_contact_cree_dans_assista_crise_et_invite(self, monde, settings, mailoutbox):
        from core.models import ContactInstitution, User
        settings.PLATEXCO_EMAIL_HOST_PASSWORD = "mot-de-passe-de-test"
        c = _client(monde["maire_libourne"])
        r = c.post("/api/platexco/contacts/", {"prenom": "Paul", "nom": "Durand", "fonction": "Magasinier",
                                               "telephone": "0557000002", "email": "Paul.Durand@libourne.test"},
                   format="json")
        assert r.status_code == 201, r.content
        u = User.objects.get(pk=r.json()["id"])
        assert (u.first_name, u.last_name, u.email, u.is_active) == ("Paul", "Durand", "paul.durand@libourne.test", False)
        lien = ContactInstitution.objects.get(utilisateur=u, institution=monde["libourne"])
        assert lien.fonction == "Magasinier" and lien.actif
        mail = mailoutbox[-1]
        assert mail.to == ["paul.durand@libourne.test"]
        assert mail.from_email == settings.PLATEXCO_DEFAULT_FROM_EMAIL
        assert "Platexco" in mail.body and "Assista-Crise" in mail.body
        assert "/activate-account/" in mail.body or "activ" in mail.body.lower()
        # Le meme contact, deja dans l'annuaire : rendu tel quel, sans nouvel e-mail.
        n = len(mailoutbox)
        r2 = c.post("/api/platexco/contacts/", {"prenom": "Paul", "nom": "Durand", "email": "paul.durand@libourne.test"},
                    format="json")
        assert r2.status_code == 200 and len(mailoutbox) == n

    def test_nouveau_contact_exige_prenom_nom_email(self, monde):
        c = _client(monde["maire_libourne"])
        assert c.post("/api/platexco/contacts/", {"nom": "Durand", "email": "p@x.test"}, format="json").status_code == 400
        assert c.post("/api/platexco/contacts/", {"prenom": "Paul", "nom": "Durand"}, format="json").status_code == 400


class TestCompteDemo:
    def _demo(self, monde, create_user):
        from core.models import UserRole
        u = _agent(create_user, monde["voisine"])
        u.type, u.demo_role = UserRole.SIMPLE_USER, UserRole.LOCAL_AUTHORITY
        u.save()
        return u

    def test_n_entre_qu_en_demonstration(self, monde, create_user):
        c = _client(self._demo(monde, create_user))
        moi = c.get("/api/platexco/moi/").json()
        assert moi["admis"] is False and moi["demo_seulement"] is True
        assert c.get("/api/platexco/annonces/").status_code == 403
        demo = c.get("/api/platexco/moi/", HTTP_X_ENVIRONMENT="DEMO").json()
        assert demo["admis"] is True and demo["zone"] == "DEMO"

    def test_ses_annonces_restent_invisibles_en_production(self, monde, create_user):
        c = _client(self._demo(monde, create_user))
        r = c.post("/api/platexco/annonces/", {"type": "PRET", "titre": "Annonce fictive", "etoiles": 2,
                                               "publier": True}, format="json", HTTP_X_ENVIRONMENT="DEMO")
        assert r.status_code == 201, r.content
        assert "Annonce fictive" not in _titres(_client(monde["maire_libourne"]), portee="france")
        vu_en_demo = c.get("/api/platexco/annonces/", {"portee": "france"}, HTTP_X_ENVIRONMENT="DEMO").json()
        assert [a["titre"] for a in vu_en_demo] == ["Annonce fictive"]
