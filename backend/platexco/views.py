"""API de Platexco, sous /api/platexco/."""
import datetime
import logging

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.audit import audit_log
from core.models import ContactInstitution, Crisis, DepotStock, Institution, User
from core.permissions import IsInstitutionalActor, get_active_environment, nom_affichable

from . import compteurs, courriels, documents, droits, photos, visibilite
from .models import (
    Annonce, Categorie, Creneau, Disponibilite, Echange, EtatAnnonce, EtatEchange, Nature,
    PhotoAnnonce, Referent, TypeAnnonce,
)
from .serializers import AnnonceSerializer, CreneauSerializer, EchangeSerializer

logger = logging.getLogger(__name__)


def _choix(enum):
    return [{"code": c, "libelle": l} for c, l in enum.choices]


def _nombre(params, nom, conversion=int, minimum=0, maximum=None):
    """Parametre numerique de l'URL : absent -> None ; illisible ou hors bornes -> 400 (jamais 500)."""
    brut = params.get(nom)
    if brut in (None, ""):
        return None
    try:
        valeur = conversion(brut)
    except (TypeError, ValueError):
        raise ValidationError({nom: "Nombre attendu."})
    if valeur != valeur or valeur < minimum or (maximum is not None and valeur > maximum):  # NaN compris
        raise ValidationError({nom: "Valeur hors limites."})
    return valeur


def _lon_lat(centre):
    return [centre[1], centre[0]] if centre else None


