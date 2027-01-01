"""Animaux d'élevage : le circuit complet d'un troupeau (12/12/2026).

Déclaré dans son champ (par le détenteur, la mairie ou un intervenant), ravitaillé, prévenu par
un ordre d'évacuation, évacué en un ou plusieurs voyages vers un lieu d'accueil, compté à chaque
étape, rendu. Décisions de Sylvain : registre PERMANENT (relancé chaque année), toutes les
espèces d'élevage, trois déclarants possibles.

Ce module ne crée aucun chemin parallèle quand l'existant suffit :
- une demande de ravitaillement ou d'aide est une `Request` classée « quoi + pour qui »
  (NOUR/EVAC/SOIN + ANIMAUX + catégorie), rattachée au lot, et suit le pipeline normal
  (dossier, équipe compétente — « Nourrissage d'animaux », « Évacuation d'équidés »…) ;
- l'espèce se replie sur `CategorieAnimaux` (CATEGORIE_PAR_ESPECE) pour que le routage existant
  s'applique tel quel ;
- la visibilité est celle de toute donnée localisée (`zone_scoping`) : la mairie voit ses lots,
  les services de l'État voient toute la crise.

Les effectifs ne sont jamais saisis deux fois : sur place, en route, accueillis, revenus se
DÉDUISENT des transferts (`effectifs`).
"""
import datetime
import logging
import uuid

from django.contrib.gis.geos import Point
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)

#: Besoins indicatifs par tête et par jour : eau (litres), fourrage ou aliment (kg). Ordres de
#: grandeur d'élevage, pour pré-remplir une demande ; le détenteur corrige.
BESOINS_PAR_TETE = {
    "EQUIDES": (50, 10), "BOVINS": (80, 15), "OVINS": (8, 2), "CAPRINS": (8, 2),
    "PORCINS": (15, 3), "VOLAILLES": (0.3, 0.12), "LAPINS": (0.5, 0.15), "CAMELIDES": (10, 2),
    "APICULTURE": (0, 0), "AUTRES": (10, 2), "COMPAGNIE": (1, 0.5),
}

#: Codes famille du classement (core/classement.py) utilisés par le circuit.
FAMILLE_RAVITAILLEMENT = "NOUR"
FAMILLE_EVACUATION = "EVAC"
FAMILLE_SOINS = "SOIN"
FAMILLE_AUTRE = "AUTRE"
LIBELLES_FAMILLE = {FAMILLE_RAVITAILLEMENT: "Eau et nourriture", FAMILLE_EVACUATION: "Aide à l'évacuation",
                    FAMILLE_SOINS: "Soins vétérinaires"}


# ── Localisation ──────────────────────────────────────────────────────────────────────────

def localiser(obj):
    """Pose commune/EPCI/département/région d'après `location` (une seule fois, à l'écriture),
    comme pour les demandes : la visibilité filtre sur ces colonnes."""
    from .geo_lookup import commune_code_from_point, commune_secteur_codes
    if obj.location is None:
        return
    try:
        code = commune_code_from_point(obj.location)
    except Exception:
        logger.exception("Commune introuvable pour %s", obj.__class__.__name__)
        code = None
    if not code:
        return
    secteur = commune_secteur_codes(code) or {}
    obj.commune_code = code
    obj.epci_code = secteur.get("epci_code")
    obj.departement_code = secteur.get("departement_code")
    obj.region_code = secteur.get("region_code")


# ── Besoins et effectifs ──────────────────────────────────────────────────────────────────

def besoins(lot) -> dict:
    """Eau (L/jour) et nourriture (kg/jour) pour les têtes encore à la charge de quelqu'un ici :
    la valeur du détenteur si elle existe, sinon l'ordre de grandeur de l'espèce."""
    eau_t, nourr_t = BESOINS_PAR_TETE.get(lot.espece, BESOINS_PAR_TETE["AUTRES"])
    tetes = effectifs(lot)["sur_place"]
    return {
        "tetes": tetes,
        "eau_litres_jour": lot.eau_litres_jour if lot.eau_litres_jour is not None else _au_moins_un(eau_t * tetes),
        "nourriture_kg_jour": lot.nourriture_kg_jour if lot.nourriture_kg_jour is not None else _au_moins_un(nourr_t * tetes),
        "estime": lot.eau_litres_jour is None or lot.nourriture_kg_jour is None,
    }


def effectifs(lot, transferts=None) -> dict:
    """Où sont les têtes, d'après les transferts. `transferts` : liste déjà chargée (évite une
    requête par lot dans les listes)."""
    from .models import SensTransfert, StatutTransfert

    if transferts is None:
        transferts = list(lot.transferts.exclude(statut=StatutTransfert.ANNULE))
    else:
        transferts = [t for t in transferts if t.statut != StatutTransfert.ANNULE]
    partis = en_route = arrives = revenus_route = revenus = ecart = 0
    for t in transferts:
        charge = t.tetes_chargees if t.tetes_chargees is not None else 0
        if t.sens == SensTransfert.ALLER:
            if t.statut in (StatutTransfert.CHARGE, StatutTransfert.EN_ROUTE):
                partis += charge
                en_route += charge
            elif t.statut == StatutTransfert.ARRIVE:
                partis += charge
                arrives += t.tetes_arrivees or 0
                ecart += t.ecart
        else:
            if t.statut in (StatutTransfert.CHARGE, StatutTransfert.EN_ROUTE):
                arrives -= charge
                revenus_route += charge
            elif t.statut == StatutTransfert.ARRIVE:
                arrives -= charge
                revenus += t.tetes_arrivees or 0
                ecart += t.ecart
    sur_place = max(lot.nombre_tetes - partis + revenus - lot.tetes_mortes - lot.tetes_perdues, 0)
    return {
        "total": lot.nombre_tetes,
        "sur_place": sur_place,
        "en_route": en_route + revenus_route,
        "accueillis": max(arrives, 0),
        "revenus": revenus,
        "morts": lot.tetes_mortes,
        "perdus": lot.tetes_perdues,
        "ecart": ecart,
    }


def recalculer_etat(lot, sauver=True):
    """L'état suit les transferts : rien ne se coche à la main, sauf « mis à l'abri »."""
    from .models import EtatLotAnimaux

    e = effectifs(lot)
    if lot.etat in (EtatLotAnimaux.EN_PLACE, EtatLotAnimaux.MIS_A_L_ABRI) and e["en_route"] == 0 \
            and e["accueillis"] == 0:
        return lot.etat
    if e["en_route"]:
        etat = EtatLotAnimaux.EN_COURS
    elif e["accueillis"] and e["sur_place"]:
        etat = EtatLotAnimaux.EN_COURS
    elif e["accueillis"]:
        etat = EtatLotAnimaux.EVACUE
    elif e["revenus"]:
        etat = EtatLotAnimaux.RETOURNE
    else:
        etat = lot.etat
    if etat != lot.etat:
        lot.etat = etat
        if sauver:
            lot.save(update_fields=["etat", "date_maj"])
    return etat


# ── Lieux d'accueil ───────────────────────────────────────────────────────────────────────

