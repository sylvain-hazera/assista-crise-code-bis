"""Manifestations : une création refusée ne laisse rien derrière elle, une date absente se dit
(22/12/2026)."""
import datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import Manifestation
from core.tests.test_manifestations_benevolat import asso  # noqa: F401


def _corps(asso, **champs):
    debut = timezone.now() + datetime.timedelta(days=3)
    return {"institution": str(asso["fcba"].id), "type": "SIGNALISATION_RADIO", "titre": "Course des 10 km",
            "debut": debut.isoformat(), "fin": (debut + datetime.timedelta(hours=4)).isoformat(), **champs}


@pytest.mark.django_db
class TestCreation:

    @pytest.mark.parametrize("absente", ["debut", "fin"])
    def test_une_date_absente_est_demandee(self, asso, absente):
        corps = _corps(asso)
        del corps[absente]

        reponse = asso["bureau"].post(reverse("manifestations"), corps, format="json")

        assert reponse.status_code == 400 and "début et la fin" in reponse.data["detail"]
        assert not Manifestation.objects.exists()

    def test_un_poste_refuse_ne_laisse_pas_de_manifestation(self, asso):
        postes = [{"intitule": "Carrefour", "places": 2}, {"intitule": "Arrivée", "places": "beaucoup"}]

        reponse = asso["bureau"].post(reverse("manifestations"), _corps(asso, postes=postes), format="json")

        assert reponse.status_code == 400
        assert not Manifestation.objects.exists()

    def test_des_postes_illisibles_sont_refuses(self, asso):
        reponse = asso["bureau"].post(reverse("manifestations"), _corps(asso, postes=["Carrefour"]), format="json")

        assert reponse.status_code == 400 and not Manifestation.objects.exists()
