"""API des messages de terrain (22/11/2026) : voir core/messages_terrain.py."""
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import messages_terrain as mt, role_crise
from .models import MessageTerrain, Mission, UserRole
from .permissions import INSTITUTIONAL_TYPES, administre, get_active_environment, get_effective_role


class MessageTerrainSerializer(serializers.ModelSerializer):
    auteur_nom = serializers.SerializerMethodField()
    type_libelle = serializers.CharField(source="get_type_display", read_only=True)
    equipe_nom = serializers.CharField(source="equipe.name", read_only=True, default=None)
    dossier_numero = serializers.CharField(source="dossier.numero", read_only=True, default=None)
    dossier_titre = serializers.SerializerMethodField()
    prioritaire = serializers.SerializerMethodField()
    pris_en_compte_par_nom = serializers.SerializerMethodField()

    class Meta:
        model = MessageTerrain
        fields = ["id", "auteur", "auteur_nom", "mission", "dossier", "dossier_numero", "dossier_titre", "equipe", "equipe_nom", "type", "type_libelle", "texte", "nombre",
                  "latitude", "longitude", "canal", "canaux_recus", "emis_le", "recu_le", "prioritaire",
                  "pris_en_compte_le", "pris_en_compte_par_nom"]
        read_only_fields = fields

    def get_auteur_nom(self, obj):
        u = obj.auteur
        return (f"{u.first_name} {u.last_name}".strip() or u.username) if u else ""

    def get_dossier_titre(self, obj):
        return obj.dossier.titre if obj.dossier_id else None

    def get_prioritaire(self, obj):
        return obj.type in mt.PRIORITAIRES

    def get_pris_en_compte_par_nom(self, obj):
        u = obj.pris_en_compte_par
        return (f"{u.first_name} {u.last_name}".strip() or u.username) if u else None


def _voit_la_mission(request, mission) -> bool:
    if mt.peut_ecrire(request.user, mission):
        return True
    if get_effective_role(request) not in INSTITUTIONAL_TYPES:
        return False
    # Les messages « Danger » et les positions des intervenants : la structure de la mission, ou
    # une institution membre de la crise (22/12/2026 : tout compte institutionnel les lisait).
    if administre(request, mission):
        return True
    miennes = role_crise.institutions_de(request)
    return mission.institution_id in miennes or mission.equipes.filter(
        Q(institution_id__in=miennes) | Q(institution_delegataire_id__in=miennes)).exists() or (
        mission.crise_id is not None and role_crise.est_membre(request, mission.crise))


def _identifiant(valeur):
    """L'identifiant reçu, ou None s'il n'en est pas un : la recherche rend alors « introuvable »
    au lieu d'une erreur du serveur (que le téléphone rejouerait sans fin)."""
    import uuid
    try:
        return uuid.UUID(str(valeur)) if valeur else None
    except (TypeError, ValueError, AttributeError):
        return None


