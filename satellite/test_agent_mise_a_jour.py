"""Tests de l'agent de mise à jour.

Ce qui est RÉEL ici : git (deux dépôts temporaires, un « origin » et sa copie sur le
satellite) et les signatures (`ssh-keygen` signe et vérifie pour de vrai, avec des clés
créées pour le test). Ce qui est simulé : Docker, `installer.sh` et le central.

Ce que ces tests tiennent, par ordre d'importance :

1. **Sans signature valide, RIEN ne bouge** — ni le code, ni Docker.
2. **Pas de retour en arrière**, même vers une version correctement signée.
3. **On construit avant de remplacer** : une construction ratée remet le code d'avant.
4. **Un ordre annulé n'est pas exécuté.**
5. **Le compte rendu final n'est jamais perdu**, même central injoignable.
"""
import sys
import json
import subprocess
import urllib.error
from pathlib import Path

import pytest

import agent_mise_a_jour as agent


def _git(depot, *arguments):
    resultat = subprocess.run(
        ["git", "-C", str(depot), "-c", "user.name=Essai", "-c", "user.email=essai@exemple.test",
         "-c", "commit.gpgsign=false", *arguments],
        capture_output=True, check=True)
    return resultat.stdout.decode().strip()


def _commit(depot, fichier, contenu):
    (Path(depot) / fichier).write_text(contenu, encoding="utf-8")
    _git(depot, "add", fichier)
    _git(depot, "commit", "-q", "-m", f"modifie {fichier}")
    return _git(depot, "rev-parse", "HEAD")


def _signer(cle, commit, espace=agent.ESPACE_DE_NOMS):
    return subprocess.run(
        ["ssh-keygen", "-Y", "sign", "-f", str(cle), "-n", espace],
        input=agent.message_a_signer(commit), capture_output=True, check=True).stdout.decode()


@pytest.fixture
def cles(tmp_path):
    """La clé du responsable, et celle de quelqu'un d'autre."""
    for nom in ("responsable", "intrus"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", nom,
                        "-f", str(tmp_path / nom)], check=True)
    return tmp_path / "responsable", tmp_path / "intrus"


@pytest.fixture
def depots(tmp_path):
    """`origin` avec trois versions ; le satellite est installé sur la deuxième."""
    origine = tmp_path / "origine"
    origine.mkdir()
    _git(origine, "init", "-q", "-b", "main")
    (origine / "satellite").mkdir()
    v1 = _commit(origine, "satellite/version.txt", "1")
    v2 = _commit(origine, "satellite/version.txt", "2")
    local = tmp_path / "satellite-installe"
    subprocess.run(["git", "clone", "-q", str(origine), str(local)], check=True)
    v3 = _commit(origine, "satellite/version.txt", "3")
    (local / "satellite" / ".profil").write_text("full", encoding="utf-8")
    return {"origine": origine, "local": local, "v1": v1, "v2": v2, "v3": v3}


class CentralFactice:
    def __init__(self, accepte=True, en_panne=False):
        self.rapports = []
        self.accepte = accepte
        self.en_panne = en_panne
        self.ordre_a_rendre = None

    def ordre(self, version_installee):
        self.version_vue = version_installee
        return self.ordre_a_rendre

    def rapport(self, ordre_id, statut, etape, journal="", version=""):
        if self.en_panne:
            raise urllib.error.URLError("central injoignable")
        self.rapports.append((statut, etape, version))
        return self.accepte


class MachineFactice(agent.Machine):
    """Git réel ; Docker, installer.sh, sauvegarde et santé simulés."""

    def __init__(self, repertoire, construction=0, demarrage=0, sante=(True, "")):
        super().__init__(repertoire)
        self.codes = {"build": construction, "demarrer": demarrage}
        self.sante = sante
        self.appels = []

    def lancer(self, commande, cwd=None, delai=600, entree=None):
        commande = [str(c) for c in commande]
        if commande[0] == "docker":
            self.appels.append("docker " + commande[-1])
            return self.codes["build"], "sortie de construction"
        if commande[0].endswith("installer.sh"):
            self.appels.append("installer.sh " + commande[1])
            return self.codes["demarrer"], ""
        return super().lancer(commande, cwd, delai, entree)

    def sauvegarder_la_base(self, env, commit):
        self.appels.append("sauvegarde")
        fichier = self.satellite / "sauvegardes" / "essai.sql.gz"
        fichier.parent.mkdir(exist_ok=True)
        fichier.write_bytes(b"sauvegarde factice")
        return fichier

    def en_bonne_sante(self, env, attente=0, pause=None):
        return self.sante

    def espace_libre_go(self):
        return 50

    def restaurer_la_base(self, env, sauvegarde, horodatage=None):
        # La vraie est essayée contre un PostgreSQL réel, hors de cette suite (elle demande
        # Docker) : voir satellite/README.md.
        self.appels.append("restauration " + Path(sauvegarde).name)
        return "assista-db_avant_essai"


@pytest.fixture
def poste(depots, cles, tmp_path):
    """Le satellite prêt : machine, clé publique gardée sur place, fabrique d'ordres."""
    cle_gardee = tmp_path / "cle-gardee.pub"
    cle_gardee.write_text(Path(str(cles[0]) + ".pub").read_text(), encoding="utf-8")

    def ordre(commit, cle=cles[0], **surcharge):
        return {"id": "ordre-1", "commit": commit, "signature": _signer(cle, commit),
                **surcharge}

    return {"dossier": depots["local"] / "satellite", "cle": cle_gardee, "ordre": ordre,
            **depots}


def _appliquer(poste, ordre, central=None, **machine):
    central = central or CentralFactice()
    m = MachineFactice(poste["dossier"], **machine)
    return agent.appliquer(ordre, central, m, {}, poste["cle"]), central, m


