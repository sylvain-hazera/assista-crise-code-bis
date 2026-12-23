"""Connecteurs SMTP d'une institution (22/11/2026) : liste, ajout, modification, essai.

Réservé au bureau de l'institution et à l'administrateur, comme la configuration Brevo
(`InstitutionViewSet.configuration_envoi`) : confier un accès qui envoie AU NOM de
l'association est un acte de gouvernance. Identifiant et mot de passe en écriture seule.
"""
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from .audit import audit_log
from .models import ConnecteurSMTP, ContactInstitution
from .permissions import est_administrateur_reel, get_active_environment


class ConnecteurSMTPSerializer(serializers.ModelSerializer):
    identifiant = serializers.CharField(write_only=True, required=False, allow_blank=True)
    mot_de_passe = serializers.CharField(write_only=True, required=False, allow_blank=True)
    identifiant_renseigne = serializers.SerializerMethodField()
    mot_de_passe_renseigne = serializers.SerializerMethodField()

    class Meta:
        model = ConnecteurSMTP
        fields = ["id", "institution", "nom", "hote", "port", "chiffrement", "identifiant", "mot_de_passe",
                  "identifiant_renseigne", "mot_de_passe_renseigne", "expediteur_email", "expediteur_nom", "actif",
                  "dernier_succes", "dernier_echec", "dernier_echec_motif", "date_creation"]
        read_only_fields = ["dernier_succes", "dernier_echec", "dernier_echec_motif", "date_creation"]

    def validate_hote(self, valeur):
        from .envoi_connecteurs import MESSAGE_HOTE_INTERNE, hote_interne
        # Sans résolution de nom ici : le contrôle complet se refait à chaque envoi.
        if hote_interne(valeur, resoudre=False):
            raise serializers.ValidationError(MESSAGE_HOTE_INTERNE)
        return valeur

    def get_identifiant_renseigne(self, obj):
        return bool(obj.identifiant)

    def get_mot_de_passe_renseigne(self, obj):
        return bool(obj.mot_de_passe)

    def update(self, instance, validated_data):
        # Laissé vide = inchangé : le formulaire ne relit jamais les secrets.
        for champ in ("identifiant", "mot_de_passe"):
            if not validated_data.get(champ):
                validated_data.pop(champ, None)
        validated_data.pop("institution", None)
        # Changer de serveur sans redonner le mot de passe l'enverrait au nouveau : « écriture
        # seule » ne voudrait plus rien dire (22/12/2026).
        change = any(c in validated_data and validated_data[c] != getattr(instance, c)
                     for c in ("hote", "port", "chiffrement"))
        if change and instance.mot_de_passe and "mot_de_passe" not in validated_data:
            raise serializers.ValidationError(
                {"mot_de_passe": "Le serveur change : saisissez à nouveau le mot de passe."})
        return super().update(instance, validated_data)


def _peut_gerer(request, institution) -> bool:
    # L'administrateur RÉEL : un rôle de démonstration listait les connecteurs de production et
    # pouvait en détourner le mot de passe (22/12/2026).
    if est_administrateur_reel(request):
        return True
    return ContactInstitution.objects.filter(institution=institution, utilisateur=request.user,
                                             membre_bureau=True, actif=True).exists()


class ConnecteurSMTPViewSet(viewsets.ModelViewSet):
    serializer_class = ConnecteurSMTPSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = None

    def get_queryset(self):
        qs = ConnecteurSMTP.objects.select_related("institution")
        institution = self.request.query_params.get("institution")
        if institution:
            qs = qs.filter(institution_id=institution)
        if est_administrateur_reel(self.request):
            return qs
        bureaux = ContactInstitution.objects.filter(utilisateur=self.request.user, membre_bureau=True, actif=True)
        return qs.filter(institution_id__in=bureaux.values("institution_id"))

    def create(self, request, *args, **kwargs):
        # Le droit AVANT la validation (23/12/2026) : qui n'est pas du bureau reçoit un refus,
        # pas le détail de ce qui cloche dans sa saisie.
        from django.core.exceptions import ValidationError as DjangoValidationError
        from .models import Institution
        try:
            institution = Institution.objects.filter(pk=request.data.get("institution")).first()
        except (TypeError, ValueError, DjangoValidationError):
            institution = None
        if institution is None or not _peut_gerer(request, institution):
            raise PermissionDenied("Seul le bureau de cette institution gère ses connecteurs d'envoi.")
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        institution = serializer.validated_data.get("institution")
        if institution is None or not _peut_gerer(self.request, institution):
            raise PermissionDenied("Seul le bureau de cette institution gère ses connecteurs d'envoi.")
        connecteur = serializer.save(environment=get_active_environment(self.request))
        self._tracer(connecteur, "ajouté")

    def perform_update(self, serializer):
        if not _peut_gerer(self.request, serializer.instance.institution):
            raise PermissionDenied("Seul le bureau de cette institution gère ses connecteurs d'envoi.")
        self._tracer(serializer.save(), "modifié")

    def perform_destroy(self, instance):
        if not _peut_gerer(self.request, instance.institution):
            raise PermissionDenied("Seul le bureau de cette institution gère ses connecteurs d'envoi.")
        self._tracer(instance, "supprimé")
        instance.delete()

    def _tracer(self, connecteur, verbe):
        audit_log(request=self.request, action_code="MODIFICATION", objet_type="ConnecteurSMTP", objet_id=connecteur.id,
                  commentaire=f"Connecteur SMTP « {connecteur.nom} » de « {connecteur.institution.nom} » {verbe}.")

    @action(detail=True, methods=["post"])
    def essai(self, request, pk=None):
        """Un courriel d'essai, à son propre compte, par ce connecteur."""
        from .envoi_connecteurs import EchecEnvoi, envoyer

        connecteur = self.get_object()
        if not _peut_gerer(request, connecteur.institution):
            raise PermissionDenied("Seul le bureau de cette institution gère ses connecteurs d'envoi.")
        if not request.user.email:
            raise ValidationError({"error": "Votre compte n'a pas d'adresse pour recevoir l'essai."})
        try:
            envoyer(f"smtp:{connecteur.id}", f"Essai du connecteur « {connecteur.nom} »",
                    f"Ce courriel d'essai est parti par le connecteur SMTP « {connecteur.nom} » de "
                    f"{connecteur.institution.nom}, depuis {connecteur.expediteur_email}.",
                    request.user.email, institutions_permises=[connecteur.institution])
        except EchecEnvoi as echec:
            return Response({"ok": False, "error": f"L'envoi a échoué : {echec}"}, status=status.HTTP_502_BAD_GATEWAY)
        return Response({"ok": True, "message": f"Essai envoyé à {request.user.email}."})

