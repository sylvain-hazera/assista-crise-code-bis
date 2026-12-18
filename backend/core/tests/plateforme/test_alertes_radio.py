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
    CanalAlerte, CanalMeshCore, CanalMeshtastic, CompagnonMeshCore, CompagnonMeshtastic, Commune, ContactInstitution, Departement, DiffusionAlerteRadio,
    DirectionMessageMesh, Institution, InstitutionType, MessageCanalMeshCore, MessageCanalMeshtastic,
    MoyensAlerteRadio, Notification, PasserelleAlerte, PreferencesAlertes, ProvisionCanalMeshCore, RegleAlerte,
    StatutMessageMesh,
)

MIDI = timezone.make_aware(datetime.datetime(2026, 12, 18, 12, 0))
MOYENS = "/api/alertes-automatiques/moyens/"
CATALOGUE = "/api/canaux-alerte-radio/"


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


@pytest.fixture
def catalogue(gironde):
    """Le catalogue de départ de la Nouvelle-Aquitaine (amorcé par la migration 0445)."""
    def canal(protocole, nom, departement="", **kw):
        return CanalAlerte.objects.update_or_create(
            institution=None, protocole=protocole, region_code="75", nom=nom, environment="PROD",
            defaults={"departement_code": departement, "par_defaut": True, "actif": True, **kw})[0]
    CanalAlerte.objects.filter(institution__isnull=True, region_code="75").exclude(
        departement_code__in=["", "33", "40"]).update(par_defaut=False)
    return {"naq": canal("MESHCORE", "#fr-naq"), "gironde": canal("MESHCORE", "#gironde", "33"),
            "landes": canal("MESHCORE", "#landes", "40"), "Gironde": canal("MESHTASTIC", "Gironde", "33")}


def _noms(liste):
    return [c["nom"] for c in liste]