# Un pré se décrit par sa SURFACE, pas par un nombre de têtes : c'est ce que le propriétaire
# connaît, et la surface se PARTAGE entre espèces (2 ha, c'est environ 4 chevaux OU 20 brebis,
# pas les deux). Densités prudentes pour un refuge de quelques jours à quelques semaines, avec
# du foin apporté : à ajuster par la commune ou le vétérinaire. Les espèces absentes (porcs,
# volailles, lapins, ruches) ne vont pas dans un pré ordinaire : il leur faut un bâtiment ou
# une clôture adaptée, donc des places comptées en têtes.
DENSITE_PRE_PAR_HA = {"EQUIDES": 2, "BOVINS": 2, "OVINS": 10, "CAPRINS": 10, "CAMELIDES": 5}
TYPES_AVEC_PRE = {"PRE", "MIXTE"}
TYPES_AVEC_BATIMENT = {"BOX", "STABULATION", "MIXTE"}


def estimation_pre(surface_ha) -> dict:
    """Têtes qu'un pré de cette surface peut recevoir, espèce par espèce (une seule espèce à la fois)."""
    try:
        surface = float(surface_ha or 0)
    except (TypeError, ValueError):
        return {}
    return {e: int(surface * d) for e, d in DENSITE_PRE_PAR_HA.items() if int(surface * d) > 0}


def occupation(accueil) -> dict:
    """Têtes présentes par espèce, places libres, surface de pré encore libre, et l'alerte de
    mélange sanitaire : deux élevages d'une même espèce dans un même lieu (à signaler à la DDPP).
    Les animaux vont d'abord dans les bâtiments (places en têtes), le surplus au pré."""
    from .models import SensTransfert, StatutTransfert

    presents, detenteurs = {}, {}
    for t in accueil.transferts.exclude(statut=StatutTransfert.ANNULE).select_related("lot"):
        espece = t.lot.espece
        if t.sens == SensTransfert.ALLER and t.statut == StatutTransfert.ARRIVE:
            presents[espece] = presents.get(espece, 0) + (t.tetes_arrivees or 0)
        elif t.sens == SensTransfert.RETOUR and t.statut != StatutTransfert.PREVU:
            presents[espece] = presents.get(espece, 0) - (t.tetes_chargees or 0)
    for t in accueil.transferts.filter(sens=SensTransfert.ALLER, statut=StatutTransfert.ARRIVE).select_related("lot"):
        if presents.get(t.lot.espece, 0) > 0:
            detenteurs.setdefault(t.lot.espece, set()).add(t.lot.detenteur_id or t.lot.id)
    presents = {k: v for k, v in presents.items() if v > 0}

    batiment = {}
    if accueil.type_accueil in TYPES_AVEC_BATIMENT:
        for espece, capacite in (accueil.capacites or {}).items():
            try:
                batiment[espece] = max(int(capacite), 0)
            except (TypeError, ValueError):
                continue
    libres = {e: max(c - presents.get(e, 0), 0) for e, c in batiment.items()}

    surface = float(accueil.surface_ha or 0) if accueil.type_accueil in TYPES_AVEC_PRE else 0.0
    surface_libre = None
    if surface > 0:
        occupee = 0.0
        for espece, n in presents.items():
            au_pre = max(n - batiment.get(espece, 0), 0)
            if au_pre and espece in DENSITE_PRE_PAR_HA:
                occupee += au_pre / DENSITE_PRE_PAR_HA[espece]
        surface_libre = round(max(surface - occupee, 0.0), 2)
        for espece, n in estimation_pre(surface_libre).items():
            libres[espece] = libres.get(espece, 0) + n
        for espece in DENSITE_PRE_PAR_HA:
            libres.setdefault(espece, 0)
    melanges = sorted(e for e, d in detenteurs.items() if len(d) > 1)
    return {"presents": presents, "places_libres": libres, "melanges": melanges,
            "surface_libre_ha": surface_libre, "estimation_pre": estimation_pre(surface)}


# ── Demandes rattachées à un lot ─────────────────────────────────────────────────────────

def creer_demande(lot, famille, auteur=None, note="", crise=None, quantite_texte="", pour_les_animaux=True, titre=None):
    """Une demande classée (famille + ANIMAUX + catégorie) rattachée au lot, puis son dossier
    routé vers l'équipe compétente — exactement le chemin d'une demande de terrain
    (messages_terrain.demande_du_besoin)."""
    from .classement import choisir, competences_pour_demande
    from .models import Dossier, Request, RequestType
    from .views import populate_dossier_participants_and_notify, resolve_besoin_for_request

    crise = crise or lot.crise
    if titre is None and pour_les_animaux:
        # L'élevage déjà suivi sur cette crise : son dossier sert, pas un second (31/12/2026).
        from . import suivi_elevage
        suivi = suivi_elevage.en_cours(lot, crise)
        reprise = suivi and suivi_elevage.prendre_en_charge(
            suivi, famille, auteur, "\n".join(x for x in [quantite_texte, note] if x))
        if reprise:
            return reprise
    type_ = (RequestType.objects.filter(code=famille, parent__isnull=True, actif=True).first()
             or RequestType.objects.filter(code=FAMILLE_AUTRE, parent__isnull=True).first())
    if type_ is None:
        raise ValueError("Aucun type de demande n'est disponible.")
    titre = titre or f"{LIBELLES_FAMILLE.get(famille, 'Aide')} : {lot.get_espece_display().split(' (')[0].lower()}, {lot.nombre_tetes} têtes"
    description = "\n".join(x for x in [quantite_texte, note] if x)
    demande = Request.objects.create(
        title=titre[:150], description=description or None,
        first_name_request=lot.detenteur_nom or (auteur.first_name if auteur else "") or "Détenteur",
        last_name_request="", email_request=lot.detenteur_email or "", phone_request=lot.detenteur_telephone or "",
        request_type=type_, crisis=crise, author=lot.detenteur or auteur, location=lot.location,
        commune_code=lot.commune_code, epci_code=lot.epci_code, departement_code=lot.departement_code,
        region_code=lot.region_code,
        beneficiaire="ANIMAUX" if pour_les_animaux else None,
        categorie_animaux=lot.categorie_animaux if pour_les_animaux else None,
        nombre_animaux=lot.nombre_tetes if pour_les_animaux else None, consignes_acces=lot.consignes_acces,
        lot_animaux=lot, environment=lot.environment,
    )
    if crise is not None:
        competence, equipe = choisir(crise, competences_pour_demande(demande), demande)
        dossier = Dossier.objects.create(
            numero=f"DOS-{uuid.uuid4().hex[:8].upper()}", crise=crise, competence=competence,
            besoin=resolve_besoin_for_request(demande), equipe=equipe, demande=demande,
            titre=demande.title, description=description or "",
            statut=Dossier.Statut.EN_ATTENTE_AFFECTATION, environment=lot.environment,
        )
        populate_dossier_participants_and_notify(dossier, equipe=equipe)
    return demande


def demander_ravitaillement(lot, auteur=None, note="", crise=None):
    b = besoins(lot)
    texte = (f"Pour {b['tetes']} têtes : environ {b['eau_litres_jour']} L d'eau et "
             f"{b['nourriture_kg_jour']} kg de fourrage ou d'aliment par jour"
             + (" (estimation)" if b["estime"] else "") + ".")
    return creer_demande(lot, FAMILLE_RAVITAILLEMENT, auteur, note, crise, texte)


# ── Ordres d'évacuation ──────────────────────────────────────────────────────────────────

