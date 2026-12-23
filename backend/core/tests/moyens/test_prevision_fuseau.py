"""Prévision des dispositifs : les créneaux se lisent à l'heure de la structure, pas à celle du
serveur (22/12/2026). À La Réunion, un poste ouvert à 14 h ouvre à 14 h locales."""
import datetime

import pytest

from core.models import Institution, InstitutionType, Manifestation, ModeleDispositif
from core.prevision_dispositifs import _creneaux_touches, ouvertures

JOUR = datetime.date(2026, 12, 20)


@pytest.fixture
def poste_a_la_reunion(db):
    t, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    asso = Institution.objects.create(nom="Secours de l'île", type=t, departement_code="974")
    return asso, ModeleDispositif.objects.create(institution=asso, nom="Poste de secours", environment="PROD", h24=False,
                                                 heure_ouverture=datetime.time(14), heure_fermeture=datetime.time(18))


@pytest.mark.django_db
def test_les_heures_d_ouverture_sont_locales(poste_a_la_reunion):
    _asso, dispositif = poste_a_la_reunion
    (debut, fin), = ouvertures(dispositif, debut=JOUR, fin=JOUR)[0]
    assert debut.utcoffset() == datetime.timedelta(hours=4)
    assert debut.astimezone(datetime.timezone.utc).hour == 10 and (debut.hour, fin.hour) == (14, 18)


@pytest.mark.django_db
def test_une_manifestation_se_range_dans_le_creneau_local(poste_a_la_reunion):
    asso, dispositif = poste_a_la_reunion
    # 14 h à 17 h, heure de La Réunion.
    debut = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=datetime.timezone.utc)
    course = Manifestation.objects.create(institution=asso, titre="Course", debut=debut,
                                          fin=debut + datetime.timedelta(hours=3), environment="PROD")
    (a, b), = ouvertures(dispositif, manifestation=course)[0]
    assert (a.hour, b.hour) == (14, 17)
    assert {creneau for _jour, creneau, _heures in _creneaux_touches(a, b)} == {"MIDI"}


@pytest.mark.django_db
def test_un_objet_ne_se_deplace_pas_vers_une_institution_que_l_on_ne_pilote_pas(create_user):
    """Piloter l'institution de départ ne suffit pas : il faut aussi piloter celle qui reçoit."""
    from django.urls import reverse
    from rest_framework.test import APIClient

    from core.models import ContactInstitution, ModeleVehicule

    t, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    chez_moi = Institution.objects.create(nom="Secours d'ici", type=t, commune_code="29027")
    ailleurs = Institution.objects.create(nom="Secours d'ailleurs", type=t, commune_code="29019")
    president = create_user(username="president-deplace@test.fr", email="president-deplace@test.fr", type="SECOURS")
    ContactInstitution.objects.create(institution=chez_moi, utilisateur=president, actif=True, membre_bureau=True)
    # Simple membre de l'autre : il la voit, il ne la pilote pas.
    ContactInstitution.objects.create(institution=ailleurs, utilisateur=president, actif=True)
    modele = ModeleVehicule.objects.create(institution=chez_moi, nom="VPSP", environment="PROD")
    client = APIClient()
    client.force_authenticate(user=president)
    url = reverse("modele-vehicule-detail", args=[modele.id])
    assert client.patch(url, {"nom": "VPSP 2"}, format="json").status_code == 200
    r = client.patch(url, {"institution": str(ailleurs.id)}, format="json")
    # Refusé : un modèle ne change d'ailleurs jamais d'institution (400), à plus forte raison
    # vers une institution que l'on ne pilote pas (403).
    assert r.status_code in (400, 403), r.data
    modele.refresh_from_db()
    assert modele.institution_id == chez_moi.id