# ── Canaux radio ────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestCanauxRadio:
    def test_canaux_par_defaut_region_et_departement(self, lanton, catalogue):
        assert sorted(c.nom for c in alertes_radio.canaux_par_defaut(lanton, "PROD", "MESHCORE")) == [
            "#fr-naq", "#gironde"]
        assert [c.nom for c in alertes_radio.canaux_par_defaut(lanton, "PROD", "MESHTASTIC")] == ["Gironde"]
        assert alertes_radio.slug_canal("Côte-d'Or") == "cote-d-or"

    def test_exceptionnelle_seulement_par_defaut_et_un_message_par_canal(self, create_user, lanton, ares, radios,
                                                                         catalogue):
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

    def test_non_entendu_en_une_minute_la_suivante_reemet(self, lanton, radios, catalogue):
        sh5, sh3, _ = radios
        d = alertes_radio.lancer(catalogue["gironde"], "SEISME:x:EXCEPTIONNEL", "ALERTE essai", "75", "PROD",
                                 institution=lanton)
        assert alertes_radio.verifier(d.pk) == "REEMISE"
        premier, second = MessageCanalMeshCore.objects.order_by("date_creation")
        assert premier.statut == StatutMessageMesh.ECHEC and premier.compagnon_id == sh5.id
        assert second.compagnon_id == sh3.id and second.statut == StatutMessageMesh.EN_ATTENTE

        # SH3 a été entendue par les relais : c'est fini.
        MessageCanalMeshCore.objects.filter(pk=second.pk).update(echo_le=timezone.now())
        assert alertes_radio.verifier(d.pk) == "ENTENDUE"
        assert MessageCanalMeshCore.objects.count() == 2

    def test_toutes_essayees_sans_echo_non_confirmee(self, lanton, radios, catalogue):
        d = alertes_radio.lancer(catalogue["naq"], "k", "ALERTE", "75", "PROD", institution=lanton)
        assert alertes_radio.verifier(d.pk) == "REEMISE"
        assert alertes_radio.verifier(d.pk) == DiffusionAlerteRadio.NON_CONFIRMEE

    def test_meshtastic_entendu_par_une_autre_passerelle(self, lanton, radios, catalogue):
        autre = CompagnonMeshtastic.objects.create(nom="Assista-Crise-Bridge", node_num=9, actif=True)
        d = alertes_radio.lancer(catalogue["Gironde"], "k2", "ALERTE EXCEPTIONNELLE orage", "75", "PROD",
                                 institution=lanton)
        canal = MessageCanalMeshtastic.objects.get().canal
        MessageCanalMeshtastic.objects.create(canal=canal, compagnon=autre, direction=DirectionMessageMesh.ENTRANT,
                                              contenu="Assista-Crise: ALERTE EXCEPTIONNELLE orage")
        assert alertes_radio.verifier(d.pk) == "ENTENDUE"

    def test_seule_la_passerelle_designee_emet_en_brut(self, lanton, radios, create_user, catalogue):
        sh5, sh3, _ = radios
        alertes_radio.lancer(catalogue["gironde"], "k3", "ALERTE EXCEPTIONNELLE", "75", "PROD", institution=lanton)
        pont = create_user(username="pont@test.fr", email="pont@test.fr", type="UTIL_SIMPLE", compte_service_pont=True)
        client = _client(pont)
        url = "/api/messages-canal-meshcore/a-envoyer/"
        assert [e["contenu"] for e in client.get(url, {"compagnon": str(sh5.id)}).json()] == ["ALERTE EXCEPTIONNELLE"]
        assert client.get(url, {"compagnon": str(sh3.id)}).json() == []

    def test_un_canal_par_ses_passerelles_sans_repli(self, lanton, radios, catalogue):
        """#landes par SH3 seule : réglé par l'administrateur, sans repli sur la région."""
        sh5, sh3, _ = radios
        landes = catalogue["landes"]
        PasserelleAlerte.objects.create(region_code="75", protocole="MESHCORE", canal=landes, compagnon_meshcore=sh3)
        assert alertes_radio.passerelles("75", "MESHCORE", "PROD", lanton, landes)[:2] == [sh3, sh5]
        landes.repli = False
        landes.save()
        assert alertes_radio.passerelles("75", "MESHCORE", "PROD", lanton, landes) == [sh3]
        # La structure le remplace pour ses alertes.
        PasserelleAlerte.objects.create(region_code="75", protocole="MESHCORE", canal=landes, institution=lanton,
                                        compagnon_meshcore=sh5)
        assert alertes_radio.chaine("75", "MESHCORE", "PROD", lanton, landes) == [(sh5, "STRUCTURE")]
        assert alertes_radio.passerelles("75", "MESHCORE", "PROD", None, landes) == [sh3]

    def test_canal_prive_emis_avec_sa_cle(self, lanton, radios):
        cle = "00112233445566778899aabbccddeeff"
        prive = CanalAlerte.objects.create(institution=lanton, protocole="MESHCORE", nom="AlerteBassin",
                                           region_code="75", cle_hex=cle, par_defaut=True)
        alertes_radio.lancer(prive, "k4", "ALERTE", "75", "PROD", institution=lanton)
        message = MessageCanalMeshCore.objects.select_related("canal").get()
        assert message.canal.nom == "AlerteBassin" and message.canal.cle_partagee_hex == cle
        assert alertes_radio.lire_cle("MESHCORE", "ABEiM0RVZneImaq7zN3u/w==") == cle
        with pytest.raises(ValueError):
            alertes_radio.lire_cle("MESHCORE", "zz")


# ── Section « Moyens d'alerte » ─────────────────────────────────────────────────

