"""Plan de canaux phonie : talkies PMR446 et CB (13/12/2026, core/phonie.py)."""
from types import SimpleNamespace

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core import phonie
from core.models import ContactInstitution, Institution, InstitutionType, Team


def _u(pmr=None, code=0, cb=None, modulation="FM"):
    return SimpleNamespace(phonie_pmr446_canal=pmr, phonie_pmr446_code=code, phonie_cb_canal=cb,
                           phonie_cb_modulation=modulation)


class TestTables:

    def test_frequences(self):
        assert phonie.frequence_pmr446(1) == 446.00625
        assert phonie.frequence_pmr446(8) == 446.09375
        assert list(phonie.PMR446_CANAUX) == list(range(1, 9))
        assert phonie.frequence_cb(1) == 26.965
        assert phonie.frequence_cb(19) == 27.185
        # Le 23 est au-dessus du 24 et du 25 (plan CEPT).
        assert phonie.frequence_cb(23) == 27.255 and phonie.frequence_cb(24) == 27.235
        assert phonie.frequence_cb(40) == 27.405
        assert len(phonie.CTCSS_HZ) == 38 and phonie.tonalite(1) == 67.0 and phonie.tonalite(38) == 250.3

    def test_libelles(self):
        u = _u(5, 12, 22)
        assert phonie.libelle(u) == "PMR446 canal 5 code 12 · CB canal 22 FM"
        assert phonie.libelle_detaille(u) == ("PMR446 canal 5 (446,05625 MHz), code 12 (100,0 Hz) · "
                                              "CB canal 22 FM (27,225 MHz)")
        assert phonie.libelle(_u()) == ""

    def test_avertissements(self):
        assert phonie.avertissements_reglage(_u(1, 0))
        assert not phonie.avertissements_reglage(_u(2, 0))
        assert "urgence" in phonie.avertissements_reglage(_u(cb=9))[0]
        assert "routiers" in phonie.avertissements_reglage(_u(cb=19))[0]

    def test_valider(self):
        assert phonie.valider({"phonie_pmr446_canal": "4", "phonie_pmr446_code": None, "phonie_cb_canal": "",
                               "phonie_cb_modulation": "usb"}) == {
            "phonie_pmr446_canal": 4, "phonie_pmr446_code": 0, "phonie_cb_canal": None, "phonie_cb_modulation": "USB"}
        for mauvais in ({"phonie_pmr446_canal": 17}, {"phonie_pmr446_code": 39}, {"phonie_cb_canal": 41},
                        {"phonie_cb_modulation": "SSB"}, {"phonie_cb_canal": "dix"}):
            with pytest.raises(ValueError):
                phonie.valider(mauvais)


class TestConflits:

    def test_meme_canal_meme_code_est_une_erreur(self):
        c = phonie.conflits([("A", _u(5, 3)), ("B", _u(5, 3))])
        assert [x["gravite"] for x in c] == ["erreur"]

    def test_meme_canal_codes_differents_est_une_attention(self):
        c = phonie.conflits([("A", _u(5, 3)), ("B", _u(5, 4))])
        assert [x["gravite"] for x in c] == ["attention"]

    def test_cb_partage(self):
        c = phonie.conflits([("A", _u(cb=22)), ("B", _u(cb=22)), ("C", _u(cb=23))])
        assert len(c) == 1 and c[0]["systeme"] == "CB" and c[0]["noms"] == ["A", "B"]

    def test_plan_distinct_sans_conflit(self):
        assert phonie.conflits([("A", _u(2, 1, 1)), ("B", _u(3, 1, 2))]) == []


class TestProposer:

    def test_canaux_distincts_sans_code_hors_canaux_a_eviter(self):
        unites = [_u() for _ in range(7)]
        phonie.proposer(unites, "40243")
        pmr = [u.phonie_pmr446_canal for u in unites]
        cb = [u.phonie_cb_canal for u in unites]
        assert sorted(pmr) == list(range(2, 9))
        assert len(set(cb)) == 7 and not {9, 19} & set(cb)
        assert all(u.phonie_pmr446_code == 0 for u in unites)
        assert phonie.conflits([(str(i), u) for i, u in enumerate(unites)]) == []

    def test_au_dela_de_7_le_canal_est_partage_avec_un_code(self):
        unites = [_u() for _ in range(12)]
        phonie.proposer(unites, "40243")
        assert all(u.phonie_pmr446_canal in range(2, 9) for u in unites)
        couples = {(u.phonie_pmr446_canal, u.phonie_pmr446_code) for u in unites}
        assert len(couples) == 12
        assert sum(1 for u in unites if u.phonie_pmr446_code) == 5
        assert all(c["gravite"] == "attention"
                   for c in phonie.conflits([(str(i), u) for i, u in enumerate(unites)]) if c["systeme"] == "PMR446")

    def test_les_reglages_existants_sont_gardes_et_evites(self):
        deja = _u(7, 9, 30)
        nouveau = _u()
        modifies = phonie.proposer([deja, nouveau], "")
        assert modifies == [nouveau]
        assert (deja.phonie_pmr446_canal, deja.phonie_cb_canal) == (7, 30)
        assert nouveau.phonie_pmr446_canal != 7 and nouveau.phonie_cb_canal != 30

    def test_deux_communes_ne_partent_pas_du_meme_canal(self):
        a, b = _u(), _u()
        phonie.proposer([a], "40243")
        phonie.proposer([b], "40244")
        assert a.phonie_pmr446_canal != b.phonie_pmr446_canal