class MoiView(APIView):
    """Ce que l'ecran doit savoir de la personne : sa collectivite, ses droits, ce qui attend."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        env = get_active_environment(request)
        collectivite = droits.collectivite_de(request)
        zone = {"zone": env, "demo_seulement": droits.demo_seulement(request.user),
                "demo_possible": bool(request.user.demo_role)}
        if collectivite is None:
            return Response({"admis": False, "message": droits.MESSAGE_HORS_COLLECTIVITE, **zone})
        a_valider = Echange.objects.filter(environment=env, etat=EtatEchange.PROPOSE).filter(
            Q(fournisseur=collectivite, valide_fournisseur_le__isnull=True)
            | Q(beneficiaire=collectivite, valide_beneficiaire_le__isnull=True)).count()
        return Response({
            "admis": True, **zone,
            "collectivite": {"id": str(collectivite.id), "nom": collectivite.nom,
                             "commune_nom": collectivite.commune_nom,
                             "departement_code": collectivite.departement_code},
            "nom": nom_affichable(request.user, request),
            "utilisateur_id": str(request.user.id),
            "peut_agir": droits.peut_agir(request, collectivite),
            "est_referent": droits.est_referent(request.user, collectivite, env),
            "peut_designer": droits.peut_designer(request, collectivite),
            "a_valider": a_valider,
            "rayon_limitrophe_km": visibilite.rayon_limitrophe_km(),
            # Centre de la commune [lon, lat], pour centrer la carte des annonces.
            "position": _lon_lat(visibilite.centre_de(collectivite)),
            "choix": {"type": _choix(TypeAnnonce), "nature": _choix(Nature),
                      "categorie": _choix(Categorie), "disponibilite": _choix(Disponibilite)},
        })


class AnnonceViewSet(viewsets.ModelViewSet):
    serializer_class = AnnonceSerializer
    permission_classes = [IsAuthenticated, droits.EstAgentCollectivite]

    def _env(self):
        return get_active_environment(self.request)

    def _collectivite(self):
        if not hasattr(self, "_regard"):
            self._regard = droits.collectivite_ou_refus(self.request)
        return self._regard

    def get_queryset(self):
        regard = self._collectivite()
        base = (Annonce.objects.filter(environment=self._env())
                .select_related("institution", "lieu_stockage").prefetch_related("photos", "creneaux"))
        if self.action != "list":
            # Une annonce publiee se lit partout ; un brouillon ou une annonce retiree, seulement
            # chez soi.
            return base.filter(Q(etat=EtatAnnonce.PUBLIEE) | Q(institution=regard))
        p = self.request.query_params
        if p.get("mes") == "1":
            qs = base.filter(institution=regard)
        else:
            portee = p.get("portee", visibilite.PORTEE_DEFAUT)
            if portee not in visibilite.PORTEES:
                raise ValidationError({"portee": "defaut, region ou france."})
            qs = visibilite.filtrer(base.filter(etat=EtatAnnonce.PUBLIEE), regard, portee)
        for champ in ("type", "nature", "categorie"):
            if p.get(champ):
                qs = qs.filter(**{f"{champ}__in": p[champ].split(",")})
        if p.get("mobilisable") == "1":
            qs = qs.filter(mobilisable_crise=True)
        etoiles_max = _nombre(p, "etoiles_max", maximum=100)
        if etoiles_max is not None:
            qs = qs.filter(etoiles__lte=etoiles_max)
        etoiles_min = _nombre(p, "etoiles_min", maximum=100)
        if etoiles_min is not None:
            qs = qs.filter(etoiles__gte=etoiles_min)
        if p.get("q"):
            # Titre et description sont en clair (annonces publiques entre collectivites).
            for mot in p["q"].split()[:5]:
                qs = qs.filter(Q(titre__icontains=mot) | Q(description__icontains=mot)
                               | Q(institution__nom__icontains=mot))
        return qs

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.request.user.is_authenticated:
            ctx["collectivite"] = droits.collectivite_de(self.request)
        return ctx

    def list(self, request, *args, **kwargs):
        annonces = list(self.get_queryset()[:500])
        regard = self._collectivite()
        dist = visibilite.distances(regard, {a.institution for a in annonces})
        distance_max = _nombre(request.query_params, "distance_max", conversion=float, maximum=5000)
        if distance_max is not None:
            annonces = [a for a in annonces if dist.get(a.institution_id) is not None
                        and dist[a.institution_id] <= distance_max]
        if request.query_params.get("tri") == "distance":
            annonces.sort(key=lambda a: dist.get(a.institution_id, 1e9))
        ctx = self.get_serializer_context()
        ctx["distances"] = dist
        ctx["positions"] = visibilite.centres(a.institution.commune_code for a in annonces)
        return Response(AnnonceSerializer(annonces, many=True, context=ctx).data)

    def retrieve(self, request, *args, **kwargs):
        annonce = self.get_object()
        ctx = self.get_serializer_context()
        ctx["distances"] = visibilite.distances(self._collectivite(), [annonce.institution])
        ctx["positions"] = visibilite.centres([annonce.institution.commune_code])
        return Response(AnnonceSerializer(annonce, context=ctx).data)

    def _a_nous(self, annonce):
        regard = self._collectivite()
        if annonce.institution_id != regard.id:
            raise PermissionDenied("Cette annonce appartient à une autre collectivité.")
        droits.exiger_agir(self.request, regard)

    def perform_create(self, serializer):
        regard = self._collectivite()
        droits.exiger_agir(self.request, regard)
        annonce = serializer.save(institution=regard, auteur=self.request.user, environment=self._env(),
                                  **self._copie_contact(serializer))
        if self.request.data.get("publier") in (True, "true", "1"):
            annonce.publier()
            annonce.save()
        audit_log(self.request, "CREATION", "PlatexcoAnnonce", objet_id=str(annonce.id),
                  commentaire=f"Annonce Platexco : {annonce.titre}")

    def perform_update(self, serializer):
        self._a_nous(serializer.instance)
        serializer.save(**self._copie_contact(serializer))

    def _copie_contact(self, serializer):
        """Recopie nom, fonction, telephone et e-mail du contact choisi dans l'annuaire."""
        if "contact" not in serializer.validated_data or serializer.validated_data["contact"] is None:
            return {}
        return fiche_contact(serializer.validated_data["contact"], self._collectivite(), self.request)

    def perform_destroy(self, instance):
        self._a_nous(instance)
        if instance.echanges.exists():
            # L'historique garde l'echange ; l'annonce est seulement retiree.
            instance.etat = EtatAnnonce.RETIREE
            instance.save(update_fields=["etat", "modifie_le"])
            return
        instance.delete()

    @action(detail=True, methods=["post"])
    def publier(self, request, pk=None):
        annonce = self.get_object()
        self._a_nous(annonce)
        annonce.publier()
        annonce.save()
        audit_log(request, "MODIFICATION", "PlatexcoAnnonce", objet_id=str(annonce.id),
                  nouvel_etat="PUBLIEE", commentaire=f"Annonce publiee : {annonce.titre}")
        return self.retrieve(request, pk=pk)

    @action(detail=True, methods=["post"])
    def retirer(self, request, pk=None):
        annonce = self.get_object()
        self._a_nous(annonce)
        annonce.etat = EtatAnnonce.RETIREE
        annonce.save(update_fields=["etat", "modifie_le"])
        return self.retrieve(request, pk=pk)

    @action(detail=True, methods=["post"], url_path="photos")
    def ajouter_photo(self, request, pk=None):
        annonce = self.get_object()
        self._a_nous(annonce)
        if annonce.photos.count() >= photos.PHOTOS_PAR_ANNONCE:
            raise ValidationError({"fichier": f"{photos.PHOTOS_PAR_ANNONCE} photos au plus par annonce."})
        fichier = request.FILES.get("fichier")
        if fichier is None:
            raise ValidationError({"fichier": "Aucune photo reçue."})
        photo = PhotoAnnonce(annonce=annonce, ordre=annonce.photos.count())
        photo.fichier.save("photo.jpg", photos.preparer(fichier), save=True)
        return Response({"id": str(photo.id), "url": f"/api/platexco/photos/{photo.id}/"},
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["delete"], url_path=r"photos/(?P<photo_id>[^/.]+)")
    def retirer_photo(self, request, pk=None, photo_id=None):
        annonce = self.get_object()
        self._a_nous(annonce)
        photo = get_object_or_404(PhotoAnnonce, pk=photo_id, annonce=annonce)
        photo.fichier.delete(save=False)
        photo.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["put"])
    def creneaux(self, request, pk=None):
        """Remplace le planning de l'annonce."""
        annonce = self.get_object()
        self._a_nous(annonce)
        serializer = CreneauSerializer(data=request.data, many=True)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            annonce.creneaux.all().delete()
            Creneau.objects.bulk_create([Creneau(annonce=annonce, **c) for c in serializer.validated_data])
        return self.retrieve(request, pk=pk)