def lots_vises(environment, zone=None, perimetre=None, lots=None, communes=None):
    from .models import LotAnimaux

    # Un animal seul au domicile n'a personne pour répondre à un ordre : il a son propre suivi.
    qs = LotAnimaux.objects.filter(environment=environment, actif=True, au_domicile=False)
    if lots is not None:   # une liste vide ne vise personne : jamais « tout le monde »
        return list(qs.filter(id__in=lots))
    if perimetre is not None:
        return list(qs.filter(location__within=perimetre))
    if zone is not None:
        if zone.zone_precise is not None:
            return list(qs.filter(location__within=zone.zone_precise))
        return list(qs.filter(commune_code__in=[c for c in (zone.communes or []) if c]))
    if communes:
        return list(qs.filter(commune_code__in=communes))
    return []


def _prevenir(lot, ordre):
    """Prévient le détenteur par l'application s'il en a une, sinon par e-mail. Rend les canaux
    utilisés (vide : personne à prévenir, la mairie appelle — le téléphone est sur la fiche)."""
    from .audit import send_mail_logged
    from .models import NiveauOrdreAnimaux
    from .notifications_application import notifier

    titre = {
        NiveauOrdreAnimaux.PREPARER: "Animaux : préparez-vous à évacuer",
        NiveauOrdreAnimaux.EVACUER: "Animaux : évacuation demandée",
        NiveauOrdreAnimaux.RETOUR: "Animaux : retour autorisé",
    }[ordre.niveau]
    corps = (f"{lot.get_espece_display()}, {lot.nombre_tetes} têtes"
             + (f" ({lot.lieu_dit})" if lot.lieu_dit else "") + ". "
             + (ordre.message or "")
             + " Répondez depuis « Mes chevaux, troupeaux et basse-cour » : j'évacue moi-même, ou j'ai besoin d'aide.")
    canaux = []
    # Crise d'essai ou démonstration : rien ne part à un éleveur, sauf s'il est l'auteur de
    # l'essai. Il recevait un vrai courriel « évacuation demandée » (22/12/2026).
    from .alerte_population import MARQUE_EXERCICE, est_exercice
    if est_exercice(ordre.crise) or ordre.environment == "DEMO":
        if not (ordre.emis_par_id and ordre.emis_par_id == lot.detenteur_id):
            return []
        titre = f"{MARQUE_EXERCICE} {titre}"
    if lot.detenteur_id:
        try:
            if notifier(lot.detenteur, "INFORMATION", titre, corps, urgent=ordre.niveau == NiveauOrdreAnimaux.EVACUER,
                        institution=ordre.institution, environment=ordre.environment) is not None:
                canaux.append("APPLICATION")
        except Exception:
            logger.exception("Notification d'ordre animaux impossible")
    email = lot.detenteur_email or (lot.detenteur.email if lot.detenteur_id else "")
    if email:
        try:
            send_mail_logged(None, titre, corps, None, [email], fail_silently=True)
            canaux.append("EMAIL")
        except Exception:
            logger.exception("E-mail d'ordre animaux impossible")
    return canaux


def emettre_ordre(crise, niveau, *, auteur=None, institution=None, zone=None, perimetre=None,
                  lots=None, message=""):
    """Crée l'ordre, une ligne par lot visé, bascule l'état et prévient chaque détenteur."""
    from .models import LotOrdreAnimaux, OrdreEvacuationAnimaux

    communes = None if (zone or perimetre or lots is not None) else [c for c in (crise.zone_communes or []) if c]
    vises = lots_vises(crise.environment, zone=zone, perimetre=perimetre, lots=lots, communes=communes)
    # Crise d'essai : l'ordre se lit à la cellule, mais un vrai troupeau ne change pas d'état
    # et ne se rattache pas à l'essai. Seuls les lots de l'auteur de l'essai jouent l'ordre.
    with transaction.atomic():
        ordre = OrdreEvacuationAnimaux.objects.create(
            crise=crise, niveau=niveau, zone=zone, perimetre=perimetre, message=message or "",
            institution=institution, emis_par=auteur, environment=crise.environment,
        )
        for lot in vises:
            LotOrdreAnimaux.objects.create(ordre=ordre, lot=lot, environment=crise.environment)
            appliquer_ordre_au_lot(ordre, lot, auteur)
    from . import suivi_elevage
    suivi_elevage.ouvrir_pour_l_ordre(ordre)
    _confier_les_avis(ordre)
    return ordre


def appliquer_ordre_au_lot(ordre, lot, auteur=None):
    """L'état réel du troupeau suit l'ordre, sauf pendant un essai."""
    from .models import EtatLotAnimaux, NiveauOrdreAnimaux
    if ordre.crise.essai and not (auteur is not None and lot.detenteur_id == auteur.id):
        return
    champs = ["crise", "date_maj"]
    lot.crise = ordre.crise
    if ordre.niveau == NiveauOrdreAnimaux.EVACUER and (
            lot.etat == EtatLotAnimaux.EN_PLACE
            or (lot.etat == EtatLotAnimaux.MIS_A_L_ABRI and lot.autonomie != "NON_EVACUABLE")):
        lot.etat = (EtatLotAnimaux.MIS_A_L_ABRI if lot.autonomie == "NON_EVACUABLE"
                    else EtatLotAnimaux.A_EVACUER)
        champs.append("etat")
    lot.save(update_fields=champs)


def prevenir_une_ligne(ligne):
    ligne.canaux = _prevenir(ligne.lot, ligne.ordre)
    ligne.prevenu_le = timezone.now() if ligne.canaux else None
    ligne.save(update_fields=["canaux", "prevenu_le"])


def _au_moins_un(quantite) -> int:
    """Un chat ne mange pas « 0 kg » : toute quantité non nulle compte au moins pour un."""
    return max(1, round(quantite)) if 0 < quantite < 1 else round(quantite)


def _animal_seul_sans_crise(lot, sauf=None) -> bool:
    """Une personne hospitalisée, un feu d'appartement : pas de crise ouverte, mais un animal seul.
    La demande s'ouvre quand même et la mairie est prévenue."""
    from .contacts_mairie import contacts_de_la_mairie
    from .notifications_application import prevenir

    creer_demande(lot, FAMILLE_EVACUATION, lot.cree_par, lot.precisions or "")
    for utilisateur, mairie in contacts_de_la_mairie(lot.commune_code, lot.environment, sauf=sauf):
        prevenir(utilisateur, "Animal resté seul au domicile",
                 f"{lot.nombre_tetes} animal(aux) à prendre en charge. L'adresse et le contact sont dans Animaux.",
                 urgent=True, lien="/admin/animaux-elevage", institution=mairie, environment=lot.environment)
    return True


