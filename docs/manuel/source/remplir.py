import os, sys; sys.path.insert(0, "/tmp/claude-1000/-home-sylvain/a0bf1f7d-af44-40d9-bcf5-ca8a7b8b07ec/scratchpad/manuel")
from api import appel
M, K, H, B, A = "maire@saint-exemple.exemple", "standard@saint-exemple.exemple", "habitante@courriel.exemple", "benevole@secouristes.exemple", "presidente@secouristes.exemple"
CRISE = appel("GET", "/crises/", qui=M)[1][0]["id"]
def types(c):
    d = appel("GET", c, qui=M)[1]; return {x["type"]: x["id"] for x in (d if isinstance(d, list) else d["results"])}
TD, TO, TI = types("/types-demande/"), types("/types-offre/"), types("/types-information/")
def pick(t, *mots):
    for m in mots:
        for k, v in t.items():
            if m.lower() in k.lower(): return v
    return next(iter(t.values()))
def cree(chemin, corps, qui, quoi):
    code, d = appel("POST", chemin, corps, qui)
    print(("OK   " if code in (200, 201) else "ECHEC"), code, quoi, "" if code in (200, 201) else str(d)[:260])
    return d if code in (200, 201) else None

demandes = [("Cave inondée, besoin d'une pompe", "Matériel", "Jeanne", "Perrin", 45.5302, 4.6181, "Rue de la Rivière, l'eau monte dans la cave et atteint le compteur."),
            ("Personne âgée à évacuer", "évacuation", "Marcel", "Dubois", 45.5285, 4.6142, "Mon père de 87 ans ne peut pas descendre seul, 2e étage."),
            ("Hébergement pour une famille de 4", "Hébergement", "Sonia", "Lambert", 45.5311, 4.6203, "Rez-de-chaussée inondé, deux enfants en bas âge."),
            ("Besoin d'eau potable", "Nourriture", "Paul", "Girard", 45.5268, 4.6125, "Plus d'eau au robinet depuis ce matin, personne dialysée au foyer."),
            ("Chien et deux chats à mettre à l'abri", "animaux", "Inès", "Moreau", 45.5296, 4.6229, "Nous partons chez des proches qui ne peuvent pas les accueillir.")]
for titre, t, p, n, lat, lon, desc in ([] if os.environ.get("INFOS") == "1" else demandes):
    cree("/demandes/", {"title": titre, "description": desc, "first_name_request": p, "last_name_request": n, "email_request": f"{p.lower()}.{n.lower()}@courriel.exemple".replace("è","e").replace("é","e"),
                        "phone_request": "0600000000", "request_type": pick(TD, t), "crisis": CRISE, "latitude": lat, "longitude": lon, "address": "Saint-Exemple"}, H, "demande : " + titre)
offres = [("Chambre libre pour deux personnes", "Hébergement", "Lucas", "Martel", "Chambre d'amis, 10 minutes à pied de la mairie."),
          ("Fourgon 9 m3 avec chauffeur", "Transport", "Hugo", "Blanc", "Disponible tout le week-end pour déplacer du mobilier."),
          ("Pompe thermique et tuyaux", "Matériel", "Agnès", "Colin", "Pompe 30 m3/h, 20 m de tuyau, je peux la livrer."),
          ("Infirmière libérale, disponible le soir", "Soins", "Élise", "Faure", "Soins et renouvellement de pansements au centre d'accueil."),
          ("Repas chauds pour 30 personnes", "Nourriture", "Marc", "Noël", "Restaurateur, je peux préparer deux services par jour.")]
for titre, t, p, n, desc in ([] if os.environ.get("INFOS") == "1" else offres):
    cree("/offres/", {"title": titre, "description": desc, "first_name_offer": p, "last_name_offer": n, "email_offer": "offre@courriel.exemple", "phone_offer": "0600000001",
                      "offer_type": pick(TO, t), "crisis": CRISE, "latitude": 45.5279, "longitude": 4.6167}, B, "offre : " + titre)
