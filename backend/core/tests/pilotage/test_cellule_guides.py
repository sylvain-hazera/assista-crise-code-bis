"""Cellule de crise conforme aux guides (29/11/2026) : main courante numérotée, posture et
direction des opérations, postes de la cellule, relève par poste, compte rendu d'actions
communales, recueil des faits, anticipation, RETEX à froid, exercice, FR-Alert, compteurs."""
import datetime

import pytest
from django.contrib.gis.geos import Point
from django.core import mail
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core.cellule_coordination import poste_du_dossier
from core.models import (
    ActionCellule, AuditLog, ContactInstitution, Crisis, DecisionCellule, Dossier, EtatCellule, ImplicationInstitution,
    Institution, InstitutionType, InterlocuteurAlertePCS, JournalCollectivite, RevisionPCS, TenuePoste, User,
)


def _client(u):
    c = APIClient()
    c.force_authenticate(user=u)
    return c


@pytest.fixture
def cellule(db):
    t, _ = InstitutionType.objects.get_or_create(code="mairie", defaults={"libelle": "Mairie"})
    mairie = Institution.objects.create(nom="Mairie de Guides", type=t)
    ailleurs = Institution.objects.create(nom="Mairie Voisine", type=t)
    crise = Crisis.objects.create(name="Crue des guides", type="INONDATION", location=Point(4.6, 45.5, srid=4326), radius=2)
    ImplicationInstitution.objects.create(crise=crise, institution=mairie, type_implication="ACTEUR")
    comptes = {}
    for nom, inst in (("maire", mairie), ("adjoint", mairie), ("secretaire", mairie), ("autre", ailleurs)):
        u = User.objects.create_user(username=f"{nom}-gd@test.fr", email=f"{nom}-gd@test.fr", password="x", type="AUT_LOCALE",
                                     first_name=nom.capitalize(), last_name="Guide")
        u.institution = inst
        u.save()
        ContactInstitution.objects.create(institution=inst, utilisateur=u, actif=True)
        comptes[nom] = u
    return {"crise": crise, "mairie": mairie, **comptes}


def _journal(cellule):
    return list(JournalCollectivite.objects.filter(crise=cellule["crise"], institution=cellule["mairie"]).order_by("numero"))


@pytest.mark.django_db
class TestMainCourante:
    def test_entrees_numerotees_avec_origine_et_categorie(self, cellule):
        client = _client(cellule["maire"])
        r = client.post(reverse("journal-collectivite-list"), {
            "crise": str(cellule["crise"].id), "contenu": "La digue cède au lieu-dit les Saules",
            "categorie": "INFORMATION", "importance": "CRITIQUE", "origine": "Appel de la gendarmerie"}, format="json")
        assert r.status_code == 201, r.data
        assert r.data["numero"] == 1 and r.data["origine"] == "Appel de la gendarmerie"
        client.post(reverse("cellule-decision-list"), {"crise": str(cellule["crise"].id), "texte": "Évacuer les Saules",
                                                       "actions": [{"intitule": "Ouvrir le gymnase", "priorite": "P1"}]},
                    format="json")
        entrees = _journal(cellule)
        assert [e.numero for e in entrees] == [1, 2]
        assert entrees[1].categorie == "DECISION" and entrees[1].automatique and entrees[1].lien_type == "DecisionCellule"
        assert "Ouvrir le gymnase" in entrees[1].contenu

    def test_l_audit_ne_recopie_jamais_le_texte_saisi(self, cellule):
        client = _client(cellule["maire"])
        client.post(reverse("cellule-decision-list"), {"crise": str(cellule["crise"].id), "texte": "SECRET-DECISION"}, format="json")
        client.post(reverse("cellule-recueil-list"),
                    {"crise": str(cellule["crise"].id), "quoi": "SECRET-RECUEIL", "appelant": "SECRET-APPELANT"}, format="json")
        # AuditLog.commentaire est chiffré : on relit en Python.
        assert AuditLog.objects.exists()
        assert all("SECRET" not in (a.commentaire or "") for a in AuditLog.objects.all())

    def test_l_etat_d_une_action_liee_se_lit_dans_la_main_courante(self, cellule):
        client = _client(cellule["maire"])
        a = client.post(reverse("cellule-action-list"), {"crise": str(cellule["crise"].id), "intitule": "Sacs de sable",
                                                         "echeance": timezone.now().isoformat()}, format="json").data
        lignes = client.get(reverse("journal-collectivite-list"), {"crise": str(cellule["crise"].id)}).data
        lignes = lignes["results"] if isinstance(lignes, dict) else lignes
        liee = next(l for l in lignes if l["lien_id"] == a["id"])
        assert liee["action_statut"] == "À faire" and liee["action_echeance"]


