"""Contrôle avant départ, anomalies, entretien et alertes du parc (16/12/2026).

« Créez des checklists pour chaque type de véhicule, versionnées et tracées ; planifiez
l'entretien par date ou kilométrage ; soyez alerté. » (demande de Sylvain, d'après AmbuCheck)
"""
import datetime

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import (
    AnomalieVehicule, ContactInstitution, Institution, InstitutionType, ModeleVehicule, Notification, Vehicule,
)


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def parc(create_user):
    t, _ = InstitutionType.objects.get_or_create(code="aasc", defaults={"libelle": "AASC"})
    asso = Institution.objects.create(nom="Secours du parc", type=t, commune_code="29027")
    pres = create_user(username="pres@parc.fr", email="pres@parc.fr", type="UTIL_SIMPLE")
    ContactInstitution.objects.create(institution=asso, utilisateur=pres, actif=True, membre_bureau=True)
    equipier = create_user(username="eq@parc.fr", email="eq@parc.fr", type="UTIL_SIMPLE")
    ContactInstitution.objects.create(institution=asso, utilisateur=equipier, actif=True)
    modele = ModeleVehicule.objects.create(institution=asso, nom="VPSP", environment="PROD")
    vehicule = Vehicule.objects.create(institution=asso, modele=modele, indicatif="VPSP 1", environment="PROD",
                                       kilometrage=50000)
    return {"asso": asso, "pres": pres, "equipier": equipier, "modele": modele, "vehicule": vehicule}


def _checklist(parc, points=None):
    points = points or [
        {"section": "Cabine", "libelle": "Gilets haute visibilité", "type": "PRESENCE"},
        {"section": "Cellule", "libelle": "Brancard", "type": "ETAT", "bloquant": True},
        {"section": "Sac PS", "libelle": "Compresses", "type": "QUANTITE", "quantite_attendue": 10},
        {"libelle": "Kilométrage", "type": "KILOMETRAGE"},
    ]
    r = _client(parc["pres"]).post(reverse("modele-vehicule-checklist", args=[parc["modele"].id]),
                                   {"points": points}, format="json")
    assert r.status_code == 201, r.content
    return r.json()


def _reponses(formulaire, **par_libelle):
    reponses = []
    for p in formulaire["points"]:
        r = {"point": p["id"], "resultat": "OK"}
        r.update(par_libelle.get(p["libelle"], {}))
        reponses.append(r)
    return reponses


class TestChecklist:

    def test_modifier_la_liste_cree_une_version(self, parc):
        assert _checklist(parc)["version"] == 1
        v2 = _checklist(parc, [{"libelle": "Extincteur", "type": "PRESENCE"}])
        assert v2["version"] == 2 and [p["libelle"] for p in v2["points"]] == ["Extincteur"]
        assert [v["actif"] for v in v2["versions"]] == [True, False]

    def test_un_simple_membre_ne_modifie_pas_la_liste(self, parc):
        r = _client(parc["equipier"]).post(reverse("modele-vehicule-checklist", args=[parc["modele"].id]),
                                           {"points": [{"libelle": "X"}]}, format="json")
        assert r.status_code == 403


