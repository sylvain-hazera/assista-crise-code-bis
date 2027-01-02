"""Motif « Maison inondée », correction par la mairie, filtre et tableau CSV/PDF (02/01/2027)."""
import csv
import io

import pytest
from django.contrib.gis.geos import Point
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import (
    AdresseBAN, AuditLog, Commune, Information, InformationType, Institution, InstitutionType, Request, RequestType,
    RequestTypeBesoin, User,
)

pytestmark = pytest.mark.django_db
ICI, LOIN = "33333", "40999"
POINT = Point(-0.15, 44.60, srid=4326)


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def mairie():
    Commune.objects.get_or_create(code=ICI, defaults={"nom": "Essai-Ville", "departement_code": "33", "region_code": "75"})
    Commune.objects.get_or_create(code=LOIN, defaults={"nom": "Loin-Ville", "departement_code": "40", "region_code": "75"})
    genre, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie", "est_public": True})
    inst = Institution.objects.create(nom="Mairie d'Essai", type=genre, commune_code=ICI)
    return User.objects.create_user(username="m@essai.fr", email="m@essai.fr", password="x", type="AUT_LOCALE",
                                    institution=inst, first_name="Ada", last_name="Maire")


@pytest.fixture
def demande(request_type):
    def faire(commune=ICI, nom="Durand", **plus):
        champs = dict(title="Eau dans le salon", description="40 cm d'eau", location=POINT, commune_code=commune,
                      departement_code=commune[:2], first_name_request="Zoé", last_name_request=nom, email_request=f"{nom}@essai.fr",
                      phone_request="0601020304", request_type=request_type)
        return Request.objects.create(**{**champs, **plus})
    return faire


@pytest.fixture
def signalement():
    genre, _ = InformationType.objects.get_or_create(type="Autre")
    return Information.objects.create(title="Maison sous l'eau", location=POINT, commune_code=ICI, first_name_information="Paul",
                                      last_name_information="Abadie", email_information="p@essai.fr", phone_information="0611111111",
                                      information_type=genre)


def _inondee():
    return RequestType.objects.get(code="INOND")


def _poser(client, fiches, motif=None):
    return client.post("/api/demandes/changer-motif/", {"ids": [str(f.id) for f in fiches], "request_type": str((motif or _inondee()).id)},
                       format="json")


def _lignes(reponse):
    assert reponse.status_code == 200, getattr(reponse, "data", None)
    return list(csv.DictReader(io.StringIO(reponse.content.decode("utf-8-sig")), delimiter=";"))


def test_le_motif_est_au_premier_niveau_et_mene_au_besoin():
    motif = _inondee()
    assert (motif.type, motif.parent, motif.actif) == ("Maison inondée", None, True)
    assert RequestTypeBesoin.objects.get(request_type=motif).besoin.nom == "Maison inondée"


def test_le_motif_ouvre_la_liste_et_autre_la_ferme():
    RequestType.objects.get_or_create(type="Autre", defaults={"code": "AUTRE"})
    RequestType.objects.filter(type="Autre").update(code="AUTRE")
    racines = [t["type"] for t in APIClient().get("/api/types-demande/").data if not t["parent"]]
    assert racines[0] == "Maison inondée" and racines[-1] == "Autre"


def test_un_habitant_depose_et_la_mairie_filtre(mairie, demande):
    demande()
    r = APIClient().post("/api/demandes/", {
        "title": "Maison inondée", "first_name_request": "Zoé", "last_name_request": "Petit", "email_request": "z@essai.fr",
        "phone_request": "0601020304", "location": '{"type":"Point","coordinates":[-0.15,44.6]}', "commune_code": ICI,
        "request_type": str(_inondee().id)}, format="json")
    assert r.status_code == 201, r.data
    vues = _client(mairie).get("/api/demandes/", {"scope": "zone", "motif_demande": str(_inondee().id)}).data
    assert [str(f["id"]) for f in vues] == [str(r.data["id"])]
    assert (vues[0]["request_type_nom"], vues[0]["request_type_code"], vues[0]["beneficiaire"]) == ("Maison inondée", "INOND", "BIENS")