@pytest.mark.django_db
class TestPostureEtDirection:
    def test_posture_par_defaut_puis_changements_traces(self, cellule):
        client = _client(cellule["maire"])
        url = reverse("cellule-etat-list")
        etat = client.get(url, {"crise": str(cellule["crise"].id)}).data
        assert etat["posture"] == "ACTIVE" and etat["rappel_prefecture"]
        client.post(url, {"crise": str(cellule["crise"].id), "posture": "POST_URGENCE"}, format="json")
        r = client.post(url, {"crise": str(cellule["crise"].id), "prefecture_informee": True}, format="json")
        assert r.data["prefecture_informee_le"]
        r = client.post(url, {"crise": str(cellule["crise"].id), "dos": "PREFET"}, format="json")
        assert r.data["dos"] == "PREFET"
        textes = [e.contenu for e in _journal(cellule)]
        assert any("Post-urgence" in t for t in textes)
        assert any("le maire reste chargé des actions de sauvegarde" in t for t in textes)
        assert AuditLog.objects.filter(objet_type="EtatCellule").count() == 3

    def test_activation_depuis_la_vigilance_rappelle_la_prefecture(self, cellule):
        client = _client(cellule["maire"])
        url = reverse("cellule-etat-list")
        client.post(url, {"crise": str(cellule["crise"].id), "posture": "VIGILANCE"}, format="json")
        r = client.post(url, {"crise": str(cellule["crise"].id), "posture": "ACTIVE"}, format="json")
        assert r.data["posture"] == "ACTIVE" and r.data["active_le"]
        assert any("L2212-4" in e.contenu for e in _journal(cellule))

    def test_chaque_commune_tient_sa_posture(self, cellule):
        ImplicationInstitution.objects.create(crise=cellule["crise"], institution=cellule["autre"].institution,
                                              type_implication="ACTEUR")
        _client(cellule["maire"]).post(reverse("cellule-etat-list"), {"crise": str(cellule["crise"].id), "posture": "VIGILANCE"},
                                       format="json")
        r = _client(cellule["autre"]).get(reverse("cellule-etat-list"), {"crise": str(cellule["crise"].id)})
        assert r.data["posture"] == "ACTIVE"


@pytest.mark.django_db
class TestPostes:
    def test_une_personne_trois_postes_et_plusieurs_personnes_un_poste(self, cellule):
        maire, adjoint = _client(cellule["maire"]), _client(cellule["adjoint"])
        url = reverse("cellule-postes-prendre")
        for poste in ("SOUTIEN", "LOGISTIQUE", "COORDINATION"):
            maire.post(url, {"crise": str(cellule["crise"].id), "poste": poste}, format="json")
        etat = adjoint.post(url, {"crise": str(cellule["crise"].id), "poste": "SOUTIEN"}, format="json").data
        soutien = next(p for p in etat["postes"] if p["code"] == "SOUTIEN")
        assert {t["nom"] for t in soutien["titulaires"]} == {"Maire Guide", "Adjoint Guide"}
        assert etat["mes_postes"] == ["SOUTIEN"]
        r = maire.get(reverse("cellule-postes-list"), {"crise": str(cellule["crise"].id)})
        assert set(r.data["mes_postes"]) == {"SOUTIEN", "LOGISTIQUE", "COORDINATION"}
        maire.post(reverse("cellule-postes-quitter"), {"crise": str(cellule["crise"].id), "poste": "LOGISTIQUE"}, format="json")
        assert TenuePoste.objects.filter(fin__isnull=True).count() == 3
        assert AuditLog.objects.filter(objet_type="TenuePoste", action__code="PRISE_PERMANENCE").count() == 4
        assert AuditLog.objects.filter(objet_type="TenuePoste", action__code="FIN_PERMANENCE").count() == 1
        assert any("quitte le poste Logistique" in e.contenu for e in _journal(cellule))

    def test_la_releve_d_un_poste_passe_le_poste(self, cellule):
        maire, adjoint = _client(cellule["maire"]), _client(cellule["adjoint"])
        maire.post(reverse("cellule-postes-prendre"), {"crise": str(cellule["crise"].id), "poste": "LOGISTIQUE"}, format="json")
        releve = maire.post(reverse("cellule-releve-list"), {"crise": str(cellule["crise"].id), "poste": "LOGISTIQUE",
                                                             "points_vigilance": "Groupe électrogène à surveiller"},
                            format="json").data
        assert releve["poste"] == "LOGISTIQUE"
        adjoint.post(reverse("cellule-releve-reprendre", args=[releve["id"]]))
        ouvertes = TenuePoste.objects.filter(fin__isnull=True, poste="LOGISTIQUE")
        assert [t.utilisateur for t in ouvertes] == [cellule["adjoint"]]

    def test_poste_inconnu_refuse(self, cellule):
        r = _client(cellule["maire"]).post(reverse("cellule-postes-prendre"), {"crise": str(cellule["crise"].id), "poste": "X"},
                                           format="json")
        assert r.status_code == 400


