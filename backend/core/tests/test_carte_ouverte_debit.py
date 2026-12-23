"""« Est-ce que ça passe ? » sans compte : le plafond de calculs tient quel que soit l'en-tête que
le visiteur écrit, et un nombre qui n'en est pas un est refusé (22/12/2026)."""
import pytest
from django.urls import reverse
from rest_framework.test import APIClient

CORPS = {"lat_a": 45.40, "lon_a": 4.40, "lat_b": 47.0, "lon_b": 4.45}   # trop loin : refusé sans calcul


@pytest.mark.django_db
def test_le_plafond_ne_se_contourne_pas_par_l_en_tete_du_visiteur():
    client = APIClient()
    # Le visiteur écrit le début de X-Forwarded-For ; le relais ajoute à la fin l'adresse constatée.
    codes = [client.post(reverse("carte_ouverte_liaison"), CORPS, format="json",
                         HTTP_X_FORWARDED_FOR=f"10.9.{i}.1, 203.0.113.9").status_code for i in range(12)]
    assert codes[:10] == [400] * 10 and codes[-1] == 429


@pytest.mark.django_db
@pytest.mark.parametrize("champ, valeur", [("lat_b", "nan"), ("lon_a", "inf"), ("hauteur_a_m", "nan"),
                                           ("puissance_dbm", "nan"), ("lat_a", 123)])
def test_un_nombre_impossible_est_refuse(champ, valeur):
    r = APIClient().post(reverse("carte_ouverte_liaison"), {**CORPS, "lat_b": 45.45, champ: valeur}, format="json",
                         HTTP_X_REAL_IP="198.51.100.7")
    assert r.status_code == 400, r.data
    assert "nombres sont attendus" in r.data["detail"]
