"""Suivi des élevages pendant une crise (31/12/2026).

Demande de Sylvain : « il faut que ce soit un circuit de gestion complet. Faut-il les nourrir ?
les évacuer ? Ça doit leur générer un dossier pour le suivi avec leurs propriétaires. »

Un élevage touché par une crise a UN suivi et UN dossier, partagé avec l'éleveur :

    ouverture (ordre, déclaration pendant la crise, ou à la main)
      → décision : nourrir sur place, évacuer, ou surveiller
      → équipe, voyages (TransfertAnimaux), rotations (LivraisonAnimaux) : chaque étape
        s'écrit au dossier et prévient l'éleveur
      → rappels à la mairie tant que rien n'est décidé, ou qu'un ravitaillement est dû
      → clôture, quand les animaux sont revenus ou que plus rien n'est à faire.

Crise d'essai : la cellule joue tout, le vrai éleveur n'est ni participant ni prévenu, et l'état
réel du lot ne change pas (même règle que core/elevage.emettre_ordre)."""
import datetime
import logging
import uuid
from collections import defaultdict

from django.db import transaction
from django.utils import timezone

from . import elevage

logger = logging.getLogger(__name__)

#: Un élevage nourri par la collectivité doit l'être au moins une fois par jour.
RAVITAILLER_TOUTES_LES = datetime.timedelta(hours=24)
#: Une décision qui tarde est rappelée au bout de deux heures, puis deux fois par jour.
DECIDER_SOUS = datetime.timedelta(hours=2)
RAPPEL_TOUTES_LES = datetime.timedelta(hours=12)

LIEN = "/admin/animaux-elevage?onglet=crise&crise={crise}"


def _reel(suivi_ou_crise, lot, auteur=None) -> bool:
    """L'éleveur est-il vraiment concerné ? Pas pendant un essai, sauf s'il en est l'auteur."""
    crise = getattr(suivi_ou_crise, "crise", suivi_ou_crise)
    return not crise.essai or (auteur is not None and lot.detenteur_id == auteur.id)


def en_cours(lot, crise):
    """Le suivi ouvert de ce lot sur cette crise, ou None. Un dossier clos à la main clôt le suivi."""
    from .models import Dossier, SuiviAnimaux
    if crise is None:
        return None
    suivi = SuiviAnimaux.objects.select_related("dossier", "crise").filter(lot=lot, crise=crise, clos_le__isnull=True).first()
    if suivi is not None and suivi.dossier is not None and suivi.dossier.statut == Dossier.Statut.CLOTURE:
        return None
    return suivi


def _historique(suivi, evenement, auteur=None, commentaire=""):
    from .models import DossierHistorique
    if suivi.dossier_id:
        DossierHistorique.objects.create(dossier=suivi.dossier, auteur=auteur, evenement=evenement[:255],
                                         commentaire=commentaire or None, environment=suivi.environment)


def _prevenir_eleveur(suivi, titre, corps, auteur=None):
    from .notifications_application import prevenir
    lot = suivi.lot
    if lot.detenteur_id is None or (auteur is not None and auteur.pk == lot.detenteur_id) or not _reel(suivi, lot):
        return
    prevenir(lot.detenteur, titre, corps, crise=suivi.crise, environment=suivi.environment, dossier=suivi.dossier,
             lien=f"/dossier-suivi/{suivi.dossier_id}" if suivi.dossier_id else "/settings?tab=animaux")


def _heure(quand, lot) -> str:
    from .heure_locale import localiser
    return localiser(quand, departement=lot.departement_code).strftime("%d/%m à %H:%M")


def _titre(lot, debut="Élevage à suivre") -> str:
    if lot.au_domicile:
        debut = "Animal au domicile" if debut == "Élevage à suivre" else debut
        return f"{debut} : {lot.nom or 'chien, chat ou petit animal'} ({lot.nombre_tetes})"[:150]
    return f"{debut} : {lot.get_espece_display().split(' (')[0].lower()}, {lot.nombre_tetes} têtes"[:150]