# ══ API ══════════════════════════════════════════════════════════════════════

@pytest.fixture
def mairie(db, create_user):
    itype, _ = InstitutionType.objects.get_or_create(code="mairie", defaults={"libelle": "Mairie"})
    commune = Institution.objects.create(nom="Mairie de Phonie", type=itype, commune_code="40243")
    elu = create_user(username="elu@phonie.test", email="elu@phonie.test", type="AUT_LOCALE")
    elu.institution = commune
    elu.save(update_fields=["institution"])
    ContactInstitution.objects.create(institution=commune, utilisateur=elu, actif=True, contact_principal=True)
    client = APIClient()
    client.force_authenticate(user=elu)
    guidage = Team.objects.create(name="Guidage", institution=commune, environment=commune.environment)
    appui = Team.objects.create(name="Appui", institution=commune, environment=commune.environment)
    return {"commune": commune, "client": client, "elu": elu, "guidage": guidage, "appui": appui}


@pytest.mark.django_db
class TestApiPlan:

    def test_plan_vide_puis_proposition(self, mairie):
        c = mairie["client"]
        r = c.get(reverse("phonie-plan"))
        assert r.status_code == 200, r.data
        assert r.data["institution"]["nom"] == "Mairie de Phonie"
        assert r.data["cellule"]["pmr446"] is None
        assert [e["nom"] for e in r.data["equipes"]] == ["Appui", "Guidage"]
        assert len(r.data["tables"]["pmr446"]) == 16 and len(r.data["tables"]["cb"]) == 40

        r = c.post(reverse("phonie-proposer"), {"institution": str(mairie["commune"].id)}, format="json")
        assert r.status_code == 200, r.data
        assert r.data["cellule"]["pmr446"]["canal"] and r.data["cellule"]["cb"]["canal"]
        assert all(e["pmr446"] and e["cb"] for e in r.data["equipes"])
        assert r.data["conflits"] == []
        mairie["guidage"].refresh_from_db()
        assert mairie["guidage"].phonie_pmr446_canal is not None

    def test_cellule_et_equipe_se_reglent_a_la_main(self, mairie):
        c = mairie["client"]
        r = c.patch(reverse("phonie-cellule"), {"institution": str(mairie["commune"].id),
                                                "phonie_pmr446_canal": 3, "phonie_pmr446_code": 5}, format="json")
        assert r.status_code == 200 and r.data["cellule"]["libelle"] == "PMR446 canal 3 code 5"
        r = c.patch(reverse("team-detail", args=[mairie["guidage"].id]),
                    {"phonie_pmr446_canal": 3, "phonie_pmr446_code": 5, "phonie_cb_canal": 9}, format="json")
        assert r.status_code == 200, r.data
        assert r.data["phonie"]["libelle"] == "PMR446 canal 3 code 5 · CB canal 9 FM"
        assert r.data["phonie"]["avertissements"]
        plan = c.get(reverse("phonie-plan")).data
        assert [x["gravite"] for x in plan["conflits"]] == ["erreur"]

    def test_saisie_hors_bornes_refusee(self, mairie):
        c = mairie["client"]
        r = c.patch(reverse("phonie-cellule"), {"institution": str(mairie["commune"].id), "phonie_cb_canal": 41},
                    format="json")
        assert r.status_code == 400 and "1 à 40" in r.data["phonie"][0]
        r = c.patch(reverse("team-detail", args=[mairie["guidage"].id]), {"phonie_pmr446_code": 39}, format="json")
        assert r.status_code == 400

    def test_institution_d_autrui_introuvable(self, mairie, create_user):
        itype = mairie["commune"].type
        autre = Institution.objects.create(nom="Mairie Voisine", type=itype)
        c = mairie["client"]
        assert c.get(reverse("phonie-plan"), {"institution": str(autre.id)}).status_code == 404
        assert c.post(reverse("phonie-proposer"), {"institution": str(autre.id)}, format="json").status_code == 404
