"""Accès aux formulaires de terrain — voir core/formulaires_terrain.py pour le pourquoi."""
import json
import uuid

from django.contrib.gis.geos import Point
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import formulaires_terrain as ft
from .audit import audit_log
from .models import FormulaireTerrain, PhotoReponseTerrain, ReponseFormulaireTerrain
from .perimetre_admin import institution_regardee
from .permissions import IsInstitutionalActor, get_active_environment
from .zone_scoping import _memo


def _gerees(request):
    return _memo(request, "formulaires_gerees", lambda: ft.institutions_gerees(request))


def _delegantes(request):
    return _memo(request, "formulaires_delegantes", lambda: ft.institutions_delegantes(request))


class TypesQuestionView(APIView):
    """Les types de question proposés au compositeur, et si l'appelant peut composer."""
    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        return Response({
            "types": [{"code": code, "libelle": libelle} for code, libelle in ft.TYPES.items()],
            "peut_composer": bool(_gerees(request)),
            "peut_repondre": bool(_gerees(request) or _delegantes(request)),
        })


class FormulaireTerrainSerializer(serializers.ModelSerializer):
    institution_nom = serializers.CharField(source="institution.nom", read_only=True)
    crise_nom = serializers.CharField(source="crise.name", read_only=True, default=None)
    nb_reponses = serializers.SerializerMethodField()
    peut_gerer = serializers.SerializerMethodField()

    class Meta:
        model = FormulaireTerrain
        exclude = ["environment"]
        read_only_fields = ["institution", "cree_par", "date_creation", "date_modification"]

    def get_nb_reponses(self, obj):
        request = self.context.get("request")
        if request is not None and obj.institution_id in _gerees(request):
            return obj.reponses.count()
        # Un délégué ne compte que les siennes : le total dirait ce que font les autres.
        return obj.reponses.filter(auteur=getattr(request, "user", None)).count()

    def get_peut_gerer(self, obj):
        request = self.context.get("request")
        return request is not None and obj.institution_id in _gerees(request)

    def validate_questions(self, valeur):
        try:
            return ft.nettoyer_questions(valeur)
        except ft.ErreurFormulaire as erreur:
            raise serializers.ValidationError(str(erreur))


