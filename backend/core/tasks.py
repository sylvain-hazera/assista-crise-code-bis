"""Tâches Celery -- simulation d'inondation, imports longs, et calculs de propagation radio (voir core/inondation.py
pour la justification : le calcul peut dépasser largement le timeout gunicorn sur une grande
commune, jamais exécuté en synchrone dans une requête HTTP).

Deux tâches INDÉPENDANTES (paliers vs adresses), pas une seule combinée -- demande explicite du
2026-09-30, suite à l'échec du chargement complet sur Bordeaux (tué par le time limit Celery
alors que le calcul du relief/niveau d'eau, lui, est toujours borné). La tâche adresses a son
propre budget de temps, plus généreux et indépendant de celui des paliers (voir les décorateurs
ci-dessous) : une grande ville peut légitimement prendre plus longtemps à charger sans que ça
bloque quoi que ce soit d'autre."""
import logging

from celery import shared_task
from django.utils import timezone


def _marquer_tache(commune_code, environment, type_tache, statut, erreur=None):
    from .models import TacheSimulationInondation

    TacheSimulationInondation.objects.update_or_create(
        commune_code=commune_code, environment=environment, type_tache=type_tache,
        defaults={"statut": statut, "date_fin": timezone.now(), "erreur": erreur},
    )


#: File des travaux lourds (amorçage départemental, chargements d'adresses en masse et ce qu'ils
#: déclenchent), consommée par son propre worker (ac_celery_worker_lourd, un processus, priorité
#: basse) : ils ne retardent jamais les alertes, notifications et tâches de crise de la file
#: par défaut. Décidé le 22/11/2026, après l'amorçage de la Gironde.
FILE_LOURDE = "lourd"


@shared_task(acks_late=True, time_limit=300, soft_time_limit=270)
def calculer_paliers_task(commune_code: str, environment: str, forcer: bool = False):
    """Grille d'altitude + paliers d'eau -- toujours borné (grille plafonnée, voir
    inondation.py:MAX_COTE), budget de temps volontairement court (5 min) : si ça dépasse,
    quelque chose d'anormal se passe (l'API IGN ne répond pas), pas la taille de la commune."""
    from .models import TypeTacheInondation, StatutTacheInondation
    from .inondation import calculer_paliers_inondation

    try:
        calculer_paliers_inondation(commune_code, forcer=forcer, environment=environment)
    except Exception as exc:
        _marquer_tache(commune_code, environment, TypeTacheInondation.PALIERS, StatutTacheInondation.ECHEC, str(exc))
        raise
    else:
        _marquer_tache(commune_code, environment, TypeTacheInondation.PALIERS, StatutTacheInondation.TERMINEE)


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=1800, soft_time_limit=1750)
def charger_adresses_task(commune_code: str, environment: str, forcer: bool = False):
    """Scan BAN + seuil par adresse -- NON borné en principe (dépend du nombre d'adresses de la
    commune, voir inondation.py:SEUIL_VOIES_MAX pour le garde-fou), budget de temps bien plus
    généreux que la tâche paliers (30 min) puisque désormais indépendante : ne bloque jamais la
    simulation du niveau d'eau, même en cas d'échec ou de lenteur."""
    from .models import TypeTacheInondation, StatutTacheInondation
    from .inondation import seuils_inondation_adresses

    try:
        seuils_inondation_adresses(commune_code, forcer=forcer, environment=environment)
    except Exception as exc:
        _marquer_tache(commune_code, environment, TypeTacheInondation.ADRESSES, StatutTacheInondation.ECHEC, str(exc))
        raise
    else:
        _marquer_tache(commune_code, environment, TypeTacheInondation.ADRESSES, StatutTacheInondation.TERMINEE)


