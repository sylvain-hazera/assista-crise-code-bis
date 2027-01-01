"""Mobilisation d'une association sur une crise, de l'appel au retour (15/12/2026).

Le parcours, demandé par Sylvain :

1. **l'appel** — « il y a telle crise, que pouvons-nous faire ? » : une campagne de
   disponibilité liée à la crise, envoyée par les canaux habituels (appli, mail, SMS). Rien
   n'est visible côté crise ;
2. **qui est là** — les réponses de la campagne ;
3. **les équipes et le matériel** — composées par le bureau, le matériel réservé dans le
   stock, lié à une équipe (un véhicule : seuls ses membres l'utilisent) ou mis à disposition ;
4. **la proposition** — une implication ACTEUR en attente, que chaque commune accepte chez
   elle (core/accords_communes.py) ;
5. **la validation par le bureau** — une fois l'aide acceptée : ordres de départ aux
   bénévoles, équipes rattachées à la crise, matériel sorti du stock, équipes suggérées sur les
   dossiers. Une commune qui accepte ne fait pas partir les bénévoles : c'est le bureau ;
6. **le pool** — la mairie envoie les équipes (mission, point), les rattache en renfort à une
   des siennes (le chef reste), ou les laisse séparées ; elle affecte le matériel mis à
   disposition ;
7. **le retour** — équipes détachées, ordres révoqués, matériel rendu au stock.

Les transitions vivent ici ; les vues (core/views_mobilisations.py) ne font que vérifier qui
appelle et traduire les erreurs.
"""
import datetime
import logging

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)


class RefusMobilisation(Exception):
    """Une étape demandée hors de son ordre, ou sur un objet qui ne s'y prête pas."""


def _verrouiller(mobilisation):
    """Relit le statut sous verrou, dans la transaction en cours : de deux gestes simultanés
    (double appui, deux membres du bureau), le second attend le premier et voit ce qu'il a fait."""
    from .models import Mobilisation
    mobilisation.statut = Mobilisation.objects.select_for_update().values_list("statut", flat=True) \
        .get(pk=mobilisation.pk)
    return mobilisation


#: Délai avant de pouvoir relancer un appel aux bénévoles : en dessous, c'est un double appui.
DELAI_ENTRE_APPELS = datetime.timedelta(minutes=2)


# ── Qui fait quoi ───────────────────────────────────────────────────────────────────────────

def est_bureau(utilisateur, institution) -> bool:
    """Le bureau de l'association (ou un administrateur) : c'est lui qui mobilise."""
    from .recrutement_association import peut_instruire
    return peut_instruire(utilisateur, institution)


def bureau(institution):
    from .models import ContactInstitution, User
    ids = ContactInstitution.objects.filter(institution=institution, actif=True, membre_bureau=True) \
        .values_list("utilisateur_id", flat=True)
    return User.objects.filter(pk__in=ids, is_active=True)


def regule(request, mobilisation) -> bool:
    """La collectivité qui a accepté l'association chez elle : elle dispose de ses moyens.

    Administrateur, ou gestionnaire de la crise qui a autorité sur au moins une commune où
    l'association est acceptée."""
    from . import role_crise
    from .accords_communes import commune_acceptee
    from .zone_scoping import communes_delegables

    if role_crise._est_administrateur(request):
        return True
    return mobilisation.implication is not None and _accepte_chez_moi(request, mobilisation.implication)


def _accepte_chez_moi(request, implication) -> bool:
    """Gestionnaire de la crise, avec autorité sur une commune où l'implication est acceptée."""
    from . import role_crise
    from .accords_communes import commune_acceptee
    from .zone_scoping import communes_delegables

    if not role_crise.est_gestionnaire(request, implication.crise):
        return False
    try:
        miennes = communes_delegables(request, implication.crise) or []
    except Exception:  # noqa: BLE001 -- un périmètre illisible ne donne aucun droit
        return False
    codes = [c.get("code") if isinstance(c, dict) else c for c in miennes]
    return any(commune_acceptee(implication, code) for code in codes if code)


def implications_en_service():
    """Les aides acceptées dont les équipes sont sur le terrain : validées, crise ouverte, et,
    si elles passent par une mobilisation, celle-ci validée par le bureau (avant l'ordre de
    départ, personne ne dispose de ces équipes)."""
    from django.db.models import Q
    from .models import ImplicationInstitution, StatutMobilisation

    return ImplicationInstitution.objects.filter(
        statut="VALIDEE", actif=True, crise__end_date__isnull=True,
    ).filter(Q(mobilisation__isnull=True) | Q(mobilisation__statut=StatutMobilisation.ENGAGEE))


def equipes_regulees(request) -> set:
    """Les équipes d'association que l'appelant régule (15/12/2026, Sylvain : « ses équipes
    doivent avoir les mêmes possibilités que toutes les autres ») : engagées sur une crise ouverte
    par une aide acceptée sur une de ses communes, et toujours sur cette crise. Il en dispose
    comme des siennes pour le travail opérationnel (mission, points, hébergement, ressources,
    dossiers, canaux, planning) ; leur composition et leur chef restent à l'association.
    Calculé une fois par requête."""
    cache = getattr(request, "_equipes_regulees", None)
    if cache is not None:
        return cache
    from .role_crise import institutions_de

    resultat = set()
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and institutions_de(request):
        for implication in implications_en_service().select_related("crise").prefetch_related("equipes_engagees"):
            equipes = [e for e in implication.equipes_engagees.all()]
            if not equipes or not _accepte_chez_moi(request, implication):
                continue
            resultat |= set(implication.crise.assigned_teams.filter(pk__in=[e.pk for e in equipes], actif=True)
                            .values_list("pk", flat=True))
    try:
        request._equipes_regulees = resultat
    except AttributeError:
        pass
    return resultat


def regule_equipe(request, team) -> bool:
    return team is not None and team.pk in equipes_regulees(request)


# ── 1. L'appel ──────────────────────────────────────────────────────────────────────────────

TEXTE_APPEL = ("Une crise est en cours : « {crise} ». Notre association peut y porter secours. "
               "Dites-nous si vous êtes disponible, et quand.")


MOTIF_MINIMUM = 10


class HorsPerimetre(RefusMobilisation):
    """La crise est hors du périmètre : possible à titre exceptionnel, avec un motif."""


def creer(request, institution, crise, motif_hors_perimetre=""):
    """Ouvre la mobilisation. Hors du périmètre d'intervention, seulement à titre exceptionnel
    (Sylvain, 16/12/2026) : le bureau donne un motif, tracé, que la commune lira avant
    d'accepter. Sans motif, HorsPerimetre dit à l'écran de le demander."""
    from . import adhesion_association
    from .audit import audit_log
    from .permissions import get_active_environment
    from .models import Mobilisation, STATUTS_MOBILISATION_OUVERTS

    if crise.end_date is not None:
        raise RefusMobilisation("Cette crise est close.")
    existante = Mobilisation.objects.filter(institution=institution, crise=crise,
                                            statut__in=STATUTS_MOBILISATION_OUVERTS).first()
    if existante is not None:
        return existante, False
    hors = not adhesion_association.crise_dans_etendue(institution, crise)
    motif = (motif_hors_perimetre or "").strip()
    if hors and len(motif) < MOTIF_MINIMUM:
        raise HorsPerimetre(adhesion_association.message_hors_etendue(institution)
                            + " Pour intervenir quand même, à titre exceptionnel, indiquez pourquoi.")
    mobilisation = Mobilisation.objects.create(
        institution=institution, crise=crise, cree_par=request.user,
        hors_perimetre=hors, motif_hors_perimetre=motif if hors else "",
        environment=get_active_environment(request),
    )
    if hors:
        audit_log(request=request, action_code="CREATION", objet_type="Mobilisation", objet_id=mobilisation.id,
                  crise=crise, commentaire=f"Mobilisation hors périmètre de {institution.nom}, à titre "
                                           f"exceptionnel. Motif : {motif}")
    return mobilisation, True


