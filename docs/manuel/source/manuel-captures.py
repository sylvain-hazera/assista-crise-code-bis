"""Captures du manuel : une liste (compte, page, nom de fichier). Fenetre 1280x800."""
import json, os, urllib.request
from playwright.sync_api import sync_playwright
BASE = "http://manuel-proxy"; MDP = "Manuel-2026-exemple"
V = "agent@val-fictif.exemple"; PX = "http://platexco-manuel"
M, K, A, B, H = "maire@saint-exemple.exemple", "standard@saint-exemple.exemple", "presidente@secouristes.exemple", "benevole@secouristes.exemple", "habitante@courriel.exemple"
LISTE = [
 (None, "/accueil", "public-accueil"), (None, "/help-request", "public-demander"), (None, "/help-proposal", "public-proposer"),
 (None, "/other-declaration", "public-signaler"), (None, "/login", "public-connexion"), (None, "/carte", "public-carte"),
 (H, "/mes-interventions", "habitant-interventions"), (B, "/ma-fiche-benevole", "benevole-fiche"), (B, "/mon-releve", "benevole-releve"), (B, "/mes-equipes", "benevole-equipes"),
 (M, "/admin/dashboard", "mairie-tableau"), (M, "/admin/crises", "mairie-crises"), (M, "/admin/cellule-crise", "mairie-cellule"),
 (K, "/admin/standard-crise", "mairie-standard"), (M, "/admin/point-de-situation", "mairie-situation"), (M, "/admin/signalements", "mairie-signalements"),
 (M, "/admin/dossiers", "mairie-dossiers"), (M, "/admin/missions", "mairie-missions"), (M, "/admin/equipes", "mairie-equipes"), (M, "/admin/planning-equipes", "mairie-planning"),
 (M, "/admin/alerte-habitants", "mairie-alerte"), (M, "/admin/centres", "mairie-centres"), (M, "/admin/relogement-familles", "mairie-relogement"),
 (M, "/admin/carte", "mairie-carte"), (M, "/admin/veille", "mairie-veille"), (M, "/admin/demandes-mobilisation", "mairie-mobilisation"),
 (M, "/admin/recherches-personnes", "mairie-recherches"), (M, "/admin/appels-dons", "mairie-dons"), (M, "/admin/formulaires-terrain", "mairie-formulaires"),
 (M, "/admin/stocks", "mairie-stocks"), (M, "/admin/plans", "mairie-plan"), (M, "/admin/pcs-risques", "mairie-risques"), (M, "/admin/sites-sensibles", "mairie-sites"),
 (M, "/admin/pcs-organisation", "mairie-organisation"), (M, "/admin/pcs-annuaire", "mairie-annuaire"), (M, "/admin/pcs-exercices", "mairie-exercices"),
 (M, "/admin/main-courante", "mairie-main-courante"), (M, "/admin/utilisateurs", "mairie-utilisateurs"), (M, "/admin/satellites", "mairie-satellites"), (M, "/admin/radio", "mairie-radio"),
 (M, "/admin/activations-pcs", "mairie-activations-pcs"), (M, "/admin/points-eau", "mairie-points-eau"), (M, "/admin/alertes-automatiques", "mairie-alertes-auto"),
 (M, "/admin/tablettes-pilotage", "mairie-tablettes"), (M, "/admin/manifestations-commune", "mairie-manifestations"), (M, "/admin/meshcore-canaux", "mairie-radio-canaux"),
 (M, "/pilotage", "pilotage-accueil"), (M, "/pilotage/decisions", "pilotage-decisions"), (M, "/pilotage/centres", "pilotage-centres"),
 (B, "/terrain", "terrain-accueil"), (None, "/ouvert", "public-ouvert"),
 (M, "/admin/sitac", "mairie-sitac"), (M, "/pilotage/sitac", "pilotage-sitac"), (B, "/terrain/sitac", "terrain-sitac"),
 (M, "/admin/demarrer-mon-plan", "mairie-demarrer-plan"), (M, "/admin/materiel-voisins", "mairie-materiel-voisins"),
 (H, "/settings?tab=animaux", "habitant-animaux"), (H, "/settings?tab=animaux", "habitant-animal-seul"), (M, "/admin/animaux-elevage", "mairie-animaux"),
 (M, "/pilotage/animaux", "pilotage-animaux"), (B, "/terrain/animaux", "terrain-animaux"),
 (None, PX + "/connexion", "px-connexion"), (V, PX + "/annonces", "px-annonces"), (V, PX + "/publier", "px-publier"),
 (V, PX + "/mes-annonces", "px-mes-annonces"), (V, PX + "/echanges", "px-echanges"), (V, PX + "/collectivite", "px-collectivite"),
 (V, PX + "/recapitulatifs", "px-recaps"),
 (A, "/manifestations", "asso-manifestations"), (A, "/admin/delegations-gestion", "asso-delegations"),
 (A, "/admin/dashboard", "asso-tableau"), (A, "/admin/equipes", "asso-equipes"), (A, "/admin/membres-association", "asso-membres"), (A, "/admin/campagnes-disponibilite", "asso-campagnes"),
]
# Un bouton a cliquer avant la capture, par nom de fichier.
CLICS = {"habitant-animal-seul": "Mon animal est resté seul chez moi"}
# SEULEMENT=nom1,nom2 : ne reprend que ces captures.
SEULEMENT = {n for n in os.environ.get("SEULEMENT", "").split(",") if n}
def jetons(email):
    r = urllib.request.Request(BASE + "/api/token/", json.dumps({"email": email, "password": MDP}).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r))