def avertir_lot_hors_ordre(lot, sauf=None) -> bool:
    """Des animaux enregistrés pendant la crise (31/12/2026) : leur suivi s'ouvre et la mairie est
    invitée à décider, nourrir ou évacuer. S'ils arrivent après un ordre, leur détenteur n'a rien
    reçu : l'avis est urgent. Ne lève jamais : la déclaration prime. Rend vrai si un suivi s'ouvre."""
    from . import suivi_elevage
    from .circuit_eau import MARQUE_ESSAI
    from .contacts_mairie import contacts_de_la_mairie
    from .models import Crisis, NiveauOrdreAnimaux, OrdreEvacuationAnimaux
    from .notifications_application import prevenir

    if not lot.commune_code or not lot.actif:
        return False
    try:
        choisie, ordre_manque, vues = None, None, set()
        for ordre in (OrdreEvacuationAnimaux.objects.select_related("crise", "zone")
                      .filter(environment=lot.environment, crise__end_date__isnull=True,
                              crise__zone_communes__contains=[lot.commune_code]).order_by("-date_emission")):
            if ordre.crise_id in vues:
                continue
            if (ordre.zone or ordre.perimetre) and lot not in lots_vises(
                    lot.environment, zone=ordre.zone, perimetre=ordre.perimetre):
                continue
            vues.add(ordre.crise_id)   # seul le dernier ordre de chaque crise vaut
            if ordre.niveau == NiveauOrdreAnimaux.RETOUR or ordre.lignes.filter(lot=lot).exists():
                continue
            choisie, ordre_manque = ordre.crise, ordre
            break
        if choisie is None:
            choisie = (Crisis.objects.filter(environment=lot.environment, end_date__isnull=True, essai=False,
                                             zone_communes__contains=[lot.commune_code])
                       .exclude(pk__in=vues).order_by("-start_date").first())
        if choisie is None:
            return lot.au_domicile and _animal_seul_sans_crise(lot, sauf)
        suivi = None
        try:
            suivi, nouveau = suivi_elevage.ouvrir(lot, choisie, auteur=lot.cree_par, motif="Enregistré pendant la crise")
            if not nouveau:
                return False
        except Exception:  # noqa: BLE001 - la mairie est avertie même sans dossier
            logger.exception("Lot %s : suivi de crise non ouvert", lot.pk)
        if lot.au_domicile:
            titre, suite, ordre_manque = "Animal resté seul au domicile", ".", None
        elif ordre_manque is not None:
            titre = "Animaux à ajouter à l'ordre d'évacuation"
            suite = (f" : enregistrés après l'ordre « {ordre_manque.get_niveau_display()} », leur détenteur n'a pas été "
                     "prévenu.")
        else:
            titre, suite = "Animaux déclarés pendant la crise", "."
        marque = f"{MARQUE_ESSAI} " if choisie.essai else ""
        for utilisateur, mairie in contacts_de_la_mairie(lot.commune_code, lot.environment, sauf=sauf):
            prevenir(utilisateur, marque + titre,
                     f"{lot.get_espece_display()}, {lot.nombre_tetes} têtes"
                     + (f" ({lot.lieu_dit})" if lot.lieu_dit else "") + suite
                     + (" Décidez s'il faut aller le chercher ou passer le nourrir (" if lot.au_domicile
                        else " Décidez s'il faut les nourrir sur place ou les évacuer (")
                     + (f"dossier {suivi.dossier.numero}, " if suivi else "") + f"crise « {choisie.name} »).",
                     urgent=ordre_manque is not None or lot.au_domicile, lien=suivi_elevage.LIEN.format(crise=choisie.pk),
                     institution=mairie, crise=choisie, environment=lot.environment)
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Lot %s : mairie non avertie", lot.pk)
    return False


def _confier_les_avis(ordre):
    """Les détenteurs sont prévenus par une tâche de fond : trois cents courriels ne tiennent
    pas dans une requête. File injoignable : l'envoi se fait ici, un ordre n'attend pas."""
    try:
        from .tasks import prevenir_les_eleveurs_task
        # Sans nouvelle tentative : une file injoignable se voit tout de suite.
        prevenir_les_eleveurs_task.apply_async(args=[str(ordre.pk)], retry=False)
    except Exception:  # noqa: BLE001
        logger.exception("Ordre animaux %s : file de tâches injoignable, envoi direct.", ordre.pk)
        prevenir_les_detenteurs(ordre.pk)


def prevenir_les_detenteurs(ordre_id) -> int:
    """Prévient les détenteurs que l'ordre n'a pas encore atteints. Rejouable : une ligne déjà
    servie (`prevenu_le`) ne l'est pas deux fois, la reprise après une coupure ne traite que le
    reste. Rend le nombre de détenteurs prévenus à ce passage."""
    from .models import LotOrdreAnimaux, OrdreEvacuationAnimaux

    ordre = OrdreEvacuationAnimaux.objects.select_related("crise", "institution").filter(pk=ordre_id).first()
    if ordre is None:
        return 0
    prevenus = 0
    for ligne_id in list(ordre.lignes.filter(prevenu_le__isnull=True).values_list("pk", flat=True)):
        # La ligne est relue sous verrou : deux tâches sur le même ordre (reprise pendant que la
        # première vit encore) ne préviennent pas deux fois le même éleveur.
        with transaction.atomic():
            ligne = (LotOrdreAnimaux.objects.select_for_update(of=("self",), skip_locked=True)
                     .select_related("lot", "lot__detenteur").filter(pk=ligne_id, prevenu_le__isnull=True).first())
            if ligne is None:
                continue
            ligne.canaux = _prevenir(ligne.lot, ordre)
            ligne.prevenu_le = timezone.now() if ligne.canaux else None
            ligne.save(update_fields=["canaux", "prevenu_le"])
            prevenus += 1 if ligne.canaux else 0
    return prevenus


#: Un ordre plus ancien n'est plus repris : prévenir un éleveur avec un jour de retard le tromperait.
REPRISE_DES_ORDRES = datetime.timedelta(hours=6)


def reprendre_les_ordres_muets() -> int:
    """Au redémarrage du worker : les ordres récents dont des détenteurs n'ont pas été prévenus
    (envoi coupé par un redéploiement) sont repris. Rend le nombre d'ordres relancés."""
    from .models import OrdreEvacuationAnimaux

    ordres = (OrdreEvacuationAnimaux.objects.filter(
        date_emission__gte=timezone.now() - REPRISE_DES_ORDRES, crise__end_date__isnull=True,
        lignes__prevenu_le__isnull=True).distinct())
    relances = 0
    for ordre in ordres:
        _confier_les_avis(ordre)
        relances += 1
    return relances


def repondre(ligne, reponse, *, auteur=None, destination="", commentaire=""):
    """La réponse du détenteur (ou de la mairie qui l'a eu au téléphone). « Besoin d'aide »
    ouvre une demande d'évacuation rattachée au lot, routée vers l'équipe compétente."""
    from .models import EtatLotAnimaux, ReponseOrdreAnimaux

    ligne.reponse = reponse
    ligne.reponse_le = timezone.now()
    ligne.destination = destination or ""
    ligne.commentaire = commentaire or ""
    lot = ligne.lot
    if reponse == ReponseOrdreAnimaux.BESOIN_AIDE and ligne.demande_id is None:
        ligne.demande = creer_demande(lot, FAMILLE_EVACUATION, auteur, commentaire, ligne.ordre.crise)
    elif reponse == ReponseOrdreAnimaux.NON_EVACUABLE:
        lot.etat = EtatLotAnimaux.MIS_A_L_ABRI
        lot.save(update_fields=["etat", "date_maj"])
    elif reponse == ReponseOrdreAnimaux.AUTONOME and destination:
        lot.destination_prevue = destination
        lot.save(update_fields=["destination_prevue", "date_maj"])
    ligne.save()
    from . import suivi_elevage
    suivi_elevage.tracer(lot, ligne.ordre.crise, f"Réponse de l'éleveur : {ligne.get_reponse_display().lower()}",
                         auteur=auteur, commentaire=" ".join(x for x in (destination, commentaire) if x), avertir=False)
    return ligne


# ── Transferts ───────────────────────────────────────────────────────────────────────────

class TransfertRefuse(Exception):
    pass