@shared_task(acks_late=True, time_limit=300, soft_time_limit=270)
def calculer_ruissellement_task(commune_code: str, environment: str, forcer: bool = False):
    """Accumulation de flux (crue éclair) -- même grille que la tâche paliers, toujours bornée,
    même budget de temps court (pas de risque de reproduire le bug Bordeaux : pas de boucle
    géométrique coûteuse, voir core/ruissellement.py)."""
    from .models import TypeTacheInondation, StatutTacheInondation
    from .ruissellement import calculer_accumulation_flux

    try:
        calculer_accumulation_flux(commune_code, forcer=forcer, environment=environment)
    except Exception as exc:
        _marquer_tache(commune_code, environment, TypeTacheInondation.RUISSELLEMENT, StatutTacheInondation.ECHEC, str(exc))
        raise
    else:
        _marquer_tache(commune_code, environment, TypeTacheInondation.RUISSELLEMENT, StatutTacheInondation.TERMINEE)


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=1800, soft_time_limit=1740)
def importer_sites_sensibles_task(institution_id, source, perimetre, commune_nom=None,
                                  environment=None, options=None):
    """Tout import qui ne tient pas dans une requête HTTP : les deux sources lourdes quel que
    soit le périmètre, et toute source dès que le périmètre dépasse la commune.

    FINESS : ~50 Mo à télécharger et ~750 Mo de JSON à parcourir pour en extraire une commune
    (voir core/opendata/finess.py). SIRENE : onze thèmes paginés 25 par 25, soit une centaine
    d'appels sur une grande ville et davantage sur un département (voir core/opendata/sirene.py),
    et `options` porte alors les thèmes demandés. `perimetre` arrive sous la forme
    `{niveau, code}` : la liste des communes se reconstruit ici (voir construire_perimetre).

    Deux limites de temps emboîtées, et l'ordre compte : l'import s'arrête LUI-MÊME au bout de
    son budget (opendata.base.BUDGET_SECONDES, 15 min) en consignant ce qui manque, bien avant
    que Celery ne le tue à 30 min. Une tâche tuée par Celery ne consigne rien : l'écran
    resterait sur « recherche en cours » indéfiniment, ce qui est exactement ce qu'on a vu en
    production le 27/10/2026. La limite dure n'est qu'un dernier filet."""
    from django.utils import timezone

    from .models import Institution, StatutImportOpenData
    from .sites_sensibles import _marquer, executer_import

    institution = Institution.objects.filter(pk=institution_id).first()
    if institution is None:
        return
    try:
        executer_import(institution, source, perimetre, commune_nom, environment, options)
    except Exception as exc:
        # executer_import absorbe déjà les pannes de source ; on n'arrive ici que sur un imprévu
        # (base indisponible, flux au format inattendu). L'état doit quand même cesser d'afficher
        # « en cours » à l'écran, sinon l'agent attend indéfiniment.
        _marquer(
            institution, environment or institution.environment, source,
            statut=StatutImportOpenData.ECHEC, erreur=str(exc), date_fin=timezone.now(),
        )
        raise


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=1800, soft_time_limit=1740)
def calculer_couverture_radio_task(couverture_id: str):
    """Couverture radio d'un site sur le relief (voir core/relief_radio.py).

    Budget de temps généreux (30 min) pour la même raison que la tâche adresses : le coût ne
    vient pas du calcul mais de l'API d'altimétrie IGN, limitée à 2,5 requêtes par seconde et
    partagée avec les simulations d'inondation. Un site neuf de 40 km de rayon demande une
    trentaine de lots ; un site déjà calculé une fois ne demande presque rien (cache
    `PointAltitude`).

    Un échec est enregistré SUR la couverture elle-même, avec son message : une couverture
    manquante sans explication enverrait l'exploitant chercher une panne inexistante."""
    from .models import CouvertureRadioSite, StatutCouvertureRadio
    from .relief_radio import calculer_couverture

    couverture = CouvertureRadioSite.objects.filter(id=couverture_id).first()
    if couverture is None:
        return
    try:
        calculer_couverture(couverture)
    except Exception as exc:
        CouvertureRadioSite.objects.filter(id=couverture_id).update(
            statut=StatutCouvertureRadio.ECHEC, erreur=str(exc)[:2000], date_calcul=timezone.now(),
        )
        raise


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=900, soft_time_limit=840)
def calibrer_radio_task(environment: str):
    """Compare le modèle de propagation aux liaisons mesurées (voir relief_radio.calibrer).

    Asynchrone parce qu'elle demande un profil de terrain par liaison retenue : quelques dizaines
    de lots IGN. Le résultat est une ligne de `CalibrationRadio` ; aucune couverture déjà
    calculée n'est modifiée -- elles portent la perte d'environnement qui était en vigueur au
    moment de leur calcul, et la fausser après coup rendrait un résultat non reproductible."""
    from .relief_radio import calibrer

    return calibrer(environment)


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=600, soft_time_limit=570)
def relever_zonages_officiels_task(commune_code: str, environment: str, forcer: bool = False):
    """Relève les zones inondables officielles d'une commune auprès de Géorisques, une requête
    par scénario, espacées (voir core/zonages_officiels.py). En tâche de fond : cinq requêtes
    et leurs pauses ne tiennent pas dans le délai d'une page."""
    # 18/11/2026 : UN relevé pour tout ce que Géorisques publie sur la commune — risques, arrêtés
    # de catastrophe naturelle, atlas, mouvements de terrain, radon, sismicité, zones inondables
    # et plans de prévention. Il nourrit toutes les pages (core/releve_georisques.py).
    from .releve_georisques import relever_tout

    return relever_tout(commune_code, environment, forcer=forcer)


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=1800, soft_time_limit=1770)
def charger_adresses_departement_task(communes: list):
    """Charge les adresses de ces communes depuis le fichier départemental de la Base Adresse
    Nationale (core/referentiel_adresses.py) : un téléchargement par département.

    Renommée le 21/11/2026 : elle s'appelait aussi `charger_adresses_task`, comme la tâche de
    la simulation d'inondation plus haut, qu'elle écrasait — le worker l'annonçait
    (DuplicateTaskNameWarning) et la simulation appelait alors cette fonction-ci avec trois
    arguments au lieu d'un."""
    from .referentiel_adresses import charger_communes, communes_manquantes

    # Les communes chargées entre-temps (par l'amorçage, ou une demande précédente) ne justifient
    # pas un nouveau téléchargement du fichier départemental.
    restantes = sorted(communes_manquantes(communes))
    return charger_communes(restantes) if restantes else {"lues": 0, "creees": 0, "modifiees": 0, "retirees": 0}


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=900, soft_time_limit=870)
def relever_adresses_commune_task(commune_code: str, environment: str):
    """Rapatrie les adresses d'une commune depuis la Base Adresse Nationale, sans simulation
    (core/rattachement_adresses.py) : pour rattacher les personnes du registre à leur adresse là
    où aucune simulation d'inondation n'a été lancée."""
    from .rattachement_adresses import relever_les_adresses

    return relever_les_adresses(commune_code, environment)


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=900, soft_time_limit=870)
def prevenir_le_reseau_des_dons_task(appel_id: str):
    """Prévient les institutions du périmètre d'un appel aux dons qui vient de s'ouvrir ou de
    s'élargir (core/notifications_dons.py). En tâche de fond : un appel national écrit à beaucoup
    de monde, et l'ouverture ne doit pas attendre la fin des envois."""
    from .models import AppelAuxDons
    from .notifications_dons import prevenir_le_reseau

    appel = AppelAuxDons.objects.select_related("institution", "crise").filter(pk=appel_id).first()
    return prevenir_le_reseau(appel) if appel is not None else {"institutions": 0, "personnes": 0}