class PhotoView(APIView):
    permission_classes = [IsAuthenticated, droits.EstAgentCollectivite]

    def get(self, request, photo_id):
        regard = droits.collectivite_ou_refus(request)
        photo = get_object_or_404(
            PhotoAnnonce.objects.select_related("annonce"), pk=photo_id,
            annonce__environment=get_active_environment(request))
        annonce = photo.annonce
        if annonce.etat != EtatAnnonce.PUBLIEE and annonce.institution_id != regard.id:
            raise Http404
        reponse = FileResponse(photo.fichier.open("rb"), content_type="image/jpeg")
        reponse["Cache-Control"] = "private, max-age=86400"
        return reponse


def fiche_contact(utilisateur, collectivite, request):
    """Ce que l'annonce montre du contact : nom et prenom (pseudonymises en zone de
    demonstration), fonction dans la collectivite, telephone, e-mail."""
    lien = ContactInstitution.objects.filter(institution=collectivite, utilisateur=utilisateur).first()
    return {
        "contact_nom": nom_affichable(utilisateur, request) or "",
        "contact_fonction": (lien.fonction if lien else "") or "",
        "contact_telephone": utilisateur.phone_number or "",
        "contact_email": utilisateur.email or None,
    }


class ContactsView(APIView):
    """L'annuaire de la collectivite, celui d'Assista-Crise (ContactInstitution) : on y choisit
    le contact d'une annonce, ou on y ajoute quelqu'un. Une personne ajoutee ici recoit un compte
    (inactif jusqu'a ce qu'elle l'active) et un e-mail qui l'invite sur les deux plateformes ;
    meme regle que l'invitation dans l'annuaire d'Assista-Crise
    (core.views.ContactInstitutionViewSet.inviter) : on n'invite que chez soi, un compte existant
    n'est jamais recree, un simple utilisateur est promu acteur institutionnel, jamais de
    retrogradation."""
    permission_classes = [IsAuthenticated, droits.EstAgentCollectivite]

    @staticmethod
    def _json(lien, request):
        u = lien.utilisateur
        return {"id": str(u.id), "prenom": u.first_name or "", "nom": u.last_name or "",
                "nom_affiche": nom_affichable(u, request) or u.username,
                "fonction": lien.fonction or "", "telephone": u.phone_number or "",
                "email": u.email or "", "actif": bool(u.is_active)}

    def get(self, request):
        collectivite = droits.collectivite_ou_refus(request)
        liens = (ContactInstitution.objects.filter(institution=collectivite, actif=True)
                 .select_related("utilisateur"))
        vus, contacts = set(), []
        for lien in liens:
            if lien.utilisateur_id not in vus:   # doublons tolérés en base
                vus.add(lien.utilisateur_id)
                contacts.append(self._json(lien, request))
        contacts.sort(key=lambda c: (c["nom"].lower(), c["prenom"].lower()))
        return Response(contacts)

    def post(self, request):
        from core.crypto_fields import blind_index
        from core.institution_attachment import _get_or_create_contact_institution
        from core.models import UserRole
        collectivite = droits.collectivite_ou_refus(request)
        droits.exiger_agir(request, collectivite)
        d = request.data
        prenom = str(d.get("prenom") or "").strip()[:150]
        nom = str(d.get("nom") or "").strip()[:150]
        email = str(d.get("email") or "").strip().lower()[:254]
        fonction = str(d.get("fonction") or "").strip()[:255]
        telephone = str(d.get("telephone") or "").strip()[:30]
        if not prenom or not nom:
            raise ValidationError({"nom": "Le prénom et le nom sont obligatoires."})
        if not email or "@" not in email:
            raise ValidationError({"email": "Une adresse e-mail est nécessaire pour l'inviter."})

        utilisateur = User.objects.filter(email_bidx=blind_index(email)).first()
        nouveau = utilisateur is None
        if nouveau:
            utilisateur = User.objects.create_user(
                username=email, email=email, password=None, first_name=prenom, last_name=nom,
                phone_number=telephone or None, type=UserRole.LOCAL_AUTHORITY,
                institution=collectivite, enabled=False, is_active=False)
        elif utilisateur.type == UserRole.SIMPLE_USER:
            utilisateur.type = UserRole.LOCAL_AUTHORITY
            utilisateur.save(update_fields=["type"])
        lien, cree = _get_or_create_contact_institution(collectivite, utilisateur, fonction or "Membre")
        if not lien.actif:
            lien.actif = True
            lien.save(update_fields=["actif"])
        if not nouveau and not cree:
            # Deja dans l'annuaire : on le rend tel quel, pret a etre choisi.
            return Response(self._json(lien, request))
        courriels.inviter_contact(request, utilisateur, collectivite, nouveau)
        audit_log(request, "ENVOI_EMAIL", "ContactInstitution", objet_id=str(lien.id),
                  commentaire=f"Invitation depuis Platexco dans l'annuaire de {collectivite.nom}")
        return Response(self._json(lien, request), status=status.HTTP_201_CREATED)


