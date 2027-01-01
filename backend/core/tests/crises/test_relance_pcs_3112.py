"""Liste d'alerte du plan (31/12/2026) : un partenaire muet se relance, sa réponse est signalée
à la commune."""
import datetime

import pytest
from django.contrib.gis.geos import Point
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from core.alertes_pcs import envoyer_notifications, preparer_checklist_pcs
from core.models import (
    ContactInstitution, Crisis, Institution, InstitutionType, InterlocuteurAlertePCS, Notification,
    NotificationAlertePCS, NotificationApplication, StatutNotificationPCS,
)
from core.notifications_application import enregistrer_appareil

URL = "/api/notifications-alerte-pcs/"


@pytest.fixture
def scene(db, create_user):
    itype, _ = InstitutionType.objects.get_or_create(code="MAIRIE", defaults={"libelle": "Mairie"})

    def _mairie(nom, commune):
        institution = Institution.objects.create(nom=nom, type=itype, commune_code=commune)
        agent = create_user(username=f"{commune}@relance.fr", email=f"{commune}@relance.fr", type="AUT_LOCALE")
        agent.institution = institution
        agent.save()
        ContactInstitution.objects.create(institution=institution, utilisateur=agent, actif=True)
        return institution, agent
    mairie, agent = _mairie("Mairie de la relance", "42186")
    _voisine, voisin = _mairie("Mairie voisine", "42207")
    sdis = InterlocuteurAlertePCS.objects.create(nom="Capitaine Untel", organisme="SDIS 42", categorie="SDIS",
                                                 mode_alerte="EMAIL", email="sdis@relance.fr", telephone="0477000000")
    sdis.institutions.add(mairie)
    crise = Crisis.objects.create(name="Crue du Gier", type="INONDATION", location=Point(4.6, 45.5, srid=4326))
    preparer_checklist_pcs(crise, mairie)
    client = APIClient()
    client.force_authenticate(user=agent)
    mail.outbox.clear()
    return {"crise": crise, "ligne": NotificationAlertePCS.objects.get(), "client": client, "agent": agent, "voisin": voisin}


def _envoyer(scene, **extra):
    return scene["client"].post(f"{URL}envoyer_lot/", {
        "crise": str(scene["crise"].id), "notification_ids": [str(scene["ligne"].id)], "message": "Plan activé.", **extra,
    }, format="json").data


def _vieillir(scene, minutes=6):
    NotificationAlertePCS.objects.update(date_envoi_auto=timezone.now() - datetime.timedelta(minutes=minutes))


def test_la_relance_se_demande_se_date_et_respecte_cinq_minutes(scene):
    premier = _envoyer(scene)
    assert premier["traitees"] == 1 and premier["notifications"][0]["nombre_envois"] == 1
    assert premier["notifications"][0]["peut_relancer"] is True
    _vieillir(scene)
    assert _envoyer(scene)["traitees"] == 0                                   # sans demande explicite, rien
    relance = _envoyer(scene, relancer=True)
    assert relance["traitees"] == 1 and relance["notifications"][0]["nombre_envois"] == 2
    double = _envoyer(scene, relancer=True)
    assert (double["traitees"], double["ignorees"]) == (0, 1)
    assert len(mail.outbox) == 2
    ligne = NotificationAlertePCS.objects.get()
    assert len(ligne.dates_envois) == 2 and ligne.dates_envois[-1] == ligne.date_envoi_auto.isoformat()


def test_deux_envois_lus_au_meme_moment_n_en_font_qu_un(scene, rf):
    requete = rf.post("/")
    requete.user = scene["agent"]
    a, b = NotificationAlertePCS.objects.get(), NotificationAlertePCS.objects.get()
    assert envoyer_notifications(requete, [a], "Texte") == 1
    assert envoyer_notifications(requete, [b], "Texte") == 0       # `b` se croit encore en attente
    assert len(mail.outbox) == 1


def test_une_ligne_d_avant_garde_son_premier_envoi_dans_le_compte(scene):
    NotificationAlertePCS.objects.update(statut="ENVOYE_AUTO", date_envoi_auto=timezone.now() - datetime.timedelta(hours=1))
    assert _envoyer(scene, relancer=True)["notifications"][0]["nombre_envois"] == 2