def avancer_transfert(transfert, statut, *, tetes=None, personne="", auteur=None):
    """PRÉVU → CHARGÉ (têtes chargées, « remis par ») → EN ROUTE → ARRIVÉ (têtes arrivées,
    « reçu par »). À l'arrivée d'un aller, l'entrée s'écrit au registre du point d'accueil
    quand il y en a un ; l'écart chargé/arrivé se voit sur la fiche."""
    from .models import StatutTransfert, TransfertAnimaux

    if tetes is not None and tetes < 0:
        raise TransfertRefuse("Le nombre de têtes ne peut pas être négatif.")
    with transaction.atomic():
        # L'état est relu sous verrou : deux « arrivé » envoyés ensemble passaient tous les deux.
        verrou = TransfertAnimaux.objects.select_for_update().filter(pk=transfert.pk).first()
        if verrou is not None:
            for champ in ("statut", "tetes_chargees", "tetes_arrivees", "charge_le", "arrive_le",
                          "remis_par", "recu_par"):
                setattr(transfert, champ, getattr(verrou, champ))
        _avancer_transfert(transfert, statut, tetes=tetes, personne=personne)
    from . import suivi_elevage
    tetes_dites = transfert.tetes_arrivees if statut == StatutTransfert.ARRIVE else transfert.tetes_chargees
    suivi_elevage.tracer(transfert.lot, transfert.crise, f"{transfert.get_sens_display()} : "
                         f"{tetes_dites if tetes_dites is not None else transfert.tetes_prevues} tête(s), "
                         f"{transfert.get_statut_display().lower()}", auteur=auteur)
    return transfert


def _avancer_transfert(transfert, statut, *, tetes=None, personne=""):
    from .models import StatutTransfert

    ordre = [StatutTransfert.PREVU, StatutTransfert.CHARGE, StatutTransfert.EN_ROUTE, StatutTransfert.ARRIVE]
    if statut == StatutTransfert.ANNULE:
        if transfert.statut not in (StatutTransfert.PREVU,):
            raise TransfertRefuse("Un transfert déjà chargé ne s'annule pas : déclarez son arrivée.")
        transfert.statut = statut
        transfert.save(update_fields=["statut"])
        return transfert
    if transfert.statut not in ordre or statut not in ordre \
            or ordre.index(statut) <= ordre.index(transfert.statut):
        raise TransfertRefuse("Étape impossible depuis l'état actuel du transfert.")
    maintenant = timezone.now()
    if statut == StatutTransfert.CHARGE or (statut == StatutTransfert.EN_ROUTE and transfert.tetes_chargees is None):
        transfert.tetes_chargees = tetes if tetes is not None else transfert.tetes_prevues
        transfert.charge_le = maintenant
        transfert.remis_par = personne or transfert.remis_par
    if statut == StatutTransfert.ARRIVE:
        if transfert.tetes_chargees is None:
            transfert.tetes_chargees = transfert.tetes_prevues
            transfert.charge_le = transfert.charge_le or maintenant
        transfert.tetes_arrivees = tetes if tetes is not None else transfert.tetes_chargees
        transfert.arrive_le = maintenant
        transfert.recu_par = personne or transfert.recu_par
    if transfert.tetes_chargees is not None and transfert.tetes_chargees > transfert.lot.nombre_tetes:
        raise TransfertRefuse("Plus de têtes chargées que le lot n'en compte.")
    if (transfert.tetes_arrivees is not None and transfert.tetes_chargees is not None
            and transfert.tetes_arrivees > transfert.tetes_chargees):
        raise TransfertRefuse("Plus de têtes arrivées que de têtes chargées.")
    transfert.statut = statut
    transfert.save()
    recalculer_etat(transfert.lot)
    return transfert


# ── Signalements (divagants, morts, blessés) ─────────────────────────────────────────────

def rapprocher(signalement, rayon_m=5000):
    """Les lots de la même espèce, à moins de 5 km, qui ont des têtes perdues ou sont en cours
    d'évacuation : candidats pour rendre des animaux échappés à leur détenteur."""
    from django.contrib.gis.measure import D

    from .models import LotAnimaux
    return list(
        LotAnimaux.objects.filter(
            environment=signalement.environment, actif=True, espece=signalement.espece,
            location__distance_lte=(signalement.location, D(m=rayon_m)),
        ).order_by("-tetes_perdues")[:10]
    )


# ── Synthèse (point de situation, indemnisation) ─────────────────────────────────────────

def synthese(crise, lots_qs=None) -> dict:
    """Chiffres par espèce sur une crise : à évacuer, en route, accueillis, revenus, perdus,
    morts ; et le relevé des transports pour l'indemnisation."""
    from .models import LotAnimaux, TransfertAnimaux

    lots = list((lots_qs if lots_qs is not None else LotAnimaux.objects.filter(crise=crise, environment=crise.environment))
                .prefetch_related("transferts"))
    par_espece = {}
    for lot in lots:
        e = effectifs(lot, list(lot.transferts.all()))
        ligne = par_espece.setdefault(lot.espece, {"espece": lot.espece, "libelle": lot.get_espece_display(),
                                                   "lots": 0, "tetes": 0, "sur_place": 0, "en_route": 0,
                                                   "accueillis": 0, "revenus": 0, "morts": 0, "perdus": 0,
                                                   "a_evacuer": 0})
        ligne["lots"] += 1
        for cle in ("sur_place", "en_route", "accueillis", "revenus", "morts", "perdus"):
            ligne[cle] += e[cle]
        ligne["tetes"] += lot.nombre_tetes
        if lot.etat == "A_EVACUER":
            ligne["a_evacuer"] += e["sur_place"]
    transferts = TransfertAnimaux.objects.filter(crise=crise, environment=crise.environment).exclude(statut="ANNULE")
    return {
        "par_espece": sorted(par_espece.values(), key=lambda l: l["libelle"]),
        "transferts": transferts.count(),
        "transferts_en_cours": transferts.filter(statut__in=["CHARGE", "EN_ROUTE"]).count(),
        "tetes_transportees": sum(t.tetes_chargees or 0 for t in transferts),
    }


def point_depuis(lat, lon):
    return Point(float(lon), float(lat), srid=4326)


# ── RGPD ─────────────────────────────────────────────────────────────────────────────────

#: Un lot retiré du registre est conservé un an (une crise peut le faire revenir), puis effacé.
CONSERVATION_LOT_INACTIF_JOURS = 365


def purger_crise(crise) -> dict:
    """Avec les données d'habitants d'une crise close (cleanup_crises) : les voyages, ordres et
    signalements partent ; les lots RESTENT au registre (il est permanent) mais sont détachés de
    la crise et remis « en place ». Rend les chiffres, seuls conservés."""
    from .models import LotAnimaux, OrdreEvacuationAnimaux, SignalementAnimaux, TransfertAnimaux

    chiffres = {
        "transferts": TransfertAnimaux.objects.filter(crise=crise).count(),
        "tetes_transportees": sum(t or 0 for t in TransfertAnimaux.objects.filter(crise=crise)
                                  .exclude(statut="ANNULE").values_list("tetes_chargees", flat=True)),
        "ordres": OrdreEvacuationAnimaux.objects.filter(crise=crise).count(),
        "signalements": SignalementAnimaux.objects.filter(crise=crise).count(),
    }
    TransfertAnimaux.objects.filter(crise=crise).delete()
    from .models import LivraisonAnimaux
    chiffres["livraisons"] = LivraisonAnimaux.objects.filter(crise=crise).count()
    LivraisonAnimaux.objects.filter(crise=crise).delete()
    OrdreEvacuationAnimaux.objects.filter(crise=crise).delete()
    chiffres["suivis"] = crise.suivis_animaux.count()
    crise.suivis_animaux.all().delete()
    for s in SignalementAnimaux.objects.filter(crise=crise):
        if s.photo:
            s.photo.delete(save=False)
        s.delete()
    LotAnimaux.objects.filter(crise=crise).update(crise=None, etat="EN_PLACE", tetes_perdues=0,
                                                  mise_a_l_abri="")
    return chiffres