class TestControle:

    def test_un_equipier_signe_un_controle_conforme(self, parc):
        _checklist(parc)
        client = _client(parc["equipier"])
        v = parc["vehicule"]
        form = client.get(reverse("vehicule-formulaire-controle", args=[v.id])).json()
        assert len(form["points"]) == 4
        r = client.post(reverse("vehicule-controles", args=[v.id]), {
            "signe_nom": "Jean Équipier", "reponses": _reponses(form, **{"Compresses": {"quantite": 12},
                                                                         "Kilométrage": {"quantite": 50420}}),
        }, format="json")
        assert r.status_code == 201, r.content
        assert r.json()["controle"]["conforme"] is True
        v.refresh_from_db()
        assert v.kilometrage == 50420

    def test_il_faut_signer_et_tout_verifier(self, parc):
        _checklist(parc)
        client = _client(parc["equipier"])
        v = parc["vehicule"]
        form = client.get(reverse("vehicule-formulaire-controle", args=[v.id])).json()
        url = reverse("vehicule-controles", args=[v.id])
        assert client.post(url, {"signe_nom": "", "reponses": _reponses(form)}, format="json").status_code == 400
        assert client.post(url, {"signe_nom": "Jean", "reponses": _reponses(form)[:2]}, format="json").status_code == 400

    def test_une_anomalie_bloquante_immobilise_le_vehicule_et_previent_le_bureau(self, parc):
        _checklist(parc)
        client = _client(parc["equipier"])
        v = parc["vehicule"]
        form = client.get(reverse("vehicule-formulaire-controle", args=[v.id])).json()
        r = client.post(reverse("vehicule-controles", args=[v.id]), {
            "signe_nom": "Jean", "reponses": _reponses(form, **{
                "Brancard": {"resultat": "DEFECTUEUX", "commentaire": "sangle déchirée"},
                "Compresses": {"quantite": 4}}),
        }, format="json")
        assert r.status_code == 201
        assert r.json()["anomalies"] == 2 and r.json()["bloquantes"] == 1
        assert r.json()["controle"]["conforme"] is False
        etat = _client(parc["pres"]).get(reverse("vehicule-detail", args=[v.id])).json()
        assert etat["etat"]["code"] == "MAINTENANCE"
        assert etat["anomalies_ouvertes"] == {"total": 2, "bloquantes": 1}
        assert any("VPSP 1" in n.titre for n in Notification.objects.filter(utilisateur=parc["pres"]))

        # Le bureau la suit jusqu'à la résolution : le véhicule redevient disponible.
        bloquante = AnomalieVehicule.objects.get(vehicule=v, gravite="BLOQUANTE")
        url = reverse("vehicule-suivre-anomalie", args=[v.id, bloquante.id])
        assert _client(parc["equipier"]).post(url, {"statut": "RESOLUE"}, format="json").status_code == 403
        r = _client(parc["pres"]).post(url, {"statut": "RESOLUE", "cout": "45,50", "garage": "Garage du centre",
                                             "resolution": "Sangle remplacée"}, format="json")
        assert r.status_code == 200, r.content
        etat = _client(parc["pres"]).get(reverse("vehicule-detail", args=[v.id])).json()
        assert etat["etat"]["code"] == "DISPONIBLE"

    def test_la_dotation_se_lit_dans_le_stock_du_vehicule(self, parc):
        client = _client(parc["pres"])
        v = parc["vehicule"]
        contenu = client.post(reverse("vehicule-materiel", args=[v.id]),
                              {"designation": "Couverture de survie", "quantite": 3}, format="json").json()
        article = contenu["lignes"][0]["article"]
        _checklist(parc, [{"libelle": "Couvertures de survie", "type": "QUANTITE", "article": article,
                           "quantite_attendue": 5}])
        form = client.get(reverse("vehicule-formulaire-controle", args=[v.id])).json()
        assert form["points"][0]["a_bord"] == 3
        from core.parc_vehicules import alertes
        assert any("Dotation incomplète" in l for l in alertes(parc["asso"], "PROD"))

    def test_un_etranger_ne_controle_pas(self, create_user, parc):
        _checklist(parc)
        etranger = create_user(username="x@parc.fr", email="x@parc.fr", type="UTIL_SIMPLE")
        r = _client(etranger).get(reverse("vehicule-formulaire-controle", args=[parc["vehicule"].id]))
        assert r.status_code == 404


class TestEntretien:

    def test_un_plan_par_kilometrage_devient_du_puis_repart(self, parc):
        client = _client(parc["pres"])
        v = parc["vehicule"]
        r = client.post(reverse("vehicule-ajouter-plan", args=[v.id]), {
            "libelle": "Vidange", "tous_les_km": 15000, "tous_les_mois": 12,
            "dernier_km": 35500, "dernier_le": datetime.date.today().isoformat()}, format="json")
        plan = r.json()["plans"][0]
        assert plan["echeance"]["km"] == 50500 and plan["echeance"]["etat"] == "proche"   # 50 000 km : à 500 km
        v.kilometrage = 50600
        v.save()
        from core.parc_vehicules import alertes
        assert any("Entretien dû : Vidange" in l for l in alertes(parc["asso"], "PROD"))
        r = client.post(reverse("vehicule-ajouter-entretien", args=[v.id]), {
            "plan": plan["id"], "date": datetime.date.today().isoformat(), "kilometrage": 50700,
            "cout": "189.90", "garage": "Garage du centre"}, format="json")
        assert r.status_code == 200, r.content
        donnees = r.json()
        assert donnees["plans"][0]["echeance"]["km"] == 65700 and donnees["plans"][0]["echeance"]["etat"] == "a_jour"
        assert donnees["historique"][0]["libelle"] == "Vidange"
        assert str(donnees["cout_total"]) in ("189.90", "189.9")

    def test_les_papiers_alertent(self, parc):
        from core.parc_vehicules import alertes
        v = parc["vehicule"]
        v.echeance_assurance = datetime.date.today() - datetime.timedelta(days=2)
        v.save()
        assert any("Assurance dépassé" in l for l in alertes(parc["asso"], "PROD"))

    def test_le_releve_quotidien_comprend_le_parc(self, parc):
        from core.alertes_stock import releve
        v = parc["vehicule"]
        v.echeance_controle_technique = datetime.date.today() + datetime.timedelta(days=5)
        v.save()
        assert any(l.startswith("Véhicule VPSP 1 — Contrôle technique") for l in releve(parc["asso"], "PROD"))


