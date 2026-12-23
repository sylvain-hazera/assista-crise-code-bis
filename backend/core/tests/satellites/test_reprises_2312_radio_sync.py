"""Relecture du 22/12/2026, zone radio-sync : corrections du 23/12/2026 sur la synchronisation
entre un satellite et le central (rejeu, faux conflits, paquets, photos, périmètre, zone)."""
import datetime
import hashlib
import io
import uuid

import pytest
from django.apps import apps as django_apps
from django.contrib.gis.geos import Point
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core import sync_pieces
from core.models import (
    CompagnonMeshtastic, Crisis, Document, Dossier, EtatEvenementSynchronisation, EvenementSynchronisation,
    Habitation, ImplicationInstitution, Information, InformationType, Institution, InstitutionType,
    MessageMeshtasticLog, PieceEnvoyee, Satellite, StatutEnrolementSatellite, User,
)


@pytest.fixture
def mairie(db):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    return Institution.objects.create(nom="Mairie Reprise", type=itype, commune_code="38185")


@pytest.fixture
def satellite(create_user, mairie):
    compte = create_user(username="sat-reprise@service.fr", email="sat-reprise@service.fr",
                         type="UTIL_SIMPLE", institution=mairie)
    return Satellite.objects.create(institution=mairie, nom="Sat Reprise", profil="FULL",
                                    statut_enrolement=StatutEnrolementSatellite.APPROUVE, compte_service=compte)


@pytest.fixture
def service(satellite):
    client = APIClient()
    client.force_authenticate(user=satellite.compte_service)
    return client


@pytest.fixture
def crise(db):
    return Crisis.objects.create(name="Crue Reprise", type="INONDATION", location=Point(5.72, 45.18, srid=4326),
                                 zone_communes=["38185"])


def _synchroniser(service, satellite, *evenements):
    r = service.post(reverse("satellite-synchroniser", args=[satellite.id]), {"evenements": list(evenements)}, format="json")
    assert r.status_code == 200, r.data
    return r.data["resultats"]


def _jpeg():
    from PIL import Image
    tampon = io.BytesIO()
    Image.new("RGB", (4, 4), (10, 200, 10)).save(tampon, format="PNG")
    return tampon.getvalue()


@pytest.mark.django_db
class TestCentralRejeuEtVersion:
    def test_applique_rend_le_modifie_le_du_central(self, service, satellite, crise):
        dossier = Dossier.objects.create(numero="DOS-R-1", crise=crise, titre="t", description="d")
        [res] = _synchroniser(service, satellite, {
            "id": "e1", "modele": "Dossier", "objet_id": str(dossier.id), "action": "MODIFICATION",
            "payload": {"statut": "EN_COURS"}, "version_de_base": dossier.modifie_le.isoformat()})
        dossier.refresh_from_db()
        assert res["resultat"] == "applique" and res["modifie_le"] == dossier.modifie_le.isoformat()

    def test_un_rejeu_deja_applique_n_est_pas_un_conflit(self, service, satellite, crise):
        dossier = Dossier.objects.create(numero="DOS-R-2", crise=crise, titre="t", description="d")
        evenement = {"id": "e2", "modele": "Dossier", "objet_id": str(dossier.id), "action": "MODIFICATION",
                     "payload": {"statut": "EN_COURS"}, "version_de_base": dossier.modifie_le.isoformat()}
        assert _synchroniser(service, satellite, evenement)[0]["resultat"] == "applique"
        # La réponse s'est perdue : le satellite renvoie le même événement, version d'avant.
        [res] = _synchroniser(service, satellite, evenement)
        assert res["resultat"] == "deja_applique"
        assert not django_apps.get_model("core", "ConflitSynchronisation").objects.exists()

    def test_un_exercice_reste_un_exercice(self, service, satellite, crise):
        objet_id = uuid.uuid4()
        [res] = _synchroniser(service, satellite, {
            "id": "e3", "modele": "Dossier", "objet_id": str(objet_id), "action": "CREATION", "environment": "DEMO",
            "payload": {"numero": "DOS-R-3", "crise_id": str(crise.id), "titre": "exercice", "description": "x"},
            "version_de_base": None})
        assert res["resultat"] == "applique", res
        assert Dossier._base_manager.get(pk=objet_id).environment == "DEMO"