def purger_lots_inactifs(maintenant=None) -> int:
    from datetime import timedelta

    from .models import LotAnimaux
    limite = (maintenant or timezone.now()) - timedelta(days=CONSERVATION_LOT_INACTIF_JOURS)
    n, _ = LotAnimaux.objects.filter(actif=False, desactive_le__lt=limite).delete()
    return n


def lots_a_relancer(environment, aujourd_hui=None):
    """Relance annuelle : les lots actifs non confirmés depuis un an, dont le détenteur a un
    compte ou une adresse."""
    from .models import LotAnimaux
    aujourd_hui = aujourd_hui or timezone.localdate()
    il_y_a_un_an = aujourd_hui.replace(year=aujourd_hui.year - 1)
    return LotAnimaux.objects.filter(environment=environment, actif=True, au_domicile=False).filter(
        Q(date_verification__isnull=True) | Q(date_verification__lt=il_y_a_un_an))


# ── Préparation : les élevages des installations classées ────────────────────────────────

#: Espèce ICPE (libellé d'opendata/icpe.ESPECES) → espèce du registre. Chiens, poissons et
#: animaux non domestiques ne sont pas de l'élevage à évacuer : on les laisse.
ESPECE_ICPE = {
    "volailles": "VOLAILLES", "porcs": "PORCINS", "bovins": "BOVINS", "veaux": "BOVINS",
    "lapins": "LAPINS", "équidés": "EQUIDES", "ovins": "OVINS", "caprins": "CAPRINS",
}


def importer_elevages_icpe(environment, communes, institution=None, auteur=None) -> int:
    """Chaque élevage des installations classées (SiteSensible ELEVAGE) des communes données
    devient un lot « à confirmer » par espèce, avec l'effectif AUTORISÉ — un ordre de grandeur,
    que l'exploitant corrige. Idempotent : un site déjà relié à un lot n'est pas réimporté."""
    from .models import CategorieSiteSensible, DeclarantLot, LotAnimaux, SiteSensible

    deja = set(LotAnimaux.objects.filter(site_sensible__isnull=False, environment=environment)
               .values_list("site_sensible_id", flat=True))
    sites = SiteSensible.objects.filter(environment=environment, categorie=CategorieSiteSensible.ELEVAGE,
                                        commune_code__in=communes, location__isnull=False).exclude(id__in=deja)
    crees = 0
    for site in sites:
        attributs = site.attributs or {}
        par_espece = {}
        for ligne in attributs.get("cheptel") or []:
            espece = ESPECE_ICPE.get(ligne.get("espece") or "")
            quantite = ligne.get("quantite")
            if espece and isinstance(quantite, (int, float)) and quantite > 0:
                par_espece[espece] = par_espece.get(espece, 0) + int(quantite)
        for libelle in attributs.get("especes") or []:
            espece = ESPECE_ICPE.get(libelle)
            if espece and espece not in par_espece:
                par_espece[espece] = 0
        for espece, tetes in par_espece.items():
            lot = LotAnimaux(
                espece=espece, nombre_tetes=tetes or 1, nom=site.nom, location=site.location,
                commune_code=site.commune_code, detenteur_nom=site.nom, detenteur_telephone=site.telephone or "",
                lieu_dit=site.adresse or "", autonomie="NON_EVACUABLE" if espece in ("VOLAILLES", "PORCINS", "LAPINS") else "INCONNUE",
                precisions="Importé des installations classées : effectif autorisé, à confirmer avec l'exploitant.",
                declare_par=DeclarantLot.IMPORT, institution=institution, site_sensible=site, cree_par=auteur,
                environment=environment, date_verification=None,
            )
            localiser(lot)
            lot.commune_code = lot.commune_code or site.commune_code
            lot.save()
            crees += 1
    return crees


def relancer(environment, aujourd_hui=None, simuler=False) -> int:
    """Relance annuelle : une fois par an et par lot au plus."""
    from .audit import send_mail_logged
    from .notifications_application import notifier

    aujourd_hui = aujourd_hui or timezone.localdate()
    il_y_a_un_an = aujourd_hui.replace(year=aujourd_hui.year - 1)
    lots = lots_a_relancer(environment, aujourd_hui).filter(Q(relance_le__isnull=True) | Q(relance_le__lt=il_y_a_un_an))
    n = 0
    for lot in lots.select_related("detenteur"):
        email = lot.detenteur_email or (lot.detenteur.email if lot.detenteur_id else "")
        if not lot.detenteur_id and not email:
            continue
        n += 1
        if simuler:
            continue
        titre = "Vos animaux : confirmez le registre"
        corps = (f"{lot.get_espece_display()}, {lot.nombre_tetes} têtes" + (f" ({lot.lieu_dit})" if lot.lieu_dit else "")
                 + ". Une fois par an, confirmez l'effectif, le lieu et vos moyens d'évacuation depuis "
                   "« Mes chevaux, troupeaux et basse-cour » : en cas de crise, la commune sait qui aider et comment.")
        try:
            if lot.detenteur_id:
                notifier(lot.detenteur, "INFORMATION", titre, corps, environment=environment)
            if email:
                send_mail_logged(None, titre, corps, None, [email], fail_silently=True)
        except Exception:
            logger.exception("Relance annuelle impossible pour un lot d'animaux")
        lot.relance_le = aujourd_hui
        lot.save(update_fields=["relance_le"])
    return n


def point_accueil_enregistre(sender, instance, created=False, raw=False, **kwargs):
    """Un point opérationnel de type ACCUEIL_ANIMAUX a son lieu d'accueil (capacités à
    préciser dans « Animaux d'élevage ») : un seul objet à tenir, pas deux listes parallèles."""
    from .models import AccueilAnimaux

    if raw or instance.location is None or not instance.type_id:
        return
    try:
        if instance.type.code != "ACCUEIL_ANIMAUX":
            return
    except Exception:
        return
    accueil = AccueilAnimaux.objects.filter(point=instance).first()
    if accueil is None:
        accueil = AccueilAnimaux(point=instance, valide_le=timezone.now(), environment=instance.environment,
                                 cree_par=instance.responsable if instance.responsable_id else None)
    accueil.nom = instance.nom
    accueil.location = instance.location
    accueil.adresse = instance.adresse or ""
    accueil.crise = instance.crise
    accueil.actif = instance.actif
    localiser(accueil)
    accueil.save()



# ── Maintien sur place : électricité, gazole, eau, norias (12/12/2026) ───────────────────
#
# Retour de terrain (Châteauneuf-du-Faou, tempête) : un élevage porcin qu'on ne déplace pas
# tient par un groupe électrogène — donc du gazole — et de l'eau potable, apportés par des
# norias de camions-citernes. La cellule doit voir, élevage par élevage, combien d'heures il
# reste avant la panne sèche ou la cuve vide, et quelle rotation est en route.

