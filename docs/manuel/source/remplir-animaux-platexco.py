# Donnees INVENTEES du manuel (13/12/2026) : animaux d'elevage et Platexco, sur la pile du manuel.
# A lancer depuis l'hote apres graines.py et graines-voisine.py :  python3 remplir-animaux-platexco.py
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from api import appel  # noqa: E402

M, H, B = "maire@saint-exemple.exemple", "habitante@courriel.exemple", "benevole@secouristes.exemple"
V = "agent@val-fictif.exemple"
CRISE = appel("GET", "/crises/", qui=M)[1][0]["id"]


def cree(chemin, corps, qui, quoi):
    code, d = appel("POST", chemin, corps, qui)
    print(("OK   " if code in (200, 201) else "ECHEC"), code, quoi, "" if code in (200, 201) else str(d)[:300])
    return d if code in (200, 201) else None


def liste(d):
    return d if isinstance(d, list) else (d or {}).get("results", [])


# ---------------- Animaux d'elevage ----------------
if not liste(appel("GET", "/animaux/lots/", qui=M)[1]):
    chevaux = cree("/animaux/lots/", {
        "espece": "EQUIDES", "nombre_tetes": 6, "nom": "Chevaux du pré de la Rivière", "lieu_dit": "Pré de la Rivière",
        "latitude": 45.5262, "longitude": 4.6248, "detenteur_nom": "Jeanne Perrin", "detenteur_telephone": "0600000000",
        "autonomie": "AIDE_PARTIELLE", "moyens_propres": "Un van deux places", "precisions": "Une jument pleine, un poulain."},
        H, "lot : 6 chevaux (détentrice)")
    cree("/animaux/lots/", {
        "espece": "BOVINS", "nombre_tetes": 42, "nom": "Ferme des Granges", "lieu_dit": "Les Granges",
        "latitude": 45.5345, "longitude": 4.6080, "detenteur_nom": "Gaec des Granges (exemple)",
        "detenteur_telephone": "0600000002", "autonomie": "AUTONOME", "destination_prevue": "Estive de la Croix (exemple)"},
        M, "lot : 42 bovins (déclaré par la mairie)")
    cree("/animaux/lots/", {
        "espece": "VOLAILLES", "nombre_tetes": 3000, "nom": "Poulailler du Moulin", "lieu_dit": "Le Moulin",
        "latitude": 45.5228, "longitude": 4.6110, "detenteur_nom": "Earl du Moulin (exemple)",
        "detenteur_telephone": "0600000003", "autonomie": "NON_EVACUABLE", "electricite": "GROUPE",
        "groupe_puissance_kva": 40, "groupe_conso_l_h": 9, "carburant_stock_l": 180, "carburant_capacite_l": 400,
        "eau_stock_l": 6000, "eau_capacite_l": 10000, "eau_potable_requise": True},
        M, "lot : 3 000 volailles maintenues sur place")
    cree("/animaux/lots/", {
        "espece": "OVINS", "nombre_tetes": 25, "nom": "Moutons de la Roche", "lieu_dit": "La Roche",
        "latitude": 45.5310, "longitude": 4.6300, "detenteur_nom": "Paul Girard", "detenteur_telephone": "0600000004",
        "autonomie": "AIDE_TOTALE"}, M, "lot : 25 moutons")
    accueil = cree("/animaux/accueils/", {
        "nom": "Centre équestre des Tilleuls (exemple)", "type_accueil": "MIXTE", "latitude": 45.5402,
        "longitude": 4.6020, "adresse": "Chemin des Tilleuls, Saint-Exemple",
        "capacites": {"EQUIDES": 10, "BOVINS": 20, "OVINS": 40}, "surface_ha": 4, "eau_sur_place": True,
        "cloture": True, "abri": True, "contact_nom": "Centre équestre", "contact_telephone": "0600000005",
        "crise": CRISE, "reste_inscrit": True}, M, "lieu d'accueil")
    if accueil:
        cree(f"/animaux/accueils/{accueil['id']}/valider/", {}, M, "accueil validé")
    lots = [l["id"] for l in liste(appel("GET", "/animaux/lots/", qui=M)[1])]
    ordre = cree("/animaux/ordres/", {"crise": CRISE, "niveau": "EVACUER", "lots": lots,
                                      "message": "Montée du Gier : évacuez les animaux des prés de la Rivière et de la Roche."},
                 M, "ordre d'évacuation")
    if ordre:
        for l in ordre.get("lignes", []):
            if l.get("detenteur_nom") == "Jeanne Perrin":
                cree("/animaux/reponse-ordre/", {"ligne": l["id"], "reponse": "BESOIN_AIDE",
                                                 "commentaire": "Il me manque un van pour quatre chevaux."}, H, "réponse : besoin d'aide")
    if chevaux and accueil:
        t = cree("/animaux/transferts/", {"lot": chevaux["id"], "crise": CRISE, "sens": "ALLER", "tetes_prevues": 4,
                                          "accueil": accueil["id"], "conducteur": "Lucas Martel", "vehicule": "Van 2 places"},
                 M, "transfert prévu : 4 chevaux")
        if t:
            cree(f"/animaux/transferts/{t['id']}/avancer/", {"statut": "CHARGE", "tetes": 4, "personne": "Jeanne Perrin"}, M, "chargé")
            cree(f"/animaux/transferts/{t['id']}/avancer/", {"statut": "EN_ROUTE"}, M, "en route")
            cree(f"/animaux/transferts/{t['id']}/avancer/", {"statut": "ARRIVE", "tetes": 4, "personne": "Centre équestre"}, M, "arrivé")
    cree("/animaux/signalements/", {"type_signalement": "DIVAGANT", "espece": "OVINS", "nombre": 3, "latitude": 45.5290,
                                    "longitude": 4.6270, "commentaire": "Trois moutons sur la route de la Roche.", "crise": CRISE},
         B, "signalement : moutons divagants")