@pytest.mark.django_db
class TestPerimetre:
    def test_une_implication_non_acceptee_n_ouvre_pas_l_ecriture(self, satellite, db):
        from core.sync_pieces import dans_le_perimetre
        ailleurs = Crisis.objects.create(name="Ailleurs", type="INONDATION", location=Point(2.3, 48.8, srid=4326),
                                         zone_communes=["75056"])
        implication = ImplicationInstitution.objects.create(crise=ailleurs, institution=satellite.institution,
                                                            type_implication="ACTEUR", statut="EN_ATTENTE")
        assert not dans_le_perimetre(satellite, crise=ailleurs.id)
        implication.statut = "VALIDEE"
        implication.save()
        satellite.__dict__.pop("_crises_du_perimetre", None)
        assert dans_le_perimetre(satellite, crise=ailleurs.id)

    def test_la_crise_ne_suffit_plus_pour_une_autre_commune(self, satellite):
        from core.sync_pieces import dans_le_perimetre
        large = Crisis.objects.create(name="Large", type="INONDATION", location=Point(5.72, 45.18, srid=4326),
                                      zone_communes=["38185", "38421"])
        assert dans_le_perimetre(satellite, crise=large.id, commune="38185")
        assert not dans_le_perimetre(satellite, crise=large.id, commune="38421")

    def test_la_descente_ne_sert_pas_les_biens_des_autres_communes(self, service, satellite):
        large = Crisis.objects.create(name="Large 2", type="INONDATION", location=Point(5.72, 45.18, srid=4326),
                                      zone_communes=["38185", "38421"])
        chez_lui = Habitation.objects.create(crise=large, adresse="1 rue A", commune_code="38185",
                                             location=Point(5.72, 45.18, srid=4326))
        Habitation.objects.create(crise=large, adresse="2 rue B", commune_code="38421",
                                  location=Point(5.75, 45.2, srid=4326))
        r = service.get(reverse("satellite-donnees", args=[satellite.id]))
        assert r.status_code == 200, r.data
        assert [h["id"] for h in r.data["habitations"]] == [str(chez_lui.id)]


@pytest.mark.django_db
class TestPhotos:
    def test_un_fichier_qui_n_est_pas_une_image_est_refuse(self, service, satellite, crise):
        bien = Habitation.objects.create(crise=crise, adresse="1 rue A", commune_code="38185",
                                         location=Point(5.72, 45.18, srid=4326))
        contenu = b"<html><script>alert(1)</script></html>"
        r = service.post(f"/api/satellites/{satellite.id}/pieces/", {
            "id": str(uuid.uuid4()), "sha256": hashlib.sha256(contenu).hexdigest(), "habitation": str(bien.id),
            "fichier": io.BytesIO(contenu)}, format="multipart")
        assert r.status_code == 400

    def test_l_extension_suit_le_format_detecte(self, service, satellite, crise):
        bien = Habitation.objects.create(crise=crise, adresse="1 rue A", commune_code="38185",
                                         location=Point(5.72, 45.18, srid=4326))
        contenu = _jpeg()
        fichier = io.BytesIO(contenu)
        fichier.name = "piege.html"
        identifiant = uuid.uuid4()
        r = service.post(f"/api/satellites/{satellite.id}/pieces/", {
            "id": str(identifiant), "sha256": hashlib.sha256(contenu).hexdigest(), "habitation": str(bien.id),
            "fichier": fichier}, format="multipart")
        assert r.status_code == 201, r.data
        assert Document.objects.get(pk=identifiant).fichier.name.endswith(".png")

    def _photos(self, crise, n):
        bien = Habitation.objects.create(crise=crise, adresse="1 rue A", commune_code="38185",
                                         location=Point(5.72, 45.18, srid=4326))
        documents = []
        for i in range(n):
            d = Document(habitation=bien, sha256=f"{i:064d}")
            d.fichier.save(f"p{i}.jpg", ContentFile(b"x"), save=False)
            d.save()
            documents.append(d)
        return documents

    def test_un_refus_motive_ne_bloque_plus_les_suivantes(self, crise):
        sync_pieces._ECHECS.clear()
        premiere, seconde = self._photos(crise, 2)
        vus = []

        def poster(donnees, fichiers):
            vus.append(donnees["id"])
            if donnees["id"] == str(premiere.id):
                return 403, {"error": "hors périmètre"}
            return 201, {}

        sync_pieces.envoyer(poster)
        assert PieceEnvoyee.objects.filter(document_id=premiere.id).exists()   # écartée
        assert PieceEnvoyee.objects.filter(document_id=seconde.id).exists()

    def test_une_piece_en_echec_passe_derriere_les_autres(self, crise, monkeypatch):
        sync_pieces._ECHECS.clear()
        monkeypatch.setattr(sync_pieces, "PIECES_PAR_PASSAGE", 1)
        premiere, seconde = self._photos(crise, 2)
        vus = []

        def poster(donnees, fichiers):
            vus.append(donnees["id"])
            return (502, {}) if donnees["id"] == str(premiere.id) else (201, {})

        sync_pieces.envoyer(poster)
        sync_pieces.envoyer(poster)
        assert vus == [str(premiere.id), str(seconde.id)]
        sync_pieces._ECHECS.clear()


