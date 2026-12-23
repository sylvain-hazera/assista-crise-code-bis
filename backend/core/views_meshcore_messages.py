# MeshCore : messages, canaux, contacts, alertes SOS.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.decorators import action
from rest_framework import viewsets, status, permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
import datetime
import os
from . import role_crise
from .audit import audit_log
from .perimetre_admin import (
    admin_sans_filtre,
    est_administrateur as _est_administrateur_plateforme,
    institutions_visibles,
)
from .depot_unique import DepotUniqueMixin
from .permissions import (
    est_administrateur_reel,
    PeutAgirPourCompagnon,
    PeutEcrireMessageMesh,
    PeutEcrireMessageCanal,
    PeutAccederRadio,
    IsInstitutionalActor,
    DenyInDemo,
    get_active_environment,
)
from .views_socle import logger, EnvironmentScopedViewSetMixin
from .views_mesh_commun import (
    ACTIONS_PONTS_RADIO,
    _detecter_mot_cle_sos,
    _echo_de_nos_messages,
    _canal_est_dedie_urgence,
    _signaler_sos_mesh,
    MESH_DEBIT_FENETRE_SECONDES,
    _verifier_debit_mesh_sortant,
    _analyser_cle_pubkey,
    _detecter_cles_dupliquees,
    MESHCORE_MAX_OCTETS,
    _prefixe_expediteur_mesh_sortant,
    _decouper_message_mesh,
    FRAICHEUR_EMISSION_BRUTE,
    _environnement_message_canal,
    _contenu_message_mesh_demo,
    _messages_de_canal_du_satellite,
    _marquer_envoi,
    _EstAdministrateur,
)
from .models import (
    Environment,
    UserRole,
    Institution,
    ContactInstitution,
    Crisis,
    CompagnonMeshCore,
    NoeudMeshUtilisateur,
    MessageMeshLog,
    DirectionMessageMesh,
    StatutMessageMesh,
    CanalMeshCore,
    MessageCanalMeshCore,
    ContactMeshCore,
    AlerteMeshSOS,
    ProtocoleMesh,
    MeshCoreConnexionType,
    Team,
)
from .serializers import (
    MessageMeshLogSerializer,
    AlerteMeshSOSSerializer,
    CanalMeshCoreSerializer,
    MessageCanalMeshCoreSerializer,
    ContactMeshCoreSerializer,
)
from .territoires import territoire_instance as _territoire_instance


# Plafond par expéditeur, tous canaux confondus (23/12/2026) : la limite par canal laissait un
# compte arroser cinq messages par minute sur chacun des canaux de la zone.
MESH_DEBIT_MAX_TOUS_CANAUX = 15


def _peut_emettre_sur_canal(request, canal) -> bool:
    """Un humain fait-il émettre sur ce canal ? (23/12/2026) Jusque-là tout compte connecté
    émettait sur tout canal, avec son nom, sur l'air. Il faut un lien avec le canal : son
    institution, son équipe ou sa crise. Un canal général (sans institution, ni équipe, ni crise :
    Fr_EMCOM…) reste ouvert à tout acteur institutionnel. On ne touche pas au CONTENU : le mesh
    est le mode ultra dégradé, ce qui part doit partir entier."""
    if est_administrateur_reel(request) or _tient_toutes_les_radios(request.user):
        return True
    if canal is None:
        return False
    miennes = role_crise.institutions_de(request)
    equipe_id = getattr(canal, "equipe_id", None)
    if equipe_id and (request.user.teams.filter(pk=equipe_id).exists()
                      or Team.objects.filter(pk=equipe_id, institution_id__in=miennes).exists()):
        return True
    if canal.institution_id and canal.institution_id in miennes:
        return True
    if canal.crise_id and role_crise.est_membre(request, canal.crise):
        return True
    if not (canal.institution_id or equipe_id or canal.crise_id):
        return IsInstitutionalActor().has_permission(request, None)
    return False


def _controler_sortant_humain(request, serializer, modele):
    """Message SORTANT de canal composé par un humain : lien avec le canal, plafond global, et
    ni radio, ni région, ni statut choisis par le client (23/12/2026) : ce sont des gestes du
    serveur (alertes) ou de la passerelle (envoi abouti)."""
    if _tient_toutes_les_radios(request.user):
        return
    canal = serializer.validated_data.get("canal")
    if not _peut_emettre_sur_canal(request, canal):
        raise PermissionDenied("Vous n'avez pas de lien avec ce canal (institution, équipe ou crise).")
    for champ in ("compagnon", "region_radio", "statut"):
        serializer.validated_data.pop(champ, None)
    depuis = timezone.now() - datetime.timedelta(seconds=MESH_DEBIT_FENETRE_SECONDES)
    if modele.objects.filter(expediteur=request.user, direction=DirectionMessageMesh.SORTANT,
                             date_creation__gte=depuis).count() >= MESH_DEBIT_MAX_TOUS_CANAUX:
        raise ValidationError("Trop de messages radio envoyés en moins d'une minute : la portée radio "
                              "est partagée, merci de patienter.")


#: Une radio n'est tenue pour vivante que si son pont l'a redite « CONNECTE » récemment
#: (23/12/2026). Le pont le redit toutes les 300 s (battement du 22/12) ; trois battements
#: manqués, et elle passe derrière les radios vues. `dernier_etat` seul restait « CONNECTE »
#: après un arrêt brutal du pont, et l'alerte attendait une passerelle morte.
FRAICHEUR_RADIO_VIVANTE = datetime.timedelta(minutes=15)


