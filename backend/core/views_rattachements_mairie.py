"""Demandes de rattachement à une mairie déjà inscrite (core/rattachements_mairie.py)."""
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from . import rattachements_mairie


class RattachementsMairieView(APIView):
    """GET : les demandes sur lesquelles je peux décider (liste vide sinon).
    POST {utilisateur, accepter, role_code} : accepter ou refuser."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response([{
            "utilisateur": str(u.pk),
            # nom-reel-assume: qui décide doit savoir qui demande.
            "nom": f"{u.first_name} {u.last_name}".strip(),
            "email": u.email, "institution": str(m.pk), "institution_nom": m.nom,
        } for u, m in rattachements_mairie.en_attente(request)])

    def post(self, request):
        accepter = request.data.get("accepter")
        if not isinstance(accepter, bool):
            return Response({"error": "Indiquez si la demande est acceptée."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            rattachements_mairie.decider(request, request.data.get("utilisateur"), accepter,
                                         request.data.get("role_code"))
        except rattachements_mairie.DemandeTraitee:
            return Response({"error": "Cette demande n'est plus en attente."}, status=status.HTTP_404_NOT_FOUND)
        except ValueError:
            return Response({"error": "Choisissez le rôle de cette personne."}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"status": "ok"})