@pytest.mark.django_db
class TestCompteRendu:
    def _point(self, cellule):
        client = _client(cellule["maire"])
        d = client.post(reverse("cellule-decision-list"), {"crise": str(cellule["crise"].id), "texte": "Fermer le pont"},
                        format="json").data
        r = client.post(reverse("cellule-point-list"), {
            "crise": str(cellule["crise"].id), "participants": "Maire, adjoint", "situation": "Eau à 1,20 m rue Basse",
            "evolution": "Pic attendu à 18 h", "actions_en_cours": "Évacuation rue Basse", "besoins": "Deux pompes",
            "decisions": [d["id"]]}, format="json")
        assert r.status_code == 201, r.data
        return client, r.data

    def test_numerote_avec_ses_decisions_et_a_la_main_courante(self, cellule):
        client, point = self._point(cellule)
        assert point["numero"] == 1 and point["decisions"][0]["texte"] == "Fermer le pont"
        assert DecisionCellule.objects.get().point_id is not None
        assert any(e.categorie == "POINT" for e in _journal(cellule))
        second = client.post(reverse("cellule-point-list"), {"crise": str(cellule["crise"].id), "situation": "Décrue"},
                             format="json").data
        assert second["numero"] == 2

    def test_un_point_vide_est_refuse(self, cellule):
        r = _client(cellule["maire"]).post(reverse("cellule-point-list"), {"crise": str(cellule["crise"].id)}, format="json")
        assert r.status_code == 400

    def test_pdf_et_message_au_format_des_pompiers(self, cellule):
        client, point = self._point(cellule)
        r = client.get(reverse("cellule-compte-rendu-pdf", args=[point["id"]]))
        assert r.status_code == 200 and r["Content-Type"] == "application/pdf" and r.content[:4] == b"%PDF"
        message = client.get(reverse("cellule-compte-rendu-message", args=[point["id"]])).data["message"]
        assert "Je vois : Eau à 1,20 m rue Basse" in message and "Je prévois : Pic attendu à 18 h" in message
        assert "Je demande : Deux pompes" in message

    def test_envoi_aux_seuls_interlocuteurs_de_l_institution(self, cellule):
        client, point = self._point(cellule)
        prefecture = InterlocuteurAlertePCS.objects.create(nom="SIDPC", organisme="Préfecture", categorie="PREFECTURE",
                                                           mode_alerte="EMAIL", email="sidpc@prefecture.invalid")
        prefecture.institutions.add(cellule["mairie"])
        etranger = InterlocuteurAlertePCS.objects.create(nom="Autre", categorie="SDIS", mode_alerte="EMAIL",
                                                         email="autre@sdis.invalid")
        r = client.post(reverse("cellule-compte-rendu-envoyer", args=[point["id"]]),
                        {"destinataires": [str(prefecture.id), str(etranger.id)]}, format="json")
        assert r.status_code == 200, r.data
        assert len(mail.outbox) == 1 and mail.outbox[0].to == ["sidpc@prefecture.invalid"]
        assert mail.outbox[0].attachments[0][0] == "compte-rendu-1.pdf"
        assert any("envoyé à : Préfecture" in e.contenu for e in _journal(cellule))