@shared_task(bind=True, acks_late=True, time_limit=1800, soft_time_limit=1740, max_retries=3)
def envoyer_attestations_mobilisation_task(self, demande_ids: list, auteur_id=None):
    """Les attestations d'une mobilisation validée, une par bénévole
    (core/mobilisations.envoyer_attestations). Ce qui n'est pas parti est retenté plus tard ; ce
    qui est parti ne repart pas."""
    from .mobilisations import envoyer_attestations

    bilan = envoyer_attestations(demande_ids, auteur_id)
    if bilan["echecs"] and self.request.retries < self.max_retries:
        raise self.retry(args=[bilan["echecs"], auteur_id], countdown=120 * (self.request.retries + 1))
    return bilan


#: Attente avant chaque nouvel essai de poussée : le service d'Apple ou de Google qui répond 503
#: pendant deux minutes ne doit pas laisser un intervenant endormi.
ATTENTES_POUSSEE = (15, 60, 180, 600)


def _pousser_avec_reprise(tache, moteur, notification_id, seulement):
    acceptes, a_reessayer = moteur(notification_id, seulement=seulement, detail=True)
    if a_reessayer and tache.request.retries < len(ATTENTES_POUSSEE):
        raise tache.retry(args=[notification_id], kwargs={"seulement": a_reessayer},
                          countdown=ATTENTES_POUSSEE[tache.request.retries])
    return acceptes