class _Reponse:
    def __init__(self, data, code=200):
        self._data, self.status_code, self.content = data, code, b"x"

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self._data


@pytest.mark.django_db
class TestCommandeSortante:
    @pytest.fixture(autouse=True)
    def _config(self, settings):
        settings.SATELLITE_CENTRAL_URL = "https://central.example"
        settings.SATELLITE_ID = "sat-1"
        settings.SATELLITE_EMAIL = "sat@example.com"
        settings.SATELLITE_PASSWORD = "secret"

    def test_par_paquets_et_arret_au_premier_echec(self, monkeypatch, crise):
        from core.management.commands import synchroniser_sortant as module
        dossier = Dossier.objects.create(numero="DOS-P", crise=crise, titre="t", description="d")
        for _ in range(module.EVENEMENTS_PAR_ENVOI + 5):
            EvenementSynchronisation.objects.create(modele="DossierCommentaire", objet_id=uuid.uuid4(), action="CREATION",
                                                    payload={"dossier_id": str(dossier.id), "commentaire": "x"})
        envois = []

        def fake_post(url, **kwargs):
            if url.endswith("/token/"):
                return _Reponse({"access": "j"})
            envois.append(len(kwargs["json"]["evenements"]))
            return _Reponse({}, code=403)

        monkeypatch.setattr(module.requests, "post", fake_post)
        call_command("synchroniser_sortant")
        assert envois == [module.EVENEMENTS_PAR_ENVOI]   # le second paquet attend le passage suivant

    def test_la_version_du_central_est_posee_en_local(self, monkeypatch, crise):
        from core.management.commands import synchroniser_sortant as module
        dossier = Dossier.objects.create(numero="DOS-V", crise=crise, titre="t", description="d")
        evenement = EvenementSynchronisation.objects.create(modele="Dossier", objet_id=dossier.id, action="MODIFICATION",
                                                            payload={"statut": "EN_COURS"})
        suivant = EvenementSynchronisation.objects.create(modele="Dossier", objet_id=dossier.id, action="MODIFICATION",
                                                          payload={"statut": "CLOS"})
        central = timezone.now() + datetime.timedelta(minutes=7)

        def fake_post(url, **kwargs):
            if url.endswith("/token/"):
                return _Reponse({"access": "j"})
            return _Reponse({"resultats": [{"id": str(evenement.id), "resultat": "applique", "modifie_le": central.isoformat()},
                                           {"id": str(suivant.id), "resultat": "erreur", "detail": "x"}]})

        monkeypatch.setattr(module.requests, "post", fake_post)
        call_command("synchroniser_sortant")
        dossier.refresh_from_db()
        suivant.refresh_from_db()
        assert dossier.modifie_le == central
        assert suivant.version_de_base == central

    def test_l_etat_d_emission_local_part_avec_le_message(self, monkeypatch, satellite):
        from core.management.commands import synchroniser_sortant as module
        radio = CompagnonMeshtastic.objects.create(nom="R", node_num=880001, institution=satellite.institution, satellite=satellite)
        emis = MessageMeshtasticLog.objects.create(compagnon=radio, direction="SORTANT", contact_node_num=4242, contenu="émis hors ligne")
        attend = MessageMeshtasticLog.objects.create(compagnon=radio, direction="SORTANT", contact_node_num=4242, contenu="pas encore")
        ev_emis = EvenementSynchronisation.objects.create(modele="MessageMeshtasticLog", objet_id=emis.id, action="CREATION",
                                                          payload={"statut": "EN_ATTENTE", "contenu": "émis hors ligne", "direction": "SORTANT"})
        ev_attend = EvenementSynchronisation.objects.create(modele="MessageMeshtasticLog", objet_id=attend.id, action="CREATION",
                                                            payload={"statut": "EN_ATTENTE", "contenu": "pas encore", "direction": "SORTANT"})
        MessageMeshtasticLog.objects.filter(pk=emis.pk).update(statut="ENVOYE")   # le pont local l'a émis
        envoyes = {}

        def fake_post(url, **kwargs):
            if url.endswith("/token/"):
                return _Reponse({"access": "j"})
            for e in kwargs["json"]["evenements"]:
                envoyes[e["objet_id"]] = e["payload"]["statut"]
            return _Reponse({"resultats": [{"id": str(ev_emis.id), "resultat": "applique"},
                                           {"id": str(ev_attend.id), "resultat": "applique"}]})

        monkeypatch.setattr(module.requests, "post", fake_post)
        call_command("synchroniser_sortant")
        assert envoyes == {str(emis.id): "ENVOYE", str(attend.id): "EN_ATTENTE"}
        # Remis au central, qui l'émettra : la copie locale ne repartira pas à la coupure suivante.
        attend.refresh_from_db()
        assert attend.statut == "ENVOYE"
        assert EvenementSynchronisation.objects.get(pk=ev_attend.pk).etat == EtatEvenementSynchronisation.SYNCHRONISE