@pytest.mark.django_db
class TestRecueilAnticipationRetex:
    def test_recueil_des_faits_avec_l_appelant_pour_origine(self, cellule):
        r = _client(cellule["maire"]).post(reverse("cellule-recueil-list"), {
            "crise": str(cellule["crise"].id), "appelant": "Brigade de gendarmerie", "quoi": "Rupture de digue",
            "ou": "Les Saules", "sources_incertitudes": "Témoin unique, non confirmé"}, format="json")
        assert r.status_code == 201
        entree = _journal(cellule)[-1]
        assert entree.origine == "Brigade de gendarmerie" and "non confirmé" in entree.contenu

    def test_une_situation_retenue_devient_une_decision(self, cellule):
        client = _client(cellule["maire"])
        s = client.post(reverse("cellule-situation-list"), {
            "crise": str(cellule["crise"].id), "situation": "Le pont est submergé", "idee_manoeuvre": "Déviation par le nord",
            "moyens_necessaires": "Deux barrières"}, format="json").data
        listes = client.get(reverse("cellule-situation-list"), {"crise": str(cellule["crise"].id)}).data
        assert "moyens_disponibles" in listes and listes["situations"][0]["id"] == s["id"]
        r = client.post(reverse("cellule-situation-retenir", args=[s["id"]]),
                        {"actions": [{"intitule": "Poser la déviation", "poste": "LOGISTIQUE", "priorite": "P1"}]}, format="json")
        assert r.data["retenue_le"] and r.data["decision"]
        action = ActionCellule.objects.get()
        assert action.poste == "LOGISTIQUE" and action.priorite == "P1" and action.moyens == "Deux barrières"

    def test_mesure_de_retex_integree_au_plan(self, cellule):
        client = _client(cellule["maire"])
        m = client.post(reverse("cellule-mesure-retex-list"), {
            "crise": str(cellule["crise"].id), "intitule": "Prévoir un second groupe électrogène", "nature": "CORRECTIVE",
            "responsable": "Services techniques", "echeance": "2027-01-15"}, format="json").data
        r = client.post(reverse("cellule-mesure-retex-integrer", args=[m["id"]]))
        assert r.data["integree_au_plan_le"] and r.data["statut"] == "FAIT"
        assert "second groupe" in RevisionPCS.objects.get().objet

    def test_debriefing_a_chaud(self, cellule):
        client = _client(cellule["maire"])
        client.post(reverse("cellule-retex-list"), {"crise": str(cellule["crise"].id), "chaud_participants": "Toute la cellule",
                                                    "vecu_equipe": "Fatigue après 20 h"}, format="json")
        r = client.get(reverse("cellule-retex-list"), {"crise": str(cellule["crise"].id)})
        assert r.data["retex"]["chaud_le"] and r.data["retex"]["vecu_equipe"] == "Fatigue après 20 h"
        assert any("Débriefing à chaud" in e.contenu for e in _journal(cellule))