def _ouvrir_dossier(lot, crise, auteur):
    """La demande porte le lieu, l'éleveur et ses coordonnées : c'est par elle que le dossier est
    visible de la mairie, de l'éleveur, des rapports et des satellites, comme tous les autres."""
    from .models import Dossier, DossierParticipant, Request, RequestType

    racines = RequestType.objects.filter(parent__isnull=True)
    type_ = (racines.filter(code=elevage.FAMILLE_AUTRE).first() or racines.order_by("type").first()
             or RequestType.objects.create(code=elevage.FAMILLE_AUTRE, type="Autre"))
    reel = _reel(crise, lot, auteur)
    proprietaire = lot.detenteur if reel else None
    b = elevage.besoins(lot)
    description = (f"{b['tetes']} tête(s) sur place. Besoins : environ {b['eau_litres_jour']} L d'eau et "
                   f"{b['nourriture_kg_jour']} kg de nourriture par jour. "
                   f"Évacuation : {lot.get_autonomie_display().lower()}.")
    if lot.au_domicile:
        depuis = f" depuis le {_heure(lot.seul_depuis, lot)}" if lot.seul_depuis else ""
        description = "\n".join(x for x in [
            f"{lot.nombre_tetes} animal(aux) seul(s) au domicile{depuis}.", f"Adresse : {lot.adresse}" if lot.adresse else "",
            lot.precisions, f"Autre contact : {lot.second_contact}" if lot.second_contact else "",
            "Consignes d'accès : dans la fiche du dossier." if lot.consignes_acces else ""] if x)
    demande = Request.objects.create(
        title=_titre(lot), description=description, first_name_request=lot.detenteur_nom or "Détenteur",
        last_name_request="", email_request=(lot.detenteur_email or "") if reel else "",
        phone_request=lot.detenteur_telephone or "", request_type=type_, crisis=crise, author=proprietaire or auteur,
        location=lot.location, commune_code=lot.commune_code, epci_code=lot.epci_code,
        departement_code=lot.departement_code, region_code=lot.region_code, beneficiaire="ANIMAUX",
        categorie_animaux=lot.categorie_animaux, nombre_animaux=lot.nombre_tetes, lot_animaux=lot, consignes_acces=lot.consignes_acces,
        environment=lot.environment)
    dossier = Dossier.objects.create(
        numero=f"DOS-{uuid.uuid4().hex[:8].upper()}", crise=crise, demande=demande, titre=demande.title,
        description=description, statut=Dossier.Statut.EN_COURS, environment=lot.environment)
    if proprietaire is not None:
        DossierParticipant.objects.get_or_create(dossier=dossier, utilisateur=proprietaire,
                                                 role=DossierParticipant.Role.DEMANDEUR,
                                                 defaults={"environment": dossier.environment})
    return dossier


def ouvrir(lot, crise, *, conduite=None, auteur=None, motif="", avertir=True):
    """Le suivi du lot sur la crise, créé ou rouvert au besoin. Rend (suivi, ouvert_maintenant)."""
    from .models import Dossier, SuiviAnimaux

    with transaction.atomic():
        suivi, cree = SuiviAnimaux.objects.select_for_update(of=("self",)).get_or_create(
            lot=lot, crise=crise, defaults={"environment": lot.environment})
        suivi.lot = lot
        ferme = not cree and (suivi.clos_le is not None or suivi.dossier is None
                              or suivi.dossier.statut == Dossier.Statut.CLOTURE)
        if suivi.dossier is None:
            suivi.dossier = _ouvrir_dossier(lot, crise, auteur)
        elif ferme:
            suivi.dossier.statut, suivi.dossier.date_cloture = Dossier.Statut.EN_COURS, None
            suivi.dossier.save(update_fields=["statut", "date_cloture", "modifie_le"])
        if ferme:
            suivi.conduite, suivi.famille, suivi.clos_le = "A_DECIDER", "", None
        if conduite and conduite != suivi.conduite:
            suivi.conduite, suivi.decide_par, suivi.decide_le = conduite, auteur, timezone.now()
        suivi.save()
        if cree or ferme:
            _historique(suivi, "Suivi de l'élevage ouvert" if cree else "Suivi de l'élevage rouvert", auteur, motif)
    if (cree or ferme) and avertir:
        _prevenir_eleveur(suivi, "Un dossier suit vos animaux",
                          f"{_titre(lot, 'Vos animaux')}. La collectivité vous dira s'il faut les nourrir sur place ou "
                          f"les évacuer. Écrivez-lui dans le dossier {suivi.dossier.numero}.", auteur)
    return suivi, cree or ferme


