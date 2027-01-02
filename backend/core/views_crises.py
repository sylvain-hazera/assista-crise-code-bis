# Crises, tableau de bord, cellule de crise, zones.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.http import FileResponse
from rest_framework.decorators import action
from rest_framework.views import APIView
from rest_framework import viewsets, status, generics, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404 as drf_get_object_or_404
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django_filters import rest_framework as filters
from rest_framework.filters import OrderingFilter
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.functions import TruncDate
from dateutil.relativedelta import relativedelta
from django.utils import timezone
import datetime
import re
from .acces_limite import AccesParDomaineMixin, Domaine
from .audit import audit_log
from .visibilite_offres import offres_visibles
from .export import build_crisis_export_zip
from .perimetre_admin import admin_sans_filtre, institutions_visibles
from .depot_unique import DepotUniqueMixin
from .permissions import (
    administre,
    est_administrateur_reel,
    IsInstitutionalActor,
    IsInstitutionalActorOrBureau,
    IsAdministrator,
    INSTITUTIONAL_TYPES,
    user_can_view_photo,
    DenyInDemo,
    get_active_environment,
    get_effective_role,
)
from .geo_lookup import commune_code_from_point
from .pagination import OptionalPageNumberPagination
from .zone_scoping import SECTEUR_CHAMP_PAR_NIVEAU, viewer_zone_code
from django.contrib.gis.geos import GEOSGeometry
from .views_socle import (
    logger,
    EnvironmentScopedViewSetMixin,
    _nommer_pour,
    _garder_le_rapport,
    _reponse_pdf,
    _crisis_zone_resolver,
    _widen_zone_for_reporting,
    _filter_actif,
    _resolve_institution_or_400,
    _information_zone_resolver,
    _institution_est_autorite_locale,
    _institution_est_publique,
    _institutions_gouvernees,
)
from .views_filtres import CrisisSearchFilter
from .views_institutions import _ce_qui_partirait_avec, _dire_ce_qui_reste
from .views_equipes_outils import _creer_equipe_pour_point
from .views_implications import _notifier_institutions_impliquees_crise, proposer_aide_pour
from .views_plans_risques import _declarer_une_crise
from .models import (
    UserRole,
    Institution,
    ContactInstitution,
    PointType,
    PointOperationnel,
    ImplicationInstitution,
    BesoinNature,
    ContributionZoneCommune,
    ZoneAjouteeCrise,
    TypeImplication,
    StatutImplication,
    Crisis,
    TypeCrise,
    Request,
    Offer,
    OfferMessage,
    Information,
    MaterielPoint,
    MaterielCatalogue,
    NiveauStock,
    Dossier,
    AuditLog,
    Team,
    SalonMatrixEquipe,
    TypeSalonEquipe,
    Zone,
)
from .serializers import (
    validate_crisis_open,
    PointOperationnelSerializer,
    CrisisSerializer,
    ZoneSerializer,
)
from django.shortcuts import get_object_or_404


def _dashboard_zone_filter(request):
    """(niveau, code) de la zone du viewer pour le tableau de bord — jamais bloquant : un
    administrateur ou un utilisateur sans zone résolvable (pas institutionnel, institution
    sans commune) obtient `None`, traité comme "vue nationale" par l'appelant plutôt qu'un
    tableau vide (contrairement à filter_queryset_to_viewer_zone, qui renvoie .none() faute
    de zone connue — approprié pour des listes de contenu, pas pour un dashboard accessible à
    tout utilisateur authentifié, y compris un bénévole simple sans institution)."""
    if admin_sans_filtre(request):
        return None
    zone = viewer_zone_code(request)
    if zone is None or zone[0] == "national":
        return None
    return zone


