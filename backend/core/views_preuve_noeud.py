"""API de la preuve de détention d'un nœud radio (22/12/2026). Règles : core/preuve_noeud.py."""
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from . import preuve_noeud
from .audit import audit_log
from .models import Environment, PreuveNoeud
from .permissions import est_administrateur_reel, get_active_environment


def _refus(erreur):
    return Response({"detail": erreur.message}, status=erreur.statut)


def _hors_demonstration(request):
    """Comme la déclaration d'un nœud : rien ne s'écrit depuis la zone de démonstration."""
    if get_active_environment(request) == Environment.DEMO:
        return Response({"detail": "Indisponible depuis la zone de démonstration."},
                        status=status.HTTP_403_FORBIDDEN)
    return None


class PreuvesNoeudView(APIView):
    """GET : où en est chaque nœud du compte (prouvé, en attente, à prouver)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(preuve_noeud.du_compte(request.user))


class DemanderPreuveView(APIView):
    """POST {protocole, pubkey_hex | node_num} : un nombre à faire signer par le nœud, et un
    code envoyé au nœud par radio quand une passerelle le peut."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        ferme = _hors_demonstration(request)
        if ferme is not None:
            return ferme
        try:
            preuve, creee = preuve_noeud.demander(
                request.user, request.data.get("protocole"), pubkey_hex=request.data.get("pubkey_hex"),
                node_num=request.data.get("node_num"), environment=get_active_environment(request))
        except preuve_noeud.Refus as erreur:
            return _refus(erreur)
        if creee:
            audit_log(request=request, action_code="CREATION", objet_type="PreuveNoeud", objet_id=preuve.id,
                      commentaire=f"Preuve de détention demandée pour un nœud {preuve.protocole} "
                                  f"({(preuve.pubkey_hex or format(preuve.node_num or 0, '08x'))[:12]}).")
        corps = preuve_noeud.en_clair(preuve)
        corps["nonce_hex"] = preuve.nonce_hex
        return Response(corps, status=status.HTTP_201_CREATED if creee else status.HTTP_200_OK)


class ConfirmerPreuveView(APIView):
    """POST {signature_hex} ou {code} : la preuve est vérifiée, le nœud tenu pour détenu."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        ferme = _hors_demonstration(request)
        if ferme is not None:
            return ferme
        deja = PreuveNoeud.objects.filter(pk=pk, utilisateur=request.user, prouve_le__isnull=False).exists()
        try:
            methode = preuve_noeud.confirmer(request.user, pk, signature_hex=request.data.get("signature_hex"),
                                             code=request.data.get("code"))
        except preuve_noeud.Refus as erreur:
            return _refus(erreur)
        if not deja:
            audit_log(request=request, action_code="MODIFICATION", objet_type="PreuveNoeud", objet_id=pk,
                      commentaire=f"Détention du nœud prouvée ({methode}).")
        return Response({"prouve": True, "methode": methode})


class ValiderPreuveView(APIView):
    """POST, administrateur de la plateforme : il a vu le matériel, la preuve est tenue pour faite."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        if not est_administrateur_reel(request):
            return Response({"detail": "Réservé à l'administrateur de la plateforme."},
                            status=status.HTTP_403_FORBIDDEN)
        preuve = PreuveNoeud.objects.filter(pk=pk).first()
        if preuve is None:
            return Response({"detail": "Preuve inconnue."}, status=status.HTTP_404_NOT_FOUND)
        methode = preuve_noeud.valider_par_gestionnaire(preuve, request.user)
        audit_log(request=request, action_code="MODIFICATION", objet_type="PreuveNoeud", objet_id=preuve.id,
                  commentaire="Détention du nœud tenue pour prouvée par l'administrateur.")
        return Response({"prouve": True, "methode": methode})