def ouvrir_pour_l_ordre(ordre):
    """Chaque élevage visé par un ordre a son suivi. « Évacuer » vaut décision ; « se préparer »
    la laisse à prendre ; « retour » s'écrit aux suivis ouverts. L'ordre lui-même prévient
    l'éleveur : pas de second message. Ne lève jamais : l'ordre prime."""
    from .models import ConduiteAnimaux, NiveauOrdreAnimaux
    for ligne in ordre.lignes.select_related("lot", "lot__detenteur"):
        try:
            if ordre.niveau == NiveauOrdreAnimaux.RETOUR:
                suivi = en_cours(ligne.lot, ordre.crise)
            else:
                suivi, _ = ouvrir(ligne.lot, ordre.crise, auteur=ordre.emis_par, avertir=False,
                                  conduite=ConduiteAnimaux.EVACUER if ordre.niveau == NiveauOrdreAnimaux.EVACUER else None)
            if suivi is not None:
                _historique(suivi, f"Ordre : {ordre.get_niveau_display().lower()}", ordre.emis_par, ordre.message)
        except Exception:  # noqa: BLE001
            logger.exception("Ordre %s : suivi du lot %s non ouvert", ordre.pk, ligne.lot_id)


def prendre_en_charge(suivi, famille, auteur=None, note=""):
    """Confie le dossier du suivi à une équipe du métier demandé, plutôt que d'en ouvrir un
    second. Rend la demande, ou None si le dossier sert déjà un autre métier (un transport et un
    vétérinaire sont deux équipes, donc deux dossiers)."""
    from .affectation_dossiers import populate_dossier_participants_and_notify, resolve_besoin_for_request
    from .classement import choisir, competences_pour_demande
    from .models import Dossier, DossierCommentaire, RequestType

    dossier = suivi.dossier
    if dossier is None or dossier.demande is None or (suivi.famille and suivi.famille != famille):
        return None
    demande, libelle = dossier.demande, elevage.LIBELLES_FAMILLE.get(famille, "Aide")
    if note:
        DossierCommentaire.objects.create(dossier=dossier, auteur=auteur, commentaire=note, environment=suivi.environment)
    if suivi.famille == famille and dossier.statut != Dossier.Statut.RESOLU:
        _historique(suivi, f"{libelle} : demandé de nouveau", auteur)
        return demande
    type_ = RequestType.objects.filter(code=famille, parent__isnull=True, actif=True).first()
    if type_ is not None:
        demande.request_type = type_
    demande.title = _titre(suivi.lot, libelle)
    demande.save(update_fields=["request_type", "title"])
    competence, equipe = choisir(suivi.crise, competences_pour_demande(demande), demande)
    dossier.titre, dossier.competence, dossier.equipe = demande.title, competence, equipe or dossier.equipe
    dossier.besoin = resolve_besoin_for_request(demande)
    dossier.statut, dossier.date_resolution = Dossier.Statut.EN_ATTENTE_AFFECTATION, None
    dossier.save()
    suivi.famille = famille
    suivi.save(update_fields=["famille"])
    _historique(suivi, f"{libelle} : équipe demandée", auteur)
    populate_dossier_participants_and_notify(dossier, equipe=dossier.equipe)
    return demande