@shared_task(bind=True, acks_late=True, time_limit=120, soft_time_limit=100, max_retries=len(ATTENTES_POUSSEE))
def pousser_notification_task(self, notification_id: str, seulement=None):
    """Notification poussée vers les applications web (core/notifications_application.pousser)."""
    from .notifications_application import pousser
    return _pousser_avec_reprise(self, pousser, notification_id, seulement)


@shared_task(bind=True, acks_late=True, time_limit=120, soft_time_limit=100, max_retries=len(ATTENTES_POUSSEE))
def pousser_notification_site_task(self, notification_id: str, seulement=None):
    """Notification de l'administration poussée vers les appareils abonnés (poste de pilotage)."""
    from .notifications_application import pousser_notification_site
    return _pousser_avec_reprise(self, pousser_notification_site, notification_id, seulement)


@shared_task(bind=True, acks_late=True, time_limit=3600, soft_time_limit=3480)
def envoyer_alerte_population_task(self, alerte_id: str, jeton: str):
    """L'alerte aux habitants, personne par personne (core/alerte_population.poursuivre). Sur la
    file par défaut, celle des alertes. Au bout du temps imparti, elle se relaie elle-même :
    ce qui est parti est noté, la suite reprend où elle en était."""
    from celery.exceptions import SoftTimeLimitExceeded

    from .alerte_population import poursuivre
    try:
        return poursuivre(alerte_id, jeton)
    except SoftTimeLimitExceeded:
        envoyer_alerte_population_task.delay(alerte_id, jeton)
        return False


@shared_task(acks_late=True, time_limit=600, soft_time_limit=570)
def prevenir_alerte_naturelle_task(alerte_id: str, regle_id: str, heure_evenement=None, maintenant=None):
    """Une alerte automatique portée à ses destinataires : notification, courriel avec carte,
    radio (core/alertes_naturelles.prevenir_alerte). Sur la file des alertes."""
    import datetime

    from .alertes_naturelles import prevenir_alerte

    def lire(texte):
        return datetime.datetime.fromisoformat(texte) if texte else None
    return prevenir_alerte(alerte_id, regle_id, lire(heure_evenement), lire(maintenant))


@shared_task(acks_late=True, time_limit=1800, soft_time_limit=1740)
def diffuser_alerte_territoriale_task(alerte_id: str):
    """Phase cyclonique ou alerte tsunami : prévient les structures du territoire, puis passe le
    moteur des alertes (core/alertes_territoire.diffuser). Sur la file des alertes."""
    from .alertes_territoire import diffuser
    return diffuser(alerte_id)


@shared_task(acks_late=True, time_limit=120, soft_time_limit=100)
def reprendre_alertes_population_task(silence: int = 0):
    """Relance les alertes aux habitants restées en cours (worker redémarré pendant l'envoi)."""
    from .alerte_population import reprendre_les_envois_muets
    return reprendre_les_envois_muets(silence)