class TestLaSignatureAvantTout:

    def test_une_version_signee_est_installee(self, poste):
        resultat, central, machine = _appliquer(poste, poste["ordre"](poste["v3"]))
        assert resultat == ("REUSSIE", "Mise à jour terminée.", poste["v3"])
        assert machine.commit_installe() == poste["v3"]
        # L'ordre des gestes : sauvegarde, construction, PUIS redémarrage.
        # Puis le ménage du cache de construction (05/12/2026).
        assert machine.appels == ["sauvegarde", "docker build", "installer.sh demarrer",
                                  "docker until=24h", "docker -f"]
        assert central.rapports[0][0] == "EN_COURS"

    def test_une_signature_d_une_autre_cle_ne_change_rien(self, poste, cles):
        resultat, central, machine = _appliquer(
            poste, poste["ordre"](poste["v3"], cle=cles[1]))
        assert resultat[0] == "ECHOUEE" and "Signature refusée" in resultat[1]
        assert machine.commit_installe() == poste["v2"]
        assert machine.appels == []
        # Le central n'a même pas été informé d'une prise en charge.
        assert central.rapports == []

    def test_la_signature_d_un_autre_commit_ne_vaut_pas_pour_celui_ci(self, poste):
        ordre = poste["ordre"](poste["v2"])
        ordre["commit"] = poste["v3"]
        resultat, _central, machine = _appliquer(poste, ordre)
        assert resultat[0] == "ECHOUEE"
        assert machine.commit_installe() == poste["v2"] and machine.appels == []

    def test_une_signature_faite_pour_un_autre_usage_est_refusee(self, poste, cles):
        ordre = {"id": "o", "commit": poste["v3"],
                 "signature": _signer(cles[0], poste["v3"], espace="git")}
        resultat, _c, machine = _appliquer(poste, ordre)
        assert resultat[0] == "ECHOUEE" and machine.appels == []

    def test_sans_cle_gardee_le_satellite_n_accepte_rien(self, poste, tmp_path):
        poste["cle"] = tmp_path / "absente.pub"
        resultat, _c, machine = _appliquer(poste, poste["ordre"](poste["v3"]))
        assert resultat[0] == "ECHOUEE" and "clé de signature" in resultat[1]
        assert machine.appels == []

    @pytest.mark.parametrize("commit", ["", "abc1234", "HEAD", "main; rm -rf /", "A" * 40])
    def test_seul_un_commit_complet_est_accepte(self, poste, commit):
        """Le central ne transmet qu'un numéro : tout le reste est refusé avant usage."""
        resultat, _c, machine = _appliquer(
            poste, {"id": "o", "commit": commit, "signature": "x"})
        assert resultat[0] == "ECHOUEE" and machine.appels == []


class TestCeQuiEstRefuseSansRienModifier:

    def test_pas_de_retour_en_arriere_meme_signe(self, poste):
        """Une vieille version reste correctement signée pour toujours : c'est l'ordre des
        commits, pas la signature, qui interdit de la rejouer."""
        resultat, _c, machine = _appliquer(poste, poste["ordre"](poste["v1"]))
        assert resultat[0] == "ECHOUEE" and "retour en arrière" in resultat[1]
        assert machine.commit_installe() == poste["v2"] and machine.appels == []

    def test_une_version_pas_encore_poussee(self, poste):
        resultat, _c, machine = _appliquer(poste, poste["ordre"]("c" * 40))
        assert resultat[0] == "ECHOUEE" and "n'existe pas" in resultat[1]
        assert machine.appels == []

    def test_des_fichiers_modifies_sur_place(self, poste):
        (poste["dossier"] / "version.txt").write_text("bricolage", encoding="utf-8")
        resultat, _c, machine = _appliquer(poste, poste["ordre"](poste["v3"]))
        assert resultat[0] == "ECHOUEE" and "modifiés sur place" in resultat[1]
        assert (poste["dossier"] / "version.txt").read_text() == "bricolage"
        assert machine.appels == []

    def test_un_ordre_annule_n_est_pas_execute(self, poste):
        resultat, central, machine = _appliquer(
            poste, poste["ordre"](poste["v3"]), central=CentralFactice(accepte=False))
        assert resultat is None
        assert machine.commit_installe() == poste["v2"] and machine.appels == []

    def test_deja_sur_la_version_demandee(self, poste):
        resultat, _c, machine = _appliquer(poste, poste["ordre"](poste["v2"]))
        assert resultat[0] == "REUSSIE" and machine.appels == []


