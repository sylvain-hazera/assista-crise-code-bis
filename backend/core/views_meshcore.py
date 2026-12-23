# MeshCore : compagnons, nœuds, commandes, relais, tâches d'administration.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.decorators import action
from rest_framework import viewsets, status, permissions
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from django.db import transaction
from django.db.models import Q, F
from django.utils import timezone
import json
import datetime
from . import role_crise
import uuid
from .audit import audit_log
from .permissions import (
    est_administrateur_reel,
    PeutAccederRadioOuPont,
    EstComptePont,
    PeutAccederRadio,
    IsInstitutionalActor,
    DenyInDemo,
    get_active_environment,
)
from .views_socle import logger, EnvironmentScopedViewSetMixin, _peut_operer_equipe
from .views_mesh_commun import (
    _alerter_panne_companion,
    _satellite_appelant_ou_403,
    _noeuds_visibles,
    FRAICHEUR_EMISSION_BRUTE,
    _EstAdministrateurReel,
    LOT_MAX_TACHES_ADMIN,
)
from .views_meshcore_messages import controler_creation_radio, _EcritureRadioParStructure
from .models import (
    NoeudPublicMeshCore,
    SourceObservateurMeshCore,
    TacheAdminMeshCore,
    TypeTacheAdminMeshCore,
    TACHES_ADMIN_MESHCORE_ECRITURE,
    TACHES_ADMIN_MESHCORE_SESSION,
    TACHES_ADMIN_MESHCORE_LOCALES,
    TACHES_ADMIN_MESHCORE_LOCALES_ECRITURE,
    Environment,
    UserRole,
    Institution,
    ContactInstitution,
    CompagnonMeshCore,
    NoeudMeshUtilisateur,
    MessageMeshLog,
    DirectionMessageMesh,
    StatutMessageMesh,
    CommandeMeshCore,
    TypeCommandeMeshCore,
    StatutCommandeMeshCore,
    TracerouteMeshCore,
    StatutTraceroute,
    RelaisMeshCore,
    CanalMeshCore,
    ContactMeshCore,
    TypeContactMeshCore,
    CanalMeshCoreDetecte,
    CanalMeshCoreObsolete,
    ProvisionCanalMeshCore,
    MeshCoreConnexionType,
    StatutTacheAdminMeshtastic,
    TENTATIVES_MAX_TACHE_ADMIN,
    DELAI_RECLAMATION_TACHE_ADMIN_S,
    Mission,
    Team,
)
from .serializers import (
    NoeudPublicMeshCoreSerializer,
    SourceObservateurMeshCoreSerializer,
    TacheAdminMeshCoreSerializer,
    CompagnonMeshCoreSerializer,
    NoeudMeshUtilisateurSerializer,
    CommandeMeshCoreSerializer,
    TracerouteMeshCoreSerializer,
    RelaisMeshCoreSerializer,
)


class CompagnonMeshCoreViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Nœuds MeshCore en rôle Companion utilisés comme passerelle radio (voir le service-pont
    externe `meshcore-bridge/`, non hébergé dans ce dépôt Django). Phase de test (voir doc de
    conception « Maillage Terrain ») : pas encore de scoping institution strict sur la lecture,
    juste IsInstitutionalActor en écriture comme le reste des ressources d'infrastructure.

    Modification (create/update/destroy) refusée en zone DEMO (DenyInDemo, demande explicite
    du 14/09). La LECTURE reste volontairement possible ET N'EST PAS scopée par environnement
    (get_queryset ci-dessous, contrairement à EnvironmentScopedViewSetMixin ailleurs) : le
    companion réel (créé en PROD, relié au vrai matériel) doit rester choisissable pour envoyer
    un message même en consultant depuis la zone DEMO, sans quoi `envoyables` ne renverrait
    jamais rien en démo. CompagnonMeshCoreSerializer masque tcp_host/tcp_port/serie_device/
    ble_adresse/pubkey_hex à l'affichage en DEMO (même principe que UserSerializer pour email/
    téléphone), pour qu'un DM reste composable sans exposer la topologie réseau réelle du pont.
    `envoyables` offre en plus un résumé minimal (id/nom/principal) pour ce cas précis."""

    queryset = CompagnonMeshCore.objects.select_related('institution').all()
    serializer_class = CompagnonMeshCoreSerializer

    def get_queryset(self):
        # Volontairement PAS super().get_queryset() : voir docstring de la classe. Mais `.all()`
        # (18/12/2026) : rendre l'attribut de classe tel quel gardait son résultat en mémoire dans
        # chaque processus, et la liste resservait un état figé (SH3 « tenue par un satellite »
        # vrai ou faux selon le processus, le superviseur des ponts la reprenait au hasard).
        # Un satellite ne voit que ses radios (22/12/2026) : son compte ouvrait celles de tous.
        from .acces_radio import borner_au_satellite
        return borner_au_satellite(self.queryset.all(), self.request.user)

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy', 'envoyer_advert', 'lancer_traceroute'):
            return [IsInstitutionalActor(), DenyInDemo()]
        if self.action == 'canaux_detectes':
            # Lecture destinée à la page admin (voir meshcore-canaux.component), pas au pont.
            return [IsInstitutionalActor()]
        # Ces deux actions livrent les clés de canal en clair (cle_partagee_hex) : réservées
        # aux ponts, pas à tout compte authentifié (voir EstComptePont).
        # 19/11/2026 : les trames observées et les traceroutes deviennent des liaisons sur la
        # carte radio. Un compte quelconque pourrait y fabriquer un réseau : pont seulement.
        # 29/11/2026 : les statistiques radio du companion alimentent son bilan : pont seulement.
        if self.action in ('canaux_a_provisionner', 'canaux_pour_decodage_logiciel',
                           'rapporter_observations', 'rapporter_traceroute', 'rapporter_statistiques'):
            return [EstComptePont()]
        # 03/12/2026 : émission brute et ménage des emplacements. Le pont rapporte, le gestionnaire
        # consulte et demande une libération (jamais en zone DEMO).
        if self.action in ('signaler_brut_refuse', 'rapporter_emplacements', 'emplacements_a_liberer',
                           'rapporter_emplacement_libere'):
            return [EstComptePont()]
        if self.action == 'emplacements':
            return [IsInstitutionalActor()]
        if self.action == 'liberer_emplacement':
            return [IsInstitutionalActor(), DenyInDemo()]
        # Appelés par le seul pont. « Authentifié » suffisait jusqu'au 22/12/2026 : tout compte
        # pouvait déclarer une passerelle en panne ou lui prêter de faux contacts.
        if self.action in ('rapporter_etat', 'signaler_canaux_detectes', 'canaux_a_liberer',
                           'rapporter_canal_libere', 'rapporter_canal_provisionne', 'canaux_provisionnes',
                           'rapporter_batterie', 'traceroutes_a_executer', 'synchroniser_contacts',
                           'pubkeys_a_suivre'):
            return [EstComptePont()]
        return [permissions.IsAuthenticated()]

    @action(detail=True, methods=['post'], url_path='envoyer-advert')
    def envoyer_advert(self, request, pk=None):
        """Programme l'envoi d'un advert (annonce de présence sur le mesh) par CE companion —
        le pont l'exécutera à son prochain cycle d'interrogation (voir
        CommandeMeshCoreViewSet.a_executer et meshcore-bridge/bridge.py:boucle_commandes).
        `flood=true` propage l'annonce plus loin sur le mesh (plus coûteux en temps d'antenne),
        sinon annonce zero-hop classique. Refusé en zone DEMO (voir get_permissions) : une
        annonce réelle sur du vrai matériel radio n'a pas sa place en démonstration."""
        compagnon = self.get_object()
        self._exiger_la_main(compagnon)
        flood = bool(request.data.get('flood'))
        commande = CommandeMeshCore.objects.create(
            compagnon=compagnon,
            type_commande=TypeCommandeMeshCore.FLOOD_ADVERT if flood else TypeCommandeMeshCore.ADVERT,
            environment=get_active_environment(request),
        )
        audit_log(
            request=request, action_code="CREATION", objet_type="CommandeMeshCore", objet_id=commande.id,
            commentaire=f"{'Flood advert' if flood else 'Advert'} programmé pour {compagnon.nom}",
        )
        return Response(CommandeMeshCoreSerializer(commande).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='enregistrer-depuis-satellite')
    def enregistrer_depuis_satellite(self, request):
        """Auto-enregistrement idempotent d'un companion détecté par un satellite (voir
        satellite/detecter_noeud_serie.py) — identifié par sa clé publique (unique par appareil
        physique, contrairement à tcp_host/serie_device qui peuvent changer, ex: le device
        Linux se renomme /dev/ttyUSB1 après un redémarrage) : rappelé à chaque
        démarrage/redécouverte, met à jour la même fiche plutôt que d'en créer une nouvelle."""
        satellite = _satellite_appelant_ou_403(request)
        pubkey_hex = (request.data.get('pubkey_hex') or '').strip()
        if not pubkey_hex:
            return Response({"error": "pubkey_hex requis."}, status=status.HTTP_400_BAD_REQUEST)

        defaults = {
            "nom": request.data.get('nom') or f"Satellite {satellite.nom}",
            "connexion_type": request.data.get('connexion_type', MeshCoreConnexionType.SERIE),
            "serie_device": request.data.get('serie_device'),
            "tcp_host": request.data.get('tcp_host'),
            "tcp_port": request.data.get('tcp_port'),
            "ble_adresse": request.data.get('ble_adresse'),
            # Une radio retirée puis rebranchée redevient active (voir retirer_du_satellite).
            "actif": True,
        }
        # Une radio déjà tenue par une autre structure ne se prend pas en donnant sa clé
        # (23/12/2026, comme Meshtastic le 22/12) : 409 lisible plutôt qu'une erreur d'unicité.
        if CompagnonMeshCore.objects.filter(pubkey_hex=pubkey_hex).exclude(
                institution=satellite.institution).exists():
            return Response(
                {"error": "Cette radio est déjà tenue par une autre structure. Faites-la libérer "
                          "par son gestionnaire, ou écrivez-nous."},
                status=status.HTTP_409_CONFLICT)
        compagnon, cree = CompagnonMeshCore.objects.update_or_create(
            institution=satellite.institution, pubkey_hex=pubkey_hex, defaults=defaults,
        )
        audit_log(
            request=request, action_code="CREATION" if cree else "MODIFICATION", objet_type="CompagnonMeshCore",
            objet_id=compagnon.id,
            commentaire=f"Companion MeshCore {'créé' if cree else 'mis à jour'} automatiquement par le satellite {satellite.nom}.",
        )
        return Response(
            {"id": str(compagnon.id), "cree": cree},
            status=status.HTTP_201_CREATED if cree else status.HTTP_200_OK,
        )

    @action(detail=True, methods=['post'], url_path='retirer-du-satellite')
    def retirer_du_satellite(self, request, pk=None):
        """La passerelle ne tient plus cette radio (15/11/2026, passerelle Windows : bouton
        « Retirer »). Désactivée plutôt que supprimée : son historique de messages reste, et
        `enregistrer-depuis-satellite` la réactive si on la rebranche. Sans cela, une radio
        retirée restait « active » sans personne pour l'ouvrir, et se voyait confier des
        messages qui ne partaient jamais."""
        satellite = _satellite_appelant_ou_403(request)
        compagnon = CompagnonMeshCore.objects.filter(pk=pk, institution=satellite.institution).first()
        if compagnon is None:
            return Response({"error": "Cette radio n'est pas tenue par cette passerelle."},
                            status=status.HTTP_404_NOT_FOUND)
        compagnon.actif = False
        compagnon.dernier_etat = "DECONNECTE"
        compagnon.save(update_fields=['actif', 'dernier_etat'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="CompagnonMeshCore",
            objet_id=compagnon.id,
            commentaire=f"Radio « {compagnon.nom} » retirée de la passerelle {satellite.nom}.",
        )
        return Response({"actif": False})

    @action(detail=False, methods=['get'])
    def envoyables(self, request):
        """Résumé minimal des companions actifs — id/nom/principal seulement, jamais la config
        réseau (tcp_host/pubkey_hex/...) — pour choisir un émetteur de DM sans consulter la
        configuration du pont (voir docstring de la classe). Pas de filtre `environment` :
        même raison que get_queryset ci-dessus."""
        from .relais_navigateur import emetteurs
        # Sans les radios de navigateur éteintes : l'interface retombe sur la première de la
        # liste faute de radio principale, et y confierait le message.
        compagnons = emetteurs(CompagnonMeshCore.objects.filter(actif=True)).order_by('-principal', 'nom')
        return Response([
            {"id": str(c.id), "nom": c.nom, "principal": c.principal}
            for c in compagnons
        ])

    @action(detail=False, methods=['get'], url_path='meilleur-pour-contact')
    def meilleur_pour_contact(self, request):
        """Suggère le meilleur companion pour joindre un contact — voir core/routage_mesh.py
        pour la logique (contact déjà entendu, au plus court en sauts ; sinon région ; sinon
        principal). `?pubkey_hex=...` et/ou `?region_tag=...`, au moins un des deux requis.
        Restreint à l'institution de l'appelant (jamais suggérer un companion d'une autre
        institution) sauf pour un administrateur, qui voit tout le parc."""
        from .routage_mesh import meilleur_compagnon_pour_contact

        pubkey_hex = request.query_params.get('pubkey_hex')
        region_tag = request.query_params.get('region_tag')
        if not pubkey_hex and not region_tag:
            return Response({'detail': "pubkey_hex ou region_tag requis."}, status=status.HTTP_400_BAD_REQUEST)

        institution = None
        # Le parc radio est réel : le rôle prêté en formation ne l'ouvre pas en entier (23/12/2026).
        if not est_administrateur_reel(request):
            institution_id = ContactInstitution.objects.filter(
                utilisateur=request.user, actif=True
            ).values_list('institution_id', flat=True).first()
            institution = Institution.objects.filter(pk=institution_id).first() if institution_id else None
        resultat = meilleur_compagnon_pour_contact(
            pubkey_hex=pubkey_hex, region_tag=region_tag,
            institution=institution, environment=get_active_environment(request),
        )
        return Response(resultat.as_dict())

    def _controler_structure(self, avant, apres):
        """Qui peut rattacher une passerelle à une structure (19/12/2026).

        Un administrateur : à n'importe laquelle, y compris la retirer. Les autres : seulement à
        une de LEURS structures, et seulement une passerelle qui n'en a pas encore -- sinon
        n'importe qui s'approprierait la passerelle d'autrui, et avec elle le droit
        d'administrer les répéteurs qui ont sa clé dans leur ACL."""
        from .acces_radio import institutions_de

        if self.request.user.type == UserRole.ADMINISTRATOR:
            return
        if apres is None:
            if avant is not None:
                raise PermissionDenied("Seul un administrateur peut retirer une passerelle de sa structure.")
            return
        if apres.id not in institutions_de(self.request.user):
            raise PermissionDenied("Vous ne pouvez rattacher une passerelle qu'à votre propre structure.")
        if avant is not None and avant.id != apres.id:
            raise PermissionDenied(
                "Cette passerelle appartient déjà à une autre structure : seul un administrateur "
                "peut la changer de structure.")

    def _exiger_la_main(self, compagnon):
        """Régler, éteindre, supprimer ou faire émettre une passerelle : la structure qui l'a
        déployée, ou l'administrateur radio (22/12/2026 : tout acteur institutionnel pouvait
        éteindre ou rebrancher ailleurs celle d'une autre structure)."""
        from .acces_radio import peut_administrer_compagnon_meshcore

        if not peut_administrer_compagnon_meshcore(self.request.user, compagnon):
            raise PermissionDenied("Cette passerelle se règle par la structure qui l'a déployée.")

    def perform_destroy(self, instance):
        self._exiger_la_main(instance)
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="CompagnonMeshCore",
                  objet_id=instance.id, commentaire=f"Passerelle MeshCore {instance.nom} supprimée")
        instance.delete()

    def perform_update(self, serializer):
        if 'institution' in serializer.validated_data:
            self._controler_structure(serializer.instance.institution, serializer.validated_data['institution'])
        if serializer.instance.institution_id is None:
            # Une passerelle sans structure : on peut la prendre pour la sienne (contrôle
            # ci-dessus), rien d'autre tant qu'on ne la tient pas.
            if set(serializer.validated_data) - {'institution'} and self.request.user.type != UserRole.ADMINISTRATOR:
                self._exiger_la_main(serializer.instance)
        else:
            self._exiger_la_main(serializer.instance)
        # Le satellite qui tient une radio se pose par son enrôlement, pas par cette route.
        if 'satellite' in serializer.validated_data and self.request.user.type != UserRole.ADMINISTRATOR:
            serializer.validated_data.pop('satellite')
        avant = serializer.instance.institution_id
        compagnon = serializer.save()
        if compagnon.institution_id != avant:
            audit_log(
                request=self.request, action_code="MODIFICATION", objet_type="CompagnonMeshCore",
                objet_id=compagnon.id,
                commentaire=f"Passerelle MeshCore {compagnon.nom} rattachee a "
                            f"{compagnon.institution.nom if compagnon.institution_id else 'aucune structure'}.",
            )

    def perform_create(self, serializer):
        institution = serializer.validated_data.get('institution')
        if institution is None:
            # Sans structure, une passerelle n'appartient à personne : seul un administrateur
            # peut s'en servir. Elle prend donc celle de qui la crée.
            institution = getattr(self.request.user, 'institution', None)
        else:
            self._controler_structure(None, institution)
        compagnon = serializer.save(environment=get_active_environment(self.request), institution=institution)
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="CompagnonMeshCore",
            objet_id=compagnon.id,
            commentaire=f"Création companion MeshCore : {compagnon.nom}",
        )

    @action(detail=True, methods=['post'], url_path='rapporter-etat')
    def rapporter_etat(self, request, pk=None):
        """Le service-pont appelle cette action à chaque changement de statut de connexion —
        c'est ce qui alimente `dernier_etat`/`derniere_connexion` affichés côté admin, puisque
        la connexion MeshCore elle-même vit dans un processus externe, jamais dans Django."""
        compagnon = self.get_object()
        etat = request.data.get('etat')
        if etat not in ('CONNECTE', 'DECONNECTE', 'ERREUR'):
            return Response({'detail': "etat doit être CONNECTE, DECONNECTE ou ERREUR."}, status=status.HTTP_400_BAD_REQUEST)

        etat_precedent = compagnon.dernier_etat
        compagnon.dernier_etat = etat
        if etat == 'CONNECTE':
            compagnon.derniere_connexion = timezone.now()
            compagnon.derniere_erreur = None
            pubkey = request.data.get('pubkey_hex')
            if pubkey:
                compagnon.pubkey_hex = pubkey
        elif etat == 'ERREUR':
            compagnon.derniere_erreur = request.data.get('erreur', '')

        compagnon.save(update_fields=['dernier_etat', 'derniere_connexion', 'derniere_erreur', 'pubkey_hex'])

        # Alerte panne/rétablissement -- seulement sur un VRAI changement d'état (edge-
        # triggered), jamais à chaque tentative de reconnexion répétée (voir boucle de
        # reconnexion côté pont, toutes les RECONNECT_DELAY_SECONDS -- sans ce garde-fou, une
        # panne prolongée alerterait en continu). Voir _alerter_panne_companion.
        est_en_panne = etat in ('ERREUR', 'DECONNECTE')
        etait_en_panne = etat_precedent in ('ERREUR', 'DECONNECTE')
        if est_en_panne != etait_en_panne:
            try:
                _alerter_panne_companion(request, compagnon, en_panne=est_en_panne)
            except Exception:
                logger.exception("Échec de l'alerte de changement d'état pour le companion %s.", compagnon.id)

        return Response(CompagnonMeshCoreSerializer(compagnon).data)

    @action(detail=True, methods=['post'], url_path='rapporter-batterie')
    def rapporter_batterie(self, request, pk=None):
        """Le service-pont appelle ceci périodiquement (get_bat(), commande locale sans coût
        d'antenne mesh) pour la batterie du companion LUI-MÊME -- voir docstring de
        CompagnonMeshCore.derniere_batterie_niveau."""
        compagnon = self.get_object()
        niveau = request.data.get('niveau')
        if niveau is None:
            return Response({"detail": "niveau est requis."}, status=status.HTTP_400_BAD_REQUEST)
        compagnon.derniere_batterie_niveau = niveau
        compagnon.derniere_batterie_date = timezone.now()
        champs = ['derniere_batterie_niveau', 'derniere_batterie_date']
        # Position annoncée par le companion (self_info) : le place sur la carte du central.
        try:
            lat, lon = float(request.data.get('latitude')), float(request.data.get('longitude'))
        except (TypeError, ValueError):
            lat = lon = None
        if lat is not None and -90 <= lat <= 90 and -180 <= lon <= 180 and (lat, lon) != (0.0, 0.0):
            from django.contrib.gis.geos import Point
            compagnon.location = Point(lon, lat, srid=4326)
            champs.append('location')
        compagnon.save(update_fields=champs)
        return Response({"ok": True})

    @action(detail=True, methods=['post'], url_path='lancer-traceroute')
    def lancer_traceroute(self, request, pk=None):
        """Demande au service-pont d'exécuter un traceroute (paquet de trace en diffusion,
        voir docstring de TracerouteMeshCore) sur ce companion -- juste une mise en file, voir
        boucle_traceroutes côté pont pour l'exécution réelle (asynchrone, peut prendre
        plusieurs secondes selon le nombre de sauts)."""
        compagnon = self.get_object()
        self._exiger_la_main(compagnon)
        trace = TracerouteMeshCore.objects.create(
            compagnon=compagnon, environment=get_active_environment(request),
        )
        return Response(TracerouteMeshCoreSerializer(trace).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'], url_path='traceroutes-a-executer')
    def traceroutes_a_executer(self, request, pk=None):
        compagnon = self.get_object()
        en_attente = compagnon.traceroutes.filter(statut=StatutTraceroute.EN_ATTENTE)
        return Response([{"id": str(t.id)} for t in en_attente])

    @action(detail=True, methods=['post'], url_path='rapporter-traceroute')
    def rapporter_traceroute(self, request, pk=None):
        """Le service-pont appelle ceci après avoir tenté le traceroute (reçu une réponse
        TRACE_DATA correspondant au tag envoyé, ou essuyé un échec/timeout -- voir
        boucle_traceroutes)."""
        compagnon = self.get_object()
        traceroute_id = request.data.get('id')
        statut = request.data.get('statut')
        if statut not in (StatutTraceroute.TERMINE, StatutTraceroute.ECHEC):
            return Response({"detail": "statut doit être TERMINE ou ECHEC."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            trace = compagnon.traceroutes.get(id=traceroute_id)
        except (TracerouteMeshCore.DoesNotExist, ValueError, TypeError):
            return Response({"detail": "Traceroute introuvable."}, status=status.HTTP_404_NOT_FOUND)
        trace.statut = statut
        trace.tag = request.data.get('tag')
        trace.chemin = request.data.get('chemin')
        trace.erreur = request.data.get('erreur')
        trace.date_reponse = timezone.now()
        trace.save(update_fields=['statut', 'tag', 'chemin', 'erreur', 'date_reponse'])
        liaisons = 0
        if statut == StatutTraceroute.TERMINE and compagnon.pubkey_hex:
            # Chaque saut mesuré devient une liaison TRACEROUTE sur la carte radio (19/11/2026).
            from .observations_meshcore import liaisons_d_un_traceroute
            liaisons = liaisons_d_un_traceroute(trace.chemin, compagnon.pubkey_hex, compagnon.environment,
                                                trace.date_reponse)
        return Response({"ok": True, "liaisons": liaisons})

    @action(detail=True, methods=['post'], url_path='rapporter-statistiques')
    def rapporter_statistiques(self, request, pk=None):
        """Santé radio du companion (29/11/2026) : ce que le pont lit par get_stats_core,
        get_stats_radio et get_stats_packets, toutes les cinq minutes -- bruit de fond, temps
        d'antenne, paquets reçus et émis. Historique du bilan par nœud (core/mesures_meshcore.py)."""
        from .mesures_meshcore import enregistrer_mesure
        from .models import MesureRadioMeshCore

        compagnon = self.get_object()
        if not compagnon.pubkey_hex:
            return Response({"detail": "Clé publique du companion encore inconnue."}, status=status.HTTP_409_CONFLICT)
        if not isinstance(request.data, dict):
            return Response({"detail": "Un objet est attendu."}, status=status.HTTP_400_BAD_REQUEST)
        mesure = enregistrer_mesure(compagnon.pubkey_hex, MesureRadioMeshCore.Source.COMPAGNON, request.data,
                                    compagnon.environment)
        return Response({"enregistree": mesure is not None})

    @action(detail=True, methods=['post'], url_path='rapporter-observations')
    def rapporter_observations(self, request, pk=None):
        """Trames radio entendues par ce companion, avec leur SNR, rapportées chaque minute par
        le pont (19/11/2026) : liaisons, chemins et nature du trafic (core/observations_meshcore.py)."""
        from .models import CompteurPaquetsMeshCore
        from .observations_meshcore import ingerer_trames

        compagnon = self.get_object()
        if not compagnon.pubkey_hex:
            return Response({"detail": "Clé publique du companion encore inconnue."}, status=status.HTTP_409_CONFLICT)
        trames = request.data.get('observations')
        if not isinstance(trames, list):
            return Response({"detail": "'observations' doit être une liste."}, status=status.HTTP_400_BAD_REQUEST)
        maintenant = timezone.now()
        compteurs = {}
        resume = ingerer_trames(trames[:5000], compagnon.pubkey_hex, compagnon.environment, maintenant, compteurs)
        enregistrer_compteurs_meshcore(compagnon.pubkey_hex, compteurs, compagnon.environment, maintenant)
        return Response(resume)

    @action(detail=True, methods=['post'], url_path='synchroniser-contacts')
    def synchroniser_contacts(self, request, pk=None):
        """Le service-pont appelle cette action périodiquement (voir bridge.py) avec le
        répertoire de contacts déjà tenu par le firmware du companion (EventType.CONTACTS) —
        upsert par (compagnon, pubkey_hex), jamais de suppression ici : un contact qui
        n'apparaît plus dans une synchro reste visible (peut-être juste hors de portée
        temporairement), un nettoyage explicite serait un choix produit à part."""
        compagnon = self.get_object()
        contacts = request.data.get('contacts', [])
        if not isinstance(contacts, list):
            return Response({'detail': "'contacts' doit être une liste."}, status=status.HTTP_400_BAD_REQUEST)

        synchronises = 0
        for contact in contacts:
            pubkey_hex = contact.get('pubkey_hex')
            if not pubkey_hex:
                continue
            # N'inclure `nom`/`type_contact` que si réellement fournis : un appel de
            # rafraîchissement de position seule (voir CompagnonMeshCoreViewSet.
            # pubkeys_a_suivre, appelé par le pont pendant une mission EN_COURS) n'a que
            # pubkey_hex/latitude/longitude — les inclure avec un fallback vide/INCONNU
            # écraserait silencieusement le nom et le type déjà connus de ce contact à
            # chaque rafraîchissement de position.
            defaults = {}
            if 'nom' in contact:
                defaults['nom'] = contact.get('nom') or ''
            if 'type_contact' in contact:
                defaults['type_contact'] = contact.get('type_contact') or TypeContactMeshCore.INCONNU
            lat, lon = contact.get('latitude'), contact.get('longitude')
            if lat and lon:
                from django.contrib.gis.geos import Point
                defaults['location'] = Point(float(lon), float(lat), srid=4326)
            dernier_advert = contact.get('dernier_advert')
            if dernier_advert:
                from datetime import datetime, timezone as dt_timezone
                defaults['dernier_advert'] = datetime.fromtimestamp(dernier_advert, tz=dt_timezone.utc)
            # Présent (même à None — voir meshcore-bridge/bridge.py:boucle_contacts, sentinel
            # firmware 255 = "aucun chemin confirmé") dès que le pont a une info à jour ; absent
            # pour un rafraîchissement de position seule (jamais écraser une valeur connue par
            # un silence).
            if 'nombre_sauts' in contact:
                defaults['nombre_sauts'] = contact.get('nombre_sauts')
            # Télémétrie (voir docstring de ContactMeshCore.tension_batterie_v) : les deux
            # champs arrivent toujours ensemble (même réponse LPP côté pont), mais testés
            # indépendamment par cohérence avec le reste de cette fonction.
            if 'tension_batterie_v' in contact:
                defaults['tension_batterie_v'] = contact.get('tension_batterie_v')
            if 'niveau_batterie_pct' in contact:
                defaults['niveau_batterie_pct'] = contact.get('niveau_batterie_pct')
            if 'tension_batterie_v' in contact or 'niveau_batterie_pct' in contact:
                defaults['derniere_telemetrie'] = timezone.now()

            ContactMeshCore.objects.update_or_create(
                compagnon=compagnon, pubkey_hex=pubkey_hex,
                defaults={**defaults, 'environment': get_active_environment(request)},
            )
            synchronises += 1
            if 'location' in defaults:
                # Nœud personnel d'un intervenant sans contact data : la radio prend le relais.
                from .relais_radio import position_radio_recue
                for uid in NoeudMeshUtilisateur.objects.filter(actif=True, pubkey_hex=pubkey_hex).values_list('utilisateur_id', flat=True):
                    position_radio_recue(uid, defaults['location'], get_active_environment(request))

            # Import automatique des répéteurs détectés — avant ce correctif, il fallait
            # cliquer "Importer" manuellement (voir relaisDetectes côté front), sans protection
            # anti-doublon : chaque clic recréait une ligne identique (jusqu'à 9 doublons
            # trouvés en base pour un même répéteur avant la migration 0145). update_or_create
            # par pubkey_hex (désormais unique) évite ça ET tient la position à jour à chaque
            # synchro si le répéteur a bougé, plutôt qu'un import figé une seule fois.
            if defaults.get('type_contact') == TypeContactMeshCore.REPEATER and 'location' in defaults:
                RelaisMeshCore.objects.update_or_create(
                    pubkey_hex=pubkey_hex,
                    defaults={
                        'nom': defaults.get('nom') or f"Répéteur {pubkey_hex[:8]}",
                        'location': defaults['location'],
                        'institution': compagnon.institution,
                        'environment': get_active_environment(request),
                    },
                )

        return Response({'synchronises': synchronises})

    @action(detail=True, methods=['get'], url_path='pubkeys-a-suivre')
    def pubkeys_a_suivre(self, request, pk=None):
        """Le service-pont appelle ceci périodiquement pour savoir quels contacts DÉJÀ connus
        de ce companion (voir synchroniser_contacts) méritent une interrogation active de
        position (req_telemetry/send_statusreq côté pont — plus frais qu'une simple annonce
        périodique, mais sollicite la radio/batterie du nœud terrain) : uniquement les nœuds
        d'utilisateurs membres d'une équipe dont la mission courante est EN_COURS. En dehors
        d'une mission, aucun nœud personnel n'est suivi activement — voir doc de conception
        « Maillage Terrain »."""
        # Depuis le 30/11/2026 (core/relais_radio.py) : seulement quand le contact data avec le
        # téléphone est perdu depuis 5 min (ou que la personne n'a pas l'application), une fois
        # toutes les 5 min au plus par nœud ; engagement déclaré compris. Le pont appelle chaque
        # minute : la première demande part 5 à 6 min après la perte du contact.
        from .relais_radio import a_interroger, entendu_depuis, utilisateurs_engages_q
        compagnon = self.get_object()
        # Entendus dans les dernières 24 h seulement (annonce ou télémétrie) : un nœud muet ne
        # répondrait pas, la demande ne ferait que charger la radio.
        limite = entendu_depuis()
        pubkeys_connus = compagnon.contacts.filter(
            Q(dernier_advert__gte=limite) | Q(derniere_telemetrie__gte=limite)
        ).values_list('pubkey_hex', flat=True)
        paires = (
            NoeudMeshUtilisateur.objects.filter(actif=True, pubkey_hex__in=list(pubkeys_connus))
            .filter(utilisateurs_engages_q())
            .values_list('pubkey_hex', 'utilisateur_id')
            .distinct()
        )
        return Response({'pubkeys': a_interroger(list(paires))})

    @action(detail=True, methods=['get'], url_path='canaux-a-provisionner')
    def canaux_a_provisionner(self, request, pk=None):
        """Le service-pont appelle ceci périodiquement pour savoir quels canaux (d'équipe, voir
        TeamViewSet.provisionner_canal_meshcore, OU publics `#nom` rejoints depuis
        CanalMeshCoreViewSet -- corrigé le 11/10, un canal public ne remontait jamais ici avant
        ce correctif et restait indéfiniment "en attente") ne sont pas encore configurés
        localement sur CE companion (canal_idx vide, ou provisionné sur un autre companion —
        voir docstring de CanalMeshCore : un canal se configure appareil par appareil, jamais
        à distance). Le canal "Public" par défaut (SECRET_PUBLIC_PAR_DEFAUT) n'apparaît jamais
        ici : il est créé avec canal_idx=0 déjà renseigné (voir signaler_canaux_detectes), donc
        jamais "à provisionner" -- son slot est préconfiguré en usine, pas question d'y
        toucher. Expose la clé en clair : action réservée au compte de service du pont, seul
        habilité à appeler set_channel."""
        compagnon = self.get_object()
        canaux = _canaux_meshcore_du_compagnon(compagnon).exclude(provisions__compagnon=compagnon)
        if compagnon.brut_refuse:
            # Radio sans émission brute (03/12/2026) : un canal qui a un message à émettre et
            # n'est installé nulle part l'est sur elle, comme avant l'émission brute.
            attente = CanalMeshCore.objects.filter(
                actif=True, provisions__isnull=True, messages__direction=DirectionMessageMesh.SORTANT,
                messages__statut=StatutMessageMesh.EN_ATTENTE,
                messages__date_creation__gte=timezone.now() - FRAICHEUR_EMISSION_BRUTE,
            )
            if compagnon.institution_id:
                attente = attente.filter(Q(institution_id=compagnon.institution_id) | Q(institution__isnull=True))
            canaux = (canaux | attente).distinct()
        return Response([
            {"id": str(c.id), "nom": c.nom, "cle_partagee_hex": c.cle_partagee_hex}
            for c in canaux
        ])

    @action(detail=True, methods=['get'], url_path='canaux-provisionnes')
    def canaux_provisionnes(self, request, pk=None):
        """Canaux déjà configurés localement sur CE companion (canal_idx connu) -- le pont
        l'appelle une fois au démarrage de session pour reconstruire `canaux_idx_map` en
        mémoire (remis à zéro à chaque redémarrage du PROCESSUS du pont, alors que Django,
        lui, ne ré-expose plus ces canaux via canaux-a-provisionner une fois le round-trip
        complété -- sans cet appel, un simple redémarrage du pont perdait silencieusement le
        rattachement des messages entrants à leur canal). Couvre aussi le canal "Public" par
        défaut (idx 0, jamais passé par set_channel, voir SECRET_PUBLIC_PAR_DEFAUT), qui
        n'existe que par ce chemin."""
        compagnon = self.get_object()
        provisions = compagnon.provisions_canaux.filter(canal__actif=True)
        return Response([{"id": str(p.canal_id), "canal_idx": p.canal_idx} for p in provisions])

    @action(detail=True, methods=['get'], url_path='canaux-pour-decodage-logiciel')
    def canaux_pour_decodage_logiciel(self, request, pk=None):
        """Tous les canaux actifs (équipe ou publics), QUEL QUE SOIT leur état de
        provisionnement physique -- à la différence de canaux_a_provisionner, qui exclut
        volontairement tout canal déjà provisionné (pour ne pas le re-provisionner). Ici
        l'exhaustivité est le but : sert à peupler le registre logiciel du pont
        (MeshcorePacketParser.newChannel, voir meshcore_py/meshcore_parser.py) pour déchiffrer
        EN LOGICIEL un canal dont le secret est déjà connu de Django, sans attendre un slot
        physique libre (set_channel) -- voir le plan de conception "Décodage logiciel des
        canaux MeshCore" (12/10). Le secret exposé ici est le même que celui déjà exposé par
        canaux_a_provisionner, pas une fuite supplémentaire : même compte de service, même
        niveau de confiance (voir get_permissions)."""
        compagnon = self.get_object()
        canaux = CanalMeshCore.objects.filter(actif=True).filter(
            Q(equipe__isnull=False) | Q(nom__startswith='#')
        )
        # Un satellite ne reçoit que les clés de sa structure, des canaux généralistes et de ce
        # qui est installé sur ses radios ; les canaux de crise, pour ses crises seulement.
        from .acces_radio import borner_canaux_au_satellite, satellite_du_compte
        satellite = satellite_du_compte(request.user)
        if satellite is not None:
            from .canaux_locaux import crises_de
            canaux = borner_canaux_au_satellite(canaux, request.user, meshcore=True)
            siennes = list(crises_de(satellite.institution)) if satellite.institution_id else []
            canaux = canaux.filter(Q(crise__isnull=True) | Q(crise__in=siennes))
        slots = dict(compagnon.provisions_canaux.values_list('canal_id', 'canal_idx'))
        return Response([
            {"id": str(c.id), "nom": c.nom, "cle_partagee_hex": c.cle_partagee_hex, "canal_idx": slots.get(c.id)}
            for c in canaux
        ])

    @action(detail=True, methods=['post'], url_path='rapporter-canal-provisionne')
    def rapporter_canal_provisionne(self, request, pk=None):
        """Le service-pont appelle ceci après avoir configuré avec succès un canal localement
        (set_channel) — enregistre l'index de slot attribué sur CE companion, nécessaire pour
        envoyer/recevoir dessus ensuite (send_chan_msg prend un index local, pas une clé)."""
        compagnon = self.get_object()
        canal_id = request.data.get('canal_id')
        canal_idx = request.data.get('canal_idx')
        if canal_id is None or canal_idx is None:
            return Response({"detail": "canal_id et canal_idx sont requis."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            canal = CanalMeshCore.objects.get(id=canal_id)
        except (CanalMeshCore.DoesNotExist, ValueError, TypeError):
            return Response({"detail": "Canal introuvable."}, status=status.HTTP_404_NOT_FOUND)
        with transaction.atomic():
            # Le slot ne peut porter qu'un canal sur cette radio : un ancien occupant est écrasé.
            ProvisionCanalMeshCore.objects.filter(compagnon=compagnon, canal_idx=canal_idx).exclude(canal=canal).delete()
            ProvisionCanalMeshCore.objects.update_or_create(
                canal=canal, compagnon=compagnon, defaults={"canal_idx": canal_idx},
            )
        return Response({"ok": True})

    @action(detail=True, methods=['post'], url_path='signaler-canaux-detectes')
    def signaler_canaux_detectes(self, request, pk=None):
        """Le service-pont appelle ceci périodiquement pour remonter les canaux dont il capte
        le trafic radio sans les connaître localement (voir EventType.RX_LOG_DATA côté pont,
        et la docstring de CanalMeshCoreDetecte) -- un lot `{"hashes": {"a1": 3, "4f": 1, ...}}`
        (chan_hash -> nombre de paquets observés depuis le dernier envoi), pas un appel par
        paquet individuel, pour ne pas saturer l'API au rythme du trafic radio."""
        compagnon = self.get_object()
        hashes = request.data.get('hashes')
        if not isinstance(hashes, dict):
            return Response({"detail": "hashes (objet chan_hash -> nombre de paquets) est requis."}, status=status.HTTP_400_BAD_REQUEST)
        # Le canal "Public" par défaut a une clé universelle, connue à l'avance (voir
        # CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT) -- contrairement à un canal `#nom` dont le
        # nom est indevinable depuis le seul chan_hash (fonction à sens unique), celui-là se
        # reconnaît directement : pas besoin d'un humain pour le "rejoindre", on peut le
        # provisionner tout seul dès qu'on voit son trafic (demande utilisateur du 11/10).
        hash_public = CanalMeshCore.chan_hash_pour_secret(CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT)
        for chan_hash, nombre in hashes.items():
            try:
                nombre = int(nombre)
            except (TypeError, ValueError):
                continue
            if chan_hash == hash_public:
                # Un canal « Public » par radio (comme avant), installé d'usine au slot 0.
                # Comparaison en Python, PAS en SQL : cle_partagee_hex est chiffrée au repos
                # (Fernet, non déterministe), donc un `filter(canal__cle_partagee_hex=...)` ne
                # trouverait jamais rien -- la garde serait toujours vraie et on recréerait un
                # canal « Public » à CHAQUE appel de cette action. C'est exactement le bug de
                # réinstallation en boucle décrit par ProvisionCanalMeshCore. Au plus 8 créneaux
                # par companion : le parcours Python est sans coût.
                deja_provisionne = any(
                    p.canal.cle_partagee_hex == CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT
                    for p in compagnon.provisions_canaux.select_related('canal')
                )
                if not deja_provisionne:
                    with transaction.atomic():
                        public = CanalMeshCore.objects.create(
                            nom="Public", cle_partagee_hex=CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT, actif=True,
                            environment=get_active_environment(request),
                        )
                        ProvisionCanalMeshCore.objects.filter(compagnon=compagnon, canal_idx=0).delete()
                        ProvisionCanalMeshCore.objects.create(canal=public, compagnon=compagnon, canal_idx=0)
                CanalMeshCoreDetecte.objects.filter(compagnon=compagnon, chan_hash=chan_hash).delete()
                continue
            detecte, _ = CanalMeshCoreDetecte.objects.get_or_create(
                compagnon=compagnon, chan_hash=chan_hash,
                defaults={"nombre_paquets": nombre, "environment": get_active_environment(request)},
            )
            if not _:
                detecte.nombre_paquets = F('nombre_paquets') + nombre
                detecte.save(update_fields=['nombre_paquets', 'derniere_vue'])
        return Response({"ok": True})

    @action(detail=True, methods=['get'], url_path='canaux-detectes')
    def canaux_detectes(self, request, pk=None):
        """Canaux observés par CE companion sans être connus localement -- voir docstring de
        CanalMeshCoreDetecte. Affiché en lecture seule sur la page admin (pas de clé, donc pas
        de fil de discussion possible)."""
        compagnon = self.get_object()
        detectes = compagnon.canaux_detectes.order_by('-derniere_vue')
        return Response([
            {
                "id": str(d.id),
                "chan_hash": d.chan_hash,
                "premiere_vue": d.premiere_vue,
                "derniere_vue": d.derniere_vue,
                "nombre_paquets": d.nombre_paquets,
            }
            for d in detectes
        ])

    @action(detail=True, methods=['get'], url_path='canaux-a-liberer')
    def canaux_a_liberer(self, request, pk=None):
        """Le service-pont appelle ceci périodiquement pour savoir quels anciens slots de
        canal (rotation de clé, voir CanalMeshCoreObsolete) sont mûrs pour être libérés sur CE
        companion -- délai de grâce de 48h écoulé, pas encore marqués supprimés."""
        compagnon = self.get_object()
        a_liberer = compagnon.slots_a_liberer.filter(supprime=False, supprimer_apres__lte=timezone.now())
        return Response([
            {"id": str(o.id), "canal_idx": o.canal_idx}
            for o in a_liberer
        ])

    @action(detail=True, methods=['post'], url_path='signaler-brut-refuse')
    def signaler_brut_refuse(self, request, pk=None):
        """La radio a répondu « commande inconnue » à l'émission brute (firmware avant v1.16) :
        ses messages de canal repassent par un emplacement installé (03/12/2026)."""
        compagnon = self.get_object()
        if not compagnon.brut_refuse:
            CompagnonMeshCore.objects.filter(pk=compagnon.pk).update(brut_refuse=True)
            logger.warning("Radio %s : émission brute refusée par le firmware, repli sur les emplacements.", compagnon.nom)
        return Response({"ok": True})

    @action(detail=True, methods=['post'], url_path='rapporter-emplacements')
    def rapporter_emplacements(self, request, pk=None):
        """Le relevé des emplacements de la radio, par le pont à chaque session :
        `{"emplacements": [{canal_idx, nom, empreinte_cle}]}` (empreinte, jamais la clé)."""
        from .emplacements_meshcore import enregistrer_releve

        compagnon = self.get_object()
        emplacements = request.data.get('emplacements')
        if not isinstance(emplacements, list):
            return Response({"detail": "emplacements : une liste est attendue."}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"enregistres": enregistrer_releve(compagnon, emplacements[:255], timezone.now())})

    @action(detail=True, methods=['get'], url_path='emplacements')
    def emplacements(self, request, pk=None):
        """Les emplacements de la radio, classés : connu, public, doublon, orphelin."""
        from .emplacements_meshcore import classer

        return Response(classer(self.get_object()))

    @action(detail=True, methods=['post'], url_path='liberer-emplacement')
    def liberer_emplacement(self, request, pk=None):
        """Demande la libération d'un emplacement doublon ou orphelin (le pont l'efface à son
        prochain tour). Un canal connu ou public ne se libère pas d'ici."""
        from .emplacements_meshcore import LIBERABLES, classer

        compagnon = self.get_object()
        self._exiger_la_main(compagnon)
        try:
            idx = int(request.data.get('canal_idx'))
        except (TypeError, ValueError):
            return Response({"detail": "canal_idx manquant."}, status=status.HTTP_400_BAD_REQUEST)
        ligne = next((e for e in classer(compagnon) if e["canal_idx"] == idx), None)
        if ligne is None:
            return Response({"detail": "Emplacement inconnu sur cette radio."}, status=status.HTTP_404_NOT_FOUND)
        if ligne["statut"] not in LIBERABLES:
            return Response({"detail": "Seuls les emplacements en double ou orphelins se libèrent ici."},
                            status=status.HTTP_400_BAD_REQUEST)
        compagnon.emplacements.filter(canal_idx=idx).update(liberation_demandee=True)
        logger.info("Libération de l'emplacement %s de %s demandée par %s.", idx, compagnon.nom, request.user.pk)
        return Response({"ok": True})

    @action(detail=True, methods=['get'], url_path='emplacements-a-liberer')
    def emplacements_a_liberer(self, request, pk=None):
        compagnon = self.get_object()
        return Response([{"canal_idx": e.canal_idx, "empreinte_cle": e.empreinte_cle}
                         for e in compagnon.emplacements.filter(liberation_demandee=True)])

    @action(detail=True, methods=['post'], url_path='rapporter-emplacement-libere')
    def rapporter_emplacement_libere(self, request, pk=None):
        compagnon = self.get_object()
        try:
            idx = int(request.data.get('canal_idx'))
        except (TypeError, ValueError):
            return Response({"detail": "canal_idx manquant."}, status=status.HTTP_400_BAD_REQUEST)
        compagnon.emplacements.filter(canal_idx=idx).delete()
        return Response({"ok": True})

    @action(detail=True, methods=['post'], url_path='rapporter-canal-libere')
    def rapporter_canal_libere(self, request, pk=None):
        """Le service-pont appelle ceci après avoir vidé localement (set_channel avec un nom
        vide, voir docstring de CanalMeshCoreObsolete) le slot d'un ancien canal."""
        compagnon = self.get_object()
        obsolete_id = request.data.get('id')
        try:
            obsolete = compagnon.slots_a_liberer.get(id=obsolete_id)
        except (CanalMeshCoreObsolete.DoesNotExist, ValueError, TypeError):
            return Response({"detail": "Slot obsolète introuvable."}, status=status.HTTP_404_NOT_FOUND)
        obsolete.supprime = True
        obsolete.save(update_fields=['supprime'])
        return Response({"ok": True})


class NoeudMeshUtilisateurViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Correspondance clé publique MeshCore <-> compte utilisateur — voir docstring du modèle.

    Modification de l'affectation (create/update/destroy) refusée en zone DEMO (DenyInDemo,
    demande explicite du 14/09). L'affectation elle-même n'est PAS scopée par environnement
    (pas de filtre `environment` ici, contrairement à EnvironmentScopedViewSetMixin ailleurs) :
    un nœud personnel reste rattaché à son utilisateur quelle que soit la zone consultée, et
    continue d'alimenter la carte et le routage des messages en DEMO. La LECTURE reste
    volontairement possible : NoeudMeshUtilisateurSerializer masque utilisateur/utilisateur_nom
    à l'affichage en DEMO (même principe que UserSerializer pour email/téléphone) mais garde
    pubkey_hex — indispensable pour qu'un nœud reste adressable par message. `positions_en_mission`
    (carte) et `messageables` (choix du destinataire d'un DM d'équipe, voir
    EquipeMessagerieMeshComponent) appliquent la même anonymisation pour leurs propres champs."""

    queryset = NoeudMeshUtilisateur.objects.select_related('utilisateur').all()
    serializer_class = NoeudMeshUtilisateurSerializer

    def get_queryset(self):
        # Volontairement PAS super().get_queryset() (EnvironmentScopedViewSetMixin filtrerait
        # par environment) : un nœud personnel reste rattaché à son utilisateur quelle que soit
        # la zone consultée, voir docstring de la classe. `.all()` : sans lui, le résultat restait
        # en mémoire d'un appel à l'autre (18/12/2026, voir CompagnonMeshCoreViewSet).
        return _noeuds_visibles(self, self.queryset.all())

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor(), DenyInDemo()]
        # Qui porte quel nœud : pas pour un simple compte (22/12/2026) ; il garde « mes-noeuds ».
        if self.action in ('positions_en_mission', 'messageables'):
            return [IsInstitutionalActor()]
        if self.action in ('list', 'retrieve'):
            return [PeutAccederRadioOuPont()]
        return [permissions.IsAuthenticated()]

    @action(detail=False, methods=['get'])
    def messageables(self, request):
        """Nœuds personnels actifs d'une équipe, résumé minimal pour composer un DM — jamais
        l'utilisateur_id/utilisateur_nom réels en zone DEMO (voir docstring de la classe), le
        pubkey_hex reste présent (indispensable pour adresser le message)."""
        equipe_id = request.query_params.get('equipe')
        if not equipe_id:
            return Response({"detail": "Le paramètre 'equipe' est requis."}, status=status.HTTP_400_BAD_REQUEST)
        est_demo = get_active_environment(request) == Environment.DEMO
        # Une équipe que l'appelant voit (23/12/2026) : on nommait les porteurs de nœuds de
        # n'importe quelle équipe. Même périmètre que la messagerie d'équipe.
        from . import conversations as conv
        try:
            equipe = Team.objects.filter(pk=uuid.UUID(str(equipe_id))).first()
        except ValueError:
            equipe = None
        if equipe is None or not (equipe.members.filter(id=request.user.id).exists()
                                  or _peut_operer_equipe(request, equipe)
                                  or conv.dans_equipe(request.user, equipe)):
            return Response([])
        noeuds = NoeudMeshUtilisateur.objects.filter(
            actif=True, utilisateur__teams__id=equipe_id,
        ).select_related('utilisateur').distinct()
        return Response([
            {
                "id": str(n.id),
                "pubkey_hex": n.pubkey_hex,
                "nom_noeud": n.nom_noeud,
                "utilisateur_nom": "Nœud de terrain" if est_demo else (
                    # nom-reel-assume: déjà anonymisé par `est_demo` juste avant
                    f"{n.utilisateur.first_name} {n.utilisateur.last_name}".strip() or n.utilisateur.email
                ),
            }
            for n in noeuds
        ])

    def perform_create(self, serializer):
        # Attribué par l'administrateur de la plateforme : la détention est tenue pour prouvée.
        # Attribué par une institution : elle reste à prouver par le porteur (core/preuve_noeud.py).
        exiger_porteur_de_ma_structure(self.request, serializer.validated_data.get("utilisateur"))  # 23/12/2026
        preuve = ({"prouve_le": timezone.now(), "methode_preuve": "GESTIONNAIRE"}
                  if est_administrateur_reel(self.request) else {})
        noeud = serializer.save(environment=get_active_environment(self.request), **preuve)
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="NoeudMeshUtilisateur",
            objet_id=noeud.id,
            commentaire=f"Association nœud MeshCore {noeud.pubkey_hex[:12]}… -> {noeud.utilisateur.email}",
        )

    def perform_update(self, serializer):
        # Le porteur actuel et le nouveau doivent être de ses structures (23/12/2026).
        exiger_porteur_de_ma_structure(self.request, serializer.instance.utilisateur)
        if "utilisateur" in serializer.validated_data:
            exiger_porteur_de_ma_structure(self.request, serializer.validated_data["utilisateur"])
        noeud = serializer.save()
        audit_log(request=self.request, action_code="MODIFICATION", objet_type="NoeudMeshUtilisateur",
                  objet_id=noeud.id, commentaire="Nœud personnel MeshCore modifié")

    def perform_destroy(self, instance):
        exiger_porteur_de_ma_structure(self.request, instance.utilisateur)   # 23/12/2026
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="NoeudMeshUtilisateur",
                  objet_id=instance.id, commentaire="Nœud personnel MeshCore retiré")
        instance.delete()

    @action(detail=False, methods=['get'], url_path='mes-noeuds')
    def mes_noeuds(self, request):
        """Auto-service (page Paramètres du compte) : mes propres nœuds MeshCore réclamés, pas
        besoin d'être acteur institutionnel — get_permissions retombe sur IsAuthenticated pour
        toute action non listée ci-dessus."""
        noeuds = self.get_queryset().filter(utilisateur=request.user)
        return Response(NoeudMeshUtilisateurSerializer(noeuds, many=True, context={'request': request}).data)

    @action(detail=False, methods=['get'], url_path='candidats',
            permission_classes=[permissions.IsAuthenticated])
    def candidats(self, request):
        """Companions ENTENDUS par nos passerelles, pour que l'utilisateur reconnaisse le sien.

        **Ouvert à tout compte connecté, et c'est voulu.** Rattacher son nœud est la PORTE
        D'ENTRÉE du droit radio (`core/acces_radio.py` : porter un nœud actif ouvre le niveau
        opérateur). Mettre la liste de découverte derrière ce droit serait un cercle : il
        faudrait le droit pour trouver la clé qui donne le droit. Jusqu'au 11/11/2026 la
        conséquence était qu'il fallait recopier 64 caractères hexadécimaux à la main — et une
        faute de frappe rattache un nœud qui n'est pas le sien.

        La charge est **minimale** : de quoi reconnaître son appareil, rien de plus. Ni position,
        ni batterie, ni voisinage — la position d'un companion est très souvent un domicile, et
        reconnaître « c'est le mien » n'en a aucun besoin. C'est la raison pour laquelle cette
        action vit ici et n'est pas un assouplissement de `ContactMeshCoreViewSet`, qui sert tout
        l'état du réseau et reste réservé au domaine radio.

        **Les COMPANIONS seulement.** Un répéteur ne se réclame pas ici : il passe par
        `RattachementNoeudRadio`, qui exige une preuve (mot de passe ou appartenance à l'ACL),
        parce qu'un répéteur est une infrastructure dont d'autres dépendent.

        Un nœud déjà rattaché est listé comme pris, SANS nommer son titulaire : savoir qu'une clé
        est prise suffit à comprendre pourquoi on ne peut pas la réclamer."""
        pris = dict(NoeudMeshUtilisateur.objects.values_list('pubkey_hex', 'utilisateur_id'))
        contacts = ContactMeshCore.objects.filter(
            type_contact=TypeContactMeshCore.COMPANION,
        ).order_by('-dernier_advert')
        vus = {}
        for contact in contacts:
            # Un même companion est entendu par plusieurs passerelles : une ligne par clé, la
            # plus récemment entendue. Deux fois le même appareil dans une liste de choix est
            # une invitation à se tromper.
            if contact.pubkey_hex in vus:
                continue
            vus[contact.pubkey_hex] = {
                "pubkey_hex": contact.pubkey_hex,
                "nom": contact.nom or "",
                "dernier_advert": contact.dernier_advert,
                "deja_associe": contact.pubkey_hex in pris,
                # Distingué de `deja_associe` : « pris » et « pris par vous » n'appellent pas la
                # même action — le second se libère (`liberer`), le premier non.
                "a_moi": pris.get(contact.pubkey_hex) == request.user.id,
            }
        return Response(list(vus.values()))

    @action(detail=False, methods=['post'], url_path='reclamer')
    def reclamer(self, request):
        """Auto-service : n'importe quel utilisateur authentifié réclame SON PROPRE nœud
        MeshCore par sa clé publique — pas besoin d'un acteur institutionnel pour l'attribuer à
        sa place (contrairement à create, réservé à l'admin). Bloqué en zone DEMO comme le
        reste des écritures sur ces nœuds (voir docstring de la classe) : DenyInDemo ne
        s'applique qu'aux actions listées dans get_permissions, vérifié ici à la main."""
        if get_active_environment(request) == Environment.DEMO:
            return Response({'detail': "Indisponible depuis la zone de démonstration."}, status=status.HTTP_403_FORBIDDEN)
        pubkey_hex = (request.data.get('pubkey_hex') or '').strip().lower()
        if not pubkey_hex:
            return Response({'detail': "pubkey_hex requis."}, status=status.HTTP_400_BAD_REQUEST)

        existant = NoeudMeshUtilisateur.objects.filter(pubkey_hex=pubkey_hex).first()
        if existant is not None and existant.utilisateur_id != request.user.id:
            return Response({'detail': "Ce nœud est déjà réclamé par un autre compte."}, status=status.HTTP_409_CONFLICT)
        if existant is None:
            from .acces_radio import refus_de_reclamer
            refus = refus_de_reclamer(request.user, pubkey_hex=pubkey_hex)
            if refus:
                return Response({'detail': refus}, status=status.HTTP_403_FORBIDDEN)

        cree = existant is None
        if cree:
            noeud = NoeudMeshUtilisateur.objects.create(
                utilisateur=request.user, pubkey_hex=pubkey_hex,
                nom_noeud=(request.data.get('nom_noeud') or '').strip(),
                environment=get_active_environment(request),
            )
        else:
            noeud = existant
            noeud.actif = True
            if request.data.get('nom_noeud'):
                noeud.nom_noeud = request.data['nom_noeud'].strip()
            noeud.save(update_fields=['actif', 'nom_noeud'])

        audit_log(
            request=request, action_code="CREATION" if cree else "MODIFICATION",
            objet_type="NoeudMeshUtilisateur", objet_id=noeud.id,
            commentaire=f"{'Réclamation' if cree else 'Ré-activation'} auto-service du nœud MeshCore {pubkey_hex[:12]}… par {request.user.email}",
        )
        from django.core.cache import cache
        if cree and cache.add(f"radio:bienvenue:{pubkey_hex}", 1, 86400):
            # Un « Bienvenue » par nœud et par jour (22/12/2026) : déclarer puis libérer en
            # boucle faisait émettre la passerelle sans fin, devant les alertes.
            compagnon = CompagnonMeshCore.objects.filter(actif=True, principal=True).first() \
                or CompagnonMeshCore.objects.filter(actif=True).first()
            if compagnon is not None:
                MessageMeshLog.objects.create(
                    compagnon=compagnon, direction=DirectionMessageMesh.SORTANT,
                    contact_pubkey_hex=pubkey_hex, expediteur=request.user,
                    contenu="Bienvenue dans assista-crise !",
                    statut=StatutMessageMesh.EN_ATTENTE,
                    environment=get_active_environment(request),
                )
        return Response(
            NoeudMeshUtilisateurSerializer(noeud, context={'request': request}).data,
            status=status.HTTP_201_CREATED if cree else status.HTTP_200_OK,
        )

    @action(detail=False, methods=['post'], url_path='liberer')
    def liberer(self, request):
        """Auto-service : ne peut libérer que SON PROPRE nœud (filtré par utilisateur=request.user,
        jamais celui de quelqu'un d'autre même en connaissant sa clé publique)."""
        if get_active_environment(request) == Environment.DEMO:
            return Response({'detail': "Indisponible depuis la zone de démonstration."}, status=status.HTTP_403_FORBIDDEN)
        pubkey_hex = (request.data.get('pubkey_hex') or '').strip().lower()
        noeud = NoeudMeshUtilisateur.objects.filter(pubkey_hex=pubkey_hex, utilisateur=request.user).first()
        if noeud is None:
            return Response({'detail': "Nœud introuvable parmi les vôtres."}, status=status.HTTP_404_NOT_FOUND)
        audit_log(
            request=request, action_code="SUPPRESSION",
            objet_type="NoeudMeshUtilisateur", objet_id=noeud.id,
            commentaire=f"Libération auto-service du nœud MeshCore {pubkey_hex[:12]}… par {request.user.email}",
        )
        noeud.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=['get'], url_path='positions-en-mission')
    def positions_en_mission(self, request):
        """Positions actuelles des nœuds personnels d'utilisateurs membres d'une équipe dont
        la mission courante est EN_COURS — jamais en dehors d'une mission (voir demande
        produit « Maillage Terrain » : la position d'un bénévole n'est affichée sur la carte
        que pendant une mission active, pas en continu). La fraîcheur de ces positions est
        entretenue côté pont par une interrogation active pendant qu'une mission tourne (voir
        CompagnonMeshCoreViewSet.pubkeys_a_suivre) — ici on ne fait que lire la dernière
        position connue (ContactMeshCore), quelle que soit sa source (annonce passive ou
        interrogation active)."""
        noeuds = (
            NoeudMeshUtilisateur.objects.filter(
                actif=True,
                utilisateur__teams__mission_active__statut=Mission.Statut.EN_COURS,
            )
            .select_related('utilisateur')
            .distinct()
        )
        # En zone DEMO : la position et le pubkey (nécessaire pour rester "joignable pour les
        # messages", voir MessageMeshLogViewSet) restent exposés, mais jamais le lien vers la
        # vraie identité (utilisateur_id/nom) ni le nom d'équipe/mission réels — demande
        # explicite du 14/09, même principe que le blocage de NoeudMeshUtilisateurViewSet.
        est_demo = get_active_environment(request) == Environment.DEMO

        resultats = []
        memo = {}
        for noeud in noeuds:
            equipe = _equipe_en_mission_visible(request, noeud.utilisateur, memo)   # 23/12/2026
            if equipe is None:
                continue
            contact = (
                ContactMeshCore.objects.filter(pubkey_hex=noeud.pubkey_hex, location__isnull=False)
                .order_by('-dernier_advert')
                .first()
            )
            if not contact:
                continue
            resultats.append({
                'noeud_id': str(noeud.id),
                'utilisateur_id': None if est_demo else str(noeud.utilisateur_id),
                'utilisateur_nom': "Nœud de terrain" if est_demo else (
                    # nom-reel-assume: déjà anonymisé par `est_demo` juste avant
                    f"{noeud.utilisateur.first_name} {noeud.utilisateur.last_name}".strip()
                    or noeud.utilisateur.email
                ),
                'nom_noeud': noeud.nom_noeud,
                'pubkey_hex': noeud.pubkey_hex,
                'latitude': contact.location.y,
                'longitude': contact.location.x,
                'dernier_advert': contact.dernier_advert,
                'equipe_id': None if est_demo else (str(equipe.id) if equipe else None),
                'equipe_nom': None if est_demo else (equipe.name if equipe else None),
                'mission_id': None if est_demo else (str(equipe.mission_active_id) if equipe and equipe.mission_active_id else None),
                'mission_titre': None if est_demo else (equipe.mission_active.titre if equipe and equipe.mission_active else None),
                'tension_batterie_v': contact.tension_batterie_v,
                'niveau_batterie_pct': contact.niveau_batterie_pct,
                'derniere_telemetrie': contact.derniere_telemetrie,
            })
        return Response(resultats)


def _canaux_meshcore_du_compagnon(compagnon):
    """Canaux qu'un pont installe sur SA radio : canaux d'équipe et publics `#nom` -- limités,
    pour une radio d'institution (satellite), à son institution et aux canaux sans institution :
    les slots sont comptés, inutile d'y installer les équipes des autres départements."""
    # Un canal d'équipe par défaut (25/11/2026, core/radio_equipe.py) vit sur les radios des
    # membres, pas dans un emplacement de passerelle : seuls ceux marqués `sur_passerelle`.
    canaux = CanalMeshCore.objects.filter(actif=True).filter(
        Q(equipe__isnull=False, sur_passerelle=True) | Q(equipe__isnull=True, nom__startswith='#'))
    if compagnon.institution_id:
        canaux = canaux.filter(Q(institution_id=compagnon.institution_id) | Q(institution__isnull=True))
        # Canal de crise (23/11/2026) : seulement les crises de l'institution de la radio.
        from .canaux_locaux import crises_de
        canaux = canaux.filter(Q(crise__isnull=True) | Q(crise__in=list(crises_de(compagnon.institution))))
    # Depuis l'émission brute (03/12/2026), une passerelle n'a besoin d'emplacement ni pour un
    # canal de crise ni pour #ac-crises : elle les déchiffre en logiciel et les émet en brut.
    # Seul un firmware sans la commande (brut_refuse) les garde dans ses emplacements.
    if not getattr(compagnon, "brut_refuse", False):
        from .crises_radio import CANAL_ANNONCES
        canaux = canaux.filter(crise__isnull=True).exclude(nom=CANAL_ANNONCES)
    return canaux


def _equipe_en_mission_visible(request, utilisateur, memo):
    """L'équipe en mission de ce porteur que l'appelant peut voir sur la carte, sinon None
    (23/12/2026). Les positions en mission ne filtraient ni l'institution ni la zone : la zone de
    formation affichait les bénévoles de production. Il faut une mission de la zone où l'on
    travaille, et que l'appelant puisse lire (`role_crise.peut_lire_mission`)."""
    environnement = get_active_environment(request)
    for equipe in utilisateur.teams.filter(mission_active__statut=Mission.Statut.EN_COURS).select_related("mission_active"):
        mission = equipe.mission_active
        if mission.pk not in memo:
            memo[mission.pk] = (getattr(mission, "environment", environnement) == environnement
                                and (est_administrateur_reel(request) or role_crise.peut_lire_mission(request, mission)))
        if memo[mission.pk]:
            return equipe
    return None


class CommandeMeshCoreViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """File d'attente de commandes ponctuelles (advert/flood advert pour l'instant) à exécuter
    par le service-pont sur son propre companion — voir docstring du modèle. Créées uniquement
    via CompagnonMeshCoreViewSet.envoyer_advert (jamais un create() direct exposé ici : ça
    éviterait un client de fabriquer une commande pour un companion qu'il n'a pas le droit de
    piloter)."""

    queryset = CommandeMeshCore.objects.select_related('compagnon').all()
    serializer_class = CommandeMeshCoreSerializer
    http_method_names = ['get', 'patch', 'head', 'options']

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [IsInstitutionalActor()]
        # partial_update/a_executer : appelés par le service-pont (compte de service
        # authentifié, pas un acteur institutionnel) — même principe que MessageMeshLogViewSet.
        return [EstComptePont()]

    def get_queryset(self):
        from .acces_radio import borner_au_satellite
        return borner_au_satellite(super().get_queryset(), self.request.user, "compagnon__")

    @action(detail=False, methods=['get'], url_path='a-executer')
    def a_executer(self, request):
        """Commandes en attente pour un companion donné — le service-pont interroge cette
        action à intervalle régulier, même principe que MessageMeshLogViewSet.a_envoyer."""
        compagnon_id = request.query_params.get('compagnon')
        qs = self.get_queryset().filter(statut=StatutCommandeMeshCore.EN_ATTENTE)
        if compagnon_id:
            qs = qs.filter(compagnon_id=compagnon_id)
        return Response(CommandeMeshCoreSerializer(qs, many=True).data)

    def perform_update(self, serializer):
        # Horodate automatiquement le passage EN_ATTENTE -> (EXECUTEE|ECHEC), plutôt que de
        # compter sur le pont pour le faire lui-même (voir MessageMeshLog.date_envoi, jamais
        # renseigné faute de ça).
        nouveau_statut = serializer.validated_data.get('statut')
        if nouveau_statut and nouveau_statut != StatutCommandeMeshCore.EN_ATTENTE:
            serializer.save(date_execution=timezone.now())
        else:
            serializer.save()


def exiger_porteur_de_ma_structure(request, utilisateur):
    """Attribuer, modifier ou retirer le nœud personnel d'un compte : le sien, celui d'un membre
    d'une de ses structures, ou l'administrateur réel (23/12/2026 : tout acteur institutionnel
    pouvait rattacher un nœud à n'importe quel compte, ou retirer celui d'un autre)."""
    from .acces_radio import institutions_de as institutions_radio

    if est_administrateur_reel(request) or utilisateur is None or utilisateur.id == request.user.id:
        return
    if not set(institutions_radio(utilisateur)) & set(institutions_radio(request.user)):
        raise PermissionDenied("Ce compte n'est pas membre de votre structure.")


class RelaisMeshCoreViewSet(_EcritureRadioParStructure, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Répéteurs MeshCore — infrastructure pure, purement déclarative (voir docstring du
    modèle). Affichés sur la carte comme les autres points d'intérêt de l'app."""

    queryset = RelaisMeshCore.objects.select_related('institution').all()
    serializer_class = RelaisMeshCoreSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def perform_create(self, serializer):
        relais = serializer.save(environment=get_active_environment(self.request),
                                 **controler_creation_radio(self.request, serializer))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="RelaisMeshCore",
            objet_id=relais.id,
            commentaire=f"Création relais MeshCore : {relais.nom}",
        )


class TracerouteMeshCoreViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Historique des diagnostics traceroute (voir docstring du modèle) -- lecture seule,
    jamais créé/modifié ici : voir CompagnonMeshCoreViewSet.lancer_traceroute/
    traceroutes_a_executer/rapporter_traceroute pour le cycle de vie réel d'une ligne."""

    queryset = TracerouteMeshCore.objects.select_related('compagnon').all()
    serializer_class = TracerouteMeshCoreSerializer
    permission_classes = [PeutAccederRadio]

    def get_queryset(self):
        qs = super().get_queryset().order_by('-date_creation')
        compagnon_id = self.request.query_params.get('compagnon')
        if compagnon_id:
            qs = qs.filter(compagnon_id=compagnon_id)
        return qs


class TacheAdminMeshCoreViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """File des opérations d'administration à distance sur les répéteurs MeshCore.

    Jumelle de `TacheAdminMeshtasticViewSet` : posée ici, exécutée par le pont du companion
    choisi, rapportée par `rapporter`. Le mécanisme est volontairement identique (prise avec
    verrou, réessai compté à la PRISE, pas de PATCH ni de DELETE) — deux mécaniques différentes
    pour le même besoin ne feraient que diverger.

    **Ce qui lui est propre**, et qui vient du firmware MeshCore :

    - **Une écriture exige une preuve de contrôle faite** sur ce nœud
      (`RattachementNoeudRadio.statut_preuve`). Sur Meshtastic, le firmware refusait de
      lui-même si la clé d'administration n'était pas posée ; ici, qui a le mot de passe écrit.
      La vérification n'est donc pas un confort, c'est la condition.
    - **`VERIFIER_ACCES` est l'exception** : c'est la tâche qui FAIT la preuve, elle ne peut
      donc pas l'exiger. Elle reste réservée à qui peut modifier le rattachement — son
      propriétaire déclaré, ou un administrateur.
    - Les lectures (`LIRE_*`) sont ouvertes à qui a un accès radio : relever un statut ou une
      liste de voisins n'est pas un acte matériel, et c'est ce qui alimente le diagnostic."""

    queryset = TacheAdminMeshCore.objects.select_related('compagnon', 'demande_par').all()
    serializer_class = TacheAdminMeshCoreSerializer
    http_method_names = ['get', 'post', 'head', 'options']

    def get_permissions(self):
        # prendre/rapporter : le pont seul. `prendre` rend les secrets des tâches (mot de passe
        # d'un répéteur, clé d'un canal d'équipe) et tout compte connecté l'obtenait jusqu'au
        # 22/12/2026 ; `rapporter` permettait de fabriquer une preuve de contrôle.
        if self.action in ('prendre', 'rapporter'):
            return [EstComptePont()]
        return [PeutAccederRadio()]

    def get_queryset(self):
        from .acces_radio import borner_les_taches
        qs = borner_les_taches(super().get_queryset(), self.request.user)
        compagnon = self.request.query_params.get('compagnon')
        if compagnon:
            qs = qs.filter(compagnon_id=compagnon)
        pubkey = self.request.query_params.get('pubkey_cible')
        if pubkey:
            qs = qs.filter(pubkey_cible=pubkey.strip().lower())
        statut = self.request.query_params.get('statut')
        if statut:
            qs = qs.filter(statut=statut)
        return qs.order_by('-date_creation')

    def perform_create(self, serializer):
        from .acces_radio import peut_administrer_noeud_meshcore

        from .acces_radio import peut_administrer_compagnon_meshcore

        type_tache = serializer.validated_data['type_tache']
        pubkey = serializer.validated_data['pubkey_cible']
        compagnon = serializer.validated_data['compagnon']

        def _zone_prod():
            if get_active_environment(self.request) != Environment.PROD:
                raise PermissionDenied(
                    "Une écriture sur un nœud radio ne se fait pas depuis la zone de "
                    "démonstration : aucun pont n'exécuterait la tâche."
                )

        if type_tache in TACHES_ADMIN_MESHCORE_LOCALES:
            # Le nœud local : la cible EST la passerelle qui exécute (vérifié par le sérialiseur).
            if type_tache in TACHES_ADMIN_MESHCORE_LOCALES_ECRITURE:
                _zone_prod()
                if not peut_administrer_compagnon_meshcore(self.request.user, compagnon):
                    raise PermissionDenied(
                        "Seule l'institution qui a déployé cette passerelle (ou un administrateur "
                        "radio) peut la régler."
                    )
        elif type_tache in TACHES_ADMIN_MESHCORE_ECRITURE or type_tache in TACHES_ADMIN_MESHCORE_SESSION:
            _zone_prod()
            if not peut_administrer_noeud_meshcore(self.request.user, pubkey):
                raise PermissionDenied(
                    "Ce répéteur n'est pas rattaché à vous avec une preuve de contrôle faite. "
                    "Réclamez-le depuis /admin/radio (mot de passe d'administration, ou clé de "
                    "votre companion dans son ACL), puis lancez la vérification."
                )

        tache = serializer.save(
            environment=get_active_environment(self.request),
            demande_par=self.request.user,
        )
        audit_log(
            request=self.request, action_code="CREATION", objet_type="TacheAdminMeshCore",
            objet_id=tache.id,
            commentaire=f"Administration MeshCore : {tache.get_type_tache_display()} sur "
                        f"{tache.pubkey_cible[:12]}"
                        + (f" (parametres {tache.parametres})" if tache.parametres else ""),
        )

    @action(detail=False, methods=['post'], url_path='prendre')
    def prendre(self, request):
        """Le pont réclame les tâches à exécuter pour SON companion, et les verrouille.

        Reprend aussi les tâches laissées EN_COURS depuis plus de
        DELAI_RECLAMATION_TACHE_ADMIN_S : sans ça, un pont redémarré en pleine opération
        laisserait la tâche bloquée pour toujours. Le compteur de tentatives s'incrémente à la
        PRISE pour la même raison -- un pont qui meurt à chaque fois ne doit pas reprendre la
        même tâche indéfiniment."""
        compagnon_id = request.data.get('compagnon')
        if not compagnon_id:
            return Response({'detail': "'compagnon' est requis."}, status=status.HTTP_400_BAD_REQUEST)

        maintenant = timezone.now()
        perimee = maintenant - datetime.timedelta(seconds=DELAI_RECLAMATION_TACHE_ADMIN_S)

        self.get_queryset().filter(
            compagnon_id=compagnon_id, statut=StatutTacheAdminMeshtastic.EN_COURS,
            date_prise__lt=perimee, tentatives__gte=TENTATIVES_MAX_TACHE_ADMIN,
        ).update(
            statut=StatutTacheAdminMeshtastic.ECHEC, date_reponse=maintenant,
            erreur=(
                f"Reprise {TENTATIVES_MAX_TACHE_ADMIN} fois sans qu'aucun résultat soit "
                "rapporté : le pont de ce companion ne termine pas l'opération."
            ),
        )

        candidates = self.get_queryset().filter(
            compagnon_id=compagnon_id, tentatives__lt=TENTATIVES_MAX_TACHE_ADMIN,
        ).filter(
            Q(statut=StatutTacheAdminMeshtastic.EN_ATTENTE)
            | Q(statut=StatutTacheAdminMeshtastic.EN_COURS, date_prise__lt=perimee)
        ).order_by('date_creation')

        ids = list(candidates.values_list('id', flat=True)[:LOT_MAX_TACHES_ADMIN])
        if not ids:
            return Response([])
        TacheAdminMeshCore.objects.filter(id__in=ids).update(
            statut=StatutTacheAdminMeshtastic.EN_COURS,
            date_prise=maintenant,
            tentatives=F('tentatives') + 1,
        )
        taches = TacheAdminMeshCore.objects.filter(id__in=ids).select_related('compagnon')
        return Response(self._avec_identifiants(taches))

    def _avec_identifiants(self, taches):
        """Les tâches servies au pont portent le mot de passe du répéteur quand il en faut un.

        C'est le seul endroit où ce secret sort, et seulement vers le compte qui va s'en servir
        dans la seconde -- le pont vient de verrouiller ces tâches pour SON companion. Le
        chercher lui-même l'obligerait à lire tout le rattachement, et donc ceux des autres."""
        from .models import MoyenAdminRadio, RattachementNoeudRadio

        donnees = TacheAdminMeshCoreSerializer(taches, many=True).data
        rattachements = {
            r.pubkey_hex: r for r in RattachementNoeudRadio.objects.filter(
                pubkey_hex__in=[t.pubkey_cible for t in taches],
            )
        }
        for ligne, tache in zip(donnees, taches):
            rattachement = rattachements.get(tache.pubkey_cible)
            ligne['moyen_admin'] = rattachement.moyen_admin if rattachement else MoyenAdminRadio.AUCUN
            # Le nom à donner au répéteur s'il faut l'inscrire dans les contacts de la passerelle
            # (passerelle branchée seulement pour administrer : elle ne l'a jamais entendu).
            ligne['libelle'] = (rattachement.libelle or "") if rattachement else ""
            ligne['mot_de_passe'] = (
                rattachement.mot_de_passe
                if rattachement and rattachement.moyen_admin == MoyenAdminRadio.MOT_DE_PASSE
                else ""
            )
        return donnees

    @action(detail=True, methods=['post'], url_path='rapporter')
    def rapporter(self, request, pk=None):
        """Résultat d'une tâche, rapporté par le pont.

        Un échec ne clôt pas la tâche tant qu'il reste des tentatives : l'opération traverse la
        radio, et un répéteur qui n'a pas répondu n'est pas une opération invalide.

        **Cas particulier de `VERIFIER_ACCES`** : son résultat est la preuve elle-même, donc il
        est recopié dans le rattachement. Un échec DÉFINITIF seulement -- tant qu'il reste des
        tentatives, on ne déclare pas le contrôle perdu sur un répéteur qui dormait."""
        from .models import RattachementNoeudRadio, StatutPreuveRadio

        tache = self.get_object()
        succes = bool(request.data.get('succes'))
        maintenant = timezone.now()

        if succes:
            reponse = request.data.get('reponse')
            tache.statut = StatutTacheAdminMeshtastic.TERMINEE
            tache.reponse = json.dumps(reponse, ensure_ascii=False, default=str) if reponse is not None else None
            tache.erreur = None
            tache.date_reponse = maintenant
            tache.save(update_fields=['statut', 'reponse', 'erreur', 'date_reponse'])
        else:
            tache.erreur = str(request.data.get('erreur') or "Échec sans message.")[:2000]
            if tache.tentatives >= TENTATIVES_MAX_TACHE_ADMIN:
                tache.statut = StatutTacheAdminMeshtastic.ECHEC
                tache.date_reponse = maintenant
            else:
                tache.statut = StatutTacheAdminMeshtastic.EN_ATTENTE
            tache.save(update_fields=['statut', 'erreur', 'date_reponse'])

        if succes and tache.type_tache == TypeTacheAdminMeshCore.LIRE_VOISINS:
            self._enregistrer_voisinage(tache, request.data.get('reponse'), maintenant)

        if tache.type_tache == TypeTacheAdminMeshCore.VERIFIER_ACCES:
            if succes:
                nouveau, erreur = StatutPreuveRadio.VERIFIEE, ""
            elif tache.statut == StatutTacheAdminMeshtastic.ECHEC:
                nouveau, erreur = StatutPreuveRadio.ECHEC, tache.erreur
            else:
                nouveau = None
            if nouveau is not None:
                RattachementNoeudRadio.objects.filter(pubkey_hex=tache.pubkey_cible).update(
                    statut_preuve=nouveau, date_verification=maintenant,
                    erreur_verification=erreur or "",
                )

        return Response(TacheAdminMeshCoreSerializer(tache).data)

    @staticmethod
    def _enregistrer_voisinage(tache, reponse, maintenant):
        """Range un relevé de voisinage en liaisons orientées, et note s'il est complet.

        Forme de la réponse, lue dans le parseur de la bibliothèque (`meshcore/reader.py`,
        branche `BinaryReqType.NEIGHBOURS`) et non devinée :
        `{neighbours_count, results_count, pubkey_prefix_length, neighbours: [{pubkey, secs_ago, snr}]}`.
        `pubkey` est un **préfixe** de `pubkey_prefix_length` octets (4 par défaut), et `snr`
        est déjà en dB.

        Deux précautions :

        - **le sens.** `neighbours` est ce que le répéteur ENTEND : il est donc le RÉCEPTEUR de
          chaque liaison, et le voisin l'émetteur. L'inverser retournerait toutes les
          conclusions de l'analyse d'asymétrie ;
        - **la complétude.** `neighbours_count` est le total chez le répéteur, `results_count`
          ce que contient cette page. On enregistre les deux : sans eux, l'absence d'un voisin
          serait prise pour une preuve alors que la page était simplement pleine."""
        from .models import LiaisonMeshCore, ReleveVoisinageMeshCore, SourceLiaisonMeshtastic

        if not isinstance(reponse, dict):
            return
        voisins = reponse.get('neighbours')
        if not isinstance(voisins, list):
            return

        longueur = reponse.get('pubkey_prefix_length') or 4
        try:
            longueur = max(1, min(32, int(longueur)))
        except (TypeError, ValueError):
            longueur = 4

        enregistres = 0
        for voisin in voisins:
            if not isinstance(voisin, dict):
                continue
            prefixe = str(voisin.get('pubkey') or '').strip().lower()
            if not prefixe:
                continue
            snr = voisin.get('snr')
            try:
                snr = float(snr) if snr is not None else None
            except (TypeError, ValueError):
                snr = None

            ligne, cree = LiaisonMeshCore.objects.get_or_create(
                emetteur_prefixe_hex=prefixe,
                recepteur_pubkey_hex=tache.pubkey_cible,
                source=SourceLiaisonMeshtastic.VOISINAGE,
                environment=tache.environment,
                defaults={'snr': snr, 'prefixe_octets': longueur, 'dernier_vu': maintenant},
            )
            if not cree:
                # On retient le MEILLEUR SNR observé, comme côté Meshtastic : une mesure basse
                # peut venir d'une interférence passagère, la meilleure dit ce dont la liaison
                # est capable.
                if snr is not None and (ligne.snr is None or snr > ligne.snr):
                    ligne.snr = snr
                ligne.nombre += 1
                ligne.prefixe_octets = longueur
                ligne.dernier_vu = maintenant
                ligne.save(update_fields=['snr', 'nombre', 'prefixe_octets', 'dernier_vu'])
            enregistres += 1

        try:
            total = int(reponse.get('neighbours_count'))
        except (TypeError, ValueError):
            total = enregistres
        try:
            recus = int(reponse.get('results_count'))
        except (TypeError, ValueError):
            recus = enregistres

        ReleveVoisinageMeshCore.objects.update_or_create(
            pubkey_hex=tache.pubkey_cible, environment=tache.environment,
            defaults={'total_annonce': max(total, 0), 'recus': max(recus, 0),
                      'prefixe_octets': longueur, 'date_releve': maintenant},
        )


def enregistrer_compteurs_meshcore(recepteur, compteurs, environment, maintenant):
    """Ajoute les trames comptées à l'heure en cours ; purge au-delà de 30 jours."""
    from datetime import timedelta
    from .models import CompteurPaquetsMeshCore
    heure = maintenant.replace(minute=0, second=0, microsecond=0)
    for type_paquet, nombre in compteurs.items():
        objet, cree = CompteurPaquetsMeshCore.objects.get_or_create(
            recepteur_pubkey_hex=recepteur.lower(), heure=heure, type_paquet=type_paquet[:20],
            environment=environment, defaults={"nombre": nombre})
        if not cree:
            CompteurPaquetsMeshCore.objects.filter(pk=objet.pk).update(nombre=F('nombre') + nombre)
    CompteurPaquetsMeshCore.objects.filter(heure__lt=maintenant - timedelta(days=30)).delete()


class SourceObservateurMeshCoreViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Brokers où des observateurs MeshCore republient ce qu'ils entendent.

    Déclarés en base et non en variable d'environnement : il y a plusieurs brokers (deux
    « analyzer » publics intégrés au firmware observateur, plus les brokers privés), chacun a
    ses identifiants, et un exploitant peut n'ouvrir la lecture que sur un préfixe. En ajouter
    un ne doit pas demander de redéployer le pont.

    `avec-identifiants` livre le mot de passe en clair : réservé aux comptes de pont, comme les
    autres secrets radio (voir EstComptePont)."""

    queryset = SourceObservateurMeshCore.objects.select_related('institution').all()
    serializer_class = SourceObservateurMeshCoreSerializer

    def get_permissions(self):
        if self.action == 'avec_identifiants':
            return [EstComptePont()]
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            # Déclarer un broker tiers engage une connexion sortante permanente depuis le pont :
            # c'est un acte d'exploitation, pas une opération radio courante.
            return [_EstAdministrateurReel()]
        return [PeutAccederRadio()]

    def get_queryset(self):
        qs = super().get_queryset().order_by('nom')
        # Les brokers d'observateurs sont lus par le pont central ; un satellite n'a droit
        # qu'aux identifiants de ceux de sa propre institution (22/12/2026).
        from .acces_radio import satellite_du_compte
        satellite = satellite_du_compte(self.request.user)
        if satellite is not None:
            qs = qs.filter(institution_id=satellite.institution_id) if satellite.institution_id else qs.none()
        return qs

    @action(detail=False, methods=['get'], url_path='avec-identifiants')
    def avec_identifiants(self, request):
        """Les sources actives, mot de passe compris, pour le pont."""
        sources = self.get_queryset().filter(actif=True)
        return Response([
            {
                'id': str(source.id),
                'nom': source.nom,
                'broker_host': source.broker_host,
                'broker_port': source.broker_port,
                'mqtt_username': source.mqtt_username,
                'mqtt_password': source.mqtt_password,
                'mqtt_use_tls': source.mqtt_use_tls,
                'type_source': source.type_source,
                'mqtt_transport': source.mqtt_transport,
                'mqtt_ws_chemin': source.mqtt_ws_chemin,
                'filtre_topic': source.filtre_topic,
            }
            for source in sources
        ])

    @action(detail=True, methods=['post'], url_path='rapporter-etat')
    def rapporter_etat(self, request, pk=None):
        """État de la connexion, rapporté par le pont.

        Sans lui, un abonnement refusé serait de nouveau silencieux — c'est exactement la
        panne qu'on a mis une journée à voir côté Meshtastic le 10/11/2026."""
        source = self.get_object()
        etat = (request.data.get('etat') or '').strip()[:20]
        if not etat:
            return Response({'detail': "'etat' est requis."}, status=status.HTTP_400_BAD_REQUEST)
        source.dernier_etat = etat
        source.derniere_erreur = (request.data.get('erreur') or '')[:2000] or None
        if etat == 'CONNECTE':
            source.derniere_connexion = timezone.now()
        source.save(update_fields=['dernier_etat', 'derniere_erreur', 'derniere_connexion'])
        return Response(SourceObservateurMeshCoreSerializer(source).data)


class NoeudPublicMeshCoreViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Cartographie du réseau MeshCore public, importée d'une instance CoreScope.

    Lecture seule : ces lignes ne se saisissent pas, elles s'importent
    (`manage.py importer_cartographie_meshcore`). Les modifier à la main créerait une
    divergence avec l'instance d'origine que rien ne signalerait.

    Par construction, la table ne contient que des **répéteurs et des rooms** — jamais de
    companion, dont la position est souvent un domicile (voir la docstring du modèle)."""

    queryset = NoeudPublicMeshCore.objects.all()
    serializer_class = NoeudPublicMeshCoreSerializer
    permission_classes = [PeutAccederRadio]

    def get_queryset(self):
        qs = super().get_queryset().exclude(location__isnull=True)
        role = self.request.query_params.get('role')
        if role:
            qs = qs.filter(role=role)
        if self.request.query_params.get('actifs') == '1':
            qs = qs.filter(relais_actif=True)
        return qs.order_by('-score_utilite', 'nom')

    @action(detail=False, methods=['get'], url_path='geojson')
    def geojson(self, request):
        """Points prêts pour la carte, avec de quoi les colorer.

        On sert le score d'utilité tel que l'instance l'a calculé, et non une note de notre
        cru : il vient d'un volume d'observations qu'on n'a pas. C'est de la couverture
        **constatée**, pas un calcul de relief -- et les deux ne répondent pas à la même
        question (voir § planification radio)."""
        points = []
        for noeud in self.get_queryset():
            points.append({
                "type": "Feature",
                "geometry": {"type": "Point",
                             "coordinates": [noeud.location.x, noeud.location.y]},
                "properties": {
                    "pubkey": noeud.pubkey_hex,
                    "nom": noeud.nom or noeud.pubkey_hex[:12],
                    "role": noeud.role,
                    "actif": noeud.relais_actif,
                    "relais_24h": noeud.relais_24h,
                    "utilite": noeud.score_utilite,
                    "note": noeud.note_utilite,
                    "couverture": noeud.score_couverture,
                    "redondance": noeud.score_redondance,
                    "pont": noeud.score_pont,
                    # Exposée parce qu'elle décide de ce qu'on peut conclure des chemins de ce
                    # nœud : à 1 octet, ses sauts ne sont pas une preuve de topologie.
                    "taille_hash": noeud.taille_hash,
                    "dernier_vu": noeud.dernier_vu.isoformat() if noeud.dernier_vu else None,
                },
            })
        return Response({"type": "FeatureCollection", "features": points})

    @action(detail=False, methods=['get'], url_path='resume')
    def resume(self, request):
        """De quoi dire à l'écran ce que vaut cette cartographie : d'où elle vient, quand, et
        ce qu'elle contient. Une carte sans sa provenance ni sa date se lit comme un fait."""
        from django.db.models import Count, Max, Min

        qs = self.get_queryset()
        par_role = {
            ligne['role']: ligne['nombre']
            for ligne in qs.values('role').annotate(nombre=Count('id'))
        }
        agregats = qs.aggregate(
            importe_le=Max('date_import'), plus_ancien=Min('dernier_vu'),
            plus_recent=Max('dernier_vu'),
        )
        par_hash = {
            str(ligne['taille_hash']): ligne['nombre']
            for ligne in qs.values('taille_hash').annotate(nombre=Count('id'))
            if ligne['taille_hash']
        }
        return Response({
            "instances": sorted(set(qs.values_list('instance', flat=True))),
            "total": qs.count(),
            "par_role": par_role,
            "actifs": qs.filter(relais_actif=True).count(),
            "par_taille_hash": par_hash,
            "importe_le": agregats['importe_le'],
            "vu_entre": [agregats['plus_ancien'], agregats['plus_recent']],
        })
