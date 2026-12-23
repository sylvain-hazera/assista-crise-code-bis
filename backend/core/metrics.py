"""
Métriques métier exposées sur /metrics (Prometheus). Voir DOCUMENTATION.md, « Monitoring ».

- Compteurs incrémentés par les signaux post_save (remis à zéro au redémarrage : rate()/increase()
  le gèrent côté PromQL).
- Jauges calculées depuis la base au moment du scrape (BusinessStateCollector).
- Label `environment` (PROD/DEMO) sur tout ce qui est métier : la DEMO contient des milliers de
  lignes synthétiques qui, mélangées, rendraient les alertes métier permanentes.

Les labels doivent rester bornés (types, statuts) : jamais d'id, d'email ni de position.
"""
import logging
import os

from django.db.models import Count, Max, Min
from django.db.models.signals import post_save
from django.http import HttpResponse
from django.utils import timezone
from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, CollectorRegistry, Counter, generate_latest, multiprocess
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

from .models import Crisis, Institution, Offer, Request, User
from .notifications_admin import filtre_comptes_en_attente

logger = logging.getLogger(__name__)

HELP_REQUESTS = Counter("assista_help_requests_total",
                        "Help requests created", ["request_type", "environment"])

OFFERS = Counter("assista_offers_total",
                 "Help offers created", ["offer_type", "environment"])

EMAILS_FAILED = Counter("assista_emails_failed_total",
                        "Emails that could not be sent", ["kind"])

INSTITUTIONS = Counter("assista_institutions_created_total",
                       "Institutions created, automatically or by hand", ["environment"])

# Connexions (15/11/2026). Aucune étiquette par compte ni par adresse : ce sont des données de
# connexion, elles n'ont rien à faire dans une base de métriques.
CONNEXIONS_ECHOUEES = Counter("assista_connexions_echouees_total",
                              "Failed sign-in attempts, by step", ["etape"])
CONNEXIONS_FREINEES = Counter("assista_connexions_freinees_total",
                              "Failed sign-in attempts that triggered a per-account delay")

# Création de compte (16/11/2026, voir core/defi_inscription.py). Mêmes règles : ni adresse ni
# navigateur en étiquette.
INSCRIPTIONS = Counter("assista_inscriptions_total",
                       "Sign-up requests, by outcome of the anti-robot check", ["resultat"])
INSCRIPTION_DEFIS = Counter("assista_inscription_defis_total",
                            "Sign-up challenges issued, by difficulty level", ["niveau"])


def _type_label(type_obj):
    return (type_obj.type if type_obj else None) or "unknown"


def count_created_request(sender, instance, created, **kwargs):
    if created:
        HELP_REQUESTS.labels(request_type=_type_label(instance.request_type), environment=instance.environment).inc()


def count_created_offer(sender, instance, created, **kwargs):
    if created:
        OFFERS.labels(offer_type=_type_label(instance.offer_type), environment=instance.environment).inc()


