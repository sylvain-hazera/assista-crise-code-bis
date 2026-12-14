"""Annuaire et plans d'une manifestation, répertoire de la commune (14/12/2026)."""
import datetime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from core import partage_manifestation as pm
from core.models import AstreintePCS, ContactInstitution, DossierPCS, InterlocuteurAlertePCS, PartageManifestation
from core.tests.test_partage_manifestation import _client, _publier, scene  # noqa: F401 -- fixture partagée


@pytest.fixture
def scene_plus(scene, create_user):
    """La scène des partages, plus Max : membre de l'association, pas inscrit."""
    max_ = create_user(username="max@asso.fr", email="max@asso.fr", type="VOLUNTEER")
    ContactInstitution.objects.create(institution=scene["asso"], utilisateur=max_, actif=True)
    scene["max"] = _client(max_)
    return scene


def _inscrire(scene, m, qui="lea"):
    scene[qui].post(reverse("manifestation_poste", args=[m["postes"][0]["id"]]), {"geste": "inscrire"}, format="json")


@pytest.mark.django_db
class TestAnnuaireDeLaManifestation:
    def test_le_bureau_tient_l_annuaire_les_inscrits_le_lisent(self, scene_plus):
        s = scene_plus
        m = _publier(s)
        url = reverse("manifestation_contacts", args=[m["id"]])
        r = s["bureau"].post(url, {"role": "Poste de secours", "organisme": "Croix-Blanche", "telephone": "0600000000"},
                             format="json")
        assert r.status_code == 201 and r.data["contacts"][0]["organisme"] == "Croix-Blanche"
        # Un membre ne modifie pas l'annuaire.
        assert s["lea"].post(url, {"role": "Sono", "nom": "X", "telephone": "1"}, format="json").status_code == 403
        fiche = reverse("manifestation", args=[m["id"]])
        # Membre non inscrit : rien ; inscrite : l'annuaire.
        assert s["max"].get(fiche).data["contacts"] == []
        _inscrire(s, m)
        assert s["lea"].get(fiche).data["contacts"][0]["telephone"] == "0600000000"

    def test_un_contact_doit_etre_joignable_et_se_modifie(self, scene):
        m = _publier(scene)
        url = reverse("manifestation_contacts", args=[m["id"]])
        assert scene["bureau"].post(url, {"role": "Sono", "nom": "Jo"}, format="json").status_code == 400
        assert scene["bureau"].post(url, {"nom": "Jo", "telephone": "1"}, format="json").status_code == 400
        cid = scene["bureau"].post(url, {"role": "Sono", "nom": "Jo", "telephone": "1"}, format="json").data["contacts"][0]["id"]
        un = reverse("manifestation_contact", args=[m["id"], cid])
        assert scene["bureau"].patch(un, {"telephone": "0611"}, format="json").data["contacts"][0]["telephone"] == "0611"
        assert scene["bureau"].delete(un).data["contacts"] == []


@pytest.mark.django_db
class TestPlans:
    def test_le_bureau_joint_un_pdf_et_le_retire(self, scene):
        m = _publier(scene)
        url = reverse("manifestation_documents", args=[m["id"]])
        pdf = SimpleUploadedFile("plan-circulation.pdf", b"%PDF-1.4\n%essai\n", content_type="application/pdf")
        r = scene["bureau"].post(url, {"fichier": pdf}, format="multipart")
        assert r.status_code == 201, r.data
        doc = r.data["documents"][0]
        assert doc["nom"] == "plan-circulation.pdf"
        # Les membres le téléchargent ; seul le bureau le retire.
        un = reverse("manifestation_document", args=[m["id"], doc["id"]])
        assert scene["lea"].get(un).status_code == 200
        assert scene["lea"].delete(un).status_code == 403
        assert scene["bureau"].delete(un).data["documents"] == []

    def test_un_fichier_quelconque_est_refuse(self, scene):
        m = _publier(scene)
        faux = SimpleUploadedFile("plan.exe", b"MZ\x90\x00", content_type="application/octet-stream")
        r = scene["bureau"].post(reverse("manifestation_documents", args=[m["id"]]), {"fichier": faux}, format="multipart")
        assert r.status_code == 400