#: Sous ce nombre d'heures d'autonomie, l'élevage passe « à ravitailler » ; sous la moitié,
#: « critique ». Une rotation de citerne (remplir, rouler, vider) prend facilement 4 à 6 h.
SEUIL_AUTONOMIE_H = 12


def _stock(stock, releve_le, conso_h, livre, capacite, maintenant):
    if stock is None or releve_le is None or not conso_h:
        return None
    ecoule_h = max((maintenant - releve_le).total_seconds() / 3600, 0)
    reste = stock + livre - conso_h * ecoule_h
    if capacite:
        reste = min(reste, capacite)
    reste = max(reste, 0.0)
    heures = reste / conso_h
    return {
        "stock_l": round(reste), "conso_l_h": round(conso_h, 1), "heures": round(heures, 1),
        "epuise_vers": None,
        "a_completer_l": round(capacite - reste) if capacite else None,
        "niveau": "CRITIQUE" if heures < SEUIL_AUTONOMIE_H / 2 else ("BAS" if heures < SEUIL_AUTONOMIE_H else "OK"),
    }


def autonomie(lot, maintenant=None, livraisons=None) -> dict:
    """Heures restantes en gazole (si l'élevage tourne sur groupe) et en eau, d'après le dernier
    relevé, la consommation et les livraisons arrivées depuis."""
    from datetime import timedelta

    from .models import EtatElectricite, StatutLivraison

    maintenant = maintenant or timezone.now()
    if livraisons is None:
        livraisons = list(lot.livraisons.filter(statut=StatutLivraison.LIVREE))
    else:
        livraisons = [l for l in livraisons if l.statut == StatutLivraison.LIVREE]

    def livre(nature, depuis):
        return sum((l.quantite_livree if l.quantite_livree is not None else (l.quantite or 0))
                   for l in livraisons if l.nature == nature and depuis and l.livree_le and l.livree_le > depuis)

    carburant = None
    if lot.electricite == EtatElectricite.GROUPE:
        carburant = _stock(lot.carburant_stock_l, lot.carburant_releve_le, lot.groupe_conso_l_h,
                           livre("GAZOLE", lot.carburant_releve_le), lot.carburant_capacite_l, maintenant)
    eau_h = besoins(lot)["eau_litres_jour"] / 24 if besoins(lot)["eau_litres_jour"] else None
    eau = _stock(lot.eau_stock_l, lot.eau_releve_le, eau_h, livre("EAU", lot.eau_releve_le),
                 lot.eau_capacite_l, maintenant)
    for bloc in (carburant, eau):
        if bloc is not None:
            bloc["epuise_vers"] = maintenant + timedelta(hours=bloc["heures"])
    niveaux = [b["niveau"] for b in (carburant, eau) if b]
    if lot.electricite == EtatElectricite.COUPEE:
        niveaux.append("CRITIQUE")
    niveau = "CRITIQUE" if "CRITIQUE" in niveaux else ("BAS" if "BAS" in niveaux else ("OK" if niveaux else "INCONNU"))
    heures = [b["heures"] for b in (carburant, eau) if b]
    return {"electricite": lot.electricite, "carburant": carburant, "eau": eau, "niveau": niveau,
            "heures_min": min(heures) if heures else None, "eau_potable_requise": lot.eau_potable_requise}


def est_maintenu_sur_place(lot) -> bool:
    from .models import EtatElectricite, EtatLotAnimaux
    return lot.etat == EtatLotAnimaux.MIS_A_L_ABRI or lot.electricite in (EtatElectricite.GROUPE, EtatElectricite.COUPEE)


def releve(lot, *, carburant_l=None, eau_l=None, maintenant=None):
    """Un relevé des cuves : il remet le calcul à zéro (le relevé fait foi sur l'estimation)."""
    maintenant = maintenant or timezone.now()
    champs = ["date_maj"]
    if carburant_l is not None:
        lot.carburant_stock_l, lot.carburant_releve_le = float(carburant_l), maintenant
        champs += ["carburant_stock_l", "carburant_releve_le"]
    if eau_l is not None:
        lot.eau_stock_l, lot.eau_releve_le = float(eau_l), maintenant
        champs += ["eau_stock_l", "eau_releve_le"]
    lot.save(update_fields=champs)


class LivraisonRefusee(Exception):
    pass


def avancer_livraison(livraison, statut, *, quantite=None, personne="", auteur=None):
    from .models import EtatElectricite, NatureLivraison, StatutLivraison

    ordre = [StatutLivraison.PREVUE, StatutLivraison.EN_ROUTE, StatutLivraison.LIVREE]
    if quantite is not None and not (0 <= quantite < 1e9):   # écarte aussi « nan »
        raise LivraisonRefusee("La quantité livrée ne peut pas être négative.")
    if statut == StatutLivraison.ANNULEE:
        if livraison.statut == StatutLivraison.LIVREE:
            raise LivraisonRefusee("Une livraison faite ne s'annule pas.")
    elif livraison.statut not in ordre or statut not in ordre or ordre.index(statut) <= ordre.index(livraison.statut):
        raise LivraisonRefusee("Étape impossible depuis l'état actuel de la livraison.")
    maintenant = timezone.now()
    if statut == StatutLivraison.EN_ROUTE:
        livraison.parti_le = maintenant
    if statut == StatutLivraison.LIVREE:
        livraison.parti_le = livraison.parti_le or maintenant
        livraison.livree_le = maintenant
        livraison.quantite_livree = quantite if quantite is not None else livraison.quantite
        livraison.recu_par = personne or livraison.recu_par
        if livraison.nature == NatureLivraison.GROUPE:
            lot = livraison.lot
            lot.electricite = EtatElectricite.GROUPE
            lot.save(update_fields=["electricite", "date_maj"])
    livraison.statut = statut
    livraison.save()
    from . import suivi_elevage
    evenement = f"{livraison.get_nature_display()} : livraison {livraison.get_statut_display().lower()}"
    if statut == StatutLivraison.LIVREE and livraison.nature in (NatureLivraison.EAU, NatureLivraison.FOURRAGE,
                                                                 NatureLivraison.ALIMENT):
        suivi_elevage.ravitaille(livraison.lot, livraison.crise, evenement, auteur)
    else:
        suivi_elevage.tracer(livraison.lot, livraison.crise, evenement, auteur=auteur)
    return livraison


def demander_groupe(lot, auteur=None, note="", crise=None):
    """Un groupe électrogène pour l'élevage : une demande « Matériel », pas « pour des
    animaux » — c'est du matériel qu'on cherche, et l'équipe matériel qui l'instruit."""
    puissance = f" de {lot.groupe_puissance_kva} kVA" if lot.groupe_puissance_kva else ""
    titre = f"Groupe électrogène{puissance} pour un élevage ({lot.get_espece_display().split(' (')[0].lower()}, {lot.nombre_tetes} têtes)"
    texte = ("Élevage maintenu sur place : ventilation, abreuvement" + (", traite" if lot.espece == "BOVINS" else "")
             + ". Prévoir le gazole" + (f" (environ {lot.groupe_conso_l_h:g} L/h)" if lot.groupe_conso_l_h else "") + ".")
    return creer_demande(lot, "MAT", auteur, note, crise, texte, pour_les_animaux=False, titre=titre[:150])


