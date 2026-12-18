"""Superviseur des ponts MeshCore (01/12/2026) : un pont par fiche active de la page."""
import asyncio
import os

import superviseur as sv

FICHES = [
    {"id": "b", "nom": "Bureau", "connexion_type": "TCP", "tcp_host": "172.16.1.114", "actif": True, "environment": "PROD"},
    {"id": "s", "nom": "FR40SAUG-SH3", "connexion_type": "TCP", "tcp_host": "10.255.255.48", "actif": True, "environment": "PROD"},
    {"id": "x", "nom": "Satellite", "connexion_type": "SERIE", "actif": True, "environment": "PROD"},
    {"id": "o", "nom": "Éteint", "connexion_type": "TCP", "tcp_host": "10.0.0.1", "actif": False, "environment": "PROD"},
    {"id": "d", "nom": "Démo", "connexion_type": "TCP", "tcp_host": "10.0.0.2", "actif": True, "environment": "DEMO"},
    {"id": "v", "nom": "Sans adresse", "connexion_type": "TCP", "tcp_host": "", "actif": True, "environment": "PROD"},
]


def test_seules_les_fiches_actives_reelles_et_joignables_ont_un_pont():
    assert sorted(sv.fiches_a_servir(FICHES, {"TCP"})) == ["b", "s"]
    assert sorted(sv.fiches_a_servir(FICHES, {"TCP", "SERIE"})) == ["b", "s", "x"]


def test_une_fiche_tenue_par_un_satellite_vivant_n_a_pas_de_pont_central():
    """18/12/2026 : SH3 est tenue par le satellite de BURDIGALA ; s'il se tait, le central la reprend."""
    sh3 = {**FICHES[1], "satellite": "sat-1", "satellite_actif": True}
    assert sorted(sv.fiches_a_servir([FICHES[0], sh3], {"TCP"})) == ["b"]
    assert sorted(sv.fiches_a_servir([FICHES[0], {**sh3, "satellite_actif": False}], {"TCP"})) == ["b", "s"]


def test_chaque_pont_recoit_son_identite_et_rien_d_un_autre(tmp_path):
    base = {"DJANGO_API_URL": "http://backend:8000/api", "COMPAGNON_ID": "ancien", "MESHCORE_TCP_HOST": "10.255.255.42",
            "OBSERVATEUR_MQTT_HOTE": "autre", "PONTS_INTERVALLE": "60"}
    env = sv.env_du_pont(base, FICHES[0], str(tmp_path))
    assert env == {"DJANGO_API_URL": "http://backend:8000/api", "COMPAGNON_ID": "b", "COMPAGNON_NOM": "Bureau"}


def test_l_observateur_vient_du_fichier_portant_le_nom_de_la_fiche(tmp_path):
    (tmp_path / "FR40SAUG-SH3.env").write_text("# observateur\nOBSERVATEUR_MQTT_HOTE=mqtt.exemple.invalid\n"
                                               "OBSERVATEUR_MQTT_IATA='BOD'\nAUTRE=ignoree\n", encoding="utf-8")
    env = sv.env_du_pont({}, FICHES[1], str(tmp_path))
    assert env["OBSERVATEUR_MQTT_HOTE"] == "mqtt.exemple.invalid" and env["OBSERVATEUR_MQTT_IATA"] == "BOD"
    assert "AUTRE" not in env
    assert "OBSERVATEUR_MQTT_HOTE" not in sv.env_du_pont({}, FICHES[0], str(tmp_path))


def test_nom_de_fichier():
    assert sv.nom_de_fichier("Satellite gmcposte2 / HP") == "Satellite-gmcposte2-HP"


class FauxPont(sv.Pont):
    arretes = []

    async def arreter(self):
        FauxPont.arretes.append(self.nom)


def test_accorder_arrete_les_fiches_disparues_et_prepare_les_nouvelles(monkeypatch):
    monkeypatch.setattr(sv, "Pont", FauxPont)
    ponts = {"b": FauxPont(FICHES[0]), "o": FauxPont(FICHES[3])}
    asyncio.run(sv.accorder(ponts, sv.fiches_a_servir(FICHES, {"TCP"})))
    assert sorted(ponts) == ["b", "s"] and FauxPont.arretes == ["Éteint"]


def test_relance_espacee_apres_des_arrets_rapproches(monkeypatch):
    p = sv.Pont(FICHES[0])

    class Fini:
        returncode = 1
    for attendu in (20, 40, 80):
        p.processus, p.lance_a = Fini(), sv.time.monotonic()
        p.noter_fin()
        assert p.delai == attendu
    p.processus, p.lance_a = Fini(), sv.time.monotonic() - 3600   # avait tenu une heure
    p.noter_fin()
    assert p.delai == sv.DELAI_MIN


def test_une_ligne_enorme_ne_bloque_pas_le_relais(capsys):
    async def scenario():
        p = sv.Pont(FICHES[0])
        proc = await asyncio.create_subprocess_exec(
            sv.sys.executable, "-c", "import sys; sys.stdout.write('x' * 200000 + '\\nfin\\n'); sys.stdout.flush()",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        await p._relayer(proc)
        await proc.wait()
    asyncio.run(scenario())
    sortie = capsys.readouterr().out.splitlines()
    assert len(sortie) == 2
    assert sortie[0].startswith("[Bureau] xxx") and sortie[0].endswith("(ligne coupée)") and len(sortie[0]) < 4100
    assert sortie[1] == "[Bureau] fin"