@pytest.mark.django_db
class TestCopiesLocalesDuCentral:
    def test_une_copie_que_le_central_ne_propose_plus_est_eteinte(self, satellite):
        from core.management.commands.synchroniser_mesh import Command
        radio = CompagnonMeshtastic.objects.create(nom="R", node_num=880002, institution=satellite.institution, satellite=satellite)
        copie = MessageMeshtasticLog.objects.create(compagnon=radio, direction="SORTANT", contact_node_num=4242, contenu="du central")
        tape_ici = MessageMeshtasticLog.objects.create(compagnon=radio, direction="SORTANT", contact_node_num=4242, contenu="tapé ici")
        EvenementSynchronisation.objects.create(modele="MessageMeshtasticLog", objet_id=tape_ici.id, action="CREATION", payload={})
        encore = MessageMeshtasticLog.objects.create(compagnon=radio, direction="SORTANT", contact_node_num=4242, contenu="encore proposé")
        Command._eteindre_copies_parties_ailleurs({"messages": [{"modele": "MessageMeshtasticLog", "id": str(encore.id)}]})
        copie.refresh_from_db(); tape_ici.refresh_from_db(); encore.refresh_from_db()
        assert copie.statut == "ENVOYE"
        assert tape_ici.statut == "EN_ATTENTE" and encore.statut == "EN_ATTENTE"


@pytest.mark.django_db
class TestSignalementRecuDuCentral:
    def test_pas_de_second_marqueur_sur_le_satellite(self, crise, monkeypatch, django_capture_on_commit_callbacks, settings):
        from core import marqueurs_terrain
        from core.sync_outbox import appliquer_payload_pull, construire_payload_pull
        settings.INSTANCE_SATELLITE_LOCALE = True
        appels = []
        monkeypatch.setattr(marqueurs_terrain, "signalement_en_marqueur", lambda info: appels.append(info.id))
        itype, _ = InformationType.objects.get_or_create(type="Reprise radio-sync")
        with django_capture_on_commit_callbacks(execute=True):
            info = Information.objects.create(
                title="Arbre tombé", information_type=itype, crisis=crise, first_name_information="A",
                last_name_information="B", email_information="a@b.fr", phone_information="0600000000",
                location=Point(5.72, 45.18, srid=4326), commune_code="38185")
        assert appels == [info.id]          # dépôt local : le marqueur est posé
        payload = construire_payload_pull(info, "Information")
        Information.objects.filter(pk=info.pk).delete()
        appels.clear()
        with django_capture_on_commit_callbacks(execute=True):
            appliquer_payload_pull(django_apps.get_model, Information, "Information", payload)
        assert appels == []                 # reçu du central : rien de plus


