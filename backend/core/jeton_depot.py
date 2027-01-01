"""Le jeton rendu à qui dépose une demande ou une offre sans compte (31/12/2026).

Sans compte, rien ne reconnaît l'auteur au moment de joindre ses autres photos ou ses créneaux.
La réponse de création, et elle seule, porte donc un jeton signé, lié à ce dépôt. Il ne figure
dans aucune lecture, n'est pas enregistré et s'envoie dans le corps de la requête, jamais dans
l'adresse. Un nouvel envoi du même dépôt (même `identifiant_client`, voir core/depot_unique.py)
en rend un neuf."""
from django.core import signing

CHAMP = "jeton_depot"
SEL = "core.jeton-depot"
#: Le formulaire enchaîne photos et créneaux ; une heure couvre un réseau très lent.
VALIDITE = 3600


def emettre(depot) -> str:
    return signing.dumps({"m": type(depot).__name__, "id": str(depot.pk)}, salt=SEL)


def prouve(request, depot) -> bool:
    """La requête porte-t-elle le jeton remis à la création de CE dépôt ?"""
    jeton = request.data.get(CHAMP) if hasattr(request.data, "get") else None
    if not jeton or not isinstance(jeton, str):
        return False
    try:
        contenu = signing.loads(jeton, salt=SEL, max_age=VALIDITE)
    except signing.BadSignature:   # expiré compris
        return False
    return contenu == {"m": type(depot).__name__, "id": str(depot.pk)}


class JetonDeDepotMixin:
    """À placer AVANT DepotUniqueMixin : la réponse rejouée porte aussi un jeton."""

    def create(self, request, *args, **kwargs):
        reponse = super().create(request, *args, **kwargs)
        donnees = getattr(reponse, "data", None)
        if reponse.status_code in (200, 201) and isinstance(donnees, dict) and donnees.get("id"):
            depot = self.queryset.model.objects.filter(pk=donnees["id"], author__isnull=True).first()
            if depot is not None:
                reponse.data = {**donnees, CHAMP: emettre(depot)}
        return reponse