def _liberer_l_equipe(suivi, auteur=None):
    """La décision change : le dossier quitte la file (ou l'équipe) du métier précédent, qui est
    prévenue ; les voyages prévus mais pas chargés sont annulés. Le même dossier resservira."""
    from .models import Dossier, StatutTransfert
    from .notifications_application import prevenir

    for transfert in suivi.lot.transferts.filter(crise=suivi.crise, statut=StatutTransfert.PREVU, sens="ALLER"):
        elevage.avancer_transfert(transfert, StatutTransfert.ANNULE, auteur=auteur)
    dossier, equipe = suivi.dossier, suivi.dossier.equipe if suivi.dossier else None
    if dossier is None or not suivi.famille:
        return
    dossier.equipe, dossier.competence, dossier.besoin = None, None, None
    dossier.statut, dossier.date_resolution = Dossier.Statut.EN_COURS, None
    dossier.save()
    suivi.famille = ""
    suivi.save(update_fields=["famille"])
    if equipe is not None:
        _historique(suivi, f"Équipe {equipe.name} libérée : la décision a changé", auteur)
        personnes = {u.pk: u for u in equipe.members.all()}
        if equipe.leader_id:
            personnes[equipe.leader_id] = equipe.leader
        for pk, personne in personnes.items():
            if personne.is_active and (auteur is None or pk != auteur.pk):
                prevenir(personne, f"Dossier {dossier.numero} : mission annulée",
                         "La collectivité a changé sa décision pour ces animaux. Votre équipe n'est plus engagée "
                         "sur ce dossier.", lien="/terrain/dossiers", institution=equipe.institution,
                         crise=suivi.crise, environment=suivi.environment)


class DecisionRefusee(Exception):
    pass


def decider(suivi, conduite, *, auteur=None, note="", institution=None):
    """La collectivité tranche. Nourrir : une équipe de ravitaillement reçoit le dossier. Évacuer :
    le lot rejoint l'ordre en cours (ou en reçoit un), l'éleveur répond, et si la fiche dit qu'il
    lui faut de l'aide, le transport est demandé tout de suite. Surveiller : rien à envoyer."""
    from .models import ConduiteAnimaux, EtatLotAnimaux, LotOrdreAnimaux, NiveauOrdreAnimaux, OrdreEvacuationAnimaux

    if conduite not in ConduiteAnimaux.values or conduite == ConduiteAnimaux.A_DECIDER:
        raise DecisionRefusee("Choisissez : nourrir sur place, évacuer ou surveiller.")
    lot, crise = suivi.lot, suivi.crise
    if conduite == ConduiteAnimaux.EVACUER and lot.autonomie == "NON_EVACUABLE":
        raise DecisionRefusee("Cet élevage est déclaré non évacuable. Choisissez « Nourrir sur place », "
                              "ou corrigez sa fiche.")
    avant = suivi.conduite
    change = avant != conduite
    suivi.conduite, suivi.note, suivi.dernier_rappel_le = conduite, note or suivi.note, None
    suivi.decide_par, suivi.decide_le = auteur, timezone.now()
    suivi.save()
    if change:
        _historique(suivi, f"Décision : {suivi.get_conduite_display().lower()}", auteur, note)
        _liberer_l_equipe(suivi, auteur)
    if conduite == ConduiteAnimaux.EVACUER and lot.au_domicile:
        # Personne sur place pour recevoir un ordre : une équipe y va.
        elevage.creer_demande(lot, elevage.FAMILLE_EVACUATION, auteur, note, crise)
        if change:
            _prevenir_eleveur(suivi, "On va chercher votre animal", "La collectivité a demandé une équipe. Vous serez "
                              "prévenu à chaque étape dans le dossier.", auteur)
    elif conduite == ConduiteAnimaux.EVACUER:
        ordre = (OrdreEvacuationAnimaux.objects.filter(crise=crise, environment=suivi.environment)
                 .order_by("-date_emission").first())
        if ordre is not None and ordre.niveau == NiveauOrdreAnimaux.EVACUER:
            ligne, nouvelle = LotOrdreAnimaux.objects.get_or_create(ordre=ordre, lot=lot,
                                                                    defaults={"environment": suivi.environment})
            if nouvelle:
                elevage.appliquer_ordre_au_lot(ordre, lot, auteur)
                elevage.prevenir_une_ligne(ligne)
        else:
            ordre = elevage.emettre_ordre(crise, NiveauOrdreAnimaux.EVACUER, auteur=auteur, institution=institution,
                                          lots=[lot.id], message=note)
        if lot.autonomie in ("AIDE_PARTIELLE", "AIDE_TOTALE"):
            demande = elevage.creer_demande(lot, elevage.FAMILLE_EVACUATION, auteur, "", crise)
            LotOrdreAnimaux.objects.filter(ordre=ordre, lot=lot, demande__isnull=True).update(demande=demande)
    else:
        etats = [EtatLotAnimaux.EN_PLACE, EtatLotAnimaux.A_EVACUER]
        if avant == ConduiteAnimaux.NOURRIR:
            etats.append(EtatLotAnimaux.MIS_A_L_ABRI)   # posé par cette décision, pas par l'éleveur
        if _reel(crise, lot, auteur) and lot.etat in etats:
            lot.etat = EtatLotAnimaux.MIS_A_L_ABRI if conduite == ConduiteAnimaux.NOURRIR else EtatLotAnimaux.EN_PLACE
            lot.crise = crise
            lot.save(update_fields=["etat", "crise", "date_maj"])
        if conduite == ConduiteAnimaux.NOURRIR:
            elevage.demander_ravitaillement(lot, auteur, "", crise)
        if change:
            texte = {ConduiteAnimaux.NOURRIR: "Quelqu'un passera nourrir votre animal chez vous." if lot.au_domicile else "Vos animaux restent sur place et la collectivité organise leur ravitaillement.",
                     ConduiteAnimaux.SURVEILLER: "Vos animaux peuvent rester où ils sont. Signalez dans le dossier tout "
                                                 "changement : eau, nourriture, clôture, montée des eaux."}[conduite]
            _prevenir_eleveur(suivi, f"Vos animaux : {suivi.get_conduite_display().lower()}",
                              texte + (f" {note}" if note else ""), auteur)
    suivi.refresh_from_db()
    return suivi