class MessageTerrainViewSet(viewsets.GenericViewSet):
    """POST : un message de terrain (membre d'une équipe de la mission). GET ?mission= : le fil
    de la mission. GET statuts/?mission= : le dernier statut de chaque intervenant."""
    serializer_class = MessageTerrainSerializer
    permission_classes = [permissions.IsAuthenticated]
    queryset = MessageTerrain.objects.select_related("auteur", "equipe")

    def _mission(self, request, ident):
        ident = _identifiant(ident)
        mission = Mission.objects.filter(pk=ident, environment=get_active_environment(request)).first() if ident else None
        if mission is None:
            raise ValidationError({"error": "Mission introuvable."})
        return mission

    def create(self, request):
        # En formation (X-Environment: DEMO), le compte doit avoir un rôle de démonstration :
        # get_effective_role refuse sinon, comme partout ailleurs.
        get_effective_role(request)
        d = request.data
        type_ = d.get("type")
        if type_ not in MessageTerrain.Type.values:
            raise ValidationError({"error": "Type de message inconnu."})
        mission = self._mission(request, d.get("mission")) if d.get("mission") else None
        dossier = None
        if d.get("dossier"):
            from .models import Dossier
            dossier = Dossier.objects.select_related("mission", "equipe").filter(
                pk=_identifiant(d.get("dossier")), environment=get_active_environment(request)).first()
            if dossier is None:
                raise ValidationError({"error": "Dossier introuvable."})
            # Une mission désignée en plus du dossier doit être la sienne, ou une mission où
            # l'on écrit : le message (et l'alerte « Danger ») part vers l'institution de la mission.
            if mission is not None and mission.id != dossier.mission_id and not mt.peut_ecrire(request.user, mission):
                raise PermissionDenied("Réservé aux membres des équipes de la mission.")
            mission = mission or dossier.mission
            mon_equipe = dossier.equipe_id and request.user.teams.filter(pk=dossier.equipe_id).exists()
            if not mon_equipe and not (mission is not None and mt.peut_ecrire(request.user, mission)):
                raise PermissionDenied("Ce dossier n'est pas confié à vos équipes.")
        elif mission is not None and not mt.peut_ecrire(request.user, mission):
            raise PermissionDenied("Réservé aux membres des équipes de la mission.")
        if mission is None and not request.user.teams.exists():
            raise PermissionDenied("Réservé aux membres d'une équipe.")
        canal = d.get("canal") if d.get("canal") in MessageTerrain.Canal.values else "DONNEES"
        try:
            emis = parse_datetime(str(d.get("emis_le"))) if d.get("emis_le") else None
        except (TypeError, ValueError):
            emis = None      # date impossible : l'heure de réception fait foi, le message n'est pas perdu
        if emis is not None and timezone.is_naive(emis):
            emis = timezone.make_aware(emis)
        nombre = d.get("nombre")
        try:
            message, cree = mt.enregistrer(
                request.user, mission, type_, texte=(d.get("texte") or "").strip(),
                nombre=int(nombre) if nombre not in (None, "") else None, latitude=d.get("latitude"),
                longitude=d.get("longitude"), canal=canal, emis_le=emis,
                identifiant_client=(d.get("identifiant_client") or "")[:16], request=request, dossier=dossier)
        except ValueError as exc:
            raise ValidationError({"error": str(exc)})
        return Response(MessageTerrainSerializer(message).data, status=status.HTTP_201_CREATED if cree else status.HTTP_200_OK)

    def list(self, request):
        mission = self._mission(request, request.query_params.get("mission"))
        if not _voit_la_mission(request, mission):
            raise PermissionDenied("Mission non visible.")
        lignes = self.get_queryset().filter(mission=mission)[:300]
        return Response(MessageTerrainSerializer(lignes, many=True).data)

    @action(detail=False, methods=["get"])
    def crise(self, request):
        """GET crise/?crise= : le terrain en direct pour le pilotage (23/11/2026) -- alertes
        Danger et Premiers secours non prises en compte en tête, le dernier statut de chaque
        intervenant sur toutes les missions de la crise, et les derniers messages."""
        from .models import Crisis

        if get_effective_role(request) not in INSTITUTIONAL_TYPES:
            raise PermissionDenied("Réservé au poste de commandement.")
        crise = Crisis.objects.filter(pk=_identifiant(request.query_params.get("crise"))).first()
        if crise is None:
            raise ValidationError({"error": "Crise introuvable."})
        if not role_crise.est_membre(request, crise):
            raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
        qs = self.get_queryset().select_related("dossier", "pris_en_compte_par").filter(
            crise=crise, environment=get_active_environment(request))
        alertes = qs.filter(type__in=mt.PRIORITAIRES, pris_en_compte_le__isnull=True)
        vus, statuts = set(), []
        for m in qs.exclude(type="SITUATION")[:2000]:
            if m.auteur_id in vus:
                continue
            vus.add(m.auteur_id)
            statuts.append({**MessageTerrainSerializer(m).data, "statut": mt.STATUT_DU_TYPE.get(m.type, m.get_type_display())})
        return Response({
            "alertes": MessageTerrainSerializer(alertes, many=True).data,
            "statuts": statuts,
            "derniers": MessageTerrainSerializer(qs[:40], many=True).data,
        })

    @action(detail=True, methods=["post"], url_path="prendre-en-compte")
    def prendre_en_compte(self, request, pk=None):
        """POST <id>/prendre-en-compte/ : le poste de commandement a vu l'alerte et s'en occupe."""
        from django.utils import timezone

        from .audit import audit_log

        if get_effective_role(request) not in INSTITUTIONAL_TYPES:
            raise PermissionDenied("Réservé au poste de commandement.")
        message = MessageTerrain.objects.select_related("auteur", "crise", "mission").filter(
            pk=pk, environment=get_active_environment(request)).first()
        if message is None:
            raise ValidationError({"error": "Message introuvable."})
        # Prendre en compte retire l'alerte de l'écran de la vraie cellule : seulement qui en est.
        if not ((message.crise_id and role_crise.est_membre(request, message.crise))
                or (message.mission_id and _voit_la_mission(request, message.mission))
                or get_effective_role(request) == UserRole.ADMINISTRATOR):
            raise PermissionDenied("Votre institution n'intervient pas sur cette crise.")
        if message.pris_en_compte_le is None:
            message.pris_en_compte_par = request.user
            message.pris_en_compte_le = timezone.now()
            message.save(update_fields=["pris_en_compte_par", "pris_en_compte_le"])
            audit_log(request=request, action_code="MODIFICATION", objet_type="MessageTerrain", objet_id=message.id,
                      crise=message.crise,
                      commentaire=f"{message.get_type_display()} de {mt._nom(message.auteur)} pris en compte au poste de commandement")
        return Response(MessageTerrainSerializer(message).data)

    @action(detail=False, methods=["get"])
    def statuts(self, request):
        """Le dernier statut connu de chaque intervenant de la mission (le PC le lit)."""
        mission = self._mission(request, request.query_params.get("mission"))
        if not _voit_la_mission(request, mission):
            raise PermissionDenied("Mission non visible.")
        vus, resultat = set(), []
        for m in self.get_queryset().filter(mission=mission).exclude(type="SITUATION"):
            if m.auteur_id in vus:
                continue
            vus.add(m.auteur_id)
            resultat.append({**MessageTerrainSerializer(m).data, "statut": mt.STATUT_DU_TYPE.get(m.type, m.get_type_display())})
        return Response(resultat)

