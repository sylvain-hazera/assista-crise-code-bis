"""L'heure écrite pour un humain est celle du destinataire, et le dit (20/12/2026)."""
import datetime

import pytest

from core.heure_locale import heure_pour, libelle, fuseau_pour

UTC = datetime.timezone.utc
HIVER = datetime.datetime(2026, 12, 20, 17, 25, tzinfo=UTC)
ETE = datetime.datetime(2026, 7, 14, 17, 25, tzinfo=UTC)


def test_metropole_heure_de_paris_hiver_et_ete():
    assert heure_pour(HIVER, departement="42") == "20/12/2026 à 18:25 (heure de Paris)"
    assert heure_pour(ETE, departement="42") == "14/07/2026 à 19:25 (heure de Paris)"


def test_outre_mer_avec_le_decalage():
    assert heure_pour(HIVER, departement="974") == "20/12/2026 à 21:25 (heure de La Réunion, UTC+4)"
    assert heure_pour(HIVER, departement="988") == "21/12/2026 à 04:25 (heure de Nouvelle-Calédonie, UTC+11)"
    assert heure_pour(HIVER, departement="971").endswith("(heure de Guadeloupe, UTC-4)")


def test_sans_destinataire_le_fuseau_de_l_instance_et_sans_mention_si_demande():
    assert heure_pour(HIVER) == "20/12/2026 à 18:25 (heure de Paris)"
    assert heure_pour(HIVER, "%H:%M", mention=False) == "18:25"
    assert heure_pour(None) == ""


@pytest.mark.django_db
def test_la_structure_donne_le_fuseau(institution_factory=None):
    from core.models import Institution, InstitutionType
    itype, _ = InstitutionType.objects.get_or_create(code="HL", defaults={"libelle": "Test"})
    reunion = Institution.objects.create(nom="Mairie de Saint-Denis", type=itype, departement_code="974")
    assert libelle(fuseau_pour(institution=reunion), HIVER) == "heure de La Réunion, UTC+4"