def _radio_vivante(compagnon) -> bool:
    """Vue récemment : battement du pont, ou session vivante d'un relais navigateur."""
    if compagnon.dernier_etat != 'CONNECTE':
        return False
    if compagnon.derniere_connexion and timezone.now() - compagnon.derniere_connexion <= FRAICHEUR_RADIO_VIVANTE:
        return True
    if compagnon.connexion_type == MeshCoreConnexionType.NAVIGATEUR:
        from .relais_navigateur import sessions_vivantes
        return sessions_vivantes(compagnon).exists()
    return False


def _provision_designee(canal):
    """La radio qui émettra un message de ce canal, parmi celles où il est installé : une
    radio connectée d'abord, puis celle de l'institution du canal (l'équipe CAI de la Loire
    passe par la radio du satellite de la Loire), puis la radio principale ; l'identifiant
    départage, pour que tous les ponts fassent le même choix et qu'un seul émette."""
    def rang(provision):
        c = provision.compagnon
        # Vivante d'abord, puis « CONNECTE » ancien : rien n'est jamais retiré du choix, un
        # message part toujours par une radio (mode ultra dégradé), au mieux par une vivante.
        return (
            not _radio_vivante(c),
            c.dernier_etat != 'CONNECTE',
            not (canal.institution_id and c.institution_id == canal.institution_id),
            not c.principal,
            str(c.id),
        )
    candidates = [p for p in canal.provisions.all() if p.compagnon.actif]
    return min(candidates, key=rang) if candidates else None
REGION_EMISSION_MESHCORE = (os.environ.get("MESHCORE_REGION_EMISSION") or _territoire_instance().region_meshcore
                            ).strip().lstrip("#").lower()


def _emetteur_brut(canal, compagnons):
    """La radio qui émet en brut un message de ce canal : une radio active qui accepte l'émission
    brute, de l'institution du canal ou sans institution (radio centrale) ; même ordre que
    `_provision_designee`, pour que tous les ponts fassent le même choix et qu'un seul émette."""
    institution_id = canal.institution_id

    def rang(c):
        return (not _radio_vivante(c), c.dernier_etat != 'CONNECTE',
                not (institution_id and c.institution_id == institution_id), not c.principal, str(c.id))
    # Une radio tenue par un relais (navigateur, APK pilotage) n'émet en brut que si ce relais
    # l'a annoncé (SessionRelaisNavigateur.emission_brute) : un ancien relais ne lit pas la file.
    from .relais_navigateur import sessions_vivantes

    def sait_emettre(c):
        if c.connexion_type != MeshCoreConnexionType.NAVIGATEUR:
            return True
        return sessions_vivantes(c).filter(emission_brute=True).exists()

    candidats = [c for c in compagnons if c.actif and not c.brut_refuse
                 and (not c.institution_id or c.institution_id == institution_id) and sait_emettre(c)]
    return min(candidats, key=rang) if candidats else None


def _cle_canal_meshcore(canal):
    """La clé d'un canal (16 octets) : celle en base, sinon tirée du nom pour un canal `#nom`."""
    from .decodeur_meshcore import deriver_cle_canal

    cle_hex = (canal.cle_partagee_hex or "").strip()
    if len(cle_hex) == 32:
        try:
            return bytes.fromhex(cle_hex)
        except ValueError:
            return None
    if canal.nom.startswith("#"):
        return deriver_cle_canal(canal.nom)
    return None


def _messages_bruts_meshcore(queryset, compagnon_id, canal_id=None):
    """Les messages que CETTE radio émet en brut, un paquet par morceau, avec son empreinte
    (gardée sur le message pour reconnaître l'écho). L'horodatage est celui de la création du
    message : un message resservi donne le même paquet, donc la même empreinte."""
    from .emission_meshcore import MessageTropLong, empreinte_paquet, paquet_canal, region_du_canal

    compagnons = list(CompagnonMeshCore.objects.filter(actif=True))
    moi = next((c for c in compagnons if str(c.id) == str(compagnon_id)), None)
    if moi is None or moi.brut_refuse:
        return []
    # Un message désigné pour une radio (alertes radio, 18/12/2026) part TOUJOURS en brut par
    # elle (19/12/2026), même si le canal a un emplacement sur elle : le serveur choisit alors la
    # région du paquet (#fr-naq -> région fr-naq) et connaît son empreinte, donc son écho et qui
    # l'a entendu. Les autres suivent la règle habituelle.
    qs = queryset.filter(
        direction=DirectionMessageMesh.SORTANT, statut=StatutMessageMesh.EN_ATTENTE,
        date_creation__gte=timezone.now() - FRAICHEUR_EMISSION_BRUTE,
    ).filter(
        (Q(compagnon__isnull=True) & ~Q(canal__provisions__compagnon__actif=True))
        | Q(compagnon_id=moi.id)
    ).exclude(canal__nom="Public").select_related('canal__institution', 'expediteur').distinct()
    if canal_id:
        qs = qs.filter(canal_id=canal_id)
    sortie = []
    for m in qs:
        emetteur = moi if m.compagnon_id == moi.id else _emetteur_brut(m.canal, compagnons)
        if emetteur is None or emetteur.id != moi.id:
            continue
        cle = _cle_canal_meshcore(m.canal)
        # Le Public a toujours son emplacement 0 : jamais en brut (clé comparée ici, la colonne
        # étant chiffrée en base).
        if cle is None or cle.hex() == CanalMeshCore.SECRET_PUBLIC_PAR_DEFAUT:
            continue
        prefixe = _prefixe_expediteur_mesh_sortant(m.expediteur, m.canal.institution)
        budget = max(40, MESHCORE_MAX_OCTETS - len(prefixe.encode("utf-8")) - 2)
        horodatage = int(m.date_creation.timestamp())
        envois = []
        for morceau in _decouper_message_mesh(m.contenu, budget):
            try:
                paquet = paquet_canal(cle, prefixe, morceau, horodatage,
                                      m.region_radio or region_du_canal(m.canal.nom, REGION_EMISSION_MESHCORE))
            except MessageTropLong:
                logger.warning("Message de canal %s : morceau trop long pour un paquet, ignoré.", m.id)
                continue
            envois.append((morceau, paquet.hex(), empreinte_paquet(paquet)))
        empreintes = [e for _, _, e in envois]
        # Références « Reçu » (core/accuses_radio.py) : celles que calculera chaque récepteur.
        from .accuses_radio import reference as reference_radio
        references = [reference_radio(horodatage, f"{prefixe}: {morceau}" if prefixe else morceau)
                      for morceau, _, _ in envois]
        if empreintes and (m.empreintes_paquets != empreintes or m.references_radio != references):
            MessageCanalMeshCore.objects.filter(pk=m.pk).update(empreintes_paquets=empreintes,
                                                                references_radio=references)
        sortie += [{"id": str(m.id), "contenu": morceau, "paquet_hex": paquet_hex, "empreinte": empreinte}
                   for morceau, paquet_hex, empreinte in envois]
    return sortie