@pytest.mark.django_db
class TestMoyensAlerte:
    def test_lire_regler_essayer(self, create_user, lanton, radios, catalogue):
        client = _client(_agent(create_user, lanton, "lanton-m"))
        r = client.get(MOYENS, {"institution": str(lanton.pk)}).json()
        assert r["meshcore"] is False and r["niveau"] == "EXCEPTIONNEL" and r["canaux_choisis"] is False
        assert r["region"] == {"code": "75", "nom": "Nouvelle-Aquitaine"}
        mc = {c["nom"]: c for c in r["canaux"]["MESHCORE"]}
        assert mc["#fr-naq"]["choisi"] and mc["#gironde"]["choisi"] and not mc["#landes"]["choisi"]
        assert _noms(mc["#gironde"]["chaine"])[:2] == ["Bureau", "FR40SAUG-SH3"]
        assert mc["#gironde"]["chaine"][0]["origine"] == "REGION"
        assert [p["nom"] for p in r["passerelles"]["MESHCORE"]] == ["Bureau", "FR40SAUG-SH3"]
        assert r["apercu"].startswith("Assista-Crise: ALERTE EXCEPTIONNELLE")

        r = client.post(MOYENS, {"institution": str(lanton.pk), "meshcore": True, "niveau": "TOUT",
                                 "canaux": [mc["#fr-naq"]["id"], mc["#landes"]["id"]]}, format="json").json()
        assert r["meshcore"] is True and r["niveau"] == "TOUT" and r["canaux_choisis"]
        assert sorted(c["nom"] for c in r["canaux"]["MESHCORE"] if c["choisi"]) == ["#fr-naq", "#landes"]
        assert client.post(MOYENS, {"institution": str(lanton.pk), "canaux": ["inconnu"]},
                           format="json").status_code == 400
        # Revenir aux canaux par défaut.
        r = client.post(MOYENS, {"institution": str(lanton.pk), "canaux": None}, format="json").json()
        assert not r["canaux_choisis"]

        r = client.post(MOYENS + "essai/", {"institution": str(lanton.pk), "protocole": "MESHCORE"}, format="json")
        assert r.status_code == 200 and len(r.json()["essai"]) == 2
        assert all(d["essai"] and d["texte"].startswith("ESSAI Assista-Crise") for d in r.json()["essai"])
        # Un seul canal, par une passerelle choisie.
        sh3 = radios[1]
        r = client.post(MOYENS + "essai/", {"institution": str(lanton.pk), "canal": mc["#landes"]["id"],
                                            "passerelle": str(sh3.pk)}, format="json").json()
        assert len(r["essai"]) == 1 and r["essai"][0]["passerelles"][0]["nom"] == "FR40SAUG-SH3"

    def test_ses_canaux_et_ses_passerelles_par_canal(self, create_user, lanton, ares, radios, catalogue):
        client = _client(_agent(create_user, lanton, "lanton-c"))
        mienne = CompagnonMeshCore.objects.create(nom="Radio de Lanton", connexion_type="TCP", institution=lanton,
                                                  actif=True)
        chez_ares = CompagnonMeshCore.objects.create(nom="Radio d'Arès", connexion_type="TCP", institution=ares,
                                                     actif=True)
        r = client.post(MOYENS + "canal/", {"institution": str(lanton.pk), "protocole": "MESHCORE",
                                            "nom": "Bassin", "cle": "zz"}, format="json")
        assert r.status_code == 400
        r = client.post(MOYENS + "canal/", {"institution": str(lanton.pk), "protocole": "MESHCORE",
                                            "nom": "Bassin d'Arcachon"}, format="json").json()
        bassin = next(c for c in r["canaux"]["MESHCORE"] if c["nom"] == "#bassin-d-arcachon")
        assert bassin["origine"] == "STRUCTURE" and bassin["choisi"] and not bassin["prive"]
        r = client.post(MOYENS + "canal/", {"institution": str(lanton.pk), "id": bassin["id"],
                                            "cle": "00112233445566778899aabbccddeeff", "nom": "Bassin"},
                        format="json").json()
        bassin = next(c for c in r["canaux"]["MESHCORE"] if c["id"] == bassin["id"])
        assert bassin["prive"] and bassin["nom"] == "Bassin" and "cle" not in bassin and "cle_hex" not in bassin

        # Passerelles de #gironde pour ses alertes : sa radio puis SH3 ; pas celle d'Arès.
        gironde = str(catalogue["gironde"].id)
        sh3 = radios[1]
        assert client.post(MOYENS + "canal/passerelles/", {"institution": str(lanton.pk), "canal": gironde,
                                                           "passerelles": [str(chez_ares.pk)]},
                           format="json").status_code == 400
        r = client.post(MOYENS + "canal/passerelles/", {"institution": str(lanton.pk), "canal": gironde,
                                                        "passerelles": [str(mienne.pk), str(sh3.pk)]},
                        format="json").json()
        g = next(c for c in r["canaux"]["MESHCORE"] if c["id"] == gironde)
        assert g["reglage"] == "STRUCTURE" and g["mes_passerelles"] == [str(mienne.pk), str(sh3.pk)]
        assert [(c["nom"], c["origine"]) for c in g["chaine"][:3]] == [
            ("Radio de Lanton", "STRUCTURE"), ("FR40SAUG-SH3", "STRUCTURE"), ("Bureau", "REGION")]
        r = client.post(MOYENS + "canal/passerelles/", {"institution": str(lanton.pk), "canal": gironde,
                                                        "passerelles": []}, format="json").json()
        assert next(c for c in r["canaux"]["MESHCORE"] if c["id"] == gironde)["reglage"] is None

        r = client.delete(MOYENS + f"canal/?institution={lanton.pk}&id={bassin['id']}").json()
        assert all(c["id"] != bassin["id"] for c in r["canaux"]["MESHCORE"])
        assert client.delete(MOYENS + f"canal/?institution={lanton.pk}&id={gironde}").status_code == 400

    def test_le_catalogue_reprend_les_canaux_de_ses_radios(self, create_user, lanton, radios, catalogue):
        client = _client(_agent(create_user, lanton, "lanton-i"))
        mienne = CompagnonMeshCore.objects.create(nom="Radio de Lanton", connexion_type="TCP", institution=lanton,
                                                  actif=True, dernier_etat="CONNECTE")
        cle = "aabbccddeeff00112233445566778899"
        prive = CanalMeshCore.objects.create(nom="Lanton-PC", cle_partagee_hex=cle, institution=lanton)
        public = CanalMeshCore.objects.create(nom="#gironde", cle_partagee_hex=CanalMeshCore.derive_cle_publique("#gironde"))
        ProvisionCanalMeshCore.objects.create(canal=prive, compagnon=mienne, canal_idx=1)
        ProvisionCanalMeshCore.objects.create(canal=public, compagnon=mienne, canal_idx=2)
        radio_mt = CompagnonMeshtastic.objects.create(nom="T-Echo Lanton", node_num=33, actif=True, institution=lanton)
        CanalMeshtastic.objects.create(nom="LantonOps", psk_hex="11" * 16, compagnon=radio_mt, institution=lanton)

        r = client.get(MOYENS, {"institution": str(lanton.pk)}).json()
        mc = {c["nom"]: c for c in r["canaux"]["MESHCORE"]}
        assert mc["Lanton-PC"]["origine"] == "RADIO" and mc["Lanton-PC"]["prive"]
        assert not mc["Lanton-PC"]["choisi"]                      # repris, mais pas proposé d'office
        assert mc["Lanton-PC"]["installe_sur"] == ["Radio de Lanton"]
        assert list(mc).count("#gironde") == 1                    # le canal généraliste n'est pas doublé
        assert mc["#gironde"]["chaine"][0] == {**mc["#gironde"]["chaine"][0], "nom": "Radio de Lanton",
                                               "origine": "INSTALLE"}
        assert [c["nom"] for c in r["canaux"]["MESHTASTIC"] if c["origine"] == "RADIO"] == ["LantonOps"]

        # Choisi, il part sur le canal de la radio (sa clé), par la radio où il est installé.
        MoyensAlerteRadio.objects.filter(institution=lanton).delete()
        client.post(MOYENS, {"institution": str(lanton.pk), "meshcore": True, "canaux": [mc["Lanton-PC"]["id"]]},
                    format="json")
        alertes_radio.lancer(CanalAlerte.objects.get(pk=mc["Lanton-PC"]["id"]), "k5", "ALERTE", "75", "PROD",
                             institution=lanton)
        message = MessageCanalMeshCore.objects.get()
        assert message.canal_id == prive.id and message.compagnon_id == mienne.id

        # Retiré, il ne revient pas au relevé suivant ; on peut le remettre.
        r = client.delete(MOYENS + f"canal/?institution={lanton.pk}&id={mc['Lanton-PC']['id']}").json()
        assert "Lanton-PC" not in _noms(r["canaux"]["MESHCORE"])
        assert _noms(r["canaux_retires"]) == ["Lanton-PC"]
        r = client.delete(MOYENS + f"canal/?institution={lanton.pk}&id={mc['Lanton-PC']['id']}&remettre=1").json()
        assert "Lanton-PC" in _noms(r["canaux"]["MESHCORE"])

    def test_ajouter_sa_passerelle_en_secours(self, create_user, lanton, ares, radios, catalogue):
        client = _client(_agent(create_user, lanton, "lanton-s"))
        mienne = CompagnonMeshCore.objects.create(nom="Radio de Lanton", connexion_type="TCP", institution=lanton,
                                                  actif=True)
        autre = CompagnonMeshCore.objects.create(nom="Radio d'Arès", connexion_type="TCP", institution=ares, actif=True)
        r = client.get(MOYENS, {"institution": str(lanton.pk)}).json()
        assert _noms(r["mes_radios"]["MESHCORE"]) == ["Radio de Lanton"]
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


