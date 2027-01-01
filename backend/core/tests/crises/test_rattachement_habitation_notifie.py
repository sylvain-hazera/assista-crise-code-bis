"""Une demande de rattachement à une habitation prévient la commune, puis son auteur (31/12/2026)."""
from core.models import Habitation, Notification, RattachementHabitation
from core.tests.crises.test_depot_jusqu_au_responsable import PROD, _client, monde  # noqa: F401


def test_la_commune_puis_le_demandeur_sont_prevenus(monde):  # noqa: F811
    maison = Habitation.objects.create(adresse="3 rue des Lilas", commune_code="33318", environment="PROD")
    corps = {"habitation": str(maison.pk), "prenom_demandeur": "Sam", "nom_demandeur": "Durand",
             "email_demandeur": monde["auteur"].email, "type_lien": "PROPRIETAIRE"}
    r = _client(monde["auteur"]).post("/api/rattachements-habitations/", corps, format="json", **PROD)
    assert r.status_code == 201, r.data
    recue = Notification.objects.get(utilisateur=monde["maire"])
    for secret in ("Durand", "Lilas", monde["auteur"].email):
        assert secret not in recue.titre + recue.message
    assert not Notification.objects.filter(utilisateur=monde["voisine"]).exists()
    # Demande identique : refusée, sans second message.
    assert _client(monde["auteur"]).post("/api/rattachements-habitations/", corps, format="json", **PROD).status_code == 400
    assert Notification.objects.filter(utilisateur=monde["maire"]).count() == 1
    demande = RattachementHabitation.objects.get()
    assert _client(monde["maire"]).post(f"/api/rattachements-habitations/{demande.pk}/refuser/", {}, format="json",
                                        **PROD).status_code == 200
    assert "refusé" in Notification.objects.get(utilisateur=monde["auteur"]).titre
