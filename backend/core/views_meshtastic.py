# Meshtastic : compagnons, nœuds, messages, canaux, liaisons, tâches d'administration.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.decorators import action
from rest_framework import viewsets, status, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError, transaction
from django.db.models import Q, F
from django.utils import timezone
import json
import datetime
import uuid
from .audit import audit_log
from .perimetre_admin import (
    admin_sans_filtre,
    est_administrateur as _est_administrateur_plateforme,
    institutions_visibles,
)
from .permissions import (
    est_administrateur_reel,
    PeutAccederRadioOuPont,
    EstComptePont,
    PeutAgirPourCompagnon,
    PeutEcrireMessageMesh,
    PeutEcrireMessageCanal,
    PeutAccederRadio,
    IsInstitutionalActor,
    DenyInDemo,
    get_active_environment,
    nom_affichable,
)
from .views_socle import logger, EnvironmentScopedViewSetMixin, _logger_sync
from .views_mesh_commun import (
    ACTIONS_PONTS_RADIO,
    _detecter_mot_cle_sos,
    _echo_de_nos_messages,
    _canal_est_dedie_urgence,
    _signaler_sos_mesh,
    _alerter_panne_companion,
    _verifier_debit_mesh_sortant,
    MESHTASTIC_MAX_OCTETS,
    _prefixe_expediteur_mesh_sortant,
    _decouper_message_mesh,
    _satellite_appelant_ou_403,
    _noeuds_visibles,
    _environnement_message_canal,
    _messages_de_canal_du_satellite,
    _marquer_envoi,
    LOT_MAX_TACHES_ADMIN,
)
from .views_meshcore_messages import (
    _controler_sortant_humain,
    _messages_de_canal_lisibles,
    _tient_toutes_les_radios,
    _RemiseParUnPont,
    exiger_la_main_radio,
    controler_creation_radio,
    _EcritureRadioParStructure,
)
from .views_meshcore import (
    CompagnonMeshCoreViewSet,
    _equipe_en_mission_visible,
    exiger_porteur_de_ma_structure,
)
from .models import (
    Environment,
    UserRole,
    SourceLiaisonMeshtastic,
    LiaisonMeshtastic,
    DirectionMessageMesh,
    StatutMessageMesh,
    ProtocoleMesh,
    MeshtasticConnexionType,
    CompagnonMeshtastic,
    NoeudUtilisateurMeshtastic,
    MessageMeshtasticLog,
    CanalMeshtastic,
    MessageCanalMeshtastic,
    ContactMeshtastic,
    TacheAdminMeshtastic,
    StatutTacheAdminMeshtastic,
    TypeTacheAdminMeshtastic,
    TACHES_ADMIN_ECRITURE,
    TENTATIVES_MAX_TACHE_ADMIN,
    DELAI_RECLAMATION_TACHE_ADMIN_S,
    ConfigurationNoeudMeshtastic,
    Satellite,
    Mission,
)
from .serializers import (
    LiaisonMeshtasticSerializer,
    TacheAdminMeshtasticSerializer,
    ConfigurationNoeudMeshtasticSerializer,
    CompagnonMeshtasticSerializer,
    NoeudUtilisateurMeshtasticSerializer,
    MessageMeshtasticLogSerializer,
    CanalMeshtasticSerializer,
    MessageCanalMeshtasticSerializer,
    ContactMeshtasticSerializer,
)


class CompagnonMeshtasticViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Identités de nœud Meshtastic logicielles utilisées comme passerelle via un broker MQTT
    tiers (voir docstring du modèle et `meshtastic-bridge/`, hors de ce dépôt Django). Même
    posture que CompagnonMeshCoreViewSet : phase de test, IsInstitutionalActor en écriture."""

    queryset = CompagnonMeshtastic.objects.select_related('institution').all()
    serializer_class = CompagnonMeshtasticSerializer

    def get_queryset(self):
        # Un satellite ne voit que ses radios (22/12/2026) : son compte lisait la clé privée et
        # le mot de passe MQTT de n'importe quelle passerelle.
        from .acces_radio import borner_au_satellite
        return borner_au_satellite(super().get_queryset(), self.request.user)

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            # Jamais depuis la zone de formation, comme son miroir MeshCore (23/12/2026).
            return [IsInstitutionalActor(), DenyInDemo()]
        # Ces deux actions livrent des SECRETS en clair (mot de passe MQTT, clé privée X25519) :
        # « authentifié » ne suffit pas, voir EstComptePont.
        if self.action in ('avec_cle_privee', 'actifs_avec_identifiants', 'annuaire_cles',
                           'rapporter_telemetrie', 'positions_a_demander',
                           # Tout compte pouvait les appeler jusqu'au 22/12/2026.
                           'rapporter_etat', 'rapporter_cle_publique', 'rapporter_liaisons',
                           'synchroniser_contacts'):
            return [EstComptePont()]
        if self.action == 'tableau':
            return [PeutAccederRadio()]
        return [permissions.IsAuthenticated()]

    @action(detail=True, methods=['get'], url_path='positions-a-demander')
    def positions_a_demander(self, request, pk=None):
        """Nœuds personnels à qui demander leur position par radio (30/11/2026,
        core/relais_radio.py) : intervenants engagés dont le contact data est perdu depuis
        5 min (ou sans application), entendus par CE companion, une fois toutes les 5 min au
        plus. Le pont appelle chaque minute."""
        from .relais_radio import a_interroger, entendu_depuis, utilisateurs_engages_q
        compagnon = self.get_object()
        # Entendus dans les dernières 24 h seulement : un nœud muet ne répondrait pas, et la
        # demande partirait pour rien sur le canal (souvent public).
        entendus = ContactMeshtastic.objects.filter(
            compagnon=compagnon, dernier_entendu__gte=entendu_depuis(),
        ).values_list('node_num', flat=True)
        paires = (
            NoeudUtilisateurMeshtastic.objects.filter(actif=True, node_num__in=list(entendus))
            .filter(utilisateurs_engages_q())
            .values_list('node_num', 'utilisateur_id')
            .distinct()
        )
        return Response({'noeuds': a_interroger(list(paires))})

    @action(detail=True, methods=['get'], url_path='annuaire-cles')
    def annuaire_cles(self, request, pk=None):
        """Ce que le pont doit savoir pour échanger les clés publiques (17/11/2026).

        `cles` : les clés déjà captées pour ce companion. Sans elles, un pont qui redémarre
        ne peut plus lire un message chiffré par clé publique tant que l'expéditeur n'a pas
        réannoncé son identité -- trois heures par défaut sur un appareil.

        `prioritaires` : les nœuds à qui on parle réellement PAR CE COMPANION -- ses
        correspondants des trente derniers jours, et les nœuds rattachés à un compte qu'il a
        déjà entendus. Le pont se présente à eux nommément et leur demande leur identité. Pas
        à tous les nœuds entendus : chaque demande descend sur la radio par les passerelles,
        et un broker régional en voit passer des centaines.

        Deux corrections du 17/11/2026, constatées en production. La liste contenait tous
        les nœuds rattachés à un compte, quel que soit le companion : celui de La Réunion
        interrogeait des nœuds de métropole sur un broker où ils ne sont pas. Et elle
        excluait les nœuds dont on a déjà la clé, alors que c'est la NÔTRE qui leur manque :
        sur un broker qui ne route une annonce « à tous » que s'il sait où est l'émetteur,
        seul un envoi adressé leur parvient.

        Réservé aux ponts : des clés publiques ne sont pas secrètes, mais la liste dit avec
        qui l'institution correspond."""
        compagnon = self.get_object()
        contacts = dict(
            ContactMeshtastic.objects.filter(compagnon=compagnon)
            .values_list('node_num', 'public_key_hex')
        )
        cles = {n: c for n, c in contacts.items() if c}
        depuis = timezone.now() - datetime.timedelta(days=30)
        suivis = set(
            NoeudUtilisateurMeshtastic.objects.filter(node_num__in=list(contacts))
            .values_list('node_num', flat=True)
        )
        suivis.update(
            MessageMeshtasticLog.objects.filter(compagnon=compagnon, date_creation__gte=depuis)
            .values_list('contact_node_num', flat=True).distinct()
        )
        suivis.discard(compagnon.node_num)
        return Response({
            'cles': [{'node_num': n, 'public_key_hex': c} for n, c in cles.items()],
            'prioritaires': sorted(suivis),
        })

    @action(detail=False, methods=['post'], url_path='enregistrer-depuis-satellite')
    def enregistrer_depuis_satellite(self, request):
        """Auto-enregistrement idempotent d'un companion détecté par un satellite (voir
        satellite/detecter_noeud_serie.py et CompagnonMeshCoreViewSet.enregistrer_depuis_satellite,
        même principe) — identifié par node_num (unique en base, contrairement à serie_device
        qui peut changer). node_num n'est connu qu'APRÈS une première connexion réussie au vrai
        appareil (assigné par son firmware, pas choisi par nous comme en mode MQTT) : le
        satellite doit se connecter une fois avant de pouvoir appeler cette action."""
        satellite = _satellite_appelant_ou_403(request)
        try:
            node_num = int(request.data.get('node_num'))
        except (TypeError, ValueError):
            return Response({"error": "node_num (entier) requis."}, status=status.HTTP_400_BAD_REQUEST)

        defaults = {
            "institution": satellite.institution,
            "satellite": satellite,
            "nom": request.data.get('nom') or f"Satellite {satellite.nom}",
            "connexion_type": request.data.get('connexion_type', MeshtasticConnexionType.SERIE),
            "serie_device": request.data.get('serie_device'),
            "tcp_host": request.data.get('tcp_host'),
            "tcp_port": request.data.get('tcp_port'),
            "ble_adresse": request.data.get('ble_adresse'),
            # Une radio retirée puis rebranchée redevient active (voir retirer_du_satellite).
            "actif": True,
        }
        deja = CompagnonMeshtastic.objects.filter(node_num=node_num).first()
        if deja is not None and deja.satellite_id != satellite.id and (
                deja.satellite_id is not None
                or (deja.institution_id is not None and deja.institution_id != satellite.institution_id)
                or (deja.institution_id is None and deja.connexion_type != MeshtasticConnexionType.NAVIGATEUR)):
            # Elle prenait la passerelle d'une autre structure en donnant son numéro (22/12/2026).
            return Response(
                {"error": "Cette radio est déjà tenue par une autre structure. Faites-la libérer "
                          "par son gestionnaire, ou écrivez-nous."},
                status=status.HTTP_409_CONFLICT)
        compagnon, cree = CompagnonMeshtastic.objects.update_or_create(node_num=node_num, defaults=defaults)
        audit_log(
            request=request, action_code="CREATION" if cree else "MODIFICATION", objet_type="CompagnonMeshtastic",
            objet_id=compagnon.id,
            commentaire=f"Companion Meshtastic {'créé' if cree else 'mis à jour'} automatiquement par le satellite {satellite.nom}.",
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
        compagnon = CompagnonMeshtastic.objects.filter(pk=pk, satellite=satellite).first()
        if compagnon is None:
            return Response({"error": "Cette radio n'est pas tenue par cette passerelle."},
                            status=status.HTTP_404_NOT_FOUND)
        compagnon.actif = False
        compagnon.dernier_etat = "DECONNECTE"
        compagnon.save(update_fields=['actif', 'dernier_etat'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="CompagnonMeshtastic",
            objet_id=compagnon.id,
            commentaire=f"Radio « {compagnon.nom} » retirée de la passerelle {satellite.nom}.",
        )
        return Response({"actif": False})

    @action(detail=False, methods=['get'], url_path='envoyables')
    def envoyables(self, request):
        """Résumé minimal (id/nom/broker_host, jamais mqtt_username/mqtt_password) des brokers
        actifs — pour choisir lequel dans le sélecteur de réclamation de nœud (page Paramètres
        du compte) sans passer par actifs-avec-identifiants (réservé au pont, expose les
        identifiants en clair)."""
        from .relais_navigateur import emetteurs
        compagnons = emetteurs(self.get_queryset().filter(actif=True))
        return Response([
            {"id": str(c.id), "nom": c.nom, "broker_host": c.broker_host}
            for c in compagnons
        ])

    # Mêmes règles que la passerelle MeshCore (23/12/2026) : tout acteur institutionnel pouvait
    # modifier le broker, l'identifiant et le mot de passe MQTT, la structure ou l'état de la
    # passerelle d'une autre structure, ou la supprimer.
    _controler_structure = CompagnonMeshCoreViewSet._controler_structure
    _exiger_la_main = CompagnonMeshCoreViewSet._exiger_la_main

    def perform_update(self, serializer):
        if 'institution' in serializer.validated_data:
            self._controler_structure(serializer.instance.institution, serializer.validated_data['institution'])
        if serializer.instance.institution_id is None:
            if set(serializer.validated_data) - {'institution'} and self.request.user.type != UserRole.ADMINISTRATOR:
                self._exiger_la_main(serializer.instance)
        else:
            self._exiger_la_main(serializer.instance)
        if 'satellite' in serializer.validated_data and self.request.user.type != UserRole.ADMINISTRATOR:
            serializer.validated_data.pop('satellite')
        compagnon = serializer.save()
        audit_log(request=self.request, action_code="MODIFICATION", objet_type="CompagnonMeshtastic",
                  objet_id=compagnon.id, commentaire=f"Passerelle Meshtastic {compagnon.nom} modifiée")

    def perform_destroy(self, instance):
        self._exiger_la_main(instance)
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="CompagnonMeshtastic",
                  objet_id=instance.id, commentaire=f"Passerelle Meshtastic {instance.nom} supprimée")
        instance.delete()

    def perform_create(self, serializer):
        institution = serializer.validated_data.get('institution')
        if institution is None:
            institution = getattr(self.request.user, 'institution', None)
        else:
            self._controler_structure(None, institution)
        if self.request.user.type != UserRole.ADMINISTRATOR:
            serializer.validated_data.pop('satellite', None)
        compagnon = serializer.save(environment=get_active_environment(self.request), institution=institution)
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="CompagnonMeshtastic",
            objet_id=compagnon.id,
            commentaire=f"Création companion Meshtastic : {compagnon.nom}",
        )

    @action(detail=True, methods=['post'], url_path='rapporter-etat')
    def rapporter_etat(self, request, pk=None):
        """Même rôle que CompagnonMeshCoreViewSet.rapporter_etat : le pont appelle ceci à
        chaque changement d'état de sa connexion MQTT."""
        compagnon = self.get_object()
        etat = request.data.get('etat')
        if etat not in ('CONNECTE', 'DECONNECTE', 'ERREUR'):
            return Response({'detail': "etat doit être CONNECTE, DECONNECTE ou ERREUR."}, status=status.HTTP_400_BAD_REQUEST)

        etat_precedent = compagnon.dernier_etat
        compagnon.dernier_etat = etat
        if etat == 'CONNECTE':
            compagnon.derniere_connexion = timezone.now()
            compagnon.derniere_erreur = None
        elif etat == 'ERREUR':
            compagnon.derniere_erreur = request.data.get('erreur', '')

        compagnon.save(update_fields=['dernier_etat', 'derniere_connexion', 'derniere_erreur'])

        # Voir CompagnonMeshCoreViewSet.rapporter_etat pour le détail du garde-fou
        # edge-triggered (évite une alerte en continu pendant une panne prolongée).
        est_en_panne = etat in ('ERREUR', 'DECONNECTE')
        etait_en_panne = etat_precedent in ('ERREUR', 'DECONNECTE')
        if est_en_panne != etait_en_panne:
            try:
                _alerter_panne_companion(request, compagnon, en_panne=est_en_panne)
            except Exception:
                logger.exception("Échec de l'alerte de changement d'état pour le companion %s.", compagnon.id)

        return Response(CompagnonMeshtasticSerializer(compagnon).data)

    @action(detail=True, methods=['post'], url_path='rapporter-cle-publique')
    def rapporter_cle_publique(self, request, pk=None):
        """Le pont rapporte la clé publique de l'APPAREIL physique, lue à la connexion.

        Sans elle, l'administration à distance est inutilisable : c'est cette clé-là qu'il faut
        inscrire dans `security.admin_key` des nœuds à administrer, et elle n'est connue que de
        l'appareil (elle n'a rien à voir avec l'identité logicielle X25519 du companion, qui ne
        sert qu'en mode MQTT). La page d'administration l'affiche pour qu'on puisse la recopier.

        Publique par nature : rien à chiffrer, rien à cacher."""
        compagnon = self.get_object()
        cle = (request.data.get('cle_publique_hex') or '').strip().lower()
        # 32 octets en hexadécimal : une clé X25519. On refuse tout le reste plutôt que de
        # ranger n'importe quoi dans un champ que l'exploitant va recopier à la main.
        if cle and (len(cle) != 64 or any(c not in '0123456789abcdef' for c in cle)):
            return Response(
                {'detail': "cle_publique_hex doit faire 64 caractères hexadécimaux (32 octets)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if compagnon.cle_publique_appareil_hex != cle:
            compagnon.cle_publique_appareil_hex = cle
            compagnon.save(update_fields=['cle_publique_appareil_hex'])
        return Response({'id': str(compagnon.id), 'cle_publique_appareil_hex': cle})

    @action(detail=True, methods=['get'], url_path='avec-cle-privee')
    def avec_cle_privee(self, request, pk=None):
        """Expose la clé privée X25519 EN CLAIR — jamais via la sérialisation normale (voir
        CompagnonMeshtasticSerializer, qui l'exclut explicitement). Réservé au pont, qui en a
        besoin pour calculer l'échange Diffie-Hellman d'un DM chiffré par clé publique (PKI) —
        même principe que CanalMeshtasticViewSet.avec_cle pour les PSK de canal."""
        compagnon = self.get_object()
        return Response({
            'id': str(compagnon.id), 'x25519_private_key_hex': compagnon.x25519_private_key_hex,
            'x25519_public_key_hex': compagnon.x25519_public_key_hex,
        })

    @action(detail=False, methods=['get'], url_path='actifs-avec-identifiants')
    def actifs_avec_identifiants(self, request):
        """Config complète (mqtt_password, x25519_private_key_hex) de tous les companions actifs
        — jamais via la sérialisation normale. Le pont s'en sert au démarrage pour ouvrir UNE
        connexion MQTT par broker configuré, en parallèle (plusieurs brokers actifs en même
        temps, demande explicite du 14/09), plutôt que d'être épinglé à un seul COMPAGNON_ID.

        Chaque companion n'est servi qu'au pont qui peut l'ouvrir (22/10/2026) : le pont d'un
        satellite (son compte de service) ne reçoit que les radios branchées sur sa machine ;
        le pont du central, tout sauf celles-ci. Avant, tous recevaient tout : le central
        réessayait sans fin d'ouvrir /dev/ttyACM0 du satellite de la Loire, et ce satellite
        ouvrait la connexion MQTT du central avec ses identifiants -- la même identité radio
        connectée deux fois au broker."""
        # Une radio relayée par un navigateur est sur le poste de quelqu'un : aucun pont ne doit
        # l'ouvrir. Et pour ce pont-ci c'est pire qu'un échec — il traite tout type inconnu comme
        # du MQTT, il se connecterait donc au broker avec l'identité de cette radio.
        compagnons = self.get_queryset().filter(actif=True).exclude(
            connexion_type=MeshtasticConnexionType.NAVIGATEUR)
        satellite = Satellite.objects.filter(compte_service=request.user).first()
        if satellite is not None:
            compagnons = compagnons.filter(satellite=satellite)
        else:
            compagnons = compagnons.filter(satellite__isnull=True)
        return Response([
            {
                'id': str(c.id), 'nom': c.nom, 'node_num': c.node_num,
                'connexion_type': c.connexion_type,
                'broker_host': c.broker_host, 'broker_port': c.broker_port,
                'topic_racine': c.topic_racine,
                'topic_racine_emission': c.topic_racine_emission,
                'mqtt_username': c.mqtt_username, 'mqtt_password': c.mqtt_password,
                'mqtt_use_tls': c.mqtt_use_tls,
                'tcp_host': c.tcp_host, 'tcp_port': c.tcp_port,
                'serie_device': c.serie_device, 'ble_adresse': c.ble_adresse,
                'chiffrement_supporte': c.chiffrement_supporte,
                'x25519_private_key_hex': c.x25519_private_key_hex,
                'x25519_public_key_hex': c.x25519_public_key_hex,
            }
            for c in compagnons
        ])

    @action(detail=True, methods=['post'], url_path='rapporter-liaisons')
    def rapporter_liaisons(self, request, pk=None):
        """Le pont rapporte les liaisons radio qu'il a observées : « ce récepteur a entendu cet
        émetteur, à ce SNR ». Agrégation par (émetteur, récepteur, source) : on garde le MEILLEUR
        SNR et on incrémente le compteur, plutôt que de journaliser chaque réception — à l'échelle
        d'un réseau départemental ce serait des millions de lignes pour une information qui ne
        sert qu'agrégée.

        Payload : {"liaisons": [{"emetteur", "recepteur", "source", "snr", "rssi"}, ...]}.
        Jamais de tout-ou-rien : une entrée invalide est comptée et ignorée, les autres passent."""
        compagnon = self.get_object()
        liaisons = request.data.get('liaisons', [])
        if not isinstance(liaisons, list):
            return Response({'detail': "'liaisons' doit être une liste."},
                            status=status.HTTP_400_BAD_REQUEST)

        environment = compagnon.environment
        maintenant = timezone.now()
        enregistrees, ignorees = 0, 0
        for brute in liaisons[:5000]:      # borne de sécurité : un pont ne doit pas noyer l'API
            try:
                emetteur = int(brute['emetteur'])
                recepteur = int(brute['recepteur'])
                source = brute['source']
            except (KeyError, TypeError, ValueError):
                ignorees += 1
                continue
            if source not in SourceLiaisonMeshtastic.values or emetteur == recepteur:
                ignorees += 1
                continue
            enregistrer_liaison_meshtastic(emetteur, recepteur, source, brute.get('snr'), brute.get('rssi'),
                                           environment, maintenant)
            enregistrees += 1

        return Response({'enregistrees': enregistrees, 'ignorees': ignorees})

    @action(detail=True, methods=['post'], url_path='rapporter-telemetrie')
    def rapporter_telemetrie(self, request, pk=None):
        """Mesures de télémétrie et compteurs de paquets par type, rapportés par le pont chaque
        minute (19/11/2026). Jamais de tout-ou-rien : une entrée invalide est ignorée."""
        return Response(enregistrer_telemetrie_meshtastic(self.get_object(), request.data))

    @action(detail=True, methods=['get'], url_path='tableau')
    def tableau(self, request, pk=None):
        """Le tableau radio d'une passerelle (19/11/2026), sur une fenêtre de 1 h, 6 h, 24 h ou
        7 jours : séries de sa propre télémétrie, répartition des paquets par type, nœuds
        entendus (batterie, sauts, meilleur SNR reçu, dernière écoute), derniers traceroutes."""
        from .tableau_radio import construire_tableau, historique_noeud
        fenetre = request.query_params.get('fenetre', '6h')
        noeud = request.query_params.get('noeud')
        if noeud is not None:
            try:
                return Response(historique_noeud(self.get_object(), int(noeud), fenetre))
            except ValueError:
                return Response({'noeud': 'Numéro de nœud attendu.'}, status=400)
        return Response(construire_tableau(self.get_object(), fenetre))

    @action(detail=True, methods=['post'], url_path='synchroniser-contacts')
    def synchroniser_contacts(self, request, pk=None):
        """Le pont appelle ceci avec les nœuds Meshtastic découverts passivement sur MQTT
        (paquets NodeInfo/Position décodés) — upsert par (compagnon, node_num), même logique
        que CompagnonMeshCoreViewSet.synchroniser_contacts (jamais de suppression : un nœud qui
        n'apparaît plus reste visible, juste potentiellement hors de portée)."""
        compagnon = self.get_object()
        contacts = request.data.get('contacts', [])
        if not isinstance(contacts, list):
            return Response({'detail': "'contacts' doit être une liste."}, status=status.HTTP_400_BAD_REQUEST)

        synchronises = 0
        for contact in contacts:
            node_num = contact.get('node_num')
            if node_num is None:
                continue
            defaults = {}
            if 'long_name' in contact:
                defaults['long_name'] = contact.get('long_name') or ''
            if 'short_name' in contact:
                defaults['short_name'] = contact.get('short_name') or ''
            if 'hardware_model' in contact:
                defaults['hardware_model'] = contact.get('hardware_model') or None
            if contact.get('public_key_hex'):
                defaults['public_key_hex'] = contact['public_key_hex']
            lat, lon = contact.get('latitude'), contact.get('longitude')
            if lat and lon:
                from django.contrib.gis.geos import Point
                defaults['location'] = Point(float(lon), float(lat), srid=4326)
            dernier_advert = contact.get('dernier_advert')
            if dernier_advert:
                from datetime import datetime, timezone as dt_timezone
                defaults['dernier_advert'] = datetime.fromtimestamp(dernier_advert, tz=dt_timezone.utc)
            if isinstance(contact.get('sauts'), int) and 0 <= contact['sauts'] <= 15:
                defaults['sauts'] = contact['sauts']
            if contact.get('dernier_entendu'):
                from datetime import datetime, timezone as dt_timezone
                defaults['dernier_entendu'] = datetime.fromtimestamp(contact['dernier_entendu'], tz=dt_timezone.utc)

            ContactMeshtastic.objects.update_or_create(
                compagnon=compagnon, node_num=node_num,
                defaults={**defaults, 'environment': get_active_environment(request)},
            )
            synchronises += 1
            if 'location' in defaults:
                # Nœud personnel d'un intervenant sans contact data : la radio prend le relais.
                from .relais_radio import position_radio_recue
                for uid in NoeudUtilisateurMeshtastic.objects.filter(actif=True, node_num=node_num).values_list('utilisateur_id', flat=True):
                    position_radio_recue(uid, defaults['location'], get_active_environment(request))

        return Response({'synchronises': synchronises})


class NoeudUtilisateurMeshtasticViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Correspondance node_num Meshtastic <-> compte utilisateur — voir docstring du modèle."""

    queryset = NoeudUtilisateurMeshtastic.objects.select_related('utilisateur').all()
    serializer_class = NoeudUtilisateurMeshtasticSerializer

    def get_queryset(self):
        return _noeuds_visibles(self, super().get_queryset())

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            # Jamais depuis la zone de formation, comme son miroir MeshCore (23/12/2026).
            return [IsInstitutionalActor(), DenyInDemo()]
        if self.action == 'positions_en_mission':
            return [IsInstitutionalActor()]
        if self.action in ('list', 'retrieve'):
            return [PeutAccederRadioOuPont()]
        return [permissions.IsAuthenticated()]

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
            objet_type="NoeudUtilisateurMeshtastic",
            objet_id=noeud.id,
            commentaire=f"Association nœud Meshtastic {noeud.node_num:08x} -> {noeud.utilisateur.email}",
        )

    def perform_update(self, serializer):
        # Le porteur actuel et le nouveau doivent être de ses structures (23/12/2026).
        exiger_porteur_de_ma_structure(self.request, serializer.instance.utilisateur)
        if "utilisateur" in serializer.validated_data:
            exiger_porteur_de_ma_structure(self.request, serializer.validated_data["utilisateur"])
        noeud = serializer.save()
        audit_log(request=self.request, action_code="MODIFICATION", objet_type="NoeudUtilisateurMeshtastic",
                  objet_id=noeud.id, commentaire="Nœud personnel Meshtastic modifié")

    def perform_destroy(self, instance):
        exiger_porteur_de_ma_structure(self.request, instance.utilisateur)   # 23/12/2026
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type="NoeudUtilisateurMeshtastic",
                  objet_id=instance.id, commentaire="Nœud personnel Meshtastic retiré")
        instance.delete()

    @action(detail=False, methods=['get'], url_path='mes-noeuds')
    def mes_noeuds(self, request):
        """Auto-service (page Paramètres du compte) : mes propres nœuds Meshtastic réclamés."""
        noeuds = self.get_queryset().filter(utilisateur=request.user)
        return Response(NoeudUtilisateurMeshtasticSerializer(noeuds, many=True, context={'request': request}).data)

    @action(detail=False, methods=['get'], url_path='candidats',
            permission_classes=[permissions.IsAuthenticated])
    def candidats(self, request):
        """Nœuds Meshtastic entendus, pour que l'utilisateur reconnaisse le sien.

        Miroir exact de `NoeudMeshUtilisateurViewSet.candidats` — même raisonnement, et il est
        écrit là-bas : la liste est ouverte à tout compte connecté parce que rattacher son nœud
        est ce qui OUVRE le droit radio, et la charge est réduite à de quoi reconnaître son
        appareil (ni position, ni télémétrie).

        Une différence avec MeshCore : le companion qui a entendu le nœud est nommé, parce que
        `reclamer` a besoin de savoir par quel broker passer quand plusieurs l'ont entendu (voir
        sa docstring) ; l'interface peut ainsi proposer le bon d'emblée au lieu de renvoyer
        l'utilisateur à un second choix."""
        pris = dict(NoeudUtilisateurMeshtastic.objects.values_list('node_num', 'utilisateur_id'))
        contacts = ContactMeshtastic.objects.select_related('compagnon').order_by('-dernier_advert')
        vus = {}
        for contact in contacts:
            # Une ligne par node_num, la plus récemment entendue : le même appareil deux fois
            # dans une liste de choix est une invitation à se tromper.
            if contact.node_num in vus:
                continue
            vus[contact.node_num] = {
                "node_num": contact.node_num,
                # Le node_num en hexadécimal : c'est sous cette forme que l'appareil l'affiche,
                # et un entier décimal n'est reconnaissable par personne.
                "node_id": f"!{contact.node_num:08x}",
                "long_name": contact.long_name or "",
                "short_name": contact.short_name or "",
                "hardware_model": contact.hardware_model or "",
                "compagnon_id": str(contact.compagnon_id),
                "compagnon_nom": contact.compagnon.nom,
                "dernier_advert": contact.dernier_advert,
                "deja_associe": contact.node_num in pris,
                "a_moi": pris.get(contact.node_num) == request.user.id,
            }
        return Response(list(vus.values()))

    @action(detail=False, methods=['post'], url_path='reclamer')
    def reclamer(self, request):
        """Auto-service : réclame SON PROPRE nœud Meshtastic par node_num. Contrairement à
        MeshCore (un seul companion par relais physique), plusieurs brokers MQTT peuvent être
        actifs en même temps (voir CompagnonMeshtasticViewSet.actifs_avec_identifiants) : un
        même node_num peut avoir été vu sur plusieurs d'entre eux. On déduit le broker tout
        seul via ContactMeshtastic quand c'est possible (un seul détecté), sinon on force le
        choix (`compagnon` requis dans le payload) — jamais deviné au hasard."""
        if get_active_environment(request) == Environment.DEMO:
            return Response({'detail': "Indisponible depuis la zone de démonstration."}, status=status.HTTP_403_FORBIDDEN)
        try:
            node_num = int(request.data.get('node_num'))
        except (TypeError, ValueError):
            return Response({'detail': "node_num requis (entier)."}, status=status.HTTP_400_BAD_REQUEST)

        existant = NoeudUtilisateurMeshtastic.objects.filter(node_num=node_num).first()
        if existant is not None and existant.utilisateur_id != request.user.id:
            return Response({'detail': "Ce nœud est déjà réclamé par un autre compte."}, status=status.HTTP_409_CONFLICT)
        if existant is None:
            from .acces_radio import refus_de_reclamer
            refus = refus_de_reclamer(request.user, node_num=node_num)
            if refus:
                return Response({'detail': refus}, status=status.HTTP_403_FORBIDDEN)

        compagnon_id = request.data.get('compagnon')
        if compagnon_id:
            compagnon = CompagnonMeshtastic.objects.filter(id=compagnon_id, actif=True).first()
            if compagnon is None:
                return Response({'detail': "Broker MQTT introuvable ou inactif."}, status=status.HTTP_400_BAD_REQUEST)
        else:
            candidats_ids = list(
                ContactMeshtastic.objects.filter(node_num=node_num).values_list('compagnon_id', flat=True).distinct()
            )
            if len(candidats_ids) == 1:
                compagnon = CompagnonMeshtastic.objects.get(id=candidats_ids[0])
            elif len(candidats_ids) == 0:
                return Response({
                    'detail': "Ce nœud n'a encore été détecté sur aucun broker : précisez lequel.",
                    'compagnon_requis': True, 'compagnons_candidats': None,
                }, status=status.HTTP_400_BAD_REQUEST)
            else:
                candidats = CompagnonMeshtastic.objects.filter(id__in=candidats_ids)
                return Response({
                    'detail': "Ce nœud a été détecté sur plusieurs brokers : précisez lequel.",
                    'compagnon_requis': True,
                    'compagnons_candidats': [{'id': str(c.id), 'nom': c.nom} for c in candidats],
                }, status=status.HTTP_400_BAD_REQUEST)

        cree = existant is None
        if cree:
            noeud = NoeudUtilisateurMeshtastic.objects.create(
                utilisateur=request.user, node_num=node_num,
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
            objet_type="NoeudUtilisateurMeshtastic", objet_id=noeud.id,
            commentaire=f"{'Réclamation' if cree else 'Ré-activation'} auto-service du nœud Meshtastic {node_num:08x} par {request.user.email} (broker {compagnon.nom}).",
        )
        from django.core.cache import cache
        if cree and cache.add(f"radio:bienvenue:{node_num}", 1, 86400):
            MessageMeshtasticLog.objects.create(
                compagnon=compagnon, canal=None, direction=DirectionMessageMesh.SORTANT,
                contact_node_num=node_num, expediteur=request.user,
                contenu="Bienvenue dans assista-crise !",
                statut=StatutMessageMesh.EN_ATTENTE,
                environment=get_active_environment(request),
            )
        return Response(
            NoeudUtilisateurMeshtasticSerializer(noeud, context={'request': request}).data,
            status=status.HTTP_201_CREATED if cree else status.HTTP_200_OK,
        )

    @action(detail=False, methods=['post'], url_path='liberer')
    def liberer(self, request):
        """Auto-service : ne peut libérer que SON PROPRE nœud."""
        if get_active_environment(request) == Environment.DEMO:
            return Response({'detail': "Indisponible depuis la zone de démonstration."}, status=status.HTTP_403_FORBIDDEN)
        try:
            node_num = int(request.data.get('node_num'))
        except (TypeError, ValueError):
            return Response({'detail': "node_num requis (entier)."}, status=status.HTTP_400_BAD_REQUEST)
        noeud = NoeudUtilisateurMeshtastic.objects.filter(node_num=node_num, utilisateur=request.user).first()
        if noeud is None:
            return Response({'detail': "Nœud introuvable parmi les vôtres."}, status=status.HTTP_404_NOT_FOUND)
        audit_log(
            request=request, action_code="SUPPRESSION",
            objet_type="NoeudUtilisateurMeshtastic", objet_id=noeud.id,
            commentaire=f"Libération auto-service du nœud Meshtastic {node_num:08x} par {request.user.email}",
        )
        noeud.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=['get'], url_path='positions-en-mission')
    def positions_en_mission(self, request):
        """Même règle produit que NoeudMeshUtilisateurViewSet.positions_en_mission : la
        position d'un nœud personnel n'est affichée sur la carte que pendant une mission EN_COURS
        de l'équipe de son porteur — même si Meshtastic diffuse nativement sa position en
        continu sur le mesh (propriété du protocole qu'on ne peut pas changer), on ne la SURFACE
        jamais sur la carte assista-crise en dehors de ce cadre, par cohérence avec MeshCore."""
        noeuds = (
            NoeudUtilisateurMeshtastic.objects.filter(
                actif=True,
                utilisateur__teams__mission_active__statut=Mission.Statut.EN_COURS,
            )
            .select_related('utilisateur')
            .distinct()
        )

        resultats = []
        memo = {}
        for noeud in noeuds:
            equipe = _equipe_en_mission_visible(request, noeud.utilisateur, memo)   # 23/12/2026
            if equipe is None:
                continue
            contact = (
                ContactMeshtastic.objects.filter(node_num=noeud.node_num, location__isnull=False)
                .order_by('-dernier_advert')
                .first()
            )
            if not contact:
                continue
            resultats.append({
                'noeud_id': str(noeud.id),
                'utilisateur_id': str(noeud.utilisateur_id),
                'utilisateur_nom': (
                    nom_affichable(noeud.utilisateur, request)
                    or noeud.utilisateur.email
                ),
                'nom_noeud': noeud.nom_noeud,
                'node_num': noeud.node_num,
                'latitude': contact.location.y,
                'longitude': contact.location.x,
                'dernier_advert': contact.dernier_advert,
                'equipe_id': str(equipe.id) if equipe else None,
                'equipe_nom': equipe.name if equipe else None,
                'mission_id': str(equipe.mission_active_id) if equipe and equipe.mission_active_id else None,
                'mission_titre': equipe.mission_active.titre if equipe and equipe.mission_active else None,
            })
        return Response(resultats)