def lancer_appel(request, mobilisation, *, texte="", periode_debut, periode_fin, creneaux=None,
                 echelon=None, territoire_code="", rayon_km=None, canaux=None):
    """Crée la campagne de disponibilité liée à la crise et l'envoie. Rend le bilan d'envoi."""
    from .campagnes_disponibilite import constituer_les_cibles, envoyer_campagne
    from .canaux_campagne import CANAL_APPLICATION, CANAL_EMAIL, CANAUX, sans_matrix
    from .models import CampagneDisponibilite, EchelonCiblage, MotifCampagne, StatutMobilisation

    if canaux is not None and not isinstance(canaux, list):
        raise RefusMobilisation("Liste de canaux attendue.")
    inconnus = [c for c in sans_matrix(canaux or []) if c not in {connu["code"] for connu in CANAUX}]
    if inconnus:
        raise RefusMobilisation(f"Canal inconnu : {', '.join(map(str, inconnus))}.")

    if mobilisation.statut not in (StatutMobilisation.PREPARATION, StatutMobilisation.PROPOSEE,
                                   StatutMobilisation.ACCEPTEE, StatutMobilisation.ENGAGEE):
        raise RefusMobilisation("Cette mobilisation est close.")
    if periode_fin < periode_debut:
        raise RefusMobilisation("La fin de la période précède son début.")
    champs = dict(
        institution=mobilisation.institution, cree_par=request.user, crise=mobilisation.crise,
        intitule=f"Mobilisation — {mobilisation.crise.name}"[:200],
        motif=MotifCampagne.CRISE_EN_COURS,
        texte=(texte or TEXTE_APPEL.format(crise=mobilisation.crise.name)).strip(),
        periode_debut=periode_debut, periode_fin=periode_fin, creneaux=list(creneaux or []),
        echelon=echelon or EchelonCiblage.NATIONAL, territoire_code=territoire_code or "",
        rayon_km=rayon_km, environment=mobilisation.environment,
        # Un appel de crise joint aussi les membres dont la fiche n'est pas remplie : les oublier
        # sans le dire faisait croire que toute l'association avait été appelée (31/12/2026).
        ciblage_large=True,
        # Rien de précisé : l'application et le courriel. Le SMS se paie, il se choisit.
        canaux=sans_matrix(canaux or [CANAL_APPLICATION, CANAL_EMAIL]),
    )
    with transaction.atomic():
        # Un appel vient de partir : le second (double appui) solliciterait chaque bénévole deux
        # fois, par l'application, le courriel et le SMS.
        _verrouiller(mobilisation)
        precedente = CampagneDisponibilite.objects.filter(mobilisations=mobilisation).order_by("-date_creation").first()
        if precedente is not None and timezone.now() - precedente.date_creation < DELAI_ENTRE_APPELS:
            raise RefusMobilisation("Un appel vient de partir. Attendez quelques minutes avant d'en lancer un autre.")
        campagne = CampagneDisponibilite.objects.create(**champs)
        mobilisation.campagne = campagne
        mobilisation.save(update_fields=["campagne"])
    try:
        constituer_les_cibles(campagne)
        return envoyer_campagne(campagne, request)
    except Exception:
        # L'appel n'est pas parti : il ne retient pas le suivant.
        mobilisation.campagne = precedente
        mobilisation.save(update_fields=["campagne"])
        raise


# ── 2. Qui est là ───────────────────────────────────────────────────────────────────────────

def presents(mobilisation) -> dict:
    """Les réponses à l'appel : disponibles, indisponibles, sans réponse."""
    from .models import EtatCible

    resultat = {"disponibles": [], "indisponibles": [], "sans_reponse": []}
    if mobilisation.campagne_id is None:
        return resultat
    deja = set(mobilisation.equipes.values_list("members__id", flat=True))
    cibles = sorted(mobilisation.campagne.cibles.select_related("utilisateur"),
                    key=lambda c: ((c.utilisateur.last_name or "").lower(), (c.utilisateur.first_name or "").lower()))
    for cible in cibles:  # noms chiffrés : tri en Python
        u = cible.utilisateur
        ligne = {
            "utilisateur": str(u.id),
            "nom": f"{u.first_name or ''} {u.last_name or ''}".strip() or u.username,
            "creneaux_declares": cible.creneaux_declares,
            "date_reponse": cible.date_reponse,
            "dans_une_equipe": u.id in deja,
        }
        if cible.etat == EtatCible.A_REPONDU:
            resultat["disponibles" if cible.creneaux_declares else "indisponibles"].append(ligne)
        else:
            resultat["sans_reponse"].append(ligne)
    return resultat


def avertir_indisponibles(mobilisation, membres) -> str:
    """Un avertissement, pas un refus : la personne a pu se raviser de vive voix."""
    noms = [p["nom"] for p in presents(mobilisation)["indisponibles"] if p["utilisateur"] in membres]
    if not noms:
        return ""
    return (f"{', '.join(noms)} : réponse « indisponible » à l'appel. "
            "Vérifiez avant de valider la mobilisation.")


# ── 3. Équipes et matériel ──────────────────────────────────────────────────────────────────

def _modifiable(mobilisation):
    from .models import StatutMobilisation
    if mobilisation.statut not in (StatutMobilisation.PREPARATION, StatutMobilisation.PROPOSEE,
                                   StatutMobilisation.ACCEPTEE):
        raise RefusMobilisation("La mobilisation est déjà engagée ou close : sa composition ne change plus.")


def _deja_en_mission(mobilisation, utilisateurs, sauf=None):
    """Les personnes déjà dans une autre équipe de mission de la mobilisation."""
    from .models import User
    autres = mobilisation.equipes.all()
    if sauf is not None:
        autres = autres.exclude(pk=sauf.pk)
    pris = set(User.objects.filter(teams__in=autres, pk__in=[u.pk for u in utilisateurs]).values_list("pk", flat=True))
    return [u for u in utilisateurs if u.pk in pris]


def _noms(utilisateurs) -> str:
    return ", ".join(f"{u.first_name} {u.last_name}".strip() or u.email for u in utilisateurs)


@transaction.atomic
def composer_equipe(mobilisation, *, nom, membres, chef=None, depuis=None, nature="TERRAIN"):
    """Une équipe de mission (16/12/2026) : composée pour cette mobilisation, sans toucher aux
    équipes permanentes de l'association. `depuis` : l'équipe permanente dont on est parti
    (nom et couleur par défaut) ; ses membres ont été proposés, le bureau a ajusté la liste.

    Une personne n'est que dans une équipe de mission par mobilisation."""
    from .models import ContactInstitution, NatureEquipeMission, Team
    _modifiable(mobilisation)
    if nature not in NatureEquipeMission.values:
        raise RefusMobilisation("Terrain ou poste de commandement ?")
    nom = (nom or (depuis.name if depuis else "")).strip()
    if not nom:
        raise RefusMobilisation("Nommez l'équipe.")
    membres = list({u.pk: u for u in membres}.values())
    if chef is not None and chef.pk not in {u.pk for u in membres}:
        membres.append(chef)
    if not membres:
        raise RefusMobilisation("Choisissez au moins une personne.")
    actifs = set(ContactInstitution.objects.filter(institution=mobilisation.institution, actif=True,
                                                   utilisateur__in=membres).values_list("utilisateur_id", flat=True))
    hors = [u for u in membres if u.pk not in actifs]
    if hors:
        raise RefusMobilisation(f"Pas membres de l'association : {_noms(hors)}.")
    pris = _deja_en_mission(mobilisation, membres)
    if pris:
        raise RefusMobilisation(f"Déjà dans une autre équipe de cette mobilisation : {_noms(pris)}.")
    equipe = Team.objects.create(
        name=nom[:100], institution=mobilisation.institution, mobilisation=mobilisation, leader=chef, nature_mission=nature,
        color=depuis.color if depuis else "#3b82f6",
        description=f"Équipe de mission — {mobilisation.crise.name}"[:500],
        environment=mobilisation.environment,
    )
    equipe.members.set(membres)
    if depuis is not None:
        equipe.competences.set(depuis.competences.all())
    mobilisation.equipes.add(equipe)
    _synchroniser_implication(mobilisation)
    return equipe