def count_created_institution(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        INSTITUTIONS.labels(environment=instance.environment).inc()


class BusinessStateCollector(Collector):
    """Nombre actuel de demandes, d'offres, de crises actives et de comptes en attente de
    validation, lu en base."""

    def describe(self):
        # liste vide : évite un collect() (donc une requête SQL) au démarrage de Django
        return []

    def collect(self):
        try:
            yield self._by_status(Request, "assista_requests_by_status", "Help requests by status",
                                  ("NON_TRAITEE", "EN_COURS", "TRAITEE"))
            yield self._by_status(Offer, "assista_offers_by_status", "Help offers by status",
                                  ("DISPONIBLE", "INDISPONIBLE"))
            yield self._active_crises()
            yield from self._pending_accounts()
        except Exception:
            # une panne de base ne doit pas faire tomber /metrics (le backend paraîtrait down)
            logger.exception("Could not collect business metrics")

    @staticmethod
    def _by_status(model, name, documentation, statuts):
        # Chaque statut de chaque environnement est émis, à 0 s'il n'y a rien (21/12/2026) : une
        # série absente se lit comme un trou, et la prod vide ne montrait que les séries DEMO.
        from .models import Environment

        family = GaugeMetricFamily(name, documentation, labels=["status", "environment"])
        comptes = {(status, env): 0 for status in statuts for env in Environment.values}
        for row in model.objects.values("status", "environment").annotate(n=Count("pk")):
            comptes[(row["status"], row["environment"])] = row["n"]
        for (status, env), n in sorted(comptes.items()):
            family.add_metric([status, env], n)
        return family

    @staticmethod
    def _active_crises():
        # Crises d'essai exclues (Crisis.essai) : ouvertes pour des tests, jamais une vraie crise.
        family = GaugeMetricFamily("assista_active_crises",
                                   "Crises without an end date, by type (test crises excluded)", labels=["type", "environment"])
        rows = (Crisis.objects.filter(end_date__isnull=True, essai=False)
                .values("type", "environment").annotate(n=Count("pk")))
        for row in rows:
            family.add_metric([row["type"], row["environment"]], row["n"])
        return family

    @staticmethod
    def _pending_accounts():
        """Pas de label environment : un compte utilisateur n'appartient à aucun des deux."""
        stats = User.objects.filter(filtre_comptes_en_attente()).aggregate(n=Count("pk"), oldest=Min("date_joined"))
        count = GaugeMetricFamily("assista_accounts_pending_validation",
                                  "Accounts waiting for an administrator's validation")
        count.add_metric([], stats["n"])
        yield count
        age = GaugeMetricFamily("assista_oldest_pending_account_age_seconds",
                                "Waiting time of the oldest account pending validation (0 if none)")
        age.add_metric([], (timezone.now() - stats["oldest"]).total_seconds() if stats["oldest"] else 0)
        yield age


class MeshStateCollector(Collector):
    """État du réseau radio, lu en base (06/11/2026).

    Transposition des alertes de `carte-live-meshtastic` (relais muet, batterie faible,
    passerelle hors ligne) : elles y sont calculées et affichées par leur propre serveur, ici
    elles passent par Prometheus et Grafana — « un seul Grafana ».

    Les séries portent le minimum : jamais de clé publique ni de nom de nœud en étiquette. Une
    étiquette Prometheus finit dans un fichier de métriques non chiffré, lisible par quiconque
    accède à la supervision, alors que `ContactMeshCore.nom` est un champ chiffré en base. On
    compte donc, sans nommer."""

    def describe(self):
        return []

    def collect(self):
        try:
            yield from self._compagnons()
            yield from self._entendus()
            yield from self._infrastructure()
            yield from self._administration()
            yield from self._telemetrie_meshtastic()
        except Exception:
            logger.exception("Could not collect mesh metrics")

    @staticmethod
    def _telemetrie_meshtastic():
        """Télémétrie Meshtastic rapportée par les ponts (19/11/2026) : occupation du canal la
        plus haute parmi les passerelles sur 15 min, et nœuds sous 20 % de batterie sur 24 h.

        L'occupation du canal est LA mesure de santé d'un réseau Meshtastic : au-delà de 25 %,
        le firmware commence à retenir ses propres émissions et les collisions font perdre des
        messages. Sans étiquette de nœud, comme le reste (voir la docstring de la classe)."""
        from datetime import timedelta
        from .models import CompagnonMeshtastic, MesureTelemetrieMeshtastic

        maintenant = timezone.now()
        occupation = GaugeMetricFamily(
            "assista_meshtastic_occupation_canal_max_pourcent",
            "Highest channel utilization reported by a gateway itself over the last 15 minutes",
            labels=["environment"])
        passerelles = list(CompagnonMeshtastic.objects.values_list("node_num", flat=True))
        for row in (MesureTelemetrieMeshtastic.objects
                    .filter(horodatage__gte=maintenant - timedelta(minutes=15),
                            node_num__in=passerelles, occupation_canal__isnull=False)
                    .values("environment").annotate(m=Max("occupation_canal"))):
            occupation.add_metric([row["environment"]], row["m"])
        yield occupation

        faibles = GaugeMetricFamily(
            "assista_meshtastic_noeuds_batterie_faible",
            "Meshtastic nodes whose latest battery report (24 h) is below 20% (mains excluded)",
            labels=["environment"])
        derniers = {}
        for m in (MesureTelemetrieMeshtastic.objects
                  .filter(horodatage__gte=maintenant - timedelta(hours=24), batterie__isnull=False)
                  .order_by("node_num", "-horodatage").values("node_num", "batterie", "environment")):
            derniers.setdefault((m["node_num"], m["environment"]), m["batterie"])
        comptes = {}
        for (_, environment), batterie in derniers.items():
            if 0 < batterie < 20:
                comptes[environment] = comptes.get(environment, 0) + 1
        for environment, n in comptes.items():
            faibles.add_metric([environment], n)
        yield faibles

    @staticmethod
    def _compagnons():
        """Passerelles : combien sont actives, et depuis combien de temps la plus ancienne n'a
        pas donné signe de vie. C'est l'équivalent de leur alerte « passerelle hors ligne ».
        Celles d'un satellite éteint volontairement sont comptées, mais pas dans le silence."""
        from .models import CompagnonMeshCore, Satellite

        actifs = CompagnonMeshCore.objects.filter(actif=True)
        total = GaugeMetricFamily("assista_mesh_compagnons_actifs",
                                  "Companions MeshCore marked active", labels=["environment"])
        for row in actifs.values("environment").annotate(n=Count("pk")):
            total.add_metric([row["environment"]], row["n"])
        yield total

        silence = GaugeMetricFamily(
            "assista_mesh_compagnon_silence_max_secondes",
            "Time since the least recently seen active companion reported (0 if none)",
            labels=["environment"],
        )
        eteintes = set()
        for satellite in Satellite.objects.filter(eteint_le__isnull=False):
            eteintes.update(satellite.compagnons().values_list("pk", flat=True))
        for row in (actifs.exclude(pk__in=eteintes).values("environment")
                    .annotate(plus_ancien=Min("derniere_connexion"))):
            ecoule = ((timezone.now() - row["plus_ancien"]).total_seconds()
                      if row["plus_ancien"] else 0)
            silence.add_metric([row["environment"]], ecoule)
        yield silence

    #: Un pont redit son état toutes les 5 minutes (BATTEMENT_INTERVALLE_S) : trois battements
    #: manqués, il n'est plus compté comme entendu.
    ENTENDU_DEPUIS_S = 900

    @classmethod
    def _entendus(cls):
        """Passerelles dont le pont a dit « connecté » récemment (22/12/2026), MeshCore et
        Meshtastic ensemble. `assista_mesh_compagnons_actifs` compte des fiches cochées : tous
        les ponts pouvaient être à terre sans qu'elle bouge. Zéro est publié explicitement,
        pour que l'alerte puisse sonner ; les radios tenues par un navigateur et celles d'un
        satellite éteint volontairement ne comptent pas."""
        from datetime import timedelta
        from .models import (
            CompagnonMeshCore, CompagnonMeshtastic, Environment, MeshCoreConnexionType, Satellite,
        )

        limite = timezone.now() - timedelta(seconds=cls.ENTENDU_DEPUIS_S)
        eteintes = set()
        for satellite in Satellite.objects.filter(eteint_le__isnull=False):
            eteintes.update(satellite.compagnons().values_list("pk", flat=True))
        compte = {zone: 0 for zone in Environment.values}
        meshcore = (CompagnonMeshCore.objects.filter(actif=True)
                    .exclude(connexion_type=MeshCoreConnexionType.NAVIGATEUR).exclude(pk__in=eteintes))
        meshtastic = CompagnonMeshtastic.objects.filter(actif=True).exclude(
            satellite__eteint_le__isnull=False)
        for passerelles in (meshcore, meshtastic):
            vivantes = passerelles.filter(dernier_etat="CONNECTE", derniere_connexion__gte=limite)
            for row in vivantes.values("environment").annotate(n=Count("pk")):
                compte[row["environment"]] = compte.get(row["environment"], 0) + row["n"]
        entendus = GaugeMetricFamily(
            "assista_mesh_compagnons_entendus",
            "Gateways (MeshCore and Meshtastic) whose bridge reported CONNECTE recently",
            labels=["environment"])
        for zone, n in sorted(compte.items()):
            entendus.add_metric([zone], n)
        yield entendus

    @staticmethod
    def _administration():
        """Administration à distance des nœuds Meshtastic : où en est la file, et combien de
        nœuds ont une puissance d'émission connue.

        Le second compte n'est pas de la curiosité : tant qu'il est bas, l'analyse d'asymétrie
        ne peut pas corriger l'écart de puissance et sa détection de relais sourds reste
        bruyante (core/analyse_liaisons.py). C'est la métrique qui dit si le réseau est
        réellement instrumenté.

        Étiquetage borné aux valeurs d'énumération (statut, environnement) : aucun numéro de
        nœud, qui ferait exploser la cardinalité ET désignerait un appareil précis."""
        from .models import (
            ConfigurationNoeudMeshtastic, StatutTacheAdminMeshtastic, TacheAdminMeshtastic,
        )

        file = GaugeMetricFamily("assista_mesh_taches_admin",
                                 "Remote administration tasks by status",
                                 labels=["statut", "environment"])
        comptes = {
            (row["statut"], row["environment"]): row["n"]
            for row in TacheAdminMeshtastic.objects.values("statut", "environment").annotate(n=Count("pk"))
        }
        # Tous les statuts sont émis, même à zéro : une alerte « des tâches échouent » ne peut
        # pas se déclencher sur une série qui n'apparaît qu'au premier échec.
        environnements = {cle[1] for cle in comptes} or {"PROD"}
        for environment in sorted(environnements):
            for statut in StatutTacheAdminMeshtastic.values:
                file.add_metric([statut, environment], comptes.get((statut, environment), 0))
        yield file

        connues = GaugeMetricFamily(
            "assista_mesh_noeuds_puissance_connue",
            "Nodes whose transmit power has been read (0 excluded: firmware uses region maximum)",
            labels=["environment"],
        )
        for row in (ConfigurationNoeudMeshtastic.objects
                    .filter(puissance_emission_dbm__isnull=False)
                    .exclude(puissance_emission_dbm=0)
                    .values("environment").annotate(n=Count("pk"))):
            connues.add_metric([row["environment"]], row["n"])
        yield connues

    @staticmethod
    def _infrastructure():
        """Répéteurs et room servers entendus, et combien ont une batterie basse. Jamais
        lesquels : la page /admin/meshcore-companions le dit, une métrique n'a pas à le faire."""
        from .models import ContactMeshCore, TypeContactMeshCore

        infra = ContactMeshCore.objects.filter(
            type_contact__in=[TypeContactMeshCore.REPEATER, TypeContactMeshCore.ROOM],
        )
        vus = GaugeMetricFamily("assista_mesh_infrastructure_entendue",
                                "Repeaters and room servers heard on the air",
                                labels=["type", "environment"])
        for row in infra.values("type_contact", "environment").annotate(n=Count("pk")):
            vus.add_metric([row["type_contact"], row["environment"]], row["n"])
        yield vus

        # Seuil aligné sur le leur (SEUIL_BATTERIE_POURCENT, 20 %) : un répéteur sous 20 %
        # tiendra quelques jours au mieux, et il est souvent sur un point haut difficile d'accès.
        faible = GaugeMetricFamily("assista_mesh_infrastructure_batterie_faible",
                                   "Heard repeaters reporting less than 20% battery",
                                   labels=["environment"])
        for row in (infra.filter(niveau_batterie_pct__lt=20)
                    .values("environment").annotate(n=Count("pk"))):
            faible.add_metric([row["environment"]], row["n"])
        yield faible


class VeilleCollector(Collector):
    """Fraîcheur des sources ouvertes copiées en base (15/11/2026) -- voir
    core/sources_ouvertes.py.

    Une copie périmée affichée comme actuelle est pire que pas de copie : c'est donc l'âge du
    dernier relevé réussi qui est exposé, pas le nombre d'appels. Le seuil de péremption est
    décidé ici, source par source (`assista_source_ouverte_perimee`), pour qu'une seule règle
    d'alerte couvre toutes les sources présentes et à venir.

    Une source n'apparaît qu'après son premier essai : une machine où la tâche planifiée n'a
    jamais tourné (satellite, poste de développement) ne déclenche donc rien."""

    def describe(self):
        return []

    def collect(self):
        try:
            yield from self._sources()
        except Exception:
            logger.exception("Could not collect open-data metrics")

    @staticmethod
    def _sources():
        from . import meteo_france, sources_ouvertes
        from .models import ReleveSourceOuverte

        maintenant = timezone.now()
        age = GaugeMetricFamily("assista_source_ouverte_age_secondes",
                                "Time since the last successful refresh of an open-data source",
                                labels=["source"])
        perimee = GaugeMetricFamily("assista_source_ouverte_perimee",
                                    "1 when the local copy of an open-data source is too old to be trusted",
                                    labels=["source"])
        lignes = GaugeMetricFamily("assista_source_ouverte_lignes",
                                   "Rows written by the last successful refresh",
                                   labels=["source"])
        for trace in ReleveSourceOuverte.objects.all():
            source = sources_ouvertes.SOURCES.get(trace.source)
            if source is None:
                continue
            ancien = trace.dernier_succes is None or maintenant - trace.dernier_succes > source.perime_apres
            perimee.add_metric([trace.source], 1 if ancien else 0)
            lignes.add_metric([trace.source], trace.lignes)
            if trace.dernier_succes is not None:
                age.add_metric([trace.source], (maintenant - trace.dernier_succes).total_seconds())
        yield age
        yield perimee
        yield lignes

        # Jours avant l'expiration de la clé Météo-France (inscrite dans la clé elle-même).
        # Absente sans clé : rien à surveiller sur une machine qui n'en a pas.
        echeance = meteo_france.echeance_cle()
        if echeance is not None:
            jours = GaugeMetricFamily("assista_meteofrance_cle_jours_restants",
                                      "Days before the Meteo-France API key expires")
            jours.add_metric([], (echeance - maintenant).total_seconds() / 86400)
            yield jours


class SatelliteCollector(Collector):
    """État du parc de satellites (18/11/2026).

    Le 17/11/2026 un satellite est resté toute une journée « à jour et échoué », son serveur
    local en boucle de redémarrage, sans qu'aucune alerte ne le dise : il fallait ouvrir la
    page Satellites pour le voir. Trois mesures, comptées et jamais nommées (une étiquette
    finit dans un fichier de métriques non chiffré) :

    - combien de satellites approuvés sont actifs, inactifs, perdus, jamais vus ;
    - combien sont restés sur une mise à jour échouée ;
    - depuis combien de temps le plus vieil ordre attend."""

    def describe(self):
        return []

    def collect(self):
        try:
            yield from self._parc()
        except Exception:
            logger.exception("Could not collect satellite metrics")

    @staticmethod
    def _parc():
        from django.conf import settings

        from .models import (
            ActionSatellite, MiseAJourSatellite, Satellite, StatutEnrolementSatellite,
            StatutMiseAJour,
        )

        maintenant = timezone.now()
        satellites = list(Satellite.objects.filter(
            statut_enrolement=StatutEnrolementSatellite.APPROUVE,
        ).values("id", "environment", "dernier_contact", "eteint_le"))

        etats = {}
        for s in satellites:
            # Éteint volontairement : compté à part, hors de toutes les alertes ci-dessous.
            if s["eteint_le"] is not None:
                etat = "ETEINT"
            elif s["dernier_contact"] is None:
                etat = "JAMAIS_VU"
            else:
                silence = (maintenant - s["dernier_contact"]).total_seconds() / 60
                etat = ("PERDU" if silence > settings.SATELLITE_SEUIL_PERDU_MINUTES
                        else "INACTIF" if silence > settings.SATELLITE_SEUIL_INACTIF_MINUTES
                        else "ACTIF")
            etats[(etat, s["environment"])] = etats.get((etat, s["environment"]), 0) + 1
        parc = GaugeMetricFamily("assista_satellites", "Approved satellites by state",
                                 labels=["etat", "environment"])
        for (etat, environnement), n in sorted(etats.items()):
            parc.add_metric([etat, environnement], n)
        yield parc

        # Restés sur un échec : la DERNIÈRE mise à jour finie est un échec. Une réussite
        # ensuite l'efface ; un diagnostic réussi, non — il ne répare rien.
        environnements = {s["id"]: s["environment"] for s in satellites}
        # Les éteints ne comptent ni en échec ni en attente ; leur environnement reste listé (0).
        en_service = [s["id"] for s in satellites if s["eteint_le"] is None]
        dernieres = {}
        for ordre in (MiseAJourSatellite.objects
                      .filter(satellite_id__in=en_service, action=ActionSatellite.MISE_A_JOUR,
                              statut__in=[StatutMiseAJour.REUSSIE, StatutMiseAJour.ECHOUEE])
                      .order_by("date_fin").values("satellite_id", "statut")):
            dernieres[ordre["satellite_id"]] = ordre["statut"]
        echecs = {e: 0 for e in set(environnements.values())}
        for satellite, statut in dernieres.items():
            if statut == StatutMiseAJour.ECHOUEE:
                echecs[environnements[satellite]] += 1
        echouees = GaugeMetricFamily("assista_satellites_mise_a_jour_echouee",
                                     "Satellites left on a failed update", labels=["environment"])
        for environnement, n in sorted(echecs.items()):
            echouees.add_metric([environnement], n)
        yield echouees

        attente = GaugeMetricFamily("assista_satellites_ordre_en_attente_secondes",
                                    "Age of the oldest open order to a satellite", labels=["environment"])
        plus_vieux = {e: 0 for e in set(environnements.values())}
        for ordre in MiseAJourSatellite.objects.filter(
                satellite_id__in=en_service,
                statut__in=[StatutMiseAJour.DEMANDEE, StatutMiseAJour.EN_COURS],
        ).values("satellite_id", "date_demande"):
            environnement = environnements[ordre["satellite_id"]]
            age = (maintenant - ordre["date_demande"]).total_seconds()
            plus_vieux[environnement] = max(plus_vieux[environnement], age)
        for environnement, age in sorted(plus_vieux.items()):
            attente.add_metric([environnement], age)
        yield attente


class SecuriteCollector(Collector):
    """Collecte massive de données (05/12/2026, après l'attaque de Gironde Numérique : 374 Go
    sortis en plusieurs jours sans que personne ne le voie).

    Lu dans la main courante des 15 dernières minutes, compte par compte, sans jamais exposer le
    compte lui-même (labels bornés) : seulement le plus gros lecteur. Pour savoir qui, la page
    Main courante, filtrée sur la période.

    - `assista_securite_fiches_personnes_max_15m` : fiches de personnes renvoyées (listes,
      fiches, exports) au compte qui en a reçu le plus ;
    - `assista_securite_telechargements_max_15m` : téléchargements et exports du même genre ;
    - `assista_securite_requetes_max_15m` : requêtes tracées, quel qu'en soit l'objet -- un
      rythme qu'aucune personne n'atteint à la main.

    Comptes de service exclus (ponts radio, satellites) : ils lisent en boucle par nature."""

    # Fiches qui portent des personnes ou leurs coordonnées (objet_type de la main courante).
    TYPES_PERSONNES = ("User", "PersonneVulnerable", "Offer", "Request", "Information",
                       "ContactInstitution", "InterlocuteurAlertePCS", "Habitation",
                       "QualificationMembre", "delegationgestion-personnes", "ma_fiche_benevole")

    def describe(self):
        return []

    def collect(self):
        try:
            yield from self._lectures()
        except Exception:
            logger.exception("Could not collect security metrics")

    @classmethod
    def _lectures(cls):
        from datetime import timedelta

        from django.db.models import F, Func, IntegerField, Q, Sum
        from django.db.models.functions import Coalesce

        from .models import AuditLog

        depuis = timezone.now() - timedelta(minutes=15)
        cardinal = Coalesce(Func(F("objets_ids"), function="cardinality", output_field=IntegerField()), 0)
        par_compte = (AuditLog.objects
                      .filter(environment="PROD", date_action__gte=depuis, compte_systeme=False,
                              utilisateur__isnull=False)
                      .values("utilisateur")
                      .annotate(fiches=Coalesce(Sum(cardinal, filter=Q(objet_type__in=cls.TYPES_PERSONNES)), 0),
                                telechargements=Count("id", filter=Q(action__code__in=("TELECHARGEMENT", "EXPORT"))),
                                requetes=Count("id")))
        # Une ligne par compte actif dans le quart d'heure : quelques dizaines, le maximum se prend ici.
        lignes = list(par_compte)
        maxima = {cle: max((ligne[cle] for ligne in lignes), default=0)
                  for cle in ("fiches", "telechargements", "requetes")}
        for nom, cle, aide in (
                ("assista_securite_fiches_personnes_max_15m", "fiches",
                 "Personal records returned to the busiest account over the last 15 minutes"),
                ("assista_securite_telechargements_max_15m", "telechargements",
                 "Downloads and exports by the busiest account over the last 15 minutes"),
                ("assista_securite_requetes_max_15m", "requetes",
                 "Traced requests by the busiest account over the last 15 minutes")):
            jauge = GaugeMetricFamily(nom, aide)
            jauge.add_metric([], maxima[cle] or 0)
            yield jauge


# Source unique des collecteurs personnalisés : `register()` les met dans le registre global, et
# `metrics_view` dans le registre neuf du mode multi-processus. Les deux DOIVENT lire la même
# liste — voir le commentaire de metrics_view.
class FilesCollector(Collector):
    """Longueur des files de tâches de fond, lue dans Redis (22/12/2026). Un worker vivant mais
    occupé ou figé ne se voyait pas : le site répond pendant que les alertes, les notifications
    et les courriels attendent. Redis injoignable : rien n'est publié (la santé de Redis est
    surveillée à part), plutôt qu'un zéro rassurant."""

    FILES = ("celery", "lourd")

    def describe(self):
        return []

    def collect(self):
        try:
            import redis
            from django.conf import settings

            client = redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=0.5,
                                          socket_timeout=0.5)
            longueurs = [(file, client.llen(file)) for file in self.FILES]
        except Exception:
            logger.warning("Could not read task queue lengths", exc_info=True)
            return
        jauge = GaugeMetricFamily("assista_celery_file_longueur",
                                  "Background tasks waiting in each queue", labels=["file"])
        for file, longueur in longueurs:
            jauge.add_metric([file], longueur)
        yield jauge