@pytest.mark.parametrize("statut", ["CONFIRME_PAR_CONTACT", "CONFIRME_MANUEL"])
def test_un_contact_qui_a_confirme_n_est_jamais_relance(scene, statut):
    NotificationAlertePCS.objects.update(statut=statut)
    assert _envoyer(scene, relancer=True)["traitees"] == 0 and mail.outbox == []


def test_le_circuit_des_points_d_eau_n_est_pas_relance_d_ici(scene):
    _envoyer(scene)
    _vieillir(scene)
    NotificationAlertePCS.objects.update(motif="POINT_EAU")
    assert _envoyer(scene, relancer=True)["traitees"] == 0 and len(mail.outbox) == 1


def test_un_echec_se_retente_tout_de_suite(scene, monkeypatch):
    with monkeypatch.context() as m:
        def panne(*a, **k):
            raise OSError("relais injoignable")
        m.setattr("core.alertes_pcs.send_mail_env_aware", panne)
        assert _envoyer(scene)["notifications"][0]["statut"] == "ECHEC_AUTO"
    r = _envoyer(scene)
    assert r["traitees"] == 1 and r["notifications"][0]["nombre_envois"] == 1


def test_marquer_prevenu_une_ligne_partie_mais_pas_celle_qui_a_repondu(scene):
    _envoyer(scene)
    adresse = f"{URL}{scene['ligne'].id}/confirmer/"
    assert scene["client"].post(adresse).data["statut"] == StatutNotificationPCS.CONFIRME_MANUEL
    NotificationAlertePCS.objects.update(statut="CONFIRME_PAR_CONTACT")
    assert scene["client"].post(adresse).data["statut"] == StatutNotificationPCS.CONFIRME_PAR_CONTACT


@pytest.mark.parametrize("reponse,urgent", [("MERCI_RAPPELER", True), ("PAS_DE_RAPPEL", False)])
def test_la_reponse_previent_la_commune_une_seule_fois(scene, reponse, urgent):
    enregistrer_appareil(scene["agent"], "installation-relance")
    adresse = f"/api/accuser-reception-pcs/{scene['ligne'].token_confirmation}/"
    corps = {"reponse": reponse, "commentaire": "Joignable au 06 11 22 33 44"}
    assert APIClient().post(adresse, corps, format="json").status_code == 200
    assert APIClient().post(adresse, corps, format="json").status_code == 400       # lien rejoué
    (cloche,) = Notification.objects.filter(utilisateur=scene["agent"])
    assert "SDIS 42" in cloche.titre and ("rappelé" in cloche.titre) is urgent
    assert "06 11" not in cloche.message and "Untel" not in cloche.titre + cloche.message
    assert NotificationApplication.objects.get(utilisateur=scene["agent"]).urgent is urgent
    assert not Notification.objects.filter(utilisateur=scene["voisin"]).exists()
    (ligne,) = scene["client"].get(f"{URL}?crise={scene['crise'].id}").data
    assert (ligne["reponse_contact"], ligne["commentaire_contact"]) == (reponse, corps["commentaire"])


def test_sur_une_crise_d_essai_la_notification_porte_la_marque(scene):
    Crisis.objects.update(essai=True)
    APIClient().post(f"/api/accuser-reception-pcs/{scene['ligne'].token_confirmation}/", {"reponse": "MERCI_RAPPELER"}, format="json")
    assert Notification.objects.get(utilisateur=scene["agent"]).titre.startswith("[EXERCICE EXERCICE EXERCICE]")


@pytest.mark.django_db
def test_le_jeton_du_partenaire_ne_sort_pas_de_l_api(scene):
    reponse = scene["client"].get(URL, {"crise": str(scene["crise"].id)})
    assert reponse.status_code == 200
    assert str(scene["ligne"].id) in reponse.content.decode()
    assert "token_confirmation" not in reponse.content.decode()
    assert scene["ligne"].token_confirmation not in reponse.content.decode()
