"""Moyens d'alerte radio : un essai ne se répète pas à la chaîne sur un canal partagé, et une
passerelle de secours coupée par l'administrateur ne se rallume pas d'elle-même (22/12/2026)."""
import pytest

from core.models import CompagnonMeshCore, DiffusionAlerteRadio, PasserelleAlerte
from core.tests.plateforme.test_alertes_radio import (  # noqa: F401
    MOYENS, _agent, _client, catalogue, gironde, lanton, radios,
)


@pytest.mark.django_db
def test_un_second_essai_sur_le_meme_canal_attend(create_user, lanton, radios, catalogue):  # noqa: F811
    client = _client(_agent(create_user, lanton, "lanton-essais"))
    corps = {"institution": str(lanton.pk), "protocole": "MESHCORE"}
    premier = client.post(MOYENS + "essai/", corps, format="json")
    assert premier.status_code == 200 and len(premier.json()["essai"]) == 2
    emis = DiffusionAlerteRadio.objects.count()
    second = client.post(MOYENS + "essai/", corps, format="json")
    assert second.status_code == 429, second.content
    assert DiffusionAlerteRadio.objects.count() == emis


@pytest.mark.django_db
def test_une_passerelle_coupee_par_l_administrateur_ne_se_rallume_pas(create_user, lanton, radios, catalogue):  # noqa: F811
    client = _client(_agent(create_user, lanton, "lanton-secours"))
    mienne = CompagnonMeshCore.objects.create(nom="Radio de Lanton", connexion_type="TCP", institution=lanton, actif=True)
    corps = {"institution": str(lanton.pk), "protocole": "MESHCORE", "compagnon": str(mienne.pk)}
    assert client.post(MOYENS + "passerelle/", corps, format="json").status_code == 200
    passerelle = PasserelleAlerte.objects.get(compagnon_meshcore=mienne)
    PasserelleAlerte.objects.filter(pk=passerelle.pk).update(actif=False)   # l'administrateur la coupe
    r = client.post(MOYENS + "passerelle/", corps, format="json")
    assert r.status_code == 400, r.content
    passerelle.refresh_from_db()
    assert passerelle.actif is False