class DashboardStatsView(APIView):
    """Agrégats pour le tableau de bord admin (cartes de synthèse, courbe d'évolution 30
    jours, camembert des types de crise, éléments récents) — calculés en base par COUNT/
    GROUP BY plutôt qu'en chargeant les listes complètes de crises/offres/demandes côté
    frontend (voir dashboard.component.ts : l'ancienne implémentation faisait un getAll()
    sur les 3 endpoints, sérialisant chaque objet avec toutes ses relations et son lookup
    géo juste pour en compter la longueur)."""

    permission_classes = [permissions.IsAuthenticated]

    FILTER_DELTAS = {
        "week": relativedelta(days=7),
        "month": relativedelta(months=1),
        "quarter": relativedelta(months=3),
        "half_year": relativedelta(months=6),
        "year": relativedelta(years=1),
    }

    def _base_querysets(self, env):
        crises = Crisis.objects.filter(environment=env)
        # exclude Bénévolat : annuaire permanent de bénévoles (potentiellement des milliers de
        # fiches, sans crise rattachée) — hors-sujet pour le suivi de crise du dashboard,
        # même motif que ReportingComponent.loadAll côté frontend. Compté séparément (carte
        # "Bénévoles") plutôt qu'exclu silencieusement.
        # Les offres internes sont comptées pour qui y a droit, et seulement pour lui : un
        # compteur « 412 bénévoles » visible d'une autre institution renseignerait déjà sur
        # l'effectif d'une association, sans qu'aucune fiche n'ait fuité.
        offres = offres_visibles(
            self.request, Offer.objects.filter(environment=env),
        ).exclude(offer_type__type='Bénévolat')
        demandes = Request.objects.filter(environment=env)
        signalements = Information.objects.filter(environment=env)
        benevoles = offres_visibles(
            self.request, Offer.objects.filter(environment=env,
                                               offer_type__type='Bénévolat'),
        )
        return {
            "crises": crises, "offres": offres, "demandes": demandes,
            "signalements": signalements, "benevoles": benevoles,
        }

    def _scope_to_zone(self, querysets, zone):
        """Restreint chaque queryset à la zone (niveau, code) donnée. Offer/Request ont un code
        géo dénormalisé complet (commune_code/epci_code/departement_code/region_code, voir
        SECTEUR_CHAMP_PAR_NIVEAU) ; Information n'a que commune_code — voir
        _information_zone_resolver, qui passe par le référentiel Commune pour les niveaux
        epci/departement/region. Crisis n'a aucun code dénormalisé (zone_communes/
        zone_departements, une crise pouvant couvrir plusieurs secteurs) — approximé par
        containment sur ces listes pour les niveaux commune/departement ; best-effort pour
        epci/region (aucune correspondance directe possible sans agréger les communes
        membres), la carte "Crises" restant alors nationale pour ces deux niveaux-là."""
        niveau, code = zone
        result = dict(querysets)
        champ = SECTEUR_CHAMP_PAR_NIVEAU.get(niveau)
        if champ:
            for key in ("offres", "demandes", "benevoles"):
                result[key] = result[key].filter(**{champ: code})
        result["signalements"] = result["signalements"].filter(_information_zone_resolver(niveau, code))
        if niveau == "commune":
            result["crises"] = result["crises"].filter(zone_communes__contains=[code])
        elif niveau == "departement":
            result["crises"] = result["crises"].filter(zone_departements__contains=[code])
        return result

    def _period_counts(self, querysets, filter_start, now):
        crises_qs, offres_qs, demandes_qs = querysets["crises"], querysets["offres"], querysets["demandes"]
        signalements_qs, benevoles_qs = querysets["signalements"], querysets["benevoles"]
        if filter_start:
            crises_qs = crises_qs.filter(start_date__gte=filter_start, start_date__lte=now)
            offres_qs = offres_qs.filter(created_at__gte=filter_start, created_at__lte=now)
            demandes_qs = demandes_qs.filter(created_at__gte=filter_start, created_at__lte=now)
            signalements_qs = signalements_qs.filter(created_at__gte=filter_start, created_at__lte=now)
            benevoles_qs = benevoles_qs.filter(created_at__gte=filter_start, created_at__lte=now)

        current = {
            "crises": crises_qs.count(), "offres": offres_qs.count(), "demandes": demandes_qs.count(),
            "signalements": signalements_qs.count(), "benevoles": benevoles_qs.count(),
        }

        previous = {"crises": 0, "offres": 0, "demandes": 0, "signalements": 0, "benevoles": 0}
        if filter_start:
            duree = now - filter_start
            prev_end = filter_start
            prev_start = prev_end - duree
            previous = {
                "crises": querysets["crises"].filter(start_date__gte=prev_start, start_date__lte=prev_end).count(),
                "offres": querysets["offres"].filter(created_at__gte=prev_start, created_at__lte=prev_end).count(),
                "demandes": querysets["demandes"].filter(created_at__gte=prev_start, created_at__lte=prev_end).count(),
                "signalements": querysets["signalements"].filter(created_at__gte=prev_start, created_at__lte=prev_end).count(),
                "benevoles": querysets["benevoles"].filter(created_at__gte=prev_start, created_at__lte=prev_end).count(),
            }
        return current, previous

    def get(self, request):
        env = get_active_environment(request)
        filter_key = request.query_params.get("filter", "all")
        now = timezone.now()

        national_qs = self._base_querysets(env)
        zone = _dashboard_zone_filter(request)
        zone_qs = self._scope_to_zone(national_qs, zone) if zone else national_qs

        crises_all, offres_all, demandes_all = zone_qs["crises"], zone_qs["offres"], zone_qs["demandes"]
        totals = {
            "crises": crises_all.count(),
            "offres": offres_all.count(),
            "demandes": demandes_all.count(),
        }
        total_items = totals["crises"] + totals["offres"] + totals["demandes"]

        delta = self.FILTER_DELTAS.get(filter_key)
        filter_start = now - delta if delta else None

        current, previous = self._period_counts(zone_qs, filter_start, now)
        national_current, national_previous = (
            self._period_counts(national_qs, filter_start, now) if zone else (current, previous)
        )

        crises_qs, offres_qs, demandes_qs = crises_all, offres_all, demandes_all
        if filter_start:
            crises_qs = crises_qs.filter(start_date__gte=filter_start, start_date__lte=now)
            offres_qs = offres_qs.filter(created_at__gte=filter_start, created_at__lte=now)
            demandes_qs = demandes_qs.filter(created_at__gte=filter_start, created_at__lte=now)

        # Courbe d'évolution : toujours les 30 derniers jours calendaires, bornés en plus par
        # la période sélectionnée (réplique le comportement de l'ancien buildLineChart, qui
        # comptait les occurrences par jour dans le sous-ensemble déjà filtré par période).
        # En heure locale, comme TruncDate : en UTC, la journée en cours manquait à la courbe
        # entre minuit et une ou deux heures du matin (22/12/2026).
        aujourd_hui = timezone.localtime(now)
        window_start = (aujourd_hui - datetime.timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
        effective_start = max(window_start, filter_start) if filter_start else window_start

        def day_counts(queryset, date_field):
            rows = (
                queryset.filter(**{f"{date_field}__gte": effective_start, f"{date_field}__lte": now})
                .annotate(day=TruncDate(date_field))
                .values("day")
                .annotate(n=Count("id"))
            )
            return {row["day"]: row["n"] for row in rows}

        crises_by_day = day_counts(crises_all, "start_date")
        offres_by_day = day_counts(offres_all, "created_at")
        demandes_by_day = day_counts(demandes_all, "created_at")

        day_points = []
        for i in range(29, -1, -1):
            d = (aujourd_hui - datetime.timedelta(days=i)).date()
            day_points.append({
                "date": d.isoformat(),
                "crises": crises_by_day.get(d, 0),
                "offres": offres_by_day.get(d, 0),
                "demandes": demandes_by_day.get(d, 0),
            })

        # Camembert des types de crise, sur la période filtrée.
        type_labels = dict(TypeCrise.choices)
        pie = [
            {"type": row["type"], "type_display": type_labels.get(row["type"], row["type"]), "count": row["n"]}
            for row in crises_qs.values("type").annotate(n=Count("id")).order_by("-n")[:6]
        ]

        # Éléments récents (8 plus récents, tous types confondus, sur la période filtrée).
        recent = (
            [
                {"id": str(c["id"]), "title": c["name"], "type": "Crise", "date": c["start_date"], "status": "NON_TRAITEE"}
                for c in crises_qs.order_by("-start_date").values("id", "name", "start_date")[:8]
            ]
            + [
                {"id": str(o["id"]), "title": o["title"], "type": "Ressource", "date": o["created_at"], "status": o["status"]}
                for o in offres_qs.order_by("-created_at").values("id", "title", "created_at", "status")[:8]
            ]
            + [
                {"id": str(r["id"]), "title": r["title"], "type": "Besoin", "date": r["created_at"], "status": r["status"]}
                for r in demandes_qs.order_by("-created_at").values("id", "title", "created_at", "status")[:8]
            ]
        )
        recent.sort(key=lambda item: item["date"], reverse=True)
        recent = recent[:8]

        return Response({
            "stats": current,
            "previous": previous,
            "totals": totals,
            "day_points": day_points,
            "pie": pie,
            "recent_items": recent,
            "total_items": total_items,
            # National toujours présent (identique à "stats"/"previous" si aucune zone n'a pu
            # être appliquée — administrateur ou utilisateur sans zone résolvable) : alimente la
            # 6ᵉ fenêtre miniature du dashboard, à côté des 5 cartes "ma zone".
            "national": {"stats": national_current, "previous": national_previous},
            "is_zone_scoped": zone is not None,
        })


class CrisisViewSet(DepotUniqueMixin, AccesParDomaineMixin, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    # Déclarer une crise n'est pas ouvert d'office à une structure à accès limité.
    domaines_par_action = {"create": Domaine.DECLARER_CRISE, "rattacher": Domaine.DECLARER_CRISE}
    # author_nom déréférence author (FK) ; has_responsable_actif touche implications (reverse
    # FK), prefetch + vérification en Python dans get_has_responsable_actif ci-dessous plutôt
    # qu'un .filter().exists() par crise.
    queryset = Crisis.objects.select_related('author').prefetch_related(
        'implications', 'zones_ajoutees__institution', 'contributions_zone_communes')
    serializer_class = CrisisSerializer
    filterset_class = CrisisSearchFilter
    filter_backends = [filters.DjangoFilterBackend, OrderingFilter]
    ordering_fields = ['start_date', 'name']
    ordering = ['-start_date']
    # Opt-in (voir OptionalPageNumberPagination) : seuls les appelants passant ?page= reçoivent
    # l'enveloppe {count,next,previous,results} -- tous les autres (page d'accueil publique,
    # etc.) gardent le tableau brut d'aujourd'hui.
    pagination_class = OptionalPageNumberPagination

    def get_queryset(self):
        qs = super().get_queryset()
        # Hors zone = exclusion totale sur la LISTE par défaut uniquement (pas de résumé),
        # même patron qu'InformationViewSet — la page d'accueil publique et les autres
        # consommateurs de ce même endpoint restent inchangés (queryset non filtré pour un
        # visiteur anonyme/simple utilisateur, voir _widen_zone_for_reporting).
        # Crise déclarée par radio (03/12/2026) : cachée du public tant que la cellule ne l'a pas
        # confirmée (#ac-crises est un canal ouvert : une annonce peut être fausse).
        if not self.request.user.is_authenticated or get_effective_role(self.request) not in INSTITUTIONAL_TYPES:
            qs = qs.exclude(declaration_radio__in=[Crisis.DeclarationRadio.A_CONFIRMER, Crisis.DeclarationRadio.REJETEE,
                                                   Crisis.DeclarationRadio.FUSIONNEE])
        if self.action == 'list':
            return _widen_zone_for_reporting(self.request, qs, resolver=_crisis_zone_resolver)
        return qs

    def get_permissions(self):
        # Consultation (liste/détail) : ouverte à tous, transparence publique inchangée.
        # Création/modification : réservées aux acteurs institutionnels.
        # Suppression : réservée aux administrateurs.
        # Ce get_permissions() étant surchargé au niveau de la classe, les permission_classes
        # posées sur un @action ne s'appliquent jamais d'elles-mêmes — chaque action custom
        # doit être explicitement listée ici, sinon elle retombe sur AllowAny (cf. cloturer/
        # reouvrir, découvert en corrigeant ce bug).
        if self.action in ("create", "update", "partial_update", "fusionner_zone",
                           "ajouter_zone", "retirer_zone_ajoutee", "territoire_commune"):
            return [IsInstitutionalActor()]
        if self.action == "destroy":
            return [IsAdministrator()]
        if self.action in ("cloturer", "rapport", "proposer_fermeture", "annuler_fermeture", "reste_en_cours", "reprendre"):
            return [IsInstitutionalActor()]
        if self.action == "reouvrir":
            return [IsAdministrator()]
        if self.action == "export":
            return [permissions.IsAuthenticated()]
        if self.action == "stocks_comparaison":
            return [permissions.IsAuthenticated()]
        if self.action in ("commune", "mes_droits"):
            return [permissions.IsAuthenticated()]
        # Une crise est publique ; savoir QUI la gère et comment le joindre, non.
        # Les crises où se proposer : aussi le bureau d'une association (16/12/2026), qui
        # mobilise les siens depuis la page Mobilisations.
        if self.action == "candidatures":
            return [IsInstitutionalActorOrBureau()]
        if self.action in ("referents", "proposer_aide"):
            return [IsInstitutionalActor()]
        # Tablette de pilotage autonome (03/12/2026, core/crises_radio.py).
        if self.action == "proximite":
            return [IsInstitutionalActor()]
        if self.action == "rattacher":
            return [IsInstitutionalActor(), DenyInDemo()]
        if self.action == "declaration_radio":
            return [IsInstitutionalActor()]
        return [AllowAny()]

    @action(detail=True, methods=["get"], url_path="mes-droits")
    def mes_droits(self, request, pk=None):
        """Ce que l'appelant peut voir et faire sur cette crise (core/role_crise.py) : l'écran du
        détail s'en sert pour n'afficher que ce qui lui revient."""
        from . import role_crise
        from . import cloture_crise
        crise = self.get_object()
        s = cloture_crise.situation(request, crise)
        visibles = role_crise.est_membre(request, crise)
        return Response({**role_crise.pouvoirs(request, crise),
                         "cloturer_pour_toutes": s["pour_toutes"],
                         "autres_collectivites": s["autres"] if visibles else [],
                         "terminee_chez_nous": s["terminee_chez_nous"]})

    @action(detail=True, methods=["get"], url_path="referents")
    def referents(self, request, pk=None):
        """À qui s'adresser pour cette crise, quand on veut proposer son aide.

        Rend les institutions déjà engagées — collectivités d'abord, ce sont elles qui
        acceptent — avec les coordonnées de l'ORGANISATION et le nom du responsable désigné,
        jamais ses coordonnées personnelles. Voir `core/entraide_institutions.py`.

        Réservé aux comptes institutionnels : une crise est publique, la liste de qui la gère
        et comment le joindre ne l'est pas."""
        from .entraide_institutions import referents_de_la_crise

        crise = self.get_object()
        return Response(referents_de_la_crise(crise, get_active_environment(request)))

    @action(detail=True, methods=["post"], url_path="proposer-aide")
    def proposer_aide(self, request, pk=None):
        """« Nous proposons notre aide sur cette crise. »

        Un geste, pas un formulaire d'implication : l'appelant dit sur quels besoins il peut
        intervenir et, s'il le souhaite, ce qu'il apporte. Le reste suit les règles déjà en
        place — une institution qui n'est pas une collectivité reste EN ATTENTE jusqu'à ce
        qu'un régulateur de la collectivité accepte, parce que c'est le mandat qu'exige une
        intervention sur le terrain.

        Proposer deux fois ne crée pas deux déclarations : la seconde est refusée en disant où
        en est la première. Sans cela, une institution impatiente inonderait la collectivité de
        demandes identiques le jour où elle en a le moins le temps."""
        crise = self.get_object()
        validate_crisis_open(crise)

        institution_id = request.data.get("institution")
        institution = Institution.objects.filter(pk=institution_id).first() \
            if institution_id else getattr(request.user, "institution", None)
        if institution is None:
            return Response(
                {"error": "Votre compte n'est rattaché à aucune institution : vous ne pouvez "
                          "pas proposer d'aide au nom de l'une d'elles."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not ContactInstitution.objects.filter(
                utilisateur=request.user, institution=institution, actif=True).exists() \
                and get_effective_role(request) != UserRole.ADMINISTRATOR:
            raise PermissionDenied(
                "Vous ne pouvez proposer de l'aide qu'au nom d'une institution à laquelle "
                "vous êtes rattaché."
            )

        # Étendue d'intervention d'une association (26/11/2026, core/adhesion_association.py) :
        # elle ne propose son aide qu'aux communes de son étendue.
        from . import adhesion_association
        if not adhesion_association.crise_dans_etendue(institution, crise):
            return Response({"error": adhesion_association.message_hors_etendue(institution)},
                            status=status.HTTP_400_BAD_REQUEST)

        return proposer_aide_pour(request, crise, institution, request.data,
                                  contexte=self.get_serializer_context())

    @action(detail=False, methods=["get"])
    def candidatures(self, request):
        """Toutes les crises en cours en France, vues par une institution qui peut y candidater.

        Pour le tableau de bord (17/11/2026) : une commune doit pouvoir dire, de n'importe quelle
        crise, « elle nous touche » ou « nous pouvons aider ». La liste n'est donc filtrée par
        aucune zone. Chaque ligne dit où en est déjà l'institution de l'appelant.

        Une ligne légère, sans géométrie ni géocodage réseau : le tableau de bord se rafraîchit
        toutes les trente secondes."""
        from . import adhesion_association, aides_renfort
        from .geo_lookup import commune_from_point_cached
        from . import role_crise
        from .zone_scoping import _institution_regardee

        institution = _institution_regardee(request) or getattr(request.user, "institution", None)
        if not IsInstitutionalActor().has_permission(request, self):
            # Le bureau d'une association avec un compte simple : son association.
            gouvernee = Institution.objects.filter(pk__in=_institutions_gouvernees(request.user)).first()
            institution = gouvernee or institution
        crises = list(
            Crisis.objects.filter(end_date__isnull=True, environment=get_active_environment(request))
            .order_by("-start_date")
            .only("id", "name", "type", "location", "start_date", "zone_communes", "zone_departements", "essai")
        )
        par_crise = {}
        if institution is not None:
            for crise_id, type_implication, statut in ImplicationInstitution.objects.filter(
                institution=institution, actif=True, crise__in=crises,
            ).values_list("crise_id", "type_implication", "statut"):
                par_crise.setdefault(crise_id, {})[type_implication] = statut
        commune_code = getattr(institution, "commune_code", None)
        from . import territoire_crise
        # Le département ne situe qu'une collectivité : une association y a son siège, sans plus.
        departement = (role_crise._departement_de(institution)
                       if institution is not None and _institution_est_publique(institution) else None)
        # « Rejoindre une crise » (02/01/2027) : trop loin, la déclaration deviendrait un renfort.
        # Calculé à la demande seulement, le tableau de bord relit cette liste sans cesse.
        distance = institution is not None and request.query_params.get("distance") == "1"
        return Response({
            # Une association ne se dit pas « touchée » : elle propose son aide (15/12/2026).
            "institution": {"id": str(institution.id), "nom": institution.nom,
                            "publique": _institution_est_publique(institution)} if institution else None,
            "aides": aides_renfort.catalogue(),
            "crises": [
                {
                    "id": str(c.id), "name": c.name, "type_display": c.get_type_display(),
                    "commune": territoire_crise.libelle(c) or commune_from_point_cached(c.location),
                    "start_date": c.start_date, "nb_communes": len(c.zone_communes or []),
                    "essai": c.essai,
                    "situation": {
                        "impliquee": TypeImplication.IMPLIQUE in par_crise.get(c.id, {}),
                        "acteur": par_crise.get(c.id, {}).get(TypeImplication.ACTEUR),
                        "dans_la_zone": bool(commune_code and commune_code in (c.zone_communes or []))
                        or bool(departement and departement in (c.zone_departements or [])),
                        # Dans le périmètre d'intervention d'une association (16/12/2026) : hors de
                        # lui, elle ne se mobilise qu'à titre exceptionnel, motif à l'appui.
                        "dans_perimetre": (adhesion_association.crise_dans_etendue(institution, c)
                                           if institution is not None else True),
                        **({"loin": role_crise.loin_de_la_crise(c, institution)} if distance else {}),
                    },
                }
                for c in crises
            ],
        })

    @action(detail=True, methods=["get"])
    def commune(self, request, pk=None):
        """Code commune INSEE résolu par reverse-géocodage depuis `location` (voir
        geo_lookup.commune_code_from_point, résultat mis en cache en base — jamais recalculé à
        chaque lecture). Volontairement une action dédiée, pas un champ du serializer par
        défaut : Crisis n'a pas de commune_code dénormalisé (une crise peut couvrir plusieurs
        secteurs, voir _crisis_zone_resolver) et ajouter un reverse-géocodage à CHAQUE
        sérialisation aurait ralenti les listes (carte publique, page Crises) — voir
        _reverse_geocode_point. Utilisé par le wizard de démarrage de crise pour proposer par
        défaut, comme zone d'intervention d'une équipe créée à la volée, le territoire communal
        de LA CRISE elle-même (pas celui de l'institution qui la pilote, qui peut être plus
        large ou différent) — demande utilisateur du 2026-09-15."""
        crise = self.get_object()
        # D'une crise départementale ou plus, le point n'est que le milieu du territoire.
        code = None if crise.zone_departements else commune_code_from_point(crise.location)
        return Response({"commune_code": code})

    @action(detail=True, methods=["post"], url_path="fusionner-zone")
    def fusionner_zone(self, request, pk=None):
        """Le tracé à main levée (`zone`) via saveZone() classique REMPLACE toujours
        l'existant — cette action alternative FUSIONNE (union géométrique) un nouveau tracé
        avec la zone déjà enregistrée plutôt que de l'écraser (décision utilisateur du
        2026-09-18 : proposer explicitement le choix avant d'enregistrer, voir
        crises.component.ts:saveZone). `zone` reste un PolygonField strict (pas Multi, voir
        Crisis.zone) : si le nouveau tracé ne touche ni ne recouvre l'existant, leur union
        produirait un MultiPolygon impossible à stocker ici — refusé explicitement (400) plutôt
        que de corrompre silencieusement la donnée ou de la tronquer."""
        crise = self.get_object()
        if not self._peut_modifier(request, crise):
            raise PermissionDenied("Seule une collectivité qui pilote cette crise peut en modifier la zone.")
        wkt = request.data.get('wkt')
        if not wkt:
            return Response({'detail': "wkt requis."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            nouvelle_geometrie = GEOSGeometry(wkt, srid=4326)
        except Exception:
            return Response({'detail': "Tracé invalide."}, status=status.HTTP_400_BAD_REQUEST)

        fusion = nouvelle_geometrie if crise.zone is None else crise.zone.union(nouvelle_geometrie)
        if fusion.geom_type == 'MultiPolygon':
            return Response({
                'detail': "Ce tracé ne touche pas la zone existante — impossible de les "
                          "fusionner en une seule zone continue. Utilisez « remplacer » à la place.",
            }, status=status.HTTP_400_BAD_REQUEST)

        crise.zone = fusion
        crise.save(update_fields=['zone'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id,
            crise=crise, commentaire=f"Zone fusionnée avec un nouveau tracé sur la crise {crise.name}.",
        )
        return Response(self.get_serializer(crise).data)

    def _crise_ouverte_ou_400(self, crise):
        if crise.end_date is not None:
            raise ValidationError({"detail": "Cette crise est close : sa zone ne se modifie plus."})

    @action(detail=True, methods=["post"], url_path="ajouter-zone")
    def ajouter_zone(self, request, pk=None):
        """Dessine une zone EN PLUS de la zone initiale (17/11/2026).

        Le second chemin par lequel une commune entre dans une crise : au lieu d'y faire entrer
        tout son territoire, elle dessine la partie concernée. Contrairement à `fusionner_zone`,
        le tracé n'a pas à toucher l'existant, ne le modifie pas, et reste attaché à
        l'institution qui le dessine.

        Si cette institution est une commune absente de la zone, son code y est inscrit
        « partielle » : il porte les droits et l'accord du maire, sans que le contour entier de
        la commune n'entre dans la zone."""
        from . import zones_crise

        crise = self.get_object()
        self._crise_ouverte_ou_400(crise)
        if not self._peut_modifier(request, crise):
            raise PermissionDenied(
                "Seule une collectivité qui pilote cette crise peut y ajouter une zone."
            )
        wkt = request.data.get('wkt')
        if not wkt:
            return Response({'detail': "wkt requis."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            geometrie = GEOSGeometry(wkt, srid=4326)
        except Exception:
            return Response({'detail': "Tracé invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if geometrie.geom_type != 'Polygon' or geometrie.empty:
            return Response({'detail': "Un polygone est attendu."}, status=status.HTTP_400_BAD_REQUEST)
        if not geometrie.valid:
            # Un tracé qui se recoupe (« nœud papillon »). Refusé, pas réparé : la réparation
            # n'en garde qu'un morceau, sans le dire à celui qui a dessiné.
            return Response(
                {'detail': "Ce tracé se recoupe lui-même : redessinez-le sans croiser ses bords."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        institution = zones_crise.institution_contributrice(request, crise)
        environment = get_active_environment(request)
        zone = ZoneAjouteeCrise.objects.create(
            crise=crise, institution=institution, auteur=request.user, geometrie=geometrie,
            nom=str(request.data.get('nom') or '').strip()[:100], environment=environment,
        )
        if institution is not None and institution.commune_code:
            zones_crise.marquer_commune(
                crise, institution.commune_code, institution, environment, partielle=True,
            )
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id,
            crise=crise,
            commentaire=(
                f"Zone « {zone.nom or 'sans nom'} » ajoutée à la crise {crise.name}"
                + (f" par {institution.nom}." if institution else ".")
            ),
        )
        return Response(self.get_serializer(self.get_object()).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["delete"], url_path=r"zones-ajoutees/(?P<zone_id>[^/.]+)")
    def retirer_zone_ajoutee(self, request, pk=None, zone_id=None):
        """Retire une zone ajoutée : l'institution qui l'a dessinée, l'auteur de la crise ou un
        administrateur. La commune inscrite « partielle » avec elle reste dans la zone : elle
        porte des droits, et son retrait est un geste distinct (la liste des communes)."""
        from . import zones_crise

        crise = self.get_object()
        self._crise_ouverte_ou_400(crise)
        zone = get_object_or_404(ZoneAjouteeCrise, id=zone_id, crise=crise)
        maitre = (
            administre(request, crise)
            or crise.author_id == request.user.id
            or zone.auteur_id == request.user.id
            or (zone.institution_id and zone.institution_id in zones_crise.institutions_de(request.user))
        )
        if not maitre:
            raise PermissionDenied(
                "Seule l'institution qui a dessiné cette zone, l'auteur de la crise ou un "
                "administrateur peut la retirer."
            )
        nom = zone.nom or 'sans nom'
        zone.delete()
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id,
            crise=crise, commentaire=f"Zone ajoutée « {nom} » retirée de la crise {crise.name}.",
        )
        return Response(self.get_serializer(self.get_object()).data)

    @action(detail=True, methods=["post"], url_path="territoire-commune")
    def territoire_commune(self, request, pk=None):
        """Fait entrer une commune de la zone EN ENTIER, ou la ramène à ses zones dessinées.

        Réservé à qui peut la retirer de la zone : l'institution qui l'y a inscrite, l'auteur
        de la crise ou un administrateur. Le contour, lui, se recompose côté écran."""
        from . import zones_crise

        crise = self.get_object()
        self._crise_ouverte_ou_400(crise)
        code = str(request.data.get('code') or '').strip()
        if code not in (crise.zone_communes or []):
            return Response({'detail': "Cette commune n'est pas dans la zone de la crise."},
                            status=status.HTTP_400_BAD_REQUEST)
        contribution, _ = ContributionZoneCommune.objects.get_or_create(
            crise=crise, commune_code=code, defaults={'environment': get_active_environment(request)},
        )
        maitre = (
            administre(request, crise)
            or crise.author_id == request.user.id
            or contribution.institution_id in zones_crise.institutions_de(request.user)
            # Une commune inscrite sans institution (zone initiale) : à qui pilote la crise.
            or (contribution.institution_id is None and self._peut_modifier(request, crise))
        )
        if not maitre:
            raise PermissionDenied(
                "Seule l'institution qui a inscrit cette commune, l'auteur de la crise ou un "
                "administrateur peut en changer le territoire."
            )
        contribution.partielle = bool(request.data.get('partielle'))
        contribution.save(update_fields=['partielle'])
        return Response(self.get_serializer(self.get_object()).data)

    @staticmethod
    def _crise_radio_en_dict(crise, environnement):
        from .canaux_locaux import canal_crise_meshcore
        from . import territoire_crise
        from .crises_radio import assurer_code

        d = {"id": str(crise.id), "nom": crise.name, "type": crise.type, "code_radio": assurer_code(crise),
             "declaration_radio": crise.declaration_radio,
             "lat": crise.location.y, "lon": crise.location.x, "essai": crise.essai,
             "debut": crise.start_date, "canal_meshcore": canal_crise_meshcore(crise, environnement)[0].nom}
        # Un territoire entier (02/01/2027) : son milieu n'est pas un lieu, ni une distance utile.
        # La position reste servie aux applications qui ne lisent pas encore `territoire`.
        d["territoire"] = territoire_crise.libelle(crise)
        distance = getattr(crise, "distance", None)
        if distance is not None and not d["territoire"]:
            d["distance_km"] = round(distance.km, 1)
        return d

    @action(detail=False, methods=['get'])
    def territoires(self, request):
        """Départements et régions proposés pour déclarer une crise au-delà d'une commune (02/01/2027)."""
        from . import territoire_crise

        return Response({"peut_declarer": bool(request.user.is_authenticated) and territoire_crise.peut_declarer(request),
                         **territoire_crise.catalogue()})

    @action(detail=False, methods=['get'], url_path='proximite')
    def proximite(self, request):
        """Crises ouvertes à moins de `rayon_km` (50 par défaut) d'un point, les plus proches
        d'abord, avec leur code radio et leur canal ; plus les annonces entendues sur la radio
        dont le code est inconnu (crise créée hors ligne par une tablette)."""
        from django.contrib.gis.geos import Point
        from django.contrib.gis.measure import D

        from .crises_radio import annonces_entendues

        try:
            lat, lon = float(request.query_params["lat"]), float(request.query_params["lon"])
            rayon = min(500.0, max(1.0, float(request.query_params.get("rayon_km", 50))))
        except (KeyError, TypeError, ValueError):
            return Response({"detail": "lat et lon requis."}, status=status.HTTP_400_BAD_REQUEST)
        environnement = get_active_environment(request)
        origine = Point(lon, lat, srid=4326)
        from django.contrib.gis.db.models.functions import Distance

        # Une crise départementale est « ici » dans tout son territoire, même loin de son centre.
        crises = Crisis.objects.filter(
            Q(location__distance_lte=(origine, D(km=rayon)))
            | (~Q(zone_departements=[]) & Q(zone_secteurs__contains=origine)),
            end_date__isnull=True, environment=environnement) \
            .annotate(distance=Distance("location", origine)).order_by("distance")
        sortie = [self._crise_radio_en_dict(c, environnement) for c in crises]
        connus = {d["code_radio"] for d in sortie}
        entendues = [a for a in annonces_entendues(environnement) if a["code"] not in connus]
        return Response({"crises": sortie, "annonces_inconnues": entendues})

    @action(detail=True, methods=['post'], url_path='declaration-radio')
    def declaration_radio(self, request, pk=None):
        """La cellule tranche une crise déclarée par radio (03/12/2026) : `decision` = CONFIRMER,
        FUSIONNER (avec `cible`, id d'une crise ouverte) ou REJETER. Réservé aux structures
        alertées (commune, intercommunalité, département de la déclaration) et aux
        administrateurs."""
        from .crises_radio import commune_proche, decider, institutions_alertees

        crise = self.get_object()
        if not administre(request, crise):
            commune = commune_proche(crise.location.y, crise.location.x)
            alertees = {i.pk for i in institutions_alertees(commune)}
            miennes = set(ContactInstitution.objects.filter(utilisateur=request.user, actif=True)
                          .values_list("institution_id", flat=True))
            if getattr(request.user, "institution_id", None):
                miennes.add(request.user.institution_id)
            if not (alertees & miennes):
                raise PermissionDenied("Seules les structures du territoire de la déclaration peuvent la trancher.")
        decision = str(request.data.get("decision") or "").upper()
        cible = None
        if decision == "FUSIONNER":
            cible = Crisis.objects.filter(pk=request.data.get("cible"), end_date__isnull=True,
                                          environment=crise.environment).first()
        try:
            resultat = decider(crise, decision, request.user, cible=cible)
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id, crise=crise,
                  commentaire=f"Déclaration radio {crise.code_radio} : {decision}")
        return Response({"crise": str(resultat.id), "declaration_radio": crise.declaration_radio})

    @action(detail=False, methods=['post'], url_path='rattacher')
    def rattacher(self, request):
        """Au retour du réseau, une tablette rattache la crise qu'elle a créée ou rejointe hors
        ligne. Corps : `cle_client` (identifiant local, rend la remontée idempotente),
        `code_radio`, et soit `fusionner_avec` (id d'une crise existante : la crise locale s'y
        fond), soit `nom`, `type`, `lat`, `lon` pour la créer par le circuit habituel
        (perform_create : contrôle d'inscription, journal, checklist PCS)."""
        import json as _json

        environnement = get_active_environment(request)
        cle_client = str(request.data.get("cle_client") or "").strip()[:64]
        if not cle_client:
            return Response({"detail": "cle_client requis."}, status=status.HTTP_400_BAD_REQUEST)
        deja = Crisis.objects.filter(cle_client=cle_client).first()
        if deja is not None:
            return Response(self._crise_radio_en_dict(deja, environnement))
        cible = request.data.get("fusionner_avec")
        if cible:
            crise = Crisis.objects.filter(pk=cible, end_date__isnull=True, environment=environnement).first()
            if crise is None:
                return Response({"detail": "Crise introuvable ou close."}, status=status.HTTP_404_NOT_FOUND)
            return Response(self._crise_radio_en_dict(crise, environnement))
        code = str(request.data.get("code_radio") or "").upper()
        if code:
            connue = Crisis.objects.filter(code_radio=code, environment=environnement).first()
            if connue is not None and connue.fusionnee_dans_id:
                connue = connue.fusionnee_dans
            if connue is not None and connue.declaration_radio == Crisis.DeclarationRadio.A_CONFIRMER:
                # Entendue par une passerelle, puis rattachée par la tablette qui l'a déclarée :
                # un compte institutionnel s'en porte garant, la déclaration est confirmée.
                Crisis.objects.filter(pk=connue.pk).update(
                    declaration_radio=Crisis.DeclarationRadio.CONFIRMEE, validator=request.user,
                    cle_client=connue.cle_client or (cle_client if not Crisis.objects.filter(cle_client=cle_client).exists() else None))
                connue.refresh_from_db()
            if connue is not None:
                return Response(self._crise_radio_en_dict(connue, environnement))
        try:
            lat, lon = float(request.data["lat"]), float(request.data["lon"])
        except (KeyError, TypeError, ValueError):
            return Response({"detail": "lat et lon requis pour créer la crise."}, status=status.HTTP_400_BAD_REQUEST)
        serializer = self.get_serializer(data={
            "name": str(request.data.get("nom") or "Crise")[:100], "type": request.data.get("type") or "AUTRE",
            "location": _json.dumps({"type": "Point", "coordinates": [lon, lat]}),
        })
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            self.perform_create(serializer)
            crise = serializer.instance
            maj = {"cle_client": cle_client}
            if code and re.fullmatch(r"C-[0-9A-Z]{4}", code) and not Crisis.objects.filter(code_radio=code).exists():
                maj["code_radio"] = code
            Crisis.objects.filter(pk=crise.pk).update(**maj)
            crise.refresh_from_db()
        return Response(self._crise_radio_en_dict(crise, environnement), status=status.HTTP_201_CREATED)

    def perform_create(self, serializer):
        _declarer_une_crise(self.request, serializer)

    def perform_destroy(self, instance):
        # Une crise qui a servi se clôture, elle ne se supprime pas (23/12/2026) : DELETE
        # emportait dossiers, habitations, main courante et rapports. Reste la crise ouverte
        # par erreur, encore vide, et pour l'administrateur réel seulement.
        if not est_administrateur_reel(self.request):
            raise PermissionDenied("La suppression d'une crise est réservée à l'administrateur de la plateforme.")
        reste = _ce_qui_partirait_avec(instance)
        if reste:
            raise ValidationError(
                f"Impossible de supprimer la crise « {instance.name} » : {_dire_ce_qui_reste(reste)} "
                "y sont rattachés. Clôturez-la plutôt.")
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="Crisis", objet_id=instance.id,
                  commentaire=f"Suppression de la crise « {instance.name} »")
        instance.delete()

    def perform_update(self, serializer):
        """Décision utilisateur du 2026-09-18 : un utilisateur d'une collectivité ne peut pas
        effacer, dans `zone_communes`, la contribution d'une AUTRE collectivité — seule
        l'institution qui a fait entrer une commune dans la zone (voir
        ContributionZoneCommune/_etendre_zone_crise_pour_implication) peut ensuite la retirer,
        sauf un administrateur global. Une commune jamais tracée (ajoutée sans institution
        précise, ex. un admin élargissant la zone de réponse) reste librement retirable —
        aucune protection à réinventer pour ce cas, il n'y a juste personne à protéger."""
        crise = serializer.instance
        if not self._peut_modifier(self.request, crise):
            raise PermissionDenied(
                "Seules les institutions impliquées sur cette crise (ou son auteur) peuvent la modifier.")
        from . import territoire_crise
        if set(serializer.validated_data.get('zone_departements', crise.zone_departements or [])) != territoire_crise.codes(crise):
            # Ajouter ou retirer un département change l'étendue de la crise pour tout le monde.
            if not (territoire_crise.peut_declarer(self.request)
                    and (not crise.zone_departements or crise.author_id == self.request.user.id
                         or territoire_crise.couvre_toute_la_crise(self.request, crise))):
                raise PermissionDenied("Seule une autorité qui couvre tout le territoire de la crise, ou l'administrateur, "
                                       "peut en changer les départements.")
        anciens_codes = set(crise.zone_communes)
        nouveaux_codes = serializer.validated_data.get('zone_communes')

        if nouveaux_codes is not None and not administre(self.request, crise):
            codes_retires = anciens_codes - set(nouveaux_codes)
            if codes_retires:
                contributions_protegees = ContributionZoneCommune.objects.filter(
                    crise=crise, commune_code__in=codes_retires, institution__isnull=False,
                ).exclude(
                    institution__in=ContactInstitution.objects.filter(
                        utilisateur=self.request.user, actif=True,
                    ).values_list('institution_id', flat=True)
                ).select_related('institution')
                if contributions_protegees.exists():
                    noms = ", ".join(sorted({c.institution.nom for c in contributions_protegees}))
                    raise PermissionDenied(
                        f"Vous ne pouvez pas retirer de la zone la contribution d'une autre "
                        f"collectivité ({noms}) — seule cette collectivité ou un administrateur "
                        f"peut le faire."
                    )

        crise = serializer.save()

        if nouveaux_codes is not None:
            institution_appelant_id = ContactInstitution.objects.filter(
                utilisateur=self.request.user, actif=True,
            ).values_list('institution_id', flat=True).first()
            codes_ajoutes = set(nouveaux_codes) - anciens_codes
            for code in codes_ajoutes:
                institution_proprietaire = None
                if institution_appelant_id:
                    institution = Institution.objects.filter(pk=institution_appelant_id).first()
                    if institution and institution.commune_code == code:
                        institution_proprietaire = institution
                ContributionZoneCommune.objects.get_or_create(
                    crise=crise, commune_code=code,
                    defaults={'institution': institution_proprietaire, 'environment': crise.environment},
                )
            codes_retires_effectifs = anciens_codes - set(nouveaux_codes)
            if codes_retires_effectifs:
                ContributionZoneCommune.objects.filter(crise=crise, commune_code__in=codes_retires_effectifs).delete()

        audit_log(
            request=self.request,
            action_code="MODIFICATION",
            objet_type="Crisis",
            objet_id=crise.id,
            crise=crise,
            commentaire=f"Modification crise : {crise.name}",
        )

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        crise = self.get_object()
        if not crise.photo or not user_can_view_photo(
            request, crise, teams_field='assigned_teams', dossiers_field='dossiers'
        ):
            return Response(status=403)
        return FileResponse(open(crise.photo.path, "rb"))

    def _peut_modifier(self, request, crise) -> bool:
        """Qui peut modifier une crise (21/11/2026) : n'importe quel acteur institutionnel le
        pouvait, y compris une institution étrangère à la crise. Désormais l'administrateur,
        l'auteur, le responsable d'une implication, ou un membre d'une institution impliquée
        (acteur ou concernée) dont l'implication est validée."""
        # 15/12/2026 : le responsable d'une déclaration en attente (ou refusée) et une
        # association validée n'ont plus ce droit. Seule la collectivité qui pilote
        # (core/role_crise.py).
        from . import role_crise
        return role_crise.peut_modifier_la_crise(request, crise)

    def _peut_cloturer(self, request, crise) -> bool:
        from . import role_crise
        return role_crise.est_gestionnaire(request, crise)

    @action(detail=True, methods=["get"], url_path="reste-en-cours")
    def reste_en_cours(self, request, pk=None):
        """Dossiers ouverts, équipes engagées, personnes présentes en centre : montrés avant de
        clore. Mêmes droits que la clôture."""
        from . import cloture_crise

        crise = self.get_object()
        if not self._peut_cloturer(request, crise):
            raise PermissionDenied("Réservé aux collectivités qui pilotent cette crise.")
        s = cloture_crise.situation(request, crise)
        return Response(cloture_crise.reste_en_cours(crise, None if s["pour_toutes"] else s["mienne"]))

    @action(detail=True, methods=["post"], url_path="proposer-fermeture")
    def proposer_fermeture(self, request, pk=None):
        """POST /api/crises/<id>/proposer-fermeture/ -- propose la clôture : la crise sera close
        sept jours plus tard (core/cloture_crise.py). Les personnes qui ont bénéficié d'un
        dossier ou y ont participé reçoivent un lien personnel pour se faire envoyer leur
        rapport. Mêmes droits que la clôture ; jamais pour une crise d'essai."""
        from . import cloture_crise
        from .perimetre_admin import institution_regardee

        crise = self.get_object()
        if not self._peut_cloturer(request, crise):
            return Response({"error": "Seule une collectivité qui pilote cette crise peut en proposer la clôture."},
                            status=status.HTTP_403_FORBIDDEN)
        if not cloture_crise.situation(request, crise)["pour_toutes"]:
            return Response({"error": "D'autres collectivités gèrent encore cette crise : terminez-la pour votre "
                                      "commune. Elle se fermera quand toutes auront terminé."},
                            status=status.HTTP_403_FORBIDDEN)
        try:
            bilan = cloture_crise.proposer(crise, request, institution=institution_regardee(request))
        except cloture_crise.ClotureImpossible as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id, crise=crise,
                  commentaire=f"Clôture de la crise {crise.name} proposée pour le "
                              f"{timezone.localtime(crise.fermeture_prevue_le):%d/%m/%Y} : {bilan['personnes_prevenues']} personne(s) "
                              f"prévenue(s), {bilan['courriels_en_echec']} courriel(s) en échec")
        _notifier_institutions_impliquees_crise(
            request, crise, f"Clôture proposée : {crise.name}",
            f"La clôture de la crise « {crise.name} » est proposée : elle sera close le "
            f"{timezone.localtime(crise.fermeture_prevue_le):%d/%m/%Y}. Éditez vos rapports d'ici là.")
        return Response({"fermeture_proposee_le": crise.fermeture_proposee_le, **bilan})

    @action(detail=True, methods=["post"], url_path="annuler-fermeture")
    def annuler_fermeture(self, request, pk=None):
        """POST /api/crises/<id>/annuler-fermeture/ -- retire la proposition : la crise continue."""
        from . import cloture_crise

        crise = self.get_object()
        if not self._peut_cloturer(request, crise):
            return Response({"error": "Seule une collectivité qui pilote cette crise peut annuler sa clôture."},
                            status=status.HTTP_403_FORBIDDEN)
        try:
            cloture_crise.annuler(crise)
        except cloture_crise.ClotureImpossible as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id, crise=crise,
                  commentaire=f"Proposition de clôture de la crise {crise.name} annulée")
        return Response({"status": "ok"})

    @action(detail=True, methods=["get"], url_path="rapport")
    def rapport(self, request, pk=None):
        """GET /api/crises/<id>/rapport/ -- le rapport de la crise POUR la collectivité de
        l'appelant (ou celle que regarde l'administrateur) : chiffres, dégâts relevés, moyens
        engagés, alertes, journal de bord ; missions, dossiers et photos en annexe. Réservé aux
        acteurs institutionnels -- la consultation publique d'une crise n'y donne pas droit. À
        éditer à la clôture : trente jours après, les demandes des habitants sont effacées."""
        from . import rapports_pdf
        from .perimetre_admin import institution_regardee

        crise = self.get_object()
        if not self._peut_cloturer(request, crise):
            raise PermissionDenied("Le rapport de crise est réservé aux collectivités qui la pilotent.")
        institution = institution_regardee(request)
        if institution is None:
            raise PermissionDenied("Aucune collectivité n'est rattachée à votre compte : il n'y a pas de rapport à éditer.")
        resume = rapports_pdf.crise_resume(crise, institution, get_active_environment(request), _nommer_pour(request))
        pdf = rapports_pdf.generer("crise", resume, edite_par=_nommer_pour(request)(request.user),
                                   toutes_les_photos=request.query_params.get("photos") == "toutes")
        _garder_le_rapport(request, "crise", crise.id, pdf, crise=crise, institution=institution)
        audit_log(request=request, action_code="EXPORT", objet_type="Crisis", objet_id=crise.id,
                  commentaire=f"Rapport de la crise « {crise.name} » édité pour {institution.nom}")
        return _reponse_pdf(pdf, f"rapport-crise-{institution.commune_code or 'collectivite'}")

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def cloturer(self, request, pk=None):
        """Clôture une crise : bloque toute nouvelle implication/point/délégation dessus
        (cf. validate_crisis_open) sans toucher aux dossiers déjà en cours. Réservé au
        responsable actif d'une institution impliquée sur cette crise, ou à un administrateur."""
        crise = self.get_object()
        user = request.user

        if not self._peut_cloturer(request, crise):
            return Response(
                {"error": "Seule une collectivité qui pilote cette crise peut la clôturer."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if crise.end_date is not None:
            return Response({"error": "Cette crise est déjà clôturée."}, status=status.HTTP_400_BAD_REQUEST)

        from . import cloture_crise
        with transaction.atomic():
            # Deux mairies qui terminent au même instant : la seconde voit la première, et ferme.
            Crisis.objects.select_for_update().get(pk=crise.pk)
            situation = cloture_crise.situation(request, crise)
            if not situation["pour_toutes"]:
                return self._terminer_chez_soi(request, crise, situation)
            if situation["mienne"] is not None:
                cloture_crise.terminer_chez_soi(crise, situation["mienne"])
            bilan = cloture_crise.cloturer(crise)

        audit_log(
            request=request,
            action_code="CLOTURE",
            objet_type="Crisis",
            objet_id=crise.id,
            crise=crise,
            ancien_etat="OUVERTE",
            nouvel_etat="CLOTUREE",
            commentaire=f"Crise {crise.name} clôturée par {user.email}"
                        + (f" ; {bilan['rapports_effaces']} rapport(s) gardé(s) effacé(s)" if bilan["rapports_effaces"] else ""),
        )
        # La purge des offres/demandes/signalements déjà désactivés et l'effacement des rapports
        # gardés sont dans cloture_crise.cloturer : la même clôture, qu'on la décide sur l'instant
        # ou qu'elle arrive à l'échéance d'une proposition.

        _notifier_institutions_impliquees_crise(
            request, crise, f"Crise clôturée : {crise.name}",
            f"La crise « {crise.name} » a été clôturée par {user.email}.",
        )
        # Les partenaires déjà prévenus d'une activation sur cette crise apprennent sa fin
        # (05/12/2026, core/diffusion_pcs.py).
        from .diffusion_pcs import annoncer
        from .models import EnvoiActivationPCS, EvenementPCS, Institution as _Institution
        communes = EnvoiActivationPCS.objects.filter(crise=crise).values_list("commune_id", flat=True).distinct()
        for commune in _Institution.objects.filter(pk__in=list(communes)).select_related("type"):
            annoncer(crise, commune, EvenementPCS.SUIVI, "Fin de crise", "SUIVI:fin", auteur=user)

        return Response({"status": "ok", "end_date": crise.end_date})

    def _terminer_chez_soi(self, request, crise, situation):
        """La crise continue chez les autres (02/01/2027) : seule cette collectivité la termine."""
        from . import cloture_crise
        from .diffusion_pcs import annoncer
        from .models import EnvoiActivationPCS, EvenementPCS

        mienne = situation["mienne"]
        if mienne is None:
            return Response({"error": "D'autres collectivités gèrent encore cette crise : vous ne pouvez pas la fermer "
                                      "pour elles."}, status=status.HTTP_403_FORBIDDEN)
        if situation["terminee_chez_nous"]:
            return Response({"error": "Cette crise est déjà terminée pour votre collectivité."},
                            status=status.HTTP_400_BAD_REQUEST)
        cloture_crise.terminer_chez_soi(crise, mienne)
        audit_log(request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id, crise=crise,
                  commentaire=f"Crise {crise.name} terminée pour {mienne.nom} ; elle continue pour "
                              f"{len(situation['autres'])} collectivité(s)")
        _notifier_institutions_impliquees_crise(
            request, crise, f"{mienne.nom} a terminé : {crise.name}",
            f"{mienne.nom} a terminé la crise « {crise.name} » chez elle. Elle continue pour vous.")
        if EnvoiActivationPCS.objects.filter(crise=crise, commune=mienne).exists():
            annoncer(crise, mienne, EvenementPCS.SUIVI, "Fin de crise", "SUIVI:fin", auteur=request.user)
        return Response({"status": "terminee_chez_nous", "end_date": None, "autres_collectivites": situation["autres"]})

    @action(detail=True, methods=["post"], permission_classes=[IsInstitutionalActor])
    def reprendre(self, request, pk=None):
        """POST /api/crises/<id>/reprendre/ -- la crise repart chez une collectivité qui l'avait
        terminée, tant qu'elle est ouverte ailleurs."""
        from . import cloture_crise

        crise = self.get_object()
        mienne = cloture_crise.situation(request, crise)["mienne"]
        if mienne is None or not self._peut_cloturer(request, crise):
            raise PermissionDenied("Votre collectivité ne pilote pas cette crise.")
        if crise.end_date is not None:
            return Response({"error": "Cette crise est clôturée."}, status=status.HTTP_400_BAD_REQUEST)
        if cloture_crise.reprendre_chez_soi(crise, mienne):
            audit_log(request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id, crise=crise,
                      commentaire=f"Crise {crise.name} reprise par {mienne.nom}")
        return Response({"status": "ok"})

    @action(detail=True, methods=["post"], permission_classes=[IsAdministrator])
    def reouvrir(self, request, pk=None):
        """Réouvre une crise clôturée par erreur — réservé aux administrateurs."""
        crise = self.get_object()

        if crise.end_date is None:
            return Response({"error": "Cette crise est déjà ouverte."}, status=status.HTTP_400_BAD_REQUEST)

        crise.end_date = None
        crise.save()
        # Sans cela, la crise rouvrirait sans aucune collectivité à l'écoute.
        crise.implications.filter(terminee_le__isnull=False).update(terminee_le=None)

        audit_log(
            request=request,
            action_code="MODIFICATION",
            objet_type="Crisis",
            objet_id=crise.id,
            crise=crise,
            ancien_etat="CLOTUREE",
            nouvel_etat="OUVERTE",
            commentaire=f"Crise {crise.name} réouverte par {request.user.email}",
        )
        _notifier_institutions_impliquees_crise(
            request, crise, f"Crise réouverte : {crise.name}",
            f"La crise « {crise.name} » a été réouverte par {request.user.email}.",
        )

        return Response({"status": "ok"})

    @action(detail=True, methods=["get"])
    def export(self, request, pk=None):
        """Export de la main courante complète de la crise (zip multi-CSV). Réservé au
        responsable actif d'une institution impliquée ou à un administrateur — plus strict
        que IsInstitutionalActor : un acteur institutionnel quelconque n'a pas forcément
        vocation à voir les données de TOUTES les institutions de la crise."""
        crise = self.get_object()
        user = request.user

        if not self._peut_cloturer(request, crise):
            return Response(
                {"error": "Seule une collectivité qui pilote cette crise peut exporter sa main courante."},
                status=status.HTTP_403_FORBIDDEN,
            )

        zip_buffer = build_crisis_export_zip(crise)

        audit_log(
            request=request,
            action_code="EXPORT",
            objet_type="Crisis",
            objet_id=crise.id,
            crise=crise,
            # La crise et ses dossiers (le zip contient leur historique et leurs commentaires) :
            # retrouvables par « qui a vu cette fiche » au même titre qu'une consultation.
            exposition=AuditLog.Exposition.EXPORT,
            objets_ids=[crise.id, *crise.dossiers.values_list('id', flat=True)],
            commentaire=f"Export de la main courante de la crise {crise.name} par {user.email}",
        )

        response = FileResponse(zip_buffer, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="crise-{crise.id}-main-courante.zip"'
        return response

    @action(detail=True, methods=["get"], url_path="stocks-comparaison")
    def stocks_comparaison(self, request, pk=None):
        """Niveau de stock de chaque item du catalogue matériel, pour chaque point de la crise
        — de quoi construire directement un tableau comparatif côté frontend (lignes = items,
        colonnes = points) pour organiser une navette entre deux centres."""
        crise = self.get_object()
        from . import role_crise
        if not role_crise.est_membre(request, crise):
            raise PermissionDenied("Les stocks des points sont réservés aux acteurs acceptés sur cette crise.")
        points = list(crise.points_operationnels.select_related("type").order_by("nom"))
        materiels = MaterielPoint.objects.filter(point__in=points).select_related("item", "point")
        # Ce que le journal de stock dit de chaque point (core/stocks_points.py) : la quantité
        # réelle, là où des mouvements existent ; ailleurs la quantité posée à la main, comme avant.
        from . import stocks_points
        au_journal = {p.id: stocks_points.quantites(p) for p in points}

        niveaux = {}
        for m in materiels:
            suivie = au_journal.get(m.point_id, {}).get(m.item_id)
            niveaux.setdefault(str(m.item_id), {})[str(m.point_id)] = {
                "materiel_point_id": str(m.id),
                "niveau_stock": m.niveau_stock,
                "niveau_stock_libelle": m.get_niveau_stock_display(),
                "quantite": max(int(suivie), 0) if suivie is not None else m.quantite,
                "suivi_par_mouvements": suivie is not None,
                "unite": m.unite,
            }

        items = []
        from django.db.models import Q
        from . import catalogue_commun
        vus = catalogue_commun.visibles(request, MaterielCatalogue).values("pk")
        for item in MaterielCatalogue.objects.filter(Q(pk__in=vus) | Q(pk__in=list(niveaux))).order_by("nom"):
            par_point = niveaux.get(str(item.id), {})
            items.append({
                "item": str(item.id),
                "item_nom": item.nom,
                "niveaux": {
                    str(p.id): par_point.get(str(p.id), {
                        "materiel_point_id": None,
                        "niveau_stock": NiveauStock.NUL,
                        "niveau_stock_libelle": NiveauStock.NUL.label,
                        "quantite": None,
                        "unite": None,
                    })
                    for p in points
                },
            })

        return Response({
            "points": [
                {
                    "id": str(p.id), "nom": p.nom, "type_libelle": p.type.libelle if p.type else None,
                    "responsables_contacts": PointOperationnelSerializer(p, context={'request': request}).get_responsables_contacts(p),
                }
                for p in points
            ],
            "items": items,
        })


class CelluleCriseView(generics.GenericAPIView):
    """Page "Cellule de crise" (ressource/moyen/coordination) : un seul appel au chargement,
    qui provisionne au passage la "cellule" comme une Team comme une autre (voir
    _creer_equipe_pour_point -- même mécanisme que "je crée une équipe à la volée avec ce
    point", appliqué ici au PointType CELLULE_CRISE) et retourne les compteurs qui alimentent
    les badges des 3 panneaux."""

    permission_classes = [IsInstitutionalActor]

    def get(self, request, crise_id):
        from . import role_crise
        crise = drf_get_object_or_404(Crisis, pk=crise_id, environment=get_active_environment(request))
        if not role_crise.est_membre(request, crise):
            raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
        ouverte = PointOperationnel.objects.filter(
            crise=crise, type__code="CELLULE_CRISE", equipe__isnull=False).exists()
        if ouverte:
            equipe = self._get_or_create_cellule(request, crise)
        else:
            with transaction.atomic():
                # Deux premières visites simultanées créaient deux cellules. Verrou à la création
                # seulement : la page se relit toutes les minutes.
                Crisis.objects.select_for_update(no_key=True).get(pk=crise.pk)
                equipe = self._get_or_create_cellule(request, crise)
        # Le salon de la cellule de crise, et non celui de son encadrement : voir la note de
        # TeamViewSet.salon_matrix_messages sur le `.first()` arbitraire.
        salon = SalonMatrixEquipe.objects.filter(
            equipe=equipe, type=TypeSalonEquipe.INTERVENANTS, crise__isnull=True).first()

        dossiers_en_attente = Dossier.objects.filter(
            crise=crise,
            statut__in=[Dossier.Statut.EN_ATTENTE_AFFECTATION, Dossier.Statut.EN_ATTENTE_DISTRIBUTION],
        )
        nb_ressource = dossiers_en_attente.filter(besoin__nature__in=[BesoinNature.COMPETENCE, BesoinNature.MIXTE]).count()
        nb_moyen = dossiers_en_attente.filter(besoin__nature=BesoinNature.MATERIEL).count()
        nb_non_qualifie = dossiers_en_attente.filter(besoin__isnull=True).count()

        nb_retours_externes = (
            OfferMessage.objects.filter(lu_par_institution=False, offer__crisis=crise)
            .values('offer').distinct().count()
        )

        nb_acteur_en_attente = ImplicationInstitution.objects.filter(
            crise=crise, type_implication=TypeImplication.ACTEUR, statut=StatutImplication.EN_ATTENTE,
        ).count()

        return Response({
            "equipe_id": str(equipe.id),
            "salon_room_id": salon.room_id if salon else None,
            "salon_pret": bool(salon and salon.room_id),
            "compteurs": {
                "dossiers_ressource_en_attente": nb_ressource,
                "dossiers_moyen_en_attente": nb_moyen,
                "dossiers_non_qualifies_en_attente": nb_non_qualifie,
                "retours_externes_non_lus": nb_retours_externes,
                "institutions_acteur_en_attente": nb_acteur_en_attente,
            },
            # Par poste (Soutien, Logistique, Coordination), avec les mêmes règles que les listes
            # de la page, et ce qui attend la cellule (core/cellule_coordination.py, 29/11/2026).
            "a_traiter": self._a_traiter(request, crise),
        })

    def _a_traiter(self, request, crise):
        from .cellule_coordination import compteurs
        institution = getattr(request.user, "institution", None)
        if institution is None:
            return None
        try:
            return compteurs(crise, institution, get_active_environment(request))
        except Exception:
            logger.exception("Compteurs de la cellule indisponibles (crise %s).", crise.id)
            return None


    def _get_or_create_cellule(self, request, crise):
        point_type = PointType.objects.filter(code="CELLULE_CRISE").first()
        point = None
        if point_type is not None:
            point = PointOperationnel.objects.filter(crise=crise, type=point_type).first()
            # La première visite crée la cellule au nom de celui qui regarde : seulement qui pilote
            # la crise (22/12/2026 : une association pouvait se l'approprier avant la mairie).
            from . import role_crise
            if (point is None or not point.equipe_id) and not role_crise.est_gestionnaire(request, crise):
                raise PermissionDenied("La cellule de crise n'a pas encore été ouverte par la collectivité "
                                       "qui pilote la crise.")
            if point is None:
                point = PointOperationnel.objects.create(
                    nom=f"Cellule de crise — {crise.name}", type=point_type, crise=crise,
                    location=crise.location, environment=get_active_environment(request),
                )

        if point is not None and point.equipe_id:
            equipe = point.equipe
        elif point is not None:
            institution = getattr(request.user, 'institution', None)
            # Toujours une équipe propre à CETTE crise : c'est elle qui porte le salon, et il y
            # a un salon par crise (règle de Sylvain, 16/11/2026). Elle est composée d'office
            # depuis l'équipe que l'organigramme désigne -- voir _creer_equipe_pour_point.
            equipe = _creer_equipe_pour_point(point, f"Cellule de crise — {crise.name}", institution, request)
        else:
            # PointType CELLULE_CRISE absent (référentiel non seedé) -- repli minimal : une
            # Team directement, sans point, pour ne jamais bloquer la page.
            equipe, _ = Team.objects.get_or_create(
                name=f"Cellule de crise — {crise.name}",
                defaults={"environment": get_active_environment(request)},
            )

        # Le type est obligatoire : une équipe porte deux salons depuis le 11/11/2026, et un
        # get_or_create sur l'équipe seule lève MultipleObjectsReturned dès que le second
        # existe (erreur 500 en production le 16/11/2026, après le rattrapage des salons).
        SalonMatrixEquipe.objects.get_or_create(
            equipe=equipe, type=TypeSalonEquipe.INTERVENANTS, crise=None,
            defaults={"environment": get_active_environment(request)},
        )
        return equipe


class CelluleUrgencesView(generics.GenericAPIView):
    """GET /api/crises/<id>/cellule/urgences/ -- les messages urgents des dernières 24 heures de
    la crise et de ses équipes, en un appel (29/11/2026 ; la page en faisait un par équipe)."""
    permission_classes = [IsInstitutionalActor]

    def get(self, request, crise_id):
        from . import conversations as conv
        from . import role_crise
        from .cellule_coordination import messages_urgents
        crise = drf_get_object_or_404(Crisis, pk=crise_id, environment=get_active_environment(request))
        if not role_crise.est_membre(request, crise):
            raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
        return Response([{
            "event_id": str(m.id), "texte": m.texte, "horodatage": int(m.emis_le.timestamp() * 1000),
            "expediteur_nom": conv.nom_auteur(m, request),
            "equipe_nom": (m.conversation.equipe.name if m.conversation.equipe_id else "Crise"),
            "equipe_id": str(m.conversation.equipe_id) if m.conversation.equipe_id else None,
        } for m in messages_urgents(crise, get_active_environment(request))])


class ZoneViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Catalogue de zones nommées d'une institution (voir Zone) — support du dispositif
    pré-enregistré (Plan) : chaque équipe/point peut en référencer une pour dire "je couvre le
    Quartier Nord" sans redessiner sa géométrie."""

    queryset = Zone.objects.select_related('institution').all()
    serializer_class = ZoneSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        qs = _filter_actif(self.request, super().get_queryset())
        # `?institution=` RESTREINT, il n'élargit jamais (21/11/2026) : il court-circuitait le
        # filtre, et tout acteur institutionnel pouvait alors lire, modifier ou supprimer le
        # plan ou le découpage d'une autre institution.
        institution_ids = [v for v in self.request.query_params.getlist('institution') if v]
        if institution_ids:
            qs = qs.filter(institution_id__in=institution_ids)
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(institution_id__in=mes_institutions)

    def perform_create(self, serializer):
        institution = _resolve_institution_or_400(self.request)
        # Zones = découpage PCS/PICS, un dispositif communal/intercommunal — pas de sens pour
        # un SDIS, une préfecture ou une association (voir _institution_est_autorite_locale,
        # même critère que le workflow de validation des déclarations ACTEUR).
        if get_effective_role(self.request) != UserRole.ADMINISTRATOR and not _institution_est_autorite_locale(institution):
            raise PermissionDenied(
                "Les zones sont réservées aux mairies et intercommunalités (préparation PCS/PICS)."
            )
        zone = serializer.save(institution=institution, environment=get_active_environment(self.request))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="Zone",
            objet_id=zone.id,
            commentaire=f"Création zone : {zone.nom} ({institution.nom})",
        )

    def perform_destroy(self, instance):
        # Même politique de désactivation que Team/Offer/Request/Information : jamais de
        # suppression réelle, une zone référencée par des équipes/points/plans ne doit pas
        # casser leurs FK/M2M.
        instance.actif = False
        instance.save(update_fields=['actif'])