@shared_task(acks_late=True, time_limit=1800, soft_time_limit=1740)
def prevenir_les_eleveurs_task(ordre_id: str):
    """Ordre d'évacuation des animaux : prévient les détenteurs que l'ordre n'a pas encore
    atteints (core/elevage.prevenir_les_detenteurs). Rejouable : la reprise ne traite que le reste."""
    from .elevage import prevenir_les_detenteurs
    return prevenir_les_detenteurs(ordre_id)


@shared_task(acks_late=True, time_limit=120, soft_time_limit=100)
def reprendre_ordres_animaux_task():
    """Relance les ordres d'évacuation récents dont l'envoi a été coupé (worker redémarré)."""
    from .elevage import reprendre_les_ordres_muets
    return reprendre_les_ordres_muets()


@shared_task(time_limit=120, soft_time_limit=100)
def alerter_administrateurs_erreur_task(titre: str, texte: str):
    """Une erreur serveur, aux administrateurs (site et application) -- voir core/logging_handlers.py."""
    from .notifications_application import prevenir_administrateurs
    return prevenir_administrateurs(titre, texte, lien="/pilotage/alertes")



@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=4 * 3600, soft_time_limit=4 * 3600 - 60)
def amorcer_departement_task(amorcage_id: str, etapes=None, jeton=None):
    """Amorçage d'un département (core/amorcage_departement.py) : annuaire officiel commune par
    commune, adresses, risques, sites sensibles. Long par nature (un appel à l'Annuaire et à
    Géorisques par commune) : quatre heures de budget, chaque étape consignée au fil de l'eau.
    `jeton` : posé par une reprise ; un message d'avant la reprise (sans le bon jeton) est ignoré."""
    from .amorcage_departement import ETAPES, executer
    from .models import AmorcageDepartement

    amorcage = AmorcageDepartement.objects.select_related("delegation__collectivite").filter(pk=amorcage_id).first()
    if amorcage is None:
        return
    attendu = ((amorcage.etapes or {}).get("_principal") or {}).get("jeton")
    if attendu and jeton != attendu:
        return
    executer(amorcage, [e for e in (etapes or ETAPES) if e in ETAPES], jeton=jeton or attendu)


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=900, soft_time_limit=870)
def enchainer_amorcage_task(etape: str, communes: list, environment: str, reference=None, jeton=None):
    """Amorçage départemental, étapes longues : une commune, puis la tâche se reprogramme
    (core/amorcage_departement.enchainer). L'avancement est en base ; `communes` n'est plus
    lu (gardé pour la forme des anciens messages, qui sont ignorés faute de jeton)."""
    from .amorcage_departement import enchainer
    if not reference or not jeton:
        return
    enchainer("entreprises" if etape == "sirene" else etape, reference, jeton, environment)


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=600, soft_time_limit=570)
def reprendre_amorcages_task(silence_minutes: int = 30):
    """Relance les amorçages arrêtés, départements (core/amorcage_departement.reprendre) et
    communes seules (core/amorcage_commune.reprendre)."""
    from . import amorcage_commune
    from .amorcage_departement import reprendre
    return reprendre(silence_minutes) + amorcage_commune.reprendre(silence_minutes)


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=3600, soft_time_limit=3540)
def amorcer_commune_task(amorcage_id: str, jeton=None):
    """Amorçage d'une commune seule (core/amorcage_commune.py). `jeton` : un message d'avant une
    reprise (pas le bon jeton) est ignoré."""
    from .amorcage_commune import executer
    from .models import AmorcageCommune

    amorcage = AmorcageCommune.objects.select_related("institution__type").filter(pk=amorcage_id).first()
    if amorcage is None or amorcage.fin is not None:
        return
    attendu = ((amorcage.etapes or {}).get("_principal") or {}).get("jeton")
    if attendu and jeton != attendu:
        return
    executer(amorcage, jeton)


