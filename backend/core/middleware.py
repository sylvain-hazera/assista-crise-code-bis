import hashlib
import json
import logging
import re
import uuid

logger = logging.getLogger(__name__)


class GeoResolutionBudgetMiddleware:
    """Pose une seule fois par requête le budget de résolutions géo externes (voir
    core.geo_lookup.reset_resolution_budget) — évite qu'une liste touchant des milliers de
    communes/points jamais vus enchaîne autant d'appels HTTP synchrones et fasse dépasser le
    timeout du worker (voir le commentaire détaillé dans geo_lookup.py, incident du 14/09).

    Il pose aussi la langue de la requête : le français (23/11/2026). La langue par défaut du
    serveur était l'anglais, et les messages produits par Django et DRF partaient tels quels
    (« Date has wrong format… » sous un champ de l'application mobile, remonté par un testeur).
    Tout le produit est en français ; les traductions de Django et DRF sont installées. Le
    réglage de fond (LANGUAGE_CODE) est dans config/settings.py ; ici, chaque requête est
    traitée en français quel que soit ce réglage."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.utils import translation

        from .geo_lookup import reset_resolution_budget
        reset_resolution_budget()
        with translation.override("fr"):
            reponse = self.get_response(request)
            reponse.headers.setdefault("Content-Language", "fr")
            return reponse


class AuditTraceMiddleware:
    """Filet de sécurité de la main courante (AuditLog) : garantit qu'AUCUNE requête /api/ ne
    reste sans trace, quelle que soit la méthode HTTP — pas seulement les endpoints où un
    appel audit_log() explicite a été pensé. Une vraie main courante ne doit rien laisser passer
    (consultation d'une fiche, ajout d'une mission à une équipe, upload d'une photo...), pas
    seulement les quelques actions qu'on a pris soin d'instrumenter une par une.

    Générique plutôt qu'ajouté vue par vue : instrumente automatiquement tout endpoint présent
    et futur. Une seule ligne par requête (jamais une par objet renvoyé dans une liste), qui
    porte néanmoins les identifiants de TOUTES les fiches renvoyées (objets_ids, voir
    core/tracabilite.py) : c'est ce qui permet de retrouver qui a vu une fiche donnée. Ne
    double jamais un appel audit_log() déjà fait pendant la même requête par la vue elle-même
    (plus riche, avec un vrai commentaire métier) — audit_log() pose request._audit_log_written
    à True quand il réussit, ce middleware ne fait que combler les trous. N'échoue jamais la
    requête qu'il journalise (audit_log() est lui-même défensif ; la dérivation objet_type/
    objet_id ci-dessous est protégée en plus, car une exception ici casserait TOUTE réponse
    API)."""

    # La relève groupée n'écrit pas de ligne pour elle-même : chacune de ses lectures, rejouée dans
    # toute la pile, écrit la sienne (voir core/releve_groupee.py).
    EXCLUDED_PREFIXES = ('/api/token/', '/api/releve-groupee/')
    # Comptes de service (ponts radio, satellites) : machines qui interrogent l'API en boucle --
    # leurs LECTURES représentaient 90 % de la main courante (~90 000 lignes/jour, 88 % de la
    # base mesuré le 20/10/2026) sans rien apprendre à personne. Leurs écritures restent tracées.
    # ponts : pont-…@assista-crise.local ; satellites : satellite-…@service.assista-crise.local
    SERVICE_ACCOUNT_SUFFIXES = ('@assista-crise.local', '.assista-crise.local')
    ACTION_BY_METHOD = {
        "GET": "LECTURE",
        "HEAD": "LECTURE",
        "POST": "CREATION",
        "PUT": "MODIFICATION",
        "PATCH": "MODIFICATION",
        "DELETE": "SUPPRESSION",
    }

    # Au-delà, une liste n'est plus notée fiche par fiche (une ligne de journal reste lisible) :
    # aucune liste de l'application n'en approche à ce jour (Signalements : 7 000 au plus).
    MAX_OBJETS_PAR_LIGNE = 20_000

    # Consultations répétées à l'identique (30/11/2026) : la relève d'un téléphone relit les mêmes
    # listes chaque minute, soit ~1 300 lignes par heure et par téléphone (1,7 Ko chacune) — un
    # millier de téléphones en crise rempliraient le disque en quelques jours. Une consultation
    # dont la personne a déjà une ligne pour la même adresse, avec exactement les mêmes fiches
    # exposées, depuis moins de 15 min, n'en écrit pas de nouvelle : « qui a vu quoi, et quand »
    # reste entier (toute fiche nouvelle ou disparue, tout changement de périmètre ou de recherche
    # écrit une ligne), seules les redites de minute en minute disparaissent. Le repère gardé en
    # cache n'est fait que d'empreintes : rien de lisible. Réglage AUDIT_LECTURE_DEDOUBLONNAGE_S
    # (0 : une ligne par consultation, comme avant).
    DEDOUBLONNAGE_PAR_DEFAUT_S = 900

    # Battements (12/12/2026) : les ponts radio relèvent leur file de tâches et rapportent
    # télémétrie, contacts et statistiques, un relais ouvert dans un navigateur se signale, tout
    # cela par POST, toutes les quelques secondes. Ces « créations » faisaient 95 % de la main
    # courante (~40 000 lignes par jour) sans rien apprendre à personne. Un battement réussi
    # n'écrit plus qu'une ligne par heure, par compte et par adresse ; ce qui porte une
    # information garde sa ligne : un échec, une tâche réellement prise (liste non vide), la
    # fermeture d'un relais (session nulle) ; l'ouverture est journalisée par la vue elle-même.
    # Réglage AUDIT_BATTEMENT_REGROUPEMENT_S (0 : une ligne par battement, comme avant).
    REGROUPEMENT_BATTEMENTS_PAR_DEFAUT_S = 3600
    BATTEMENTS = re.compile(r"(-prendre|-rapporter-[\w-]+|-synchroniser-contacts|^relais_serie)$")

    def __init__(self, get_response):
        self.get_response = get_response

    @classmethod
    def _est_battement(cls, request, response, action_name):
        """Vrai pour un battement réussi sans information propre (voir BATTEMENTS)."""
        if request.method != "POST" or response.status_code >= 400 \
                or not cls.BATTEMENTS.search(action_name or ""):
            return False
        data = getattr(response, 'data', None)
        if action_name.endswith("-prendre") and data:
            return False  # une tâche a vraiment été prise : c'est une action
        if action_name == "relais_serie" and not (isinstance(data, dict) and data.get("session")):
            return False  # fermeture : à noter
        return True

    @classmethod
    def _delai_battements(cls):
        from django.conf import settings
        return getattr(settings, 'AUDIT_BATTEMENT_REGROUPEMENT_S', cls.REGROUPEMENT_BATTEMENTS_PAR_DEFAUT_S)

    @classmethod
    def _battement_deja_note(cls, request):
        """Vrai si ce battement a déjà sa ligne depuis moins d'une heure (et pose le repère
        sinon). Jamais d'exception : en cas de doute, on écrit la ligne."""
        try:
            delai = cls._delai_battements()
            user = getattr(request, 'user', None)
            if not delai or user is None or not user.is_authenticated:
                return False
            from .cache_partage import cache as cache_partage
            from .permissions import get_active_environment
            cle = "audit-battement:" + hashlib.sha256("|".join([
                str(user.pk), get_active_environment(request) or "", request.path,
            ]).encode()).hexdigest()
            cache = cache_partage()
            if cache.get(cle):
                return True
            cache.set(cle, 1, delai)
        except Exception:
            logger.exception("Regroupement des battements indisponible (%s %s)", request.method, request.path)
        return False

    @classmethod
    def _deja_notee(cls, request, response, trace, action_code):
        """Vrai si cette consultation redit à l'identique une ligne de moins de 15 min (et note
        l'empreinte sinon). Jamais d'exception : en cas de doute, on écrit la ligne."""
        try:
            from django.conf import settings
            delai = getattr(settings, 'AUDIT_LECTURE_DEDOUBLONNAGE_S', cls.DEDOUBLONNAGE_PAR_DEFAUT_S)
            user = getattr(request, 'user', None)
            if not delai or action_code != "LECTURE" or response.status_code >= 400 \
                    or user is None or not user.is_authenticated:
                return False
            from .cache_partage import cache as cache_partage
            from .permissions import get_active_environment
            cache = cache_partage()
            adresse = hashlib.sha256("|".join([
                str(user.pk), get_active_environment(request) or "", request.path,
                request.META.get('QUERY_STRING', ''),
            ]).encode()).hexdigest()
            contenu = hashlib.sha256(json.dumps([
                trace['objet_type'], str(trace['objet_id'] or ''), sorted(trace['objets_ids'] or []),
                str(trace['exposition'] or ''), str(trace['perimetre'] or ''), str(trace['crise'] or ''),
                trace['recherche'] or '',
            ], default=str).encode()).hexdigest()
            cle = f"audit-lecture:{adresse}"
            if cache.get(cle) == contenu:
                return True
            cache.set(cle, contenu, delai)
        except Exception:
            logger.exception("Dédoublonnage de la main courante indisponible (%s %s)", request.method, request.path)
        return False

    def __call__(self, request):
        response = self.get_response(request)
        if (
            request.method in self.ACTION_BY_METHOD
            and request.path.startswith('/api/')
            and not request.path.startswith(self.EXCLUDED_PREFIXES)
        ):
            if getattr(request, '_audit_log_written', False):
                self._enrichir_ligne_explicite(request, response)
            elif self._sonde_ancien_satellite(request):
                self._log_sonde(request)
            elif self._jeton_expire(request, response):
                pass
            elif not self._lecture_compte_service(request):
                self._log(request, response)
        return response

    def _sonde_ancien_satellite(self, request):
        """Lecture anonyme de la racine /api/ : c'est ainsi que les satellites installés avant le
        22/10/2026 vérifient que le central répond (toutes les 30 s). Désormais ils appellent
        /api/sonde/ en s'identifiant (voir SondeView) ; en attendant leur mise à jour, même
        traitement : une vérification de fonctionnement, pas une consultation en échec."""
        user = getattr(request, 'user', None)
        return (
            request.path == '/api/' and request.method in ('GET', 'HEAD')
            and not (user is not None and user.is_authenticated)
        )

    def _jeton_expire(self, request, response):
        """401 sur un jeton AUTHENTIQUE mais expire (04/12/2026) : les ponts et satellites
        gardent leur jeton jusqu'au refus, puis se reauthentifient aussitot. Ce n'est ni une
        tentative d'acces ni une panne ; la main courante en affichait des dizaines par heure,
        en rouge, sous « Systeme / anonyme ». Un jeton falsifie ou illisible reste journalise."""
        if response.status_code != 401:
            return False
        entete = request.META.get('HTTP_AUTHORIZATION', '')
        if not entete.startswith('Bearer '):
            return False
        try:
            from rest_framework_simplejwt.exceptions import TokenBackendExpiredToken
            from rest_framework_simplejwt.state import token_backend
            token_backend.decode(entete[7:].strip(), verify=True)
        except TokenBackendExpiredToken:
            return True
        except Exception:
            return False
        return False

    def _log_sonde(self, request):
        try:
            from .audit import audit_log
            audit_log(
                request=request, action_code="VERIFICATION", objet_type="sonde",
                commentaire="Vérification de fonctionnement — source non identifiée (racine /api/, satellite pas encore à jour)",
                compte_systeme=True,
            )
        except Exception:
            logger.exception("Échec de la journalisation d'une sonde (%s %s)", request.method, request.path)

    def _lecture_compte_service(self, request):
        if self.ACTION_BY_METHOD[request.method] != "LECTURE":
            return False
        user = getattr(request, 'user', None)
        if user is None or not user.is_authenticated:
            return False
        # Adresse de service ET drapeau ou satellite (23/12/2026) : voir tracabilite.
        from .tracabilite import est_compte_systeme
        return est_compte_systeme(user)

    def _trace(self, request, response):
        """Ce que la requête a exposé, d'après la réponse elle-même (voir core/tracabilite.py) :
        type et identifiant(s) des fiches, nature de l'exposition, périmètre de crise et
        paramètres de recherche. Un dict prêt pour audit_log() ; None hors vue résolue."""
        from .tracabilite import (
            MODELES_NON_TRACES, Exposition, coordonnees_retirees, motif_export, objets_exposes,
            parametres_recherche, perimetre_de,
        )

        resolver_match = getattr(request, 'resolver_match', None)
        if resolver_match is None:
            return None

        view_cls = getattr(resolver_match.func, 'cls', None)
        queryset = getattr(view_cls, 'queryset', None)
        modele = queryset.model if queryset is not None else None
        objet_type = modele.__name__ if modele is not None else (resolver_match.url_name or request.path)

        # resolver_match.kwargs['pk'] n'est PAS garanti être un UUID valide : une URL mal
        # formée (typo, ancien lien, méthode non supportée) peut matcher la route
        # générique "détail" d'un ViewSet avec n'importe quel segment en guise de pk (ex:
        # POST /api/users/creer_mon_institution/ -- faute de frappe pour l'action réelle,
        # hyphénée -- capture "creer_mon_institution" comme pk) -- AuditLog.objet_id est un
        # UUIDField, le passer tel quel fait planter audit_log() (`to_python` lève
        # ValidationError avant même d'atteindre la base). Repéré le 08/10 : ce plantage
        # était jusqu'ici avalé silencieusement par le except plus bas ET par la config de
        # logging par défaut de Django (voir LOGGING, config/settings.py) -- depuis l'ajout
        # de l'alerte mail_admins/Matrix sur toute erreur, il déclenchait une fausse alerte
        # à chaque URL mal formée de ce type.
        pk_brut = resolver_match.kwargs.get('pk')
        try:
            objet_id = uuid.UUID(str(pk_brut)) if pk_brut is not None else None
        except (ValueError, AttributeError, TypeError):
            objet_id = None

        trace = {
            'objet_type': objet_type, 'objet_id': objet_id, 'objets_ids': None,
            'exposition': None, 'perimetre': None, 'crise': None, 'recherche': None,
        }
        # Le reste lit une réponse dont la forme varie d'un endpoint à l'autre : protégé à part,
        # une forme inattendue ne doit coûter que ces compléments, jamais la ligne elle-même.
        try:
            # Réponse DRF réussie seulement : une erreur n'a rien exposé.
            data = getattr(response, 'data', None) if response.status_code < 400 else None
            lecture = self.ACTION_BY_METHOD[request.method] == "LECTURE"

            objets_ids = []
            if data is not None and objet_type not in MODELES_NON_TRACES:
                objets_ids, nature = objets_exposes(data)
                if lecture and nature:
                    trace['exposition'] = nature
                    vue = (getattr(response, 'renderer_context', None) or {}).get('view')
                    if nature == Exposition.LISTE and motif_export(request):
                        trace['exposition'] = Exposition.EXPORT
                    elif nature == Exposition.LISTE and coordonnees_retirees(request, vue, objet_type):
                        trace['exposition'] = Exposition.LISTE_SANS_COORDONNEES
                objets_ids = objets_ids[:self.MAX_OBJETS_PAR_LIGNE]
                trace['objets_ids'] = objets_ids or None
            if objet_id is None and len(objets_ids) == 1:
                # fiche ouverte sans pk dans l'URL, ou création : l'objet est connu par la réponse
                trace['objet_id'] = uuid.UUID(objets_ids[0])

            trace['perimetre'], trace['crise'] = perimetre_de(modele, data, request)
            trace['recherche'] = parametres_recherche(request)
        except Exception:
            logger.exception("Traçabilité incomplète (%s %s)", request.method, request.path)
        return trace

    def _log(self, request, response):
        try:
            from .audit import audit_log

            trace = self._trace(request, response)
            if trace is None:
                return

            from .tracabilite import Exposition

            resolver_match = request.resolver_match
            action_name = resolver_match.url_name or ''
            action_code = self.ACTION_BY_METHOD[request.method]
            # Une liste relue pour produire un fichier (?motif=export) est un export, pas une
            # simple consultation : même action que les exports serveur.
            if trace['exposition'] == Exposition.EXPORT:
                action_code = "EXPORT"
            verbe = {"LECTURE": "Consultation", "CREATION": "Création", "MODIFICATION": "Modification",
                     "SUPPRESSION": "Suppression", "EXPORT": "Export"}[action_code]
            if self._deja_notee(request, response, trace, action_code):
                return
            battement = self._est_battement(request, response, action_name)
            if battement and self._battement_deja_note(request):
                return
            commentaire = f"{verbe} ({action_name})" if action_name else verbe
            if battement and self._delai_battements():
                commentaire += " — battement, une ligne par heure"
            if request.META.get("assista.releve_groupee"):
                commentaire += " — relève groupée"

            audit_log(
                request=request,
                action_code=action_code,
                commentaire=commentaire,
                succes=response.status_code < 400,
                **trace,
            )
        except Exception:
            logger.exception("Échec de la journalisation automatique (%s %s)", request.method, request.path)

    def _enrichir_ligne_explicite(self, request, response):
        """La vue a écrit sa propre ligne (commentaire métier plus riche) : on la complète avec
        ce que seule la réponse révèle -- fiches exposées, périmètre, recherche -- sans jamais
        écraser ce que la vue a renseigné elle-même. Les fiches ne sont ajoutées que si elles
        sont du type annoncé par la ligne, pour ne pas attribuer à un objet ce qui en concerne
        un autre (une action sur un satellite qui renverrait des comptes, par exemple)."""
        try:
            from .models import AuditLog

            ligne = getattr(request, '_audit_log_ligne', None)
            if ligne is None:
                return
            trace = self._trace(request, response)
            if trace is None:
                return

            maj = {}
            if trace['objet_type'] == ligne.objet_type:
                if not ligne.objets_ids and trace['objets_ids']:
                    maj['objets_ids'] = trace['objets_ids']
                if ligne.exposition is None and trace['exposition']:
                    maj['exposition'] = trace['exposition']
            if ligne.perimetre is None and trace['perimetre']:
                maj['perimetre'] = trace['perimetre']
                if ligne.crise_id is None and trace['crise']:
                    maj['crise_id'] = trace['crise']
            if ligne.recherche is None and trace['recherche']:
                maj['recherche'] = trace['recherche']
            if maj:
                AuditLog.objects.filter(pk=ligne.pk).update(**maj)
        except Exception:
            logger.exception("Échec du complément de main courante (%s %s)", request.method, request.path)