def tracer(lot, crise, evenement, *, auteur=None, commentaire="", avertir=True):
    """Une étape (réponse, voyage, rotation, pertes) s'écrit au dossier et prévient l'éleveur. Ne
    lève jamais : le geste du terrain prime."""
    try:
        suivi = en_cours(lot, crise)
        if suivi is None:
            return None
        _historique(suivi, evenement, auteur, commentaire)
        if avertir:
            _prevenir_eleveur(suivi, "Vos animaux : du nouveau", f"{evenement}.", auteur)
        return suivi
    except Exception:  # noqa: BLE001
        logger.exception("Suivi du lot %s : étape non tracée", getattr(lot, "pk", None))
        return None


def message_au_dossier(commentaire):
    """L'éleveur écrit dans son dossier : la mairie est prévenue, même si elle n'en est pas encore
    participante (avant sa décision, l'éleveur y est seul). Ne lève jamais."""
    from .contacts_mairie import contacts_de_la_mairie
    from .models import SuiviAnimaux
    from .notifications_application import prevenir
    try:
        suivi = (SuiviAnimaux.objects.select_related("lot", "crise", "dossier")
                 .filter(dossier_id=commentaire.dossier_id, clos_le__isnull=True).first())
        if suivi is None or suivi.lot.detenteur_id != commentaire.auteur_id:
            return
        deja = set(suivi.dossier.participants.values_list("utilisateur_id", flat=True)) | {commentaire.auteur_id}
        for utilisateur, mairie in contacts_de_la_mairie(suivi.lot.commune_code, suivi.environment):
            if utilisateur.pk not in deja:
                prevenir(utilisateur, f"Message d'un éleveur — dossier {suivi.dossier.numero}",
                         (commentaire.commentaire or "")[:250], lien=LIEN.format(crise=suivi.crise_id), institution=mairie,
                         crise=suivi.crise, environment=suivi.environment, dossier=suivi.dossier)
    except Exception:  # noqa: BLE001
        logger.exception("Dossier %s : mairie non prévenue du message", commentaire.dossier_id)