class LieuxStockageView(APIView):
    """Les lieux de stockage de la collectivite, ceux de la gestion des stocks d'Assista-Crise
    (core.DepotStock) : on en choisit un pour une annonce, ou on en cree un, qui apparait alors
    aussi dans les stocks d'Assista-Crise. Jamais le stock d'un point de crise."""
    permission_classes = [IsAuthenticated, droits.EstAgentCollectivite]

    @staticmethod
    def _json(lieu):
        return {"id": str(lieu.id), "nom": lieu.nom, "adresse": lieu.adresse or ""}

    @staticmethod
    def _position(donnees):
        """La position de l'adresse choisie dans les suggestions, si elle est fournie et plausible."""
        from django.contrib.gis.geos import Point
        try:
            lat, lon = float(donnees.get("latitude")), float(donnees.get("longitude"))
        except (TypeError, ValueError):
            return None
        return Point(lon, lat, srid=4326) if -90 <= lat <= 90 and -180 <= lon <= 180 else None

    def get(self, request):
        collectivite = droits.collectivite_ou_refus(request)
        lieux = DepotStock.objects.filter(
            institution=collectivite, environment=get_active_environment(request),
            point__isnull=True, actif=True).order_by("nom")
        return Response([self._json(l) for l in lieux])

    def post(self, request):
        collectivite = droits.collectivite_ou_refus(request)
        droits.exiger_agir(request, collectivite)
        env = get_active_environment(request)
        nom = str(request.data.get("nom") or "").strip()[:120]
        if not nom:
            raise ValidationError({"nom": "Donnez un nom au lieu (centre technique, garage…)."})
        if DepotStock.objects.filter(institution=collectivite, environment=env, nom__iexact=nom).exists():
            raise ValidationError({"nom": "Un lieu de stockage porte déjà ce nom : choisissez-le dans la liste."})
        lieu = DepotStock.objects.create(
            institution=collectivite, environment=env, nom=nom,
            adresse=str(request.data.get("adresse") or "").strip()[:300],
            location=self._position(request.data))
        audit_log(request, "CREATION", "DepotStock", objet_id=str(lieu.id),
                  commentaire=f"Lieu de stockage créé depuis Platexco : {lieu.nom}")
        return Response(self._json(lieu), status=status.HTTP_201_CREATED)


