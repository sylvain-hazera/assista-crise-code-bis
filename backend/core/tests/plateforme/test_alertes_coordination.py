"""Alertes automatiques par coordination départementale d'une association nationale (01/01/2027)."""
import datetime

import pytest
from django.core import mail
from django.core.cache import cache
from rest_framework.test import APIClient

from core import alertes_coordination, alertes_naturelles
from core.models import (
    AlerteNaturelle, AlertesCoordination, Commune, ContactInstitution, Departement, Institution, InstitutionType,
    Notification, RegleAlerte, Team,
)

URL = "/api/alertes-automatiques/"
MIDI = datetime.datetime(2027, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)


def _seisme(reference, magnitude, latitude, longitude, date=MIDI):
    return {"event_id": reference, "magnitude": magnitude, "latitude": latitude, "longitude": longitude,
            "lieu": "France", "date": date}


DAX, BORDEAUX = (43.71, -1.05), (44.84, -0.58)


@pytest.fixture(autouse=True)
def _cache_vide():
    cache.clear()


@pytest.fixture
def reserve(db, create_user):
    """Une association nationale au siège girondin : national, région, Landes, Gironde, La Réunion."""
    for code, nom in (("33", "Gironde"), ("40", "Landes"), ("974", "La Réunion")):
        Departement.objects.update_or_create(code=code, defaults={"nom": nom})
    for code, nom, (lat, lon), dep in (("33063", "Bordeaux", BORDEAUX, "33"), ("40088", "Dax", DAX, "40"),
                                       ("97411", "Saint-Denis", (-20.88, 55.45), "974")):
        Commune.objects.update_or_create(code=code, defaults={
            "nom": nom, "centre_latitude": lat, "centre_longitude": lon, "departement_code": dep})
    type_, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    institution = Institution.objects.create(nom="Réserve d'essai", type=type_, commune_code="33063",
                                             departement_code="33", echelon_intervention="NATIONAL")

    def equipe(nom, echelon, code, parente=None, libelle=""):
        return Team.objects.create(name=nom, institution=institution, echelon=echelon, territoire_code=code,
                                   territoire_libelle=libelle, equipe_parente=parente)

    def personne(nom, *equipes, type_="AUT_LOCALE", cadre=True, bureau=False):
        u = create_user(username=f"{nom}@test.fr", email=f"{nom}@test.fr", type=type_)
        ContactInstitution.objects.create(institution=institution, utilisateur=u, actif=True, membre_bureau=bureau)
        for e in equipes:
            e.members.add(u)
            if cadre:
                e.membres_encadrement.add(u)
        return u

    national = equipe("Coordination Nationale", "NATIONAL", "FR")
    region = equipe("Coordination Régionale Nouvelle-Aquitaine", "REGIONAL", "75", national, "Nouvelle-Aquitaine")
    landes = equipe("Coordination Départementale Landes (40)", "DEPARTEMENTAL", "40", region, "Landes")
    gironde = equipe("Coordination Départementale Gironde (33)", "DEPARTEMENTAL", "33", region, "Gironde")
    reunion = equipe("Coordination Régionale La Réunion", "REGIONAL", "04", national, "La Réunion")
    return type("R", (), dict(
        institution=institution, national=national, region=region, landes=landes, gironde=gironde, reunion=reunion,
        personne=staticmethod(personne), bureau=personne("bureau", national, bureau=True),
        regional=personne("regional", region), landais=personne("landais", landes)))


def _client(utilisateur):
    client = APIClient()
    client.force_authenticate(user=utilisateur)
    return client


def _activer(r, *equipes, par=None, active=True):
    return _client(par or r.bureau).post(URL + "coordinations/", {
        "institution": str(r.institution.pk), "equipes": [str(e.pk) for e in equipes], "active": active}, format="json")


def _evaluer(*seismes, maintenant=MIDI):
    return alertes_naturelles.evaluer(("SEISME",), maintenant=maintenant, contexte={"seismes": list(seismes)})