class TestQuandCaSePasseMal:

    def test_une_construction_ratee_remet_le_code_d_avant(self, poste):
        resultat, _c, machine = _appliquer(
            poste, poste["ordre"](poste["v3"]), construction=1)
        assert resultat[0] == "ECHOUEE" and "n'a pas cessé de tourner" in resultat[1]
        assert resultat[2] == poste["v2"]
        assert machine.commit_installe() == poste["v2"]
        # Jamais redémarré : l'ancienne version tourne toujours.
        assert "installer.sh demarrer" not in machine.appels

    def test_un_redemarrage_rate_le_dit_sans_pretendre_etre_revenu(self, poste):
        resultat, _c, machine = _appliquer(
            poste, poste["ordre"](poste["v3"]), demarrage=1)
        assert resultat[0] == "ECHOUEE" and "sauvegarde" in resultat[1]
        # Les migrations ont pu passer : on ne remet pas l'ancien code sur la nouvelle base.
        assert machine.commit_installe() == poste["v3"]

    def test_une_mise_a_jour_coupee_pendant_la_construction_est_reprise(self, poste):
        """23/12/2026 : coupure de courant après l'avancée du code, avant la fin de la
        construction ; le passage suivant répondait « Déjà sur cette version »."""
        class Coupure(BaseException):
            pass

        class MachineCoupee(MachineFactice):
            def lancer(self, commande, cwd=None, delai=600, entree=None):
                if str(commande[0]) == "docker" and "build" in [str(c) for c in commande]:
                    raise Coupure()
                return super().lancer(commande, cwd, delai, entree)

        with pytest.raises(Coupure):
            agent.appliquer(poste["ordre"](poste["v3"]), CentralFactice(), MachineCoupee(poste["dossier"]), {}, poste["cle"])
        assert (poste["dossier"] / agent.FICHIER_MAJ_EN_COURS).exists()

        resultat, _c, machine = _appliquer(poste, poste["ordre"](poste["v3"]))
        assert resultat[0] == "REUSSIE" and resultat[1] != "Déjà sur cette version."
        assert "installer.sh demarrer" in machine.appels
        assert not (poste["dossier"] / agent.FICHIER_MAJ_EN_COURS).exists()
        # Une fois la reprise faite, le passage suivant n'a plus rien à faire.
        resultat, _c, machine = _appliquer(poste, poste["ordre"](poste["v3"]))
        assert resultat[1] == "Déjà sur cette version." and machine.appels == []

    def test_un_satellite_qui_ne_repond_plus_apres_coup_est_un_echec(self, poste):
        resultat, _c, _m = _appliquer(
            poste, poste["ordre"](poste["v3"]),
            sante=(False, "le site local ne répond pas"))
        assert resultat[0] == "ECHOUEE" and "le site local ne répond pas" in resultat[1]

    def test_le_central_peut_disparaitre_pendant_la_mise_a_jour(self, poste):
        """Il a pris l'ordre, puis le réseau tombe : la mise à jour va au bout."""

        class CentralQuiTombe(CentralFactice):
            def rapport(self, *arguments, **options):
                if self.rapports:
                    raise urllib.error.URLError("coupure")
                return super().rapport(*arguments, **options)

        resultat, _c, machine = _appliquer(
            poste, poste["ordre"](poste["v3"]), central=CentralQuiTombe())
        assert resultat[0] == "REUSSIE" and machine.commit_installe() == poste["v3"]


class TestUnPassage:

    def test_rien_a_faire_annonce_quand_meme_la_version(self, poste, tmp_path):
        central = CentralFactice()
        machine = MachineFactice(poste["dossier"])
        mot = agent.passage(central, machine, {}, poste["cle"], tmp_path / "rapport.json")
        assert mot == "rien à faire" and central.version_vue == poste["v2"]

    def test_le_compte_rendu_garde_part_au_passage_suivant(self, poste, tmp_path):
        rapport = tmp_path / "rapport.json"
        central = CentralFactice()
        central.ordre_a_rendre = poste["ordre"](poste["v3"])

        class PanneALaFin(CentralFactice):
            def rapport(self, ordre_id, statut, *reste, **options):
                if statut != "EN_COURS":
                    raise urllib.error.URLError("coupure")
                return super().rapport(ordre_id, statut, *reste, **options)

        coupe = PanneALaFin()
        coupe.ordre_a_rendre = central.ordre_a_rendre
        with pytest.raises(urllib.error.URLError):
            agent.passage(coupe, MachineFactice(poste["dossier"]), {}, poste["cle"], rapport)
        garde = json.loads(rapport.read_text())
        assert garde["statut"] == "REUSSIE" and garde["version"] == poste["v3"]
        assert oct(rapport.stat().st_mode & 0o777) == "0o600"

        central.ordre_a_rendre = None
        agent.passage(central, MachineFactice(poste["dossier"]), {}, poste["cle"], rapport)
        assert central.rapports == [("REUSSIE", "Mise à jour terminée.", poste["v3"])]
        assert not rapport.exists()


def test_lire_env(tmp_path):
    fichier = tmp_path / ".env"
    fichier.write_text("# commentaire\nCENTRAL_URL=https://exemple.test/\nDB_PASS=a=b\n\n")
    assert agent.lire_env(fichier) == {"CENTRAL_URL": "https://exemple.test/", "DB_PASS": "a=b"}
    assert agent.lire_env(tmp_path / "absent") == {}


def test_le_message_signe_est_celui_du_central():
    """Les deux côtés doivent signer et vérifier EXACTEMENT le même texte."""
    racine = Path(__file__).resolve().parent.parent
    source = (racine / "backend" / "core" / "signature_satellites.py").read_text(encoding="utf-8")
    assert f'ESPACE_DE_NOMS = "{agent.ESPACE_DE_NOMS}"' in source
    assert 'f"{ESPACE_DE_NOMS}/v1\\ncommit={commit}\\n"' in source
    assert agent.message_a_signer("a" * 40) == \
        b"assista-crise-satellite/v1\ncommit=" + b"a" * 40 + b"\n"