def ajouter_equipe(mobilisation, equipe, chef=None):
    """Une équipe de l'association part en mission ; `chef` en devient le chef.

    Une équipe permanente ne part pas telle quelle : on en fait une équipe de mission (mêmes
    membres), et c'est elle qui est rendue. L'équipe permanente ne change pas."""
    if mobilisation.institution_id not in (equipe.institution_id, equipe.institution_delegataire_id):
        raise RefusMobilisation("Seules les équipes de l'association peuvent être mobilisées.")
    if equipe.mobilisation_id != mobilisation.id:
        if equipe.mobilisation_id is not None:
            raise RefusMobilisation("Cette équipe a été composée pour une autre mobilisation.")
        return composer_equipe(mobilisation, nom=equipe.name, membres=list(equipe.members.all()), chef=chef,
                               depuis=equipe)
    _modifiable(mobilisation)
    if chef is not None:
        if not equipe.members.filter(pk=chef.pk).exists():
            pris = _deja_en_mission(mobilisation, [chef], sauf=equipe)
            if pris:
                raise RefusMobilisation(f"Déjà dans une autre équipe de cette mobilisation : {_noms(pris)}.")
            equipe.members.add(chef)
        equipe.leader = chef
        equipe.save(update_fields=["leader"])
    mobilisation.equipes.add(equipe)
    _synchroniser_implication(mobilisation)
    return equipe


@transaction.atomic
def deplacer_membre(mobilisation, utilisateur, vers):
    """Une personne change d'équipe de mission, même partie (16/12/2026) : le chef d'agrès
    appelé au PC, un renfort d'une équipe à l'autre. Elle quitte toutes les autres équipes de
    la mobilisation : une personne, une équipe. Son ordre de départ (la crise) ne change pas."""
    from .models import StatutMobilisation
    if mobilisation.statut in (StatutMobilisation.ANNULEE, StatutMobilisation.DEMOBILISEE):
        raise RefusMobilisation("La mobilisation est close.")
    if not mobilisation.equipes.filter(pk=vers.pk).exists():
        raise RefusMobilisation("Choisissez une équipe de la mobilisation.")
    depart = list(mobilisation.equipes.filter(members=utilisateur).exclude(pk=vers.pk))
    if not depart and not vers.members.filter(pk=utilisateur.pk).exists():
        raise RefusMobilisation("Cette personne n'est dans aucune équipe de la mobilisation.")
    for e in depart:
        e.members.remove(utilisateur)
        if e.leader_id == utilisateur.pk:
            e.leader = None
            e.save(update_fields=["leader"])
    vers.members.add(utilisateur)
    if mobilisation.statut == StatutMobilisation.ENGAGEE:
        vers.assigned_crises.add(mobilisation.crise)
    return vers


def retirer_equipe(mobilisation, equipe):
    from .stocks_logistique import liberer
    _modifiable(mobilisation)
    for ligne in mobilisation.materiel.filter(equipe=equipe):
        if ligne.reservation_id and ligne.reservation.statut == "ACTIVE":
            liberer(ligne.reservation)
        ligne.delete()
    mobilisation.equipes.remove(equipe)
    mobilisation.appareils.filter(equipe=equipe).delete()
    mobilisation.vehicules.filter(equipe=equipe).delete()
    if equipe.mobilisation_id == mobilisation.id:
        equipe.delete()            # jamais partie : elle n'a pas d'histoire à garder
    _synchroniser_implication(mobilisation)


def _archiver(equipes):
    """Une équipe de mission qui a fini : désactivée, gardée pour l'historique."""
    for e in equipes:
        if e.mobilisation_id and e.actif:
            e.actif = False
            e.save(update_fields=["actif"])


def ajouter_materiel(mobilisation, *, article, depot, quantite, equipe=None, auteur=None):
    """Réserve dans le stock. `equipe` : matériel lié à cette équipe (elle doit être mobilisée)."""
    from .models import MaterielMobilise
    from .stocks_logistique import ErreurStock, reserver

    _modifiable(mobilisation)
    if article.institution_id != mobilisation.institution_id or depot.institution_id != mobilisation.institution_id:
        raise RefusMobilisation("Ce matériel n'est pas dans le stock de l'association.")
    if equipe is not None and not mobilisation.equipes.filter(pk=equipe.pk).exists():
        raise RefusMobilisation("Liez le matériel à une équipe de la mobilisation.")
    try:
        reservation = reserver(article=article, depot=depot, quantite=quantite, auteur=auteur, equipe=equipe,
                               pour=f"Mobilisation — {mobilisation.crise.name}")
    except ErreurStock as erreur:
        raise RefusMobilisation(str(erreur)) from erreur
    ligne = MaterielMobilise.objects.create(
        mobilisation=mobilisation, article=article, depot=depot, quantite=reservation.quantite,
        equipe=equipe, reservation=reservation, environment=mobilisation.environment,
    )
    _synchroniser_implication(mobilisation)
    return ligne


def retirer_materiel(ligne):
    from .stocks_logistique import liberer
    _modifiable(ligne.mobilisation)
    if ligne.reservation_id and ligne.reservation.statut == "ACTIVE":
        liberer(ligne.reservation)
    mobilisation = ligne.mobilisation
    ligne.delete()
    _synchroniser_implication(mobilisation)


def ajouter_vehicule(mobilisation, vehicule, equipe):
    """Un véhicule du parc part avec une équipe. Rend (ligne, équipage manquant).

    L'équipage manquant est SIGNALÉ, pas bloquant : le bureau sait peut-être qu'un titre est en
    cours de saisie. Un véhicule déjà parti avec une autre mobilisation, en revanche, ne peut
    pas être à deux endroits."""
    from .models import GraviteAnomalie, StatutAnomalie, StatutMobilisation, VehiculeMobilise
    from .prevision_dispositifs import equipage_manquant

    _modifiable(mobilisation)
    if vehicule.institution_id != mobilisation.institution_id or not vehicule.actif:
        raise RefusMobilisation("Ce véhicule n'est pas dans le parc de l'association.")
    if not mobilisation.equipes.filter(pk=equipe.pk).exists():
        raise RefusMobilisation("Liez le véhicule à une équipe de la mobilisation.")
    ailleurs = VehiculeMobilise.objects.filter(vehicule=vehicule, rendu_le__isnull=True).exclude(
        mobilisation__statut__in=[StatutMobilisation.ANNULEE, StatutMobilisation.DEMOBILISEE])
    if ailleurs.exists():
        raise RefusMobilisation(f"{vehicule.indicatif} est déjà prévu sur une mobilisation.")
    if vehicule.anomalies.filter(gravite=GraviteAnomalie.BLOQUANTE).exclude(statut=StatutAnomalie.RESOLUE).exists():
        raise RefusMobilisation(f"{vehicule.indicatif} a une anomalie bloquante non résolue : départ interdit.")
    ligne = VehiculeMobilise.objects.create(mobilisation=mobilisation, vehicule=vehicule, equipe=equipe,
                                            environment=mobilisation.environment)
    _synchroniser_implication(mobilisation)
    membres = list(equipe.members.values_list("id", flat=True))
    return ligne, equipage_manquant(vehicule.modele, membres, mobilisation.environment)


# ── Appareils suivis à l'unité (16/12/2026) ─────────────────────────────────────────────────

def appareils_pris():
    """Les appareils partis et pas encore pointés au retour, toutes mobilisations confondues."""
    from .models import AppareilMobilise, StatutMobilisation
    return set(AppareilMobilise.objects.filter(rendu_le__isnull=True).exclude(
        mobilisation__statut=StatutMobilisation.ANNULEE).values_list("appareil_id", flat=True))


