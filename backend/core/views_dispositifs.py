"""Modèles de dispositif, véhicules et prévision : les vues (16/12/2026).

Tout est propre à une institution. Lire : ses membres. Écrire et prévoir : ceux qui pilotent
toute l'institution (le bureau d'une association ; les agents et élus d'une mairie), la même
règle que les campagnes de disponibilité (`campagnes_disponibilite._pilote_toute_l_institution`).

Les compositions (équipage d'un véhicule, postes d'un dispositif) s'écrivent d'un bloc avec
leur parent : l'écran envoie la liste entière, et elle remplace l'ancienne. Une composition se
lit et se corrige comme un tout ; des appels ligne par ligne laisseraient des états à moitié
saisis.
"""
import datetime

from django.db import transaction
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from .models import (
    BesoinPoste, ContactInstitution, EquipageVehicule, IndisponibiliteVehicule,
    Manifestation, ModeleDispositif, ModeleVehicule, PointType, PosteDispositif, Qualification,
    UserRole, Vehicule, VehiculePoste,
)
from .permissions import get_active_environment


# ── Qui ─────────────────────────────────────────────────────────────────────────────────────

def peut_gerer(utilisateur, institution) -> bool:
    from .campagnes_disponibilite import _pilote_toute_l_institution
    if getattr(utilisateur, "type", None) == UserRole.ADMINISTRATOR:
        return True
    return _pilote_toute_l_institution(utilisateur, institution)


def institutions_lisibles(utilisateur):
    if getattr(utilisateur, "type", None) == UserRole.ADMINISTRATOR:
        return None   # toutes
    return set(ContactInstitution.objects.filter(utilisateur=utilisateur, actif=True)
               .values_list("institution_id", flat=True))


class _ParInstitution(viewsets.ModelViewSet):
    """Filtre `?institution=`, lecture par les membres, écriture par ceux qui pilotent."""

    permission_classes = [permissions.IsAuthenticated]
    modele = None

    def get_queryset(self):
        qs = self.modele.objects.filter(environment=get_active_environment(self.request))
        lisibles = institutions_lisibles(self.request.user)
        if lisibles is not None:
            qs = qs.filter(institution_id__in=lisibles)
        institution = self.request.query_params.get("institution")
        if institution:
            qs = qs.filter(institution_id=institution)
        return qs.select_related("institution")

    def _controler(self, institution):
        if not peut_gerer(self.request.user, institution):
            raise PermissionDenied("Réservé à ceux qui pilotent l'institution (le bureau d'une association).")

    def perform_create(self, serializer):
        self._controler(serializer.validated_data["institution"])
        serializer.save(environment=get_active_environment(self.request))

    def perform_update(self, serializer):
        self._controler(serializer.instance.institution)
        serializer.save()

    def perform_destroy(self, instance):
        self._controler(instance.institution)
        instance.delete()


def _qualifications(ids):
    ids = [str(i) for i in (ids or [])]
    trouvees = list(Qualification.objects.filter(id__in=ids))
    if len(trouvees) != len(set(ids)):
        raise ValidationError({"qualifications": "Titre inconnu."})
    return trouvees


def _nombre(valeur, maximum, champ="nombre"):
    try:
        n = int(valeur if valeur is not None else 1)
    except (TypeError, ValueError):
        raise ValidationError({champ: "Nombre entier attendu."})
    if not 1 <= n <= maximum:
        raise ValidationError({champ: f"Entre 1 et {maximum}."})
    return n


def _role(ligne):
    role = str(ligne.get("role") or "").strip()[:80]
    if not role:
        raise ValidationError({"role": "Nommez le rôle (« Conducteur », « Équipier »…)."})
    return role


def _titres(objet):
    return [{"id": str(q.id), "nom": q.nom} for q in objet.qualifications.all()]


# ── Modèles de véhicule ─────────────────────────────────────────────────────────────────────

