# Réseau radio : relais, comptes MQTT, couverture, accès radio, rattachement de nœuds, carte fédérée.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.decorators import action
from rest_framework.views import APIView
from rest_framework import viewsets, status, generics, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime
import secrets
from .audit import audit_log
from .permissions import EstComptePont, PeutAccederRadio, get_active_environment
from django.contrib.gis.geos import Point
from .views_socle import EnvironmentScopedViewSetMixin, _logger_sync
from .views_mesh_commun import _EstAdministrateurReel
from .views_meshcore import enregistrer_compteurs_meshcore
from .views_meshtastic import enregistrer_telemetrie_meshtastic
from .models import (
    DemandeAccesRadio,
    RattachementNoeudRadio,
    TacheAdminMeshCore,
    TypeTacheAdminMeshCore,
    NiveauAccesRadio,
    StatutDemandeAccesRadio,
    UserRole,
    User,
    CompteMqtt,
    CalibrationRadio,
    CouvertureRadioSite,
    StatutCouvertureRadio,
    Mission,
    DernierePositionUtilisateur,
    SalonMatrixEquipe,
    SalonMatrixMission,
    SalonMatrixInstitution,
    HistoriquePositionUtilisateur,
)
from .serializers import (
    SalonMatrixMissionSerializer,
    DemandeAccesRadioSerializer,
    RattachementNoeudRadioSerializer,
    CompteMqttSerializer,
    CalibrationRadioSerializer,
    CouvertureRadioSiteSerializer,
    SalonMatrixEquipeSerializer,
    SalonMatrixInstitutionSerializer,
)


class RelaisSerieView(APIView):
    """Ouvrir, maintenir et fermer un relais radio depuis un navigateur.

    Voir `core/relais_navigateur.py` pour le pourquoi. Le navigateur appelle ensuite les MÊMES
    endpoints que les ponts Python (`/messages-meshcore/…`, `/messages-meshtastic/…`) — ils
    existent et sont éprouvés ; cette vue ne gère que la session et l'identification.

    - `GET`  : les radios que je peux relayer (deux protocoles), et mes relais vivants.
    - `POST` : `{protocole, identite?, compagnon?, noeud?, transport?, fermer?}`.

    **Le cas nominal est `identite` seule** : le navigateur a lu sur la radio sa clé publique
    (MeshCore) ou son numéro de nœud (Meshtastic), et le serveur retrouve ou crée le companion.
    `compagnon` et `noeud` restent pour le bouton d'une ligne précise ; l'identité, si elle est
    fournie, est alors vérifiée contre la radio attendue.

    Un seul point d'entrée plutôt que trois actions : un battement est la même opération qu'une
    ouverture sur une session déjà vivante.
    """

    permission_classes = [permissions.IsAuthenticated]

    @staticmethod
    def _decrire(compagnon, genre="compagnon"):
        from .relais_navigateur import protocole_de

        return {
            "id": str(compagnon.id),
            "genre": genre,
            "protocole": protocole_de(compagnon),
            "nom": compagnon.nom,
            "institution_nom": compagnon.institution.nom if compagnon.institution_id else "",
            "connexion_type": compagnon.connexion_type,
        }

    def get(self, request):
        from .relais_navigateur import (
            SECONDES_AVANT_SESSION_MORTE, fermer_sessions_mortes, mes_sessions,
            protocole_du_noeud, radios_relayables,
        )

        fermer_sessions_mortes()
        # Correction du 14/11/2026 : la liste était pré-filtrée sur ContactInstitution, ce qui
        # contredisait `peut_relayer`. C'est `radios_relayables` qui décide, au même endroit que
        # l'autorisation.
        compagnons, noeuds = radios_relayables(request.user)
        radios = [self._decrire(c) for c in compagnons]
        for noeud in noeuds:
            protocole = protocole_du_noeud(noeud)
            libelle = (getattr(noeud, "nom_noeud", "") or "").strip()
            if not libelle:
                libelle = (f"Mon nœud {noeud.pubkey_hex[:8]}…" if protocole == "MESHCORE"
                           else f"Mon nœud !{noeud.node_num:08x}")
            radios.append({
                "id": str(noeud.id), "genre": "noeud", "protocole": protocole,
                "nom": libelle, "institution_nom": "", "connexion_type": "",
            })

        sessions = [{
            "session": str(s.id),
            "compagnon": str(s.radio.id),
            "protocole": "MESHTASTIC" if s.compagnon_meshtastic_id else "MESHCORE",
            "nom": s.radio.nom,
            "transport": s.transport,
            "ouverte_le": s.ouverte_le,
            "trames_recues": s.trames_recues,
            "trames_envoyees": s.trames_envoyees,
        } for s in mes_sessions(request.user)]

        return Response({
            "compagnons": radios,
            "sessions": sessions,
            # Le navigateur en déduit sa cadence de battement : il doit battre nettement plus
            # souvent que ce délai, sinon il se fait fermer en pleine activité.
            "secondes_avant_session_morte": SECONDES_AVANT_SESSION_MORTE,
        })

    def post(self, request):
        from .models import NoeudMeshUtilisateur, NoeudUtilisateurMeshtastic
        from .relais_navigateur import (
            MESHCORE, MESHTASTIC, PROTOCOLES, RelaisRefuse, battre, compagnon_par_id, fermer,
            identifier, ouvrir, protocole_de, session_active, verifier_identite,
        )

        protocole = (request.data.get("protocole") or MESHCORE).upper()
        if protocole not in PROTOCOLES:
            return Response({"error": "Protocole radio inconnu."},
                            status=status.HTTP_400_BAD_REQUEST)
        identite = request.data.get("identite")
        compagnon_id = request.data.get("compagnon")
        noeud_id = request.data.get("noeud")
        veut_fermer = bool(request.data.get("fermer"))
        environnement = get_active_environment(request)
        cree = False

        try:
            if compagnon_id:
                compagnon = compagnon_par_id(compagnon_id, protocole)
                if compagnon is None or not compagnon.actif:
                    return Response({"error": "Radio inconnue."},
                                    status=status.HTTP_404_NOT_FOUND)
                if identite and not veut_fermer:
                    verifier_identite(compagnon, identite)
            elif noeud_id:
                modele_noeud = (NoeudUtilisateurMeshtastic if protocole == MESHTASTIC
                                else NoeudMeshUtilisateur)
                noeud = modele_noeud.objects.filter(
                    pk=noeud_id, utilisateur=request.user, actif=True).first()
                if noeud is None:
                    return Response({"error": "Nœud inconnu."},
                                    status=status.HTTP_404_NOT_FOUND)
                if veut_fermer:
                    # Fermer ne doit jamais rien créer : un nœud jamais démarré n'a pas de
                    # session, et c'est un succès, pas une erreur.
                    from .relais_navigateur import _compagnon_existant
                    cle = ({"pubkey_hex": noeud.pubkey_hex} if protocole == MESHCORE
                           else {"node_num": noeud.node_num})
                    compagnon = _compagnon_existant(protocole, cle)
                    if compagnon is None:
                        return Response({"session": None})
                else:
                    # L'identité du nœud déclaré tient lieu d'identité rapportée ; si la radio a
                    # aussi parlé, c'est la sienne qui fait foi et elle doit concorder.
                    declaree = ({"pubkey_hex": noeud.pubkey_hex, "nom": noeud.nom_noeud or ""}
                                if protocole == MESHCORE
                                else {"node_num": noeud.node_num,
                                      "nom": getattr(noeud, "nom_noeud", "") or ""})
                    compagnon, cree = identifier(request.user, protocole, declaree, environnement)
                    if identite:
                        verifier_identite(compagnon, identite)
            elif identite:
                if veut_fermer:
                    return Response({"session": None})
                compagnon, cree = identifier(request.user, protocole, identite, environnement)
            else:
                return Response({"error": "Indiquez la radio : son identité, un companion ou "
                                          "un nœud."}, status=status.HTTP_400_BAD_REQUEST)
        except RelaisRefuse as refus:
            return Response({"error": str(refus)}, status=status.HTTP_403_FORBIDDEN)

        if protocole_de(compagnon) != protocole:
            return Response({"error": "Cette radio n'est pas du protocole annoncé."},
                            status=status.HTTP_400_BAD_REQUEST)

        if cree:
            audit_log(
                request=request, action_code="CREATION",
                objet_type=type(compagnon).__name__, objet_id=compagnon.id,
                commentaire=(f"Radio {protocole} « {compagnon.nom} » déclarée comme passerelle "
                             f"depuis un navigateur."),
            )

        if veut_fermer:
            session = session_active(request.user, compagnon)
            if session is not None:
                fermer(session, "Fermée par l'utilisateur")
                audit_log(
                    request=request, action_code="MODIFICATION",
                    objet_type="SessionRelaisNavigateur", objet_id=session.id,
                    commentaire=f"Relais de « {compagnon.nom} » fermé depuis le navigateur.",
                )
            return Response({"session": None})

        deja = session_active(request.user, compagnon)
        session, erreur = ouvrir(
            request.user, compagnon, environnement,
            user_agent=request.META.get("HTTP_USER_AGENT", ""),
            transport=(request.data.get("transport") or "USB").upper(),
        )
        if erreur:
            return Response({"error": erreur}, status=status.HTTP_403_FORBIDDEN)

        # Compteurs rapportés par le navigateur à chaque battement : ils ne servent qu'à
        # montrer que le relais fait quelque chose, on les accepte donc tels quels sans en
        # faire une source de vérité.
        for champ in ("trames_recues", "trames_envoyees"):
            valeur = request.data.get(champ)
            if isinstance(valeur, int) and valeur >= 0:
                setattr(session, champ, valeur)
        # Émission brute (03/12/2026) : un relais à jour l'annonce ; un ancien relais non.
        brut = request.data.get("emission_brute") is True
        if session.emission_brute != brut:
            session.emission_brute = brut
            session.save(update_fields=["emission_brute"])
        battre(session)
        session.save(update_fields=["trames_recues", "trames_envoyees"])

        if deja is None:
            audit_log(
                request=request, action_code="CREATION",
                objet_type="SessionRelaisNavigateur", objet_id=session.id,
                commentaire=(f"Relais de « {compagnon.nom} » ouvert depuis un navigateur "
                             f"({session.transport})."),
            )

        reponse = {
            "session": str(session.id),
            "compagnon": str(compagnon.id),
            "protocole": protocole,
            "nom": compagnon.nom,
            "cree": cree,
        }
        if compagnon.institution_id is None:
            # Le relais fonctionne quand même — le propriétaire est reconnu par l'identité de
            # son nœud — mais la radio n'est rattachée à personne, donc aucun collègue ne pourra
            # la reprendre. On le dit plutôt que de le laisser découvrir.
            reponse["avertissement"] = (
                "Cette radio n'est rattachée à aucune institution : vous êtes seul à pouvoir "
                "la relayer. Choisissez votre institution active pour qu'elle devienne une "
                "passerelle de l'institution."
            )
        return Response(reponse)