class TestSitesEtEtiquette:

    def test_filtrer_par_local(self, parc):
        from core.models import DepotStock
        local = DepotStock.objects.create(institution=parc["asso"], nom="Local de Brest", environment="PROD")
        client = _client(parc["pres"])
        r = client.patch(reverse("vehicule-detail", args=[parc["vehicule"].id]), {"base": str(local.id)}, format="json")
        assert r.status_code == 200 and r.json()["base_nom"] == "Local de Brest"
        assert len(client.get(reverse("vehicule-list"), {"base": str(local.id)}).json()) == 1
        autre = DepotStock.objects.create(institution=parc["asso"], nom="Garage", environment="PROD")
        assert client.get(reverse("vehicule-list"), {"base": str(autre.id)}).json() == []

    def test_l_etiquette_est_un_qr_code(self, parc):
        r = _client(parc["equipier"]).get(reverse("vehicule-etiquette", args=[parc["vehicule"].id]))
        assert r.status_code == 200 and r["Content-Type"] == "image/png"
        assert r.content[:8] == b"\x89PNG\r\n\x1a\n"


class TestAjoutsStockPulse:
    """Réarmement, rappel à 7 jours, carnet de bord, dégât pointé, prêt du véhicule, commande
    préparée sous le seuil (16/12/2026)."""

    def test_rearmer_depuis_le_local(self, parc):
        from core import stocks
        from core.models import ArticleStock, DepotStock
        from django.db import transaction
        client = _client(parc["pres"])
        v = parc["vehicule"]
        local = DepotStock.objects.create(institution=parc["asso"], nom="Local", environment="PROD")
        v.base = local
        v.save()
        contenu = client.post(reverse("vehicule-materiel", args=[v.id]),
                              {"designation": "Compresses", "quantite": 2}, format="json").json()
        article = ArticleStock.objects.get(pk=contenu["lignes"][0]["article"])
        with transaction.atomic():
            stocks.enregistrer(article=article, depot=local, type_mouvement="ENTREE", quantite=5, auteur=parc["pres"])
        _checklist(parc, [{"libelle": "Compresses", "type": "QUANTITE", "article": str(article.id), "quantite_attendue": 10}])
        apercu = _client(parc["equipier"]).get(reverse("vehicule-rearmement", args=[v.id])).json()
        assert apercu["lignes"][0]["manque"] == 8 and apercu["lignes"][0]["disponible"] == 5
        bilan = _client(parc["equipier"]).post(reverse("vehicule-rearmement", args=[v.id]), {}, format="json").json()
        assert bilan["transfere"][0]["quantite"] == 5 and bilan["restant"][0]["quantite"] == 3
        form = client.get(reverse("vehicule-formulaire-controle", args=[v.id])).json()
        assert form["points"][0]["a_bord"] == 7

    def test_rappel_a_une_semaine(self, parc):
        from core.parc_vehicules import alertes
        v = parc["vehicule"]
        v.echeance_controle_technique = datetime.date.today() + datetime.timedelta(days=3)
        v.save()
        assert any("cette semaine" in l for l in alertes(parc["asso"], "PROD"))

    def test_carnet_de_bord_fait_avancer_le_compteur(self, parc):
        v = parc["vehicule"]
        r = _client(parc["equipier"]).post(reverse("vehicule-carnet", args=[v.id]), {
            "motif": "DPS course", "km_depart": 50000, "km_arrivee": 50120, "litres": "42,5", "montant": "78.30"}, format="json")
        assert r.status_code == 201, r.content
        assert r.json()["lignes"][0]["conducteur"] and r.json()["kilometrage"] == 50120
        assert _client(parc["equipier"]).post(reverse("vehicule-carnet", args=[v.id]), {
            "km_depart": 100, "km_arrivee": 50}, format="json").status_code == 400

    def test_degat_pointe_sur_le_schema_avec_photo(self, parc):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        tampon = io.BytesIO()
        Image.new("RGB", (8, 8), "red").save(tampon, format="JPEG")
        r = _client(parc["equipier"]).post(reverse("vehicule-anomalies", args=[parc["vehicule"].id]), {
            "libelle": "Rayure portière", "gravite": "MINEURE", "zone": "GAUCHE",
            "photo": SimpleUploadedFile("p.jpg", tampon.getvalue(), content_type="image/jpeg")}, format="multipart")
        assert r.status_code == 201, r.content
        a = r.json()[0]
        assert a["zone"] == "GAUCHE" and a["zone_libelle"] == "Côté gauche" and a["photo"]
        assert _client(parc["equipier"]).post(reverse("vehicule-anomalies", args=[parc["vehicule"].id]), {
            "libelle": "X", "zone": "VOLANT"}, format="multipart").status_code == 400

    def test_preter_le_vehicule(self, parc):
        from core.models import TiersStock
        v = parc["vehicule"]
        tiers = TiersStock.objects.create(institution=parc["asso"], nom="Secours voisins", environment="PROD")
        url = reverse("vehicule-prets", args=[v.id])
        assert _client(parc["equipier"]).post(url, {"tiers": str(tiers.id)}, format="json").status_code == 403
        r = _client(parc["pres"]).post(url, {"tiers": str(tiers.id), "km_depart": 50000}, format="json")
        assert r.status_code == 201, r.content
        pret = r.json()["prets"][0]
        assert _client(parc["pres"]).get(reverse("vehicule-detail", args=[v.id])).json()["etat"]["code"] == "PRET"
        assert _client(parc["pres"]).post(url, {"tiers": str(tiers.id)}, format="json").status_code == 400
        assert _client(parc["pres"]).get(reverse("vehicule-fiche-pret", args=[v.id, pret["id"]]))["Content-Type"] == "application/pdf"
        r = _client(parc["pres"]).post(reverse("vehicule-rendre-pret", args=[v.id, pret["id"]]),
                                       {"etat_retour": "BON", "km_retour": 50400}, format="json")
        assert r.status_code == 200, r.content
        assert r.json()["prets"][0]["statut"] == "RENDU"
        v.refresh_from_db()
        assert v.kilometrage == 50400
        assert _client(parc["pres"]).get(reverse("vehicule-detail", args=[v.id])).json()["etat"]["code"] == "DISPONIBLE"

    def test_commande_preparee_sous_le_seuil(self, parc, create_user):
        from decimal import Decimal
        from django.db import transaction
        from core import stocks
        from core.models import ArticleStock, CommandeStock, DepotStock, LigneCommandeStock, TiersStock
        from core.stocks_echanges import preparer_reappro
        from core.alertes_stock import releve
        asso = parc["asso"]
        local = DepotStock.objects.create(institution=asso, nom="Local", environment="PROD")
        fournisseur = TiersStock.objects.create(institution=asso, nom="Fournitures médicales", environment="PROD")
        gants = ArticleStock.objects.create(institution=asso, reference="GANTS", designation="Gants", seuil_alerte=10,
                                            environment="PROD")
        sans = ArticleStock.objects.create(institution=asso, reference="SANS", designation="Sans fournisseur", seuil_alerte=5,
                                           environment="PROD")
        ancienne = CommandeStock.objects.create(institution=asso, tiers=fournisseur, numero="CF-2026-0001", statut="RECUE",
                                                cree_par=parc["pres"], depot=local, environment="PROD")
        LigneCommandeStock.objects.create(commande=ancienne, article=gants, quantite=50, quantite_recue=50)
        with transaction.atomic():
            stocks.enregistrer(article=gants, depot=local, type_mouvement="ENTREE", quantite=4, auteur=parc["pres"])
        bilan = preparer_reappro(asso, "PROD")
        assert [p["article"] for p in bilan["prepare"]] == ["Gants"] and bilan["prepare"][0]["quantite"] == Decimal(16)
        assert bilan["sans_fournisseur"] == ["Sans fournisseur"]
        assert preparer_reappro(asso, "PROD")["prepare"] == []        # déjà en commande : pas deux fois
        brouillon = CommandeStock.objects.get(institution=asso, statut="BROUILLON")
        assert brouillon.cree_par is None and brouillon.tiers == fournisseur
        assert any(l.startswith("Commande préparée") for l in releve(asso, "PROD"))