@pytest.mark.django_db
class TestRepertoireDeLaCommune:
    def _repertoire(self, scene, debut):
        """Une astreinte qui couvre la manifestation, une autre le mois suivant, un élu et la
        gendarmerie dans l'annuaire de crise."""
        dossier = DossierPCS.objects.create(institution=scene["mairie"])
        jour = timezone.localtime(debut).date()
        AstreintePCS.objects.create(dossier=dossier, personne="Cadre d'astreinte", telephone="0611111111",
                                    debut=jour - datetime.timedelta(days=2), fin=jour + datetime.timedelta(days=2))
        AstreintePCS.objects.create(dossier=dossier, personne="Astreinte du mois prochain", telephone="0622222222",
                                    debut=jour + datetime.timedelta(days=30), fin=jour + datetime.timedelta(days=37))
        elu = InterlocuteurAlertePCS.objects.create(nom="Adjoint à la sécurité", categorie="ELU_PERSONNEL_COMMUNAL",
                                                    telephone="0633333333", notes="interne : ne pas diffuser")
        gendarmerie = InterlocuteurAlertePCS.objects.create(nom="Brigade", categorie="GENDARMERIE_POLICE",
                                                            telephone="0644444444")
        elu.institutions.add(scene["mairie"])
        gendarmerie.institutions.add(scene["mairie"])

    def test_demande_par_defaut(self, scene):
        _publier(scene)
        assert PartageManifestation.objects.get().lignes.filter(element="REPERTOIRE_COMMUNE").exists()

    def test_accepte_le_minimum_seulement_et_aux_inscrits(self, scene_plus):
        s = scene_plus
        debut = timezone.now() + datetime.timedelta(hours=2)
        self._repertoire(s, debut)
        m = _publier(s, debut=debut)
        partage = PartageManifestation.objects.get()
        fiche = reverse("manifestation", args=[m["id"]])
        _inscrire(s, m)
        # Pas encore accepté : rien.
        assert "repertoire" not in s["lea"].get(fiche).data["partages"][0]["ouvert"]
        s["agent"].post(reverse("partage_commune", args=[partage.id]),
                        {"geste": "accepter", "element": "REPERTOIRE_COMMUNE"}, format="json")
        repertoire = s["lea"].get(fiche).data["partages"][0]["ouvert"]["repertoire"]
        noms = [r["nom"] for r in repertoire]
        # L'astreinte des dates de la manifestation, puis l'élu ; ni l'autre astreinte ni la gendarmerie.
        assert noms == ["Cadre d'astreinte", "Adjoint à la sécurité"]
        assert repertoire[0]["telephone"].endswith("611111111")
        assert "interne" not in str(repertoire)
        assert "repertoire" in s["bureau"].get(fiche).data["partages"][0]["ouvert"]
        # Membre non inscrit : non.
        assert "repertoire" not in s["max"].get(fiche).data["partages"][0]["ouvert"]
        # Hors de la fenêtre (veille → lendemain) : fermé.
        assert not pm.accorde(partage, "REPERTOIRE_COMMUNE", maintenant=timezone.now() + datetime.timedelta(days=3))


@pytest.mark.django_db
class TestAdministrateurQuiRegardeUneAssociation:
    def test_propose_l_association_regardee_et_cree_pour_elle(self, scene, create_user):
        admin = create_user(username="admin@plateforme.fr", email="admin@plateforme.fr", type="ADMIN")
        c = _client(admin)
        _publier(scene)
        # Sans « Je regarde » : rien à organiser proposé, toutes les manifestations listées.
        sans = c.get(reverse("manifestations")).data
        assert sans["associations_organisees"] == [] and sans["admin_choisir_association"] is True
        regard = {"HTTP_X_PERIMETRE": str(scene["asso"].id)}
        liste = c.get(reverse("manifestations"), **regard).data
        assert [a["id"] for a in liste["associations_organisees"]] == [str(scene["asso"].id)]
        assert len(liste["manifestations"]) == 1
        debut = timezone.now() + datetime.timedelta(days=3)
        r = c.post(reverse("manifestations"), {"institution": str(scene["asso"].id), "titre": "Exercice",
                                               "debut": debut.isoformat(),
                                               "fin": (debut + datetime.timedelta(hours=2)).isoformat()},
                   format="json", **regard)
        assert r.status_code == 201 and r.data["organise"] is True
        # Une mairie regardée : pas une association, rien de proposé, et la liste est vide.
        mairie = c.get(reverse("manifestations"), HTTP_X_PERIMETRE=str(scene["mairie"].id)).data
        assert mairie["associations_organisees"] == [] and mairie["manifestations"] == []