def ravitaille(lot, crise, evenement, auteur=None, quand=None):
    suivi = tracer(lot, crise, evenement, auteur=auteur)
    if suivi is not None:
        suivi.dernier_ravitaillement_le, suivi.dernier_rappel_le = quand or timezone.now(), None
        suivi.save(update_fields=["dernier_ravitaillement_le", "dernier_rappel_le"])
    return suivi


def dossier_termine_sur_le_terrain(dossier):
    """L'équipe de ravitaillement a dit « terminé » : les animaux sont nourris pour aujourd'hui."""
    from .models import SuiviAnimaux
    SuiviAnimaux.objects.filter(dossier=dossier, famille=elevage.FAMILLE_RAVITAILLEMENT).update(
        dernier_ravitaillement_le=timezone.now(), dernier_rappel_le=None)


def ravitaillement_du(suivi, maintenant=None):
    """Quand le prochain ravitaillement est dû ; None si la collectivité ne nourrit pas."""
    if suivi.conduite != "NOURRIR":
        return None
    return (suivi.dernier_ravitaillement_le + RAVITAILLER_TOUTES_LES if suivi.dernier_ravitaillement_le
            else suivi.decide_le or suivi.date_creation)


def prochain_geste(suivi, maintenant=None) -> dict:
    """Ce que la cellule doit faire maintenant : {code, libelle, presse}. Les relations du lot
    (transferts, livraisons, lignes_ordres) sont à précharger pour une liste."""
    maintenant = maintenant or timezone.now()
    lot = suivi.lot
    transferts = [t for t in lot.transferts.all() if t.crise_id == suivi.crise_id]
    e = elevage.effectifs(lot, list(lot.transferts.all()))
    lignes = sorted((l for l in lot.lignes_ordres.all() if l.ordre.crise_id == suivi.crise_id),
                    key=lambda l: l.ordre.date_emission)
    ligne = lignes[-1] if lignes else None

    def geste(code, libelle, presse=False):
        return {"code": code, "libelle": libelle, "presse": presse}

    if suivi.conduite == "A_DECIDER":
        return geste("DECIDER", "Décider : nourrir, évacuer ou surveiller", True)
    if e["en_route"]:
        return geste("ATTENDRE", f"{e['en_route']} tête(s) en route")
    if suivi.conduite == "EVACUER" or (e["accueillis"] and not e["sur_place"]):
        if lot.au_domicile and suivi.dossier is not None and suivi.dossier.statut == "RESOLU":
            return geste("CLORE", "L'équipe a terminé : clore, après un mot au propriétaire", True)
        if lot.au_domicile and e["sur_place"] and not transferts:
            return geste("VOYAGE", "Aller chercher l'animal au domicile", True)
        if any(t.statut == "PREVU" for t in transferts):
            return geste("ATTENDRE", "Voyage prévu, à charger")
        if e["revenus"] and not e["accueillis"]:
            return geste("CLORE", "Animaux revenus : clore le suivi")
        if ligne is not None and ligne.ordre.niveau == "RETOUR" and e["accueillis"]:
            return geste("VOYAGE_RETOUR", f"Organiser le retour de {e['accueillis']} tête(s)")
        if e["accueillis"] and not e["sur_place"]:
            return geste("ATTENDRE", f"{e['accueillis']} tête(s) à l'abri : attendre le retour")
        if ligne is not None and ligne.reponse == "DEJA_PARTI":
            return geste("CLORE", "Déjà à l'abri ailleurs : clore, ou attendre le retour")
        if ligne is not None and ligne.reponse == "AUTONOME":
            return geste("ATTENDRE", "L'éleveur évacue lui-même : confirmer l'arrivée avec lui")
        if ligne is not None and ligne.reponse == "NON_EVACUABLE":
            return geste("DECIDER", "Ne peut pas partir : passer à « nourrir sur place »", True)
        if ligne is not None and (ligne.reponse == "BESOIN_AIDE" or ligne.demande_id):
            return geste("VOYAGE", f"Prévoir un voyage : {e['sur_place']} tête(s) à évacuer", True)
        if ligne is not None and not ligne.prevenu_le and not ligne.reponse:
            return geste("APPELER", "Appeler l'éleveur : l'ordre ne l'a pas atteint", True)
        if ligne is not None and ligne.reponse == "RECU":
            return geste("APPELER", "Ordre reçu : demander s'il a besoin d'aide")
        return geste("ATTENDRE", "Attendre la réponse de l'éleveur")
    if suivi.conduite == "NOURRIR":
        if any(l.crise_id == suivi.crise_id and l.statut in ("PREVUE", "EN_ROUTE") and l.nature in ("EAU", "FOURRAGE", "ALIMENT")
               for l in lot.livraisons.all()):
            return geste("ATTENDRE", "Ravitaillement en cours")
        du = ravitaillement_du(suivi)
        if maintenant >= du:
            return geste("RAVITAILLER", "Ravitailler aujourd'hui", True)
        return geste("ATTENDRE", "Nourris ; prochain passage prévu sous 24 h")
    return geste("CLORE", "Surveiller ; clore quand le danger est passé")


