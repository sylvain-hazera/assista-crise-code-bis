import json, urllib.request, urllib.error
BASE = "http://127.0.0.1:8480/api"
MDP = "Manuel-2026-exemple"
_j = {}
def jeton(email):
    if email not in _j:
        r = urllib.request.Request(BASE + "/token/", json.dumps({"email": email, "password": MDP}).encode(), {"Content-Type": "application/json"})
        _j[email] = json.load(urllib.request.urlopen(r))["access"]
    return _j[email]
def appel(methode, chemin, corps=None, qui=None):
    en_tetes = {"Content-Type": "application/json"}
    if qui: en_tetes["Authorization"] = "Bearer " + jeton(qui)
    r = urllib.request.Request(BASE + chemin, None if corps is None else json.dumps(corps).encode(), en_tetes, method=methode)
    try:
        rep = urllib.request.urlopen(r); code = rep.status; texte = rep.read().decode()
    except urllib.error.HTTPError as e:
        code = e.code; texte = e.read().decode()
    try: donnees = json.loads(texte)
    except Exception: donnees = texte[:200]
    return code, donnees