class TestLaSauvegarde:
    """Avec un faux `docker` dans le PATH : le vrai `pg_dump` n'est pas testé ici, mais tout
    ce que l'agent fait de sa sortie l'est."""

    def _faux_docker(self, tmp_path, monkeypatch, script):
        dossier = tmp_path / "bin"
        dossier.mkdir()
        faux = dossier / "docker"
        faux.write_text("#!/bin/sh\n" + script, encoding="utf-8")
        faux.chmod(0o755)
        monkeypatch.setenv("PATH", f"{dossier}:/usr/bin:/bin")

    def test_elle_est_compressee_et_lisible_par_son_seul_proprietaire(
            self, tmp_path, monkeypatch):
        import gzip

        self._faux_docker(tmp_path, monkeypatch, 'echo "CREATE TABLE essai();"\n')
        satellite = tmp_path / "satellite"
        satellite.mkdir()
        fichier = agent.Machine(satellite).sauvegarder_la_base({"DB_USER": "assista"}, "a" * 40)

        assert fichier.parent == satellite / "sauvegardes"
        assert oct(fichier.stat().st_mode & 0o777) == "0o600"
        assert oct(fichier.parent.stat().st_mode & 0o777) == "0o700"
        assert gzip.open(fichier).read() == b"CREATE TABLE essai();\n"

    def test_une_sauvegarde_ratee_arrete_tout_et_ne_laisse_pas_de_fichier(
            self, tmp_path, monkeypatch):
        self._faux_docker(tmp_path, monkeypatch, 'echo "base injoignable" >&2\nexit 1\n')
        satellite = tmp_path / "satellite"
        satellite.mkdir()
        with pytest.raises(agent.Echec, match="Rien n'a été modifié"):
            agent.Machine(satellite).sauvegarder_la_base({}, "a" * 40)
        assert list((satellite / "sauvegardes").iterdir()) == []

    def test_une_sauvegarde_vide_est_un_echec(self, tmp_path, monkeypatch):
        """`pg_dump` qui sort sans rien écrire : un fichier vide ne sauvegarde rien."""
        self._faux_docker(tmp_path, monkeypatch, "exit 0\n")
        satellite = tmp_path / "satellite"
        satellite.mkdir()
        with pytest.raises(agent.Echec):
            agent.Machine(satellite).sauvegarder_la_base({}, "a" * 40)

    def test_seules_les_trois_dernieres_sont_gardees(self, tmp_path, monkeypatch):
        import os

        self._faux_docker(tmp_path, monkeypatch, 'echo "SELECT 1;"\n')
        satellite = tmp_path / "satellite"
        (satellite / "sauvegardes").mkdir(parents=True)
        for i in range(4):
            ancien = satellite / "sauvegardes" / f"avant-ancien{i}-2026.sql.gz"
            ancien.write_bytes(b"x")
            os.utime(ancien, (1000 + i, 1000 + i))
        agent.Machine(satellite).sauvegarder_la_base({}, "a" * 40)
        restants = sorted(f.name for f in (satellite / "sauvegardes").iterdir())
        assert len(restants) == agent.SAUVEGARDES_GARDEES
        assert "avant-ancien0-2026.sql.gz" not in restants
        assert "avant-ancien1-2026.sql.gz" not in restants


class TestCompteRenduRefuseParLeCentral:
    """17/11/2026 : le pare-feu du central répondait 403 à tout compte rendu qui portait un
    journal. Le compte rendu final restait sur les bras, repartait à chaque passage, et l'agent
    ne revenait plus jamais chercher d'ordre — pendant que trois refus par heure faisaient
    bannir le satellite."""

    def _central(self, reponses):
        """Un vrai `Central`, dont le réseau rend successivement `reponses` (un code HTTP, ou
        None pour un succès). Garde ce qui a été envoyé."""
        envoyes = []

        class Reponse:
            def __enter__(self):
                return self

            def __exit__(self, *arguments):
                return False

            def read(self):
                return b'{"access": "jeton", "statut": "EN_COURS"}'

        def ouvrir(requete, timeout=None):
            if requete.full_url.endswith("/api/token/"):
                return Reponse()
            envoyes.append(json.loads(requete.data.decode()))
            code = reponses.pop(0)
            if code is not None:
                raise urllib.error.HTTPError(requete.full_url, code, "refus", {}, None)
            return Reponse()

        env = {"SATELLITE_ID": "s1", "SATELLITE_EMAIL": "s@x", "SATELLITE_PASSWORD": "p",
               "CENTRAL_URL": "https://central.invalide"}
        return agent.Central(env, ouvrir=ouvrir), envoyes

    def test_un_refus_du_contenu_fait_repartir_le_compte_rendu_sans_son_journal(self):
        central, envoyes = self._central([403, None])

        assert central.rapport("o1", "ECHOUEE", "La construction a échoué.", "$ docker compose build\nERREUR") is True

        assert "docker compose build" in envoyes[0]["journal"]
        # Le second envoi porte l'essentiel, pas le journal — et ne cherche pas à le déguiser.
        assert (envoyes[1]["statut"], envoyes[1]["etape"]) == ("ECHOUEE", "La construction a échoué.")
        assert "docker" not in envoyes[1]["journal"] and "403" in envoyes[1]["journal"]

    def test_un_ordre_annule_reste_un_arret(self):
        central, _ = self._central([409])
        assert central.rapport("o1", "EN_COURS", "Vérification") is False
        central, _ = self._central([403, 409])
        assert central.rapport("o1", "EN_COURS", "Vérification", "journal") is False

    def test_une_panne_du_central_n_est_pas_prise_pour_un_refus(self):
        central, envoyes = self._central([502])
        with pytest.raises(urllib.error.HTTPError):
            central.rapport("o1", "REUSSIE", "Mise à jour terminée.", "journal")
        assert len(envoyes) == 1                       # pas de second envoi : on réessaiera

    def test_si_meme_l_essentiel_est_refuse_on_le_sait(self):
        central, envoyes = self._central([403, 403])
        with pytest.raises(urllib.error.HTTPError):
            central.rapport("o1", "REUSSIE", "Mise à jour terminée.", "journal")
        assert len(envoyes) == 2


class MachineBavarde(MachineFactice):
    """Comme MachineFactice, mais `docker compose ps` et `logs` rendent quelque chose de lisible."""

    ETAT = ("backend\trunning\tunhealthy\tUp 2 minutes (unhealthy)\n"
            "db\trunning\thealthy\tUp 2 minutes (healthy)\n"
            "telecharger-tuiles\texited\t\tExited (0) 2 minutes ago\n"
            "sync-entrant\tcreated\t\tCreated\n")

    def lancer(self, commande, cwd=None, delai=600, entree=None):
        commande = [str(c) for c in commande]
        if commande[0] == "docker" and "ps" in commande:
            self.journal.append(self.ETAT)
            return 0, self.ETAT
        if commande[0] == "docker" and "logs" in commande:
            self.appels.append("journaux " + commande[-1])
            sortie = f"django.db.utils.ProgrammingError dans {commande[-1]}"
            self.journal.append(sortie)
            return 0, sortie
        return super().lancer(commande, cwd, delai, entree)