def clore(suivi, *, auteur=None, motif=""):
    """Ferme le suivi et son dossier ; l'éleveur est prévenu. Rejouable."""
    from .models import ConduiteAnimaux, Dossier, EtatLotAnimaux
    from .suivi_demandeur import prevenir_de_la_cloture

    if suivi.clos_le is not None:
        return suivi
    if elevage.effectifs(suivi.lot)["en_route"]:
        raise DecisionRefusee("Des animaux sont en route : déclarez leur arrivée avant de clore.")
    suivi.clos_le = timezone.now()
    suivi.save(update_fields=["clos_le"])
    lot = suivi.lot
    if _reel(suivi, lot, auteur) and (lot.etat == EtatLotAnimaux.A_EVACUER or (
            lot.etat == EtatLotAnimaux.MIS_A_L_ABRI and suivi.conduite == ConduiteAnimaux.NOURRIR)):
        lot.etat = EtatLotAnimaux.EN_PLACE   # sinon il resterait « maintenu » ou « à évacuer » pour toujours
        lot.save(update_fields=["etat", "date_maj"])
    if lot.au_domicile:
        lot.actif, lot.desactive_le = False, suivi.clos_le   # fiche du moment, pas du registre
        lot.save(update_fields=["actif", "desactive_le", "date_maj"])
    dossier = suivi.dossier
    if dossier is not None and dossier.statut != Dossier.Statut.CLOTURE:
        dossier.statut, dossier.date_cloture = Dossier.Statut.CLOTURE, suivi.clos_le
        dossier.save(update_fields=["statut", "date_cloture", "modifie_le"])
        _historique(suivi, "Suivi de l'élevage clos", auteur, motif)
        if _reel(suivi, suivi.lot):
            prevenir_de_la_cloture(dossier, auteur)
    return suivi


def consignes_changees(lot, auteur=None):
    """L'habitant corrige ses consignes d'accès : les dossiers encore ouverts suivent."""
    from .models import Dossier, Request, SuiviAnimaux
    if lot.consignes_acces:
        ouvertes = Dossier.objects.filter(demande__lot_animaux=lot).exclude(statut=Dossier.Statut.CLOTURE)
        Request.objects.filter(pk__in=ouvertes.values("demande_id")).update(consignes_acces=lot.consignes_acces)
    else:
        Request.objects.filter(lot_animaux=lot).update(consignes_acces="")
    for suivi in SuiviAnimaux.objects.filter(lot=lot, clos_le__isnull=True).select_related("crise"):
        tracer(lot, suivi.crise, "Consignes d'accès mises à jour", auteur=auteur, avertir=False)