class MessageMeshtasticLogViewSet(_RemiseParUnPont, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """DM Meshtastic privés régulateur <-> équipe — même principe de cloisonnement que
    MessageMeshLogViewSet (MeshCore) : administrer un companion n'est pas lire les messages."""

    queryset = MessageMeshtasticLog.objects.select_related('compagnon', 'expediteur', 'equipe', 'canal').all()
    serializer_class = MessageMeshtasticLogSerializer
    actions_tous_environnements = ACTIONS_PONTS_RADIO
    # Lu par PeutAgirPourCompagnon : une session sur une radio de l'autre protocole ne
    # donne pas la main sur cette file.
    protocole_relais = "MESHTASTIC"

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [IsInstitutionalActor()]
        # Durci le 14/11/2026, comme MessageMeshLogViewSet la veille : jusque-là `create`,
        # `partial_update` et `a-envoyer` étaient ouverts à tout compte connecté. N'importe quel
        # inscrit pouvait donc lire la file sortante de TOUTES les radios (a-envoyer sans
        # paramètre) et y déposer un faux message entrant. La création suit la DIRECTION : un
        # sortant est écrit par un humain, un entrant est déposé par qui tient la radio.
        if self.action == 'create':
            return [PeutEcrireMessageMesh()]
        return [PeutAgirPourCompagnon()]

    def get_queryset(self):
        from .acces_radio import borner_au_satellite
        qs = borner_au_satellite(super().get_queryset(), self.request.user, "compagnon__")
        equipe_id = self.request.query_params.get('equipe')
        if equipe_id:
            qs = qs.filter(equipe_id=equipe_id)
        contact_node_num = self.request.query_params.get('contact_node_num')
        if contact_node_num:
            qs = qs.filter(contact_node_num=contact_node_num)
        # Ordre chronologique croissant (plus ancien en premier) -- le chat affiche le plus
        # récent en bas, demande utilisateur du 10/10.
        qs = qs.order_by('date_creation')
        if self.action not in ('list', 'retrieve'):
            return qs
        if admin_sans_filtre(self.request, self):
            return qs
        if _est_administrateur_plateforme(self.request):
            # Administrateur regardant une institution : les messages de ses équipes.
            return qs.filter(equipe__institution_id__in=institutions_visibles(self.request))
        user = self.request.user
        return qs.filter(Q(equipe__leader=user) | Q(equipe__regulateur=user))

    def perform_create(self, serializer):
        contact_node_num = serializer.validated_data.get('contact_node_num')
        direction = serializer.validated_data.get('direction')
        expediteur = None
        if direction == DirectionMessageMesh.ENTRANT and contact_node_num is not None:
            noeud = NoeudUtilisateurMeshtastic.objects.filter(node_num=contact_node_num, actif=True).select_related('utilisateur').first()
            expediteur = noeud.utilisateur if noeud else None
        elif direction == DirectionMessageMesh.SORTANT:
            expediteur = self.request.user if self.request.user.is_authenticated else None
        equipe = expediteur.teams.first() if expediteur is not None else None
        environment = get_active_environment(self.request)
        if direction == DirectionMessageMesh.SORTANT:
            _verifier_debit_mesh_sortant(MessageMeshtasticLog, expediteur, environment, contact_node_num=contact_node_num)
            # Une radio de navigateur sans relais vivant n'émettra rien : le message attendrait
            # qu'on la rebranche, sans que personne ne le voie (14/11/2026). Refus explicite —
            # une page restée ouverte peut encore la proposer.
            from .relais_navigateur import peut_emettre
            choisi = serializer.validated_data.get('compagnon')
            if choisi is not None and not peut_emettre(choisi):
                raise ValidationError(
                    f"La radio « {choisi.nom} » n'est plus relayée par aucun navigateur : "
                    "choisissez une autre radio, ou rebranchez celle-ci.")

        message = serializer.save(environment=environment, expediteur=expediteur, equipe=equipe)
        from .remise_pont import dater
        dater(self.request, message)   # l'heure où la radio l'a entendu (23/12/2026)
        if message.direction == DirectionMessageMesh.ENTRANT and message.statut == StatutMessageMesh.EN_ATTENTE:
            message.statut = StatutMessageMesh.RECU
            message.save(update_fields=['statut'])
        # Message de terrain étiqueté (« ⚑ARR … ») : enregistré une fois (22/11/2026).
        if message.direction == DirectionMessageMesh.ENTRANT:
            from .messages_terrain import depuis_radio
            depuis_radio(message.contenu, "MESHTASTIC")
        # Détection SOS Meshtastic coupée par défaut (settings.DETECTION_SOS_MESHTASTIC).
        if message.direction == DirectionMessageMesh.ENTRANT and settings.DETECTION_SOS_MESHTASTIC:
            mot_cle = _detecter_mot_cle_sos(message.contenu)
            if mot_cle:
                try:
                    _signaler_sos_mesh(
                        self.request, protocole=ProtocoleMesh.MESHTASTIC, contenu=message.contenu,
                        mot_cle_detecte=mot_cle, institution=equipe.institution if equipe else None,
                        canal_nom=None,
                        expediteur_identifiant=str(contact_node_num) if contact_node_num is not None else None,
                        expediteur_nom=str(expediteur) if expediteur else '',
                    )
                except Exception:
                    logger.exception("Échec de signalement SOS pour le message DM Meshtastic %s.", message.id)

    @action(detail=False, methods=['get'], url_path='a-envoyer')
    def a_envoyer(self, request):
        """Même principe que MessageMeshLogViewSet.a_envoyer — augmenté de
        `contact_public_key_hex` (clé publique X25519 du destinataire si on l'a déjà captée,
        voir ContactMeshtastic.public_key_hex) : c'est ce qui permet au pont de choisir un DM
        chiffré par clé publique (PKI) plutôt que par PSK de canal quand c'est possible."""
        compagnon_id = request.query_params.get('compagnon')
        qs = self.get_queryset().filter(direction=DirectionMessageMesh.SORTANT, statut=StatutMessageMesh.EN_ATTENTE)
        if compagnon_id:
            qs = qs.filter(compagnon_id=compagnon_id)
        elif not _tient_toutes_les_radios(request.user):
            # Même garde que MeshCore (23/12/2026) : sans `compagnon`, un relais navigateur
            # recevait la file sortante de toutes les radios.
            return Response(
                {"error": "Précisez la radio : ?compagnon=<identifiant>."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = MessageMeshtasticLogSerializer(qs, many=True, context={'request': request}).data
        for message in data:
            contact = (
                ContactMeshtastic.objects.filter(node_num=message['contact_node_num'])
                .exclude(public_key_hex='')
                .order_by('-date_synchronisation')
                .first()
            )
            message['contact_public_key_hex'] = contact.public_key_hex if contact else None
        return Response(data)


class CanalMeshtasticViewSet(_EcritureRadioParStructure, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Canaux Meshtastic (coordination générale, visibilité large) — voir docstring du modèle."""

    queryset = CanalMeshtastic.objects.select_related('institution', 'crise').all()
    serializer_class = CanalMeshtasticSerializer
    # Clés des canaux des deux zones pour le pont (voir ACTIONS_PONTS_RADIO).
    actions_tous_environnements = ('avec_cle',)

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        # `avec_cle` livre les PSK de canal en clair : réservé aux ponts (voir EstComptePont).
        if self.action == 'avec_cle':
            return [EstComptePont()]
        return [permissions.IsAuthenticated()]

    def perform_create(self, serializer):
        canal = serializer.save(environment=get_active_environment(self.request),
                                **controler_creation_radio(self.request, serializer))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="CanalMeshtastic",
            objet_id=canal.id,
            commentaire=f"Création canal Meshtastic : {canal.nom}",
        )

    def perform_destroy(self, instance):
        exiger_la_main_radio(self.request, instance)   # 23/12/2026
        audit_log(
            request=self.request,
            action_code="SUPPRESSION",
            objet_type="CanalMeshtastic",
            objet_id=instance.id,
            commentaire=f"Suppression canal Meshtastic : {instance.nom}",
        )
        instance.delete()

    @action(detail=False, methods=['get'], url_path='avec-cle')
    def avec_cle(self, request):
        """Canaux actifs avec leur PSK EN CLAIR — le pont en a besoin pour chiffrer/déchiffrer
        (voir meshtastic-bridge/crypto.py), contrairement à la sérialisation normale
        (psk_hex en write_only). Même principe que CanalMeshCoreViewSet.canaux_a_provisionner :
        réservé au compte de service du pont (IsAuthenticated suffit, pas besoin d'être
        institutionnel), jamais exposé par la sérialisation standard.

        Filtré par ?compagnon=<id> : les noms de canal (ex: "Fr_Balise" chez Gaulix, "LongFast"
        ailleurs) sont propres à chaque broker, pas un référentiel global — un canal SANS
        compagnon rattaché reste inclus pour tout le monde (canal "partagé", ex: celui d'une
        équipe créé indépendamment d'un broker précis)."""
        from .acces_radio import borner_canaux_au_satellite
        canaux = borner_canaux_au_satellite(self.get_queryset().filter(actif=True), request.user, meshcore=False)
        compagnon_id = request.query_params.get('compagnon')
        if compagnon_id:
            canaux = canaux.filter(Q(compagnon_id=compagnon_id) | Q(compagnon__isnull=True))
        return Response([
            {"id": str(c.id), "nom": c.nom, "psk_hex": c.psk_hex, "principal": c.principal}
            for c in canaux
        ])


class MessageCanalMeshtasticViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Messages postés sur un canal Meshtastic partagé — même principe que
    MessageCanalMeshCoreViewSet."""

    queryset = MessageCanalMeshtastic.objects.select_related('canal', 'expediteur').all()
    serializer_class = MessageCanalMeshtasticSerializer
    actions_tous_environnements = ACTIONS_PONTS_RADIO
    # Lu par PeutAgirPourCompagnon : une session sur une radio de l'autre protocole ne
    # donne pas la main sur cette file.
    protocole_relais = "MESHTASTIC"

    def perform_update(self, serializer):
        _marquer_envoi(self, serializer)

    def get_queryset(self):
        qs = _messages_de_canal_du_satellite(super().get_queryset(), self.request.user)
        if self.action in ('list', 'retrieve', 'accuser'):
            qs = _messages_de_canal_lisibles(qs, self.request)   # 23/12/2026
        canal_id = self.request.query_params.get('canal')
        if canal_id:
            qs = qs.filter(canal_id=canal_id)
        # Ordre chronologique croissant (plus ancien en premier) -- le chat affiche le plus
        # récent en bas, demande utilisateur du 10/10.
        return qs.order_by('date_creation')

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [IsInstitutionalActor()]
        # Durci le 14/11/2026, comme MessageMeshLogViewSet la veille : jusque-là `create`,
        # `partial_update` et `a-envoyer` étaient ouverts à tout compte connecté. N'importe quel
        # inscrit pouvait donc lire la file sortante de TOUTES les radios (a-envoyer sans
        # paramètre) et y déposer un faux message entrant. La création suit la DIRECTION : un
        # sortant est écrit par un humain, un entrant est déposé par qui tient la radio.
        if self.action == 'create':
            return [PeutEcrireMessageCanal()]
        return [PeutAgirPourCompagnon()]

    def create(self, request, *args, **kwargs):
        """Même dédoublonnage que MeshCore (core/doublons_radio.py) : même canal, même nœud, même
        texte dans les deux minutes — un message relayé par la radio locale ET une passerelle
        MQTT n'apparaît qu'une fois."""
        from .doublons_radio import doublon, verrouiller

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        donnees = serializer.validated_data
        # Chercher puis créer, sous un verrou par canal (23/12/2026) : voir doublons_radio.verrouiller.
        with transaction.atomic():
            if donnees.get('direction') == DirectionMessageMesh.ENTRANT:
                verrouiller("MESHTASTIC", donnees.get('canal'))
            if donnees.get('direction') == DirectionMessageMesh.ENTRANT:
                connu = doublon(MessageCanalMeshtastic, donnees.get('canal'), donnees.get('contenu'),
                                contact_node_num=donnees.get('contact_node_num'))
                if connu is not None:
                    try:
                        from .routage_canaux import ranger_message_canal
                        with transaction.atomic():   # point de reprise : la transaction du verrou survit
                            ranger_message_canal(connu, "MESHTASTIC", recu_par=[getattr(request.user, "username", "") or "passerelle"])
                    except Exception:
                        logger.exception("Doublon radio Meshtastic : « reçu par » non complété (message %s).", connu.id)
                    return Response(self.get_serializer(connu).data, status=status.HTTP_200_OK)
            self.perform_create(serializer)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=self.get_success_headers(serializer.data))

    def perform_create(self, serializer):
        direction = serializer.validated_data.get('direction')
        contact_node_num = serializer.validated_data.get('contact_node_num')
        expediteur = None
        if direction == DirectionMessageMesh.ENTRANT and contact_node_num is not None:
            # Résout le compte utilisateur si ce nœud est affecté (voir
            # NoeudUtilisateurMeshtasticViewSet) -- jusqu'ici jamais fait pour un message de
            # CANAL (seulement pour les DM), donc expediteur_nom restait toujours vide et le
            # chat de canal n'affichait que "Mesh" générique, demande utilisateur du 10/10.
            noeud = NoeudUtilisateurMeshtastic.objects.filter(node_num=contact_node_num, actif=True).select_related('utilisateur').first()
            expediteur = noeud.utilisateur if noeud else None
        elif direction == DirectionMessageMesh.SORTANT:
            expediteur = self.request.user if self.request.user.is_authenticated else None
        canal = serializer.validated_data.get('canal')
        environment = _environnement_message_canal(self.request, direction, canal)
        if direction == DirectionMessageMesh.SORTANT:
            _controler_sortant_humain(self.request, serializer, MessageCanalMeshtastic)
            _verifier_debit_mesh_sortant(MessageCanalMeshtastic, expediteur, environment, canal=canal)

        message = serializer.save(environment=environment, expediteur=expediteur)
        from .remise_pont import dater
        dater(self.request, message)   # l'heure où la radio l'a entendu (23/12/2026)
        # Message de terrain étiqueté (« ⚑ARR … ») : enregistré une fois (22/11/2026).
        if message.direction == DirectionMessageMesh.ENTRANT:
            from .messages_terrain import depuis_radio
            from .routage_canaux import ranger_message_canal
            # Crise déclarée par radio sur Fr_EMCOM (04/12/2026, ex-« accrises ») : comme sur MeshCore.
            from .crises_radio import declaration_entendue
            declaration_entendue(message, institution_passerelle=getattr(self.request.user, "institution", None))
            terrain = depuis_radio(message.contenu, "MESHTASTIC")
            # Accusé du serveur « ✓ A-ident » sur le même canal (12/12/2026) : l'envoyeur sait
            # que c'est arrivé, sinon il renverra par les données (dédoublonné par ce code).
            from .messages_terrain import accuser_par_radio
            accuser_par_radio(message, terrain, MessageCanalMeshtastic)
            # Rangé dans la messagerie interne (23/11/2026) : équipe, cellule ou pot commun.
            ranger_message_canal(message, "MESHTASTIC", terrain=terrain,
                                 recu_par=[getattr(self.request.user, "username", "") or "passerelle"])
        # Détection SOS Meshtastic coupée par défaut (settings.DETECTION_SOS_MESHTASTIC).
        if (
            message.direction == DirectionMessageMesh.ENTRANT and settings.DETECTION_SOS_MESHTASTIC
            and not _echo_de_nos_messages(MessageCanalMeshtastic, message.contenu, canal=message.canal)
        ):
            mot_cle = _detecter_mot_cle_sos(message.contenu)
            # Convention "Fr_EMCOM" (Meshtastic/Gaulix, signalée par l'utilisateur le 10/10) :
            # c'est précisément ICI qu'elle s'applique, un canal de ce type arrivant toujours
            # par ce viewset (voir CanalMeshtasticViewSet.avec_cle, canaux routés par Gaulix).
            canal_urgence = canal is not None and _canal_est_dedie_urgence(canal.nom)
            if mot_cle or canal_urgence:
                try:
                    _signaler_sos_mesh(
                        self.request, protocole=ProtocoleMesh.MESHTASTIC, contenu=message.contenu,
                        mot_cle_detecte=mot_cle or "[canal dédié urgence]",
                        institution=canal.institution if canal else None,
                        canal_nom=canal.nom if canal else None,
                        expediteur_identifiant=str(message.contact_node_num) if message.contact_node_num is not None else None,
                        expediteur_nom='',
                    )
                except Exception:
                    logger.exception("Échec de signalement SOS pour le message de canal Meshtastic %s.", message.id)

    @action(detail=False, methods=['get'], url_path='a-envoyer')
    def a_envoyer(self, request):
        """Même principe que MessageCanalMeshCoreViewSet.a_envoyer, avec en plus (demande
        utilisateur du 10/10) : préfixe du nom de l'expéditeur -- ou de l'institution si le
        message est émis par la plateforme pour son compte -- dans le texte transmis sur le
        réseau mesh lui-même (voir _prefixe_expediteur_mesh_sortant), et découpe sous la limite
        de charge utile du firmware si besoin (voir _decouper_message_mesh/
        MESHTASTIC_MAX_OCTETS), le pont (bridge.py) n'envoyant `contenu` tel quel sans aucune
        troncature de son côté.

        Le préfixe/la découpe ne touchent QUE ce qui part sur le mesh : `contenu` tel que
        stocké en base (et donc l'affichage web, qui montre déjà l'expéditeur séparément via
        `expediteur_nom`, voir TeamViewSet.messagerie_unifiee) reste le texte brut tapé par
        l'utilisateur -- sans quoi le nom y apparaîtrait en double.

        Un message découpé en plusieurs morceaux produit plusieurs entrées JSON partageant le
        même `id` : le pont appelle marquer_message_canal(id, "ENVOYE") après CHAQUE paquet
        envoyé, un appel répété sur le même id est sans effet (idempotent), donc aucun
        changement requis côté pont.

        `?compagnon=<id>` (demande utilisateur du 10/10) : un message CIBLÉ (voir
        MessageCanalMeshtastic.compagnon) n'est renvoyé qu'au companion visé -- indispensable
        quand plusieurs companions actifs servent le même canal "partagé" en parallèle (ex: un
        companion TCP local ET le pont MQTT Gaulix, voir docstring du champ) : sans ce filtre,
        les deux se disputeraient les mêmes lignes EN_ATTENTE. Un message NON ciblé
        (compagnon=None, le cas normal) reste visible de tous, comportement historique
        inchangé."""
        canal_id = request.query_params.get('canal')
        compagnon_id = request.query_params.get('compagnon')
        from .acces_radio import borner_au_satellite
        if compagnon_id and not borner_au_satellite(
                CompagnonMeshtastic.objects.filter(pk=compagnon_id), request.user).exists():
            return Response([])   # un satellite n'émet que par ses radios
        # `?canaux=<id>,<id>` (19/11/2026) : tous les canaux d'une passerelle en UN appel. Le pont
        # posait la question canal par canal toutes les 15 s, soit 110 requêtes par minute pour
        # deux passerelles. Chaque entrée porte alors son `canal`. `?canal=` reste accepté (pont
        # pas encore mis à jour, satellite).
        canaux = None
        if request.query_params.get('canaux') is not None:
            canaux = set()
            for brut in request.query_params.get('canaux', '').split(','):
                try:
                    canaux.add(uuid.UUID(brut.strip()))
                except ValueError:
                    continue
            if not canaux:
                return Response([])
        # Passerelle locale isolée (règle du 14/11/2026, core/canaux_locaux.py) : elle ne reçoit
        # que sa crise et sa commune, et suit SA propre diffusion au lieu du statut global — sans
        # quoi la première passerelle d'un canal de crise partagé privait les autres de l'émettre.
        from .canaux_locaux import est_isolee, messages_a_diffuser, noter_diffusion
        compagnon_local = None
        if compagnon_id:
            try:
                compagnon_local = CompagnonMeshtastic.objects.filter(pk=compagnon_id).first()
            except (ValueError, DjangoValidationError):
                compagnon_local = None
        if compagnon_local is not None and est_isolee(compagnon_local):
            qs = [m for m in messages_a_diffuser(compagnon_local, canal_id)
                  if canaux is None or m.canal_id in canaux]
            # Notée à la prise, pas à la confirmation : voir DiffusionCanalMeshtastic.
            for m in qs:
                noter_diffusion(m, compagnon_local, get_active_environment(request))
        else:
            qs = self.get_queryset().filter(
                direction=DirectionMessageMesh.SORTANT, statut=StatutMessageMesh.EN_ATTENTE,
            ).select_related('canal__institution')
            if canal_id:
                qs = qs.filter(canal_id=canal_id)
            if canaux is not None:
                qs = qs.filter(canal_id__in=canaux)
            if compagnon_id:
                qs = qs.filter(Q(compagnon__isnull=True) | Q(compagnon_id=compagnon_id))

        resultat = []
        for m in qs:
            institution = m.canal.institution if m.canal_id else None
            prefixe = _prefixe_expediteur_mesh_sortant(m.expediteur, institution)
            for morceau in _decouper_message_mesh(f"{prefixe} : {m.contenu}", MESHTASTIC_MAX_OCTETS):
                resultat.append({"id": str(m.id), "contenu": morceau,
                                 "canal": str(m.canal_id) if m.canal_id else None})
        return Response(resultat)


class ContactMeshtasticViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Répertoire de nœuds Meshtastic découverts passivement sur MQTT — lecture seule, voir
    CompagnonMeshtasticViewSet.synchroniser_contacts."""

    queryset = ContactMeshtastic.objects.select_related('compagnon').all()
    serializer_class = ContactMeshtasticSerializer
    permission_classes = [PeutAccederRadio]

    def get_queryset(self):
        qs = super().get_queryset()
        compagnon_id = self.request.query_params.get('compagnon')
        if compagnon_id:
            qs = qs.filter(compagnon_id=compagnon_id)
        return qs

    @action(detail=False, methods=['get'], url_path='analyse-liaisons')
    def analyse_liaisons(self, request):
        """Liaisons à sens unique, déséquilibrées, nœuds inaudibles et relais sourds — voir
        core/analyse_liaisons.py, porté de carte-live-meshtastic.

        Diagnostic lourd (il relit une semaine de liaisons) mais sans effet de bord : appelé à la
        demande depuis l'interface, jamais en boucle."""
        from .analyse_liaisons import analyser
        return Response(analyser(get_active_environment(request)))

    @action(detail=False, methods=['get'], url_path='routage')
    def routage(self, request):
        """« Quelle passerelle a entendu ce nœud, et par où passer pour le joindre ? » — voir
        core/routage_meshtastic.py, qui explique pourquoi ce sont deux questions distinctes.

        Action de liste et non de détail : la question se pose pour toutes les lignes du tableau
        à la fois, et le graphe des liaisons se construit en une passe. `?node_num=` restreint la
        réponse à un nœud sans changer ce coût."""
        from .routage_meshtastic import router
        node_num = request.query_params.get('node_num')
        if node_num is not None:
            try:
                node_num = int(node_num)
            except ValueError:
                return Response({'detail': "node_num doit être un entier."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(router(get_active_environment(request), node_num=node_num))


class LiaisonMeshtasticViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Liaisons radio mesurées, alimentées par le pont Meshtastic (rapporter_liaisons).

    Lecture seule par l'API publique : ces lignes sont des OBSERVATIONS, pas de la configuration.
    Les modifier à la main n'aurait aucun sens."""

    queryset = LiaisonMeshtastic.objects.all()
    serializer_class = LiaisonMeshtasticSerializer
    permission_classes = [PeutAccederRadio]

    def get_queryset(self):
        qs = super().get_queryset()
        recepteur = self.request.query_params.get('recepteur')
        if recepteur:
            qs = qs.filter(recepteur=recepteur)
        depuis_heures = self.request.query_params.get('depuis_heures')
        if depuis_heures:
            try:
                qs = qs.filter(dernier_vu__gte=timezone.now() - datetime.timedelta(
                    hours=min(int(depuis_heures), 24 * 30)))
            except (TypeError, ValueError):
                pass
        return qs

    @action(detail=False, methods=['get'], url_path='geojson')
    def geojson(self, request):
        """Liaisons en LineString, pour la couche de carte. Seules celles dont les DEUX extrémités
        ont une position connue : une liaison sans géométrie n'a rien à faire sur une carte.

        Fenêtre par défaut de 24 h, bornée à 30 jours : sans borne, un réseau départemental
        rapatrierait des dizaines de milliers de segments."""
        from .analyse_liaisons import DISTANCE_MAX_KM, _distance_km

        heures = request.query_params.get('depuis_heures', '24')
        try:
            heures = min(max(int(heures), 1), 24 * 30)
        except (TypeError, ValueError):
            heures = 24
        environment = get_active_environment(request)

        positions = {}
        for contact in ContactMeshtastic.objects.filter(
            environment=environment, location__isnull=False,
        ).only('node_num', 'location'):
            positions.setdefault(contact.node_num, (contact.location.y, contact.location.x))

        traits = []
        for liaison in LiaisonMeshtastic.objects.filter(
            environment=environment,
            dernier_vu__gte=timezone.now() - datetime.timedelta(hours=heures),
        ):
            a, b = positions.get(liaison.emetteur), positions.get(liaison.recepteur)
            if not a or not b:
                continue
            distance = _distance_km(a, b)
            # Même garde que l'analyse : au-delà, c'est une erreur de position, pas une liaison.
            if distance is not None and distance > DISTANCE_MAX_KM:
                continue
            traits.append({
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [[a[1], a[0]], [b[1], b[0]]]},
                "properties": {
                    "emetteur": liaison.emetteur, "recepteur": liaison.recepteur,
                    "snr": liaison.snr, "source": liaison.source, "nombre": liaison.nombre,
                    "distance_km": round(distance, 1) if distance is not None else None,
                },
            })
        return Response({"type": "FeatureCollection", "features": traits})


    @action(detail=False, methods=['get'], url_path='geojson-meshcore')
    def geojson_meshcore(self, request):
        """Liaisons MeshCore (19/11/2026), même forme que `geojson` pour partager le calque de la
        carte radio : `reseau: "MESHCORE"` en plus.

        L'émetteur n'est souvent qu'un préfixe : il n'est placé que s'il fait au moins deux
        octets ET ne désigne qu'un seul nœud positionné. Les autres liaisons existent en base
        mais ne sont pas dessinées — une ligne vers le mauvais relais serait pire que rien."""
        from .analyse_liaisons import DISTANCE_MAX_KM, _distance_km
        from .models import CompagnonMeshCore, ContactMeshCore, LiaisonMeshCore, NoeudPublicMeshCore

        heures = request.query_params.get('depuis_heures', '24')
        try:
            heures = min(max(int(heures), 1), 24 * 30)
        except (TypeError, ValueError):
            heures = 24
        environment = get_active_environment(request)

        positions, noms = {}, {}
        for modele, filtre in ((ContactMeshCore, {'environment': environment}), (NoeudPublicMeshCore, {}),
                               (CompagnonMeshCore, {})):
            for objet in modele.objects.filter(location__isnull=False, **filtre):
                cle = (objet.pubkey_hex or '').lower()
                if len(cle) == 64:
                    positions.setdefault(cle, (objet.location.y, objet.location.x))
                    noms.setdefault(cle, getattr(objet, 'nom', '') or cle[:8])
        par_prefixe = {}
        for cle in positions:
            for n in (4, 6, 8):
                par_prefixe.setdefault(cle[:n], []).append(cle)

        def placer(prefixe):
            prefixe = prefixe.lower()
            if len(prefixe) == 64:
                return prefixe if prefixe in positions else None
            if len(prefixe) < 4:
                return None
            candidats = par_prefixe.get(prefixe[:8]) if len(prefixe) >= 8 else par_prefixe.get(prefixe)
            candidats = [c for c in (candidats or []) if c.startswith(prefixe)]
            return candidats[0] if len(candidats) == 1 else None

        traits = []
        for liaison in LiaisonMeshCore.objects.filter(
                environment=environment, dernier_vu__gte=timezone.now() - datetime.timedelta(hours=heures)):
            emetteur, recepteur = placer(liaison.emetteur_prefixe_hex), placer(liaison.recepteur_pubkey_hex)
            if not emetteur or not recepteur or emetteur == recepteur:
                continue
            a, b = positions[emetteur], positions[recepteur]
            distance = _distance_km(a, b)
            if distance is not None and distance > DISTANCE_MAX_KM:
                continue
            traits.append({
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [[a[1], a[0]], [b[1], b[0]]]},
                "properties": {
                    "reseau": "MESHCORE", "emetteur": emetteur, "recepteur": recepteur,
                    "emetteur_nom": noms.get(emetteur), "recepteur_nom": noms.get(recepteur),
                    "snr": liaison.snr, "source": liaison.source, "nombre": liaison.nombre,
                    "distance_km": round(distance, 1) if distance is not None else None,
                },
            })
        return Response({"type": "FeatureCollection", "features": traits})

# Champs que le pont est autorisé à écrire dans ConfigurationNoeudMeshtastic. Liste blanche
# explicite : le rapport d'une tâche ne doit pas pouvoir toucher node_num ou environment.
CHAMPS_CONFIGURATION_NOEUD = (
    'puissance_emission_dbm', 'region', 'modem_preset', 'hop_limit', 'role',
    'firmware_version', 'hardware_model',
)


def enregistrer_telemetrie_meshtastic(compagnon, donnees):
    """Mesures de télémétrie et compteurs de paquets d'une passerelle Meshtastic (19/11/2026) :
    rapportés par le pont, ou par le relais navigateur. Jamais de tout-ou-rien : une entrée
    invalide est ignorée."""
    from datetime import datetime, timezone as dt_timezone
    from .models import CompteurPaquetsMeshtastic, MesureTelemetrieMeshtastic

    environment = compagnon.environment
    champs = ('batterie', 'tension', 'occupation_canal', 'temps_antenne_tx', 'uptime_s',
              'paquets_tx', 'paquets_rx', 'noeuds_en_ligne', 'bruit_dbm')

    def nombre_valide(champ, valeur):
        if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
            return False
        return valeur >= (-200 if champ == 'bruit_dbm' else 0)

    mesures = []
    for brute in (donnees.get('mesures') or [])[:5000]:
        try:
            node_num = int(brute['node_num'])
            instant = datetime.fromtimestamp(int(brute['horodatage']), tz=dt_timezone.utc)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        valeurs = {c: brute[c] for c in champs if nombre_valide(c, brute.get(c))}
        mesures.append(MesureTelemetrieMeshtastic(
            compagnon=compagnon, node_num=node_num, horodatage=instant, environment=environment, **valeurs))
    MesureTelemetrieMeshtastic.objects.bulk_create(mesures)
    comptes = 0
    for brute in (donnees.get('compteurs') or [])[:2000]:
        try:
            heure = datetime.fromtimestamp(int(brute['heure']), tz=dt_timezone.utc)
            type_paquet = str(brute['type'])[:40]
            nombre = int(brute['nombre'])
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        if nombre <= 0:
            continue
        objet, cree = CompteurPaquetsMeshtastic.objects.get_or_create(
            compagnon=compagnon, heure=heure, type_paquet=type_paquet,
            defaults={'nombre': nombre, 'environment': environment})
        if not cree:
            CompteurPaquetsMeshtastic.objects.filter(pk=objet.pk).update(nombre=F('nombre') + nombre)
        comptes += 1
    # Trente jours d'historique : au-delà, la purge se fait au fil des rapports.
    from datetime import timedelta
    limite = timezone.now() - timedelta(days=30)
    MesureTelemetrieMeshtastic.objects.filter(compagnon=compagnon, horodatage__lt=limite).delete()
    CompteurPaquetsMeshtastic.objects.filter(compagnon=compagnon, heure__lt=limite).delete()
    return {'mesures': len(mesures), 'compteurs': comptes}


def enregistrer_liaison_meshtastic(emetteur, recepteur, source, snr, rssi, environment, maintenant):
    """Agrège une observation de liaison : compteur incrémenté, MEILLEUR SNR conservé (c'est lui
    qui dit de quoi la liaison est capable ; une moyenne serait tirée vers le bas par les paquets
    en limite de portée). Commune aux rapports du pont et aux traceroutes (19/11/2026)."""
    objet, cree = LiaisonMeshtastic.objects.get_or_create(
        emetteur=emetteur, recepteur=recepteur, source=source, environment=environment,
        defaults={'snr': snr, 'rssi': rssi, 'dernier_vu': maintenant},
    )
    if not cree:
        champs = ['nombre', 'dernier_vu']
        objet.nombre = F('nombre') + 1
        objet.dernier_vu = maintenant
        if snr is not None and (objet.snr is None or snr > objet.snr):
            objet.snr, objet.rssi = snr, rssi
            champs += ['snr', 'rssi']
        objet.save(update_fields=champs)


def liaisons_du_traceroute(reponse):
    """[(émetteur, récepteur, snr)] d'une réponse de traceroute : `snr_aller[i]` est le SNR auquel
    `aller[i + 1]` a reçu `aller[i]` (même chose au retour). Les nœuds inconnus (None) sont
    sautés."""
    sauts = []
    for chemin, snrs in ((reponse.get('aller') or [], reponse.get('snr_aller') or []),
                         (reponse.get('retour') or [], reponse.get('snr_retour') or [])):
        for i in range(len(chemin) - 1):
            a, b = chemin[i], chemin[i + 1]
            if a is None or b is None or a == b:
                continue
            sauts.append((int(a), int(b), snrs[i] if i < len(snrs) else None))
    return sauts


class TacheAdminMeshtasticViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """File des opérations d'administration à distance sur les nœuds Meshtastic.

    Posée ici, exécutée par le pont de la passerelle choisie (meshtastic-bridge/
    admin_meshtastic.py), rapportée par `rapporter`. Trois choses à savoir :

    - **Une écriture exige l'environnement PROD et le droit sur le matériel visé.**
      Reconfigurer ou redémarrer un relais est un acte matériel : une tâche créée en zone DEMO
      n'aurait aucun exécutant, et un `demo_role` prêté le temps d'une démonstration ne donne
      pas la main sur du matériel qui émet. Le droit suit la propriété depuis le 10/11/2026 :
      ses propres nœuds, ceux de son institution, et la passerelle déployée par son institution
      (voir core/acces_radio.py, peut_administrer_noeud).
    - **Pas de PATCH ni de DELETE.** Le pont rapporte par une action dédiée, qui décide seule du
      nouveau statut et du réessai ; laisser modifier `statut`/`reponse` librement permettrait
      de maquiller une opération.
    - **Le réessai est compté à la PRISE, pas au rapport** : un pont qui meurt en pleine
      opération ne doit pas pouvoir la reprendre indéfiniment."""

    queryset = TacheAdminMeshtastic.objects.select_related('compagnon', 'demande_par').all()
    serializer_class = TacheAdminMeshtasticSerializer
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
        statut = self.request.query_params.get('statut')
        if statut:
            qs = qs.filter(statut=statut)
        return qs.order_by('-date_creation')

    def perform_create(self, serializer):
        # Écrire un canal (25/11/2026) : réservé aux nœuds dédiés d'équipe, où le serveur choisit
        # lui-même le canal (TeamViewSet.configurer_noeud_a_distance) ; jamais par cette API.
        if serializer.validated_data.get('type_tache') == TypeTacheAdminMeshtastic.DEFINIR_CANAL:
            raise ValidationError({"type_tache": "Écriture de canal : passez par les nœuds dédiés de l'équipe."})
        type_tache = serializer.validated_data['type_tache']
        if type_tache in TACHES_ADMIN_ECRITURE:
            # Depuis le 10/11/2026, l'écriture n'est plus réservée aux administrateurs : elle
            # suit la PROPRIÉTÉ du matériel (core/acces_radio.py, peut_administrer_noeud). Ses
            # propres nœuds, les nœuds de son institution, et la passerelle que son institution
            # a déployée -- c'est elle qui est allée la poser et qui ira la rechercher si un
            # réglage la rend muette.
            #
            # Le rôle administrateur est pris au sens RÉEL, comme avant : un `demo_role` prêté
            # le temps d'une démonstration ne donne pas la main sur du matériel qui émet.
            from .acces_radio import peut_administrer_noeud

            node_num_cible = serializer.validated_data.get('node_num_cible')
            compagnon = serializer.validated_data.get('compagnon')
            if not peut_administrer_noeud(self.request.user, node_num_cible, compagnon):
                raise PermissionDenied(
                    "Cette passerelle n'est pas rattachée à votre institution : son réglage "
                    "relève de l'institution qui l'a déployée, ou d'un administrateur de la "
                    "plateforme."
                    if node_num_cible is None else
                    "Ce nœud n'est ni l'un des vôtres ni l'un de ceux de votre institution. "
                    "Associez-le à un compte de votre institution, ou demandez "
                    "l'administration radio complète (/admin/radio)."
                )
            from .acces_radio import passerelle_executante_permise
            if not passerelle_executante_permise(self.request.user, compagnon, node_num_cible):
                raise PermissionDenied(
                    "Cette passerelle n'est pas celle de votre institution : une écriture part "
                    "avec la clé d'administration de la passerelle qui l'exécute. Choisissez la "
                    "vôtre, ou demandez à un administrateur de la plateforme. Pour votre propre "
                    "nœud, la passerelle de votre choix convient.")
            if get_active_environment(self.request) != Environment.PROD:
                raise PermissionDenied(
                    "Une écriture sur un nœud radio ne se fait pas depuis la zone de "
                    "démonstration : aucun pont n'exécuterait la tâche."
                )
        tache = serializer.save(
            environment=get_active_environment(self.request),
            demande_par=self.request.user,
        )
        # La confirmation réglementaire est signalée en clair et en tête du commentaire : c'est
        # ce qu'on cherchera dans le journal si l'ANFR ou l'exploitant pose la question, et
        # l'enfouir dans le dictionnaire de paramètres la rendrait introuvable.
        reglementaire = ""
        if isinstance(tache.parametres, dict) and tache.parametres.get('confirmation_reglementaire'):
            reglementaire = " [CONFIRMATION REGLEMENTAIRE donnee par le demandeur]"
        audit_log(
            request=self.request, action_code="CREATION", objet_type="TacheAdminMeshtastic",
            objet_id=tache.id,
            commentaire=(
                f"Administration Meshtastic : {tache.get_type_tache_display()} sur "
                f"{'la passerelle ' + tache.compagnon.nom if tache.node_num_cible is None else format(tache.node_num_cible, '08x')}"
                + reglementaire
                + (f" (paramètres {tache.parametres})" if tache.parametres else "")
            ),
        )

    @action(detail=False, methods=['get'], url_path='reglages')
    def reglages(self, request):
        """Catalogue des réglages modifiables : sections, champs, types, bornes et aide.

        Servi plutôt que recopié dans le frontend : les bornes sont des contraintes du firmware
        (nombre de sauts 1-7, intervalle de voisinage au moins 4 h), et les dupliquer dans deux
        langages garantit qu'elles divergeront. L'interface construit son formulaire à partir de
        ceci ; le serveur revalide de toute façon à la création."""
        from .mesh_reglages import catalogue

        return Response(catalogue())

    @action(detail=False, methods=['post'], url_path='prendre')
    def prendre(self, request):
        """Le pont réclame les tâches à exécuter pour SA passerelle, et les verrouille.

        Reprend aussi les tâches laissées EN_COURS depuis plus de
        DELAI_RECLAMATION_TACHE_ADMIN_S : sans ça, un pont redémarré en pleine opération
        laisserait la tâche bloquée pour toujours. C'est aussi pour cette raison que le compteur
        de tentatives s'incrémente ici."""
        compagnon_id = request.data.get('compagnon')
        if not compagnon_id:
            return Response({'detail': "'compagnon' est requis."}, status=status.HTTP_400_BAD_REQUEST)

        maintenant = timezone.now()
        perimee = maintenant - datetime.timedelta(seconds=DELAI_RECLAMATION_TACHE_ADMIN_S)

        # Une tâche reprise encore et encore par un pont qui meurt à chaque fois : seul
        # `rapporter` sait conclure à l'échec, et dans ce cas il n'est jamais appelé. Sans cette
        # ligne, la tâche serait reprise indéfiniment, à chaque fois avec une tentative de plus.
        self.get_queryset().filter(
            compagnon_id=compagnon_id, statut=StatutTacheAdminMeshtastic.EN_COURS,
            date_prise__lt=perimee, tentatives__gte=TENTATIVES_MAX_TACHE_ADMIN,
        ).update(
            statut=StatutTacheAdminMeshtastic.ECHEC, date_reponse=maintenant,
            erreur=(
                f"Reprise {TENTATIVES_MAX_TACHE_ADMIN} fois sans qu'aucun résultat soit "
                "rapporté : le pont de cette passerelle ne termine pas l'opération."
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
        TacheAdminMeshtastic.objects.filter(id__in=ids).update(
            statut=StatutTacheAdminMeshtastic.EN_COURS,
            date_prise=maintenant,
            tentatives=F('tentatives') + 1,
        )
        taches = TacheAdminMeshtastic.objects.filter(id__in=ids).select_related('compagnon')
        donnees = TacheAdminMeshtasticSerializer(taches, many=True).data
        # Nœuds dédiés d'équipe (25/11/2026) : la clé du canal n'est jamais rangée dans la tâche ;
        # elle n'est ajoutée qu'ici, dans ce que reçoit le pont (compte de service seulement).
        for tache in donnees:
            if tache.get('type_tache') == TypeTacheAdminMeshtastic.DEFINIR_CANAL:
                parametres = dict(tache.get('parametres') or {})
                canal = CanalMeshtastic.objects.filter(pk=parametres.get('canal')).first()
                if canal is not None:
                    parametres.update(nom=canal.nom, psk_hex=canal.psk_hex or "")
                tache['parametres'] = parametres
        return Response(donnees)

    @action(detail=True, methods=['post'], url_path='rapporter')
    def rapporter(self, request, pk=None):
        """Résultat d'une tâche, rapporté par le pont.

        Un échec ne clôt pas la tâche tant qu'il reste des tentatives : une opération
        d'administration traverse la radio, et un relais qui dormait n'est pas une opération
        invalide. Au-delà de TENTATIVES_MAX_TACHE_ADMIN, elle passe en ECHEC et reste visible
        avec son dernier message -- jamais supprimée silencieusement."""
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
            self._enregistrer_configuration(tache, request.data.get('configuration'), maintenant)
            if tache.type_tache == "TRACEROUTE" and isinstance(reponse, dict):
                # Chaque saut mesuré devient une liaison (source TRACEROUTE) : c'est ce qui la
                # fait apparaître sur la carte radio et dans l'analyse des liaisons.
                for emetteur, recepteur, snr in liaisons_du_traceroute(reponse):
                    enregistrer_liaison_meshtastic(emetteur, recepteur, SourceLiaisonMeshtastic.TRACEROUTE,
                                                   snr, None, tache.environment, maintenant)
        else:
            tache.erreur = str(request.data.get('erreur') or "Échec sans message.")[:2000]
            if tache.tentatives >= TENTATIVES_MAX_TACHE_ADMIN:
                tache.statut = StatutTacheAdminMeshtastic.ECHEC
                tache.date_reponse = maintenant
            else:
                # Rendue à la file : le prochain passage du pont réessaiera.
                tache.statut = StatutTacheAdminMeshtastic.EN_ATTENTE
            tache.save(update_fields=['statut', 'erreur', 'date_reponse'])

        return Response(TacheAdminMeshtasticSerializer(tache).data)

    @staticmethod
    def _enregistrer_configuration(tache, configuration, maintenant):
        """Range la partie normalisée du relevé dans ConfigurationNoeudMeshtastic.

        Mise à jour PARTIELLE, volontairement : une lecture de métadonnées ne connaît pas la
        puissance d'émission, et écraser la puissance relevée la veille par un vide ferait
        régresser l'analyse d'asymétrie sans que personne s'en aperçoive."""
        if not isinstance(configuration, dict):
            return
        valeurs = {}
        for champ in CHAMPS_CONFIGURATION_NOEUD:
            valeur = configuration.get(champ)
            # 0 est conservé : tx_power = 0 est une valeur que le firmware donne vraiment (il
            # applique alors le maximum de la région). C'est l'ANALYSE qui l'écarte, pas le
            # stockage -- sinon on perdrait l'information qu'on a bien interrogé ce nœud.
            if valeur is None or valeur == '':
                continue
            champ_modele = ConfigurationNoeudMeshtastic._meta.get_field(champ)
            if champ_modele.max_length and isinstance(valeur, str):
                # Un firmware annonce ce qu'il veut : on tronque plutôt que de perdre tout le
                # relevé sur une chaîne trop longue.
                valeur = valeur[:champ_modele.max_length]
            valeurs[champ] = valeur
        if not valeurs:
            return

        node_num = tache.node_num_cible or tache.compagnon.node_num
        valeurs['date_releve'] = maintenant
        valeurs['releve_par'] = tache.compagnon
        try:
            ConfigurationNoeudMeshtastic.objects.update_or_create(
                node_num=node_num, environment=tache.environment, defaults=valeurs,
            )
        except (ValueError, TypeError, DjangoValidationError, DatabaseError):
            # La réponse de la tâche est déjà enregistrée : on perd une ligne d'inventaire, pas
            # le résultat de l'opération. Échouer ici ferait réessayer le pont indéfiniment sur
            # une tâche déjà terminée.
            _logger_sync.exception(
                "Relevé de configuration inexploitable pour le nœud %s (tâche %s).",
                node_num, tache.id,
            )


class ConfigurationNoeudMeshtasticViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Dernière configuration relevée par nœud. Lecture seule : elle n'est écrite que par le
    rapport d'une tâche d'administration, jamais à la main -- une valeur saisie serait
    indiscernable d'une valeur mesurée, et l'analyse d'asymétrie s'appuie dessus."""

    queryset = ConfigurationNoeudMeshtastic.objects.select_related('releve_par').all()
    serializer_class = ConfigurationNoeudMeshtasticSerializer
    permission_classes = [PeutAccederRadio]

    def get_queryset(self):
        qs = super().get_queryset()
        node_num = self.request.query_params.get('node_num')
        if node_num:
            qs = qs.filter(node_num=node_num)
        return qs.order_by('node_num')