class CollectivitesView(APIView):
    """Recherche d'une collectivite partenaire (pour declarer un echange)."""
    permission_classes = [IsAuthenticated, droits.EstAgentCollectivite]

    def get(self, request):
        q = (request.query_params.get("q") or "").strip()
        if len(q) < 2:
            return Response([])
        resultats = []
        for inst in (Institution.objects.filter(environment=get_active_environment(request), nom__icontains=q)
                     .select_related("type").order_by("nom")[:60]):
            if droits.est_collectivite(inst):
                resultats.append({"id": str(inst.id), "nom": inst.nom, "commune_nom": inst.commune_nom,
                                  "departement_code": inst.departement_code})
            if len(resultats) >= 20:
                break
        return Response(resultats)


def _notifier(request, echange, destinataire: Institution, sujet, texte):
    """Previent les referents de l'autre collectivite. Jamais bloquant."""
    try:
        ids = droits.referents(destinataire, echange.environment)
        adresses = [u.email for u in User.objects.filter(pk__in=ids, is_active=True) if u.email]
        if not adresses:
            return
        lien = f"{getattr(settings, 'PLATEXCO_URL', '').rstrip('/')}/echanges"
        sujet, message = f"[Platexco] {sujet}", f"{texte}\n\n{lien}\n"
        from core.models import Environment
        if echange.environment == Environment.DEMO and courriels._connexion_platexco() is not None:
            # Meme garde-fou que send_mail_env_aware : en DEMO, rien ne part vers des tiers.
            adresses, sujet = [request.user.email], f"[DEMO] {sujet}"
        courriels.envoyer(request, destinataire, sujet, message, adresses)
    except Exception:  # pragma: no cover - un email perdu ne defait pas l'echange
        logger.exception("Platexco : notification non envoyee")


class EchangeViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                     viewsets.GenericViewSet):
    serializer_class = EchangeSerializer
    permission_classes = [IsAuthenticated, droits.EstAgentCollectivite]

    def _env(self):
        return get_active_environment(self.request)

    def get_queryset(self):
        regard = droits.collectivite_ou_refus(self.request)
        qs = (Echange.objects.filter(environment=self._env())
              .filter(Q(fournisseur=regard) | Q(beneficiaire=regard))
              .select_related("fournisseur", "beneficiaire", "crise"))
        p = self.request.query_params
        if p.get("etat"):
            qs = qs.filter(etat__in=p["etat"].split(","))
        if p.get("a_valider") == "1":
            qs = qs.filter(etat=EtatEchange.PROPOSE).filter(
                Q(fournisseur=regard, valide_fournisseur_le__isnull=True)
                | Q(beneficiaire=regard, valide_beneficiaire_le__isnull=True))
        return qs

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.request.user.is_authenticated:
            ctx["collectivite"] = droits.collectivite_de(self.request)
        return ctx

    def create(self, request, *args, **kwargs):
        """Declare un echange a partir d'une annonce.

        - La collectivite qui recoit (« je suis interessee ») le propose : elle est beneficiaire.
        - La collectivite de l'annonce peut aussi le declarer, en nommant le beneficiaire.
        La validation de celui qui propose est acquise s'il est referent ; l'autre cote valide."""
        env = self._env()
        regard = droits.collectivite_ou_refus(request)
        droits.exiger_agir(request, regard)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if not data.get("annonce_id"):
            raise ValidationError({"annonce_id": "Un échange part d'une annonce."})
        annonce = get_object_or_404(Annonce, pk=data["annonce_id"], environment=env)
        if annonce.institution_id == regard.id:
            if not data.get("beneficiaire_id"):
                raise ValidationError({"beneficiaire_id": "Indiquez la collectivité qui reçoit."})
            beneficiaire = get_object_or_404(Institution, pk=data["beneficiaire_id"], environment=env)
            if not droits.est_collectivite(beneficiaire):
                raise ValidationError({"beneficiaire_id": "Le bénéficiaire doit être une collectivité."})
            if beneficiaire.id == regard.id:
                raise ValidationError({"beneficiaire_id": "Une collectivité n'échange pas avec elle-même."})
            fournisseur = regard
        else:
            if annonce.etat != EtatAnnonce.PUBLIEE:
                raise ValidationError({"annonce_id": "Cette annonce n'est plus proposée."})
            fournisseur, beneficiaire = annonce.institution, regard
        crise = None
        if data.get("crise_id"):
            crise = get_object_or_404(Crisis, pk=data["crise_id"], environment=env)
        if annonce.type == TypeAnnonce.ECHANGE and not data.get("contrepartie"):
            raise ValidationError({"contrepartie": "Pour un échange, dites ce qui est donné en retour."})
        maintenant = timezone.now()
        referent = droits.est_referent(request.user, regard, env)
        echange = Echange.objects.create(
            environment=env, annonce=annonce, fournisseur=fournisseur, beneficiaire=beneficiaire,
            titre=annonce.titre, type=annonce.type, nature=annonce.nature, categorie=annonce.categorie,
            etoiles=data.get("etoiles") or annonce.etoiles,
            contrepartie=data.get("contrepartie", "") if annonce.type == TypeAnnonce.ECHANGE else "",
            etoiles_contrepartie=data.get("etoiles_contrepartie", 0) if annonce.type == TypeAnnonce.ECHANGE else 0,
            debut=data.get("debut"), fin=data.get("fin"), message=data.get("message", ""),
            crise=crise, propose_par=request.user,
        )
        cote = "fournisseur" if regard.id == fournisseur.id else "beneficiaire"
        if referent:
            setattr(echange, f"valide_{cote}_par", request.user)
            setattr(echange, f"valide_{cote}_le", maintenant)
            echange.save()
        audit_log(request, "CREATION", "PlatexcoEchange", objet_id=str(echange.id), crise=crise,
                  commentaire=f"Echange Platexco propose : {echange.titre} ({fournisseur.nom} -> {beneficiaire.nom})")
        autre = beneficiaire if cote == "fournisseur" else fournisseur
        _notifier(request, echange, autre, f"Échange à valider : {echange.titre}",
                  f"{regard.nom} propose un échange sur Platexco : « {echange.titre} » "
                  f"({echange.get_type_display().lower()}, {echange.etoiles} étoile(s)).\n"
                  f"Il ne comptera qu'une fois validé par vos deux collectivités.")
        return Response(self.get_serializer(echange).data, status=status.HTTP_201_CREATED)

    def _ma_place(self, echange):
        regard = droits.collectivite_ou_refus(self.request)
        droits.exiger_agir(self.request, regard)
        return regard, ("fournisseur" if echange.fournisseur_id == regard.id else "beneficiaire")

    @action(detail=True, methods=["post"])
    def valider(self, request, pk=None):
        env = self._env()
        with transaction.atomic():
            echange = self.get_queryset().select_for_update(of=("self",)).get(pk=self.get_object().pk)
            regard, cote = self._ma_place(echange)
            if echange.etat != EtatEchange.PROPOSE:
                raise ValidationError({"etat": f"Cet échange est déjà {echange.get_etat_display().lower()}."})
            if not droits.est_referent(request.user, regard, env):
                raise PermissionDenied("Seul un référent Platexco de votre collectivité valide un échange.")
            if getattr(echange, f"valide_{cote}_le"):
                raise ValidationError({"etat": "Votre collectivité a déjà validé cet échange."})
            maintenant = timezone.now()
            setattr(echange, f"valide_{cote}_par", request.user)
            setattr(echange, f"valide_{cote}_le", maintenant)
            if echange.valide_fournisseur_le and echange.valide_beneficiaire_le:
                echange.etat = EtatEchange.VALIDE
                echange.date_effet = echange.debut or timezone.localdate(maintenant)
            echange.save()
        audit_log(request, "VERIFICATION", "PlatexcoEchange", objet_id=str(echange.id), crise=echange.crise,
                  nouvel_etat=echange.etat, commentaire=f"Echange Platexco valide par {regard.nom} : {echange.titre}")
        if echange.etat == EtatEchange.VALIDE:
            autre = echange.beneficiaire if cote == "fournisseur" else echange.fournisseur
            _notifier(request, echange, autre, f"Échange validé : {echange.titre}",
                      f"{regard.nom} a validé l'échange « {echange.titre} ». Il entre dans vos récapitulatifs.")
        return Response(self.get_serializer(echange).data)

    def _clore(self, request, etat):
        echange = self.get_object()
        regard, cote = self._ma_place(echange)
        if echange.etat != EtatEchange.PROPOSE:
            raise ValidationError({"etat": "Seul un échange en attente peut être refusé ou annulé."})
        if etat == EtatEchange.ANNULE and echange.propose_par_id != request.user.id \
                and not droits.est_referent(request.user, regard, echange.environment):
            raise PermissionDenied("Seul l'auteur de la proposition ou un référent l'annule.")
        if etat == EtatEchange.REFUSE and not droits.est_referent(request.user, regard, echange.environment):
            raise PermissionDenied("Seul un référent Platexco de votre collectivité refuse un échange.")
        echange.etat = etat
        echange.motif = (request.data.get("motif") or "").strip()[:500]
        echange.clos_par = request.user
        echange.save()
        audit_log(request, "MODIFICATION", "PlatexcoEchange", objet_id=str(echange.id),
                  nouvel_etat=etat, commentaire=f"Echange Platexco {echange.get_etat_display().lower()} par {regard.nom}")
        return Response(self.get_serializer(echange).data)

    @action(detail=True, methods=["post"])
    def refuser(self, request, pk=None):
        return self._clore(request, EtatEchange.REFUSE)

    @action(detail=True, methods=["post"])
    def annuler(self, request, pk=None):
        return self._clore(request, EtatEchange.ANNULE)

    @action(detail=True, methods=["get"])
    def document(self, request, pk=None):
        """Convention de pret, convention de mise a disposition ou bon de remise, pre-remplis."""
        echange = self.get_object()
        nom, contenu = documents.document_echange(echange)
        audit_log(request, "TELECHARGEMENT", "PlatexcoEchange", objet_id=str(echange.id),
                  commentaire=f"Document Platexco : {nom}")
        reponse = HttpResponse(contenu, content_type="application/pdf")
        reponse["Content-Disposition"] = f'attachment; filename="{nom}"'
        return reponse