COLLECTEURS = (BusinessStateCollector, MeshStateCollector, VeilleCollector, SatelliteCollector,
               SecuriteCollector, FilesCollector)


def register():
    """Appelé une fois depuis CoreConfig.ready()."""
    post_save.connect(count_created_request, sender=Request,
                      dispatch_uid="metrics_count_created_request")
    post_save.connect(count_created_offer, sender=Offer,
                      dispatch_uid="metrics_count_created_offer")
    post_save.connect(count_created_institution, sender=Institution,
                      dispatch_uid="metrics_count_created_institution")
    for collecteur in COLLECTEURS:
        REGISTRY.register(collecteur())


def metrics_view(request):
    """/metrics. Avec plusieurs workers gunicorn (PROMETHEUS_MULTIPROC_DIR), agrège les valeurs de
    tous les processus ; remplace la vue de django_prometheus, qui perdrait les jauges métier."""
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        # COLLECTEURS et pas une liste écrite ici : ce registre est neuf, donc tout collecteur
        # oublié disparaît SILENCIEUSEMENT de /metrics en production (gunicorn multi-workers)
        # tout en restant visible en dev. C'est arrivé le 06/11/2026 avec MeshStateCollector —
        # les alertes du groupe « mesh » n'auraient jamais pu se déclencher.
        for collecteur in COLLECTEURS:
            registry.register(collecteur())
    else:
        registry = REGISTRY
    return HttpResponse(generate_latest(registry), content_type=CONTENT_TYPE_LATEST)