@pytest.mark.django_db
class TestExerciceEtFRAlert:
    def test_injections_seulement_sur_une_crise_d_essai(self, cellule):
        client = _client(cellule["maire"])
        donnees = {"crise": str(cellule["crise"].id), "heure_prevue": timezone.now().isoformat(), "contenu": "Appel : école inondée",
                   "vecteur": "Téléphone"}
        assert client.post(reverse("cellule-inject-list"), donnees, format="json").status_code == 400
        Crisis.objects.filter(pk=cellule["crise"].pk).update(essai=True)
        i = client.post(reverse("cellule-inject-list"), donnees, format="json").data
        r = client.post(reverse("cellule-inject-jouer", args=[i["id"]]))
        assert r.data["joue_le"]
        assert any(e.contenu.startswith("[EXERCICE]") for e in _journal(cellule))

    def test_demande_fr_alert(self, cellule):
        client = _client(cellule["maire"])
        apercu = client.get(reverse("cellule-fr-alert-apercu"), {"crise": str(cellule["crise"].id)}).data
        assert apercu["rayon_m"] == 2000 and apercu["limites"]["SMS"] == 160
        message = client.post(reverse("cellule-fr-alert-message"), {
            "crise": str(cellule["crise"].id), "nature": "INONDATION", "commune": "Guides", "zone": "Quartier des Saules",
            "consignes": ["Montez à l'étage", "N'allez pas chercher vos enfants à l'école"]}, format="json").data
        assert message["message"].startswith("ALERTE INONDATION\nMessage du maire de Guides")
        r = client.post(reverse("cellule-fr-alert-pdf"), {"crise": str(cellule["crise"].id), "message": message["message"],
                                                          "vecteurs": ["SMS"]}, format="json")
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
        r = client.post(reverse("cellule-fr-alert-envoyee"), {"crise": str(cellule["crise"].id)}, format="json")
        assert _journal(cellule)[-1].importance == "CRITIQUE"


@pytest.mark.django_db
class TestCoordination:
    def test_poste_du_dossier(self):
        assert poste_du_dossier("", True, None) == "COORDINATION"
        assert poste_du_dossier("", False, "MATERIEL") == "LOGISTIQUE"
        assert poste_du_dossier("", False, "COMPETENCE") == "SOUTIEN"
        assert poste_du_dossier("LOGISTIQUE", True, None) == "LOGISTIQUE"

    def test_compteurs_par_poste_et_transmission(self, cellule):
        crise = cellule["crise"]
        d1 = Dossier.objects.create(numero="GD-1", crise=crise, titre="Cave inondée", statut="EN_ATTENTE_AFFECTATION",
                                    priorite="URGENTE")
        Dossier.objects.create(numero="GD-2", crise=crise, titre="Courses", statut="EN_ATTENTE_AFFECTATION")
        Dossier.objects.create(numero="GD-3", crise=crise, titre="Réglé", statut="RESOLU")
        client = _client(cellule["maire"])
        a_traiter = client.get(reverse("cellule_crise", args=[crise.id])).data["a_traiter"]
        assert a_traiter["postes"]["SOUTIEN"]["en_attente"] == 2 and a_traiter["postes"]["SOUTIEN"]["urgents"] == 1
        r = client.post(reverse("dossier-transmettre", args=[d1.id]), {"poste": "LOGISTIQUE", "motif": "Pompe"}, format="json")
        assert r.status_code == 200 and r.data["poste"] == "LOGISTIQUE" and r.data["poste_transmis_par_nom"] == "Maire Guide"
        a_traiter = client.get(reverse("cellule_crise", args=[crise.id])).data["a_traiter"]
        assert a_traiter["postes"]["LOGISTIQUE"]["en_attente"] == 1 and a_traiter["postes"]["SOUTIEN"]["en_attente"] == 1
        assert any("transmis au poste Logistique" in e.contenu for e in _journal(cellule))

    def test_filtres_crise_et_statut_de_la_liste_des_dossiers(self, cellule):
        crise = cellule["crise"]
        autre = Crisis.objects.create(name="Autre crise", type="INONDATION", location=Point(4.6, 45.5, srid=4326))
        Dossier.objects.create(numero="GD-4", crise=crise, titre="A", statut="EN_ATTENTE_AFFECTATION")
        Dossier.objects.create(numero="GD-5", crise=crise, titre="B", statut="RESOLU")
        Dossier.objects.create(numero="GD-6", crise=autre, titre="C", statut="EN_ATTENTE_AFFECTATION")
        admin = User.objects.create_user(username="adm-gd@test.fr", email="adm-gd@test.fr", password="x", type="ADMIN")
        r = _client(admin).get(reverse("dossier-list"), {"crise": str(crise.id), "statut": "EN_ATTENTE_AFFECTATION,EN_ATTENTE_DISTRIBUTION"})
        lignes = r.data["results"] if isinstance(r.data, dict) else r.data
        assert [d["numero"] for d in lignes] == ["GD-4"]

    def test_urgences_en_un_appel(self, cellule):
        from core import conversations as conv
        from core.models import Team
        equipe = Team.objects.create(name="Équipe Saules")
        equipe.assigned_crises.add(cellule["crise"])
        conversation = conv.conversation_equipe(equipe, cellule["crise"])
        conv.ecrire(conversation, "Personne bloquée sur un toit", auteur=cellule["adjoint"], urgent=True)
        conv.ecrire(conversation, "RAS", auteur=cellule["adjoint"])
        r = _client(cellule["maire"]).get(reverse("cellule_urgences", args=[cellule["crise"].id]))
        assert [m["texte"] for m in r.data] == ["Personne bloquée sur un toit"]
        assert r.data[0]["equipe_nom"] == "Équipe Saules"