# ── Administration : le catalogue d'une région ───────────────────────────────

@pytest.mark.django_db
class TestCatalogueAdmin:
    def test_reserve_a_l_administrateur(self, create_user, lanton, catalogue):
        client = _client(_agent(create_user, lanton, "lanton-x"))
        assert client.get(CATALOGUE, {"region": "75"}).status_code == 403

    def test_canaux_et_passerelles(self, create_user, radios, catalogue):
        sh5, sh3, _ = radios
        client = _client(create_user(username="admin-canaux@x.fr", email="admin-canaux@x.fr", type="ADMIN"))
        r = client.get(CATALOGUE, {"region": "75"}).json()
        assert r["region"]["nom"] == "Nouvelle-Aquitaine" and "#landes" in _noms(r["canaux"]["MESHCORE"])
        assert _noms(r["chaine"]["MESHCORE"]) == ["Bureau", "FR40SAUG-SH3"]

        # #landes par SH3 seule, sans repli.
        landes = str(catalogue["landes"].id)
        r = client.post(CATALOGUE + "passerelles/", {"canal": landes, "passerelles": [str(sh3.pk)]},
                        format="json").json()
        client.post(CATALOGUE, {"id": landes, "repli": False}, format="json")
        assert alertes_radio.passerelles("75", "MESHCORE", "PROD", None, CanalAlerte.objects.get(pk=landes)) == [sh3]

        # Un canal privé ajouté, modifié, supprimé ; la clé n'est jamais renvoyée.
        r = client.post(CATALOGUE, {"region": "75", "protocole": "MESHTASTIC", "nom": "NAQ-Secours",
                                    "cle": "ESIzRFVmd4iZqrvM3e7/AA==", "departement": "33"}, format="json")
        assert r.status_code == 200, r.json()
        canal = next(c for c in r.json()["canaux"]["MESHTASTIC"] if c["nom"] == "NAQ-Secours")
        assert canal["prive"] and canal["departement"] == "33" and "cle_hex" not in canal
        assert client.post(CATALOGUE, {"region": "75", "protocole": "MESHTASTIC", "nom": "NAQ-Secours"},
                           format="json").status_code == 400          # doublon
        assert client.post(CATALOGUE, {"id": canal["id"], "departement": "42"}, format="json").status_code == 400
        r = client.delete(CATALOGUE + f"?id={canal['id']}").json()
        assert "NAQ-Secours" not in _noms(r["canaux"]["MESHTASTIC"])

        # La chaîne de la région, réordonnée.
        r = client.post(CATALOGUE + "passerelles/", {"region": "75", "protocole": "MESHCORE",
                                                     "passerelles": [str(sh3.pk), str(sh5.pk)]}, format="json").json()
        assert _noms(r["chaine"]["MESHCORE"]) == ["FR40SAUG-SH3", "Bureau"]
