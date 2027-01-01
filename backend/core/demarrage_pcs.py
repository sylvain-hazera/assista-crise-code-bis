"""Démarrer son plan en une heure (12/12/2026) : le parcours guidé d'une mairie qui découvre
Assista-Crise.

Le contrôle complet du plan (`document_pcs._manques`) vérifie dix-sept parties : c'est juste,
mais c'est décourageant le premier jour. Ce parcours n'en retient que le minimum qui permet de
tenir une première nuit de crise — qui décide, qui répond la nuit, qui appeler, quoi faire,
où accueillir, comment prévenir, être prévenu soi-même, et l'avoir essayé une fois. Chaque étape lit l'état réel du
plan (les mêmes données que le document PCS) : rien n'est coché à la main, une étape est faite
quand le plan la contient.
"""
from rest_framework.response import Response
from rest_framework.views import APIView

from .permissions import IsInstitutionalActor, get_active_environment

#: Combien de fiches réflexes adaptées à la commune pour considérer l'étape faite.
FICHES_ADAPTEES_MIN = 3
#: Combien de contacts dans l'annuaire : préfecture, SDIS, et gendarmerie ou police (31/12/2026).
CONTACTS_MIN = 3


def _etat_des_alertes(compte: dict) -> str:
    """Ce qui est réellement réglé (alertes_naturelles.compte_des_regles)."""
    actives, reglees, total = (compte.get(c, 0) for c in ("actives", "reglees", "total"))
    if actives:
        return f"{actives} alerte(s) active(s) sur {total}."
    if reglees:
        return "Toutes les alertes automatiques sont coupées : personne n'est prévenu d'une vigilance."
    return "Aucune alerte n'est réglée : personne n'est prévenu d'une vigilance, même rouge."


def etapes(contenu: dict) -> list[dict]:
    from .astreintes import manques as manques_astreinte
    from .pcs_fiches import FONCTIONS_ATTENDUES

    fonctions = contenu.get("fonctions", [])
    tenues = {f["code"] for f in fonctions if f.get("titulaire")}
    adaptees = sum(1 for f in fonctions if f.get("fiche_propre")) + \
        sum(1 for m in contenu.get("moyens_alerte", []) if m.get("fiche_propre"))
    astreinte = manques_astreinte(contenu.get("astreintes", []),
                                  contenu["dossier"].get("astreinte_transmise_prefecture_le"))
    lieux = [p for p in contenu.get("points", []) if p.get("capacite")]
    # L'annuaire est rangé par catégorie : on compte les contacts, pas les catégories.
    annuaire = contenu.get("annuaire") or {}
    contacts = sum(len(fiches) for fiches in annuaire.values())
    alertes = contenu.get("alertes_automatiques") or {}
    essais = contenu.get("exercices", []) + contenu.get("activations_reelles", [])

    def etape(code, titre, pourquoi, minutes, route, fait, reste="", etat=""):
        return {"code": code, "titre": titre, "pourquoi": pourquoi, "minutes": minutes,
                "route": route, "fait": bool(fait), "reste": "" if fait else reste, "etat": etat if fait else ""}

    return [
        etape("DECIDER", "Qui décide", "Le maire et un coordinateur nommés au poste de commandement, chacun "
              "avec un suppléant si possible.", 10, "/admin/pcs-organisation",
              all(code in tenues for code in FONCTIONS_ATTENDUES),
              "Nommez le maire (directeur des opérations) et le coordinateur."),
        etape("ASTREINTE", "Qui répond la nuit", "Une astreinte qui couvre aujourd'hui, transmise à la "
              "préfecture : c'est elle qui reçoit l'alerte.", 10, "/admin/pcs-astreinte",
              not astreinte, astreinte[0] if astreinte else ""),
        etape("ANNUAIRE", "Qui appeler", "Préfecture, SDIS, gendarmerie ou police, et vos partenaires : "
              "les numéros qu'on cherche toujours au mauvais moment.", 10, "/admin/pcs-annuaire",
              contacts >= CONTACTS_MIN,
              f"{contacts} contact(s) sur {CONTACTS_MIN} : ajoutez au moins la préfecture, le SDIS, et la gendarmerie "
              "ou la police."),
        etape("FICHES", "Quoi faire", f"Adaptez {FICHES_ADAPTEES_MIN} fiches réflexes à la commune : la fiche "
              "type de l'État est proposée, il suffit de la relire et de la corriger.", 15, "/admin/pcs-organisation",
              adaptees >= FICHES_ADAPTEES_MIN,
              f"{adaptees} fiche(s) adaptée(s) sur {FICHES_ADAPTEES_MIN}."),
        etape("ACCUEIL", "Où accueillir", "Un lieu d'accueil avec sa capacité : salle des fêtes, gymnase, "
              "école.", 5, "/admin/centres", lieux, "Déclarez un lieu d'accueil et sa capacité."),
        etape("ALERTE", "Comment prévenir", "Un moyen d'alerter les habitants : sirène, véhicule à "
              "haut-parleur, personnes relais, porte-à-porte.", 5, "/admin/pcs-alerte",
              contenu.get("moyens_alerte"), "Recensez au moins un moyen d'alerte."),
        etape("ALERTES_AUTO", "Alertes automatiques", "Vigilance météo, crues, orages, feux : la collectivité est "
              "prévenue d'elle-même, selon les seuils qu'elle choisit.", 5, "/admin/alertes-automatiques",
              alertes.get("actives"), _etat_des_alertes(alertes), etat=_etat_des_alertes(alertes)),
        etape("EXERCICE", "L'avoir essayé une fois", "Ouvrez une crise d'essai, déroulez-la une heure, notez "
              "ce qui a coincé. Les données d'essai restent à part.", 15, "/admin/pcs-exercices",
              essais, "Aucun exercice n'est consigné."),
    ]


