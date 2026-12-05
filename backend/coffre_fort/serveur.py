"""Serveur du coffre (conteneur ac_coffre) : `python -m coffre_fort.serveur`.

Bibliothèque standard + cryptography, rien d'autre : pas de Django, pas de base, pas de Redis.
Il ne joint personne ; seul le backend le joint, sur le réseau Docker assista-coffre (interne).

- POST /ouvrir   (Authorization: Bearer <jeton>) : voir noyau.Coffre.ouvrir ; 429 au-delà des
                 plafonds, avec Retry-After.
- GET  /sante    : 200 si la clé est chargée et le journal accessible en écriture.
- GET  /metrics  : compteurs pour Prometheus (aucune donnée, aucun compte).

Configuration (environnement) : COFFRE_CLE_PRIVEE_FILE, COFFRE_JETON_FILE, COFFRE_JOURNAL
(/journal/coffre.jsonl), COFFRE_PORT (8010), COFFRE_PLAFOND_* (voir noyau.Plafonds).
"""
import hmac
import json
import logging
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .noyau import Coffre, Journal, Plafonds, Refus

TAILLE_MAX = 32 * 1024 * 1024
log = logging.getLogger("coffre")


def _lire(nom_fichier_env):
    chemin = os.environ.get(nom_fichier_env)
    if not chemin:
        sys.exit(f"{nom_fichier_env} manquant")
    with open(chemin) as f:
        valeur = f.read().strip()
    if not valeur:
        sys.exit(f"{chemin} est vide")
    return valeur


def fabriquer_gestionnaire(coffre: Coffre, jeton: str, journal_chemin: str):
    attendu = jeton.encode()

    class Gestionnaire(BaseHTTPRequestHandler):
        server_version = "coffre"
        sys_version = ""

        def log_message(self, fmt, *args):   # le journal du coffre suffit ; pas d'IP en double
            pass

        def _repondre(self, code, corps: dict | str, entetes=None, type_="application/json"):
            donnees = (json.dumps(corps, ensure_ascii=False) if isinstance(corps, dict) else corps).encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{type_}; charset=utf-8")
            self.send_header("Content-Length", str(len(donnees)))
            for cle, valeur in (entetes or {}).items():
                self.send_header(cle, valeur)
            self.end_headers()
            self.wfile.write(donnees)

        def do_GET(self):
            if self.path == "/sante":
                ok = os.access(os.path.dirname(journal_chemin) or ".", os.W_OK)
                return self._repondre(200 if ok else 503, {"ok": ok})
            if self.path == "/metrics":
                p = coffre.plafonds
                lignes = [
                    "# HELP coffre_fiches_ouvertes_total Records opened by the vault since it started",
                    "# TYPE coffre_fiches_ouvertes_total counter",
                    f"coffre_fiches_ouvertes_total {coffre.ouvertes}",
                    "# HELP coffre_refus_total Requests refused by the vault ceilings since it started",
                    "# TYPE coffre_refus_total counter",
                    f"coffre_refus_total {coffre.refus}",
                    "# HELP coffre_fiches_derniere_heure Records opened over the last hour, all accounts",
                    "# TYPE coffre_fiches_derniere_heure gauge",
                    f"coffre_fiches_derniere_heure {coffre.compteur.utilise('c:*')}",
                    "# HELP coffre_fichiers_derniere_heure Identity files opened over the last hour",
                    "# TYPE coffre_fichiers_derniere_heure gauge",
                    f"coffre_fichiers_derniere_heure {coffre.compteur.utilise('f:*')}",
                    "# HELP coffre_plafond_global Records the vault opens per hour at most, all accounts",
                    "# TYPE coffre_plafond_global gauge",
                    f"coffre_plafond_global {p.global_}",
                ]
                return self._repondre(200, "\n".join(lignes) + "\n", type_="text/plain; version=0.0.4")
            return self._repondre(404, {"erreur": "inconnu"})

        def do_POST(self):
            if self.path != "/ouvrir":
                return self._repondre(404, {"erreur": "inconnu"})
            fourni = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip().encode()
            if not hmac.compare_digest(fourni, attendu):
                coffre.journal({"instant": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "resultat": "jeton_refuse"})
                return self._repondre(401, {"erreur": "jeton"})
            try:
                taille = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                taille = -1
            if taille <= 0 or taille > TAILLE_MAX:
                return self._repondre(413, {"erreur": "taille"})
            try:
                demande = json.loads(self.rfile.read(taille))
            except ValueError:
                return self._repondre(400, {"erreur": "json"})
            try:
                return self._repondre(200, coffre.ouvrir(demande))
            except Refus as refus:
                code = 429 if refus.code == "plafond" else 400
                entetes = {"Retry-After": str(refus.attente)} if refus.attente else None
                return self._repondre(code, {"erreur": refus.code, "message": str(refus),
                                             "attente": refus.attente}, entetes)

    return Gestionnaire


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    journal_chemin = os.environ.get("COFFRE_JOURNAL", "/journal/coffre.jsonl")
    coffre = Coffre(_lire("COFFRE_CLE_PRIVEE_FILE"), Plafonds.depuis_environnement(),
                    Journal(journal_chemin))
    jeton = _lire("COFFRE_JETON_FILE")
    port = int(os.environ.get("COFFRE_PORT", "8010"))
    serveur = ThreadingHTTPServer(("0.0.0.0", port), fabriquer_gestionnaire(coffre, jeton, journal_chemin))
    serveur.daemon_threads = True
    log.info("coffre prêt sur le port %s (plafonds : %s)", port, coffre.plafonds)
    serveur.serve_forever()


if __name__ == "__main__":
    main()