class TestManquesConcurrents:
    """Les 15 manques relevés chez eBrigade, ResQR et Skuyrel (16/12/2026)."""

    def test_scelle_rompu_ou_change_cree_une_anomalie(self, parc):
        _checklist(parc, [{"section": "Sac PS", "libelle": "Sac PS — scellé", "type": "SCELLE"}])
        client = _client(parc["equipier"])
        v = parc["vehicule"]
        url = reverse("vehicule-controles", args=[v.id])
        point = client.get(reverse("vehicule-formulaire-controle", args=[v.id])).json()["points"][0]
        assert point["scelle_attendu"] is None
        r = client.post(url, {"signe_nom": "Jean", "reponses": [{"point": point["id"], "resultat": "OK", "scelle": "A100"}]},
                        format="json")
        assert r.json()["controle"]["conforme"] is True                 # premier relevé : posé
        point = client.get(reverse("vehicule-formulaire-controle", args=[v.id])).json()["points"][0]
        assert point["scelle_attendu"] == "A100"
        assert client.post(url, {"signe_nom": "Jean", "reponses": [{"point": point["id"], "resultat": "OK"}]},
                           format="json").status_code == 400           # numéro exigé
        r = client.post(url, {"signe_nom": "Jean", "reponses": [{"point": point["id"], "resultat": "OK", "scelle": "A200"}]},
                        format="json")
        assert r.json()["anomalies"] == 1
        assert "au lieu de A100" in AnomalieVehicule.objects.get(vehicule=v).libelle
        # Réarmé, un scellé neuf est posé : le contrôle suivant est conforme.
        client.post(reverse("vehicule-scelles", args=[v.id]), {"point": "Sac PS — scellé", "numero": "A300"}, format="json")
        r = client.post(url, {"signe_nom": "Jean", "reponses": [{"point": point["id"], "resultat": "OK", "scelle": "A300"}]},
                        format="json")
        assert r.json()["controle"]["conforme"] is True

    def test_controle_d_un_sac_seul(self, parc):
        _checklist(parc)
        client = _client(parc["equipier"])
        v = parc["vehicule"]
        form = client.get(reverse("vehicule-formulaire-controle", args=[v.id]), {"section": "Sac PS"}).json()
        assert [p["libelle"] for p in form["points"]] == ["Compresses"] and "Cabine" in form["sections"]
        r = client.post(reverse("vehicule-controles", args=[v.id]), {
            "signe_nom": "Jean", "section": "Sac PS", "reponses": _reponses(form, Compresses={"quantite": 10})}, format="json")
        assert r.status_code == 201, r.content
        qr = client.get(reverse("vehicule-etiquette", args=[v.id]), {"section": "Sac PS"})
        assert qr.status_code == 200

    def test_ecart_entre_depart_et_retour_de_renfort(self, parc):
        _checklist(parc)
        client = _client(parc["equipier"])
        v = parc["vehicule"]
        form = client.get(reverse("vehicule-formulaire-controle", args=[v.id])).json()
        url = reverse("vehicule-controles", args=[v.id])
        client.post(url, {"signe_nom": "J", "moment": "DEPART", "reponses": _reponses(form, Compresses={"quantite": 10})}, format="json")
        client.post(url, {"signe_nom": "J", "moment": "RETOUR", "reponses": _reponses(
            form, Compresses={"quantite": 3}, Brancard={"resultat": "DEFECTUEUX"})}, format="json")
        ecart = client.get(reverse("vehicule-ecart-renfort", args=[v.id])).json()
        assert {e["point"] for e in ecart["ecarts"]} == {"Compresses", "Brancard"}

    def test_hygiene_signee_et_alerte_de_retard(self, parc):
        from core.parc_vehicules import alertes
        v = parc["vehicule"]
        url = reverse("vehicule-hygiene", args=[v.id])
        assert _client(parc["equipier"]).post(url, {"libelle": "X"}, format="json").status_code == 403
        r = _client(parc["pres"]).post(url, {"libelle": "Désinfection cellule", "tous_les_jours": 7}, format="json").json()
        proto = r["protocoles"][0]
        assert proto["echeance"]["etat"] == "du"
        assert any("Hygiène en retard" in l for l in alertes(parc["asso"], "PROD"))
        r = _client(parc["equipier"]).post(reverse("vehicule-passage-hygiene", args=[v.id, proto["id"]]),
                                           {"signe_nom": "Jean", "produits": "Surfanios"}, format="json").json()
        assert r["protocoles"][0]["echeance"]["etat"] == "a_jour" and r["passages"][0]["produits"] == "Surfanios"

    def test_bouteille_oxygene_basse_puis_echangee(self, parc):
        from core.models import AppareilStock, DepotStock
        from core.parc_vehicules import alertes
        client = _client(parc["pres"])
        v = parc["vehicule"]
        client.post(reverse("vehicule-materiel", args=[v.id]), {"designation": "Couverture", "quantite": 1}, format="json")
        v.refresh_from_db()
        local = DepotStock.objects.create(institution=parc["asso"], nom="Local", environment="PROD")
        vide = AppareilStock.objects.create(institution=parc["asso"], depot=v.depot, designation="O2 5 L", numero="B1",
                                            gaz="O2", environment="PROD")
        pleine = AppareilStock.objects.create(institution=parc["asso"], depot=local, designation="O2 5 L", numero="B2",
                                              gaz="O2", pression_bar=200, environment="PROD")
        r = _client(parc["equipier"]).post(reverse("vehicule-geste-bouteille", args=[v.id, vide.id, "pression"]), {"bar": 30},
                                           format="json").json()
        assert r["a_bord"][0]["basse"] is True and [b["numero"] for b in r["reserve"]] == ["B2"]
        assert any("à échanger" in l for l in alertes(parc["asso"], "PROD"))
        r = _client(parc["equipier"]).post(reverse("vehicule-geste-bouteille", args=[v.id, vide.id, "echanger"]),
                                           {"pleine": str(pleine.id)}, format="json").json()
        assert [b["numero"] for b in r["a_bord"]] == ["B2"]
        vide.refresh_from_db()
        assert vide.depot == local

    def test_photo_de_rangement_et_rdv_garage(self, parc):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from core.parc_vehicules import alertes, signaler_anomalie
        _checklist(parc)
        tampon = io.BytesIO()
        Image.new("RGB", (8, 8), "blue").save(tampon, format="JPEG")
        r = _client(parc["pres"]).post(reverse("modele-vehicule-rangements", args=[parc["modele"].id]), {
            "section": "Sac PS", "photo": SimpleUploadedFile("r.jpg", tampon.getvalue(), content_type="image/jpeg")},
            format="multipart")
        assert r.status_code == 200 and "Sac PS" in r.json()
        form = _client(parc["equipier"]).get(reverse("vehicule-formulaire-controle", args=[parc["vehicule"].id])).json()
        assert "Sac PS" in form["rangements"]
        a = signaler_anomalie(parc["vehicule"], "Embrayage", par=parc["pres"])
        demain = (datetime.datetime.now() + datetime.timedelta(days=1)).replace(microsecond=0).isoformat()
        r = _client(parc["pres"]).post(reverse("vehicule-suivre-anomalie", args=[parc["vehicule"].id, a.id]),
                                       {"statut": "EN_REPARATION", "garage": "Garage du centre", "rdv_garage": demain}, format="json")
        assert r.status_code == 200, r.content
        assert any("Garage le" in l for l in alertes(parc["asso"], "PROD"))

    def test_dotations_personnelles(self, parc, create_user):
        client = _client(parc["pres"])
        r = client.post("/api/dotations/", {"institution": str(parc["asso"].id), "utilisateur": parc["equipier"].id,
                                            "type": "EPI", "designation": "Casque F2", "remis_le": "2026-12-01",
                                            "controle_prochain_le": "2026-12-20"}, format="json")
        assert r.status_code == 201, r.content
        assert len(_client(parc["equipier"]).get("/api/dotations/", {"moi": 1}).json()) == 1
        autre = _client(parc["pres"]).post("/api/dotations/", {"institution": str(parc["asso"].id), "utilisateur": parc["pres"].id,
                                                               "type": "BIP", "designation": "Bip", "remis_le": "2026-12-01"}, format="json")
        assert autre.status_code == 201
        vus = _client(parc["equipier"]).get("/api/dotations/").json()
        vus = vus["results"] if isinstance(vus, dict) else vus
        assert [d["designation"] for d in vus] == ["Casque F2"]        # pas le bip du président
        etranger = create_user(username="e@parc.fr", email="e@parc.fr", type="UTIL_SIMPLE")
        assert client.post("/api/dotations/", {"institution": str(parc["asso"].id), "utilisateur": etranger.id, "type": "BIP",
                                               "designation": "Bip", "remis_le": "2026-12-01"}, format="json").status_code == 400
        r = client.post(f"/api/dotations/{r.json()['id']}/retour/", {"motif": "ECHANGE"}, format="json")
        assert r.json()["motif_retour"] == "ECHANGE"

    def test_synthese_consignes_supervision_et_releve(self, parc):
        from core.models import Institution, Vehicule
        asso = parc["asso"]
        antenne = Institution.objects.create(nom="Antenne nord", type=asso.type, commune_code="29019", institution_parente=asso)
        Vehicule.objects.create(institution=antenne, modele=parc["modele"], indicatif="VL 1", environment="PROD")
        eq = _client(parc["equipier"])
        r = eq.post("/api/vehicules/consignes/", {"institution": str(asso.id), "texte": "VPSP 1 : plein à faire"}, format="json")
        assert r.status_code == 201 and r.json()["consignes"][0]["texte"] == "VPSP 1 : plein à faire"
        synthese = eq.get("/api/vehicules/synthese/", {"institution": str(asso.id)}).json()
        assert synthese["vehicules"][0]["indicatif"] == "VPSP 1" and synthese["vehicules"][0]["controle_du_jour"] is False
        assert eq.get("/api/vehicules/supervision/", {"institution": str(asso.id)}).status_code == 403
        sup = _client(parc["pres"]).get("/api/vehicules/supervision/", {"institution": str(asso.id)}).json()
        assert [l["nom"] for l in sup] == ["Secours du parc", "Antenne nord"]
        r = _client(parc["pres"]).post("/api/vehicules/releve/", {"institution": str(asso.id), "toujours": True}, format="json")
        assert r.json()["toujours"] is True

    def test_cartes_carburant_code_au_bureau_seul(self, parc):
        v = parc["vehicule"]
        url = reverse("vehicule-cartes", args=[v.id])
        r = _client(parc["pres"]).post(url, {"fournisseur": "Total", "fin_numero": "1234", "code": "9876"}, format="json")
        carte = r.json()[0]
        assert "code" not in carte and carte["a_un_code"] is True
        _client(parc["equipier"]).post(reverse("vehicule-carnet", args=[v.id]), {"litres": "40", "montant": "70", "carte": carte["id"]},
                                       format="json")
        assert _client(parc["equipier"]).post(reverse("vehicule-carte", args=[v.id, carte["id"]]), {}, format="json").status_code == 403
        assert _client(parc["pres"]).post(reverse("vehicule-carte", args=[v.id, carte["id"]]), {}, format="json").json()["code"] == "9876"

    def test_dossier_pdf_et_local(self, parc):
        from core.models import DepotStock
        v = parc["vehicule"]
        r = _client(parc["pres"]).get(reverse("vehicule-rapport", args=[v.id]))
        assert r.status_code == 200 and r["Content-Type"] == "application/pdf"
        local = DepotStock.objects.create(institution=parc["asso"], nom="Local", environment="PROD")
        v.base = local
        v.save()
        r = _client(parc["equipier"]).get(f"/api/vehicules/locaux/{local.id}/contenu/").json()
        assert r["vehicules"][0]["indicatif"] == "VPSP 1"
        assert _client(parc["equipier"]).get(f"/api/vehicules/locaux/{local.id}/etiquette/").status_code == 200


