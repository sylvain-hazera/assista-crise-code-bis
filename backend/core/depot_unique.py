"""Un dépôt ne se crée qu'une fois (22/12/2026).

Les formulaires publics, le site et les applications envoient avec chaque création un
`identifiant_client` (UUID tiré une fois par fiche, le même d'un essai à l'autre). Quand la
réponse du serveur se perd (réseau coupé, double appui), le nouvel essai retrouve la fiche déjà
créée : pas de doublon, pas de seconde notification aux institutions.

Sans identifiant, rien ne change."""
import datetime
import uuid

from django.db import IntegrityError
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

#: Un premier envoi sans conclusion depuis ce délai est tenu pour mort : le suivant reprend la main.
ABANDON_APRES = datetime.timedelta(seconds=90)
CHAMP = "identifiant_client"


def identifiant_de(request):
    brut = request.data.get(CHAMP) if hasattr(request.data, "get") else None
    if not brut:
        return None
    try:
        return uuid.UUID(str(brut))
    except (TypeError, ValueError, AttributeError):
        return None


class DepotUniqueMixin:
    """À placer avant les autres parents d'un `ModelViewSet` : `create` devient rejouable."""

    def identifiant_de_depot(self, request):
        """L'identifiant du dépôt ; à surcharger (messages des ponts : core/remise_pont.py)."""
        return identifiant_de(request)

    def create(self, request, *args, **kwargs):
        from .models import DepotClient
        from .permissions import get_active_environment

        identifiant = self.identifiant_de_depot(request)
        if identifiant is None:
            return super().create(request, *args, **kwargs)
        modele = self.get_queryset().model
        utilisateur = request.user if getattr(request.user, "is_authenticated", False) else None
        cles = {"modele": modele.__name__, "identifiant": identifiant,
                "environment": get_active_environment(request)}
        try:
            depot, pris = DepotClient.objects.get_or_create(**cles, defaults={"utilisateur": utilisateur})
        except IntegrityError:
            depot, pris = DepotClient.objects.get(**cles), False
        if not pris:
            # L'identifiant d'un autre compte ne rend rien : il ne sert qu'à celui qui l'a tiré.
            if depot.utilisateur_id != getattr(utilisateur, "id", None):
                return Response({"detail": "Cet identifiant de dépôt appartient à un autre envoi."},
                                status=status.HTTP_409_CONFLICT)
            if depot.objet_id:
                objet = modele.objects.filter(pk=depot.objet_id).first()
                if objet is not None:
                    return Response(self.get_serializer(objet).data, status=status.HTTP_200_OK)
                # La fiche a été supprimée depuis : le dépôt se refait.
            elif timezone.now() - depot.cree_le < ABANDON_APRES:
                return Response({"detail": "Cet envoi est déjà en cours de traitement. Réessayez dans un instant."},
                                status=status.HTTP_409_CONFLICT, headers={"Retry-After": "5"})
            # Reprise : une seule requête gagne la mise à jour.
            if not DepotClient.objects.filter(pk=depot.pk, objet_id=depot.objet_id, cree_le=depot.cree_le).update(
                    objet_id="", cree_le=timezone.now()):
                return Response({"detail": "Cet envoi est déjà en cours de traitement. Réessayez dans un instant."},
                                status=status.HTTP_409_CONFLICT, headers={"Retry-After": "5"})
        try:
            reponse = super().create(request, *args, **kwargs)
        except Exception:
            DepotClient.objects.filter(pk=depot.pk, objet_id="").delete()
            raise
        cree = getattr(reponse, "data", None)
        if reponse.status_code in (200, 201) and isinstance(cree, dict) and cree.get("id"):
            DepotClient.objects.filter(pk=depot.pk).update(objet_id=str(cree["id"]))
        else:
            DepotClient.objects.filter(pk=depot.pk, objet_id="").delete()
        return reponse