def _messages_de_canal_lisibles(queryset, request):
    """Les messages de canal qu'un humain lit (23/12/2026) : canaux de ses institutions, de ses
    équipes, des crises où il agit, et canaux généraux. Tout acteur institutionnel lisait
    jusque-là tous les canaux de la zone, alors que la visibilité annoncée suit le canal. Les
    ponts, satellites et l'administrateur réel lisent tout (`_tient_toutes_les_radios`)."""
    if est_administrateur_reel(request) or _tient_toutes_les_radios(request.user):
        return queryset
    miennes = role_crise.institutions_de(request)
    modele_canal = queryset.model._meta.get_field("canal").related_model
    a_equipe = any(f.name == "equipe" for f in modele_canal._meta.get_fields())
    crises = set(modele_canal.objects.filter(crise__isnull=False).values_list("crise_id", flat=True))
    crises_ok = [c.id for c in Crisis.objects.filter(pk__in=crises) if role_crise.est_membre(request, c)]
    general = Q(canal__institution__isnull=True, canal__crise__isnull=True)
    q = Q(canal__institution_id__in=miennes) | Q(canal__crise_id__in=crises_ok)
    if a_equipe:
        general &= Q(canal__equipe__isnull=True)
        q |= Q(canal__equipe__institution_id__in=miennes) | Q(canal__equipe__members=request.user)
    return queryset.filter(general | q).distinct()


def _tient_toutes_les_radios(utilisateur):
    """Ce compte tient-il l'ensemble des radios, et non une seule ?

    Vrai pour un compte de service de pont, un satellite approuvé et un administrateur réel :
    eux interrogent légitimement sans filtre. Faux pour un relais navigateur, qui ne tient
    qu'une radio — celle branchée sur son USB."""
    from .models import Satellite, StatutEnrolementSatellite

    if getattr(utilisateur, "compte_service_pont", False):
        return True
    if getattr(utilisateur, "type", None) == UserRole.ADMINISTRATOR:
        return True
    return Satellite.objects.filter(
        compte_service=utilisateur, statut_enrolement=StatutEnrolementSatellite.APPROUVE,
    ).exists()


class _RemiseParUnPont(DepotUniqueMixin):
    """Message direct remis par un pont (23/12/2026, core/remise_pont.py) : `cle_pont` rend la
    remise rejouable (réponse perdue : pas de doublon), `entendu_le` date le message."""

    def identifiant_de_depot(self, request):
        from .remise_pont import identifiant_de_pont
        return identifiant_de_pont(request) or super().identifiant_de_depot(request)