def _notifies(utilisateur):
    return Notification.objects.filter(utilisateur=utilisateur).count()


@pytest.mark.django_db
class TestLActivation:

    def test_la_coordination_recoit_le_modele_et_ne_s_active_pas_sans_membre(self, reserve):
        r = _activer(reserve, reserve.landes, reserve.gironde)

        assert r.status_code == 200, r.data
        assert r.data["faites"] == 1
        (refus,) = r.data["refus"]
        assert refus["equipe"] == str(reserve.gironde.pk) and "personne à prévenir" in refus["motif"]
        regles = RegleAlerte.objects.filter(equipe=reserve.landes)
        assert regles.count() == len(alertes_naturelles.catalogue_du_departement("40"))
        assert all(x.suit_modele and x.actif for x in regles)
        assert not AlertesCoordination.objects.filter(equipe=reserve.gironde, active=True).exists()

    def test_un_membre_parti_de_l_association_ne_compte_plus(self, reserve):
        ContactInstitution.objects.filter(utilisateur=reserve.landais).update(actif=False)
        assert _activer(reserve, reserve.landes).data["faites"] == 0

    def test_couper_garde_les_reglages(self, reserve):
        _activer(reserve, reserve.landes)
        RegleAlerte.objects.filter(equipe=reserve.landes, phenomene="SEISME").update(
            seuils={"alerte": 5, "exceptionnel": 6, "rayon_km": 50}, suit_modele=False)
        _activer(reserve, reserve.landes, active=False)
        assert _evaluer(_seisme("a", 6.5, *DAX)) == []
        _activer(reserve, reserve.landes)
        assert RegleAlerte.objects.get(equipe=reserve.landes, phenomene="SEISME").seuils["alerte"] == 5

    def test_l_outre_mer_passe_par_sa_coordination_regionale(self, reserve):
        reserve.personne("reunionnais", reserve.reunion)
        assert _activer(reserve, reserve.reunion).data["faites"] == 1
        assert RegleAlerte.objects.filter(equipe=reserve.reunion, phenomene="CYCLONE").exists()
        perimetre = alertes_naturelles.perimetre_de(reserve.institution, equipe=reserve.reunion)
        assert perimetre.departements == ["974"]


@pytest.mark.django_db
class TestLesAlertes:

    def test_chacun_recoit_son_departement_et_rien_d_autre(self, reserve):
        girondin = reserve.personne("girondin", reserve.gironde)
        _activer(reserve, reserve.landes, reserve.gironde)
        RegleAlerte.objects.filter(phenomene="SEISME").update(seuils={"alerte": 3.5, "exceptionnel": 4.5, "rayon_km": 20})
        mail.outbox.clear()

        (alerte,) = _evaluer(_seisme("dax", 3.8, *DAX))

        assert alerte.equipe == reserve.landes and alerte.institution == reserve.institution
        assert _notifies(reserve.landais) == 1 and _notifies(girondin) == 0
        # Une alerte simple ne monte pas.
        assert _notifies(reserve.regional) == 0 and _notifies(reserve.bureau) == 0
        assert [m.to for m in mail.outbox] == [["landais@test.fr"]]
        assert f"equipe={reserve.landes.pk}" in Notification.objects.get(utilisateur=reserve.landais).lien

    def test_un_meme_seisme_est_dit_a_deux_departements_et_une_fois_au_dessus(self, reserve):
        girondin = reserve.personne("girondin", reserve.gironde)
        _activer(reserve, reserve.landes, reserve.gironde)
        mail.outbox.clear()

        alertes = _evaluer(_seisme("fort", 5.5, 44.3, -0.8))

        assert {a.equipe_id for a in alertes} == {reserve.landes.pk, reserve.gironde.pk}
        assert _notifies(reserve.landais) == _notifies(girondin) == 1
        assert _notifies(reserve.regional) == _notifies(reserve.bureau) == 1
        assert {m.to[0] for m in mail.outbox} == {"landais@test.fr", "girondin@test.fr"}   # au-dessus : application seule
        assert _evaluer(_seisme("fort", 5.5, 44.3, -0.8)) == []

    def test_une_coordination_videe_fait_remonter_ses_alertes(self, reserve):
        _activer(reserve, reserve.landes)
        reserve.landes.members.clear()
        _evaluer(_seisme("dax", 3.8, *DAX))
        assert _notifies(reserve.regional) == 1 and _notifies(reserve.bureau) == 0

    def test_le_modele_et_la_commune_du_siege_n_emettent_rien(self, reserve):
        _client(reserve.bureau).post(URL + "toutes/", {"institution": str(reserve.institution.pk), "actif": True,
                                                      "portee": "MODELE"}, format="json")
        assert RegleAlerte.objects.filter(portee="MODELE", actif=True).exists()
        assert _evaluer(_seisme("bx", 6.0, *BORDEAUX)) == [] and not AlerteNaturelle.objects.exists()

    def test_une_equipe_desactivee_se_tait(self, reserve):
        _activer(reserve, reserve.landes)
        Team.objects.filter(pk=reserve.landes.pk).update(actif=False)
        assert _evaluer(_seisme("dax", 5.0, *DAX)) == []