def _reprise_au_demarrage(sender=None, **kwargs):
    """Au démarrage du worker des travaux lourds (redéploiement, redémarrage de la machine) :
    tout ce qui tournait a été coupé, on le reprend là où il en était (22/11/2026)."""
    nom = str(getattr(sender, "hostname", "") or "")
    if nom.startswith("lourd@"):
        reprendre_amorcages_task.apply_async(args=[0], countdown=30)
    else:
        # Le worker des alertes repart : une alerte aux habitants coupée en plein envoi reprend
        # tout de suite, là où elle en était (22/12/2026).
        reprendre_alertes_population_task.apply_async(args=[0], countdown=20)
        # De même pour un ordre d'évacuation des animaux dont les éleveurs restent à prévenir.
        reprendre_ordres_animaux_task.apply_async(countdown=25)


from celery.signals import task_failure, worker_ready  # noqa: E402

worker_ready.connect(_reprise_au_demarrage, weak=False)


def _dire_l_echec_d_une_tache(sender=None, task_id=None, exception=None, einfo=None, **kwargs):
    """Une tâche de fond qui plante pour de bon se dit aux administrateurs (22/12/2026). Les
    journaux `celery*` sont écartés de la notification (une panne de Redis en produirait une
    par tentative) : l'échec d'une alerte aux habitants ou d'une diffusion ne se voyait donc
    nulle part. Le journal `core.taches`, lui, passe par le gestionnaire habituel, qui borne
    déjà les rafales. Jamais pour la tâche de notification elle-même : ce serait une boucle."""
    nom = getattr(sender, "name", "") or str(sender)
    if nom.endswith("alerter_administrateurs_erreur_task"):
        return
    logging.getLogger("core.taches").error(
        "Tâche de fond en échec : %s (%s : %s)", nom.rsplit(".", 1)[-1],
        type(exception).__name__, str(exception)[:300],
        exc_info=(type(exception), exception, exception.__traceback__) if exception is not None else None)


task_failure.connect(_dire_l_echec_d_une_tache, weak=False)


#: Pause entre deux courriels d'une campagne : un SMTP d'institution n'accepte pas 500 messages d'un coup.
PAUSE_CAMPAGNE_S = 0.5