class ModeleVehiculeSerializer(serializers.ModelSerializer):
    equipage = serializers.ListField(child=serializers.DictField(), required=False, write_only=True)
    equipage_detail = serializers.SerializerMethodField()
    vehicules = serializers.SerializerMethodField()

    class Meta:
        model = ModeleVehicule
        fields = ["id", "institution", "nom", "places", "caracteristiques", "description", "actif",
                  "equipage", "equipage_detail", "vehicules"]

    def get_equipage_detail(self, obj):
        return [{"id": str(r.id), "role": r.role, "nombre": r.nombre, "qualifications": _titres(r)}
                for r in obj.equipage.prefetch_related("qualifications")]

    def get_vehicules(self, obj):
        return obj.vehicules.filter(actif=True).count()

    def validate_nom(self, valeur):
        valeur = (valeur or "").strip()
        if not valeur:
            raise ValidationError("Nommez le modèle (« VPSP », « VL de liaison »…).")
        return valeur

    def validate_caracteristiques(self, valeur):
        if not isinstance(valeur, list):
            raise ValidationError("Liste attendue.")
        return [str(v).strip()[:40] for v in valeur if str(v).strip()][:20]

    def validate_institution(self, valeur):
        if self.instance is not None and valeur != self.instance.institution:
            raise ValidationError("Un modèle ne change pas d'institution.")
        return valeur

    @transaction.atomic
    def _ecrire_equipage(self, modele, lignes):
        if lignes is None:
            return
        modele.equipage.all().delete()
        for ordre, ligne in enumerate(lignes):
            role = EquipageVehicule.objects.create(
                modele=modele, role=_role(ligne), nombre=_nombre(ligne.get("nombre"), 50), ordre=ordre)
            role.qualifications.set(_qualifications(ligne.get("qualifications")))

    def create(self, data):
        lignes = data.pop("equipage", None)
        modele = super().create(data)
        self._ecrire_equipage(modele, lignes)
        return modele

    def update(self, instance, data):
        lignes = data.pop("equipage", None)
        modele = super().update(instance, data)
        self._ecrire_equipage(modele, lignes)
        return modele


class ModeleVehiculeViewSet(_ParInstitution):
    serializer_class = ModeleVehiculeSerializer
    modele = ModeleVehicule

    def perform_destroy(self, instance):
        self._controler(instance.institution)
        if instance.vehicules.exists():
            # Les véhicules et les dispositifs y renvoient : on le retire, on ne l'efface pas.
            instance.actif = False
            instance.save(update_fields=["actif"])
            return
        if VehiculePoste.objects.filter(modele=instance).exists():
            raise ValidationError({"error": "Ce modèle sert dans un dispositif : retirez-le d'abord du dispositif."})
        instance.delete()


# ── Le parc ─────────────────────────────────────────────────────────────────────────────────

class IndisponibiliteSerializer(serializers.ModelSerializer):
    motif_libelle = serializers.CharField(source="get_motif_display", read_only=True)

    class Meta:
        model = IndisponibiliteVehicule
        fields = ["id", "debut", "fin", "motif", "motif_libelle", "commentaire", "mobilisation"]
        read_only_fields = ["mobilisation"]


class VehiculeSerializer(serializers.ModelSerializer):
    modele_nom = serializers.CharField(source="modele.nom", read_only=True)
    etat = serializers.SerializerMethodField()
    indisponibilites = serializers.SerializerMethodField()

    class Meta:
        model = Vehicule
        fields = ["id", "institution", "modele", "modele_nom", "indicatif", "immatriculation", "remarque",
                  "actif", "etat", "indisponibilites"]

    def validate(self, data):
        institution = data.get("institution") or getattr(self.instance, "institution", None)
        modele = data.get("modele") or getattr(self.instance, "modele", None)
        if self.instance is not None and "institution" in data and data["institution"] != self.instance.institution:
            raise ValidationError({"institution": "Un véhicule ne change pas d'institution."})
        if modele is not None and institution is not None and modele.institution_id != institution.id:
            raise ValidationError({"modele": "Choisissez un modèle de cette institution."})
        if "indicatif" in data and not (data["indicatif"] or "").strip():
            raise ValidationError({"indicatif": "Donnez un nom d'usage (« VPSP 2 »)."})
        return data

    def _en_cours(self, obj):
        from django.utils import timezone
        maintenant = timezone.now()
        for i in obj.indisponibilites.all():
            if i.debut <= maintenant and (i.fin is None or i.fin > maintenant):
                return i
        return None

    def get_etat(self, obj):
        en_cours = self._en_cours(obj)
        if not obj.actif:
            return {"code": "RETIRE", "libelle": "Retiré du parc"}
        if en_cours is None:
            return {"code": "DISPONIBLE", "libelle": "Disponible"}
        return {"code": en_cours.motif, "libelle": en_cours.get_motif_display(), "jusqu_au": en_cours.fin}

    def get_indisponibilites(self, obj):
        from django.utils import timezone
        a_venir = [i for i in obj.indisponibilites.all() if i.fin is None or i.fin > timezone.now()]
        return IndisponibiliteSerializer(a_venir, many=True).data