@pytest.mark.django_db
class TestLeModele:

    def _seisme_a(self, r, seuil, par=None, **champs):
        return _client(par or r.bureau).post(URL + "regle/", {
            "institution": str(r.institution.pk), "phenomene": "SEISME", "actif": True,
            "seuils": {"alerte": seuil, "exceptionnel": 6, "rayon_km": 50}, **champs}, format="json")

    def test_il_entraine_les_lignes_qui_le_suivent_pas_celles_adaptees(self, reserve):
        reserve.personne("girondin", reserve.gironde)
        _activer(reserve, reserve.landes, reserve.gironde)
        r = self._seisme_a(reserve, 5, par=reserve.landais, equipe=str(reserve.landes.pk))
        assert r.status_code == 200 and r.data["suit_modele"] is False

        assert self._seisme_a(reserve, 4, portee="MODELE").status_code == 200

        seuil = lambda e: RegleAlerte.objects.get(equipe=e, phenomene="SEISME").seuils["alerte"]  # noqa: E731
        assert seuil(reserve.landes) == 5 and seuil(reserve.gironde) == 4
        # Revenir au modèle, pour ce phénomène seulement.
        r = _client(reserve.landais).post(URL + "reprendre-modele/", {
            "institution": str(reserve.institution.pk), "equipe": str(reserve.landes.pk), "phenomene": "SEISME"}, format="json")
        assert r.status_code == 200 and seuil(reserve.landes) == 4

    def test_qui_regle_quoi(self, reserve):
        girondin = reserve.personne("girondin", reserve.gironde)
        simple = reserve.personne("simple", reserve.landes, type_="UTIL_SIMPLE", cadre=False)
        cadre_benevole = reserve.personne("cadre", reserve.landes, type_="UTIL_SIMPLE")
        landes = {"equipe": str(reserve.landes.pk)}

        # Le modèle : le bureau seul.
        assert self._seisme_a(reserve, 4, par=reserve.landais, portee="MODELE").status_code == 403
        # Une coordination : ses cadres (même à compte simple) et ceux au-dessus ; ni la voisine, ni un membre.
        assert self._seisme_a(reserve, 4, par=girondin, **landes).status_code == 403
        assert self._seisme_a(reserve, 4, par=simple, **landes).status_code == 403
        assert self._seisme_a(reserve, 4, par=cadre_benevole, **landes).status_code == 200
        assert self._seisme_a(reserve, 4, par=reserve.regional, **landes).status_code == 200
        r = _activer(reserve, reserve.landes, par=girondin)
        assert r.data["faites"] == 0 and len(r.data["refus"]) == 1

    def test_une_personne_exterieure_ne_lit_ni_ne_regle(self, reserve, create_user):
        dehors = create_user(username="dehors@test.fr", email="dehors@test.fr", type="AUT_LOCALE")
        assert _activer(reserve, reserve.landes, par=dehors).status_code == 403
        assert _client(dehors).get(URL, {"institution": str(reserve.institution.pk),
                                         "equipe": str(reserve.landes.pk)}).status_code == 403

    def test_l_equipe_d_une_autre_institution_est_introuvable(self, reserve):
        ailleurs = Team.objects.create(name="Autre", echelon="DEPARTEMENTAL", territoire_code="40",
                                       institution=Institution.objects.create(nom="Autre", type=reserve.institution.type))
        assert _client(reserve.bureau).get(URL, {"institution": str(reserve.institution.pk),
                                                 "equipe": str(ailleurs.pk)}).status_code == 404