class FormulaireTerrainViewSet(viewsets.ModelViewSet):
    """Questionnaires de terrain. La collectivité compose, lit et exporte ; une institution
    déléguée voit les questionnaires ouverts et y répond."""
    queryset = FormulaireTerrain.objects.select_related("institution", "crise")
    serializer_class = FormulaireTerrainSerializer
    permission_classes = [IsInstitutionalActor]
    filterset_fields = ["crise", "actif"]

    def get_queryset(self):
        request = self.request
        queryset = super().get_queryset().filter(environment=get_active_environment(request))
        gerees, delegantes = _gerees(request), _delegantes(request)
        if not gerees and not delegantes:
            return queryset.none()
        from django.db.models import Q
        if getattr(self, "action", None) == "repondre":
            # Le rejeu d'une saisie faite hors ligne doit retrouver son questionnaire même fermé
            # entre-temps : `repondre` décide alors (déjà reçue, saisie avant la fermeture, ou refus).
            return queryset.filter(Q(institution_id__in=gerees) | Q(institution_id__in=delegantes))
        return queryset.filter(
            Q(institution_id__in=gerees) | Q(institution_id__in=delegantes, actif=True))

    def _exiger_gestion(self, formulaire):
        if formulaire.institution_id not in _gerees(self.request):
            raise PermissionDenied("Seule la collectivité qui a composé ce questionnaire peut le gérer.")

    def perform_create(self, serializer):
        institution = institution_regardee(self.request)
        if institution is None or institution.id not in _gerees(self.request):
            raise PermissionDenied(
                "Les questionnaires de terrain sont composés par une collectivité : votre compte "
                "n'en représente pas une."
            )
        formulaire = serializer.save(
            institution=institution, cree_par=self.request.user,
            environment=get_active_environment(self.request),
        )
        audit_log(request=self.request, action_code="CREATION", objet_type="FormulaireTerrain",
                  objet_id=formulaire.id, crise=formulaire.crise,
                  commentaire=f"Questionnaire de terrain « {formulaire.titre} » créé.")

    def perform_update(self, serializer):
        formulaire = serializer.instance
        self._exiger_gestion(formulaire)
        nouvelles = serializer.validated_data.get("questions")
        if nouvelles is not None and formulaire.reponses.exists():
            # Des réponses existent : on peut ajouter des questions ou en retoucher l'intitulé,
            # pas retirer ni changer de type celles auxquelles on a déjà répondu — les
            # réponses rangées n'auraient plus de question en face.
            avant = {q["cle"]: q["type"] for q in formulaire.questions}
            apres = {q["cle"]: q["type"] for q in nouvelles}
            perdues = [c for c, t in avant.items() if apres.get(c) != t]
            if perdues:
                raise ValidationError({"questions": (
                    "Ce questionnaire a déjà des réponses : ses questions existantes ne peuvent "
                    "être ni retirées ni changer de type. Fermez-le et composez-en un nouveau."
                )})
        serializer.save()

    def perform_destroy(self, instance):
        self._exiger_gestion(instance)
        if instance.reponses.exists():
            raise ValidationError({"detail": (
                "Ce questionnaire a des réponses : fermez-le plutôt que de le supprimer."
            )})
        instance.delete()

    @action(detail=True, methods=["post"])
    def repondre(self, request, pk=None):
        """Enregistre une réponse. Rejouable : le même `identifiant_client` renvoyé après une
        coupure de réseau rend la réponse déjà rangée, sans doublon."""
        formulaire = self.get_object()
        try:
            identifiant = uuid.UUID(str(request.data.get("identifiant_client")))
        except ValueError:
            raise ValidationError({"identifiant_client": "Identifiant de saisie attendu."})

        # La réponse déjà rangée d'abord : son rejeu doit dire « déjà reçue » même si le
        # questionnaire a été fermé depuis, sinon le téléphone croit sa saisie refusée.
        existante = formulaire.reponses.filter(identifiant_client=identifiant).first()
        if existante is not None:
            return Response({"id": str(existante.id), "deja_recue": True})

        try:
            saisie_le = parse_datetime(str(request.data.get("saisie_le") or "")) or timezone.now()
        except ValueError:
            saisie_le = timezone.now()      # date impossible : l'heure de réception fait foi
        if timezone.is_naive(saisie_le):
            saisie_le = timezone.make_aware(saisie_le)
        # L'heure d'un appareil mal réglé ne doit pas dater une réponse dans le futur.
        saisie_le = min(saisie_le, timezone.now())
        # Fermé : seule passe encore une saisie faite sur le terrain avant la fermeture et
        # arrivée après (pas de réseau sur place).
        if not formulaire.actif and saisie_le >= formulaire.date_modification:
            raise ValidationError({"detail": "Ce questionnaire est fermé : il n'accepte plus de réponse."})

        try:
            donnees = ft.nettoyer_reponses(formulaire.questions, request.data.get("donnees"))
        except ft.ErreurFormulaire as erreur:
            raise ValidationError({"detail": str(erreur)})

        location = None
        latitude, longitude = request.data.get("latitude"), request.data.get("longitude")
        if latitude not in (None, "") and longitude not in (None, ""):
            try:
                latitude, longitude = float(latitude), float(longitude)
            except (TypeError, ValueError):
                raise ValidationError({"detail": "Position illisible."})
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                raise ValidationError({"detail": "Position hors du globe."})
            location = Point(longitude, latitude, srid=4326)

        try:
            with transaction.atomic():
                reponse = ReponseFormulaireTerrain.objects.create(
                    formulaire=formulaire, auteur=request.user, institution_auteur=institution_regardee(request),
                    identifiant_client=identifiant, donnees=json.dumps(donnees, ensure_ascii=False),
                    location=location, saisie_le=saisie_le, environment=get_active_environment(request),
                )
        except IntegrityError:
            # Deux envois de la même saisie arrivés ensemble : le second retrouve la réponse du premier.
            existante = formulaire.reponses.filter(identifiant_client=identifiant).first()
            if existante is None:
                raise
            return Response({"id": str(existante.id), "deja_recue": True})
        return Response({"id": str(reponse.id), "deja_recue": False}, status=status.HTTP_201_CREATED)

    def _tableau(self, formulaire):
        from .views import _nommer_pour

        reponses = formulaire.reponses.select_related("auteur", "institution_auteur").prefetch_related("photos")
        if formulaire.institution_id not in _gerees(self.request):
            reponses = reponses.filter(auteur=self.request.user)
        return ft.lignes(formulaire, reponses, _nommer_pour(self.request))

    @action(detail=True, methods=["post"])
    def photo(self, request, pk=None):
        """Joint une photo à une réponse DÉJÀ enregistrée, pour une question de type PHOTO.

        Envoi à part, en formulaire à fichier : `identifiant_client` (celui de la réponse),
        `cle` (la question), `identifiant_photo` (tiré sur l'appareil), `fichier`. Rejouable
        comme la réponse. Seul l'auteur de la réponse y joint des photos."""
        formulaire = self.get_object()
        question = next((q for q in formulaire.questions
                         if q["cle"] == request.data.get("cle") and q["type"] == "PHOTO"), None)
        if question is None:
            raise ValidationError({"detail": "Cette question n'attend pas de photo."})
        try:
            identifiant_reponse = uuid.UUID(str(request.data.get("identifiant_client")))
            identifiant_photo = uuid.UUID(str(request.data.get("identifiant_photo")))
        except ValueError:
            raise ValidationError({"detail": "Identifiants de saisie attendus."})
        reponse = formulaire.reponses.filter(
            identifiant_client=identifiant_reponse, auteur=request.user).first()
        if reponse is None:
            return Response({"detail": "La réponse à laquelle joindre cette photo n'est pas encore arrivée."},
                            status=status.HTTP_404_NOT_FOUND)

        existante = reponse.photos.filter(identifiant_client=identifiant_photo).first()
        if existante is not None:
            return Response({"id": str(existante.id), "deja_recue": True})
        if reponse.photos.filter(question_cle=question["cle"]).count() >= ft.MAX_PHOTOS_PAR_QUESTION:
            raise ValidationError({"detail": (
                f"Pas plus de {ft.MAX_PHOTOS_PAR_QUESTION} photos par question."
            )})
        fichier = request.FILES.get("fichier")
        if fichier is None:
            raise ValidationError({"detail": "Fichier attendu."})
        from django.core.exceptions import ValidationError as ErreurDeValidation

        from .validators import validate_image_file
        try:
            validate_image_file(fichier)
        except ErreurDeValidation as erreur:
            raise ValidationError({"detail": " ".join(erreur.messages)})
        fichier.seek(0)
        photo = PhotoReponseTerrain.objects.create(
            reponse=reponse, question_cle=question["cle"], identifiant_client=identifiant_photo,
            fichier=fichier, environment=get_active_environment(request),
        )
        return Response({"id": str(photo.id), "deja_recue": False}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"], url_path=r"photos/(?P<photo_id>[^/.]+)")
    def voir_photo(self, request, pk=None, photo_id=None):
        """L'image, déchiffrée à la volée. La collectivité voit toutes celles du questionnaire ;
        un délégué, celles de ses propres réponses."""
        from django.http import FileResponse
        from django.shortcuts import get_object_or_404

        formulaire = self.get_object()
        photo = get_object_or_404(
            PhotoReponseTerrain.objects.select_related("reponse"), id=photo_id, reponse__formulaire=formulaire)
        if formulaire.institution_id not in _gerees(request) and photo.reponse.auteur_id != request.user.id:
            raise PermissionDenied("Cette photo appartient à la réponse de quelqu'un d'autre.")
        # .open("rb") et non .path : c'est le passage par le stockage qui déchiffre.
        return FileResponse(photo.fichier.open("rb"), content_type="image/jpeg")

    @action(detail=True, methods=["get"])
    def reponses(self, request, pk=None):
        """Les réponses : toutes pour la collectivité, les siennes pour un délégué."""
        formulaire = self.get_object()
        return Response(self._tableau(formulaire))

    @action(detail=True, methods=["get"])
    def export(self, request, pk=None):
        """`?type=csv` (défaut) pour un tableur, `?type=geojson` pour une carte. Réservé à la
        collectivité : un export sort les réponses de l'application."""
        formulaire = self.get_object()
        self._exiger_gestion(formulaire)
        tableau = self._tableau(formulaire)
        audit_log(request=request, action_code="EXPORT", objet_type="FormulaireTerrain",
                  objet_id=formulaire.id, crise=formulaire.crise,
                  commentaire=f"Export des {len(tableau)} réponse(s) de « {formulaire.titre} ».")
        if request.query_params.get("type") == "geojson":
            reponse = HttpResponse(json.dumps(ft.en_geojson(formulaire, tableau), ensure_ascii=False),
                                   content_type="application/geo+json; charset=utf-8")
            reponse["Content-Disposition"] = 'attachment; filename="reponses.geojson"'
            return reponse
        reponse = HttpResponse(ft.en_csv(formulaire, tableau), content_type="text/csv; charset=utf-8")
        reponse["Content-Disposition"] = 'attachment; filename="reponses.csv"'
        return reponse