class FichiersInertesMiddleware:
    """Un fichier servi ne repart jamais sous un type que le navigateur exécute (22/12/2026).

    Les vues rendent des `FileResponse` dont Django déduit le type du NOM du fichier, et ce nom
    garde l'extension choisie par le déposant : une pièce déposée sous `diplome.html` repartait
    en `text/html`, puis s'ouvrait dans un onglet du site avec la session de celui qui la
    vérifie. Tout fichier de type actif (HTML, SVG, XML, script, feuille de style) ou sans type
    part désormais en téléchargement inerte, quelle que soit la vue."""

    TYPES_ACTIFS = frozenset({
        "text/html", "application/xhtml+xml", "image/svg+xml", "text/xml", "application/xml",
        "text/javascript", "application/javascript", "application/x-javascript", "text/css",
        "application/x-shockwave-flash",
    })

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.http import FileResponse

        response = self.get_response(request)
        # Un fichier : une `FileResponse`, ou une réponse qui se présente comme un fichier
        # (Content-Disposition), quelle que soit la classe qui la porte.
        if isinstance(response, FileResponse) or response.has_header("Content-Disposition"):
            nature = (response.get("Content-Type") or "").split(";")[0].strip().lower()
            if not nature or nature in self.TYPES_ACTIFS or nature.endswith(("+xml", "/xml")):
                response["Content-Type"] = "application/octet-stream"
                if not (response.get("Content-Disposition") or "").lower().startswith("attachment"):
                    response["Content-Disposition"] = "attachment"
            response["X-Content-Type-Options"] = "nosniff"
        return response


