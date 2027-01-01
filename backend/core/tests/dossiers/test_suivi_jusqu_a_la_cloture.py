"""Un dossier jusqu'à sa clôture : l'habitant, l'équipe et la mairie sont tenus au courant (31/12/2026)."""
import pytest
from django.contrib.gis.geos import Point
from rest_framework.test import APIClient

from core.models import (
    ContactInstitution, Crisis, Document, Dossier, DossierParticipant, ImplicationInstitution, Institution,
    InstitutionType, Notification, NotificationApplication, Offer, OfferType, Request, RequestType, Team, User,
)

PROD = {"HTTP_X_ENVIRONMENT": "PROD"}


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _compte(nom, type_compte="UTIL_SIMPLE"):
    return User.objects.create_user(username=f"{nom}@suivi.test", email=f"{nom}@suivi.test", password="x", type=type_compte)


def _recues(personne, debut):
    return [n for n in Notification.objects.filter(utilisateur=personne) if n.titre.startswith(debut)]


@pytest.fixture
def monde(db):
    t, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie", "est_public": True})
    mairie = Institution.objects.create(nom="Mairie", type=t, commune_code="33318", departement_code="33")
    maire, chef, membre, habitant = _compte("maire", "AUT_LOCALE"), _compte("chef"), _compte("membre"), _compte("habitant")
    ContactInstitution.objects.create(institution=mairie, utilisateur=maire, actif=True)
    crise = Crisis.objects.create(name="Crue", type="INONDATION", location=Point(-0.63, 44.8, srid=4326),
                                  zone_communes=["33318"])
    ImplicationInstitution.objects.create(crise=crise, institution=mairie, type_implication="ACTEUR", statut="VALIDEE",
                                          responsable=maire, actif=True)
    equipe = Team.objects.create(name="Pompage", institution=mairie, leader=chef)
    equipe.members.add(membre)
    demande = Request.objects.create(title="Cave", crisis=crise, author=habitant,
                                     request_type=RequestType.objects.get_or_create(type="Pompage")[0],
                                     location=Point(-0.63, 44.8, srid=4326),
                                     commune_code="33318", first_name_request="Jeanne", last_name_request="Martin",
                                     email_request="habitant@suivi.test", phone_request="0600000000")
    dossier = Dossier.objects.create(crise=crise, demande=demande, equipe=equipe, statut="AFFECTE", titre="Cave", numero="D-1")
    return dict(maire=maire, chef=chef, membre=membre, habitant=habitant, dossier=dossier, demande=demande, crise=crise)


def _statut(objet, champ="statut"):
    objet.refresh_from_db()
    return getattr(objet, champ)


def test_du_terrain_a_la_cloture(monde):
    d, demande = monde["dossier"], monde["demande"]
    assert _statut(demande, "status") == "EN_COURS"
    chef, maire = _client(monde["chef"]), _client(monde["maire"])
    for _ in range(2):   # double appui
        assert chef.post(f"/api/dossiers/{d.id}/definir-statut/", {"statut": "EN_COURS"}, format="json", **PROD).status_code == 200
    assert len(_recues(monde["maire"], "Dossier D-1 en cours")) == 1

    assert _client(monde["membre"]).post(f"/api/dossiers/{d.id}/terminer-terrain/", {}, format="json", **PROD).status_code in (403, 404)
    for _ in range(2):
        r = chef.post(f"/api/dossiers/{d.id}/terminer-terrain/", {}, format="json", **PROD)
        assert r.status_code == 200, r.data
    assert _statut(d) == "RESOLU" and _statut(demande, "status") == "EN_COURS"
    assert len(_recues(monde["maire"], "Dossier D-1 terminé sur le terrain")) == 1
    assert not _recues(monde["habitant"], "Votre demande")
    assert chef.post(f"/api/dossiers/{d.id}/cloturer/", {}, format="json", **PROD).status_code == 403

    for _ in range(2):
        assert maire.post(f"/api/dossiers/{d.id}/cloturer/", {}, format="json", **PROD).status_code == 200
    assert _statut(d) == "CLOTURE" and _statut(demande, "status") == "TRAITEE"
    recue, = _recues(monde["habitant"], "Votre demande est traitée")
    assert recue.lien == f"/dossier-suivi/{d.id}"
    for personne in (monde["chef"], monde["membre"]):
        n, = _recues(personne, "Dossier D-1 ")
        assert "Martin" not in n.message
    # Rouvert par la régulation : l'habitant revoit « en cours ».
    maire.post(f"/api/dossiers/{d.id}/definir-statut/", {"statut": "EN_COURS"}, format="json", **PROD)
    assert _statut(demande, "status") == "EN_COURS"


