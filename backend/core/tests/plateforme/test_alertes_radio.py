"""Modes d'envoi des alertes, choix de chacun, et diffusion sur les canaux radio (18/12/2026).

- Par règle : application, courriel, radio directe.
- Par personne : chaque canal, tout / exceptionnelles seulement / rien.
- Par structure : les canaux MeshCore/Meshtastic de sa région et de son département ; un seul
  message par canal et par événement ; passerelles de la région dans l'ordre, la suivante réémet
  si personne n'a entendu en une minute.
"""
import datetime

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from core import alertes_naturelles, alertes_radio, notifications_application
from core.models import (
    CompagnonMeshCore, CompagnonMeshtastic, Commune, ContactInstitution, Departement, DiffusionAlerteRadio,
    DirectionMessageMesh, Institution, InstitutionType, MessageCanalMeshCore, MessageCanalMeshtastic,
    MoyensAlerteRadio, Notification, PasserelleAlerte, PreferencesAlertes, RegleAlerte, StatutMessageMesh,
)

MIDI = timezone.make_aware(datetime.datetime(2026, 12, 18, 12, 0))
MOYENS = "/api/alertes-automatiques/moyens/"


def _seisme(identifiant, magnitude, lat=44.70, lon=-1.04):
    return {"event_id": identifiant, "magnitude": magnitude, "latitude": lat, "longitude": lon, "lieu": "France"}


def _evaluer(*seismes):
    return alertes_naturelles.evaluer(("SEISME",), maintenant=MIDI, contexte={"seismes": list(seismes)})


@pytest.fixture
def gironde(db):
    Departement.objects.update_or_create(code="33", defaults={"nom": "Gironde", "region_code": "75"})
    for code, nom, lat, lon in (("33229", "Lanton", 44.70, -1.04), ("33009", "Arès", 44.77, -1.14)):
        Commune.objects.update_or_create(code=code, defaults={"nom": nom, "centre_latitude": lat,
                                                               "centre_longitude": lon, "departement_code": "33"})


def _mairie(nom, commune):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})
    return Institution.objects.create(nom=nom, type=itype, commune_code=commune, departement_code="33",
                                      region_code="75", email=f"{commune}@test.fr")


@pytest.fixture
def lanton(gironde):
    return _mairie("Mairie de Lanton essai", "33229")


@pytest.fixture
def ares(gironde):
    return _mairie("Mairie d'Arès essai", "33009")


def _agent(create_user, institution, nom, principal=None):
    personne = create_user(username=f"{nom}@test.fr", email=f"{nom}@test.fr", type="AUT_LOCALE")
    personne.institution = institution
    personne.save()
    if principal is None:
        principal = not ContactInstitution.objects.filter(institution=institution, contact_principal=True).exists()
    ContactInstitution.objects.create(institution=institution, utilisateur=personne, actif=True,
                                      contact_principal=principal)
    notifications_application.enregistrer_appareil(personne, f"installation-{nom}")
    return personne


def _client(personne):
    client = APIClient()
    client.force_authenticate(personne)
    return client


@pytest.fixture
def radios(db):
    """SH5 (« Bureau ») puis SH3 pour la Nouvelle-Aquitaine, et SH2 en Meshtastic."""
    sh5 = CompagnonMeshCore.objects.create(nom="Bureau", connexion_type="TCP", actif=True, dernier_etat="CONNECTE")
    sh3 = CompagnonMeshCore.objects.create(nom="FR40SAUG-SH3", connexion_type="TCP", actif=True,
                                           dernier_etat="CONNECTE")
    sh2 = CompagnonMeshtastic.objects.create(nom="Bureau", node_num=2, actif=True)
    PasserelleAlerte.objects.create(region_code="75", protocole="MESHCORE", compagnon_meshcore=sh5, ordre=0)
    PasserelleAlerte.objects.create(region_code="75", protocole="MESHCORE", compagnon_meshcore=sh3, ordre=1)
    PasserelleAlerte.objects.create(region_code="75", protocole="MESHTASTIC", compagnon_meshtastic=sh2, ordre=0)
    return sh5, sh3, sh2


# ── Modes d'envoi et choix de chacun ────────────────────────────────────────────