class NoCacheApiMiddleware:
    """Empêche toute mise en cache (navigateur ou intermédiaire) des réponses `/api/` : une même
    URL (ex: `GET /api/users/`) renvoie un contenu différent selon l'en-tête `X-Environment`
    (masquage email/téléphone en zone DEMO, voir `UserSerializer.to_representation` et
    consorts) — sans ceci, une réponse PROD mise en cache pourrait être resservie telle quelle
    après bascule en DEMO (ou l'inverse), exposant de vraies coordonnées pendant une
    démonstration. `Vary` seul ne suffit pas : beaucoup de caches ignorent les en-têtes hors
    liste standard, `Cache-Control: no-store` est la garantie robuste."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # Seule exception : une vue qui le déclare (`response.cache_public = True`), pour une
        # réponse publique, sans rien de personnel, qui NE DÉPEND PAS de X-Environment. Seule
        # BrandingView le fait (19/11/2026) : la charte suit le nom de domaine, jamais la zone,
        # et elle est demandée à chaque ouverture du site.
        if request.path.startswith('/api/') and getattr(response, 'cache_public', False):
            return response
        if request.path.startswith('/api/'):
            response['Cache-Control'] = 'no-store'
            existing_vary = response.get('Vary', '')
            vary_parts = [v.strip() for v in existing_vary.split(',') if v.strip()]
            if 'X-Environment' not in vary_parts:
                vary_parts.append('X-Environment')
            response['Vary'] = ', '.join(vary_parts)
        return response


class BrouillonsEnvoiMiddleware:
    """Annonce en en-tête de réponse les brouillons retenus pour relecture pendant la requête.

    Raison d'être : permettre à l'interface d'ouvrir la fenêtre de relecture **sans qu'aucun des
    25 endpoints concernés ne change de contrat**. `send_branded_mail` dépose les identifiants
    sur la requête (voir core/brouillons_envoi.py), ce middleware les pose en en-tête, et un
    intercepteur HTTP côté Angular ouvre la fenêtre. Sans cela, il faudrait ajouter un champ à
    25 réponses d'API, ou faire interroger la liste des brouillons après chaque action.

    Même motif que `AuditTraceMiddleware`, qui lit déjà ce que `audit_log` dépose sur la requête.

    N'échoue JAMAIS la réponse : une exception ici casserait l'action qui vient de réussir, pour
    une commodité d'affichage. Le brouillon reste de toute façon dans la liste à relire.
    """

    EN_TETE = "X-Brouillons-Envoi"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        try:
            identifiants = getattr(request, '_brouillons_envoi', None)
            if identifiants:
                response[self.EN_TETE] = ",".join(identifiants)
        except Exception:
            logger.debug("En-tête des brouillons d'envoi non posé.", exc_info=True)
        return response