def _compagnon_relaye_par(request, compagnon_id):
    """Le companion Meshtastic que CETTE personne relaie en ce moment, ou None.

    Le plan de canaux et l'annonce ne se demandent que pour une radio qu'on tient : c'est la
    personne qui a la radio en main qui décide de ce qu'on y écrit."""
    from .relais_navigateur import compagnon_par_id, session_active

    compagnon = compagnon_par_id(compagnon_id, "MESHTASTIC")
    if compagnon is None:
        return None
    if getattr(request.user, "type", None) == UserRole.ADMINISTRATOR:
        return compagnon
    return compagnon if session_active(request.user, compagnon) is not None else None


class RelaisPlanCanauxView(APIView):
    """Le plan de canaux proposé au branchement d'une radio Meshtastic (core/canaux_locaux.py).

    `GET ?compagnon=<id>` : `Fr_Balise`, `Fr_EMCOM`, puis le canal de chaque crise en cours de la
    commune et le canal de la commune — créés au premier besoin, clé publique par défaut. Le
    navigateur compare avec les emplacements de la radio et propose ; rien n'est écrit sans
    l'accord de la personne.

    Les clés renvoyées sont publiques par construction (voir `plan_canaux`) : aucun secret ne
    passe par ici, et la frontière de `EstComptePont` reste entière."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from .canaux_locaux import (
            AVERTISSEMENT_NON_CHIFFRE, EMPLACEMENTS_MESHTASTIC, est_isolee, plan_canaux,
        )

        compagnon = _compagnon_relaye_par(request, request.query_params.get("compagnon"))
        if compagnon is None:
            return Response({"error": "Vous ne relayez pas cette radio."},
                            status=status.HTTP_403_FORBIDDEN)
        canaux = plan_canaux(compagnon, get_active_environment(request))
        cibles = {e["canal"] for e in canaux if e.get("canal")}
        return Response({
            "canaux": canaux,
            "emplacements": EMPLACEMENTS_MESHTASTIC,
            "isolee": est_isolee(compagnon),
            "avertissement": AVERTISSEMENT_NON_CHIFFRE,
            # Seulement vers des canaux encore au plan : une crise close ne garde pas sa traduction.
            "correspondances": {nom: canal for nom, canal in (compagnon.correspondances_canaux or {}).items()
                                if canal in cibles},
        })


class RelaisCorrespondancesCanauxView(APIView):
    """Enregistre les correspondances d'une radio (`POST {compagnon, correspondances}`) :
    `{"alerte": "<id du canal de la commune>", ...}` — tel canal présent sur la radio EST tel
    canal d'Assista-Crise, sans rien réécrire sur la radio (19/11/2026, « une forme de mapping
    translate »). Remplace l'ensemble. Seulement par la personne qui tient la radio, et seulement
    vers un canal du plan de CETTE radio. Tracé dans la main courante."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from .canaux_locaux import plan_canaux

        compagnon = _compagnon_relaye_par(request, request.data.get("compagnon"))
        if compagnon is None:
            return Response({"error": "Vous ne relayez pas cette radio."},
                            status=status.HTTP_403_FORBIDDEN)
        demandees = request.data.get("correspondances") or {}
        if not isinstance(demandees, dict):
            return Response({"error": "Correspondances illisibles."}, status=status.HTTP_400_BAD_REQUEST)
        canaux = plan_canaux(compagnon, get_active_environment(request))
        par_id = {e["canal"]: e for e in canaux if e.get("canal")}
        propres, cibles_vues = {}, set()
        for nom, canal in demandees.items():
            nom = str(nom or "").strip().lower()
            if not nom or len(nom) > 11:
                return Response({"error": f"Nom de canal invalide : « {nom} »."}, status=status.HTTP_400_BAD_REQUEST)
            if canal not in par_id:
                return Response({"error": f"« {nom} » ne peut être relié qu'à un canal du plan de cette radio."},
                                status=status.HTTP_400_BAD_REQUEST)
            if canal in cibles_vues:
                return Response({"error": f"Le canal « {par_id[canal]['nom']} » est relié deux fois."},
                                status=status.HTTP_400_BAD_REQUEST)
            cibles_vues.add(canal)
            propres[nom] = canal
        compagnon.correspondances_canaux = propres
        compagnon.save(update_fields=["correspondances_canaux"])
        resume = ", ".join(f"{nom} = {par_id[c]['nom']}" for nom, c in propres.items()) or "aucune"
        audit_log(request=request, action_code="MODIFICATION", objet_type="CompagnonMeshtastic",
                  objet_id=compagnon.id,
                  commentaire=f"Correspondances de canaux de « {compagnon.nom} » : {resume}")
        return Response({"correspondances": propres})


