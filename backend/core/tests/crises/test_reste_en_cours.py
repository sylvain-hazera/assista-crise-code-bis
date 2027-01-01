"""Ce qui n'est pas fini, montré avant de clore une crise (31/12/2026)."""
from django.contrib.gis.geos import Point

from core.models import (
    Competence, Dossier, Mission, PointOperationnel, PointType, RegistrePresence, Team, TypePersonneAccueillie,
)
from core.tests.crises.test_depot_jusqu_au_responsable import PROD, _client, monde  # noqa: F401
from django.utils import timezone


def test_compte_ce_qui_reste_et_seulement_pour_qui_pilote(monde):  # noqa: F811
    crise = monde["crise"]
    url = f"/api/crises/{crise.id}/reste-en-cours/"
    assert _client(monde["maire"]).get(url, **PROD).data == {
        "dossiers_ouverts": 0, "equipes_engagees": 0, "personnes_en_centre": 0}
    theme = Competence.objects.create(nom="Reste en cours")
    une, deux = (Team.objects.create(name=n, institution=monde["maire"].institution, environment="PROD") for n in "AB")
    Dossier.objects.create(numero="R1", crise=crise, competence=theme, equipe=une, statut="EN_COURS", environment="PROD")
    Dossier.objects.create(numero="R2", crise=crise, competence=theme, equipe=deux, statut="RESOLU", environment="PROD")
    for statut in ("EN_COURS", "TERMINEE"):
        mission = Mission.objects.create(titre="M", crise=crise, statut=statut, environment="PROD")
        mission.equipes.add(une, *([deux] if statut == "TERMINEE" else []))
    centre = PointOperationnel.objects.create(nom="Gymnase", crise=crise, type=PointType.objects.create(code="ACC_RESTE", libelle="Accueil"), environment="PROD",
                                              location=Point(-0.63, 44.8, srid=4326))
    for nombre, depart in ((4, None), (3, timezone.now())):
        RegistrePresence.objects.create(point=centre, type_personne=TypePersonneAccueillie.EVACUE, nombre=nombre,
                                        date_depart=depart, environment="PROD")
    assert _client(monde["maire"]).get(url, **PROD).data == {
        "dossiers_ouverts": 1, "equipes_engagees": 1, "personnes_en_centre": 4}
    assert _client(monde["btp"]).get(url, **PROD).status_code == 403
    assert _client(monde["auteur"]).get(url, **PROD).status_code == 403
