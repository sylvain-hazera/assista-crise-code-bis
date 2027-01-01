"""API de la SITAC des collectivités (31/12/2026) — règles dans core/sitac.py.

- `GET sitac/?crise=…` : la situation complète (dessin, moyens, points, signalements) ;
- `POST sitac/` : poser un objet ; `PATCH` / `DELETE sitac/<id>/` : le modifier, le retirer ;
- `GET|POST sitac-versions/?crise=…` : lister, figer ; `GET sitac-versions/<id>/` : relire.
"""
import uuid

from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from . import marqueurs_terrain as mt
from . import sitac
from .audit import audit_log
from .models import Crisis, MarqueurTerrain, ObjetSitac, SitacFigee, Team
from .permissions import get_active_environment
from .views_cellule import _crise, _nom

TEXTES = {"libelle": 120, "note": 2000, "responsable": 120, "canal": 120}


def _crise_lisible(request, ident):
    crise = _crise(request, ident)
    if not sitac.peut_lire(request, crise):
        raise PermissionDenied("La situation est réservée aux acteurs de cette crise.")
    return crise


def _identifiant(valeur):
    try:
        return uuid.UUID(str(valeur))
    except ValueError:
        raise NotFound("Introuvable.")


def _vrai(valeur) -> bool:
    return valeur in (True, "true", "1", 1)


class SitacViewSet(viewsets.GenericViewSet):
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        crise = _crise_lisible(request, request.query_params.get("crise"))
        return Response({**sitac.etat(crise, request), "genres": sitac.genres()})

    def _crises(self, request):
        """Les crises en cours dont l'appelant lit la SITAC, la plus récente d'abord."""
        crises = Crisis.objects.filter(environment=get_active_environment(request), end_date__isnull=True)
        return [c for c in crises.order_by("-start_date") if sitac.peut_lire(request, c)]

    @action(detail=False, methods=["get"])
    def crises(self, request):
        return Response([{"id": str(c.pk), "nom": c.name, "essai": bool(c.essai), "peut_ecrire": sitac.peut_ecrire(request, c)}
                         for c in self._crises(request)])

    @action(detail=False, methods=["get"])
    def moyens(self, request):
        """Pour la carte générale : les moyens situés de toutes ces crises."""
        return Response([{**m, "crise": c.name, "crise_id": str(c.pk)}
                         for c in self._crises(request) for m in sitac.moyens(c, request) if m["position"]])

    def _tracer(self, objet, geste, action):
        """Main courante de la cellule et journal d'audit : le genre et le nom, pas les notes."""
        genre = sitac.GENRES[objet.genre][0]
        nom = f" « {objet.libelle} »" if objet.libelle else ""
        audit_log(self.request, action, "ObjetSitac", objet_id=objet.pk, crise=objet.crise, commentaire=f"SITAC : {genre} {geste}")
        if objet.institution_id and objet.equipe_id is None:
            from .main_courante_cellule import ecrire
            ecrire(objet.institution, objet.crise, self.request.user, f"SITAC : {genre}{nom} {geste}",
                   categorie="INFORMATION", importance="NORMALE", origine=_nom(self.request.user), lien=objet,
                   environment=objet.environment)

    def _textes(self, data):
        return {c: str(data.get(c) or "").strip()[:taille] for c, taille in TEXTES.items() if c in data}

    def _reponse(self, objet, code=status.HTTP_200_OK):
        objet = ObjetSitac.objects.select_related("crise", "marqueur", "institution").get(pk=objet.pk)
        return Response(sitac.objet_en_dict(objet, self.request), status=code)

    def _geometrie(self, genre):
        try:
            return sitac.lire_geometrie(genre, self.request.data.get("geometrie"))
        except sitac.SitacRefusee as refus:
            raise ValidationError({"detail": str(refus)})

    def _etat(self, defaut):
        valeur = self.request.data.get("etat", defaut)
        if valeur not in ObjetSitac.Etat.values:
            raise ValidationError({"detail": "Un objet est « prévu » ou « en place »."})
        return valeur

    def create(self, request):
        crise = _crise_lisible(request, request.data.get("crise"))
        if not sitac.peut_ecrire(request, crise):
            raise PermissionDenied("Seule la collectivité qui pilote une crise en cours dessine sa situation.")
        genre = request.data.get("genre")
        geometrie = self._geometrie(genre)
        equipe = marqueur = None
        if request.data.get("equipe"):
            equipe = next((e for e in sitac._equipes(crise) if str(e.pk) == str(request.data["equipe"])), None)
            if equipe is None or genre != "MOYEN":
                raise ValidationError({"detail": "Cette équipe n'est pas engagée sur la crise."})
            # Une seule position posée par équipe : la nouvelle remplace l'ancienne.
            for ancienne in ObjetSitac.objects.filter(crise=crise, equipe=equipe, retire_le__isnull=True):
                sitac.retirer(ancienne, request.user)
        if request.data.get("marqueur"):
            marqueur = next((m for m in mt.visibles_par(
                request.user, crise.environment, request=request,
                parmi=MarqueurTerrain.objects.filter(crise=crise, actif=True)) if str(m.pk) == str(request.data["marqueur"])), None)
            if marqueur is None:
                raise ValidationError({"detail": "Ce signalement n'est plus ouvert."})
        objet = ObjetSitac.objects.create(
            crise=crise, institution=getattr(request.user, "institution", None), genre=genre, geometrie=geometrie,
            etat=self._etat(ObjetSitac.Etat.EN_PLACE), equipe=equipe, marqueur=marqueur, pose_par=request.user,
            environment=crise.environment, **self._textes(request.data))
        if marqueur is None and _vrai(request.data.get("publier", sitac.GENRES[genre][6])):
            sitac.publier(objet, request.user)
        self._tracer(objet, "posé" if objet.etat == "EN_PLACE" else "prévu", "CREATION")
        return self._reponse(objet, status.HTTP_201_CREATED)

    def _objet(self, pk):
        objet = (ObjetSitac.objects.select_related("crise", "marqueur", "institution")
                 .filter(pk=_identifiant(pk), environment=get_active_environment(self.request), retire_le__isnull=True).first())
        if objet is None or not sitac.peut_lire(self.request, objet.crise):
            raise NotFound("Cet objet n'est plus sur la carte.")
        if not sitac.peut_modifier(self.request, objet):
            raise PermissionDenied("Cet objet appartient au dessin d'une autre collectivité.")
        return objet

    def partial_update(self, request, pk=None):
        objet = self._objet(pk)
        for champ, valeur in self._textes(request.data).items():
            setattr(objet, champ, valeur)
        if "geometrie" in request.data:
            objet.geometrie = self._geometrie(objet.genre)
        avant, objet.etat = objet.etat, self._etat(objet.etat)
        objet.save()
        if objet.etat == "PREVU" and avant != "PREVU":
            sitac._fermer_le_signalement(objet, request.user)
            ObjetSitac.objects.filter(pk=objet.pk).update(marqueur=None)
        elif _vrai(request.data.get("publier", avant == "PREVU" and objet.etat == "EN_PLACE" and sitac.GENRES[objet.genre][6])):
            sitac.publier(objet, request.user)
        self._tracer(objet, "modifié" if avant == objet.etat else f"passé à « {objet.get_etat_display().lower()} »", "MODIFICATION")
        return self._reponse(objet)

    def destroy(self, request, pk=None):
        objet = self._objet(pk)
        sitac.retirer(objet, request.user)
        self._tracer(objet, "retiré", "SUPPRESSION")
        return Response(status=status.HTTP_204_NO_CONTENT)