class VehiculeViewSet(_ParInstitution):
    serializer_class = VehiculeSerializer
    modele = Vehicule

    def get_queryset(self):
        return super().get_queryset().select_related("modele").prefetch_related("indisponibilites")

    def perform_destroy(self, instance):
        self._controler(instance.institution)
        if instance.mobilisations.exists():
            instance.actif = False
            instance.save(update_fields=["actif"])
            return
        instance.delete()

    @action(detail=True, methods=["post"], url_path="indisponibilites")
    def ajouter_indisponibilite(self, request, pk=None):
        vehicule = self.get_object()
        self._controler(vehicule.institution)
        serializer = IndisponibiliteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        debut, fin = serializer.validated_data["debut"], serializer.validated_data.get("fin")
        if fin is not None and fin <= debut:
            raise ValidationError({"fin": "La fin doit suivre le début."})
        serializer.save(vehicule=vehicule, cree_par=request.user, environment=vehicule.environment)
        return Response(VehiculeSerializer(Vehicule.objects.prefetch_related("indisponibilites").get(pk=vehicule.pk)).data)

    @action(detail=True, methods=["delete"], url_path=r"indisponibilites/(?P<indispo>[^/.]+)")
    def retirer_indisponibilite(self, request, pk=None, indispo=None):
        vehicule = self.get_object()
        self._controler(vehicule.institution)
        ligne = vehicule.indisponibilites.filter(pk=indispo).first()
        if ligne is None:
            raise ValidationError({"error": "Indisponibilité introuvable."})
        if ligne.mobilisation_id:
            raise ValidationError({"error": "Le véhicule est engagé sur une mobilisation : il se libère au retour de l'équipe."})
        ligne.delete()
        return Response(VehiculeSerializer(Vehicule.objects.prefetch_related("indisponibilites").get(pk=vehicule.pk)).data)


# ── Modèles de dispositif ───────────────────────────────────────────────────────────────────

class ModeleDispositifSerializer(serializers.ModelSerializer):
    postes = serializers.ListField(child=serializers.DictField(), required=False, write_only=True)
    postes_detail = serializers.SerializerMethodField()
    resume = serializers.SerializerMethodField()

    class Meta:
        model = ModeleDispositif
        fields = ["id", "institution", "nom", "description", "h24", "heure_ouverture", "heure_fermeture",
                  "duree_minimale_heures", "actif", "postes", "postes_detail", "resume"]

    def get_postes_detail(self, obj):
        return [{
            "id": str(p.id), "nom": p.nom, "multiplicateur": p.multiplicateur,
            "type_point": p.type_point_id, "type_point_nom": getattr(p.type_point, "libelle", None),
            "besoins": [{"id": str(b.id), "role": b.role, "nombre": b.nombre, "qualifications": _titres(b)}
                        for b in p.besoins.all()],
            "vehicules": [{"id": str(v.id), "modele": str(v.modele_id), "modele_nom": v.modele.nom, "nombre": v.nombre}
                          for v in p.vehicules.all()],
        } for p in obj.postes.select_related("type_point").prefetch_related(
            "besoins__qualifications", "vehicules__modele")]

    def get_resume(self, obj):
        from .prevision_dispositifs import besoins
        groupes, vehicules = besoins(obj)
        return {"personnes": sum(g["nombre"] for g in groupes.values()),
                "vehicules": [{"modele": v["modele"].nom, "nombre": v["nombre"]} for v in vehicules.values()]}

    def validate(self, data):
        h24 = data.get("h24", getattr(self.instance, "h24", True))
        ouverture = data.get("heure_ouverture", getattr(self.instance, "heure_ouverture", None))
        fermeture = data.get("heure_fermeture", getattr(self.instance, "heure_fermeture", None))
        if not h24 and (ouverture is None or fermeture is None):
            raise ValidationError({"heure_ouverture": "Hors H24, indiquez l'heure d'ouverture et de fermeture."})
        if not h24 and ouverture == fermeture:
            raise ValidationError({"heure_fermeture": "L'ouverture et la fermeture sont identiques : choisissez H24."})
        if self.instance is not None and "institution" in data and data["institution"] != self.instance.institution:
            raise ValidationError({"institution": "Un modèle ne change pas d'institution."})
        if not (data.get("nom", getattr(self.instance, "nom", "")) or "").strip():
            raise ValidationError({"nom": "Nommez le dispositif."})
        return data

    @transaction.atomic
    def _ecrire_postes(self, dispositif, postes):
        if postes is None:
            return
        dispositif.postes.all().delete()
        for ordre, p in enumerate(postes):
            nom = str(p.get("nom") or "").strip()[:120]
            if not nom:
                raise ValidationError({"postes": "Nommez chaque poste (« Binôme de secours »)."})
            type_point = None
            if p.get("type_point"):
                type_point = PointType.objects.filter(pk=p["type_point"]).first()
                if type_point is None:
                    raise ValidationError({"postes": "Type de point inconnu."})
            poste = PosteDispositif.objects.create(
                dispositif=dispositif, nom=nom, type_point=type_point,
                multiplicateur=_nombre(p.get("multiplicateur"), 100, "multiplicateur"), ordre=ordre)
            for o, b in enumerate(p.get("besoins") or []):
                besoin = BesoinPoste.objects.create(poste=poste, role=_role(b), nombre=_nombre(b.get("nombre"), 50), ordre=o)
                besoin.qualifications.set(_qualifications(b.get("qualifications")))
            for v in p.get("vehicules") or []:
                modele = ModeleVehicule.objects.filter(pk=v.get("modele"), institution=dispositif.institution).first()
                if modele is None:
                    raise ValidationError({"postes": "Choisissez un modèle de véhicule de l'institution."})
                VehiculePoste.objects.create(poste=poste, modele=modele, nombre=_nombre(v.get("nombre"), 20))
            if not poste.besoins.exists() and not poste.vehicules.exists():
                raise ValidationError({"postes": f"Le poste « {nom} » n'a ni personnel ni véhicule."})

    def create(self, data):
        postes = data.pop("postes", None)
        dispositif = super().create(data)
        self._ecrire_postes(dispositif, postes)
        return dispositif

    def update(self, instance, data):
        postes = data.pop("postes", None)
        dispositif = super().update(instance, data)
        self._ecrire_postes(dispositif, postes)
        return dispositif