class ReferentsView(APIView):
    permission_classes = [IsAuthenticated, droits.EstAgentCollectivite]

    def _liste(self, request, institution):
        from core.models import ContactInstitution
        env = get_active_environment(request)
        designes = set(Referent.objects.filter(institution=institution, environment=env)
                       .values_list("utilisateur_id", flat=True))
        effectifs = set(droits.referents(institution, env))
        membres = (ContactInstitution.objects.filter(institution=institution, actif=True)
                   .select_related("utilisateur"))
        return Response({
            "par_defaut": not designes,
            "membres": [{"id": str(c.utilisateur_id), "nom": nom_affichable(c.utilisateur, request),
                         "contact_principal": c.contact_principal,
                         "referent": c.utilisateur_id in effectifs,
                         "designe": c.utilisateur_id in designes} for c in membres],
        })

    def get(self, request):
        return self._liste(request, droits.collectivite_ou_refus(request))

    def post(self, request):
        """{"utilisateur": id, "referent": true|false}"""
        institution = droits.collectivite_ou_refus(request)
        if not droits.peut_designer(request, institution):
            raise PermissionDenied("Seul le contact principal de la collectivité désigne les référents.")
        utilisateur = get_object_or_404(User, pk=request.data.get("utilisateur"))
        if not droits.est_membre(utilisateur, institution):
            raise ValidationError({"utilisateur": "Cette personne n'est pas rattachée à la collectivité."})
        env = get_active_environment(request)
        if request.data.get("referent") in (True, "true", "1"):
            Referent.objects.get_or_create(institution=institution, utilisateur=utilisateur, environment=env,
                                           defaults={"designe_par": request.user})
        else:
            Referent.objects.filter(institution=institution, utilisateur=utilisateur, environment=env).delete()
        audit_log(request, "MODIFICATION", "PlatexcoReferent",
                  objet_id=str(utilisateur.id), commentaire=f"Referents Platexco de {institution.nom} modifies")
        return self._liste(request, institution)