def ajouter_appareil(mobilisation, appareil, equipe=None):
    """Une radio, un DSA, une bouteille : avec UNE équipe de la mobilisation, ou au pool."""
    from .models import AppareilMobilise, EtatAppareilStock
    _modifiable(mobilisation)
    if appareil.institution_id != mobilisation.institution_id:
        raise RefusMobilisation("Cet appareil n'est pas à l'association.")
    if appareil.etat != EtatAppareilStock.EN_SERVICE:
        raise RefusMobilisation(f"{appareil.designation} {appareil.numero} est {appareil.get_etat_display().lower()}.")
    if equipe is not None and not mobilisation.equipes.filter(pk=equipe.pk).exists():
        raise RefusMobilisation("Liez l'appareil à une équipe de la mobilisation.")
    if appareil.id in appareils_pris():
        raise RefusMobilisation(f"{appareil.designation} {appareil.numero} est déjà parti (ou pas encore pointé au retour).".replace("  ", " "))
    ligne = AppareilMobilise.objects.create(mobilisation=mobilisation, appareil=appareil, equipe=equipe,
                                            environment=mobilisation.environment)
    _synchroniser_implication(mobilisation)
    return ligne


def retirer_appareil(ligne):
    _modifiable(ligne.mobilisation)
    mobilisation = ligne.mobilisation
    ligne.delete()
    _synchroniser_implication(mobilisation)


def pointer_appareil(ligne, retour, par=None):
    """Au retour : RENDU (en service), HS (en panne, à réparer) ou MANQUANT (le bureau est prévenu)."""
    from .models import EtatAppareilStock, StatutMobilisation
    if retour not in ("RENDU", "HS", "MANQUANT"):
        raise RefusMobilisation("Rendu, hors service ou manquant ?")
    if ligne.mobilisation.statut not in (StatutMobilisation.ENGAGEE, StatutMobilisation.DEMOBILISEE):
        raise RefusMobilisation("L'appareil n'est pas encore parti.")
    if ligne.rendu_le:
        raise RefusMobilisation("Déjà pointé.")
    ligne.retour, ligne.rendu_le = retour, timezone.now()
    ligne.save(update_fields=["retour", "rendu_le"])
    a = ligne.appareil
    if retour == "HS" and a.etat != EtatAppareilStock.EN_PANNE:
        a.etat = EtatAppareilStock.EN_PANNE
        a.save(update_fields=["etat"])
    return ligne


def appareils(mobilisation) -> list:
    return [{
        "id": str(l.id), "appareil": str(l.appareil_id), "designation": l.appareil.designation, "numero": l.appareil.numero,
        "equipe": str(l.equipe_id) if l.equipe_id else None, "equipe_nom": l.equipe.name if l.equipe_id else None,
        "retour": l.retour, "rendu_le": l.rendu_le,
    } for l in mobilisation.appareils.select_related("appareil", "equipe")]


def retirer_vehicule(ligne):
    _modifiable(ligne.mobilisation)
    mobilisation = ligne.mobilisation
    ligne.delete()
    _synchroniser_implication(mobilisation)


def vehicules(mobilisation) -> list:
    """Les véhicules de la mobilisation, avec ce qui manque à l'équipage de chacun."""
    from .prevision_dispositifs import equipage_manquant

    lignes = []
    for ligne in mobilisation.vehicules.select_related("vehicule__modele", "equipe"):
        membres = list(ligne.equipe.members.values_list("id", flat=True))
        lignes.append({
            "id": str(ligne.id), "vehicule": str(ligne.vehicule_id), "indicatif": ligne.vehicule.indicatif,
            "modele": ligne.vehicule.modele.nom, "equipe": str(ligne.equipe_id), "equipe_nom": ligne.equipe.name,
            "rendu_le": ligne.rendu_le,
            "equipage_manquant": ([] if ligne.rendu_le else
                                  equipage_manquant(ligne.vehicule.modele, membres, mobilisation.environment)),
        })
    return lignes


def resume_materiel(mobilisation) -> list:
    """Le matériel tel que la mairie le lit sur la proposition (ImplicationInstitution.materiel_engage)."""
    lignes = []
    for ligne in mobilisation.materiel.select_related("article", "equipe"):
        lignes.append({
            "designation": ligne.article.designation,
            "quantite": float(ligne.quantite),
            "unite": ligne.article.unite,
            "commentaire": f"lié à l'équipe {ligne.equipe.name}" if ligne.equipe_id else "mis à disposition",
        })
    for ligne in mobilisation.vehicules.select_related("vehicule__modele", "equipe"):
        lignes.append({
            "designation": f"{ligne.vehicule.modele.nom} — {ligne.vehicule.indicatif}",
            "quantite": 1, "unite": "véhicule",
            "commentaire": f"lié à l'équipe {ligne.equipe.name}",
        })
    return lignes


def _synchroniser_implication(mobilisation):
    """La proposition reflète toujours la composition : équipes et matériel."""
    implication = mobilisation.implication
    if implication is None:
        return
    implication.equipes_engagees.set(mobilisation.equipes.all())
    implication.materiel_engage = resume_materiel(mobilisation)
    implication.save(update_fields=["materiel_engage"])


# ── 4. La proposition ──────────────────────────────────────────────────────────────────────

def accord_reutilisable(implication) -> bool:
    """L'accord des communes donné pour une mobilisation finie depuis : il vaut pour la relève
    (31/12/2026 ; jusque-là, une association rentrée ne pouvait plus revenir sur la crise)."""
    from .models import STATUTS_MOBILISATION_OUVERTS, StatutImplication
    precedente = getattr(implication, "mobilisation", None)
    return (implication.actif and implication.statut == StatutImplication.VALIDEE
            and precedente is not None and precedente.statut not in STATUTS_MOBILISATION_OUVERTS)


def _accord_utilisable(implication) -> bool:
    """Au moins une commune accepte l'association pour l'un des besoins qu'elle propose."""
    from . import accords_communes
    from .models import StatutImplication
    if implication.statut != StatutImplication.VALIDEE:
        return False
    if accords_communes.toute_la_crise(implication):
        return accords_communes.themes_acceptes(implication, "*") != set()
    return any(accords_communes.themes_acceptes(implication, c) != set() for c in implication.communes or [])


def rattacher_proposition(mobilisation, implication):
    from .models import Mobilisation, StatutMobilisation
    # La relève reprend l'accord : la mobilisation finie le lui laisse.
    Mobilisation.objects.filter(implication=implication).exclude(pk=mobilisation.pk).update(implication=None)
    mobilisation.implication = implication
    mobilisation.statut = (StatutMobilisation.ACCEPTEE if _accord_utilisable(implication)
                           else StatutMobilisation.PROPOSEE)
    mobilisation.save(update_fields=["implication", "statut"])
    _synchroniser_implication(mobilisation)


def doit_attendre_le_bureau(implication) -> bool:
    """Une implication issue d'une mobilisation n'engage ses équipes qu'à la validation du
    bureau : l'accord d'une commune ne fait pas partir les bénévoles."""
    from .models import StatutMobilisation
    try:
        mobilisation = implication.mobilisation
    except Exception:  # noqa: BLE001 -- RelatedObjectDoesNotExist : pas de mobilisation
        return False
    return mobilisation is not None and mobilisation.statut != StatutMobilisation.ENGAGEE