class TestPeremptionEtMoyens:
    """Péremptions à bord, lots et valises (16/12/2026)."""

    def _vehicule_arme(self, parc):
        from core import stocks
        from core.models import ArticleStock, DepotStock
        from django.db import transaction
        v = parc["vehicule"]
        local = DepotStock.objects.create(institution=parc["asso"], nom="Local", environment="PROD")
        v.base = local
        v.save()
        contenu = _client(parc["pres"]).post(reverse("vehicule-materiel", args=[v.id]),
                                             {"designation": "Compresses", "quantite": 1}, format="json").json()
        article = ArticleStock.objects.get(pk=contenu["lignes"][0]["article"])
        v.refresh_from_db()
        hier = datetime.date.today() - datetime.timedelta(days=1)
        with transaction.atomic():
            # À bord : 4 périmées d'hier, 5 bonnes jusqu'à dans 10 jours.
            stocks.enregistrer(article=article, depot=v.depot, type_mouvement="ENTREE", quantite=4, lot="VIEUX", date_peremption=hier)
            stocks.enregistrer(article=article, depot=v.depot, type_mouvement="ENTREE", quantite=5, lot="L10",
                               date_peremption=datetime.date.today() + datetime.timedelta(days=10))
            # Au local : un lot périmé, un lot lointain, un lot proche.
            stocks.enregistrer(article=article, depot=local, type_mouvement="ENTREE", quantite=50, lot="PERIME", date_peremption=hier)
            stocks.enregistrer(article=article, depot=local, type_mouvement="ENTREE", quantite=50, lot="LOIN",
                               date_peremption=datetime.date(2030, 1, 1))
            stocks.enregistrer(article=article, depot=local, type_mouvement="ENTREE", quantite=3, lot="PROCHE",
                               date_peremption=datetime.date.today() + datetime.timedelta(days=60))
        _checklist(parc, [{"libelle": "Compresses", "type": "QUANTITE", "article": str(article.id), "quantite_attendue": 10}])
        return v, article, local

    def test_le_controle_montre_les_dates_et_les_alertes_disent_ou(self, parc):
        from core.parc_vehicules import alertes
        v, _, _ = self._vehicule_arme(parc)
        point = _client(parc["equipier"]).get(reverse("vehicule-formulaire-controle", args=[v.id])).json()["points"][0]
        assert point["perime"] == 4 and point["peremption"] is not None
        lignes = alertes(parc["asso"], "PROD")
        assert any(l.startswith("VPSP 1 — Périmé à bord : Compresses, 4") for l in lignes)
        assert any(l.startswith("VPSP 1 — Bientôt périmé à bord : Compresses, 5") for l in lignes)

    def test_rearmer_retire_les_perimes_puis_prend_le_plus_proche(self, parc):
        from core import stocks
        v, article, local = self._vehicule_arme(parc)
        apercu = _client(parc["equipier"]).get(reverse("vehicule-rearmement", args=[v.id])).json()
        assert apercu["lignes"][0]["manque"] == 4          # 1 + 5 valides à bord : les 4 périmées ne comptent pas
        assert apercu["lignes"][0]["disponible"] == 53     # le lot périmé du local non plus
        bilan = _client(parc["equipier"]).post(reverse("vehicule-rearmement", args=[v.id]), {}, format="json").json()
        assert bilan["retire"][0]["quantite"] == 4
        aujourd_hui = datetime.date.today()
        hier = aujourd_hui - datetime.timedelta(days=1)
        assert stocks.quantite_en_stock(article, v.depot, lot="VIEUX", date_peremption=hier) == 0
        assert stocks.quantite_en_stock(article, v.depot, lot="PROCHE",
                                        date_peremption=aujourd_hui + datetime.timedelta(days=60)) == 3   # le plus proche d'abord
        assert stocks.quantite_en_stock(article, v.depot, lot="LOIN", date_peremption=datetime.date(2030, 1, 1)) == 1
        assert stocks.quantite_en_stock(article, local, lot="PERIME", date_peremption=hier) == 50       # jamais un périmé

    def test_point_peremption_releve_a_la_main(self, parc):
        from core.parc_vehicules import alertes
        _checklist(parc, [{"section": "Sac PS", "libelle": "Sérum physiologique", "type": "PEREMPTION"}])
        client = _client(parc["equipier"])
        v = parc["vehicule"]
        url = reverse("vehicule-controles", args=[v.id])
        form = client.get(reverse("vehicule-formulaire-controle", args=[v.id])).json()
        pid = form["points"][0]["id"]
        assert client.post(url, {"signe_nom": "J", "reponses": [{"point": pid, "resultat": "OK"}]}, format="json").status_code == 400
        bientot = (datetime.date.today() + datetime.timedelta(days=12)).isoformat()
        r = client.post(url, {"signe_nom": "J", "reponses": [{"point": pid, "resultat": "OK", "peremption": bientot}]}, format="json")
        assert r.json()["controle"]["conforme"] is True
        assert any("Bientôt périmé : Sérum physiologique (Sac PS)" in l for l in alertes(parc["asso"], "PROD"))
        hier = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        r = client.post(url, {"signe_nom": "J", "reponses": [{"point": pid, "resultat": "OK", "peremption": hier}]}, format="json")
        assert r.json()["anomalies"] == 1
        assert "périmé depuis" in AnomalieVehicule.objects.get(vehicule=v).libelle

    def test_une_valise_n_a_ni_controle_technique_ni_assurance(self, parc):
        from core.parc_vehicules import alertes
        valise = ModeleVehicule.objects.create(institution=parc["asso"], nom="Valise relais VHF", genre="LOT", environment="PROD")
        Vehicule.objects.create(institution=parc["asso"], modele=valise, indicatif="RELAIS 1", environment="PROD",
                                echeance_assurance=datetime.date.today() - datetime.timedelta(days=5))
        assert not any(l.startswith("RELAIS 1") for l in alertes(parc["asso"], "PROD"))
        r = _client(parc["pres"]).get("/api/vehicules/", {"institution": str(parc["asso"].id)}).json()
        r = r["results"] if isinstance(r, dict) else r
        assert {x["indicatif"]: x["genre"] for x in r}["RELAIS 1"] == "LOT"