def _periode(request):
    annee_defaut, periode_defaut = compteurs.periode_courante(timezone.localdate())
    try:
        annee = int(request.query_params.get("annee", annee_defaut))
    except ValueError:
        raise ValidationError({"annee": "Année invalide."})
    return annee, request.query_params.get("periode", periode_defaut)


class RecapView(APIView):
    permission_classes = [IsAuthenticated, droits.EstAgentCollectivite]

    def get(self, request):
        institution = droits.collectivite_ou_refus(request)
        annee, periode = _periode(request)
        return Response(compteurs.recap(institution, get_active_environment(request), annee, periode))


class RecapPdfView(APIView):
    permission_classes = [IsAuthenticated, droits.EstAgentCollectivite]

    def get(self, request):
        institution = droits.collectivite_ou_refus(request)
        annee, periode = _periode(request)
        donnees = compteurs.recap(institution, get_active_environment(request), annee, periode)
        contenu = documents.recap_pdf(donnees)
        audit_log(request, "EXPORT", "PlatexcoRecap", commentaire=f"Recapitulatif Platexco {donnees['libelle']}")
        reponse = HttpResponse(contenu, content_type="application/pdf")
        reponse["Content-Disposition"] = f'attachment; filename="platexco-{annee}-{periode}.pdf"'
        return reponse


class ReseauView(APIView):
    """Ce qui circule dans le departement : volumes, jamais de collectivite classee."""
    permission_classes = [IsAuthenticated, droits.EstAgentCollectivite]

    def get(self, request):
        institution = droits.collectivite_ou_refus(request)
        if not institution.departement_code:
            return Response({"departement": None})
        annee, periode = _periode(request)
        return Response(compteurs.recap_reseau(
            institution.departement_code, get_active_environment(request), annee, periode))


class EntraideCriseView(APIView):
    """Pour Assista-Crise : le materiel que les collectivites autour de la crise pretent ou
    donnent sur Platexco. La reserve d'entraide des voisins, en lecture."""
    permission_classes = [IsAuthenticated, IsInstitutionalActor]

    def get(self, request):
        env = get_active_environment(request)
        crise = get_object_or_404(Crisis, pk=request.query_params.get("crise"), environment=env)
        departements = list(crise.zone_departements or [])
        rayon = float(crise.radius or 10) + visibilite.rayon_limitrophe_km()
        centre = (crise.location.y, crise.location.x) if crise.location else None
        condition = Q(institution__departement_code__in=departements) if departements else Q(pk__in=[])
        # Les communes de la crise elles-memes (12/12/2026) : une crise declaree commune par commune
        # peut en compter hors du rayon autour de son centre, et leur materiel est le premier a demander.
        communes_crise = [c for c in (crise.zone_communes or []) if c]
        if communes_crise:
            condition |= Q(institution__commune_code__in=communes_crise)
        proches = visibilite.communes_proches(centre, rayon)
        if proches:
            condition |= Q(institution__commune_code__in=proches)
        annonces = list(Annonce.objects.filter(environment=env, etat=EtatAnnonce.PUBLIEE,
                                               type__in=[TypeAnnonce.PRET, TypeAnnonce.DON])
                        .filter(condition).select_related("institution", "lieu_stockage")
                        .prefetch_related("photos", "creneaux")[:300])
        connus = visibilite.centres(a.institution.commune_code for a in annonces)
        dist = {a.institution_id: round(visibilite.distance_km(centre, connus[a.institution.commune_code]), 1)
                for a in annonces if centre and a.institution.commune_code in connus}
        # Le materiel declare mobilisable en crise d'abord, puis le plus proche.
        annonces.sort(key=lambda a: (not a.mobilisable_crise, dist.get(a.institution_id, 1e9)))
        return Response(AnnonceSerializer(annonces, many=True, context={"distances": dist, "positions": connus, "request": request}).data)