def apres_decision(request, implication, acceptees):
    """Une commune a répondu : la mobilisation proposée passe « acceptée », le bureau est prévenu."""
    from .accords_communes import lisible
    from .models import StatutMobilisation
    from .notifications_application import prevenir

    try:
        mobilisation = implication.mobilisation
    except Exception:  # noqa: BLE001
        return
    if mobilisation is None:
        return
    if mobilisation.statut == StatutMobilisation.ACCEPTEE and implication.statut != "VALIDEE":
        # Plus aucune commune n'accepte l'aide : la mobilisation attend de nouveau une réponse,
        # le bureau ne peut plus faire partir ses équipes.
        mobilisation.statut = StatutMobilisation.PROPOSEE
        mobilisation.save(update_fields=["statut"])
        for membre in bureau(mobilisation.institution):
            prevenir(membre, f"Accord retiré — {mobilisation.crise.name}",
                     "Plus aucune commune n'accepte votre aide pour l'instant : la mobilisation ne peut pas "
                     "être validée tant qu'une commune ne l'a pas acceptée de nouveau.",
                     lien=f"/admin/mobilisations/{mobilisation.id}", institution=mobilisation.institution,
                     crise=mobilisation.crise)
        return
    if not acceptees:
        return
    if mobilisation.statut == StatutMobilisation.PROPOSEE and _accord_utilisable(implication):
        mobilisation.statut = StatutMobilisation.ACCEPTEE
        mobilisation.save(update_fields=["statut"])
    if mobilisation.statut not in (StatutMobilisation.ACCEPTEE, StatutMobilisation.ENGAGEE):
        return
    details = []
    for reglage in lisible(implication):
        if reglage["commune"] not in acceptees:
            continue
        themes = ", ".join(t["nom"] for t in reglage["themes"]) or "tous vos thèmes"
        secteur = f", secteur {reglage['zone']['nom']}" if reglage.get("zone") else ""
        details.append(f"{reglage['commune_nom']} : {themes}{secteur}")
    corps = ("Votre aide est acceptée — " + " ; ".join(details) + "." if details else "Votre aide est acceptée.")
    if mobilisation.statut == StatutMobilisation.ACCEPTEE:
        corps += " Validez la mobilisation pour envoyer les ordres de départ."
    for membre in bureau(mobilisation.institution):
        prevenir(membre, f"Mobilisation acceptée — {mobilisation.crise.name}", corps,
                 lien=f"/admin/mobilisations/{mobilisation.id}", institution=mobilisation.institution,
                 crise=mobilisation.crise)


# ── 5. Validation par le bureau : l'ordre de départ ─────────────────────────────────────────

def _membres(mobilisation):
    from .models import User
    return User.objects.filter(teams__in=mobilisation.equipes.all(), is_active=True).distinct()


@transaction.atomic
def valider(request, mobilisation, *, point=None, lieu=""):
    """Le bureau valide : la mobilisation part. Rend un bilan."""
    from .models import (
        DemandeMobilisation, StatutMobilisation, TypeDemandeMobilisation,
    )
    from . import stocks
    from .models import StatutReservationStock, TypeMouvementStock
    from .notifications_application import prevenir
    from .stocks_logistique import ErreurStock
    from .views import affecter_competences_aux_crises, rebrasser

    _verrouiller(mobilisation)
    if mobilisation.statut != StatutMobilisation.ACCEPTEE:
        raise RefusMobilisation("La mobilisation se valide une fois l'aide acceptée par au moins une commune.")
    # L'accord se relit au moment de partir : une commune a pu le retirer depuis.
    from .models import ImplicationInstitution
    implication = ImplicationInstitution.objects.filter(pk=mobilisation.implication_id).first()
    if implication is None or not implication.actif or implication.statut != "VALIDEE":
        raise RefusMobilisation("Plus aucune commune n'accepte votre aide : la mobilisation ne part pas "
                                "tant qu'une commune ne l'a pas acceptée de nouveau.")
    if not mobilisation.equipes.exists():
        raise RefusMobilisation("Composez au moins une équipe avant de valider.")
    if point is not None and point.crise_id != mobilisation.crise_id:
        raise RefusMobilisation("Le point de rendez-vous doit appartenir à la crise.")
    crise = mobilisation.crise

    # 1. Les équipes entrent dans la crise, avec leurs spécialités.
    for equipe in mobilisation.equipes.all():
        equipe.assigned_crises.add(crise)
        # Spécialités closes à un retour précédent (_rendre_les_dossiers).
        equipe.affectations.filter(crise=crise, active=False, date_fin__isnull=False).update(active=True, date_fin=None)
        affecter_competences_aux_crises(equipe, request)

    # 2. Le matériel réservé sort du stock.
    for ligne in mobilisation.materiel.select_related("reservation", "article", "depot"):
        reservation = ligne.reservation if ligne.reservation_id else None
        try:
            stocks.enregistrer(article=ligne.article, depot=ligne.depot, type_mouvement=TypeMouvementStock.SORTIE,
                               quantite=ligne.quantite, auteur=request.user, crise=crise, equipe=ligne.equipe,
                               tiers=mobilisation.institution.nom[:200],
                               motif=f"Mobilisation — {crise.name}", reservation=reservation)
        except ErreurStock as erreur:
            raise RefusMobilisation(str(erreur)) from erreur
        if reservation is not None and reservation.statut == StatutReservationStock.ACTIVE:
            reservation.statut, reservation.date_fin = StatutReservationStock.SERVIE, timezone.now()
            reservation.save(update_fields=["statut", "date_fin"])
        ligne.sorti_le = timezone.now()
        ligne.save(update_fields=["sorti_le"])

    # 2 bis. Les véhicules du parc passent « engagés » jusqu'au retour.
    from .models import IndisponibiliteVehicule, MotifIndisponibiliteVehicule
    for ligne in mobilisation.vehicules.select_related("vehicule"):
        IndisponibiliteVehicule.objects.create(
            vehicule=ligne.vehicule, debut=timezone.now(), motif=MotifIndisponibiliteVehicule.ENGAGE,
            commentaire=f"{crise.name} — équipe {ligne.equipe.name}"[:255], mobilisation=mobilisation,
            cree_par=request.user, environment=mobilisation.environment,
        )

    # 3. Un ordre de départ par bénévole.
    mobilisation.point_rendez_vous = point
    mobilisation.lieu_rendez_vous = (lieu or "").strip()[:255]
    type_demande = (TypeDemandeMobilisation.SE_RENDRE_A if (point or mobilisation.lieu_rendez_vous)
                    else TypeDemandeMobilisation.MISE_A_DISPOSITION)
    import secrets
    ordres = 0
    attestations = []
    for membre in _membres(mobilisation):
        demande = DemandeMobilisation.objects.create(
            crise=crise, institution_emettrice=mobilisation.institution, emetteur=request.user,
            cible_utilisateur=membre, type_demande=type_demande, point_operationnel=point,
            lieu_texte=mobilisation.lieu_rendez_vous,
            motif=f"Mobilisation de {mobilisation.institution.nom} sur « {crise.name} »",
            jeton_verification=secrets.token_urlsafe(32), environment=mobilisation.environment,
        )
        ordres += 1
        ou = (point.nom if point else mobilisation.lieu_rendez_vous) or "à disposition de la collectivité"
        prevenir(membre, f"Ordre de départ — {crise.name}",
                 f"{mobilisation.institution.nom} vous mobilise. Rendez-vous : {ou}. Votre attestation "
                 f"vous parvient par mail.", urgent=True, lien="/terrain/qr",
                 institution=mobilisation.institution, crise=crise)
        attestations.append(str(demande.pk))
    if attestations:
        transaction.on_commit(lambda: _confier_attestations(request, attestations))

    mobilisation.statut = StatutMobilisation.ENGAGEE
    mobilisation.validee_par, mobilisation.validee_le = request.user, timezone.now()
    mobilisation.save(update_fields=["statut", "validee_par", "validee_le", "point_rendez_vous", "lieu_rendez_vous"])

    # 4. Les équipes apparaissent en suggestion sur les dossiers.
    suggestions = rebrasser(crise)
    sans_competence = [e.name for e in mobilisation.equipes.all() if not e.competences.exists()]

    # 5. Les collectivités qui l'ont acceptée sont prévenues.
    _prevenir_collectivites(mobilisation)
    return {"equipes": mobilisation.equipes.count(), "ordres": ordres,
            "materiel": mobilisation.materiel.count(), "vehicules": mobilisation.vehicules.count(),
            "suggestions": suggestions, "equipes_sans_competence": sans_competence}


