"""Radio de la structure (03/12/2026) : plan d'emplacements des radios des membres.

Voir core/radio_equipe.py (`plan_emplacements`, `enregistrer_plan`) : décision de Sylvain, « les
emplacements doivent être au choix et en lien avec la passerelle, on doit pouvoir mapper sur des
canaux personnalisés »."""
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .permissions import DenyInDemo, IsInstitutionalActor, IsInstitutionalActorOrBureau, administre, get_effective_role


def _gere(request, institution):
    from .creation_institution import gere_institution
    from .models import UserRole
    from .permissions import associations_du_bureau, bureau_seul

    if bureau_seul(request):
        # Le bureau d'une association sur compte simple (16/12/2026) : ses associations seules.
        return institution.id in associations_du_bureau(request.user)
    # `administre` : le rôle prêté en formation ne vaut que pour une structure de formation (23/12/2026).
    return gere_institution(request.user, institution, administre(request, institution))


class PlanEmplacementsView(APIView):
    """GET : le plan des deux protocoles et les canaux de la structure qu'on peut y mettre.
    PUT {protocole, emplacements: {rôle: n}, supplementaires: [{libelle, emplacement, canal}]}."""

    permission_classes = [IsInstitutionalActorOrBureau, DenyInDemo]   # bureau d association : voir _gere

    def _institution(self, request, institution_id):
        from .models import Institution

        institution = get_object_or_404(Institution, pk=institution_id)
        return institution if _gere(request, institution) else None

    def get(self, request, institution_id):
        from .radio_equipe import PROTOCOLES, plan_en_dict

        institution = self._institution(request, institution_id)
        if institution is None:
            return Response({"detail": "Réservé aux gestionnaires de la structure."}, status=status.HTTP_403_FORBIDDEN)
        return Response({p.lower(): plan_en_dict(institution, p) for p in PROTOCOLES})

    def put(self, request, institution_id):
        from .radio_equipe import PROTOCOLES, PlanInvalide, enregistrer_plan, plan_en_dict

        institution = self._institution(request, institution_id)
        if institution is None:
            return Response({"detail": "Réservé aux gestionnaires de la structure."}, status=status.HTTP_403_FORBIDDEN)
        protocole = str(request.data.get("protocole") or "").upper()
        if protocole not in PROTOCOLES:
            return Response({"detail": "Protocole MESHTASTIC ou MESHCORE."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            enregistrer_plan(institution, protocole, request.data.get("emplacements") or {},
                             request.data.get("supplementaires") or [])
        except PlanInvalide as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(plan_en_dict(institution, protocole))