@pytest.mark.django_db
class TestAstreinteEtKitPapier:
    def test_astreinte_du_moment_au_pilotage(self, cellule):
        client = _client(cellule["maire"])
        aujourd_hui = timezone.localdate()
        r = client.post("/api/pcs-astreintes/", {"personne": "M. Durand", "telephone": "0611223344",
                                                 "debut": aujourd_hui.isoformat(),
                                                 "fin": (aujourd_hui + datetime.timedelta(days=6)).isoformat()}, format="json")
        assert r.status_code == 201, r.data
        etat = client.get(reverse("cellule-etat-list"), {"crise": str(cellule["crise"].id)}).data
        assert etat["astreinte"]["personne"] == "M. Durand"
        r = client.post("/api/pcs-astreintes/", {"personne": "X", "debut": aujourd_hui.isoformat(),
                                                 "fin": (aujourd_hui - datetime.timedelta(days=1)).isoformat()}, format="json")
        assert r.status_code == 400

    def test_kit_papier(self, cellule):
        r = _client(cellule["maire"]).get("/api/dossier-pcs/kit-papier/")
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
        assert AuditLog.objects.filter(action__code="TELECHARGEMENT", objet_type="DossierPCS").exists()


@pytest.mark.django_db
class TestCarroyage:
    GEOJSON = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"CARRE": "B12"},
         "geometry": {"type": "Polygon", "coordinates": [[[4.50, 45.50], [4.52, 45.50], [4.52, 45.52], [4.50, 45.52], [4.50, 45.50]]]}},
        {"type": "Feature", "properties": {"code": "B13"},
         "geometry": {"type": "Polygon", "coordinates": [[[4.52, 45.50], [4.54, 45.50], [4.54, 45.52], [4.52, 45.52], [4.52, 45.50]]]}},
    ]}

    def _fichier(self):
        import json
        from django.core.files.uploadedfile import SimpleUploadedFile
        return SimpleUploadedFile("carroyage.geojson", json.dumps(self.GEOJSON).encode(), content_type="application/geo+json")

    def test_apercu_puis_import_puis_couche(self, cellule):
        client = _client(cellule["maire"])
        apercu = client.post("/api/couches-carto/carroyage/", {"fichier": self._fichier()}, format="multipart").data
        assert apercu == {"carres": 2, "exemples": ["B12", "B13"], "enregistre": False}
        r = client.post("/api/couches-carto/carroyage/", {"fichier": self._fichier(), "enregistrer": "1"}, format="multipart")
        assert r.data["enregistre"]
        couche = client.get("/api/couches-carto/carroyage/").data
        assert sorted(f["properties"]["nom"] for f in couche["features"]) == ["B12", "B13"]
        # Un nouvel import remplace l'ancien.
        client.post("/api/couches-carto/carroyage/", {"fichier": self._fichier(), "enregistrer": "1"}, format="multipart")
        assert len(client.get("/api/couches-carto/carroyage/").data["features"]) == 2
        assert client.delete("/api/couches-carto/carroyage/").status_code == 204
        assert client.get("/api/couches-carto/carroyage/").data["features"] == []

    def test_un_fichier_sans_surface_est_refuse(self, cellule):
        import json
        from django.core.files.uploadedfile import SimpleUploadedFile
        points = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
                                                            "geometry": {"type": "Point", "coordinates": [4.5, 45.5]}}]}
        r = _client(cellule["maire"]).post("/api/couches-carto/carroyage/", {
            "fichier": SimpleUploadedFile("p.geojson", json.dumps(points).encode())}, format="multipart")
        assert r.status_code == 400