class TestDiagnosticEtRedemarrage:
    """17/11/2026 : un satellite « à jour et en échec », et il a fallu téléphoner pour savoir
    pourquoi son serveur ne redémarrait pas."""

    def test_le_diagnostic_lit_les_services_en_panne_et_toujours_le_serveur(self, poste):
        machine = MachineBavarde(poste["dossier"])
        machine.diagnostiquer()
        # Le serveur, et le service resté « créé » ; pas la base (saine) ni le service à
        # exécution unique terminé normalement.
        assert machine.appels == ["journaux backend", "journaux sync-entrant"]
        assert "ProgrammingError dans backend" in machine.texte_du_journal()

    def test_un_diagnostic_qui_echoue_ne_leve_pas(self, poste):
        class Cassee(MachineFactice):
            def compose(self, *arguments, delai=600):
                raise OSError("docker absent")
        machine = Cassee(poste["dossier"])
        machine.diagnostiquer()
        assert "diagnostic interrompu" in machine.texte_du_journal()

    def test_une_mise_a_jour_qui_ne_redemarre_pas_dit_pourquoi(self, poste):
        central = CentralFactice()
        machine = MachineBavarde(poste["dossier"], demarrage=1)
        statut, etape, _ = agent.appliquer(poste["ordre"](poste["v3"]), central, machine, {}, poste["cle"])
        assert statut == "ECHOUEE" and "diagnostic est à la fin" in etape
        assert "ProgrammingError dans backend" in machine.texte_du_journal()

    def test_l_ordre_de_diagnostic_ne_touche_a_rien(self, poste):
        central, machine = CentralFactice(), MachineBavarde(poste["dossier"])
        avant = machine.commit_installe()
        statut, etape, version = agent.agir({"id": "o", "action": "DIAGNOSTIC"}, central, machine, {})
        assert (statut, version) == ("REUSSIE", avant)
        assert not [a for a in machine.appels if a.startswith("installer.sh") or a == "sauvegarde"]
        assert machine.commit_installe() == avant

    def test_l_ordre_de_redemarrage_relance_puis_diagnostique(self, poste):
        central, machine = CentralFactice(), MachineBavarde(poste["dossier"])
        statut, etape, _ = agent.agir({"id": "o", "action": "REDEMARRAGE"}, central, machine, {})
        assert (statut, etape) == ("REUSSIE", "Services redémarrés.")
        assert machine.appels[0] == "installer.sh demarrer" and "journaux backend" in machine.appels

    def test_un_redemarrage_qui_echoue_le_dit_avec_son_diagnostic(self, poste):
        machine = MachineBavarde(poste["dossier"], sante=(False, "le site local ne répond pas"))
        statut, etape, _ = agent.agir({"id": "o", "action": "REDEMARRAGE"}, CentralFactice(), machine, {})
        assert statut == "ECHOUEE" and "le site local ne répond pas" in etape

    def test_la_liste_est_fermee_et_connue(self):
        """Ce que le central peut faire faire à un satellite tient en treize mots. En ajouter un
        est une décision : cet essai oblige à la prendre en connaissance de cause."""
        assert sorted(agent.ACTIONS) == sorted([
            "BILAN", "DIAGNOSTIC", "JOURNAUX", "MIGRATIONS", "SYSTEME", "RESEAU", "DEPOT",
            "REDEMARRAGE", "MIGRER", "RECONSTRUCTION", "NETTOYAGE", "SAUVEGARDE", "RESTAURATION",
        ])

    def test_le_bilan_releve_tout_en_une_fois_et_finit_par_le_diagnostic(self, poste):
        machine = MachineBavarde(poste["dossier"])
        statut, etape, _ = agent.agir({"id": "o", "action": "BILAN"}, CentralFactice(), machine, {"CENTRAL_URL": "http://127.0.0.1:9"})
        assert statut == "REUSSIE" and "Bilan complet" in etape
        journal = machine.texte_du_journal()
        titres = [l for l in journal.splitlines() if l.startswith("════════")]
        assert [t.strip("═ ") for t in titres] == ["MACHINE", "RÉSEAU", "CODE INSTALLÉ", "MIGRATIONS", "JOURNAUX", "DIAGNOSTIC"]
        assert "ProgrammingError dans backend" in journal
        assert not [a for a in machine.appels if a.startswith("installer.sh") or a == "sauvegarde"]

    def test_un_releve_qui_echoue_n_arrete_pas_le_bilan(self, poste):
        (poste["dossier"] / ".profil").write_text("gw", encoding="utf-8")     # pas de base : MIGRATIONS échoue
        machine = MachineBavarde(poste["dossier"])
        statut, _, _ = agent.agir({"id": "o", "action": "BILAN"}, CentralFactice(), machine, {"CENTRAL_URL": "http://127.0.0.1:9"})
        journal = machine.texte_du_journal()
        assert statut == "REUSSIE" and "relevé incomplet" in journal and "════════ DIAGNOSTIC" in journal

    def test_les_releves_ne_touchent_a_rien(self, poste):
        for mot in ("BILAN", "DIAGNOSTIC", "JOURNAUX", "SYSTEME", "RESEAU", "DEPOT"):
            machine = MachineBavarde(poste["dossier"])
            avant = machine.commit_installe()
            statut, _, _ = agent.agir({"id": "o", "action": mot}, CentralFactice(), machine, {"CENTRAL_URL": "http://127.0.0.1:9"})
            assert statut == "REUSSIE", mot
            assert machine.commit_installe() == avant
            assert not [a for a in machine.appels if a.startswith("installer.sh") or a == "sauvegarde"], mot

    def test_l_etat_des_migrations_se_lit_sans_lancer_le_serveur(self, poste):
        """Sans son point d'entrée, qui les appliquerait : demander l'état ne doit rien changer."""
        vues = []

        class Espionne(MachineFactice):
            def compose(self, *arguments, delai=600):
                vues.append(arguments)
                return 0, "[X] core.0320\n[ ] core.0321"

        statut, etape, _ = agent.agir({"id": "o", "action": "MIGRATIONS"}, CentralFactice(), Espionne(poste["dossier"]), {})
        assert statut == "REUSSIE" and "[ ]" in etape
        assert all(a[:6] == ("run", "--rm", "--no-deps", "-T", "--entrypoint", "python") for a in vues)
        assert [a[-1] for a in vues] == ["--plan", "check"]

    def test_migrer_sauvegarde_d_abord_et_dit_quelle_migration_echoue(self, poste):
        class Cassee(MachineFactice):
            def compose(self, *arguments, delai=600):
                self.appels.append("compose " + arguments[-3])
                self.journal.append("Applying core.0324_formulaires_terrain... ERREUR")
                return 1, ""

        machine = Cassee(poste["dossier"])
        statut, etape, _ = agent.agir({"id": "o", "action": "MIGRER"}, CentralFactice(), machine, {})
        assert statut == "ECHOUEE" and "sauvegardée avant" in etape
        assert machine.appels[0] == "sauvegarde"                      # avant toute migration
        assert "core.0324" in machine.texte_du_journal()

    def test_une_passerelle_n_a_pas_de_base(self, poste):
        (poste["dossier"] / ".profil").write_text("gw", encoding="utf-8")
        for mot in ("MIGRATIONS", "MIGRER", "SAUVEGARDE"):
            machine = MachineBavarde(poste["dossier"])
            statut, etape, _ = agent.agir({"id": "o", "action": mot}, CentralFactice(), machine, {})
            assert statut == "ECHOUEE" and "passerelle" in etape, mot
            assert machine.appels == []

    def test_la_reconstruction_ratee_ne_redemarre_rien(self, poste):
        machine = MachineBavarde(poste["dossier"], construction=1)
        statut, etape, _ = agent.agir({"id": "o", "action": "RECONSTRUCTION"}, CentralFactice(), machine, {})
        assert statut == "ECHOUEE" and "n'ont pas été touchés" in etape
        assert not [a for a in machine.appels if a.startswith("installer.sh")]

    def test_le_nettoyage_ne_retire_ni_conteneur_ni_volume(self, poste):
        lancees = []

        class Espionne(MachineFactice):
            def lancer(self, commande, cwd=None, delai=600, entree=None):
                lancees.append(" ".join(str(c) for c in commande))
                return 0, ""

        statut, _, _ = agent.agir({"id": "o", "action": "NETTOYAGE"}, CentralFactice(), Espionne(poste["dossier"]), {})
        assert statut == "REUSSIE"
        assert lancees == ["docker builder prune -f --filter until=24h", "docker image prune -f"]

    def test_place_qui_manque_nettoyage_puis_mise_a_jour(self, poste):
        """05/12/2026 : le satellite de Fred refusait de se mettre à jour, plein de cache."""
        class Pleine(MachineFactice):
            libre = 2

            def lancer(self, commande, cwd=None, delai=600, entree=None):
                if [str(c) for c in commande][:3] == ["docker", "builder", "prune"]:
                    Pleine.libre = 18
                return super().lancer(commande, cwd, delai, entree)

            def espace_libre_go(self):
                return Pleine.libre

        machine = Pleine(poste["dossier"])
        resultat = agent.appliquer(poste["ordre"](poste["v3"]), CentralFactice(), machine, {}, poste["cle"])
        assert resultat[0] == "REUSSIE"
        assert machine.appels[:3] == ["docker until=24h", "docker -f", "sauvegarde"]

    def test_toujours_pleine_apres_nettoyage_rien_n_est_modifie(self, poste):
        class Pleine(MachineFactice):
            def espace_libre_go(self):
                return 1

        machine = Pleine(poste["dossier"])
        resultat = agent.appliquer(poste["ordre"](poste["v3"]), CentralFactice(), machine, {}, poste["cle"])
        assert resultat[0] == "ECHOUEE" and "Go libres" in resultat[1]
        assert machine.commit_installe() == poste["v2"]
        assert machine.appels == ["docker until=24h", "docker -f"]

    def test_un_mot_inconnu_est_refuse_sans_rien_lancer(self, poste):
        machine = MachineBavarde(poste["dossier"])
        statut, etape, _ = agent.agir({"id": "o", "action": "EFFACER_LE_DISQUE"}, CentralFactice(), machine, {})
        assert statut == "ECHOUEE" and "Ordre inconnu" in etape
        assert machine.appels == []

    def test_un_ordre_annule_n_est_pas_execute(self, poste):
        machine = MachineBavarde(poste["dossier"])
        assert agent.agir({"id": "o", "action": "REDEMARRAGE"}, CentralFactice(accepte=False), machine, {}) is None
        assert machine.appels == []

    def test_le_passage_aiguille_selon_l_action(self, poste, tmp_path):
        central = CentralFactice()
        central.ordre_a_rendre = {"id": "o", "action": "DIAGNOSTIC"}
        mot = agent.passage(central, MachineBavarde(poste["dossier"]), {}, poste["cle"], tmp_path / "r.json")
        assert mot.startswith("REUSSIE")
        assert central.rapports[-1][0] == "REUSSIE"