def _confier_attestations(request, demande_ids):
    """Les attestations partent en tâche de fond : un PDF et un courriel par bénévole, c'est trop
    long pour la réponse à celui qui valide. File de tâches injoignable : envoi sur place."""
    auteur = getattr(getattr(request, "user", None), "pk", None)
    try:
        from .tasks import envoyer_attestations_mobilisation_task
        # Sans nouvelle tentative : une file injoignable se sait tout de suite.
        envoyer_attestations_mobilisation_task.apply_async(
            args=[list(demande_ids), str(auteur) if auteur else None], retry=False)
    except Exception:  # noqa: BLE001
        logger.warning("File de tâches indisponible : attestations de mobilisation envoyées sur place", exc_info=True)
        envoyer_attestations(demande_ids, request=request)


class _RequeteDeTache:
    """Ce que la main courante lit d'une requête, pour un envoi fait hors requête au nom de
    celui qui a validé."""

    def __init__(self, utilisateur, environment):
        from django.contrib.auth.models import AnonymousUser
        self.user = utilisateur or AnonymousUser()
        self.META = {"HTTP_X_ENVIRONMENT": environment} if environment else {}


def _attestation_partie(demande) -> bool:
    from .models import AuditLog
    return AuditLog.objects.filter(objet_type="DemandeMobilisation", objet_id=demande.pk,
                                   action__code="ENVOI_EMAIL", succes=True).exists()


def envoyer_attestations(demande_ids, auteur_id=None, request=None) -> dict:
    """Envoie l'attestation de chaque ordre de départ. Rejouable : une attestation déjà partie
    (tracée à la main courante sur l'ordre) ne repart pas. Rend {envoyees, echecs: [ids]}."""
    from .audit import audit_log
    from .models import DemandeMobilisation, User

    auteur = User.objects.filter(pk=auteur_id).first() if auteur_id else None
    envoyees, echecs = 0, []
    for demande in DemandeMobilisation.objects.filter(pk__in=list(demande_ids)) \
            .select_related("crise", "institution_emettrice", "cible_utilisateur", "point_operationnel"):
        if _attestation_partie(demande):
            continue
        requete = request or _RequeteDeTache(auteur, demande.environment)
        resultat = _envoyer_attestation(requete, demande)
        if resultat is False:
            echecs.append(str(demande.pk))
        elif resultat:
            envoyees += 1
            audit_log(request=requete, action_code="ENVOI_EMAIL", objet_type="DemandeMobilisation",
                      objet_id=demande.pk, crise=demande.crise, institution=demande.institution_emettrice,
                      commentaire="Attestation de mobilisation envoyée avec l'ordre de départ")
    return {"envoyees": envoyees, "echecs": echecs}


def _envoyer_attestation(request, demande):
    """L'attestation PDF par mail ; un échec n'annule pas l'ordre (il est dans l'appli). Rend
    vrai si elle est partie, faux si l'envoi a échoué, None s'il n'y a pas d'adresse."""
    from django.conf import settings

    from .attestation_mobilisation import email_cible, generer_pdf_demande_mobilisation
    from .audit import send_mail_with_attachment_logged

    destinataire = email_cible(demande)
    if not destinataire:
        return None
    lieu = (demande.point_operationnel.nom if demande.point_operationnel_id else demande.lieu_texte) or ""
    rendez_vous = f"Rendez-vous : {lieu}.\n\n" if lieu else ""
    try:
        pdf = generer_pdf_demande_mobilisation(demande, settings.SERVER_URL)
        send_mail_with_attachment_logged(
            request, subject=f"Ordre de départ — {demande.crise.name}",
            message=(f"Bonjour,\n\n{demande.institution_emettrice.nom} vous mobilise sur la crise "
                     f"« {demande.crise.name} ». Votre attestation est jointe.\n\n{rendez_vous}"
                     f"Cordialement,\n{demande.institution_emettrice.nom}"),
            from_email=None, recipient_list=[destinataire],
            attachment_filename="ordre_de_depart.pdf", attachment_content=pdf,
            attachment_mimetype="application/pdf",
        )
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Attestation de mobilisation non envoyée (%s)", demande.pk)
        return False


def _contacts_des_collectivites(mobilisation) -> list:
    """Les contacts des collectivités chez qui l'association est acceptée ; acceptée sur toute la
    crise, ceux des collectivités publiques qui y sont engagées. Une ligne par personne."""
    from .models import ContactInstitution, Institution
    from .role_crise import _publique

    implication = mobilisation.implication
    if implication is None:
        return []
    institutions = Institution.objects.filter(
        implications_crises__crise=mobilisation.crise, implications_crises__actif=True,
        implications_crises__statut="VALIDEE", implications_crises__renfort=False,
    ).exclude(pk=mobilisation.institution_id).select_related("type").distinct()
    communes = set(implication.communes or [])
    if communes:
        institutions = institutions.filter(commune_code__in=communes)
    contacts = {}
    for contact in ContactInstitution.objects.filter(
            institution__in=[i for i in institutions if _publique(i)], actif=True, utilisateur__is_active=True,
    ).select_related("utilisateur", "institution"):
        contacts.setdefault(contact.utilisateur_id, contact)
    return list(contacts.values())


def _prevenir_collectivites(mobilisation):
    from .notifications_application import prevenir

    equipes = mobilisation.equipes.count()
    materiel = mobilisation.materiel.count()
    texte = (f"{mobilisation.institution.nom} est en route : {equipes} équipe(s)"
             + (f", {materiel} ligne(s) de matériel" if materiel else "") + ". Elles sont dans vos moyens mis à disposition.")
    for contact in _contacts_des_collectivites(mobilisation):
        prevenir(contact.utilisateur, f"Renfort en route — {mobilisation.crise.name}", texte,
                 lien="/admin/cellule-crise", institution=contact.institution, crise=mobilisation.crise)


# ── 6. Le pool : ce que la collectivité en fait ─────────────────────────────────────────────

def rattacher(mobilisation, equipe, accueil):
    """L'équipe de l'association rejoint en renfort une équipe de la collectivité ; son chef et
    son institution restent les siens (décision de Sylvain du 15/12/2026)."""
    from .models import StatutMobilisation
    if mobilisation.statut != StatutMobilisation.ENGAGEE:
        raise RefusMobilisation("Seule une mobilisation engagée est dans vos moyens.")
    if not mobilisation.equipes.filter(pk=equipe.pk).exists():
        raise RefusMobilisation("Cette équipe ne fait pas partie de la mobilisation.")
    if accueil.pk == equipe.pk or accueil.equipe_parente_id == equipe.pk:
        raise RefusMobilisation("Une équipe ne se rattache pas à elle-même.")
    equipe.equipe_parente = accueil
    equipe.save(update_fields=["equipe_parente"])
    accueil.assigned_crises.add(mobilisation.crise)


def detacher(mobilisation, equipe):
    if not mobilisation.equipes.filter(pk=equipe.pk).exists():
        raise RefusMobilisation("Cette équipe ne fait pas partie de la mobilisation.")
    if equipe.equipe_parente_id and equipe.equipe_parente.institution_id != mobilisation.institution_id:
        equipe.equipe_parente = None
        equipe.save(update_fields=["equipe_parente"])


def affecter_materiel(ligne, *, equipe=None, point=None):
    from .models import StatutMobilisation
    if ligne.lie_a_une_equipe:
        raise RefusMobilisation("Ce matériel est lié à son équipe : seuls ses membres l'utilisent, il la suit.")
    if ligne.mobilisation.statut != StatutMobilisation.ENGAGEE:
        raise RefusMobilisation("Seule une mobilisation engagée est dans vos moyens.")
    crise_id = ligne.mobilisation.crise_id
    if point is not None and point.crise_id != crise_id:
        raise RefusMobilisation("Ce point n'est pas sur la crise.")
    if equipe is not None and not equipe.assigned_crises.filter(pk=crise_id).exists():
        raise RefusMobilisation("Cette équipe n'intervient pas sur la crise.")
    ligne.affecte_equipe, ligne.affecte_point = equipe, point
    ligne.save(update_fields=["affecte_equipe", "affecte_point"])


