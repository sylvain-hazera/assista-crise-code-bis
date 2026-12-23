"""Appels aux dons : un appel ne sort pas de sa zone, une tâche reprise ne réécrit pas aux
institutions déjà servies, un envoi ne se reçoit qu'une fois (22/12/2026)."""
from decimal import Decimal

import pytest

from core import appels_dons, notifications_dons, stocks
from core.models import (
    AppelAuxDons, ArticleStock, Commune, ContactInstitution, EnvoiDon, Institution, InstitutionType, Notification,
)
from core.tests.outils_chiffre import filtrer_chiffre
from core.tests.stocks.test_appels_dons import _appel, _foyer, _ligne, monde, reseau_prevenu  # noqa: F401
from core.tests.stocks.test_stocks import asso  # noqa: F401


def _appel_ouvert(monde):  # noqa: F811
    Commune.objects.update_or_create(code="69123", defaults={"nom": "Lyon", "centre_latitude": 45.76, "centre_longitude": 4.84})
    Commune.objects.update_or_create(code="59350", defaults={"nom": "Lille", "centre_latitude": 50.63, "centre_longitude": 3.06})
    ContactInstitution.objects.exclude(institution=monde["institution"]).update(contact_principal=False, membre_bureau=True)
    _foyer(monde)
    _appel(monde)
    AppelAuxDons.objects.update(portee_km=None)   # toute la France
    return AppelAuxDons.objects.get()


@pytest.mark.django_db
class TestZone:

    def test_un_appel_de_formation_ne_previent_pas_les_institutions_reelles(self, monde, create_user, mailoutbox):  # noqa: F811
        appel = _appel_ouvert(monde)
        AppelAuxDons.objects.filter(pk=appel.pk).update(environment="DEMO")
        appel.refresh_from_db()
        # Une institution de formation, avec son responsable : elle, peut être prévenue.
        itype = InstitutionType.objects.get(code="ASSO")
        fictive = Institution.objects.create(nom="Association de formation", type=itype, commune_code="69123",
                                             environment="DEMO")
        stagiaire = create_user(username="stagiaire-dons@test.fr", email="stagiaire-dons@test.fr", type="AUT_LOCALE")
        ContactInstitution.objects.create(institution=fictive, utilisateur=stagiaire, actif=True, contact_principal=True)
        avant = set(Notification.objects.values_list("pk", flat=True))
        mailoutbox.clear()

        bilan = notifications_dons.prevenir_le_reseau(appel)

        assert bilan == {"institutions": 1, "personnes": 1}
        appel.refresh_from_db()
        assert appel.institutions_prevenues == [str(fictive.id)]
        nouvelles = Notification.objects.exclude(pk__in=avant)
        assert {n.utilisateur_id for n in nouvelles} == {stagiaire.id}
        # Aucun courriel réel ne part d'un appel de formation.
        assert mailoutbox == []

    def test_un_appel_reel_ne_previent_pas_une_institution_de_formation(self, monde, create_user):  # noqa: F811
        appel = _appel_ouvert(monde)
        itype = InstitutionType.objects.get(code="ASSO")
        fictive = Institution.objects.create(nom="Association de formation", type=itype, commune_code="69123",
                                             environment="DEMO")
        stagiaire = create_user(username="stagiaire2-dons@test.fr", email="stagiaire2-dons@test.fr", type="AUT_LOCALE")
        ContactInstitution.objects.create(institution=fictive, utilisateur=stagiaire, actif=True, contact_principal=True)
        notifications_dons.prevenir_le_reseau(appel)
        appel.refresh_from_db()
        assert str(fictive.id) not in appel.institutions_prevenues and len(appel.institutions_prevenues) == 2
        assert not Notification.objects.filter(utilisateur=stagiaire).exists()


@pytest.mark.django_db
def test_une_tache_interrompue_garde_ce_qui_est_deja_parti(monde, monkeypatch):  # noqa: F811
    appel = _appel_ouvert(monde)
    vrai, appels = notifications_dons.prevenir, []

    def coupe_au_second(**kwargs):
        appels.append(kwargs["vers"])
        if len(appels) == 2:
            raise RuntimeError("tâche tuée en route")
        return vrai(**kwargs)

    monkeypatch.setattr(notifications_dons, "prevenir", coupe_au_second)
    with pytest.raises(RuntimeError):
        notifications_dons.prevenir_le_reseau(appel)
    en_base = AppelAuxDons.objects.get(pk=appel.pk)
    assert en_base.institutions_prevenues == [str(appels[0].id)]
    # La reprise ne sert que celle qui restait.
    monkeypatch.setattr(notifications_dons, "prevenir", vrai)
    assert notifications_dons.prevenir_le_reseau(en_base)["institutions"] == 1


@pytest.mark.django_db
def test_un_envoi_recu_deux_fois_en_meme_temps_n_entre_qu_une_fois_en_stock(monde):  # noqa: F811
    _foyer(monde)
    url = _appel(monde)
    tshirt = _ligne(monde["lyon"].get(url), "T-shirt")["id"]
    engage = monde["lyon"].post(url + "engager/", {"besoin": tshirt, "quantite": 4}, format="json")
    engagement = _ligne(engage, "T-shirt")["engagements"][0]["id"]
    annonce = monde["lyon"].post(url + "annoncer-envoi/", {"engagements": [engagement], "date_expedition": "2026-11-20"},
                                 format="json")
    identifiant = annonce.data["envois"][0]["id"]
    # Deux requêtes ont lu l'envoi « annoncé » avant que l'une ou l'autre n'écrive.
    premiere, seconde = EnvoiDon.objects.get(pk=identifiant), EnvoiDon.objects.get(pk=identifiant)
    appels_dons.recevoir(premiere, {}, depot=monde["local"])
    with pytest.raises(stocks.ErreurStock):
        appels_dons.recevoir(seconde, {}, depot=monde["local"])
    article = filtrer_chiffre(ArticleStock.objects.filter(), designation="T-shirt, homme, L").get()
    assert stocks.quantite_en_stock(article, monde["local"]) == Decimal("4")