class MessageMeshLogViewSet(_RemiseParUnPont, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """DM MeshCore privés régulateur <-> équipe. Principe d'accès (voir doc de conception
    « Maillage Terrain ») : administrer un companion n'est pas lire les messages qui y
    transitent — la visibilité est cloisonnée à l'équipe de l'expéditeur, plus stricte que le
    scoping institution/zone habituel de l'application."""

    queryset = MessageMeshLog.objects.select_related('compagnon', 'expediteur', 'equipe').all()
    serializer_class = MessageMeshLogSerializer
    actions_tous_environnements = ACTIONS_PONTS_RADIO
    # Lu par PeutAgirPourCompagnon : une session sur une radio de l'autre protocole ne
    # donne pas la main sur cette file.
    protocole_relais = "MESHCORE"

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [IsInstitutionalActor()]
        # C'était `IsAuthenticated` seul jusqu'au 13/11/2026, en supposant dans ce commentaire
        # que l'appelant était un compte de service — sans le vérifier. N'importe quel compte
        # inscrit pouvait donc lire la file sortante de TOUS les companions (a-envoyer sans
        # paramètre) et y déposer un faux message entrant.
        #
        # La règle dépend de la DIRECTION pour une création, pas de l'action : un message
        # SORTANT est écrit par un humain (le régulateur dans le chat radio), un message ENTRANT
        # est déposé par celui qui tient la radio. Serrer les deux pareil casse le chat.
        if self.action == 'create':
            return [PeutEcrireMessageMesh()]
        # a_envoyer / partial_update : gestes de passerelle — lire la file sortante, marquer un
        # envoi abouti ou échoué.
        return [PeutAgirPourCompagnon()]

    def get_queryset(self):
        from .acces_radio import borner_au_satellite
        qs = borner_au_satellite(super().get_queryset(), self.request.user, "compagnon__")
        equipe_id = self.request.query_params.get('equipe')
        if equipe_id:
            qs = qs.filter(equipe_id=equipe_id)
        # Fil de discussion avec UNE personne précise (voir la vue chat unifiée côté front) —
        # distinct du filtre équipe ci-dessus, qui mélangerait les messages de tous les
        # membres équipés d'une même équipe dans un seul fil.
        contact_pubkey_hex = self.request.query_params.get('contact_pubkey_hex')
        if contact_pubkey_hex:
            qs = qs.filter(contact_pubkey_hex=contact_pubkey_hex)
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
        contact_pubkey_hex = serializer.validated_data.get('contact_pubkey_hex')
        direction = serializer.validated_data.get('direction')
        expediteur = None
        if direction == DirectionMessageMesh.ENTRANT and contact_pubkey_hex:
            # Message reçu du mesh : l'expéditeur réel est la personne de terrain identifiée
            # par sa clé publique — jamais le compte de service du pont, qui ne fait que
            # relayer (voir NoeudMeshUtilisateur). Le pont ne transmet qu'un PRÉFIXE de clé
            # (ce que la trame radio CONTACT_MSG_RECV porte réellement, pas la clé complète) —
            # on la retrouve ici via le nœud déjà connu, et on normalise vers la clé complète
            # pour que le filtre `contact_pubkey_hex` du fil de discussion (get_queryset
            # ci-dessus, comparé à NoeudMeshUtilisateur.pubkey_hex côté front) matche.
            noeud = NoeudMeshUtilisateur.objects.filter(pubkey_hex__startswith=contact_pubkey_hex, actif=True).select_related('utilisateur').first()
            expediteur = noeud.utilisateur if noeud else None
            if noeud:
                contact_pubkey_hex = noeud.pubkey_hex
        elif direction == DirectionMessageMesh.SORTANT:
            # Message composé depuis l'interface : l'expéditeur est le régulateur connecté.
            expediteur = self.request.user if self.request.user.is_authenticated else None
        equipe = expediteur.teams.first() if expediteur is not None else None
        environment = get_active_environment(self.request)
        if direction == DirectionMessageMesh.SORTANT:
            _verifier_debit_mesh_sortant(MessageMeshLog, expediteur, environment, contact_pubkey_hex=contact_pubkey_hex)
            # Une radio de navigateur sans relais vivant n'émettra rien : le message attendrait
            # qu'on la rebranche, sans que personne ne le voie (14/11/2026). Refus explicite —
            # une page restée ouverte peut encore la proposer.
            from .relais_navigateur import peut_emettre
            choisi = serializer.validated_data.get('compagnon')
            if choisi is not None and not peut_emettre(choisi):
                raise ValidationError(
                    f"La radio « {choisi.nom} » n'est plus relayée par aucun navigateur : "
                    "choisissez une autre radio, ou rebranchez celle-ci.")

        save_kwargs = dict(
            environment=environment, expediteur=expediteur, equipe=equipe,
            contact_pubkey_hex=contact_pubkey_hex,
        )
        if direction == DirectionMessageMesh.SORTANT and environment == Environment.DEMO:
            save_kwargs['contenu'] = _contenu_message_mesh_demo(serializer.validated_data.get('contenu'))

        if 'compagnon' not in serializer.validated_data:
            # Client parti sans préciser — sélection automatique du meilleur companion pour ce
            # destinataire (voir core/routage_mesh.py). Uniquement pertinent en SORTANT : un
            # message ENTRANT vient toujours du service-pont, qui connaît déjà son propre
            # companion et le fournit systématiquement.
            from .routage_mesh import meilleur_compagnon_pour_contact
            institution_id = ContactInstitution.objects.filter(
                utilisateur=self.request.user, actif=True
            ).values_list('institution_id', flat=True).first()
            institution = Institution.objects.filter(pk=institution_id).first() if institution_id else None
            resultat = meilleur_compagnon_pour_contact(
                pubkey_hex=contact_pubkey_hex, institution=institution, environment=environment,
            )
            if resultat.compagnon is None:
                raise ValidationError("Aucun companion MeshCore disponible pour envoyer ce message.")
            save_kwargs['compagnon'] = resultat.compagnon

        message = serializer.save(**save_kwargs)
        if message.direction == DirectionMessageMesh.ENTRANT and message.statut == StatutMessageMesh.EN_ATTENTE:
            # Un message entrant est par définition déjà reçu, pas "en attente d'envoi" —
            # filet de sécurité si le service-pont omet `statut` dans son POST.
            message.statut = StatutMessageMesh.RECU
            message.save(update_fields=['statut'])
        from .remise_pont import dater
        dater(self.request, message)   # l'heure où la radio l'a entendu (23/12/2026)
        # Message de terrain étiqueté (« ⚑ARR … ») : enregistré une fois (22/11/2026).
        if message.direction == DirectionMessageMesh.ENTRANT:
            from .messages_terrain import depuis_radio
            depuis_radio(message.contenu, "MESHCORE")
        if message.direction == DirectionMessageMesh.ENTRANT:
            mot_cle = _detecter_mot_cle_sos(message.contenu)
            if mot_cle:
                try:
                    _signaler_sos_mesh(
                        self.request, protocole=ProtocoleMesh.MESHCORE, contenu=message.contenu,
                        mot_cle_detecte=mot_cle, institution=equipe.institution if equipe else None,
                        canal_nom=None, expediteur_identifiant=message.contact_pubkey_hex,
                        expediteur_nom=str(expediteur) if expediteur else '',
                    )
                except Exception:
                    logger.exception("Échec de signalement SOS pour le message DM MeshCore %s.", message.id)

    @action(detail=False, methods=['get'], url_path='a-envoyer')
    def a_envoyer(self, request):
        """Messages sortants en attente pour un companion donné — le service-pont interroge
        cette action à intervalle régulier (voir meshcore-bridge/bridge.py) plutôt que d'exposer
        un port entrant sur le conteneur du pont, plus simple à opérer."""
        compagnon_id = request.query_params.get('compagnon')
        qs = self.get_queryset().filter(direction=DirectionMessageMesh.SORTANT, statut=StatutMessageMesh.EN_ATTENTE)
        if compagnon_id:
            qs = qs.filter(compagnon_id=compagnon_id)
        elif not _tient_toutes_les_radios(request.user):
            # Sans `compagnon`, cette action rendait la file sortante de TOUS les companions de
            # la plateforme. Seul un compte qui tient réellement l'ensemble des radios (service
            # de pont, satellite, administrateur) garde ce droit : un relais navigateur ne voit
            # que la radio qu'il relaie.
            return Response(
                {"error": "Précisez la radio : ?compagnon=<identifiant>."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(MessageMeshLogSerializer(qs, many=True, context={'request': request}).data)


def _structure_radio(objet):
    """L'institution qui répond d'un objet radio : la sienne, sinon celle de son équipe."""
    institution_id = getattr(objet, "institution_id", None)
    if institution_id is None and getattr(objet, "equipe_id", None):
        institution_id = objet.equipe.institution_id
    return institution_id


def exiger_la_main_radio(request, objet):
    """Modifier ou supprimer un relais, un canal : l'institution qui en répond, ou l'administrateur
    réel (23/12/2026). Tout acteur institutionnel pouvait jusque-là changer ou supprimer ceux
    d'une autre structure. Un objet sans structure (canal général) reste à l'administrateur."""
    from .acces_radio import institutions_de as institutions_radio

    if est_administrateur_reel(request):
        return
    institution_id = _structure_radio(objet)
    if institution_id is None or institution_id not in institutions_radio(request.user):
        raise PermissionDenied("Cet élément radio se règle par la structure qui en répond.")


def controler_creation_radio(request, serializer):
    """À la création : la structure donnée doit être la sienne (ou celle de son équipe) ; sans
    structure, l'objet prend celle de l'appelant (23/12/2026). Rend les valeurs à imposer."""
    from .acces_radio import institutions_de as institutions_radio

    if est_administrateur_reel(request):
        return {}
    miennes = institutions_radio(request.user)
    donnees = serializer.validated_data
    equipe = donnees.get("equipe")
    if equipe is not None and equipe.institution_id not in miennes:
        raise PermissionDenied("Cette équipe n'est pas dans votre structure.")
    institution = donnees.get("institution")
    if institution is not None:
        if institution.id not in miennes:
            raise PermissionDenied("Vous ne pouvez créer cet élément que pour votre propre structure.")
        return {}
    if equipe is not None:
        return {}
    if not getattr(request.user, "institution_id", None) or request.user.institution_id not in miennes:
        raise PermissionDenied("Rattachez cet élément à votre structure.")
    return {"institution": request.user.institution}


def controler_modification_radio(request, serializer):
    """Modification : la main sur l'objet, et pas de changement de structure ni d'équipe sauf
    pour l'administrateur réel (23/12/2026)."""
    exiger_la_main_radio(request, serializer.instance)
    if est_administrateur_reel(request):
        return
    for champ in ("institution", "equipe"):
        if champ in serializer.validated_data and serializer.validated_data[champ] != getattr(serializer.instance, champ, None):
            raise PermissionDenied("Seul un administrateur change la structure d'un élément radio.")


class _EcritureRadioParStructure:
    """Création, modification, suppression bornées à la structure (23/12/2026). Les vues gardent
    leur `perform_create` (journal) : elles appellent `controler_creation_radio`."""

    def perform_update(self, serializer):
        controler_modification_radio(self.request, serializer)
        objet = serializer.save()
        audit_log(request=self.request, action_code="MODIFICATION", objet_type=objet.__class__.__name__,
                  objet_id=objet.id, commentaire=f"{objet.__class__.__name__} {getattr(objet, 'nom', '')} modifié")

    def perform_destroy(self, instance):
        exiger_la_main_radio(self.request, instance)
        audit_log(request=self.request, action_code="SUPPRESSION", objet_type=instance.__class__.__name__,
                  objet_id=instance.id,
                  commentaire=f"{instance.__class__.__name__} {getattr(instance, 'nom', '')} supprimé")
        instance.delete()


class CanalMeshCoreViewSet(_EcritureRadioParStructure, EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Canaux MeshCore (coordination générale, visibilité large) — voir docstring du modèle."""

    queryset = CanalMeshCore.objects.select_related('institution', 'crise').all()
    serializer_class = CanalMeshCoreSerializer

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsInstitutionalActor()]
        return [permissions.IsAuthenticated()]

    def perform_create(self, serializer):
        canal = serializer.save(environment=get_active_environment(self.request),
                                **controler_creation_radio(self.request, serializer))
        audit_log(
            request=self.request,
            action_code="CREATION",
            objet_type="CanalMeshCore",
            objet_id=canal.id,
            commentaire=f"Création canal MeshCore : {canal.nom}",
        )


class MessageCanalMeshCoreViewSet(EnvironmentScopedViewSetMixin, viewsets.ModelViewSet):
    """Messages postés sur un canal MeshCore partagé — visibilité alignée sur le canal
    (institution/crise), pas de cloisonnement par équipe (voir MessageMeshLogViewSet pour les
    DM privés, qui eux le sont)."""

    queryset = MessageCanalMeshCore.objects.select_related('canal', 'expediteur').all()
    serializer_class = MessageCanalMeshCoreSerializer
    actions_tous_environnements = ACTIONS_PONTS_RADIO
    # Lu par PeutAgirPourCompagnon : une session sur une radio de l'autre protocole ne
    # donne pas la main sur cette file.
    protocole_relais = "MESHCORE"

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
        if self.action == 'accuser':
            return [IsInstitutionalActor(), DenyInDemo()]
        # Durci le 14/11/2026, comme MessageMeshLogViewSet la veille : jusque-là `create`,
        # `partial_update` et `a-envoyer` étaient ouverts à tout compte connecté. N'importe quel
        # inscrit pouvait donc lire la file sortante de TOUTES les radios (a-envoyer sans
        # paramètre) et y déposer un faux message entrant. La création suit la DIRECTION : un
        # sortant est écrit par un humain, un entrant est déposé par qui tient la radio.
        if self.action == 'create':
            return [PeutEcrireMessageCanal()]
        return [PeutAgirPourCompagnon()]

    @action(detail=True, methods=['post'], url_path='accuser')
    def accuser(self, request, pk=None):
        """Bouton « Reçu » (03/12/2026) : écrit « ✓ R-xxxx » sur le même canal, une seule fois,
        pour un message entendu dont on connaît la référence (core/accuses_radio.py)."""
        from .accuses_radio import texte_accuse

        message = self.get_object()
        refs = message.references_radio or []
        if message.direction != DirectionMessageMesh.ENTRANT or not refs:
            return Response({"detail": "Ce message ne peut pas recevoir d'accusé."}, status=status.HTTP_400_BAD_REQUEST)
        institution = getattr(message.canal, "institution", None)
        nom = getattr(institution, "nom", None) or "Assista-Crise"
        accuses = list(message.accuses or [])
        if any(a.get("nous") for a in accuses):
            return Response(self.get_serializer(message).data)
        MessageCanalMeshCore.objects.create(
            canal=message.canal, direction=DirectionMessageMesh.SORTANT, contenu=texte_accuse(refs[-1]),
            expediteur=request.user, environment=message.environment)
        accuses.append({"nom": nom, "nous": True, "le": timezone.now().isoformat()})
        MessageCanalMeshCore.objects.filter(pk=message.pk).update(accuses=accuses)
        message.accuses = accuses
        return Response(self.get_serializer(message).data)

    def create(self, request, *args, **kwargs):
        """Un message entendu plusieurs fois (plusieurs relais, plusieurs radios) n'est enregistré
        qu'une fois : la copie rend le message déjà connu, et la radio qui l'a entendue s'ajoute à
        « reçu par » dans la messagerie (core/doublons_radio.py, 24/11/2026)."""
        from .doublons_radio import doublon, empreinte_radio, verrouiller

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        donnees = serializer.validated_data
        # Chercher puis créer, sous un verrou par canal (23/12/2026) : voir doublons_radio.verrouiller.
        with transaction.atomic():
            if donnees.get('direction') == DirectionMessageMesh.ENTRANT:
                verrouiller("MESHCORE", donnees.get('canal'))
            if donnees.get('direction') == DirectionMessageMesh.ENTRANT:
                canal = donnees.get('canal')
                # « ✓ R-a3f2 » : un accusé « Reçu », rattaché au message d'origine, jamais un message
                # du fil (core/accuses_radio.py, 03/12/2026).
                from .accuses_radio import rattacher
                origine = rattacher(canal, donnees.get('contenu'))
                if origine is not None:
                    return Response(self.get_serializer(origine).data if origine else {"accuse": True},
                                    status=status.HTTP_200_OK)
                empreinte = empreinte_radio("MESHCORE", getattr(canal, 'pk', None), donnees.get('cle_radio'))
                connu = doublon(MessageCanalMeshCore, canal, donnees.get('contenu'), empreinte)
                if connu is not None:
                    try:
                        from .routage_canaux import ranger_message_canal
                        with transaction.atomic():   # point de reprise : la transaction du verrou survit
                            ranger_message_canal(connu, "MESHCORE", recu_par=[getattr(request.user, "username", "") or "passerelle"])
                    except Exception:
                        logger.exception("Doublon radio MeshCore : « reçu par » non complété (message %s).", connu.id)
                    return Response(self.get_serializer(connu).data, status=status.HTTP_200_OK)
            self.perform_create(serializer)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=self.get_success_headers(serializer.data))

    def perform_create(self, serializer):
        from .doublons_radio import empreinte_radio

        direction = serializer.validated_data.get('direction')
        expediteur = self.request.user if direction == DirectionMessageMesh.SORTANT and self.request.user.is_authenticated else None
        canal = serializer.validated_data.get('canal')
        cle_radio = serializer.validated_data.pop('cle_radio', '')
        environment = _environnement_message_canal(self.request, direction, canal)
        if direction == DirectionMessageMesh.SORTANT:
            _controler_sortant_humain(self.request, serializer, MessageCanalMeshCore)
            _verifier_debit_mesh_sortant(MessageCanalMeshCore, expediteur, environment, canal=canal)

        save_kwargs = dict(environment=environment, expediteur=expediteur)
        if direction == DirectionMessageMesh.ENTRANT:
            save_kwargs['empreinte_radio'] = empreinte_radio("MESHCORE", getattr(canal, 'pk', None), cle_radio)
            from .accuses_radio import reference_de_cle_radio
            ref = reference_de_cle_radio(cle_radio)
            if ref:
                save_kwargs['references_radio'] = [ref]
        if direction == DirectionMessageMesh.SORTANT and environment == Environment.DEMO:
            save_kwargs['contenu'] = _contenu_message_mesh_demo(serializer.validated_data.get('contenu'))

        message = serializer.save(**save_kwargs)
        from .remise_pont import dater
        dater(self.request, message)   # l'heure où la radio l'a entendu (23/12/2026)
        # Message de terrain étiqueté (« ⚑ARR … ») : enregistré une fois (22/11/2026).
        if message.direction == DirectionMessageMesh.ENTRANT:
            from .messages_terrain import depuis_radio
            from .routage_canaux import ranger_message_canal
            # Crise déclarée par radio sur #ac-crises (03/12/2026) : créée, à confirmer, cellule alertée.
            from .crises_radio import declaration_entendue
            declaration_entendue(message, institution_passerelle=getattr(self.request.user, "institution", None))
            terrain = depuis_radio(message.contenu, "MESHCORE")
            # Accusé du serveur « ✓ A-ident » sur le même canal (12/12/2026) : l'envoyeur sait
            # que c'est arrivé, sinon il renverra par les données (dédoublonné par ce code).
            from .messages_terrain import accuser_par_radio
            accuser_par_radio(message, terrain, MessageCanalMeshCore)
            # Rangé dans la messagerie interne (23/11/2026) : équipe, cellule ou pot commun.
            ranger_message_canal(message, "MESHCORE", terrain=terrain,
                                 recu_par=[getattr(self.request.user, "username", "") or "passerelle"])
        if message.direction == DirectionMessageMesh.ENTRANT and not _echo_de_nos_messages(
                MessageCanalMeshCore, message.contenu, canal=message.canal):
            mot_cle = _detecter_mot_cle_sos(message.contenu)
            canal_urgence = canal is not None and _canal_est_dedie_urgence(canal.nom)
            if mot_cle or canal_urgence:
                try:
                    _signaler_sos_mesh(
                        self.request, protocole=ProtocoleMesh.MESHCORE, contenu=message.contenu,
                        mot_cle_detecte=mot_cle or "[canal dédié urgence]",
                        institution=canal.institution if canal else None,
                        canal_nom=canal.nom if canal else None,
                        expediteur_identifiant=message.contact_pubkey_hex, expediteur_nom='',
                    )
                except Exception:
                    logger.exception("Échec de signalement SOS pour le message de canal MeshCore %s.", message.id)

    @action(detail=False, methods=['get'], url_path='a-envoyer')
    def a_envoyer(self, request):
        """Même principe que MessageCanalMeshtasticViewSet.a_envoyer (voir sa docstring pour le
        détail du préfixe expéditeur/institution et de la découpe sous la limite de charge
        utile, demande utilisateur du 10/10) -- MESHCORE_MAX_OCTETS, nettement plus bas que
        MESHTASTIC_MAX_OCTETS, le paquet LoRa d'un message de canal MeshCore (chiffré par clé
        partagée) étant beaucoup plus contraint."""
        # canal_idx indispensable au pont pour appeler send_chan_msg (index LOCAL du canal sur
        # CE companion, pas la clé) -- voir boucle_envoi_canaux (meshcore-bridge/bridge.py), qui
        # ignore silencieusement (`continue`) tout message sans canal_idx. Contrairement à
        # Meshtastic (filtré canal par canal côté pont via son registre), le pont MeshCore
        # récupère TOUS les messages en attente en un seul appel, tous canaux confondus.
        #
        # `?compagnon=<id>` obligatoire (22/10/2026) : le slot d'un canal dépend de la radio
        # (ProvisionCanalMeshCore), et chaque message n'est servi qu'à UNE radio, celle désignée
        # par _provision_designee -- sinon deux ponts l'envoyaient chacun de leur côté. Un pont
        # d'avant ce changement (sans le paramètre) ne reçoit rien : avec l'ancien slot unique,
        # il risquait d'émettre sur le mauvais canal.
        compagnon_id = request.query_params.get('compagnon')
        if not compagnon_id:
            return Response([])
        from .acces_radio import borner_au_satellite
        if not borner_au_satellite(CompagnonMeshCore.objects.filter(pk=compagnon_id), request.user).exists():
            return Response([])   # un satellite n'émet que par ses radios
        canal_id = request.query_params.get('canal')
        qs = self.get_queryset().filter(
            direction=DirectionMessageMesh.SORTANT, statut=StatutMessageMesh.EN_ATTENTE,
            canal__provisions__compagnon_id=compagnon_id,
        ).filter(Q(compagnon__isnull=True) | Q(compagnon_id=compagnon_id)).select_related(
            'canal__institution').prefetch_related('canal__provisions__compagnon').distinct()
        if canal_id:
            qs = qs.filter(canal_id=canal_id)

        from .emission_meshcore import region_du_canal

        brut_refuse = CompagnonMeshCore.objects.filter(pk=compagnon_id).values_list("brut_refuse", flat=True).first()
        resultat = []
        for m in qs:
            # Message désigné pour cette radio (alertes radio) : en brut (voir
            # _messages_bruts_meshcore), sauf si la radio ne sait pas émettre en brut.
            if m.compagnon_id and not brut_refuse:
                continue
            provision = (next((p for p in m.canal.provisions.all() if str(p.compagnon_id) == str(compagnon_id)), None)
                         if m.compagnon_id else _provision_designee(m.canal))
            if provision is None or str(provision.compagnon_id) != str(compagnon_id):
                continue
            prefixe = _prefixe_expediteur_mesh_sortant(m.expediteur, m.canal.institution)
            # La région du message (celle de son canal d'alerte), sinon celle que nomme le canal
            # (#fr-naq) : le pont la pose le temps de l'envoi (19/12/2026). Sinon, la région par
            # défaut de la radio.
            region = m.region_radio or region_du_canal(m.canal.nom, None)
            for morceau in _decouper_message_mesh(f"{prefixe} : {m.contenu}", MESHCORE_MAX_OCTETS):
                entree = {"id": str(m.id), "contenu": morceau, "canal_idx": provision.canal_idx}
                if region:
                    entree["region"] = region
                resultat.append(entree)
        # Canaux installés sur aucune radio de passerelle (canaux d'équipe par défaut, 03/12/2026) :
        # paquet construit ici, émis tel quel par la radio (`paquet_hex`, CMD_SEND_RAW_PACKET).
        # Un pont d'avant ce changement ignore ces entrées (pas de canal_idx).
        resultat += _messages_bruts_meshcore(self.get_queryset(), compagnon_id, canal_id)
        return Response(resultat)


class ContactMeshCoreViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Répertoire de contacts déjà connu du firmware d'un companion (voir
    CompagnonMeshCoreViewSet.synchroniser_contacts) — lecture seule ici, jamais créé/modifié
    à la main : sert à faciliter les associations (NoeudMeshUtilisateur) et la découverte de
    répéteurs, pas à être édité côté site."""

    queryset = ContactMeshCore.objects.select_related('compagnon').all()
    serializer_class = ContactMeshCoreSerializer
    permission_classes = [PeutAccederRadio]

    @action(detail=False, methods=['get'], url_path='analyse-liaisons')
    def analyse_liaisons(self, request):
        """Diagnostic des liaisons MeshCore : relais sourds, liaisons à sens unique, nœuds
        inaudibles — le même raisonnement que côté Meshtastic, sur les mêmes seuils (voir
        core/analyse_liaisons.py).

        Alimenté par les relevés de voisinage (`LIRE_VOISINS`), pas par une écoute passive :
        c'est le répéteur lui-même qui dit ce qu'il entend. Le résultat porte en plus
        `liaisons_ecartees` — un préfixe de clé de 4 octets ne désigne pas toujours un seul
        nœud, et une liaison dont on ne sait pas de qui elle parle est écartée plutôt que
        devinée."""
        from .analyse_liaisons import analyser_meshcore
        return Response(analyser_meshcore(get_active_environment(request)))

    def get_queryset(self):
        qs = super().get_queryset()
        compagnon_id = self.request.query_params.get('compagnon')
        if compagnon_id:
            qs = qs.filter(compagnon_id=compagnon_id)
        return qs

    @action(detail=False, methods=['get'], url_path='analyse-securite')
    def analyse_securite(self, request):
        """Analyse passive des clés publiques déjà connues (aucune requête mesh) -- clé à
        entropie anormalement basse (voir _analyser_cle_pubkey) et clé dupliquée entre deux
        identités différentes (voir _detecter_cles_dupliquees). Inspiré de la fonctionnalité
        "Security Monitoring" de MeshMonitor (github.com/Yeraze/meshmonitor), adapté à notre
        modèle MeshCore -- demande utilisateur du 10/10."""
        contacts = list(self.get_queryset())
        cles_faibles = []
        for c in contacts:
            probleme = _analyser_cle_pubkey(c.pubkey_hex)
            if probleme:
                cles_faibles.append({
                    "contact_id": str(c.id), "pubkey_hex": c.pubkey_hex, "nom": c.nom,
                    "compagnon_id": str(c.compagnon_id), "compagnon_nom": c.compagnon.nom,
                    "probleme": probleme,
                })
        doublons = _detecter_cles_dupliquees(contacts)
        return Response({
            "cles_faibles": cles_faibles,
            "cles_dupliquees": [{"pubkey_hex": pk, "noms": sorted(noms)} for pk, noms in doublons.items()],
        })


class AlerteMeshSOSViewSet(EnvironmentScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Historique des détections SOS sur messages mesh entrants (voir docstring du modèle et
    core.views._signaler_sos_mesh) -- lecture seule, réservée aux administrateurs (ce sont eux
    qui sont notifiés en direct, cette liste n'est qu'un complément d'historique)."""

    queryset = AlerteMeshSOS.objects.select_related('institution').order_by('-date_creation').all()
    serializer_class = AlerteMeshSOSSerializer

    def get_permissions(self):
        return [permissions.IsAuthenticated(), _EstAdministrateur()]