class TestRevenirALaVersionPrecedente:
    """17/11/2026. Vers quoi on revient est noté par l'agent au moment de la mise à jour ;
    l'ordre du central ne porte aucun paramètre."""

    def _mis_a_jour(self, poste):
        machine = MachineBavarde(poste["dossier"])
        statut, _, _ = agent.appliquer(poste["ordre"](poste["v3"]), CentralFactice(), machine, {}, poste["cle"])
        assert statut == "REUSSIE"
        return machine

    def test_la_mise_a_jour_note_de_quoi_revenir(self, poste):
        self._mis_a_jour(poste)
        note = json.loads((poste["dossier"] / agent.FICHIER_PRECEDENTE).read_text())
        assert (note["commit"], note["vers"]) == (poste["v2"], poste["v3"])
        assert note["sauvegarde"].endswith("essai.sql.gz")

    def test_le_retour_restaure_la_base_puis_ramene_le_code(self, poste):
        self._mis_a_jour(poste)
        machine = MachineBavarde(poste["dossier"])

        statut, etape, version = agent.agir({"id": "o", "action": "RESTAURATION"}, CentralFactice(), machine, {})

        assert statut == "REUSSIE", etape
        assert version == poste["v2"] and machine.commit_installe() == poste["v2"]
        # La base d'abord, le code ensuite, puis seulement le redémarrage.
        ordre = [a for a in machine.appels if a.startswith(("restauration", "installer.sh"))]
        assert ordre == ["restauration essai.sql.gz", "installer.sh demarrer"]
        assert "gardée sous le nom : assista-db_avant_essai" in machine.texte_du_journal()
        # On ne revient pas deux fois d'une même mise à jour.
        assert not (poste["dossier"] / agent.FICHIER_PRECEDENTE).exists()
        statut, etape, _ = agent.agir({"id": "o", "action": "RESTAURATION"}, CentralFactice(), machine, {})
        assert statut == "ECHOUEE" and "aucune mise à jour dont revenir" in etape

    def test_sans_note_de_l_agent_rien_n_est_touche(self, poste):
        machine = MachineBavarde(poste["dossier"])
        avant = machine.commit_installe()
        statut, etape, _ = agent.agir({"id": "o", "action": "RESTAURATION"}, CentralFactice(), machine, {})
        assert statut == "ECHOUEE" and "Rien n'a été modifié" in etape
        assert machine.appels == [] and machine.commit_installe() == avant

    def test_une_note_trafiquee_ne_fait_pas_revenir_n_importe_ou(self, poste):
        """Le fichier est sur le satellite, mais on ne lui fait pas dire n'importe quoi."""
        (poste["dossier"] / agent.FICHIER_PRECEDENTE).write_text(
            json.dumps({"commit": "main; rm -rf /", "sauvegarde": "x"}), encoding="utf-8")
        machine = MachineBavarde(poste["dossier"])
        statut, _, _ = agent.agir({"id": "o", "action": "RESTAURATION"}, CentralFactice(), machine, {})
        assert statut == "ECHOUEE" and machine.appels == []

    def test_une_restauration_qui_echoue_laisse_le_code_ou_il_est(self, poste):
        self._mis_a_jour(poste)

        class BaseCassee(MachineBavarde):
            def restaurer_la_base(self, env, sauvegarde, horodatage=None):
                raise agent.Echec("La sauvegarde n'a pas pu être rechargée : la base en service n'a pas été touchée.")

        machine = BaseCassee(poste["dossier"])
        statut, etape, _ = agent.agir({"id": "o", "action": "RESTAURATION"}, CentralFactice(), machine, {})
        assert statut == "ECHOUEE" and "n'a pas été touchée" in etape
        assert machine.commit_installe() == poste["v3"]                # le code n'a pas bougé
        assert (poste["dossier"] / agent.FICHIER_PRECEDENTE).exists()  # on pourra réessayer

    def test_sauvegarde_disparue_rien_n_est_arrete(self, poste):
        """23/12/2026 : les services étaient arrêtés avant de chercher la sauvegarde."""
        self._mis_a_jour(poste)
        (poste["dossier"] / "sauvegardes" / "essai.sql.gz").unlink()
        machine = MachineBavarde(poste["dossier"])
        statut, etape, _ = agent.agir({"id": "o", "action": "RESTAURATION"}, CentralFactice(), machine, {})
        assert statut == "ECHOUEE" and "Rien n'a été modifié" in etape
        assert "Arrêt des services" not in machine.texte_du_journal()
        assert machine.commit_installe() == poste["v3"]

    def test_une_restauration_ratee_relance_les_services(self, poste):
        self._mis_a_jour(poste)

        class BaseCassee(MachineBavarde):
            def restaurer_la_base(self, env, sauvegarde, horodatage=None):
                raise agent.Echec("La sauvegarde n'a pas pu être rechargée.")

        machine = BaseCassee(poste["dossier"])
        statut, _etape, _ = agent.agir({"id": "o", "action": "RESTAURATION"}, CentralFactice(), machine, {})
        assert statut == "ECHOUEE"
        assert "relance des services arrêtés" in machine.texte_du_journal()

    def test_une_passerelle_revient_sans_base(self, poste):
        self._mis_a_jour(poste)
        (poste["dossier"] / ".profil").write_text("gw", encoding="utf-8")
        # Sur une passerelle la mise à jour ne sauvegarde rien : on rejoue cette situation.
        note = json.loads((poste["dossier"] / agent.FICHIER_PRECEDENTE).read_text())
        (poste["dossier"] / agent.FICHIER_PRECEDENTE).write_text(json.dumps({**note, "sauvegarde": ""}), encoding="utf-8")
        machine = MachineBavarde(poste["dossier"])
        statut, etape, _ = agent.agir({"id": "o", "action": "RESTAURATION"}, CentralFactice(), machine, {})
        assert statut == "REUSSIE" and not [a for a in machine.appels if a.startswith("restauration")]
        assert machine.commit_installe() == poste["v2"]