with sync_playwright() as p:
    # http local : la geolocalisation exige une origine sure.
    nav = p.chromium.launch(args=["--unsafely-treat-insecure-origin-as-secure=http://manuel-proxy,http://platexco-manuel"]); ctxs = {}
    for qui, route, nom in LISTE:
        if SEULEMENT and nom not in SEULEMENT: continue
        if qui not in ctxs:
            ctx = nav.new_context(viewport={"width": 1280, "height": 800}, locale="fr-FR", timezone_id="Europe/Paris", device_scale_factor=1.5,
                                  geolocation={"latitude": 45.529, "longitude": 4.627}, permissions=["geolocation"])
            # Position fictive (Saint-Exemple) : en http local, Chromium refuse la vraie.
            ctx.add_init_script("""(() => { const pos = () => ({coords: {latitude: 45.529, longitude: 4.627, accuracy: 12}, timestamp: Date.now()});
              const g = {getCurrentPosition: ok => setTimeout(() => ok(pos()), 50), watchPosition: ok => { setTimeout(() => ok(pos()), 50); return 1; }, clearWatch: () => {}};
              Object.defineProperty(navigator, 'geolocation', {get: () => g}); })();""")
            if qui:
                j = jetons(qui)
                ctx.add_init_script("localStorage.setItem('access_token', %s); localStorage.setItem('refresh_token', %s); localStorage.setItem('current_user', %s); localStorage.setItem(\'invitation_demo_masquee\', '1');" % (json.dumps(j["access"]), json.dumps(j["refresh"]), json.dumps(json.dumps(j["user"]))))
            ctxs[qui] = ctx
        page = ctxs[qui].new_page()
        try: page.goto(route if route.startswith("http") else BASE + route, wait_until="networkidle", timeout=25000)
        except Exception: pass
        page.wait_for_timeout(1500)
        plus_tard = page.get_by_role("button", name="Plus tard")
        if plus_tard.count():
            plus_tard.first.click(); page.wait_for_timeout(600)
        if nom in CLICS:
            page.get_by_role("button", name=CLICS[nom]).first.click(); page.wait_for_timeout(1200)
            page.get_by_role("heading", name=CLICS[nom]).first.evaluate("e => { e.scrollIntoView(); window.scrollBy(0, -140); }"); page.wait_for_timeout(500)
        page.screenshot(path=f"/captures/manuel/{nom}.png")
        print(nom, "->", page.url.replace(BASE, ""))
        page.close()
    nav.close()