def _version(v, complete=False):
    d = {"id": str(v.pk), "numero": v.numero, "titre": v.titre, "commentaire": v.commentaire, "figee_le": v.figee_le.isoformat(),
         "figee_par": _nom(v.figee_par), "institution": v.institution.nom if v.institution_id else ""}
    if complete:
        d["situation"] = v.instantane
    return d


class SitacVersionViewSet(viewsets.GenericViewSet):
    permission_classes = [permissions.IsAuthenticated]

    def _versions(self):
        return (SitacFigee.objects.filter(environment=get_active_environment(self.request))
                .select_related("crise", "institution", "figee_par"))

    def list(self, request):
        crise = _crise_lisible(request, request.query_params.get("crise"))
        return Response([_version(v) for v in self._versions().filter(crise=crise)[:200]])

    def retrieve(self, request, pk=None):
        version = self._versions().filter(pk=_identifiant(pk)).first()
        if version is None or not sitac.peut_lire(request, version.crise):
            raise NotFound("Version introuvable.")
        # Une structure à accès limité ne lit pas les moyens des autres, version figée comprise.
        from .acces_limite import Domaine, ferme_pour
        d = _version(version, complete=True)
        if ferme_pour(request, Domaine.DOSSIERS):
            from . import role_crise
            miennes = {str(i) for i in role_crise.institutions_de(request)}
            d["situation"] = {**d["situation"], "moyens": [m for m in d["situation"].get("moyens", []) if m["institution_id"] in miennes]}
        return Response(d)

    def create(self, request):
        crise = _crise_lisible(request, request.data.get("crise"))
        if not sitac.peut_ecrire(request, crise):
            raise PermissionDenied("Seule la collectivité qui pilote une crise en cours fige sa situation.")
        version = sitac.figer(crise, request, titre=str(request.data.get("titre") or "").strip(),
                              commentaire=str(request.data.get("commentaire") or "").strip(),
                              institution=getattr(request.user, "institution", None))
        audit_log(request, "CREATION", "SitacFigee", objet_id=version.pk, crise=crise, commentaire=f"SITAC n° {version.numero} figée")
        return Response(_version(version, complete=True), status=status.HTTP_201_CREATED)
