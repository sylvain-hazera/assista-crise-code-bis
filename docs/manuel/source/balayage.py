"""Ouvre chaque page avec un compte, note les appels refuses ou en erreur, les erreurs de console,
et prend une capture. Usage : balayage.py <email> <mot de passe> <dossier> [routes.json]"""
import json, re, sys, urllib.request
from playwright.sync_api import sync_playwright
BASE = "http://manuel-proxy"
email, mdp, dossier = sys.argv[1:4]
routes = json.load(open(sys.argv[4] if len(sys.argv) > 4 else "/m/routes.json"))
r = urllib.request.Request(BASE + "/api/token/", json.dumps({"email": email, "password": mdp}).encode(), {"Content-Type": "application/json"})
j = json.load(urllib.request.urlopen(r))
bilan = []
with sync_playwright() as p:
    nav = p.chromium.launch()
    ctx = nav.new_context(viewport={"width": 1440, "height": 900}, locale="fr-FR", timezone_id="Europe/Paris",
                          geolocation={"latitude": 45.53, "longitude": 4.62}, permissions=["geolocation"])
    ctx.add_init_script("localStorage.setItem('access_token', %s); localStorage.setItem('refresh_token', %s); localStorage.setItem('current_user', %s);"
                        % (json.dumps(j["access"]), json.dumps(j["refresh"]), json.dumps(json.dumps(j["user"]))))
    for route in routes:
        page = ctx.new_page()
        appels, console = [], []
        page.on("response", lambda rep: appels.append((rep.status, rep.request.method, re.sub(r"^https?://[^/]+", "", rep.url)[:110])) if rep.status >= 400 and "/api/" in rep.url else None)
        page.on("console", lambda m: console.append(m.text[:160]) if m.type == "error" else None)
        page.on("pageerror", lambda e: console.append("EXCEPTION " + str(e)[:160]))
        try:
            page.goto(BASE + route, wait_until="networkidle", timeout=25000)
        except Exception as e:
            console.append("DELAI " + str(e)[:80])
        page.wait_for_timeout(1200)
        nom = route.strip("/").replace("/", "_") or "accueil"
        page.screenshot(path=f"{dossier}/{nom}.png")
        titre = (page.locator("h1, h2").first.text_content(timeout=1000) or "").strip()[:60] if page.locator("h1, h2").count() else ""
        bilan.append({"route": route, "arrivee": re.sub(r"^https?://[^/]+", "", page.url), "titre": titre,
                      "appels": sorted(set(appels)), "console": [c for c in dict.fromkeys(console) if "Failed to load resource" not in c][:4]})
        page.close()
    nav.close()
json.dump(bilan, open(f"{dossier}/bilan.json", "w"), ensure_ascii=False, indent=1)
for b in bilan:
    if b["appels"] or b["console"] or b["arrivee"] != b["route"]:
        print(b["route"], "->", b["arrivee"] if b["arrivee"] != b["route"] else "", b["appels"][:4], b["console"][:2])
print("pages:", len(bilan), "| sans anomalie:", sum(1 for b in bilan if not b["appels"] and not b["console"] and b["arrivee"] == b["route"]))