def recupere(lot, auteur=None):
    """Le propriétaire a repris son animal : suivi et dossier clos, équipe et mairie prévenues."""
    from .consignes_acces import effacer
    from .contacts_mairie import contacts_de_la_mairie
    from .models import Dossier, Request, SuiviAnimaux
    from .notifications_application import prevenir

    motif = "Animal récupéré par son propriétaire"
    for suivi in SuiviAnimaux.objects.filter(lot=lot, clos_le__isnull=True).select_related("lot", "crise", "dossier"):
        clore(suivi, auteur=auteur, motif=motif)
    # Les autres dossiers du même animal (vétérinaire…) restent à la cellule ; la demande ouverte
    # sans crise, elle, n'a plus d'objet.
    for demande in Request.objects.filter(lot_animaux=lot, actif=True):
        if not Dossier.objects.filter(demande=demande).exclude(statut=Dossier.Statut.CLOTURE).exists():
            effacer(demande)
            Request.objects.filter(pk=demande.pk).update(status="TRAITEE")
    type(lot).objects.filter(pk=lot.pk).update(actif=False, desactive_le=timezone.now(), consignes_acces="")
    for utilisateur, mairie in contacts_de_la_mairie(lot.commune_code, lot.environment, sauf=auteur):
        prevenir(utilisateur, motif, f"{lot.nom or 'Animal au domicile'} : plus besoin d'y aller.",
                 lien="/admin/animaux-elevage", institution=mairie, environment=lot.environment)


def ouverts(environment, maintenant=None):
    from .models import Dossier, SuiviAnimaux
    return (SuiviAnimaux.objects.filter(environment=environment, clos_le__isnull=True, crise__end_date__isnull=True)
            .exclude(dossier__statut=Dossier.Statut.CLOTURE)
            .select_related("lot", "lot__detenteur", "crise", "dossier", "dossier__equipe")
            .prefetch_related("lot__transferts", "lot__livraisons", "lot__lignes_ordres__ordre"))


def rappeler(maintenant=None) -> int:
    """Un message par mairie et par crise, jamais un par élevage : ce qui attend une décision
    depuis deux heures, et les ravitaillements dus. Pas pour un essai. Rend les suivis rappelés."""
    from .contacts_mairie import contacts_de_la_mairie
    from .models import Environment
    from .notifications_application import prevenir

    maintenant = maintenant or timezone.now()
    groupes = defaultdict(lambda: {"DECIDER": [], "RAVITAILLER": []})
    for environment in (Environment.PROD, Environment.DEMO):
        for suivi in ouverts(environment).filter(crise__essai=False).exclude(conduite="SURVEILLER"):
            if suivi.dernier_rappel_le and maintenant - suivi.dernier_rappel_le < RAPPEL_TOUTES_LES:
                continue
            code = prochain_geste(suivi, maintenant)["code"]
            depuis = suivi.date_creation if code == "DECIDER" else ravitaillement_du(suivi)
            if code in ("DECIDER", "RAVITAILLER") and maintenant - depuis >= DECIDER_SOUS:
                groupes[(suivi.lot.commune_code, environment, suivi.crise)][code].append(suivi)
    total = 0
    for (commune, environment, crise), par_code in groupes.items():
        morceaux = []
        if par_code["RAVITAILLER"]:
            morceaux.append(f"{len(par_code['RAVITAILLER'])} élevage(s) à ravitailler")
        if par_code["DECIDER"]:
            morceaux.append(f"{len(par_code['DECIDER'])} élevage(s) sans décision (nourrir ou évacuer)")
        for utilisateur, mairie in contacts_de_la_mairie(commune, environment):
            prevenir(utilisateur, f"Élevages à suivre — {crise.name}", " ; ".join(morceaux).capitalize() + ".",
                     lien=LIEN.format(crise=crise.pk), institution=mairie, crise=crise, environment=environment)
        for suivi in par_code["DECIDER"] + par_code["RAVITAILLER"]:
            suivi.dernier_rappel_le = maintenant
            suivi.save(update_fields=["dernier_rappel_le"])
            total += 1
    return total
