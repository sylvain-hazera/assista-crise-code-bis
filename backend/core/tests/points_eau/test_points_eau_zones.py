"""Points d'eau incendie : ce qui est commun aux deux zones ne se modifie pas depuis la zone de
formation (22/12/2026), et les entrées mal formées se refusent proprement."""
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from core.models import Crisis, Document, PointEauIncendie, SignalementPEI
from core.tests.points_eau.test_points_eau import (  # noqa: F401 -- fabriques partagées
    CSV_SDIS, SAINT_ETIENNE, _client, _signaler, borne, communes, intervenant, mairie,
)

DEMO = {"HTTP_X_ENVIRONMENT": "DEMO"}


def _fichier():
    return SimpleUploadedFile("pei42.csv", CSV_SDIS if isinstance(CSV_SDIS, bytes) else CSV_SDIS.encode(),
                              content_type="text/csv")


@pytest.mark.django_db
class TestImportReserveALAdministrateurReel:

    def test_un_administrateur_de_formation_ne_remplace_pas_la_base(self, create_user, communes, borne):
        prete = create_user(username="formation-pei@test.fr", email="formation-pei@test.fr", type="AUT_LOCALE",
                            demo_role="ADMIN")
        reponse = _client(prete).post(reverse("points-eau-import"), {"departement": "42", "fichier": _fichier()},
                                      format="multipart", **DEMO)
        assert reponse.status_code == 403
        assert not PointEauIncendie.objects.filter(source="SDIS").exists()

    def test_l_administrateur_importe_en_production_pas_depuis_la_formation(self, create_user, communes):
        admin = create_user(username="admin-pei@test.fr", email="admin-pei@test.fr", type="ADMIN", demo_role="ADMIN")
        refus = _client(admin).post(reverse("points-eau-import"), {"departement": "42", "fichier": _fichier()},
                                    format="multipart", **DEMO)
        assert refus.status_code == 403 and not PointEauIncendie.objects.filter(source="SDIS").exists()
        reponse = _client(admin).post(reverse("points-eau-import"), {"departement": "42", "fichier": _fichier()},
                                      format="multipart")
        assert reponse.status_code == 200, reponse.data
        assert PointEauIncendie.objects.filter(source="SDIS").count() == 2


@pytest.mark.django_db
class TestSignalementDeFormation:

    def test_valide_en_formation_il_ne_change_pas_la_borne_reelle(self, intervenant, mairie, borne):
        from core.models import User
        User.objects.filter(pk=intervenant.pk).update(demo_role="UTIL_SIMPLE")
        User.objects.filter(pk=mairie[1].pk).update(demo_role="AUT_LOCALE")
        intervenant.refresh_from_db()
        mairie[1].refresh_from_db()
        corps = {"id": str(uuid.uuid4()), "genre": "INDISPONIBLE", "latitude": 45.44, "longitude": 4.387, "pei": borne.pk}
        reponse = _client(intervenant).post(reverse("points-eau-signalements"), corps, format="json", **DEMO)
        assert reponse.status_code == 201, reponse.data
        decision = _client(mairie[1]).post(reverse("points-eau-signalement-decider", args=[reponse.data["id"]]),
                                           {"geste": "valider"}, format="json", **DEMO)
        assert decision.status_code == 200 and decision.data["statut"] == "VALIDE"
        borne.refresh_from_db()
        assert borne.etat_terrain in ("", None)

    def test_en_production_l_etat_suit_toujours(self, intervenant, mairie, borne):
        reponse = _signaler(_client(intervenant), pei=borne.pk)
        _client(mairie[1]).post(reverse("points-eau-signalement-decider", args=[reponse.data["id"]]),
                                {"geste": "valider"}, format="json")
        borne.refresh_from_db()
        assert borne.etat_terrain == "INDISPONIBLE"


@pytest.mark.django_db
class TestEntreesMalFormees:

    def test_un_fichier_qui_n_est_pas_une_image_est_refuse(self, intervenant, borne):
        reponse = _signaler(_client(intervenant), pei=borne.pk)
        script = SimpleUploadedFile("photo.html", b"<script>alert(1)</script>", content_type="text/html")
        envoi = _client(intervenant).post(reverse("points-eau-signalement-photo"),
                                          {"signalement": reponse.data["id"], "fichier": script}, format="multipart")
        assert envoi.status_code == 400
        assert not Document.objects.filter(signalement_pei_id=reponse.data["id"]).exists()

    def test_une_crise_illisible_ne_fait_pas_tomber_le_signalement(self, intervenant, borne):
        reponse = _signaler(_client(intervenant), pei=borne.pk, crise="pas-un-uuid")
        assert reponse.status_code == 201, reponse.data
        assert SignalementPEI.objects.get(pk=reponse.data["id"]).crise_id is None

    def test_un_point_illisible_est_un_refus_propre(self, intervenant, borne):
        assert _signaler(_client(intervenant), pei="pas-un-nombre").status_code == 400

    def test_la_crise_d_une_autre_zone_n_est_pas_rattachee(self, intervenant, borne):
        formation = Crisis.objects.create(name="Exercice", type="INCENDIE", location="POINT (4.38 45.44)",
                                          environment="DEMO")
        reponse = _signaler(_client(intervenant), pei=borne.pk, crise=str(formation.id))
        assert reponse.status_code == 201, reponse.data
        assert SignalementPEI.objects.get(pk=reponse.data["id"]).crise_id is None