@shared_task(queue=FILE_LOURDE, acks_late=True, time_limit=4 * 3600, soft_time_limit=4 * 3600 - 60)
def envoyer_campagne_invitation_task(campagne_id: str, institution_ids: list):
    """Campagne « Rejoindre votre collectivité » préparée dans la fenêtre de rédaction : un
    courriel à la fois, par le connecteur choisi, sans passer par la relecture (c'était la
    fenêtre). Un échec n'arrête pas les autres ; tout est compté sur la campagne."""
    import time

    from django.utils import timezone

    from . import invitation_collectivite as ic
    from .audit import audit_log
    from .branding import get_mail_branding
    from .envoi_connecteurs import EchecEnvoi, envoyer
    from .models import CampagneInvitation, Environment, Institution

    from django.core.cache import cache

    campagne = CampagneInvitation.objects.select_related("delegation__aasc", "delegation__collectivite", "cree_par").get(pk=campagne_id)
    # Reprenable (23/12/2026) : un message relivré par Redis (tâche de plus d'une heure, worker
    # recréé) reprenait à la première collectivité et renvoyait l'invitation. Une campagne
    # terminée ne repart pas ; une campagne coupée reprend après la dernière collectivité
    # traitée ; deux exécutions ne tournent jamais ensemble.
    if campagne.statut == CampagneInvitation.Statut.TERMINEE:
        return
    verrou, cle_rang = f"campagne-invitation:{campagne.pk}:verrou", f"campagne-invitation:{campagne.pk}:rang"
    if not cache.add(verrou, 1, 4 * 3600):
        return
    deja = cache.get(cle_rang)
    delegation = campagne.delegation
    permises = [delegation.aasc, delegation.collectivite]
    reply_to = get_mail_branding(delegation.aasc)["reply_to"]
    institutions = {str(i.id): i for i in Institution.objects.filter(id__in=institution_ids, actif=True)}
    erreurs = list(campagne.erreurs or [])
    for rang, inst_id in enumerate(institution_ids):
        if deja is not None and rang <= deja:
            continue
        inst = institutions.get(str(inst_id))
        if inst is None:
            continue
        preparation = ic.preparer(inst)
        if preparation["etat"] == "deja_membre":
            campagne.deja_membres += 1
        elif preparation["etat"] == "sans_email":
            campagne.sans_adresse += 1
        else:
            invitation = ic.invitation_pour(inst, delegation, preparation["destinataire"], campagne.cree_par)
            champs = ic.valeurs(inst, delegation, preparation, ic.lien(invitation))
            sujet, corps = ic.rendre(campagne.sujet, champs), ic.rendre(campagne.corps, champs)
            destinataire = preparation["destinataire"]
            if campagne.environment == Environment.DEMO and campagne.cree_par and campagne.cree_par.email:
                destinataire, sujet = campagne.cree_par.email, f"[DEMO] {sujet}"
            try:
                envoyer(campagne.connecteur, sujet, corps, destinataire, reply_to=reply_to, institutions_permises=permises)
                campagne.envoyees += 1
            except EchecEnvoi as echec:
                campagne.echecs += 1
                erreurs.append({"collectivite": inst.nom, "motif": str(echec)[:300]})
            if PAUSE_CAMPAGNE_S and rang < len(institution_ids) - 1:
                time.sleep(PAUSE_CAMPAGNE_S)
        campagne.erreurs = erreurs[-200:]
        campagne.save(update_fields=["envoyees", "echecs", "sans_adresse", "deja_membres", "erreurs"])
        cache.set(cle_rang, rang, 7 * 24 * 3600)
    campagne.statut, campagne.date_fin = CampagneInvitation.Statut.TERMINEE, timezone.now()
    campagne.save(update_fields=["statut", "date_fin"])
    cache.delete(verrou)
    audit_log(request=None, action_code="ENVOI_MASSE", objet_type="DelegationGestion", objet_id=delegation.id,
              commentaire=(f"Campagne « Rejoindre votre collectivité » par {campagne.connecteur_libelle} : "
                           f"{campagne.envoyees} envoyée(s), {campagne.echecs} échec(s), "
                           f"{campagne.sans_adresse} sans adresse, {campagne.deja_membres} déjà présente(s)"))


#: Attente avant de reprendre les envois d'activation de PCS en échec (relais muet trente
#: secondes, par exemple). Après le dernier essai, la main courante nomme ceux qui manquent.
ATTENTES_ACTIVATION_PCS = (30, 60, 180, 600)


@shared_task(bind=True, acks_late=True, time_limit=600, soft_time_limit=570, max_retries=len(ATTENTES_ACTIVATION_PCS))
def diffuser_activation_pcs_task(self, crise_id, commune_id, evenement, detail, cle, auteur_id=None):
    """Pré-alerte, activation ou suivi d'un PCS : prévient les partenaires abonnés (core/diffusion_pcs.py)."""
    from . import diffusion_pcs
    prevenus = diffusion_pcs.diffuser(crise_id, commune_id, evenement, detail, cle, auteur_id)
    if diffusion_pcs.reste_a_envoyer(crise_id, commune_id, cle):
        if self.request.retries < len(ATTENTES_ACTIVATION_PCS):
            raise self.retry(countdown=ATTENTES_ACTIVATION_PCS[self.request.retries])
        diffusion_pcs.noter_les_echecs(crise_id, commune_id, cle, auteur_id)
    return prevenus


@shared_task(acks_late=True, time_limit=120, soft_time_limit=100)
def verifier_diffusion_alerte_radio_task(diffusion_id):
    """Une minute après l'émission d'une alerte sur un canal radio : entendue, ou réémise par la
    passerelle suivante (core/alertes_radio.py, 18/12/2026)."""
    from .alertes_radio import verifier

    return verifier(diffusion_id)