class RelaisMesuresView(APIView):
    """Mesures d'une radio relayée par le navigateur (19/11/2026), chaque minute : mêmes
    formats et même traitement que pour les ponts (`POST {protocole, compagnon, …}`).

    - MeshCore : `observations` (trames entendues avec leur SNR) -> liaisons, chemins, trafic ;
    - Meshtastic : `mesures` (télémétrie) et `compteurs` (paquets par type).

    Seulement par la personne qui relaie cette radio en ce moment : ces lignes dessinent la
    carte radio, un compte quelconque ne doit pas pouvoir y inventer un réseau."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from .relais_navigateur import compagnon_par_id, session_active

        protocole = request.data.get("protocole")
        if protocole not in ("MESHCORE", "MESHTASTIC"):
            return Response({"error": "Protocole inconnu."}, status=status.HTTP_400_BAD_REQUEST)
        compagnon = compagnon_par_id(request.data.get("compagnon"), protocole)
        if compagnon is None or session_active(request.user, compagnon) is None:
            return Response({"error": "Vous ne relayez pas cette radio."}, status=status.HTTP_403_FORBIDDEN)
        if protocole == "MESHTASTIC":
            return Response(enregistrer_telemetrie_meshtastic(compagnon, request.data))

        from .observations_meshcore import ingerer_trames
        trames = request.data.get("observations")
        if not isinstance(trames, list):
            return Response({"error": "'observations' doit être une liste."}, status=status.HTTP_400_BAD_REQUEST)
        if not compagnon.pubkey_hex:
            return Response({"error": "Clé publique de la radio encore inconnue."}, status=status.HTTP_409_CONFLICT)
        maintenant = timezone.now()
        compteurs = {}
        resume = ingerer_trames(trames[:5000], compagnon.pubkey_hex, compagnon.environment, maintenant, compteurs)
        enregistrer_compteurs_meshcore(compagnon.pubkey_hex, compteurs, compagnon.environment, maintenant)
        return Response(resume)


class RelaisAnnonceView(APIView):
    """Annonce sur `Fr_EMCOM` les noms des canaux de crise et de commune, par CETTE passerelle
    seulement (`POST {compagnon}`). Voir `canaux_locaux.annoncer` : le message est ciblé sur la
    passerelle, aucune autre ne le reçoit dans sa file ; et pas plus d'une annonce par
    demi-heure, EMCOM étant un canal d'urgence partagé."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from .canaux_locaux import annoncer

        compagnon = _compagnon_relaye_par(request, request.data.get("compagnon"))
        if compagnon is None:
            return Response({"error": "Vous ne relayez pas cette radio."},
                            status=status.HTTP_403_FORBIDDEN)
        message, raison = annoncer(compagnon, request.user, get_active_environment(request))
        if message is None:
            return Response({"annonce": None, "raison": raison})
        audit_log(
            request=request, action_code="CREATION", objet_type="MessageCanalMeshtastic",
            objet_id=message.id,
            commentaire=f"Canaux annoncés sur Fr_EMCOM par « {compagnon.nom} » : {message.contenu}",
        )
        return Response({"annonce": message.contenu})