def maintenus(lots, maintenant=None) -> list:
    """Les élevages tenus sur place, du plus pressé au moins pressé, avec leur autonomie et la
    prochaine livraison en cours."""
    from .models import StatutLivraison

    maintenant = maintenant or timezone.now()
    lignes = []
    for lot in lots:
        if not est_maintenu_sur_place(lot):
            continue
        livraisons = list(lot.livraisons.all())
        a = autonomie(lot, maintenant, livraisons)
        en_cours = [l for l in livraisons if l.statut in (StatutLivraison.PREVUE, StatutLivraison.EN_ROUTE)]
        lignes.append({
            "lot": str(lot.id), "espece_libelle": lot.get_espece_display(), "nombre_tetes": lot.nombre_tetes,
            "nom": lot.nom, "lieu_dit": lot.lieu_dit, "detenteur_nom": lot.detenteur_nom,
            "detenteur_telephone": lot.detenteur_telephone, "latitude": lot.location.y, "longitude": lot.location.x,
            **a,
            "livraisons_en_cours": [{"id": str(l.id), "nature": l.nature, "quantite": l.quantite, "statut": l.statut,
                                     "prevue_pour": l.prevue_pour} for l in en_cours],
        })
    rang = {"CRITIQUE": 0, "BAS": 1, "INCONNU": 2, "OK": 3}
    return sorted(lignes, key=lambda l: (rang[l["niveau"]], l["heures_min"] if l["heures_min"] is not None else 1e9))



def crise_de_la_commune(commune_code, environment):
    """La crise en cours qui couvre cette commune, s'il n'y en a qu'une."""
    from .models import Crisis
    if not commune_code:
        return None
    crises = list(Crisis.objects.filter(environment=environment, end_date__isnull=True,
                                        zone_communes__contains=[commune_code])[:2])
    return crises[0] if len(crises) == 1 else None


# ── Fraîcheur des lieux d'accueil (12/12/2026) ───────────────────────────────────────────
#
# Décision de Sylvain : « Pour les personnes qui proposent d'accueillir des animaux dans leur
# champ ou leur box et qui se recensent avant la crise, ou qui acceptent de rester pour les
# crises suivantes, il faut leur demander de mettre à jour leur quantité libre tous les 15
# jours, ou si elles sont a minima toujours disponibles, pendant la saison des feux de forêts. »
# Hors saison, une fois par an, comme les éleveurs.

PERIODE_SAISON_FEUX_J = 15
PERIODE_HORS_SAISON_J = 365
#: Sans nouvelle depuis deux périodes, l'accueil est affiché « à reconfirmer » à la cellule.
PERIODES_AVANT_DOUTE = 2


def saison_des_feux(jour=None) -> bool:
    """Du 1er juin au 30 septembre par défaut ; réglable (ELEVAGE_SAISON_FEUX = ((m, j), (m, j)))."""
    from django.conf import settings
    jour = jour or timezone.localdate()
    (m1, j1), (m2, j2) = getattr(settings, "ELEVAGE_SAISON_FEUX", ((6, 1), (9, 30)))
    return (m1, j1) <= (jour.month, jour.day) <= (m2, j2)


def periode_accueil_j(jour=None) -> int:
    return PERIODE_SAISON_FEUX_J if saison_des_feux(jour) else PERIODE_HORS_SAISON_J


def accueil_suivi(accueil) -> bool:
    """Concerné par la relance : recensé hors crise, ou resté inscrit pour les suivantes."""
    return accueil.actif and (accueil.crise_id is None or accueil.reste_inscrit)


def fraicheur(accueil, maintenant=None) -> dict:
    maintenant = maintenant or timezone.now()
    reference = accueil.confirme_le or accueil.date_creation
    jours = (maintenant - reference).days if reference else None
    periode = periode_accueil_j(timezone.localtime(maintenant).date())
    return {
        "suivi": accueil_suivi(accueil), "confirme_le": accueil.confirme_le, "jours": jours,
        "periode_j": periode, "saison_des_feux": periode == PERIODE_SAISON_FEUX_J,
        "a_confirmer": bool(accueil_suivi(accueil) and jours is not None and jours > periode * PERIODES_AVANT_DOUTE),
        "a_mettre_a_jour": bool(accueil_suivi(accueil) and jours is not None and jours >= periode),
    }


def confirmer_accueil(accueil, *, disponible=True, capacites=None, surface_ha=None, maintenant=None):
    champs = ["disponible", "confirme_le"]
    accueil.disponible = bool(disponible)
    accueil.confirme_le = maintenant or timezone.now()
    if capacites is not None:
        accueil.capacites = capacites
        champs.append("capacites")
    if surface_ha is not None:
        accueil.surface_ha = surface_ha
        champs.append("surface_ha")
    accueil.save(update_fields=champs)
    return accueil


def description_places(accueil) -> str:
    morceaux = []
    if accueil.type_accueil in TYPES_AVEC_PRE and accueil.surface_ha:
        morceaux.append(f"pré de {accueil.surface_ha:g} ha")
    if accueil.type_accueil in TYPES_AVEC_BATIMENT:
        morceaux += [f"{v} {k.lower()}" for k, v in (accueil.capacites or {}).items()]
    return ", ".join(morceaux) or "places non précisées"


def accueils_a_relancer(environment, maintenant=None):
    from datetime import timedelta

    from .models import AccueilAnimaux
    maintenant = maintenant or timezone.now()
    periode = timedelta(days=periode_accueil_j(timezone.localtime(maintenant).date()))
    limite = maintenant - periode
    return (AccueilAnimaux.objects.filter(environment=environment, actif=True)
            .filter(Q(crise__isnull=True) | Q(reste_inscrit=True))
            .filter(Q(confirme_le__lt=limite) | Q(confirme_le__isnull=True, date_creation__lt=limite))
            .filter(Q(relance_le__isnull=True) | Q(relance_le__lt=limite)))


def relancer_accueils(environment, maintenant=None, simuler=False) -> int:
    from .audit import send_mail_logged
    from .notifications_application import notifier

    maintenant = maintenant or timezone.now()
    saison = saison_des_feux(timezone.localtime(maintenant).date())
    n = 0
    for accueil in accueils_a_relancer(environment, maintenant).select_related("cree_par"):
        personne = accueil.cree_par
        if personne is None:
            continue   # préparé par la collectivité sans compte nommé : visible « à reconfirmer » chez elle
        n += 1
        if simuler:
            continue
        places = description_places(accueil)
        titre = ("Saison des feux : votre accueil d'animaux est-il toujours disponible ?" if saison
                 else "Votre accueil d'animaux est-il toujours disponible ?")
        corps = (f"« {accueil.nom} » ({places}). Mettez à jour la surface ou les places libres, ou confirmez d'un geste que "
                 "vous êtes toujours disponible, depuis « Mes chevaux, troupeaux et basse-cour ». "
                 + ("Pendant la saison des feux, nous vous le demandons tous les 15 jours : "
                    "en cas d'évacuation, la commune doit savoir où conduire les animaux." if saison else ""))
        try:
            notifier(personne, "INFORMATION", titre, corps, environment=environment)
            if personne.email:
                send_mail_logged(None, titre, corps, None, [personne.email], fail_silently=True)
        except Exception:
            logger.exception("Relance d'un accueil d'animaux impossible")
        accueil.relance_le = maintenant
        accueil.save(update_fields=["relance_le"])
    return n