@pytest.mark.django_db
class TestCandidatureDepuisLeSatellite:
    def test_un_compte_desactive_n_est_pas_reactive(self, create_user):
        from core.models import CandidatureAssociation, ContactInstitution
        from core.tests.satellites import test_satellite_comptes as base
        itype, _ = InstitutionType.objects.get_or_create(code="TEST_TYPE_SAT_COMPTES", defaults={"libelle": "Test"})
        asso = Institution.objects.create(nom="Asso Reprise", type=itype)
        satellite, service, maire = base._satellite_valide(create_user, asso)
        ContactInstitution.objects.filter(utilisateur=maire).update(membre_bureau=True)
        ancien = create_user(username="ancien@exemple.fr", email="ancien@exemple.fr", type="SECOURS")
        User.objects.filter(pk=ancien.pk).update(is_active=False, enabled=False, last_login=timezone.now())
        c = CandidatureAssociation.objects.create(institution=asso, utilisateur=ancien)
        r = service.post(reverse("satellite-synchroniser", args=[satellite.id]), {"evenements": [{
            "id": "evt", "modele": "CandidatureAssociation", "objet_id": str(c.id), "action": "MODIFICATION",
            "version_de_base": None, "auteur_local_email": "maire-sat@test.fr",
            "payload": {"institution_id": str(asso.id), "utilisateur_id": str(ancien.id), "etape": "ACCEPTE"}}]}, format="json")
        assert r.data["resultats"][0]["resultat"] == "erreur", r.data
        ancien.refresh_from_db()
        assert not ancien.is_active


@pytest.mark.django_db
class TestRadioDuSatellite:
    def test_un_message_pour_la_radio_d_une_autre_structure_est_refuse(self, service, satellite):
        ailleurs = CompagnonMeshtastic.objects.create(nom="Radio du central", node_num=880003)
        objet_id = uuid.uuid4()
        [res] = _synchroniser(service, satellite, {
            "id": "e-radio", "modele": "MessageMeshtasticLog", "objet_id": str(objet_id), "action": "CREATION",
            "payload": {"compagnon_id": str(ailleurs.id), "direction": "SORTANT", "contact_node_num": 4242,
                        "contenu": "émis par la radio d'un autre", "statut": "EN_ATTENTE"},
            "version_de_base": None})
        assert res["resultat"] == "erreur" and "radio" in res["detail"]
        assert not MessageMeshtasticLog.objects.filter(pk=objet_id).exists()

    def test_un_message_pour_sa_radio_passe(self, service, satellite):
        sienne = CompagnonMeshtastic.objects.create(nom="Sa radio", node_num=880004, satellite=satellite)
        objet_id = uuid.uuid4()
        [res] = _synchroniser(service, satellite, {
            "id": "e-radio2", "modele": "MessageMeshtasticLog", "objet_id": str(objet_id), "action": "CREATION",
            "payload": {"compagnon_id": str(sienne.id), "direction": "SORTANT", "contact_node_num": 4242,
                        "contenu": "tapé sur le site local", "statut": "EN_ATTENTE"},
            "version_de_base": None})
        assert res["resultat"] == "applique", res
        # Tapé sur le site local pendant que le pont lit le central : il doit y attendre son émission.
        assert MessageMeshtasticLog.objects.get(pk=objet_id).statut == "EN_ATTENTE"


@pytest.mark.django_db
class TestDescente:
    def test_une_crise_close_au_central_se_ferme_sur_le_satellite(self, service, satellite, crise):
        from core.management.commands.synchroniser_entrant import Command
        fin = timezone.now()
        Crisis.objects.filter(pk=crise.pk).update(end_date=fin)
        r = service.get(reverse("satellite-donnees", args=[satellite.id]))
        assert {c["id"] for c in r.data["crises_closes"]} == {str(crise.id)}
        # Côté satellite : la même crise, encore ouverte chez lui.
        Crisis.objects.filter(pk=crise.pk).update(end_date=None)
        Command()._appliquer_donnees("PROD", {"crises_closes": r.data["crises_closes"]})
        crise.refresh_from_db()
        assert crise.end_date == fin

    def test_les_implications_acceptees_descendent(self, satellite, crise):
        from core.sync_referentiel import appliquer_referentiel, referentiel_pour_satellite
        implication = ImplicationInstitution.objects.create(crise=crise, institution=satellite.institution,
                                                            type_implication="ACTEUR", statut="VALIDEE")
        ref = referentiel_pour_satellite(satellite.institution, "PROD")
        assert [i["id"] for i in ref["implications"]] == [str(implication.id)]
        ImplicationInstitution.objects.filter(pk=implication.pk).delete()
        appliquer_referentiel(ref)
        assert ImplicationInstitution.objects.get(pk=implication.pk).statut == "VALIDEE"

    def test_la_mission_porte_son_institution(self, satellite):
        from core.sync_outbox import CHAMPS_PAR_MODELE
        assert "institution_id" in CHAMPS_PAR_MODELE["Mission"]