class TestAucunSecretDansLeJournal:
    """17/11/2026 : `installer.sh demarrer` affichait le mot de passe de l'administrateur local,
    et le journal l'emportait au central."""

    def test_les_secrets_de_la_machine_sont_retires_du_journal(self, poste):
        (poste["dossier"] / ".env").write_text(
            "DJANGO_SUPERUSER_PASSWORD=MotDePasseInvente-42\nFIELD_ENCRYPTION_KEY=cleDeChiffrement123\n"
            "CENTRAL_URL=https://central.exemple.invalide\nWEB_PORT=80\n", encoding="utf-8")
        machine = agent.Machine(poste["dossier"])
        machine.journal += ["mot de passe : MotDePasseInvente-42", "cle=cleDeChiffrement123",
                            "central https://central.exemple.invalide port 80"]
        journal = machine.texte_du_journal()
        assert "MotDePasseInvente" not in journal and "cleDeChiffrement123" not in journal
        assert "https://central.exemple.invalide port 80" in journal      # le reste est intact

    def test_installer_ne_montre_le_mot_de_passe_que_dans_un_terminal(self):
        script = (Path(agent.__file__).parent / "installer.sh").read_text(encoding="utf-8")
        bloc = script[script.index("afficher_acces_web() {"):script.index("Réafficher ces informations")]
        assert bloc.index("[ -t 1 ]") < bloc.index("${mot_de_passe:-")