def pool(mobilisations) -> list:
    """Les moyens mis à disposition, tels que la collectivité les voit."""
    resultat = []
    for m in mobilisations:
        materiel = list(m.materiel.select_related("article", "equipe", "affecte_equipe", "affecte_point"))
        vehicules_engages = list(m.vehicules.filter(rendu_le__isnull=True).select_related("vehicule__modele"))
        equipes = []
        appareils_ = list(m.appareils.filter(rendu_le__isnull=True).select_related("appareil"))
        for e in m.equipes.select_related("leader", "equipe_parente", "mission_active").prefetch_related("competences"):
            equipes.append({
                "nature": e.nature_mission or "TERRAIN",
                "appareils": [f"{a.appareil.designation} {a.appareil.numero}".strip() for a in appareils_ if a.equipe_id == e.id],
                "id": str(e.id), "nom": e.name,
                "chef": (f"{e.leader.first_name} {e.leader.last_name}".strip() if e.leader_id else None),
                "effectif": e.members.count(),
                "membres": [str(u) for u in e.members.values_list("id", flat=True)],
                "competences": [c.nom for c in e.competences.all()],
                "accueil": ({"id": str(e.equipe_parente_id), "nom": e.equipe_parente.name}
                            if e.equipe_parente_id and e.equipe_parente.institution_id != m.institution_id else None),
                "mission": getattr(e.mission_active, "titre", None) if e.mission_active_id else None,
                "materiel": [_ligne(l) for l in materiel if l.equipe_id == e.id],
                "vehicules": [{"indicatif": v.vehicule.indicatif, "modele": v.vehicule.modele.nom}
                              for v in vehicules_engages if v.equipe_id == e.id],
            })
        resultat.append({
            "id": str(m.id), "association": m.institution.nom, "statut": m.statut,
            "validee_le": m.validee_le, "equipes": equipes,
            "materiel_disponible": [_ligne(l) for l in materiel if l.equipe_id is None],
        })
    return resultat


def _ligne(l) -> dict:
    return {
        "id": str(l.id), "designation": l.article.designation, "quantite": float(l.quantite),
        "unite": l.article.unite, "lie_a_equipe": l.equipe_id is not None,
        "affecte_equipe": ({"id": str(l.affecte_equipe_id), "nom": l.affecte_equipe.name} if l.affecte_equipe_id else None),
        "affecte_point": ({"id": str(l.affecte_point_id), "nom": l.affecte_point.nom} if l.affecte_point_id else None),
    }


# ── 7. Le retour ────────────────────────────────────────────────────────────────────────────

def dossiers_rendus(institutions):
    """Les dossiers gardés au nom d'une équipe de ces associations qui est rentrée de mission :
    ils restent dans l'historique, l'équipe n'en lit plus les coordonnées (31/12/2026)."""
    from django.db.models import Q
    from .models import Dossier, Mobilisation, StatutMobilisation, Team

    filtre = Q(pk__in=[])
    for institution, crise in set(Mobilisation.objects.filter(
            institution_id__in=list(institutions),
            statut__in=[StatutMobilisation.ENGAGEE, StatutMobilisation.DEMOBILISEE],
    ).values_list("institution_id", "crise_id")):
        filtre |= Q(crise_id=crise, equipe__in=Team.objects.filter(institution_id=institution)
                    .exclude(assigned_crises=crise))
    return Dossier._base_manager.filter(filtre)


def dossiers_rendus_pour(utilisateur, institutions):
    """Parmi les dossiers rendus, ceux que cette personne ne lit plus : le bureau de l'association
    garde les siens, pour ses bilans."""
    from .models import ContactInstitution
    gardees = set(ContactInstitution.objects.filter(utilisateur=utilisateur, actif=True, membre_bureau=True)
                  .values_list("institution_id", flat=True))
    return dossiers_rendus(set(institutions) - gardees - {None})


def equipe_rentree(dossier) -> bool:
    """L'équipe de ce dossier est-elle rentrée de sa mobilisation ?"""
    if not (dossier.equipe_id and dossier.crise_id and dossier.equipe.institution_id):
        return False
    return dossiers_rendus([dossier.equipe.institution_id]).filter(pk=dossier.pk).exists()


def _rendre_les_dossiers(request, mobilisation, equipe) -> list:
    """Les dossiers ouverts de l'équipe qui rentre redeviennent à affecter ; elle quitte leur suivi
    et sa mission. Rend les dossiers rendus. L'équipe est déjà détachée de la crise."""
    from .models import AffectationCompetence, Dossier, DossierHistorique, DossierParticipant, Mission, Team
    from .affectation_dossiers import STATUTS_DOSSIER_EN_ATTENTE

    crise, maintenant = mobilisation.crise, timezone.now()
    rendus = []
    for dossier in Dossier.objects.select_related("demande", "information", "mission").filter(
            crise=crise, equipe=equipe,
            statut__in=[Dossier.Statut.NOUVEAU, Dossier.Statut.AFFECTE, Dossier.Statut.EN_COURS]):
        dossier.equipe = None
        dossier.statut = Dossier.Statut.EN_ATTENTE_AFFECTATION
        dossier.save(update_fields=["equipe", "statut"])
        DossierHistorique.objects.create(
            dossier=dossier, auteur=request.user, environment=dossier.environment,
            evenement=f"Équipe {equipe.name} démobilisée : dossier à affecter de nouveau"[:255])
        rendus.append(dossier)
    equipe.assigned_requests.remove(*[d.demande_id for d in rendus if d.demande_id])
    equipe.assigned_informations.remove(*[d.information_id for d in rendus if d.information_id])
    # Elle n'est plus proposée sur la crise : ni ses spécialités, ni une suggestion en attente.
    AffectationCompetence.objects.filter(crise=crise, equipe=equipe, active=True).update(active=False, date_fin=maintenant)
    for dossier in Dossier.objects.filter(crise=crise, equipe=equipe,
                                          statut__in=[*STATUTS_DOSSIER_EN_ATTENTE, Dossier.Statut.EN_ATTENTE_MOYENS]):
        dossier.equipe = None
        dossier.save(update_fields=["equipe"])

    # Ses membres quittent le suivi des dossiers de la crise, sauf par une autre équipe restée.
    membres = set(equipe.members.values_list("id", flat=True)) | ({equipe.leader_id} - {None})
    for membre in membres:
        restees = Team.objects.filter(members=membre, assigned_crises=crise).exclude(pk=equipe.pk)
        DossierParticipant.objects.filter(
            dossier__crise=crise, utilisateur_id=membre, role=DossierParticipant.Role.EQUIPE,
        ).exclude(dossier__equipe__in=restees).delete()

    ouvertes = {d.mission_id for d in rendus if d.mission_id}
    for mission in Mission.objects.filter(crise=crise, equipes=equipe).exclude(statut=Mission.Statut.TERMINEE):
        seule = not mission.equipes.exclude(pk=equipe.pk).exists()
        if seule and mission.pk not in ouvertes and not mission.activations_point_eau.exists():
            mission.statut, mission.date_cloture = Mission.Statut.TERMINEE, maintenant
            mission.save(update_fields=["statut", "date_cloture"])
            continue
        # Du travail y reste : la mission attend une autre équipe.
        mission.equipes.remove(equipe)
        if seule and mission.statut != Mission.Statut.EN_PREPARATION:
            mission.statut = Mission.Statut.EN_PREPARATION
            mission.save(update_fields=["statut"])
    if equipe.mission_active_id:
        equipe.mission_active = None
        equipe.save(update_fields=["mission_active"])
    return rendus


def _phrase_dossiers(dossiers, suite) -> str:
    """« 2 dossiers ouverts … : 2026-1, 2026-2. » : des numéros, rien sur les habitants."""
    if not dossiers:
        return ""
    numeros = [d.numero for d in dossiers]
    liste = ", ".join(numeros[:10]) + (f" et {len(numeros) - 10} autres" if len(numeros) > 10 else "")
    return f" {len(numeros)} {'dossiers ouverts' if len(numeros) > 1 else 'dossier ouvert'} {suite} : {liste}."