class DemarragePCSView(APIView):
    """GET /api/demarrage-pcs/ — les étapes et leur état, pour la collectivité de l'appelant."""
    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        from . import document_pcs
        from .alertes_naturelles import compte_des_regles
        from .views_pcs import _institution
        institution = _institution(request)
        environment = get_active_environment(request)
        contenu = document_pcs.rassembler(institution, environment)
        contenu["alertes_automatiques"] = compte_des_regles(institution, environment)
        liste = etapes(contenu)
        return Response({
            "collectivite": institution.nom,
            "etapes": liste,
            "faites": sum(1 for e in liste if e["fait"]),
            "minutes_restantes": sum(e["minutes"] for e in liste if not e["fait"]),
            # Le contrôle complet, pour la suite : combien de points le plan entier signale encore.
            "manques_plan_complet": len(contenu.get("manques", [])),
        })


class AmorcageCommuneView(APIView):
    """GET /api/demarrage-pcs/amorcage/ -- où en est la préparation des données publiques de la
    commune (core/amorcage_commune.py) ; POST la (re)lance. Pour une mairie seulement."""
    permission_classes = [IsInstitutionalActor]

    def _mairie(self, request):
        from rest_framework.exceptions import PermissionDenied

        from .amorcage_commune import est_commune
        from .views_pcs import _institution
        institution = _institution(request)
        if not est_commune(institution):
            raise PermissionDenied("La préparation automatique est réservée aux mairies.")
        return institution

    def get(self, request):
        from . import amorcage_commune
        institution = self._mairie(request)
        dernier = institution.amorcages_commune.first()
        if dernier is not None and dernier.fin is None:
            amorcage_commune.reprendre(amorcage=dernier)
        return Response({"amorcage": amorcage_commune.etat(dernier)})

    def post(self, request):
        from . import amorcage_commune
        from .audit import audit_log
        institution = self._mairie(request)
        amorcage = amorcage_commune.lancer(institution, par=request.user, declenchement="BOUTON")
        audit_log(request=request, action_code="IMPORT_LISTE", objet_type="AmorcageCommune",
                  objet_id=amorcage.id if amorcage else None,
                  commentaire=f"Préparation des données publiques de la commune {institution.commune_code} demandée.")
        return Response({"amorcage": amorcage_commune.etat(amorcage)}, status=202)