def _date(valeur, champ):
    try:
        return datetime.date.fromisoformat(str(valeur))
    except (TypeError, ValueError):
        raise ValidationError({champ: "Date attendue (AAAA-MM-JJ)."})


def _heure(valeur, champ):
    if not valeur:
        return None
    try:
        return datetime.time.fromisoformat(str(valeur))
    except ValueError:
        raise ValidationError({champ: "Heure attendue (HH:MM)."})


class ModeleDispositifViewSet(_ParInstitution):
    serializer_class = ModeleDispositifSerializer
    modele = ModeleDispositif

    def perform_create(self, serializer):
        self._controler(serializer.validated_data["institution"])
        with transaction.atomic():
            serializer.save(environment=get_active_environment(self.request))

    def perform_update(self, serializer):
        self._controler(serializer.instance.institution)
        with transaction.atomic():
            serializer.save()

    @action(detail=False, methods=["get"])
    def institutions(self, request):
        """Les institutions dont l'utilisateur tient les modèles : le sélecteur de l'écran."""
        from .models import Institution
        lisibles = institutions_lisibles(request.user)
        qs = Institution.objects.all() if lisibles is None else Institution.objects.filter(id__in=lisibles)
        if lisibles is None:
            qs = qs.filter(id__in=ContactInstitution.objects.filter(utilisateur=request.user, actif=True)
                           .values_list("institution_id", flat=True))
        return Response([{"id": str(i.id), "nom": i.nom, "peut_gerer": peut_gerer(request.user, i)}
                         for i in qs.order_by("nom")])

    @action(detail=True, methods=["get"])
    def prevision(self, request, pk=None):
        """`?debut=&fin=` (et `heure_ouverture`, `heure_fermeture`, `h24` pour changer la
        plage), ou `?manifestation=`."""
        from .prevision_dispositifs import ErreurPrevision, prevoir

        dispositif = self.get_object()
        self._controler(dispositif.institution)
        p = request.query_params
        periode = {}
        if p.get("manifestation"):
            manifestation = Manifestation.objects.filter(
                pk=p["manifestation"], institution=dispositif.institution).first()
            if manifestation is None:
                raise ValidationError({"manifestation": "Manifestation introuvable pour cette institution."})
            periode["manifestation"] = manifestation
        else:
            periode["debut"] = _date(p.get("debut"), "debut")
            periode["fin"] = _date(p.get("fin") or p.get("debut"), "fin")
            periode["heure_ouverture"] = _heure(p.get("heure_ouverture"), "heure_ouverture")
            periode["heure_fermeture"] = _heure(p.get("heure_fermeture"), "heure_fermeture")
            if p.get("h24") in ("true", "false"):
                periode["h24"] = p["h24"] == "true"
        try:
            return Response(prevoir(dispositif, get_active_environment(request), **periode))
        except ErreurPrevision as erreur:
            raise ValidationError({"error": str(erreur)})