@pytest.mark.django_db
class TestModesEtPreferences:
    def test_la_regle_sans_application_ne_notifie_pas(self, create_user, lanton):
        agent = _agent(create_user, lanton, "lanton-a")
        RegleAlerte.objects.create(institution=lanton, phenomene="SEISME", actif=True, application=False)
        (alerte,) = _evaluer(_seisme("a", 3.8))
        assert not Notification.objects.filter(utilisateur=agent).exists()
        assert alerte.bilan["notifications"] == 0 and alerte.bilan["courriels"] == 1

    def test_chacun_choisit_par_canal_et_par_niveau(self, create_user, lanton):
        rien = _agent(create_user, lanton, "lanton-rien")
        exc = _agent(create_user, lanton, "lanton-exc")
        tout = _agent(create_user, lanton, "lanton-tout")
        PreferencesAlertes.objects.create(utilisateur=rien, application="RIEN", courriel="RIEN")
        PreferencesAlertes.objects.create(utilisateur=exc, application="EXCEPTIONNEL", courriel="EXCEPTIONNEL")
        RegleAlerte.objects.create(institution=lanton, phenomene="SEISME", actif=True)

        _evaluer(_seisme("simple", 3.8))                         # niveau ALERTE
        assert set(Notification.objects.values_list("utilisateur__email", flat=True)) == {tout.email}
        assert [m.to for m in mail.outbox] == [[tout.email]]

        mail.outbox.clear()
        Notification.objects.all().delete()
        _evaluer(_seisme("fort", 4.8))                           # EXCEPTIONNEL
        assert set(Notification.objects.values_list("utilisateur__email", flat=True)) == {tout.email, exc.email}
        assert sorted(m.to[0] for m in mail.outbox) == sorted([tout.email, exc.email])

    def test_mes_preferences(self, create_user, lanton):
        client = _client(_agent(create_user, lanton, "lanton-pref"))
        assert client.get("/api/mes-preferences-alertes/").json()["application"] == "TOUT"
        r = client.post("/api/mes-preferences-alertes/", {"radio": "EXCEPTIONNEL", "courriel": "RIEN"}, format="json")
        assert r.status_code == 200 and r.json()["radio"] == "EXCEPTIONNEL" and r.json()["courriel"] == "RIEN"
        assert client.post("/api/mes-preferences-alertes/", {"radio": "PARFOIS"}, format="json").status_code == 400


# ── Canaux radio ────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestCanauxRadio:
    def test_canaux_par_defaut_region_et_departement(self, lanton):
        assert alertes_radio.canaux_par_defaut(lanton) == {"MESHCORE": ["#fr-naq", "#gironde"],
                                                          "MESHTASTIC": ["Gironde"]}
        assert alertes_radio.slug_canal("Côte-d'Or") == "cote-d-or"

    def test_exceptionnelle_seulement_par_defaut_et_un_message_par_canal(self, create_user, lanton, ares, radios):
        sh5, _, sh2 = radios
        _agent(create_user, lanton, "lanton-r")
        _agent(create_user, ares, "ares-r")
        for mairie in (lanton, ares):
            MoyensAlerteRadio.objects.create(institution=mairie, meshcore=True, meshtastic=True)
            RegleAlerte.objects.create(institution=mairie, phenomene="SEISME", actif=True)

        _evaluer(_seisme("simple", 3.8))
        assert not DiffusionAlerteRadio.objects.exists()       # simple alerte : rien sur les canaux

        alertes = _evaluer(_seisme("fort", 4.8))
        assert len(alertes) == 2                                # deux communes prévenues...
        assert sorted(DiffusionAlerteRadio.objects.values_list("canal", flat=True)) == ["#fr-naq", "#gironde", "Gironde"]
        mc = MessageCanalMeshCore.objects.select_related("canal")
        assert sorted(m.canal.nom for m in mc) == ["#fr-naq", "#gironde"]   # ...un message par canal
        assert {m.compagnon_id for m in mc} == {sh5.id}
        assert mc[0].contenu.startswith("ALERTE EXCEPTIONNELLE 18/12")
        (mt,) = MessageCanalMeshtastic.objects.select_related("canal")
        assert mt.canal.nom == "Gironde" and mt.canal.psk_hex == "01" and mt.compagnon_id == sh2.id

    def test_non_entendu_en_une_minute_la_suivante_reemet(self, lanton, radios):
        sh5, sh3, _ = radios
        d = alertes_radio.lancer("MESHCORE", "#gironde", "SEISME:x:EXCEPTIONNEL", "ALERTE essai", "75", "PROD",
                                 institution=lanton)
        assert alertes_radio.verifier(d.pk) == "REEMISE"
        premier, second = MessageCanalMeshCore.objects.order_by("date_creation")
        assert premier.statut == StatutMessageMesh.ECHEC and premier.compagnon_id == sh5.id
        assert second.compagnon_id == sh3.id and second.statut == StatutMessageMesh.EN_ATTENTE

        # SH3 a été entendue par les relais : c'est fini.
        MessageCanalMeshCore.objects.filter(pk=second.pk).update(echo_le=timezone.now())
        assert alertes_radio.verifier(d.pk) == "ENTENDUE"
        assert MessageCanalMeshCore.objects.count() == 2

    def test_toutes_essayees_sans_echo_non_confirmee(self, lanton, radios):
        d = alertes_radio.lancer("MESHCORE", "#fr-naq", "k", "ALERTE", "75", "PROD", institution=lanton)
        assert alertes_radio.verifier(d.pk) == "REEMISE"
        assert alertes_radio.verifier(d.pk) == DiffusionAlerteRadio.NON_CONFIRMEE

    def test_meshtastic_entendu_par_une_autre_passerelle(self, lanton, radios):
        _, _, sh2 = radios
        autre = CompagnonMeshtastic.objects.create(nom="Assista-Crise-Bridge", node_num=9, actif=True)
        d = alertes_radio.lancer("MESHTASTIC", "Gironde", "k2", "ALERTE EXCEPTIONNELLE orage", "75", "PROD",
                                 institution=lanton)
        canal = MessageCanalMeshtastic.objects.get().canal
        MessageCanalMeshtastic.objects.create(canal=canal, compagnon=autre, direction=DirectionMessageMesh.ENTRANT,
                                              contenu="Assista-Crise: ALERTE EXCEPTIONNELLE orage")
        assert alertes_radio.verifier(d.pk) == "ENTENDUE"

    def test_seule_la_passerelle_designee_emet_en_brut(self, lanton, radios, create_user):
        sh5, sh3, _ = radios
        alertes_radio.lancer("MESHCORE", "#gironde", "k3", "ALERTE EXCEPTIONNELLE", "75", "PROD", institution=lanton)
        pont = create_user(username="pont@test.fr", email="pont@test.fr", type="UTIL_SIMPLE", compte_service_pont=True)
        client = _client(pont)
        url = "/api/messages-canal-meshcore/a-envoyer/"
        assert [e["contenu"] for e in client.get(url, {"compagnon": str(sh5.id)}).json()] == ["ALERTE EXCEPTIONNELLE"]
        assert client.get(url, {"compagnon": str(sh3.id)}).json() == []