for titre, t, desc in [("Pont de la Gare fermé à la circulation", "Danger", "L'eau passe par-dessus le tablier, barrières posées."),
                       ("Centre d'accueil ouvert au gymnase", "utile", "Gymnase municipal, entrée côté parking, boissons chaudes."),
                       ("Coupure d'électricité quartier de la Roche", "utile", "Enedis annonce un retour vers 18 h.")]:
    cree("/informations/", {"title": titre, "description": desc, "first_name_information": "Jeanne", "last_name_information": "Perrin", "email_information": "habitante@courriel.exemple",
                            "phone_information": "0600000000", "information_type": pick(TI, t), "crisis": CRISE, "location": "POINT(4.6172 45.5291)", "latitude": 45.5291, "longitude": 4.6172}, H, "information : " + titre)

import os
if os.environ.get("SUITE") != "1": raise SystemExit
fiches = []
for nature, objet, nom, lieu in [("DEMANDE_AIDE", "Cave inondée, personne âgée seule", "Madame Durand", "3 rue Haute"),
                                 ("SIGNALEMENT", "Arbre couché sur la route de la Roche", "Monsieur Petit", "Route de la Roche"),
                                 ("OFFRE_AIDE", "Propose son tracteur et une remorque", "Monsieur Vial", "Ferme des Granges"),
                                 ("RENSEIGNEMENT", "Demande où se trouve le centre d'accueil", "Madame Roux", ""),
                                 ("DEMANDE_AIDE", "Voiture bloquée dans le passage sous la voie ferrée", "Monsieur Caron", "Passage du Moulin")]:
    f = cree("/standard-crise/appels/", {"crise": CRISE, "nature": nature, "objet": objet, "appelant_nom": nom, "appelant_telephone": "0600000000", "lieu": lieu}, K, "appel : " + objet)
    if f: fiches.append(f)
if fiches:
    print(appel("POST", f"/standard-crise/appels/{fiches[0]['id']}/ouvrir-dossier/", {"priorite": "URGENTE"}, K)[0], "dossier ouvert depuis la fiche 1")
    print(appel("POST", f"/standard-crise/appels/{fiches[3]['id']}/clore/", {"suite": "TRAITE", "suite_donnee": "Renvoyée vers le gymnase municipal."}, K)[0], "fiche 4 close")

cree("/teams/", {"name": "Équipe pompage n° 1"}, A, "équipe")
cree("/teams/", {"name": "Équipe accueil du gymnase"}, A, "équipe")
cree("/zones/", {"nom": "Quartier de la Rivière"}, M, "zone")
cree("/missions/", {"titre": "Pomper les caves de la rue de la Rivière", "crise": CRISE, "description": "Cinq caves signalées, priorité au n° 12 (compteur électrique)."}, M, "mission")
cree("/formulaires-terrain/", {"titre": "Relevé de dégâts — habitation", "crise": CRISE}, M, "formulaire de terrain")
cree("/sites-sensibles/", {"nom": "École primaire Jules-Exemple", "latitude": 45.5300, "longitude": 4.6160}, M, "site sensible")
cree("/sites-sensibles/", {"nom": "EHPAD Les Tilleuls (exemple)", "latitude": 45.5275, "longitude": 4.6195}, M, "site sensible")
cree("/stocks/depots/", {"nom": "Local technique de la mairie"}, M, "dépôt de stock")
cree("/pcs-exercices/", {"date": "2026-10-03", "theme": "Crue du Gier : ouverture du centre d'accueil"}, M, "exercice")
cree("/dons/appels/", {"titre": "Couvertures et produits d'hygiène", "crise": CRISE}, M, "appel aux dons")
cree("/besoins/", {"nom": "Lits de camp"}, M, "besoin")
cree("/recherches-personnes/", {"nom": "Exemple", "prenom": "Bernard", "age": 74, "source": "PROCHE", "ville": "Saint-Exemple", "contact_nom": "Jeanne Perrin", "contact_email": "habitante@courriel.exemple", "contact_telephone": "0600000000", "crise": CRISE}, H, "recherche de personne")