class TestLeBenevoleDuVPSP:
    """Le bénévole qui fait l'inventaire de son VPSP (16/12/2026) : compte simple, mais membre de
    l'association. Son comptage fait foi, il charge et décharge, le bureau tient le stock."""

    def test_le_comptage_au_controle_remet_le_stock_de_bord(self, parc):
        from core import stocks
        v, article, _ = TestPeremptionEtMoyens()._vehicule_arme(parc)   # à bord : 1 + 4 VIEUX + 5 L10 = 10
        client = _client(parc["equipier"])
        form = client.get(reverse("vehicule-formulaire-controle", args=[v.id])).json()
        url = reverse("vehicule-controles", args=[v.id])
        r = client.post(url, {"signe_nom": "Jo", "reponses": _reponses(form, Compresses={"quantite": 6})}, format="json")
        assert r.status_code == 201, r.content
        assert r.json()["recales"] == ["Compresses"]
        assert stocks.quantite_en_stock(article, v.depot) == 6
        hier = datetime.date.today() - datetime.timedelta(days=1)
        assert stocks.quantite_en_stock(article, v.depot, lot="VIEUX", date_peremption=hier) == 0   # le plus tôt périmé part d'abord
        r = client.post(url, {"signe_nom": "Jo", "reponses": _reponses(form, Compresses={"quantite": 8})}, format="json")
        assert stocks.quantite_en_stock(article, v.depot) == 8
        r = client.post(url, {"signe_nom": "Jo", "reponses": _reponses(form, Compresses={"quantite": 8})}, format="json")
        assert r.json()["recales"] == []

    def test_un_equipier_charge_et_decharge(self, parc):
        v = parc["vehicule"]
        client = _client(parc["equipier"])
        r = client.post(reverse("vehicule-materiel", args=[v.id]), {"designation": "Couverture de survie", "quantite": 3}, format="json")
        assert r.status_code in (200, 201), r.content
        article = r.json()["lignes"][0]["article"]
        r = client.post(reverse("vehicule-retirer-materiel", args=[v.id]), {"article": article, "quantite": 1, "motif": "Utilisée"}, format="json")
        assert r.status_code in (200, 201), r.content

    def test_le_bureau_en_compte_simple_tient_le_stock_de_son_association(self, parc):
        pres = _client(parc["pres"])
        cree = pres.post("/api/stocks/articles/", {"reference": "O2-5", "designation": "Bouteille O2 5 L", "unite": "unité"}, format="json")
        assert cree.status_code == 201, cree.content
        assert cree.json()["institution"] == str(parc["asso"].id)
        assert [a["designation"] for a in pres.get("/api/stocks/articles/").json()] == ["Bouteille O2 5 L"]
        appareil = pres.post("/api/stocks/appareils/", {"designation": "Radio TPH700", "numero": "12", "etat": "EN_SERVICE"}, format="json")
        assert appareil.status_code == 201, appareil.content
        # Un équipier, sans le bureau : pas la page du stock (il charge son véhicule depuis /terrain).
        assert _client(parc["equipier"]).get("/api/stocks/articles/").status_code == 403