# ── Section « Moyens d'alerte » ─────────────────────────────────────────────────

@pytest.mark.django_db
class TestMoyensAlerte:
    def test_lire_regler_essayer(self, create_user, lanton, radios):
        client = _client(_agent(create_user, lanton, "lanton-m"))
        r = client.get(MOYENS, {"institution": str(lanton.pk)}).json()
        assert r["meshcore"] is False and r["niveau"] == "EXCEPTIONNEL"
        assert r["region"] == {"code": "75", "nom": "Nouvelle-Aquitaine"}
        assert r["canaux"]["MESHCORE"] == ["#fr-naq", "#gironde"]
        assert [p["nom"] for p in r["passerelles"]["MESHCORE"]] == ["Bureau", "FR40SAUG-SH3"]
        assert r["apercu"].startswith("Assista-Crise: ALERTE EXCEPTIONNELLE")

        r = client.post(MOYENS, {"institution": str(lanton.pk), "meshcore": True, "niveau": "TOUT",
                                 "canaux_meshcore": ["fr-naq", "#Landes"]}, format="json").json()
        assert r["meshcore"] is True and r["niveau"] == "TOUT" and r["canaux"]["MESHCORE"] == ["#fr-naq", "#landes"]
        # Revenir aux canaux par défaut : ils ne sont pas figés.
        client.post(MOYENS, {"institution": str(lanton.pk), "canaux_meshcore": ["#fr-naq", "#gironde"]}, format="json")
        assert MoyensAlerteRadio.objects.get(institution=lanton).canaux_meshcore == []

        r = client.post(MOYENS + "essai/", {"institution": str(lanton.pk), "protocole": "MESHCORE"}, format="json")
        assert r.status_code == 200 and len(r.json()["diffusions"]) == 2
        assert all(d["essai"] and d["texte"].startswith("ESSAI Assista-Crise") for d in r.json()["diffusions"])

    def test_ajouter_sa_passerelle_en_secours(self, create_user, lanton, ares, radios):
        client = _client(_agent(create_user, lanton, "lanton-s"))
        mienne = CompagnonMeshCore.objects.create(nom="Radio de Lanton", connexion_type="TCP", institution=lanton,
                                                  actif=True)
        autre = CompagnonMeshCore.objects.create(nom="Radio d'Arès", connexion_type="TCP", institution=ares, actif=True)
        r = client.get(MOYENS, {"institution": str(lanton.pk)}).json()
        assert r["mes_radios"]["MESHCORE"] == [{"id": str(mienne.pk), "nom": "Radio de Lanton"}]
        assert client.post(MOYENS + "passerelle/", {"institution": str(lanton.pk), "protocole": "MESHCORE",
                                                    "compagnon": str(autre.pk)}, format="json").status_code == 400
        r = client.post(MOYENS + "passerelle/", {"institution": str(lanton.pk), "protocole": "MESHCORE",
                                                 "compagnon": str(mienne.pk)}, format="json").json()
        assert [p["nom"] for p in r["passerelles"]["MESHCORE"]] == ["Bureau", "FR40SAUG-SH3", "Radio de Lanton"]
        secours = r["passerelles"]["MESHCORE"][2]
        assert secours["a_nous"] and secours["secours"]
        bureau = r["passerelles"]["MESHCORE"][0]
        assert client.delete(MOYENS + f"passerelle/?institution={lanton.pk}&id={bureau['id']}").status_code == 403
        r = client.delete(MOYENS + f"passerelle/?institution={lanton.pk}&id={secours['id']}").json()
        assert len(r["passerelles"]["MESHCORE"]) == 2

    def test_la_demonstration_n_emet_pas(self, create_user, lanton, radios):
        RegleAlerte.objects.create(institution=lanton, phenomene="SEISME", actif=True, environment="DEMO")
        MoyensAlerteRadio.objects.create(institution=lanton, meshcore=True, environment="DEMO")
        _evaluer(_seisme("demo", 4.9))
        assert not DiffusionAlerteRadio.objects.exists()
