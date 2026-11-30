"""Consultations répétées à l'identique (AuditTraceMiddleware, 30/11/2026) : la relève d'un
téléphone relit les mêmes listes chaque minute. Une redite de moins de 15 min, mêmes fiches
exposées, n'écrit pas de ligne ; tout changement de ce qui est vu en écrit une."""
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from core.models import AuditLog, Crisis


@pytest.fixture
def dedoublonnage(settings):
    settings.AUDIT_LECTURE_DEDOUBLONNAGE_S = 900
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def lecteur(create_user):
    return create_user(username="redite@exemple.fr", email="redite@exemple.fr", type="UTIL_SIMPLE")


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _lectures():
    return AuditLog.objects.filter(action__code="LECTURE", objet_type="Crisis").count()


def _crise(nom):
    return Crisis.objects.create(name=nom, type="INONDATION", location="POINT (4.5 45.5)")


@pytest.mark.django_db
class TestDedoublonnage:

    def test_une_redite_a_l_identique_n_ecrit_pas_de_ligne(self, dedoublonnage, lecteur):
        _crise("Crue du Gier")
        client = _client(lecteur)
        avant = _lectures()
        for _ in range(5):
            assert client.get("/api/crises/").status_code == 200
        assert _lectures() == avant + 1

    def test_une_fiche_nouvelle_ecrit_une_ligne(self, dedoublonnage, lecteur):
        _crise("Crue du Gier")
        client = _client(lecteur)
        avant = _lectures()
        client.get("/api/crises/")
        _crise("Feu de la Barollière")
        client.get("/api/crises/")
        client.get("/api/crises/")
        assert _lectures() == avant + 2
        derniere = AuditLog.objects.filter(action__code="LECTURE", objet_type="Crisis").latest("date_action")
        assert len(derniere.objets_ids) == 2

    def test_chacun_sa_ligne(self, dedoublonnage, lecteur, create_user):
        _crise("Crue du Gier")
        autre = create_user(username="autre@exemple.fr", email="autre@exemple.fr", type="UTIL_SIMPLE")
        avant = _lectures()
        _client(lecteur).get("/api/crises/")
        _client(autre).get("/api/crises/")
        assert _lectures() == avant + 2

    def test_d_autres_parametres_ecrivent_une_ligne(self, dedoublonnage, lecteur):
        _crise("Crue du Gier")
        client = _client(lecteur)
        avant = _lectures()
        client.get("/api/crises/")
        client.get("/api/crises/?q=gier")
        assert _lectures() == avant + 2

    def test_passe_le_delai_la_ligne_revient(self, dedoublonnage, lecteur):
        _crise("Crue du Gier")
        client = _client(lecteur)
        avant = _lectures()
        client.get("/api/crises/")
        cache.clear()                    # le repère a expiré
        client.get("/api/crises/")
        assert _lectures() == avant + 2

    def test_rien_de_lisible_dans_le_repere(self, dedoublonnage, lecteur, monkeypatch):
        crise = _crise("Crue du Gier")
        notes = []
        vrai_set = cache.set
        monkeypatch.setattr(cache, "set", lambda cle, valeur, *a, **k: (notes.append((cle, valeur)), vrai_set(cle, valeur, *a, **k)))
        _client(lecteur).get("/api/crises/")
        reperes = [(c, v) for c, v in notes if str(c).startswith("audit-lecture:")]
        assert len(reperes) == 1
        cle, valeur = reperes[0]
        for lisible in (str(lecteur.pk), str(crise.id), "crises", "redite"):
            assert lisible not in cle and lisible not in str(valeur)

    def test_sans_reglage_une_ligne_par_consultation(self, settings, lecteur):
        settings.AUDIT_LECTURE_DEDOUBLONNAGE_S = 0
        _crise("Crue du Gier")
        client = _client(lecteur)
        avant = _lectures()
        client.get("/api/crises/")
        client.get("/api/crises/")
        assert _lectures() == avant + 2