# ---------------- Platexco ----------------
def lieu(nom, adresse, lat, lon, qui):
    code, d = appel("POST", "/platexco/lieux-stockage/", {"nom": nom, "adresse": adresse, "latitude": lat, "longitude": lon}, qui)
    if code not in (200, 201):
        existants = appel("GET", "/platexco/lieux-stockage/", qui=qui)[1]
        d = next((x for x in liste(existants) if x["nom"] == nom), None)
    print("lieu", nom, code)
    return d["id"] if d else None


def annonce(qui, lieu_id, **c):
    corps = {"type": "PRET", "nature": "OBJET", "disponibilite": "IMMEDIATE", "lieu_stockage": lieu_id,
             "publier": True, "etoiles": 3}
    corps.update(c)
    return cree("/platexco/annonces/", corps, qui, "annonce : " + c["titre"])


if not liste(appel("GET", "/platexco/annonces/", qui=V)[1]):
    lv = lieu("Centre technique de Val-Fictif (exemple)", "Rue des Ateliers, Val-Fictif", 45.4770, 4.5150, V)
    ls = lieu("Local technique de la mairie", "Place de la Mairie, Saint-Exemple", 45.5290, 4.6170, M)
    annonce(V, lv, categorie="ENGINS", titre="Motopompe de relevage 60 m³/h", quantite="2",
            description="Avec tuyaux de 20 m. Transport par vos soins.", mobilisable_crise=True, etoiles=3)
    annonce(V, lv, categorie="ENGINS", titre="Groupe électrogène 60 kVA", quantite="1",
            description="Sur remorque, plein fait au départ.", mobilisable_crise=True, etoiles=4)
    annonce(V, lv, categorie="EVENEMENTIEL", titre="Lits de camp", quantite="40 lits",
            description="Stockés au centre technique.", mobilisable_crise=True, etoiles=2)
    annonce(V, lv, categorie="SIGNALISATION", titre="Barrières Vauban", quantite="60 barrières",
            description="Prêt pour les manifestations.", etoiles=2)
    annonce(M, ls, type="ECHANGE", categorie="EVENEMENTIEL", titre="Podium 6 x 4 m", quantite="1",
            description="Montage par nos agents possible.", contrepartie_souhaitee="Une sono", etoiles=3)
    annonce(M, ls, type="DON", categorie="VOIRIE", titre="Sable de chantier", quantite="environ 3 m³",
            description="Reste d'un chantier, à venir chercher.", etoiles=1)
print("fini")

# ---------------- Platexco : echanges (13/12/2026) ----------------
def annonces_de(qui):
    return {a["titre"]: a for a in liste(appel("GET", "/platexco/annonces/", qui=qui)[1])}


if not liste(appel("GET", "/platexco/echanges/", qui=M)[1]):
    voisines = annonces_de(M)
    nos = {a["titre"]: a for a in liste(appel("GET", "/platexco/annonces/?nous=1", qui=M)[1])}
    pompe = voisines.get("Motopompe de relevage 60 m³/h")
    lits = voisines.get("Lits de camp")
    barrieres = voisines.get("Barrières Vauban")
    # 1. En crise : Saint-Exemple emprunte la motopompe de Val-Fictif ; valide des deux cotes.
    e = cree("/platexco/echanges/", {"annonce_id": pompe["id"], "crise_id": CRISE,
                                     "message": "Pour les caves de la rue de la Rivière."}, M, "échange de crise : motopompe") if pompe else None
    if e:
        cree(f"/platexco/echanges/{e['id']}/valider/", {}, V, "validé par Val-Fictif")
    # 2. Au quotidien : les lits de camp, valides.
    e = cree("/platexco/echanges/", {"annonce_id": lits["id"], "message": "Pour le centre d'accueil du gymnase."}, M, "échange : lits de camp") if lits else None
    if e:
        cree(f"/platexco/echanges/{e['id']}/valider/", {}, V, "validé par Val-Fictif")
    # 3. En attente : les barrieres, proposees par Saint-Exemple, a valider par Val-Fictif.
    # (celui qui propose valide d'office pour sa collectivite)
    cree("/platexco/echanges/", {"annonce_id": barrieres["id"], "message": "Pour la fête de la Saint-Jean."}, M, "échange proposé : barrières") if barrieres else None
print("échanges faits")