def test_une_nouvelle_photo_dit_son_dossier(monde, tmp_path, settings):
    import io

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image
    settings.MEDIA_ROOT = str(tmp_path)
    DossierParticipant.objects.create(dossier=monde["dossier"], utilisateur=monde["chef"], role="EQUIPE")
    DossierParticipant.objects.create(dossier=monde["dossier"], utilisateur=monde["membre"], role="EQUIPE")
    octets = io.BytesIO()
    Image.new("RGB", (8, 8)).save(octets, "JPEG")
    r = _client(monde["chef"]).post("/api/documents/", {
        "dossier": str(monde["dossier"].id),
        "fichier": SimpleUploadedFile("p.jpg", octets.getvalue(), content_type="image/jpeg")}, format="multipart", **PROD)
    assert r.status_code == 201, r.data
    assert Document.objects.count() == 1
    n, = _recues(monde["membre"], "Nouvelle photo")
    assert "D-1" in n.message


def test_le_telephone_montre_les_nouvelles_d_equipe(monde, rf):
    """Constat : ces notifications n'étaient déposées que sur le site."""
    from core.models import AppareilMobile
    from core.views_equipes_outils import _notifier_membres_equipe
    AppareilMobile.objects.create(utilisateur=monde["membre"], plateforme="ANDROID", installation="essai-1")
    requete = rf.post("/", **PROD)
    requete.user = monde["maire"]
    _notifier_membres_equipe(requete, monde["dossier"].equipe, "Nouvelle mission", "Pompage")
    assert NotificationApplication.objects.filter(utilisateur=monde["membre"]).count() == 1
    assert _recues(monde["chef"], "Nouvelle mission")


def _deposer_offre(monde, **plus):
    genre, _ = OfferType.objects.get_or_create(type="Materiel (essai)")
    r = _client(monde["habitant"]).post("/api/offres/", {
        "title": "Pompe de Jeanne", "offer_type": str(genre.id), "crisis": str(monde["crise"].id), "commune_code": "33318",
        "location": '{"type":"Point","coordinates":[-0.63,44.8]}', "first_name_offer": "Jeanne",
        "last_name_offer": "Martin", "email_offer": "habitant@suivi.test", "phone_offer": "0600000000", **plus},
        format="json", **PROD)
    assert r.status_code == 201, r.data
    return Offer.objects.get(pk=r.data["id"])


def test_les_offres_arrivent_a_la_mairie_sans_l_inonder(monde):
    for _ in range(3):
        _deposer_offre(monde)
    n, = [n for n in Notification.objects.filter(utilisateur=monde["maire"]) if "offre" in n.titre.lower()]
    assert n.titre == "3 nouvelles offres d'aide" and not n.lu
    assert "Martin" not in n.message and "Jeanne" not in n.message


def test_offre_sur_une_crise_d_essai_marquee(monde):
    monde["crise"].essai = True
    monde["crise"].save()
    _deposer_offre(monde)
    assert any("EXERCICE" in n.titre and "offre" in n.titre.lower()
               for n in Notification.objects.filter(utilisateur=monde["maire"]))