class FederationCarteLiveView(APIView):
    """Relais d'infrastructure au format de fédération de carte-live-meshtastic.

    `AllowAny` : la fédération fonctionne par récupération anonyme entre instances, c'est le
    format. Ce que cet endpoint publie est donc volontairement restreint à de l'INFRASTRUCTURE
    (jamais un companion ni un capteur, qui peuvent être le terminal d'une personne), et il est
    **désactivé par défaut** — voir core/federation_carte_live.py pour le détail des deux
    décisions.

    Pas de pagination : le format attend un document unique, et leurs consommateurs plafonnent
    de toute façon à 500 relais à la lecture."""

    permission_classes = [AllowAny]

    def get(self, request):
        if not getattr(settings, "FEDERATION_CARTE_LIVE", False):
            return Response(
                {"detail": "Fédération non activée sur cette instance."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        from .federation_carte_live import construire_payload
        return Response(construire_payload(get_active_environment(request)))


class CompteMqttViewSet(viewsets.ModelViewSet):
    """Comptes du broker MQTT, administrables depuis /admin/comptes-mqtt.

    Réservé aux administrateurs au sens du rôle RÉEL (pas le rôle effectif de la zone démo, comme
    pour la supervision technique) : un compte MQTT donne accès au trafic radio de l'institution,
    ce n'est pas une donnée de démonstration.

    Après chaque écriture, les fichiers lus par le broker sont réécrits (core/mqtt_comptes.py) et
    celui-ci les relit de lui-même. Si le dossier partagé n'est pas configuré (dev, satellite),
    l'écriture est simplement sautée : le compte existe en base, le broker garde ses fichiers
    amorcés. Jamais d'échec bloquant pour autant.

    Pas de pagination ni de filtre de zone : il n'y a qu'un broker par machine et une poignée de
    comptes."""

    queryset = CompteMqtt.objects.all()
    serializer_class = CompteMqttSerializer
    permission_classes = [_EstAdministrateurReel]

    def _appliquer(self):
        """Réécrit les fichiers du broker. Une erreur d'écriture est journalisée mais ne fait pas
        échouer la requête : le compte est bien enregistré, et le prochain changement réessaiera.
        Le contraire laisserait l'appelant croire que rien n'a été fait."""
        from .mqtt_comptes import ecrire_fichiers
        try:
            return ecrire_fichiers()
        except Exception:
            _logger_sync.exception("Écriture des fichiers de comptes MQTT impossible")
            return False

    def perform_create(self, serializer):
        if not serializer.validated_data.get('mot_de_passe'):
            # Mot de passe engendré côté serveur plutôt que saisi : il n'a pas à être mémorisable,
            # il est recopié dans la configuration d'un boîtier.
            serializer.validated_data['mot_de_passe'] = secrets.token_urlsafe(24)
        compte = serializer.save()
        audit_log(
            request=self.request, action_code="CREATION", objet_type="CompteMqtt",
            objet_id=str(compte.id), commentaire=f"Compte MQTT « {compte.nom} » ({compte.role}) créé.",
        )
        self._appliquer()

    def perform_update(self, serializer):
        compte = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION", objet_type="CompteMqtt",
            objet_id=str(compte.id), commentaire=f"Compte MQTT « {compte.nom} » modifié.",
        )
        self._appliquer()

    def perform_destroy(self, instance):
        if instance.infrastructure:
            raise ValidationError(
                "Ce compte est nécessaire au fonctionnement du broker (supervision ou pont) et "
                "ne peut pas être supprimé depuis l'interface."
            )
        nom = instance.nom
        audit_log(
            request=self.request, action_code="SUPPRESSION", objet_type="CompteMqtt",
            objet_id=str(instance.id), commentaire=f"Compte MQTT « {nom} » supprimé.",
        )
        instance.delete()
        self._appliquer()

    @action(detail=True, methods=['get'], url_path='mot-de-passe')
    def mot_de_passe(self, request, pk=None):
        """Révèle le mot de passe, pour pouvoir configurer une passerelle sur place des mois après
        sa création. Action séparée et JOURNALISÉE : le secret ne traîne pas dans chaque réponse
        de liste, et toute consultation laisse une trace."""
        compte = self.get_object()
        audit_log(
            request=request, action_code="LECTURE", objet_type="CompteMqtt", objet_id=str(compte.id),
            commentaire=f"Mot de passe du compte MQTT « {compte.nom} » affiché.",
        )
        return Response({"nom": compte.nom, "mot_de_passe": compte.mot_de_passe})

    @action(detail=True, methods=['post'], url_path='regenerer')
    def regenerer(self, request, pk=None):
        """Nouveau mot de passe. Coupe la passerelle jusqu'à ce qu'elle soit reconfigurée : c'est
        le but (révocation), mais l'interface doit le dire clairement."""
        compte = self.get_object()
        compte.mot_de_passe = secrets.token_urlsafe(24)
        compte.save(update_fields=['mot_de_passe', 'modifie_le'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="CompteMqtt",
            objet_id=str(compte.id),
            commentaire=f"Mot de passe du compte MQTT « {compte.nom} » régénéré (la passerelle "
                        f"doit être reconfigurée).",
        )
        self._appliquer()
        return Response({"nom": compte.nom, "mot_de_passe": compte.mot_de_passe})


class SalonMatrixEquipeViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Salons Matrix d'équipe (voir SalonMatrixEquipe) -- lecture/écriture ouvertes à tout
    utilisateur authentifié comme le reste des endpoints consommés par un pont (même posture
    que CanalMeshCoreViewSet/CompagnonMeshCoreViewSet : le compte de service dédié du pont
    matrix-bridge, authentifié par JWT, en est le seul appelant en pratique pour PATCH room_id).
    Création réservée aux acteurs institutionnels via TeamViewSet.provisionner_salon_matrix,
    jamais directement ici."""

    queryset = SalonMatrixEquipe.objects.select_related('equipe').all()
    serializer_class = SalonMatrixEquipeSerializer
    http_method_names = ['get', 'patch', 'head', 'options']
    # Le pont seul les lit : noms des membres, coordonnées du régulateur (22/12/2026).
    permission_classes = [EstComptePont]

    def perform_update(self, serializer):
        serializer.save(derniere_synchronisation=timezone.now())


class SalonMatrixMissionViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Salons Matrix de mission (voir SalonMatrixMission) -- même posture que
    SalonMatrixEquipeViewSet : consommé par le pont, qui crée le salon côté Synapse, y pose
    room_id et tient sa composition à jour. La liste ne rend que les salons des missions qui ne
    sont pas terminées : une mission close garde son salon et son historique, mais plus
    personne n'y est ajouté ni retiré."""

    queryset = SalonMatrixMission.objects.select_related('mission', 'mission__institution').all()
    serializer_class = SalonMatrixMissionSerializer
    http_method_names = ['get', 'patch', 'head', 'options']
    # Le pont seul les lit : noms des membres, coordonnées du régulateur (22/12/2026).
    permission_classes = [EstComptePont]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == 'list':
            qs = qs.exclude(mission__statut=Mission.Statut.TERMINEE)
        return qs

    def perform_update(self, serializer):
        serializer.save(derniere_synchronisation=timezone.now())


class SalonMatrixInstitutionViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Salons Matrix généraux d'institution (voir SalonMatrixInstitution) -- même posture que
    SalonMatrixEquipeViewSet : consommé par le pont pour créer le salon côté Synapse et y
    poser room_id, création réservée à InstitutionViewSet.provisionner_salons_matrix."""

    queryset = SalonMatrixInstitution.objects.select_related('institution').all()
    serializer_class = SalonMatrixInstitutionSerializer
    http_method_names = ['get', 'patch', 'head', 'options']
    # Le pont seul les lit : noms des membres, coordonnées du régulateur (22/12/2026).
    permission_classes = [EstComptePont]

    def perform_update(self, serializer):
        serializer.save(derniere_synchronisation=timezone.now())


class PositionMatrixView(generics.GenericAPIView):
    """Le pont matrix-bridge rapporte ici la position d'un utilisateur reçue via une balise de
    position live Element (MSC3489) dans le salon de son équipe -- contrairement à
    MaPositionView (auto-déclaration par l'utilisateur connecté lui-même), cet endpoint accepte
    un `matrix_user_id` explicite car l'appelant est le pont, authentifié comme un compte de
    service distinct de la personne dont la position est rapportée (même logique que
    CompagnonMeshCoreViewSet.synchroniser_contacts pour les contacts MeshCore). Met à jour
    DernierePositionUtilisateur (compat avec la carte existante, PositionsEquipesView) ET
    insère dans HistoriquePositionUtilisateur (trajet complet, propre au suivi permanent
    Matrix, voir docstring du modèle)."""

    # Tout compte pouvait déplacer n'importe qui sur la carte (22/12/2026).
    permission_classes = [EstComptePont]

    def post(self, request):
        from .matrix import user_id_from_matrix_id

        matrix_id = (request.data.get('matrix_user_id') or '').strip()
        user_id = user_id_from_matrix_id(matrix_id)
        if user_id is None:
            return Response({"error": "matrix_user_id invalide ou non géré par cette appli."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            latitude = float(request.data.get('latitude'))
            longitude = float(request.data.get('longitude'))
        except (TypeError, ValueError):
            return Response({"error": "latitude et longitude sont requis et doivent être numériques."}, status=status.HTTP_400_BAD_REQUEST)

        utilisateur = User.objects.filter(id=user_id).first()
        if utilisateur is None:
            return Response({"error": "Utilisateur introuvable."}, status=status.HTTP_404_NOT_FOUND)

        horodatage_brut = request.data.get('horodatage')
        horodatage = parse_datetime(horodatage_brut) if horodatage_brut else None
        if horodatage is None:
            horodatage = timezone.now()

        point = Point(longitude, latitude, srid=4326)
        environment = get_active_environment(request)

        DernierePositionUtilisateur.objects.update_or_create(
            utilisateur=utilisateur, environment=environment,
            defaults={'location': point},
        )
        HistoriquePositionUtilisateur.objects.create(
            utilisateur=utilisateur, location=point, horodatage=horodatage, environment=environment,
        )

        return Response(status=status.HTTP_204_NO_CONTENT)


class CouvertureRadioSiteViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Couverture radio calculée sur le relief (voir core/relief_radio.py, porté de
    `carte-live-meshtastic`).

    Pas de `create` standard : une couverture ne se saisit pas, elle se CALCULE. L'action
    `calculer` crée la ligne et lance la tâche Celery ; le client réinterroge ensuite la liste,
    comme pour la simulation d'inondation -- l'état vit en base, donc changer de page puis
    revenir ne perd rien.

    `analyser-liaison` est au contraire **synchrone** : un profil de terrain coûte un ou deux
    aller-retours d'altimétrie, l'exploitant attend sa réponse, et c'est l'outil qu'il utilisera
    le plus (« est-ce que ça passe entre ce point haut et la mairie ? »)."""

    queryset = CouvertureRadioSite.objects.all()
    serializer_class = CouvertureRadioSiteSerializer
    permission_classes = [PeutAccederRadio]

    def get_queryset(self):
        return super().get_queryset().order_by('-date_lancement')

    @action(detail=False, methods=['post'], url_path='calculer')
    def calculer(self, request):
        """Met en file le calcul de la couverture d'un site.

        Les paramètres absents prennent les valeurs par défaut du modèle, et la perte
        d'environnement vient de la dernière calibration de la zone si elle existe -- sinon la
        valeur par défaut, et `calibre` reste faux : la couverture est alors une indication de
        relief, pas une prévision, et l'interface doit le dire."""
        from .relief_radio import (
            COUVERTURE_PAS_M_DEFAUT, COUVERTURE_RAYONS_DEFAUT, PRESETS_LORA, parametres_calibres,
        )
        from .tasks import calculer_couverture_radio_task

        nom = (request.data.get('nom') or '').strip()
        if not nom:
            return Response({'nom': "Un nom de site est requis."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            latitude = float(request.data['latitude'])
            longitude = float(request.data['longitude'])
        except (KeyError, TypeError, ValueError):
            return Response({'detail': "latitude et longitude (décimaux) sont requis."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180):
            return Response({'detail': "Coordonnées hors bornes."}, status=status.HTTP_400_BAD_REQUEST)

        preset = request.data.get('preset') or 'LONG_FAST'
        if preset not in PRESETS_LORA:
            return Response({'preset': f"Preset inconnu. Attendu l'un de : {sorted(PRESETS_LORA)}."},
                            status=status.HTTP_400_BAD_REQUEST)

        environment = get_active_environment(request)
        params = parametres_calibres(environment, preset=preset)

        def nombre(cle, defaut, mini, maxi):
            try:
                valeur = float(request.data.get(cle, defaut))
            except (TypeError, ValueError):
                return None
            return valeur if mini <= valeur <= maxi else None

        hauteur = nombre('hauteur_antenne_m', 6.0, 0.0, 200.0)
        hauteur_cible = nombre('hauteur_cible_m', 2.0, 0.0, 200.0)
        puissance = nombre('puissance_dbm', 27.0, 1.0, 30.0)
        rayon = nombre('rayon_max_km', 40.0, 1.0, 80.0)
        rayons = nombre('nb_rayons', COUVERTURE_RAYONS_DEFAUT, 8, 360)
        pas = nombre('pas_m', COUVERTURE_PAS_M_DEFAUT, 100, 2000)
        if None in (hauteur, hauteur_cible, puissance, rayon, rayons, pas):
            return Response(
                {'detail': "Un paramètre est hors bornes (hauteur 0-200 m, puissance 1-30 dBm, "
                           "rayon 1-80 km, 8-360 rayons, pas 100-2000 m)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        couverture = CouvertureRadioSite.objects.create(
            environment=environment, nom=nom[:120],
            location=Point(longitude, latitude, srid=4326),
            node_num=request.data.get('node_num') or None,
            hauteur_antenne_m=hauteur, hauteur_cible_m=hauteur_cible, preset=preset,
            puissance_dbm=puissance, rayon_max_km=rayon,
            nb_rayons=int(rayons), pas_m=int(pas),
            perte_environnement_db=params.perte_environnement_db, calibre=params.calibre,
            statut=StatutCouvertureRadio.EN_COURS,
        )
        audit_log(
            request=request, action_code="CREATION", objet_type="CouvertureRadioSite",
            objet_id=couverture.id,
            commentaire=f"Calcul de couverture radio : {nom} ({latitude:.4f}, {longitude:.4f})",
        )
        calculer_couverture_radio_task.delay(str(couverture.id))
        return Response(CouvertureRadioSiteSerializer(couverture).data,
                        status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['get'], url_path='geojson')
    def geojson(self, request, pk=None):
        """Points atteints, en GeoJSON, pour la couche de carte.

        Des POINTS et non un polygone : une couverture radio n'est pas un disque, elle est
        trouée (vallées masquées, crêtes qui portent loin). Un contour convexe déclarerait
        couvert tout ce qu'il englobe, y compris les trous -- exactement l'erreur qui envoie une
        équipe dans une zone d'ombre en croyant qu'elle a la radio."""
        couverture = self.get_object()
        return Response({
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "properties": {"marge_db": marge, "distance_m": distance},
                }
                for lat, lon, marge, distance in (couverture.points or [])
            ],
            "proprietes": CouvertureRadioSiteSerializer(couverture).data,
        })

    @action(detail=True, methods=['post'], url_path='publier')
    def publier(self, request, pk=None):
        """{publique: true|false} : montre ou retire cette couverture de la carte ouverte, sans
        connexion (28/11/2026). Décision explicite : rien ne sort de lui-même."""
        couverture = self.get_object()
        publique = request.data.get('publique') in (True, 'true', '1', 1)
        if publique and couverture.statut != StatutCouvertureRadio.TERMINEE:
            return Response({'detail': "Seule une couverture terminée se publie."}, status=status.HTTP_400_BAD_REQUEST)
        couverture.publique = publique
        couverture.save(update_fields=['publique'])
        from django.core.cache import cache
        cache.delete_many([f"carte-ouverte:resume:{couverture.environment}"])
        return Response(CouvertureRadioSiteSerializer(couverture).data)

    @action(detail=False, methods=['post'], url_path='analyser-liaison')
    def analyser_liaison(self, request):
        """Bilan d'une liaison point à point sur le relief, calculé tout de suite.

        Synchrone, à la différence de la couverture : un profil au pas de 100 m sur 40 km fait
        400 points, soit deux lots d'altimétrie -- quelques secondes, et le cache de points rend
        les suivants quasi instantanés."""
        from .relief_radio import (
            PRESETS_LORA, altitude_point, altitudes_points, analyser_liaison, points_profil,
            parametres_calibres,
        )

        try:
            a = (float(request.data['lat_a']), float(request.data['lon_a']))
            b = (float(request.data['lat_b']), float(request.data['lon_b']))
        except (KeyError, TypeError, ValueError):
            return Response({'detail': "lat_a, lon_a, lat_b, lon_b (décimaux) sont requis."},
                            status=status.HTTP_400_BAD_REQUEST)

        preset = request.data.get('preset') or 'LONG_FAST'
        if preset not in PRESETS_LORA:
            return Response({'preset': "Preset inconnu."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            hauteur_a = float(request.data.get('hauteur_a_m', 6.0))
            hauteur_b = float(request.data.get('hauteur_b_m', 2.0))
            puissance = float(request.data.get('puissance_dbm', 27.0))
        except (TypeError, ValueError):
            return Response({'detail': "Hauteurs et puissance doivent être des nombres."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not (0 <= hauteur_a <= 200 and 0 <= hauteur_b <= 200 and 1 <= puissance <= 30):
            return Response({'detail': "Paramètre hors bornes (hauteurs 0-200 m, puissance 1-30 dBm)."},
                            status=status.HTTP_400_BAD_REQUEST)

        params = parametres_calibres(
            get_active_environment(request), preset=preset, puissance_dbm=puissance,
        )
        profil = points_profil(a, b)
        if len(profil) > 1200:
            return Response(
                {'detail': "Liaison trop longue pour un profil au pas de 100 m (120 km max)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        resultat = analyser_liaison(
            a, b, altitude_point(a), altitude_point(b), altitudes_points(profil), params,
            hauteur_a=hauteur_a, hauteur_b=hauteur_b,
        )
        if resultat is None:
            return Response(
                {'detail': "Altitude indisponible à l'une des extrémités : le service "
                           "d'altimétrie IGN n'a pas répondu, ou le point est hors de France."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(resultat)


class CalibrationRadioViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Calibration du modèle de propagation sur les liaisons mesurées.

    Chaque calcul est conservé : voir l'écart dériver dans le temps est en soi un signal (un
    réseau dont l'écart se dégrade a un problème matériel, pas un problème de modèle)."""

    queryset = CalibrationRadio.objects.all()
    serializer_class = CalibrationRadioSerializer
    permission_classes = [PeutAccederRadio]

    def get_queryset(self):
        return super().get_queryset().order_by('-date_calcul')

    @action(detail=False, methods=['post'], url_path='calculer')
    def calculer(self, request):
        """Lance une calibration. Asynchrone : un profil de terrain par liaison retenue."""
        from .tasks import calibrer_radio_task

        environment = get_active_environment(request)
        audit_log(
            request=request, action_code="CREATION", objet_type="CalibrationRadio",
            objet_id=None, commentaire="Lancement d'une calibration du modèle de propagation",
        )
        calibrer_radio_task.delay(environment)
        return Response({"statut": "EN_COURS"}, status=status.HTTP_202_ACCEPTED)


class DemandeAccesRadioViewSet(viewsets.ModelViewSet):
    """Demandes d'accès au domaine radio, et octroi du droit (voir core/acces_radio.py).

    Pas d'`EnvironmentScopedViewSetMixin` : le droit n'est pas une donnée de contenu, il porte
    sur du matériel qui n'existe pas en zone de démonstration (voir DemandeAccesRadio).

    Trois choses à savoir :

    - **Créer une demande est ouvert à tout compte authentifié**, y compris non
      institutionnel. C'est la porte d'entrée : un bénévole qui porte un nœud n'est pas une
      institution, et une commune qui n'a pas encore de radio doit pouvoir la demander.
    - **Chacun ne voit que ses demandes**, sauf l'administrateur qui voit tout : le motif
      déclare du matériel détenu et un rattachement, ce n'est pas public.
    - **Pas de PATCH.** La décision passe par `instruire`, qui pose seule statut, niveau
      accordé, instructeur et date -- sinon un demandeur s'accorderait le droit en modifiant
      son propre statut."""

    queryset = DemandeAccesRadio.objects.select_related('utilisateur', 'instruite_par').all()
    serializer_class = DemandeAccesRadioSerializer
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ['get', 'post', 'head', 'options']

    def _est_administrateur(self, request):
        # Rôle RÉEL : accorder la main sur du matériel qui émet n'est pas un geste de
        # démonstration (même raisonnement que permissions.EstComptePont).
        return request.user.type == UserRole.ADMINISTRATOR

    def get_queryset(self):
        qs = super().get_queryset()
        if not self._est_administrateur(self.request):
            qs = qs.filter(utilisateur=self.request.user)
        statut = self.request.query_params.get('statut')
        if statut:
            qs = qs.filter(statut=statut)
        return qs.order_by('-date_demande')

    def perform_create(self, serializer):
        demande = serializer.save(utilisateur=self.request.user)
        audit_log(
            request=self.request, action_code="CREATION", objet_type="DemandeAccesRadio",
            objet_id=demande.id,
            commentaire=f"Demande d'acces radio ({demande.niveau_demande}).",
        )

    @action(detail=False, methods=['get'], url_path='mon-acces')
    def mon_acces(self, request):
        """« Qu'est-ce que j'ai le droit de faire en radio, et pourquoi ? »

        Sert la page /admin/radio, y compris -- et surtout -- quand la réponse est « rien » :
        c'est là que se trouvent l'explication et le bouton de demande. D'où l'absence de toute
        restriction d'accès au-delà de l'authentification."""
        from .acces_radio import etat_acces_radio

        etat = etat_acces_radio(request.user)
        demande = etat.pop('demande')
        etat['demande'] = (
            DemandeAccesRadioSerializer(demande, context={'request': request}).data
            if demande is not None else None
        )
        # Ce que l'interface doit pouvoir dire sans le réinventer : les titres qui ouvrent le
        # droit sans aucune demande.
        etat['titres_possibles'] = [
            "Rattacher un nœud personnel à votre compte (page « Companions », bouton "
            "« Associer ce nœud à un compte »).",
            "Rattacher à votre institution le nœud de l'un de ses membres : une institution a "
            "les droits sur ses nœuds.",
            "Déclarer la passerelle de votre institution et la rattacher à celle-ci — c'est "
            "aussi ce qui vous en donne le réglage.",
        ]
        return Response(etat)

    @action(detail=True, methods=['post'], url_path='instruire')
    def instruire(self, request, pk=None):
        """Accorde, refuse ou retire le droit. Administrateur réel uniquement.

        `niveau_accorde` peut être inférieur au niveau demandé : accorder OPERATEUR à qui
        demandait l'administration complète est une décision, pas un refus. Le niveau n'est
        jamais déduit du niveau demandé en silence -- il est obligatoire à l'octroi."""
        if not self._est_administrateur(request):
            raise PermissionDenied(
                "Accorder un accès radio est réservé aux administrateurs de la plateforme."
            )
        demande = self.get_object()
        decision = request.data.get('decision')
        if decision not in (StatutDemandeAccesRadio.ACCORDEE, StatutDemandeAccesRadio.REFUSEE,
                            StatutDemandeAccesRadio.RETIREE):
            return Response(
                {"decision": "Décision attendue : ACCORDEE, REFUSEE ou RETIREE."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        niveau = request.data.get('niveau_accorde')
        if decision == StatutDemandeAccesRadio.ACCORDEE:
            if niveau not in (NiveauAccesRadio.OPERATEUR, NiveauAccesRadio.ADMINISTRATEUR):
                return Response(
                    {"niveau_accorde": "Niveau attendu : OPERATEUR ou ADMINISTRATEUR."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            # ADMINISTRATEUR porte sur le RÉSEAU ENTIER, pas sur le matériel du demandeur. Ce
            # n'est donc jamais la bonne réponse à « je veux administrer ma passerelle » :
            # l'exploitant d'une passerelle est administrateur DE SA passerelle et DE SES
            # nœuds, ce que `peut_administrer_noeud` lui donne déjà par le rattachement à son
            # institution. La confirmation explicite existe pour qu'on ne puisse pas accorder
            # le réseau entier d'un clic, en croyant répondre à cette demande-là.
            if (niveau == NiveauAccesRadio.ADMINISTRATEUR
                    and not request.data.get('confirmation_portee_reseau')):
                return Response(
                    {"niveau_accorde":
                        "ADMINISTRATEUR donne la main sur TOUT le réseau, y compris le "
                        "matériel d'autres institutions. Pour qu'une personne administre SA "
                        "passerelle et SES nœuds, rattachez ce matériel à son institution et "
                        "accordez OPERATEUR. Si la portée réseau est bien l'intention, "
                        "renvoyez `confirmation_portee_reseau`."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            demande.niveau_accorde = niveau
        else:
            # Un refus ou un retrait n'ouvre rien : le niveau est effacé, pas conservé « pour
            # mémoire » -- acces_radio.py ne lit que les demandes ACCORDEE, mais une ligne
            # refusée qui garde un niveau se lit comme un droit.
            demande.niveau_accorde = None

        demande.statut = decision
        demande.instruite_par = request.user
        demande.commentaire_decision = (request.data.get('commentaire') or '').strip()
        demande.date_decision = timezone.now()
        demande.save()

        # La portée réseau est signalée en clair et en tête : c'est ce qu'on cherchera dans le
        # journal le jour où l'on se demandera qui pouvait toucher au matériel d'autrui.
        portee = (" [PORTEE RESEAU ENTIER]"
                  if demande.niveau_accorde == NiveauAccesRadio.ADMINISTRATEUR else "")
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="DemandeAccesRadio",
            objet_id=demande.id,
            commentaire=f"Acces radio {decision} pour {demande.utilisateur.email}"
                        f" (niveau {demande.niveau_accorde or 'aucun'}){portee}.",
        )
        return Response(DemandeAccesRadioSerializer(demande, context={'request': request}).data)


class RattachementNoeudRadioViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """« Ce nœud est à nous » : rattacher un répéteur à une institution ou à un compte.

    Pourquoi ce n'est pas réservé aux administrateurs de la plateforme : un administrateur ne
    sait pas à qui appartient quoi. C'est la commune qui est allée installer le répéteur, c'est
    elle qui sait. Elle le rattache donc elle-même, et le geste est imputable
    (`rattache_par`) et journalisé.

    **Ce qui empêche de s'approprier le matériel d'autrui**, dans l'ordre où ça s'applique :

    1. **On ne rattache qu'à soi** ou à une de ses propres institutions. Un administrateur réel
       peut rattacher à n'importe qui -- c'est le recours quand une commune ne peut pas le
       faire elle-même.
    2. **`node_num` est unique.** Un nœud déjà rattaché ne peut pas l'être une seconde fois :
       le conflit est visible et s'arbitre, au lieu de se régler au dernier arrivé.
    3. **Le firmware reste le dernier mot.** Écrire sur un nœud exige que la clé publique de la
       passerelle figure dans son `security.admin_key`, ce qui suppose de l'avoir eu en main.
       Un rattachement abusif permet donc d'essayer, pas de reconfigurer : l'appareil refuse.

    Et `destroy` est volontairement ouvert aux mêmes personnes : une commune qui s'est trompée
    de nœud doit pouvoir se corriger sans écrire à l'administrateur.

    **MeshCore ajoute une preuve** (10/11/2026) : réclamer un répéteur MeshCore, c'est déclarer
    par quoi on l'administre -- son mot de passe, ou la clé publique de notre companion inscrite
    dans son ACL. Les deux se vérifient à distance, donc le droit d'écrire n'est ouvert qu'une
    fois la vérification faite (`statut_preuve`). Tant qu'elle ne l'est pas, le rattachement dit
    seulement qui prétend répondre du nœud."""

    queryset = RattachementNoeudRadio.objects.select_related(
        'institution', 'utilisateur', 'rattache_par',
    ).all()
    serializer_class = RattachementNoeudRadioSerializer
    permission_classes = [PeutAccederRadio]

    def _est_administrateur(self, request):
        return request.user.type == UserRole.ADMINISTRATOR

    def get_queryset(self):
        # Lecture ouverte à tout accès radio : savoir QUI répond d'un répéteur est précisément
        # ce qui manquait pour exploiter un réseau à plusieurs institutions.
        qs = super().get_queryset()
        node_num = self.request.query_params.get('node_num')
        if node_num:
            qs = qs.filter(node_num=node_num)
        pubkey = self.request.query_params.get('pubkey_hex')
        if pubkey:
            qs = qs.filter(pubkey_hex=pubkey.strip().lower())
        return qs.order_by('node_num', 'pubkey_hex')

    def list(self, request, *args, **kwargs):
        # Le libellé est chiffré (18/11/2026) : trié ici, après déchiffrement.
        from .recherche_chiffree import trier
        objets = trier(self.filter_queryset(self.get_queryset()), 'libelle')
        page = self.paginate_queryset(objets)
        if page is not None:
            return self.get_paginated_response(self.get_serializer(page, many=True).data)
        return Response(self.get_serializer(objets, many=True).data)

    def _verifier_cible(self, serializer):
        from .acces_radio import institutions_de

        # Le companion qui servira à administrer doit être l'un des nôtres, sinon on
        # emprunterait la passerelle d'une autre institution pour ouvrir une session -- et
        # c'est SA clé publique que l'ACL du répéteur reconnaîtrait, pas la nôtre.
        compagnon = serializer.validated_data.get('compagnon_meshcore')
        if compagnon is not None and not self._est_administrateur(self.request):
            from .acces_radio import institutions_de as _institutions

            if compagnon.institution_id is None or compagnon.institution_id not in _institutions(self.request.user):
                raise PermissionDenied(
                    "Ce companion n'est pas rattaché à votre institution : il ne peut pas "
                    "servir à ouvrir une session d'administration en votre nom."
                )

        if self._est_administrateur(self.request):
            return
        institution = serializer.validated_data.get('institution')
        utilisateur = serializer.validated_data.get('utilisateur')
        if utilisateur is not None and utilisateur != self.request.user:
            raise PermissionDenied(
                "Vous ne pouvez rattacher un nœud qu'à vous-même ou à une de vos institutions."
            )
        if institution is not None and institution.id not in institutions_de(self.request.user):
            raise PermissionDenied(
                "Cette institution n'est pas la vôtre : rattacher un nœud à autrui lui "
                "donnerait un droit d'écriture dessus."
            )

    def perform_create(self, serializer):
        self._verifier_cible(serializer)
        rattachement = serializer.save(
            environment=get_active_environment(self.request),
            rattache_par=self.request.user,
        )
        identite = (format(rattachement.node_num, '08x') if rattachement.node_num is not None
                    else rattachement.pubkey_hex[:12])
        audit_log(
            request=self.request, action_code="CREATION", objet_type="RattachementNoeudRadio",
            objet_id=rattachement.id,
            commentaire=f"Noeud {identite} rattache a "
                        f"{rattachement.institution.nom if rattachement.institution_id else rattachement.utilisateur.email}"
                        f" ({rattachement.libelle or 'sans libelle'}, moyen {rattachement.moyen_admin}).",
        )

    def perform_update(self, serializer):
        self._verifier_cible(serializer)
        rattachement = serializer.save()
        audit_log(
            request=self.request, action_code="MODIFICATION",
            objet_type="RattachementNoeudRadio", objet_id=rattachement.id,
            commentaire=f"Rattachement du noeud "
                        f"{format(rattachement.node_num, '08x') if rattachement.node_num is not None else rattachement.pubkey_hex[:12]}"
                        f" modifie.",
        )

    @action(detail=True, methods=['post'], url_path='verifier')
    def verifier(self, request, pk=None):
        """Met en file la preuve : « est-ce qu'on contrôle vraiment ce répéteur ? »

        C'est la seule tâche d'écriture-adjacente qu'on peut poser SANS preuve préalable, pour
        la raison évidente qu'elle est la preuve. Elle reste réservée à qui peut modifier le
        rattachement -- son propriétaire déclaré, ou un administrateur -- sinon n'importe quel
        opérateur ferait tester le mot de passe d'autrui.

        Rejouable : un répéteur qui dormait, un mot de passe changé par son exploitant, et la
        preuve d'hier ne vaut plus. Relancer la vérification remet simplement le rattachement
        en attente."""
        from .acces_radio import institutions_de
        from .models import MoyenAdminRadio, StatutPreuveRadio

        rattachement = self.get_object()
        if not self._est_administrateur(request):
            sien = rattachement.utilisateur_id == request.user.id
            sienne = (rattachement.institution_id is not None
                      and rattachement.institution_id in institutions_de(request.user))
            if not (sien or sienne):
                raise PermissionDenied(
                    "Ce nœud est rattaché à quelqu'un d'autre : vous ne pouvez pas faire "
                    "tester son accès."
                )

        if not rattachement.pubkey_hex:
            return Response(
                {"detail": "La vérification ne vaut que pour un nœud MeshCore : sur Meshtastic "
                           "l'autorisation est posée sur l'appareil et ne se teste pas à "
                           "distance."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if rattachement.moyen_admin == MoyenAdminRadio.AUCUN or rattachement.compagnon_meshcore_id is None:
            return Response(
                {"detail": "Déclarez d'abord par quoi vous administrez ce répéteur (mot de "
                           "passe, ou clé de votre companion dans son ACL) et par quel "
                           "companion."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tache = TacheAdminMeshCore.objects.create(
            environment=get_active_environment(request),
            compagnon=rattachement.compagnon_meshcore,
            pubkey_cible=rattachement.pubkey_hex,
            type_tache=TypeTacheAdminMeshCore.VERIFIER_ACCES,
            demande_par=request.user,
        )
        rattachement.statut_preuve = StatutPreuveRadio.EN_ATTENTE
        rattachement.erreur_verification = ""
        rattachement.save(update_fields=['statut_preuve', 'erreur_verification'])

        audit_log(
            request=request, action_code="CREATION", objet_type="TacheAdminMeshCore",
            objet_id=tache.id,
            commentaire=f"Verification d'acces au repeteur {rattachement.pubkey_hex[:12]} "
                        f"(moyen {rattachement.moyen_admin}).",
        )
        return Response(
            RattachementNoeudRadioSerializer(rattachement, context={'request': request}).data,
            status=status.HTTP_202_ACCEPTED,
        )

    def perform_destroy(self, instance):
        # Même règle qu'à la création : on ne détache que ce dont on répond. Sinon un opérateur
        # pourrait libérer le nœud d'une autre institution puis se l'attribuer, la contrainte
        # d'unicité ne protégeant plus rien.
        from .acces_radio import institutions_de

        if not self._est_administrateur(self.request):
            sien = instance.utilisateur_id == self.request.user.id
            sienne = (instance.institution_id is not None
                      and instance.institution_id in institutions_de(self.request.user))
            if not (sien or sienne):
                raise PermissionDenied(
                    "Ce nœud est rattaché à quelqu'un d'autre. Un administrateur de la "
                    "plateforme peut arbitrer."
                )
        audit_log(
            request=self.request, action_code="SUPPRESSION",
            objet_type="RattachementNoeudRadio", objet_id=instance.id,
            commentaire=f"Rattachement du noeud "
                        f"{format(instance.node_num, '08x') if instance.node_num is not None else instance.pubkey_hex[:12]}"
                        f" retire.",
        )
        instance.delete()