# ── 18/11/2026 : une construction de 3 h chez Fred ──────────────────────────────────────────

class TestLongueConstruction:

    def test_un_jeton_expire_est_renouvele_une_fois(self):
        jetons, envois = [], []

        class Reponse:
            def __init__(self, corps):
                self.corps = corps

            def __enter__(self):
                return self

            def __exit__(self, *arguments):
                return False

            def read(self):
                return self.corps

        def ouvrir(requete, timeout=None):
            if requete.full_url.endswith("/api/token/"):
                jetons.append(1)
                return Reponse(b'{"access": "jeton-%d"}' % len(jetons))
            envois.append(requete.get_header("Authorization"))
            if requete.get_header("Authorization") == "Bearer jeton-1":
                raise urllib.error.HTTPError(requete.full_url, 401, "expire", {}, None)
            return Reponse(b"{}")

        central = agent.Central({"SATELLITE_ID": "s1", "SATELLITE_EMAIL": "s@x", "SATELLITE_PASSWORD": "p"},
                                ouvrir=ouvrir)
        assert central.rapport("o1", "ECHOUEE", "fin", "journal") is True
        assert len(jetons) == 2 and envois == ["Bearer jeton-1", "Bearer jeton-2"]

    def test_un_refus_401_persistant_ne_boucle_pas(self):
        class Reponse:
            def __enter__(self):
                return self

            def __exit__(self, *arguments):
                return False

            def read(self):
                return b'{"access": "j"}'

        appels = []

        def ouvrir(requete, timeout=None):
            if requete.full_url.endswith("/api/token/"):
                return Reponse()
            appels.append(1)
            raise urllib.error.HTTPError(requete.full_url, 401, "non", {}, None)

        central = agent.Central({"SATELLITE_ID": "s1", "SATELLITE_EMAIL": "s@x", "SATELLITE_PASSWORD": "p"},
                                ouvrir=ouvrir)
        with pytest.raises(urllib.error.HTTPError):
            central.rapport("o1", "ECHOUEE", "fin")
        assert len(appels) == 2

    def test_une_commande_longue_donne_des_nouvelles_et_garde_sa_sortie(self, tmp_path):
        machine = agent.Machine(tmp_path)
        machine.INTERVALLE_BATTEMENT_S = 0.3
        battements = []
        machine.battement = battements.append
        code, sortie = machine.lancer([sys.executable, "-c",
                                       "import time\nprint('debut', flush=True)\ntime.sleep(1.2)\nprint('fin')"])
        assert code == 0 and "debut" in sortie and "fin" in sortie
        assert len(battements) >= 2

    def test_le_delai_coupe_toujours_la_commande(self, tmp_path):
        machine = agent.Machine(tmp_path)
        machine.INTERVALLE_BATTEMENT_S = 0.2
        machine.battement = lambda minutes: None
        code, sortie = machine.lancer([sys.executable, "-c", "import time; time.sleep(30)"], delai=0.7)
        assert code == 124 and "arrêtée" in sortie

    def test_l_etat_de_la_machine_se_lit_dans_proc(self, tmp_path):
        (tmp_path / "loadavg").write_text("7.42 5.10 3.00 2/900 1234\n")
        (tmp_path / "meminfo").write_text("MemTotal: 4000000 kB\nMemAvailable: 204800 kB\n"
                                          "SwapTotal: 2097152 kB\nSwapFree: 209715 kB\n")
        etat = agent.etat_de_la_machine(str(tmp_path))
        assert "charge 7.42" in etat and "200 Mo" in etat and "swap utilisé 1.8 Go sur 2.0" in etat
        assert agent.etat_de_la_machine(str(tmp_path / "absent")) == "état de la machine illisible"


class TestLeSiteVuDeLInterieur:
    """Le port publié peut refuser la machine elle-même (NAS QNAP, 22/12/2026) : la sonde est
    alors reposée dans le conteneur du proxy."""

    def _machine(self, tmp_path, monkeypatch, script):
        dossier = tmp_path / "bin"
        dossier.mkdir()
        faux = dossier / "docker"
        faux.write_text("#!/bin/sh\n" + script, encoding="utf-8")
        faux.chmod(0o755)
        monkeypatch.setenv("PATH", f"{dossier}:/usr/bin:/bin")
        satellite = tmp_path / "satellite"
        satellite.mkdir()
        (satellite / ".profil").write_text("full", encoding="utf-8")
        return agent.Machine(satellite)

    def _port_ferme(self):
        import socket
        with socket.socket() as prise:
            prise.bind(("127.0.0.1", 0))
            return str(prise.getsockname()[1])

    def test_un_port_qui_refuse_la_machine_ne_fait_pas_echouer_la_mise_a_jour(
            self, tmp_path, monkeypatch):
        machine = self._machine(tmp_path, monkeypatch, "exit 0\n")
        ok, explication = machine.site_local_repond({"WEB_PORT": self._port_ferme()})
        assert ok and "dans le proxy" in explication

    def test_un_refus_403_prouve_que_le_site_repond(self, tmp_path, monkeypatch):
        machine = self._machine(
            tmp_path, monkeypatch,
            'echo "wget: server returned error: HTTP/1.1 403 Forbidden" >&2\nexit 1\n')
        assert machine.site_local_repond_de_l_interieur()[0]

    def test_une_erreur_502_ou_un_silence_restent_un_echec(self, tmp_path, monkeypatch):
        machine = self._machine(
            tmp_path, monkeypatch,
            'echo "wget: server returned error: HTTP/1.1 502 Bad Gateway" >&2\nexit 1\n')
        ok, explication = machine.site_local_repond({"WEB_PORT": self._port_ferme()})
        assert not ok and "502" in explication
