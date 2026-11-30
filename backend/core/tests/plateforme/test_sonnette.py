"""La sonnette (core/sonnette.py, 30/11/2026) : qui est prévenu de quoi, et rien de lisible."""
import json

import pytest

from core import sonnette
from core.models import Conversation, Crisis, Dossier, MessageConversation, Mission, NotificationApplication, Team


class FauxRedis:
    """Comme Redis pour ce qui nous sert : script de numérotation, tuyau, publication."""
    def __init__(self):
        self.publies = []
        self.compteurs = {}

    def pipeline(self, transaction=False):
        return self

    def register_script(self, source):
        def script(keys, args, client=None):
            n = self.compteurs[keys[0]] = self.compteurs.get(keys[0], 0) + 1
            self.publies.append((args[0], {**json.loads(args[1]), "n": n}))
        return script

    def execute(self):
        pass

    def pour(self, uid, avec_numero=False):
        return [m if avec_numero else {k: v for k, v in m.items() if k != "n"}
                for c, m in self.publies if c == f"sonnette:{uid}"]


@pytest.fixture
def cloche(monkeypatch):
    faux = FauxRedis()
    monkeypatch.setattr(sonnette, "_redis", lambda: faux)
    return faux


@pytest.fixture
def equipe(create_user):
    chef = create_user(username="chef@exemple.fr", email="chef@exemple.fr", type="UTIL_SIMPLE")
    membre = create_user(username="membre@exemple.fr", email="membre@exemple.fr", type="UTIL_SIMPLE")
    e = Team.objects.create(name="Alpha", leader=chef)
    e.members.add(membre)
    return e, chef, membre


@pytest.mark.django_db
class TestSonnette:

    def test_un_message_d_equipe_sonne_chez_les_autres(self, cloche, equipe, django_capture_on_commit_callbacks):
        e, chef, membre = equipe
        conv = Conversation.objects.create(genre="EQUIPE", equipe=e)
        with django_capture_on_commit_callbacks(execute=True):
            MessageConversation.objects.create(conversation=conv, auteur=membre, texte="On arrive au pont")
        assert cloche.pour(chef.pk) == [{"sujet": "messages", "equipe": str(e.pk), "conversation": str(conv.pk)}]
        assert cloche.pour(membre.pk) == []          # pas son propre message
        assert "pont" not in json.dumps(cloche.publies)

    def test_une_notification_sonne_chez_son_destinataire(self, cloche, create_user, django_capture_on_commit_callbacks):
        u = create_user(username="n@exemple.fr", email="n@exemple.fr", type="UTIL_SIMPLE")
        with django_capture_on_commit_callbacks(execute=True):
            NotificationApplication.objects.create(utilisateur=u, genre="INFORMATION", titre="Vigilance")
        assert cloche.pour(u.pk) == [{"sujet": "notifications"}]

    def test_une_mission_confiee_a_l_equipe_sonne(self, cloche, equipe, django_capture_on_commit_callbacks):
        e, chef, membre = equipe
        with django_capture_on_commit_callbacks(execute=True):
            m = Mission.objects.create(titre="Sacs de sable")
            m.equipes.add(e)
        assert any(x["sujet"] == "missions" for x in cloche.pour(membre.pk))
        assert any(x["sujet"] == "missions" for x in cloche.pour(chef.pk))

    def test_un_dossier_confie_a_l_equipe_sonne(self, cloche, equipe, django_capture_on_commit_callbacks):
        e, chef, membre = equipe
        crise = Crisis.objects.create(name="Crue du Gier", type="INONDATION", location="POINT (4.5 45.5)")
        with django_capture_on_commit_callbacks(execute=True):
            d = Dossier.objects.create(titre="Cave inondée", equipe=e, crise=crise)
        assert {"sujet": "dossiers", "dossier": str(d.pk), "equipe": str(e.pk)} in cloche.pour(membre.pk)

    def test_entrer_dans_une_equipe_sonne_chez_le_nouveau(self, cloche, equipe, create_user, django_capture_on_commit_callbacks):
        e, _, _ = equipe
        nouveau = create_user(username="nouveau@exemple.fr", email="nouveau@exemple.fr", type="UTIL_SIMPLE")
        with django_capture_on_commit_callbacks(execute=True):
            e.members.add(nouveau)
        assert any(x["sujet"] == "equipes" for x in cloche.pour(nouveau.pk))

    def test_rien_ne_sonne_pour_une_ecriture_annulee(self, cloche, create_user):
        u = create_user(username="a@exemple.fr", email="a@exemple.fr", type="UTIL_SIMPLE")
        NotificationApplication.objects.create(utilisateur=u, genre="INFORMATION", titre="x")
        assert cloche.publies == []                  # la transaction du test n'est jamais validée

    def test_une_panne_de_redis_n_empeche_rien(self, monkeypatch, create_user, django_capture_on_commit_callbacks):
        class EnPanne(FauxRedis):
            def execute(self):
                raise ConnectionError("Redis absent")
        monkeypatch.setattr(sonnette, "_redis", lambda: EnPanne())
        u = create_user(username="p@exemple.fr", email="p@exemple.fr", type="UTIL_SIMPLE")
        with django_capture_on_commit_callbacks(execute=True):
            NotificationApplication.objects.create(utilisateur=u, genre="INFORMATION", titre="x")
        assert NotificationApplication.objects.filter(utilisateur=u).exists()

    def test_sans_redis_configure_rien_ne_part(self, create_user, django_capture_on_commit_callbacks, monkeypatch):
        monkeypatch.delenv("SONNETTE_REDIS_URL", raising=False)
        monkeypatch.setattr(sonnette, "_client", None)
        u = create_user(username="s@exemple.fr", email="s@exemple.fr", type="UTIL_SIMPLE")
        with django_capture_on_commit_callbacks(execute=True) as rappels:
            NotificationApplication.objects.create(utilisateur=u, genre="INFORMATION", titre="x")
        assert not any("_publier" in repr(r) for r in rappels)

    def test_un_sujet_inconnu_est_refuse(self):
        with pytest.raises(ValueError):
            sonnette.sonner(["x"], "n_importe_quoi")


@pytest.mark.django_db
class TestNumerotationEtEtalement:

    def test_chaque_coup_est_numerote_par_personne(self, cloche, create_user, django_capture_on_commit_callbacks):
        u = create_user(username="num@exemple.fr", email="num@exemple.fr", type="UTIL_SIMPLE")
        with django_capture_on_commit_callbacks(execute=True):
            sonnette.sonner([u.pk], "notifications")
            sonnette.sonner([u.pk], "missions")
        assert [m["n"] for m in cloche.pour(u.pk, avec_numero=True)] == [1, 2]

    def test_une_sonnerie_de_masse_est_etalee(self, cloche, django_capture_on_commit_callbacks):
        ids = [f"00000000-0000-0000-0000-{i:012d}" for i in range(500)]
        with django_capture_on_commit_callbacks(execute=True):
            sonnette.sonner(ids, "messages")
        assert cloche.pour(ids[0])[0]["etaler"] == 7
        assert sonnette.etalement(10) == 0 and sonnette.etalement(100_000) == 60