def _prevenir_du_retour(mobilisation, equipes, rendus, auteur_id):
    """Bureau, collectivités, chefs et membres : un message par personne, selon ce qui la regarde.
    `equipes` : [(équipe, chef, membres)] ; `rendus` : dossiers rendus par équipe."""
    from .notifications_application import prevenir, titre_de_crise

    crise, institution = mobilisation.crise, mobilisation.institution
    deja = {auteur_id}
    tous = [d for liste in rendus.values() for d in liste]
    noms = ", ".join(e.name for e, _chef, _membres in equipes)
    retour = f"{'Équipes rentrées' if len(equipes) > 1 else 'Équipe rentrée'} : {noms}."

    def dire(personne, titre, corps, lien, structure):
        if personne is None or personne.pk in deja or not personne.is_active:
            return
        deja.add(personne.pk)
        prevenir(personne, titre_de_crise(titre, crise), corps, lien=lien, institution=structure, crise=crise,
                 environment=mobilisation.environment)

    for membre in bureau(institution):
        dire(membre, f"Retour de mission — {crise.name}",
             retour + _phrase_dossiers(tous, "rendus à la collectivité" if len(tous) > 1 else "rendu à la collectivité"),
             f"/admin/mobilisations/{mobilisation.id}", institution)
    for contact in _contacts_des_collectivites(mobilisation):
        commune = contact.institution.commune_code
        siens = [d for d in tous if not commune or (_commune_du_dossier(d) or commune) == commune]
        dire(contact.utilisateur, f"{institution.nom} : retour de mission — {crise.name}",
             retour + _phrase_dossiers(siens, "à affecter de nouveau"), "/admin/cellule-crise", contact.institution)
    for equipe, chef, membres in equipes:
        fin = (f"L'équipe {equipe.name} est démobilisée : sa mission sur « {crise.name} » est terminée et les "
               "ordres de départ ne sont plus valables.")
        dire(chef, f"Équipe démobilisée — {crise.name}",
             fin + _phrase_dossiers(rendus[equipe.pk], "rendus à la collectivité" if len(rendus[equipe.pk]) > 1
                                    else "rendu à la collectivité"), "/terrain/missions", institution)
        for membre in membres:
            dire(membre, f"Équipe démobilisée — {crise.name}", fin, "/terrain/missions", institution)


def _commune_du_dossier(dossier):
    objet = dossier.demande or dossier.information
    return (getattr(objet, "commune_code", None) or "").strip()


@transaction.atomic
def demobiliser(request, mobilisation, equipe=None):
    """Retour d'une équipe, ou de toute la mobilisation (`equipe` vide)."""
    from . import stocks
    from .models import DemandeMobilisation, StatutDemandeMobilisation, StatutMobilisation, TypeMouvementStock

    _verrouiller(mobilisation)
    if mobilisation.statut != StatutMobilisation.ENGAGEE:
        raise RefusMobilisation("Seule une mobilisation engagée se démobilise.")
    if equipe is not None and not mobilisation.equipes.filter(pk=equipe.pk).exists():
        raise RefusMobilisation("Cette équipe ne fait pas partie de la mobilisation.")
    crise = mobilisation.crise
    equipes = [equipe] if equipe is not None else list(mobilisation.equipes.all())
    # Relevé avant le retour : l'archivage et le détachement effacent qui était de l'équipe.
    concernes = [(e, e.leader, list(e.members.all())) for e in equipes]
    rendus = {}
    for e in equipes:
        e.assigned_crises.remove(crise)
        champs = []
        if e.equipe_parente_id and e.equipe_parente.institution_id != mobilisation.institution_id:
            e.equipe_parente = None
            champs.append("equipe_parente")
        if champs:
            e.save(update_fields=champs)
        membres = list(e.members.values_list("id", flat=True))
        DemandeMobilisation.objects.filter(
            crise=crise, institution_emettrice=mobilisation.institution, cible_utilisateur_id__in=membres,
            statut=StatutDemandeMobilisation.ACTIVE,
        ).update(statut=StatutDemandeMobilisation.REVOQUEE, date_revocation=timezone.now())
        rendus[e.pk] = _rendre_les_dossiers(request, mobilisation, e)

    lignes = mobilisation.materiel.filter(rendu_le__isnull=True, sorti_le__isnull=False)
    if equipe is not None:
        lignes = lignes.filter(equipe=equipe)
    for ligne in lignes.select_related("article", "depot"):
        stocks.enregistrer(article=ligne.article, depot=ligne.depot, type_mouvement=TypeMouvementStock.ENTREE,
                           quantite=ligne.quantite, auteur=request.user, crise=crise, equipe=ligne.equipe,
                           motif=f"Retour de mobilisation — {crise.name}")
        ligne.rendu_le = timezone.now()
        ligne.affecte_equipe = ligne.affecte_point = None
        ligne.save(update_fields=["rendu_le", "affecte_equipe", "affecte_point"])

    _liberer_vehicules(mobilisation, equipes)
    _archiver(equipes)

    if equipe is not None:
        mobilisation.equipes.remove(equipe)
    if equipe is None or not mobilisation.equipes.exists():
        # Le matériel mis à disposition revient avec la dernière équipe.
        for ligne in mobilisation.materiel.filter(rendu_le__isnull=True, sorti_le__isnull=False).select_related("article", "depot"):
            stocks.enregistrer(article=ligne.article, depot=ligne.depot, type_mouvement=TypeMouvementStock.ENTREE,
                               quantite=ligne.quantite, auteur=request.user, crise=crise,
                               motif=f"Retour de mobilisation — {crise.name}")
            ligne.rendu_le = timezone.now()
            ligne.save(update_fields=["rendu_le"])
        mobilisation.statut = StatutMobilisation.DEMOBILISEE
        mobilisation.demobilisee_le = timezone.now()
        mobilisation.save(update_fields=["statut", "demobilisee_le"])
    from .affectation_dossiers import rebrasser
    rebrasser(crise)
    auteur_id = request.user.pk
    transaction.on_commit(lambda: _prevenir_du_retour(mobilisation, concernes, rendus, auteur_id), robust=True)
    return mobilisation


def _liberer_vehicules(mobilisation, equipes):
    """Les véhicules des équipes qui rentrent : l'engagement se clôt, le véhicule est libre."""
    from .models import IndisponibiliteVehicule

    maintenant = timezone.now()
    for ligne in mobilisation.vehicules.filter(equipe__in=equipes, rendu_le__isnull=True):
        IndisponibiliteVehicule.objects.filter(
            vehicule_id=ligne.vehicule_id, mobilisation=mobilisation, fin__isnull=True,
        ).update(fin=maintenant)
        ligne.rendu_le = maintenant
        ligne.save(update_fields=["rendu_le"])


@transaction.atomic
def annuler(mobilisation):
    """Abandon avant le départ : réservations libérées, proposition retirée."""
    from .models import StatutMobilisation
    from .stocks_logistique import liberer

    _verrouiller(mobilisation)
    if mobilisation.statut not in (StatutMobilisation.PREPARATION, StatutMobilisation.PROPOSEE,
                                   StatutMobilisation.ACCEPTEE):
        raise RefusMobilisation("Une mobilisation engagée se démobilise, elle ne s'annule pas.")
    for ligne in mobilisation.materiel.select_related("reservation"):
        if ligne.reservation_id and ligne.reservation.statut == "ACTIVE":
            liberer(ligne.reservation)
    if mobilisation.implication_id:
        implication = mobilisation.implication
        if implication.date_creation < mobilisation.date_creation:
            # Une relève : l'accord des communes lui est antérieur, il reste acquis pour la suivante.
            implication.equipes_engagees.clear()
            implication.materiel_engage = []
            implication.save(update_fields=["materiel_engage"])
        else:
            implication.actif = False
            implication.save(update_fields=["actif"])
    mobilisation.statut = StatutMobilisation.ANNULEE
    mobilisation.save(update_fields=["statut"])
    _archiver(list(mobilisation.equipes.all()))