@pytest.mark.django_db
class TestLEcran:

    def test_la_vue_d_ensemble_et_la_page_d_une_coordination(self, reserve):
        _activer(reserve, reserve.landes)
        (alerte,) = _evaluer(_seisme("dax", 3.8, *DAX))
        AlerteNaturelle.objects.update(emise_le=datetime.datetime.now(datetime.timezone.utc))

        r = _client(reserve.bureau).get(URL, {"institution": str(reserve.institution.pk)})

        assert r.status_code == 200, r.data
        lignes = {c["departement"]: c for c in r.data["coordinations"]}
        assert set(lignes) == {"33", "40", "974"}
        assert lignes["40"]["active"] and lignes["40"]["destinataires"] == 1 and lignes["40"]["derniere_alerte"]
        assert lignes["40"]["region"] == "Nouvelle-Aquitaine" and not lignes["33"]["active"]
        assert r.data["modele_modifiable"] is True
        assert r.data["alertes"][0]["departement"] == "Landes (40)"
        assert next(p for p in r.data["phenomenes"] if p["code"] == "SEISME")["regle_modele"]["actif"] is True

        r = _client(reserve.landais).get(URL, {"institution": str(reserve.institution.pk), "equipe": str(reserve.landes.pk)})
        assert r.data["equipe"]["active"] and r.data["equipe"]["peut_regler"] and r.data["coordinations"] is None
        assert r.data["perimetre"]["departements"] == ["40"] and len(r.data["alertes"]) == 1
        assert _client(reserve.landais).get(f"{URL}{alerte.pk}/").data["pourquoi"]

    def test_la_grande_carte_ne_montre_que_les_coordinations_suivies(self, reserve):
        girondin = reserve.personne("girondin", reserve.gironde)
        _activer(reserve, reserve.landes)
        _evaluer(_seisme("dax", 3.8, *DAX))
        AlerteNaturelle.objects.update(emise_le=datetime.datetime.now(datetime.timezone.utc))
        vues = lambda u: len(_client(u).get(URL + "carte/").data["alertes"])  # noqa: E731
        assert vues(reserve.landais) == vues(reserve.regional) == vues(reserve.bureau) == 1
        assert vues(girondin) == 0

    def test_une_mairie_n_a_ni_coordination_ni_modele(self, reserve, create_user):
        type_, _ = InstitutionType.objects.get_or_create(code="mairie", defaults={"libelle": "Mairie"})
        mairie = Institution.objects.create(nom="Dax", type=type_, commune_code="40088", departement_code="40")
        agent = create_user(username="dax@test.fr", email="dax@test.fr", type="AUT_LOCALE", institution=mairie)
        ContactInstitution.objects.create(institution=mairie, utilisateur=agent, actif=True)
        r = _client(agent).get(URL, {"institution": str(mairie.pk)})
        assert r.data["coordinations"] is None and r.data["equipe"] is None
        r = _client(agent).post(URL + "toutes/", {"institution": str(mairie.pk), "actif": True, "portee": "MODELE"}, format="json")
        assert r.status_code == 400
        assert alertes_coordination.coordinations(mairie) == []