def test_la_mairie_corrige_le_motif(mairie, demande):
    a = demande(beneficiaire="ANIMAUX", categorie_animaux="EQUIDES")
    c = _client(mairie)
    assert _poser(c, [a]).data == {"modifiees": 1}
    assert _poser(c, [a]).data == {"modifiees": 0}
    a.refresh_from_db()
    assert (a.request_type.code, a.beneficiaire, a.categorie_animaux) == ("INOND", "BIENS", None)
    assert sum("Maison inondée" in (t.commentaire or "") for t in AuditLog.objects.filter(objet_id=str(a.id))) == 1


def test_ni_un_habitant_ni_une_autre_commune(mairie, demande):
    ici, loin = demande(), demande(commune=LOIN)
    habitant = User.objects.create_user(username="h@essai.fr", email="h@essai.fr", password="x")
    assert _poser(APIClient(), [ici]).status_code in (401, 403)
    assert _poser(_client(habitant), [ici]).status_code == 403
    assert _poser(_client(mairie), [ici, loin]).status_code == 403
    ici.refresh_from_db()
    assert ici.request_type.code != "INOND"                 # refusé en entier


def test_correction_invalide(mairie, demande):
    c, a = _client(mairie), demande()
    assert _poser(c, []).status_code == 400
    assert c.post("/api/demandes/changer-motif/", {"ids": ["x"], "request_type": "y"}, format="json").status_code == 400
    assert c.post("/api/demandes/changer-motif/", {"ids": [str(a.id)]}, format="json").status_code == 400


def test_le_csv_donne_de_quoi_joindre_et_s_y_rendre(mairie, demande, signalement):
    AdresseBAN.objects.create(ban_id="b1", commune_code=ICI, commune_nom="Essai-Ville", code_postal="33190", numero="12",
                              voie="Rue du Port", location=Point(-0.1501, 44.6001, srid=4326), modifie_le=timezone.now())
    a, _, loin = demande(title="=1+1"), demande(nom="AutreMotif"), demande(commune=LOIN, nom="Ailleurs")
    Request.objects.filter(pk=loin.pk).update(request_type=_inondee())
    c = _client(mairie)
    _poser(c, [a])
    reponse = c.get("/api/signalements/export/", {"scope": "zone", "genres": "Request", "motif_demande": str(_inondee().id)})
    assert "maison-inondee-" in reponse["Content-Disposition"]
    lignes = _lignes(reponse)
    assert [l["Nom"] for l in lignes] == ["Durand"]                # ni l'autre commune, ni l'autre motif
    l = lignes[0]
    assert (l["Prénom"], l["Téléphone"], l["Mail"], l["Commune"]) == ("Zoé", "0601020304", "Durand@essai.fr", Commune.objects.get(code=ICI).nom)
    assert l["Adresse (la plus proche du point)"].startswith("12 Rue du Port")
    assert l["Description"] == "'=1+1 — 40 cm d'eau" and l["Motif"] == "Maison inondée"
    tous = _lignes(c.get("/api/signalements/export/", {"scope": "zone", "tri": "nom", "sens": "asc"}))
    assert [x["Nom"] for x in tous] == ["Abadie", "AutreMotif", "Durand"]
    traces = AuditLog.objects.filter(action__code="EXPORT", exposition="EXPORT")
    assert {t.objet_type for t in traces} == {"Request", "Information"}


def test_le_pdf_sort_et_supporte_les_textes_longs_ou_piegeux(mairie, demande):
    for i in range(40):
        demande(nom=f"Nom{i}", description="<b> & eau dans la cave " * 60)
    reponse = _client(mairie).get("/api/signalements/export/", {"scope": "zone", "sortie": "pdf", "genres": "Request"})
    assert reponse.status_code == 200 and reponse.content.startswith(b"%PDF")


def test_export_refuse_a_un_habitant_et_parametres_verifies(mairie):
    habitant = User.objects.create_user(username="h2@essai.fr", email="h2@essai.fr", password="x")
    assert _client(habitant).get("/api/signalements/export/").status_code == 403
    assert APIClient().get("/api/signalements/export/").status_code in (401, 403)
    c = _client(mairie)
    assert c.get("/api/signalements/export/", {"sortie": "xls"}).status_code == 400
    assert c.get("/api/signalements/export/", {"genres": "Offer"}).status_code == 400
    assert c.get("/api/signalements/export/", {"genres": "Request", "motif_demande": "x"}).status_code == 400
