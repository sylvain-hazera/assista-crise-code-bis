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
from django.utils import timezone
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from .models import (
    ArticleStock, BesoinPoste, ContactInstitution, DepotStock, EquipageVehicule, IndisponibiliteVehicule,
    MaterielCatalogueCategorie, PlanEntretien, TypeMouvementStock,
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


def _nom_depot(vehicule) -> str:
    return f"Véhicule {vehicule.indicatif}"[:120]


def _reference_libre(vehicule, designation) -> str:
    """Une référence unique dans l'institution, tirée de la désignation (« TROUSSE-SECOURS »)."""
    import unicodedata, re
    base = unicodedata.normalize("NFKD", designation).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "-", base).strip("-").upper()[:50] or "ARTICLE"
    pris = set(ArticleStock.objects.filter(institution=vehicule.institution, environment=vehicule.environment,
                                           reference__startswith=base).values_list("reference", flat=True))
    reference, n = base, 2
    while reference in pris:
        reference, n = f"{base}-{n}", n + 1
    return reference


def _controle(c) -> dict:
    return {
        "id": str(c.id), "date": c.date, "signe_nom": c.signe_nom, "kilometrage": c.kilometrage, "conforme": c.conforme,
        "commentaire": c.commentaire, "version": c.checklist.version, "moment": c.moment, "section": c.section,
        "reponses": [{"point": r.point.libelle, "section": r.point.section, "resultat": r.resultat,
                      "resultat_libelle": r.get_resultat_display(), "quantite": r.quantite, "commentaire": r.commentaire,
                      "photo": r.photo.url if r.photo else None, "scelle": r.scelle, "peremption": r.peremption}
                     for r in c.reponses.all()],
    }


def _anomalie(a) -> dict:
    return {
        "id": str(a.id), "libelle": a.libelle, "gravite": a.gravite, "gravite_libelle": a.get_gravite_display(),
        "zone": a.zone, "zone_libelle": a.get_zone_display() if a.zone else "", "photo": a.photo.url if a.photo else None,
        "statut": a.statut, "statut_libelle": a.get_statut_display(), "date": a.date_signalement,
        "signalee_par": a.signalee_par.get_full_name() if a.signalee_par_id else "",
        "garage": a.garage, "cout": a.cout, "resolution": a.resolution, "resolue_le": a.resolue_le,
        "controle": str(a.controle_id) if a.controle_id else None,
    }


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

    def _controler_la_modification(self, serializer):
        """Modifier demande de piloter l'institution de l'objet ; le déplacer vers une autre
        demande de piloter aussi celle qui le reçoit."""
        self._controler(serializer.instance.institution)
        cible = serializer.validated_data.get("institution")
        if cible is not None and cible.pk != serializer.instance.institution_id:
            self._controler(cible)

    def perform_update(self, serializer):
        self._controler_la_modification(serializer)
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
    checklist = serializers.SerializerMethodField()

    def get_checklist(self, obj):
        from .parc_vehicules import checklist_en_vigueur
        c = checklist_en_vigueur(obj)
        return {"version": c.version, "points": c.points.count()} if c else None

    class Meta:
        model = ModeleVehicule
        fields = ["id", "institution", "genre", "nom", "places", "caracteristiques", "description", "actif",
                  "equipage", "equipage_detail", "vehicules", "checklist"]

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

    @action(detail=True, methods=["get", "post", "delete"], url_path="rangements")
    def rangements(self, request, pk=None):
        """Les photos de rangement de référence, une par section (16/12/2026). POST multipart
        `{section, photo}` (remplace) ; DELETE `?section=`."""
        from .models import PhotoRangement
        from .validators import validate_image_file
        modele = self.get_object()
        if request.method != "GET":
            self._controler(modele.institution)
            section = ((request.data.get("section") if request.method == "POST" else request.query_params.get("section")) or "").strip()
            if not section:
                raise ValidationError({"error": "Pour quelle section ?"})
            if request.method == "DELETE":
                PhotoRangement.objects.filter(modele=modele, section=section).delete()
            else:
                photo = request.FILES.get("photo")
                if photo is None:
                    raise ValidationError({"error": "Joignez la photo."})
                try:
                    validate_image_file(photo)
                except Exception as e:
                    raise ValidationError({"error": str(getattr(e, "message", e))})
                PhotoRangement.objects.update_or_create(modele=modele, section=section[:80],
                                                        defaults={"photo": photo, "environment": modele.environment})
        return Response({r.section: r.photo.url for r in PhotoRangement.objects.filter(modele=modele) if r.photo})

    @action(detail=True, methods=["get", "post"], url_path="checklist")
    def checklist(self, request, pk=None):
        """GET : la liste en vigueur et l'historique des versions. POST `{points: [...]}` : une
        nouvelle version (l'ancienne reste, pour relire les contrôles passés)."""
        from .parc_vehicules import ErreurParc, checklist_en_vigueur, enregistrer_checklist
        modele = self.get_object()
        if request.method == "POST":
            self._controler(modele.institution)
            try:
                enregistrer_checklist(modele, request.data.get("points") or [], par=request.user)
            except ErreurParc as e:
                raise ValidationError({"error": str(e)})
        courante = checklist_en_vigueur(modele)
        return Response({
            "modele": str(modele.id),
            "version": courante.version if courante else None,
            "points": [{"id": str(p.id), "section": p.section, "libelle": p.libelle, "type": p.type,
                        "article": str(p.article_id) if p.article_id else None,
                        "article_nom": p.article.designation if p.article_id else None,
                        "quantite_attendue": p.quantite_attendue, "bloquant": p.bloquant}
                       for p in (courante.points.select_related("article") if courante else [])],
            "versions": [{"version": c.version, "date": c.date_creation, "actif": c.actif,
                          "par": c.cree_par.get_full_name() if c.cree_par_id else "", "controles": c.controles.count()}
                         for c in modele.checklists.select_related("cree_par").order_by("-version")],
            "articles": [{"id": str(a.id), "designation": a.designation, "unite": a.unite}
                         for a in ArticleStock.objects.filter(institution=modele.institution, environment=modele.environment,
                                                              actif=True).order_by("designation")],
        }, status=201 if request.method == "POST" else 200)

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
    genre = serializers.CharField(source="modele.genre", read_only=True)
    etat = serializers.SerializerMethodField()
    indisponibilites = serializers.SerializerMethodField()

    class Meta:
        model = Vehicule
        fields = ["id", "institution", "modele", "modele_nom", "genre", "indicatif", "immatriculation", "remarque",
                  "marque", "modele_constructeur", "carburant", "date_mise_en_circulation", "kilometrage",
                  "echeance_controle_technique", "echeance_assurance", "alertes", "materiel_a_bord",
                  "base", "base_nom", "dernier_controle", "anomalies_ouvertes", "entretien",
                  "actif", "etat", "indisponibilites"]
        read_only_fields = ["alertes", "materiel_a_bord", "dernier_controle", "anomalies_ouvertes", "entretien"]

    base_nom = serializers.CharField(source="base.nom", read_only=True, default=None)
    dernier_controle = serializers.SerializerMethodField()
    anomalies_ouvertes = serializers.SerializerMethodField()
    entretien = serializers.SerializerMethodField()

    def get_dernier_controle(self, obj):
        c = obj.controles.order_by("-date").first()
        return {"date": c.date, "conforme": c.conforme, "signe_nom": c.signe_nom} if c else None

    def get_anomalies_ouvertes(self, obj):
        from .models import GraviteAnomalie, StatutAnomalie
        ouvertes = obj.anomalies.exclude(statut=StatutAnomalie.RESOLUE)
        return {"total": ouvertes.count(), "bloquantes": ouvertes.filter(gravite=GraviteAnomalie.BLOQUANTE).count()}

    def get_entretien(self, obj):
        """Le pire état des plans d'entretien : « du », « proche », « a_jour » ou None."""
        from .parc_vehicules import echeance
        etats = [echeance(p)["etat"] for p in obj.plans_entretien.filter(actif=True)]
        for etat in ("du", "proche", "a_jour"):
            if etat in etats:
                return etat
        return None

    alertes = serializers.SerializerMethodField()
    materiel_a_bord = serializers.SerializerMethodField()

    def get_alertes(self, obj):
        """Contrôle technique et assurance : dépassés, ou à moins de 30 jours. Dit sur la fiche,
        pour qu'un véhicule ne parte pas avec un papier périmé."""
        from django.utils import timezone
        aujourd_hui = timezone.localdate()
        alertes = []
        for libelle, echeance in (("Contrôle technique", obj.echeance_controle_technique),
                                  ("Assurance", obj.echeance_assurance)):
            if echeance is None:
                continue
            if echeance < aujourd_hui:
                alertes.append({"niveau": "depasse", "texte": f"{libelle} dépassé depuis le {echeance:%d/%m/%Y}"})
            elif (echeance - aujourd_hui).days <= 30:
                alertes.append({"niveau": "proche", "texte": f"{libelle} à renouveler avant le {echeance:%d/%m/%Y}"})
        return alertes

    def get_materiel_a_bord(self, obj):
        """Nombre d'articles différents à bord (le détail se lit par l'action `materiel`)."""
        if not obj.depot_id:
            return 0
        from django.db.models import Sum
        from .models import MouvementStock
        return (MouvementStock.objects.filter(depot_id=obj.depot_id).values("article_id")
                .annotate(t=Sum("quantite")).filter(t__gt=0).count())

    def validate(self, data):
        institution = data.get("institution") or getattr(self.instance, "institution", None)
        modele = data.get("modele") or getattr(self.instance, "modele", None)
        if self.instance is not None and "institution" in data and data["institution"] != self.instance.institution:
            raise ValidationError({"institution": "Un véhicule ne change pas d'institution."})
        if modele is not None and institution is not None and modele.institution_id != institution.id:
            raise ValidationError({"modele": "Choisissez un modèle de cette institution."})
        if "indicatif" in data and not (data["indicatif"] or "").strip():
            raise ValidationError({"indicatif": "Donnez un nom d'usage (« VPSP 2 »)."})
        base = data.get("base")
        if base is not None and institution is not None and base.institution_id != institution.id:
            raise ValidationError({"base": "Choisissez un local de cette institution."})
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
        qs = super().get_queryset().select_related("modele", "base").prefetch_related("indisponibilites")
        base = self.request.query_params.get("base")
        if base:
            qs = qs.filter(base_id=base)
        return qs

    # ── Contrôle avant départ, anomalies, entretien, étiquette (16/12/2026) ──────────────
    # Contrôler et signaler : tout membre actif de l'institution (get_object filtre déjà sur
    # les institutions lisibles). Le reste (suivre une anomalie, l'entretien) : ceux qui pilotent.

    @action(detail=False, methods=["get", "post"], url_path="locaux")
    def locaux(self, request):
        """Les sites de l'institution (ses locaux, dépôts du stock) : GET `?institution=` ;
        POST `{institution, nom}` en crée un (ceux qui pilotent)."""
        from .models import Institution
        institution = Institution.objects.filter(pk=request.data.get("institution") if request.method == "POST"
                                                 else request.query_params.get("institution")).first()
        lisibles = institutions_lisibles(request.user)
        if institution is None or (lisibles is not None and institution.id not in lisibles):
            raise ValidationError({"error": "Institution inconnue."})
        env = get_active_environment(request)
        if request.method == "POST":
            self._controler(institution)
            nom = (request.data.get("nom") or "").strip()
            if not nom:
                raise ValidationError({"error": "Nommez le local."})
            DepotStock.objects.get_or_create(institution=institution, environment=env, nom=nom[:120])
        # Les dépôts « Véhicule … » sont l'intérieur des véhicules, pas des sites.
        locaux = DepotStock.objects.filter(institution=institution, environment=env, actif=True, vehicule__isnull=True)
        return Response([{"id": str(d.id), "nom": d.nom} for d in locaux.order_by("nom")],
                        status=201 if request.method == "POST" else 200)

    @action(detail=True, methods=["get"], url_path="formulaire-controle")
    def formulaire_controle(self, request, pk=None):
        from .parc_vehicules import formulaire
        vehicule = self.get_object()
        return Response({**formulaire(vehicule, request.query_params.get("section") or ""),
                         "vehicule": VehiculeSerializer(vehicule).data,
                         "signe_nom": request.user.get_full_name() or ""})

    @action(detail=True, methods=["get", "post"], url_path="controles")
    def controles(self, request, pk=None):
        """GET : l'historique. POST : un contrôle signé, en JSON ou en multipart (`donnees` en
        JSON, et une photo par point : `photo_<id du point>`)."""
        import json
        from .parc_vehicules import ErreurParc, enregistrer_controle
        vehicule = self.get_object()
        if request.method == "GET":
            return Response([_controle(c) for c in vehicule.controles.select_related("checklist")
                             .prefetch_related("reponses__point")[:50]])
        donnees = request.data
        if "donnees" in request.data:
            try:
                donnees = json.loads(request.data["donnees"])
            except (TypeError, ValueError):
                raise ValidationError({"error": "Contrôle illisible."})
        photos = {k[len("photo_"):]: f for k, f in request.FILES.items() if k.startswith("photo_")}
        try:
            crise = None
            if donnees.get("crise"):
                from .models import Crisis
                crise = Crisis.objects.filter(pk=donnees["crise"], environment=vehicule.environment).first()
            controle, anomalies = enregistrer_controle(
                vehicule, donnees.get("reponses") or [], par=request.user, signe_nom=donnees.get("signe_nom"),
                kilometrage=donnees.get("kilometrage"), commentaire=donnees.get("commentaire") or "", photos=photos,
                section=(donnees.get("section") or "").strip(), moment=donnees.get("moment") or "COURANT", crise=crise)
        except ErreurParc as e:
            raise ValidationError({"error": str(e)})
        return Response({"controle": _controle(controle), "anomalies": len(anomalies),
                         "bloquantes": sum(1 for a in anomalies if a.gravite == "BLOQUANTE"),
                         # Les comptages qui ont corrigé le stock de bord.
                         "recales": sorted({m.article.designation for m in getattr(controle, "recales", [])})}, status=201)

    @action(detail=True, methods=["get", "post"], url_path="anomalies")
    def anomalies(self, request, pk=None):
        from .parc_vehicules import ErreurParc, signaler_anomalie
        vehicule = self.get_object()
        if request.method == "POST":
            try:
                signaler_anomalie(vehicule, request.data.get("libelle"), request.data.get("gravite") or "MINEURE",
                                  par=request.user, zone=request.data.get("zone") or "", photo=request.FILES.get("photo"))
            except ErreurParc as e:
                raise ValidationError({"error": str(e)})
        return Response([_anomalie(a) for a in vehicule.anomalies.select_related("signalee_par", "resolue_par")[:100]],
                        status=201 if request.method == "POST" else 200)

    @action(detail=True, methods=["post"], url_path=r"anomalies/(?P<anomalie>[^/.]+)")
    def suivre_anomalie(self, request, pk=None, anomalie=None):
        from .parc_vehicules import ErreurParc, suivre_anomalie
        vehicule = self.get_object()
        self._controler(vehicule.institution)
        ligne = vehicule.anomalies.filter(pk=anomalie).first()
        if ligne is None:
            raise ValidationError({"error": "Anomalie introuvable."})
        try:
            suivre_anomalie(ligne, request.data.get("statut"), par=request.user, garage=request.data.get("garage"),
                            cout=request.data.get("cout"), resolution=request.data.get("resolution"),
                            rdv_garage=request.data.get("rdv_garage"))
        except ErreurParc as e:
            raise ValidationError({"error": str(e)})
        return Response([_anomalie(a) for a in vehicule.anomalies.select_related("signalee_par", "resolue_par")[:100]])

    @action(detail=True, methods=["get"], url_path="entretien")
    def entretien(self, request, pk=None):
        from django.db.models import Sum
        from .parc_vehicules import echeance
        vehicule = self.get_object()
        faits = vehicule.entretiens.select_related("plan")
        return Response({
            "kilometrage": vehicule.kilometrage,
            "plans": [{"id": str(p.id), "libelle": p.libelle, "tous_les_mois": p.tous_les_mois, "tous_les_km": p.tous_les_km,
                       "dernier_le": p.dernier_le, "dernier_km": p.dernier_km, "echeance": echeance(p)}
                      for p in vehicule.plans_entretien.filter(actif=True)],
            "historique": [{"id": str(e.id), "libelle": e.libelle, "date": e.date, "kilometrage": e.kilometrage,
                            "cout": e.cout, "garage": e.garage, "commentaire": e.commentaire,
                            "plan": str(e.plan_id) if e.plan_id else None} for e in faits[:100]],
            "cout_total": faits.aggregate(t=Sum("cout"))["t"],
            "cout_reparations": vehicule.anomalies.aggregate(t=Sum("cout"))["t"],
        })

    @action(detail=True, methods=["post"], url_path="plans-entretien")
    def ajouter_plan(self, request, pk=None):
        vehicule = self.get_object()
        self._controler(vehicule.institution)
        d = request.data
        libelle = (d.get("libelle") or "").strip()
        mois, km = d.get("tous_les_mois") or None, d.get("tous_les_km") or None
        if not libelle or not (mois or km):
            raise ValidationError({"error": "Nommez l'entretien et donnez une périodicité (mois et/ou km)."})
        PlanEntretien.objects.create(vehicule=vehicule, libelle=libelle[:120], tous_les_mois=mois, tous_les_km=km,
                                     dernier_le=d.get("dernier_le") or None, dernier_km=d.get("dernier_km") or None,
                                     environment=vehicule.environment)
        return self.entretien(request, pk)

    @action(detail=True, methods=["delete"], url_path=r"plans-entretien/(?P<plan>[^/.]+)")
    def retirer_plan(self, request, pk=None, plan=None):
        vehicule = self.get_object()
        self._controler(vehicule.institution)
        vehicule.plans_entretien.filter(pk=plan).update(actif=False)
        return self.entretien(request, pk)

    @action(detail=True, methods=["post"], url_path="entretiens")
    def ajouter_entretien(self, request, pk=None):
        from .parc_vehicules import ErreurParc, enregistrer_entretien
        vehicule = self.get_object()
        self._controler(vehicule.institution)
        d = request.data
        plan = vehicule.plans_entretien.filter(pk=d.get("plan")).first() if d.get("plan") else None
        try:
            date = datetime.date.fromisoformat(d.get("date")) if d.get("date") else None
            km = int(d["kilometrage"]) if d.get("kilometrage") not in (None, "") else None
            from decimal import Decimal
            cout = Decimal(str(d["cout"]).replace(",", ".")) if d.get("cout") not in (None, "") else None
        except (ValueError, ArithmeticError):
            raise ValidationError({"error": "Date, kilométrage ou coût illisible."})
        try:
            enregistrer_entretien(vehicule, libelle=d.get("libelle"), date=date, plan=plan, kilometrage=km, cout=cout,
                                  garage=d.get("garage") or "", commentaire=d.get("commentaire") or "", par=request.user)
        except ErreurParc as e:
            raise ValidationError({"error": str(e)})
        return self.entretien(request, pk)

    @action(detail=True, methods=["get", "post"], url_path="rearmement")
    def rearmement(self, request, pk=None):
        """GET `?depuis=` : ce qui manque à bord et ce que le local peut fournir. POST `{depuis}` :
        le transfert, dans la limite du disponible (tout membre : c'est le geste du retour de mission)."""
        from .parc_vehicules import ErreurParc, rearmement, rearmer
        vehicule = self.get_object()
        source = request.data.get("depuis") if request.method == "POST" else request.query_params.get("depuis")
        depot = None
        if source:
            depot = DepotStock.objects.filter(pk=source, institution=vehicule.institution, environment=vehicule.environment).first()
            if depot is None:
                raise ValidationError({"error": "Local inconnu."})
        if request.method == "GET":
            return Response(rearmement(vehicule, depot))
        try:
            bilan = rearmer(vehicule, depuis=depot, par=request.user)
        except ErreurParc as e:
            raise ValidationError({"error": str(e)})
        return Response(bilan)

    @action(detail=True, methods=["get", "post"], url_path="carnet")
    def carnet(self, request, pk=None):
        """Le carnet de bord : trajets et pleins. Tout membre y écrit."""
        from decimal import Decimal, InvalidOperation
        from .parc_vehicules import ErreurParc, enregistrer_carnet
        vehicule = self.get_object()
        if request.method == "POST":
            d = request.data

            def nombre(cle, entier=True):
                v = d.get(cle)
                if v in (None, ""):
                    return None
                try:
                    return int(v) if entier else Decimal(str(v).replace(",", "."))
                except (ValueError, InvalidOperation):
                    raise ValidationError({"error": f"{cle.replace('_', ' ')} : un nombre."})
            try:
                date = datetime.date.fromisoformat(d.get("date")) if d.get("date") else timezone.localdate()
                enregistrer_carnet(vehicule, date=date, par=request.user, conducteur_nom=d.get("conducteur_nom") or "",
                                   km_depart=nombre("km_depart"), km_arrivee=nombre("km_arrivee"), motif=d.get("motif") or "",
                                   litres=nombre("litres", False), montant=nombre("montant", False),
                                   commentaire=d.get("commentaire") or "",
                                   carte=vehicule.cartes_carburant.filter(pk=d.get("carte")).first() if d.get("carte") else None)
            except ValueError:
                raise ValidationError({"error": "Date illisible."})
            except ErreurParc as e:
                raise ValidationError({"error": str(e)})
        lignes = vehicule.carnet.select_related("carte")[:100]
        return Response({
            "kilometrage": vehicule.kilometrage,
            "lignes": [{"id": str(l.id), "date": l.date, "conducteur": l.conducteur_nom, "km_depart": l.km_depart,
                        "km_arrivee": l.km_arrivee, "motif": l.motif, "litres": l.litres, "montant": l.montant,
                        "carte": f"{l.carte.fournisseur} …{l.carte.fin_numero}" if l.carte_id else "",
                        "commentaire": l.commentaire} for l in lignes],
        }, status=201 if request.method == "POST" else 200)

    @action(detail=True, methods=["get", "post"], url_path="prets")
    def prets(self, request, pk=None):
        """Le prêt du véhicule à une autre structure (bureau) : fiche de prêt en PDF et retour par
        les prêts du stock (`/api/stocks/prets/<id>/fiche/` et `/rendre/`)."""
        from .models import PretMateriel, SensPret, StatutPret, TiersStock
        from .stocks import ErreurStock
        from .stocks_echanges import ouvrir
        vehicule = self.get_object()
        if request.method == "POST" and "tiers" in request.data:
            self._controler(vehicule.institution)
            if vehicule.prets.filter(statut=StatutPret.EN_COURS).exists():
                raise ValidationError({"error": "Ce véhicule est déjà prêté."})
            d = request.data
            tiers = TiersStock.objects.filter(pk=d.get("tiers"), institution=vehicule.institution).first()
            if tiers is None:
                raise ValidationError({"error": "Choisissez la structure qui emprunte (ajoutez-la aux tiers du stock au besoin)."})
            try:
                debut = datetime.date.fromisoformat(d["date_debut"]) if d.get("date_debut") else timezone.localdate()
                retour = datetime.date.fromisoformat(d["retour_prevu"]) if d.get("retour_prevu") else None
                km = int(d["km_depart"]) if d.get("km_depart") not in (None, "") else vehicule.kilometrage
            except (ValueError, TypeError):
                raise ValidationError({"error": "Date ou kilométrage illisible."})
            pret = PretMateriel(
                institution=vehicule.institution, environment=vehicule.environment, sens=SensPret.CONSENTI, tiers=tiers,
                vehicule=vehicule, designation=f"Véhicule {vehicule.indicatif}" + (f" ({vehicule.modele.nom})" if vehicule.modele_id else ""),
                identification=vehicule.immatriculation or "", quantite=1, date_debut=debut, retour_prevu=retour,
                etat_depart=d.get("etat_depart") or "BON", constat_depart=d.get("constat_depart") or "",
                conditions=d.get("conditions") or "", km_depart=km)
            try:
                ouvrir(pret, auteur=request.user)
            except ErreurStock as e:
                raise ValidationError({"error": str(e)})
        return Response({
            "prets": [{"id": str(p.id), "tiers": p.tiers.nom, "date_debut": p.date_debut, "retour_prevu": p.retour_prevu,
                       "date_retour": p.date_retour, "statut": p.statut, "statut_libelle": p.get_statut_display(),
                       "km_depart": p.km_depart, "km_retour": p.km_retour, "etat_depart": p.etat_depart,
                       "etat_retour": p.etat_retour}
                      for p in vehicule.prets.select_related("tiers").order_by("-date_debut")[:50]],
            # Les structures à qui prêter : les tiers du stock de l'institution.
            # (nom chiffré : trié après déchiffrement)
            "tiers": sorted(({"id": str(t.id), "nom": t.nom} for t in TiersStock.objects.filter(
                institution=vehicule.institution, environment=vehicule.environment)), key=lambda t: t["nom"].lower()),
        }, status=201 if request.method == "POST" and "tiers" in request.data else 200)

    def _pret(self, vehicule, pret_id):
        ligne = vehicule.prets.filter(pk=pret_id).select_related("tiers", "institution").first()
        if ligne is None:
            raise ValidationError({"error": "Prêt introuvable."})
        return ligne

    @action(detail=True, methods=["post"], url_path=r"prets/(?P<pret>[^/.]+)/rendre")
    def rendre_pret(self, request, pk=None, pret=None):
        """Le retour du véhicule prêté : état, kilométrage. Il redevient disponible."""
        from .stocks import ErreurStock
        from .stocks_echanges import rendre
        vehicule = self.get_object()
        self._controler(vehicule.institution)
        try:
            rendre(self._pret(vehicule, pret), etat_retour=request.data.get("etat_retour"),
                   constat_retour=request.data.get("constat_retour") or "", km_retour=request.data.get("km_retour"),
                   auteur=request.user)
        except ErreurStock as e:
            raise ValidationError({"error": str(e)})
        return self.prets(request, pk)

    @action(detail=True, methods=["get"], url_path=r"prets/(?P<pret>[^/.]+)/fiche")
    def fiche_pret(self, request, pk=None, pret=None):
        """La fiche de prêt en PDF (celle des prêts du stock) : les deux parties, l'état au départ
        et au retour, les kilométrages, la place des signatures."""
        from . import rapports_pdf
        from .stocks_echanges import resume
        from .views import _nommer_pour, _reponse_pdf
        vehicule = self.get_object()
        self._controler(vehicule.institution)
        ligne = self._pret(vehicule, pret)
        nommer = _nommer_pour(request)
        pdf = rapports_pdf.generer("pret", resume(ligne, nommer, lambda moment: []), edite_par=nommer(request.user))
        return _reponse_pdf(pdf, "fiche-de-pret")

    @action(detail=True, methods=["get"], url_path="etiquette")
    def etiquette(self, request, pk=None):
        """Le QR code à coller dans le véhicule : il ouvre son contrôle sur /terrain (et dans
        l'application Android, qui reconnaît la même adresse)."""
        from django.http import HttpResponse
        from .attestation_mobilisation import generer_qr_image
        from urllib.parse import quote
        vehicule = self.get_object()
        # Le QR d'un sac (sa section de la liste) n'ouvre que le contrôle de ce sac.
        section = (request.query_params.get("section") or "").strip()
        url = request.build_absolute_uri(f"/terrain/vehicule/{vehicule.id}" + (f"?section={quote(section)}" if section else ""))
        reponse = HttpResponse(generer_qr_image(url).getvalue(), content_type="image/png")
        reponse["Content-Disposition"] = f'inline; filename="qr-{vehicule.indicatif}.png"'
        return reponse

    # ── Scellés, renforts, hygiène, bouteilles, cartes, dossier PDF (16/12/2026) ─────────

    @action(detail=True, methods=["get", "post"], url_path="scelles")
    def scelles(self, request, pk=None):
        """GET : les scellés posés. POST `{point, numero}` : un scellé neuf (après réarmement)."""
        from .parc_vehicules import ErreurParc, poser_scelle
        vehicule = self.get_object()
        if request.method == "POST":
            try:
                poser_scelle(vehicule, (request.data.get("point") or "").strip(), request.data.get("numero"), par=request.user)
            except ErreurParc as e:
                raise ValidationError({"error": str(e)})
        return Response([{"id": str(x.id), "point": x.point, "numero": x.numero, "pose_le": x.pose_le, "rompu_le": x.rompu_le,
                          "pose_par": x.pose_par.get_full_name() if x.pose_par_id else ""}
                         for x in vehicule.scelles.select_related("pose_par")[:100]],
                        status=201 if request.method == "POST" else 200)

    @action(detail=True, methods=["get"], url_path="ecart-renfort")
    def ecart_renfort(self, request, pk=None):
        from .parc_vehicules import ecart_renfort
        return Response(ecart_renfort(self.get_object()))

    @action(detail=True, methods=["get", "post"], url_path="hygiene")
    def hygiene(self, request, pk=None):
        """GET : les protocoles, leur échéance et les derniers passages. POST (bureau)
        `{libelle, tous_les_jours, consignes}` : un protocole."""
        from .models import ProtocoleHygiene
        vehicule = self.get_object()
        if request.method == "POST":
            self._controler(vehicule.institution)
            libelle = (request.data.get("libelle") or "").strip()
            if not libelle:
                raise ValidationError({"error": "Nommez le protocole (désinfection de la cellule…)."})
            try:
                jours = int(request.data["tous_les_jours"]) if request.data.get("tous_les_jours") not in (None, "") else None
            except (TypeError, ValueError):
                raise ValidationError({"error": "Fréquence : un nombre de jours."})
            ProtocoleHygiene.objects.create(vehicule=vehicule, libelle=libelle[:120], tous_les_jours=jours,
                                            consignes=(request.data.get("consignes") or "").strip(),
                                            environment=vehicule.environment)
        return Response(self._hygiene_donnees(vehicule, request), status=201 if request.method == "POST" else 200)

    @action(detail=True, methods=["post", "delete"], url_path=r"hygiene/(?P<protocole>[^/.]+)")
    def passage_hygiene(self, request, pk=None, protocole=None):
        """POST : « fait », signé (tout membre). DELETE : retirer le protocole (bureau)."""
        from .parc_vehicules import ErreurParc, enregistrer_hygiene
        vehicule = self.get_object()
        proto = vehicule.protocoles_hygiene.filter(pk=protocole, actif=True).first()
        if proto is None:
            raise ValidationError({"error": "Protocole introuvable."})
        if request.method == "DELETE":
            self._controler(vehicule.institution)
            proto.actif = False
            proto.save(update_fields=["actif"])
        else:
            try:
                enregistrer_hygiene(proto, par=request.user, signe_nom=request.data.get("signe_nom"),
                                    produits=request.data.get("produits") or "", commentaire=request.data.get("commentaire") or "")
            except ErreurParc as e:
                raise ValidationError({"error": str(e)})
        return Response(self._hygiene_donnees(vehicule, request))

    def _hygiene_donnees(self, vehicule, request):
        from .models import HygieneFaite
        from .parc_vehicules import echeance_hygiene
        return {
            "protocoles": [{"id": str(p.id), "libelle": p.libelle, "tous_les_jours": p.tous_les_jours, "consignes": p.consignes,
                            "echeance": echeance_hygiene(p)} for p in vehicule.protocoles_hygiene.filter(actif=True)],
            "passages": [{"id": str(x.id), "protocole": x.protocole.libelle, "fait_le": x.fait_le, "signe_nom": x.signe_nom,
                          "produits": x.produits, "commentaire": x.commentaire}
                         for x in HygieneFaite.objects.filter(protocole__vehicule=vehicule).select_related("protocole")[:50]],
            "signe_nom": request.user.get_full_name() or "",
        }

    @action(detail=True, methods=["get"], url_path="bouteilles")
    def bouteilles(self, request, pk=None):
        """Les bouteilles de gaz médical à bord, et celles du local pour un échange."""
        from .models import AppareilStock
        from .parc_vehicules import bouteilles
        vehicule = self.get_object()
        ligne = lambda b: {"id": str(b.id), "designation": b.designation, "numero": b.numero, "gaz": b.gaz,  # noqa: E731
                           "gaz_libelle": b.get_gaz_display() if b.gaz else "", "contenance_l": b.contenance_l,
                           "pression_bar": b.pression_bar, "pression_le": b.pression_le, "pression_min": b.pression_min,
                           "basse": b.pression_bar is not None and b.pression_bar < b.pression_min,
                           "depot": b.depot.nom if b.depot_id else ""}
        a_bord = list(bouteilles(vehicule).select_related("depot"))
        reserve = AppareilStock.objects.filter(institution=vehicule.institution, environment=vehicule.environment,
                                               etat="EN_SERVICE").exclude(gaz="").exclude(depot__vehicule__isnull=False) \
            .select_related("depot")
        return Response({"a_bord": [ligne(b) for b in a_bord], "reserve": [ligne(b) for b in reserve]})

    @action(detail=True, methods=["post"], url_path=r"bouteilles/(?P<bouteille>[^/.]+)/(?P<geste>pression|echanger)")
    def geste_bouteille(self, request, pk=None, bouteille=None, geste=None):
        from .models import AppareilStock
        from .parc_vehicules import ErreurParc, echanger_bouteille, relever_pression
        vehicule = self.get_object()
        b = AppareilStock.objects.filter(pk=bouteille, institution=vehicule.institution).first()
        if b is None:
            raise ValidationError({"error": "Bouteille introuvable."})
        try:
            if geste == "pression":
                relever_pression(b, request.data.get("bar"))
            else:
                pleine = AppareilStock.objects.filter(pk=request.data.get("pleine"), institution=vehicule.institution).first()
                if pleine is None:
                    raise ErreurParc("Choisissez la bouteille pleine.")
                echanger_bouteille(b, pleine, vehicule)
        except ErreurParc as e:
            raise ValidationError({"error": str(e)})
        return self.bouteilles(request, pk)

    @action(detail=True, methods=["get"], url_path="rapport")
    def rapport(self, request, pk=None):
        """Le dossier du véhicule en PDF, sur une période (`?du=&au=`, trois mois par défaut)."""
        from . import rapports_pdf
        from .parc_vehicules import dossier_pdf
        from .views import _nommer_pour, _reponse_pdf
        vehicule = self.get_object()
        try:
            au = datetime.date.fromisoformat(request.query_params["au"]) if request.query_params.get("au") else timezone.localdate()
            du = datetime.date.fromisoformat(request.query_params["du"]) if request.query_params.get("du") \
                else au - datetime.timedelta(days=92)
        except ValueError:
            raise ValidationError({"error": "Période illisible."})
        pdf = rapports_pdf.generer("vehicule", dossier_pdf(vehicule, du, au), edite_par=_nommer_pour(request)(request.user))
        return _reponse_pdf(pdf, f"vehicule-{vehicule.indicatif}")

    @action(detail=True, methods=["get", "post"], url_path="cartes")
    def cartes(self, request, pk=None):
        """Les cartes carburant du véhicule (le code n'est jamais dans la liste). POST (bureau) :
        `{fournisseur, fin_numero, code, expire_le}`."""
        from django.db.models import Sum
        from .models import CarteCarburant
        vehicule = self.get_object()
        if request.method == "POST":
            self._controler(vehicule.institution)
            d = request.data
            try:
                expire = datetime.date.fromisoformat(d["expire_le"]) if d.get("expire_le") else None
            except ValueError:
                raise ValidationError({"error": "Date d'expiration illisible."})
            CarteCarburant.objects.create(institution=vehicule.institution, vehicule=vehicule,
                                          fournisseur=(d.get("fournisseur") or "").strip()[:80],
                                          fin_numero="".join(c for c in str(d.get("fin_numero") or "") if c.isalnum())[-8:],
                                          code=(d.get("code") or "").strip(), expire_le=expire, environment=vehicule.environment)
        debut_mois = timezone.localdate().replace(day=1)
        return Response([{"id": str(c.id), "fournisseur": c.fournisseur, "fin_numero": c.fin_numero, "expire_le": c.expire_le,
                          "a_un_code": bool(c.code),
                          "litres_mois": c.pleins.filter(date__gte=debut_mois).aggregate(t=Sum("litres"))["t"],
                          "montant_mois": c.pleins.filter(date__gte=debut_mois).aggregate(t=Sum("montant"))["t"]}
                         for c in vehicule.cartes_carburant.filter(actif=True)],
                        status=201 if request.method == "POST" else 200)

    @action(detail=True, methods=["post", "delete"], url_path=r"cartes/(?P<carte>[^/.]+)")
    def carte(self, request, pk=None, carte=None):
        """POST : montrer le code (bureau, tracé). DELETE : retirer la carte."""
        from .audit import audit_log
        vehicule = self.get_object()
        self._controler(vehicule.institution)
        c = vehicule.cartes_carburant.filter(pk=carte, actif=True).first()
        if c is None:
            raise ValidationError({"error": "Carte introuvable."})
        if request.method == "DELETE":
            c.actif = False
            c.save(update_fields=["actif"])
            return Response(status=204)
        audit_log(request=request, action_code="LECTURE", objet_type="CarteCarburant", objet_id=c.id,
                  commentaire=f"Code de la carte carburant {c.fournisseur} …{c.fin_numero} ({vehicule.indicatif}) affiché")
        return Response({"code": c.code})

    # ── Prise de garde, consignes, supervision, relevé, locaux (16/12/2026) ──────────────

    def _institution_lisible(self, request, cle="institution"):
        from .models import Institution
        valeur = request.data.get(cle) if request.method == "POST" else request.query_params.get(cle)
        institution = Institution.objects.filter(pk=valeur).first() if valeur else None
        lisibles = institutions_lisibles(request.user)
        if institution is None or (lisibles is not None and institution.id not in set(lisibles)):
            raise ValidationError({"error": "Institution inconnue."})
        return institution

    @action(detail=False, methods=["get"], url_path="synthese")
    def synthese(self, request):
        """La prise de garde : chaque véhicule (disponible, contrôlé aujourd'hui, anomalies,
        hygiène, bouteilles, dotation) et les consignes en cours."""
        from .parc_vehicules import synthese_garde
        institution = self._institution_lisible(request)
        return Response(synthese_garde(institution, get_active_environment(request)))

    @action(detail=False, methods=["post"], url_path="consignes")
    def consignes(self, request):
        """Une consigne pour la garde (tout membre) : `{institution, texte, jusqu_au}`."""
        from .models import ConsigneParc
        from .parc_vehicules import synthese_garde
        institution = self._institution_lisible(request)
        texte = (request.data.get("texte") or "").strip()
        if not texte:
            raise ValidationError({"error": "Écrivez la consigne."})
        try:
            jusqu = datetime.date.fromisoformat(request.data["jusqu_au"]) if request.data.get("jusqu_au") else None
        except ValueError:
            raise ValidationError({"error": "Date illisible."})
        env = get_active_environment(request)
        ConsigneParc.objects.create(institution=institution, texte=texte[:500], auteur=request.user, jusqu_au=jusqu,
                                    environment=env)
        return Response(synthese_garde(institution, env), status=201)

    @action(detail=False, methods=["post"], url_path=r"consignes/(?P<consigne>[^/.]+)/close")
    def clore_consigne(self, request, consigne=None):
        from .models import ConsigneParc
        from .parc_vehicules import synthese_garde
        c = ConsigneParc.objects.filter(pk=consigne).select_related("institution").first()
        lisibles = institutions_lisibles(request.user)
        if c is None or (lisibles is not None and c.institution_id not in set(lisibles)):
            raise ValidationError({"error": "Consigne introuvable."})
        c.close = True
        c.save(update_fields=["close"])
        return Response(synthese_garde(c.institution, c.environment))

    @action(detail=False, methods=["get"], url_path="supervision")
    def supervision(self, request):
        """L'état du parc de l'institution et des structures qui en dépendent (ceux qui pilotent)."""
        from .parc_vehicules import supervision
        institution = self._institution_lisible(request)
        self._controler(institution)
        return Response(supervision(institution, get_active_environment(request)))

    @action(detail=False, methods=["get", "post"], url_path="releve")
    def releve(self, request):
        """Le relevé du matin : GET l'aperçu et le réglage ; POST `{toujours}` (ceux qui pilotent)."""
        from .alertes_stock import releve
        institution = self._institution_lisible(request)
        if request.method == "POST":
            self._controler(institution)
            institution.releve_quotidien_toujours = bool(request.data.get("toujours"))
            institution.save(update_fields=["releve_quotidien_toujours"])
        return Response({"toujours": institution.releve_quotidien_toujours,
                         "lignes": releve(institution, get_active_environment(request))})

    @action(detail=False, methods=["get"], url_path=r"locaux/(?P<local>[^/.]+)/contenu")
    def contenu_local(self, request, local=None):
        """Ce que contient un local (ouvert par son QR sur /terrain), et ses véhicules."""
        depot = DepotStock.objects.filter(pk=local).select_related("institution").first()
        lisibles = institutions_lisibles(request.user)
        if depot is None or (lisibles is not None and depot.institution_id not in set(lisibles)):
            raise ValidationError({"error": "Local inconnu."})
        from django.db.models import Sum
        from .models import MouvementStock
        lignes = (MouvementStock.objects.filter(depot=depot).values("article_id", "article__designation", "article__unite")
                  .annotate(t=Sum("quantite")).order_by("article__designation"))
        return Response({
            "id": str(depot.id), "nom": depot.nom, "institution": depot.institution.nom,
            "articles": [{"article": str(l["article_id"]), "designation": l["article__designation"], "unite": l["article__unite"],
                          "quantite": l["t"]} for l in lignes if l["t"]],
            "vehicules": [{"id": str(v.id), "indicatif": v.indicatif}
                          for v in depot.vehicules_bases.filter(actif=True).order_by("indicatif")],
        })

    @action(detail=False, methods=["get"], url_path=r"locaux/(?P<local>[^/.]+)/etiquette")
    def etiquette_local(self, request, local=None):
        from django.http import HttpResponse
        from .attestation_mobilisation import generer_qr_image
        depot = DepotStock.objects.filter(pk=local).first()
        lisibles = institutions_lisibles(request.user)
        if depot is None or (lisibles is not None and depot.institution_id not in set(lisibles)):
            raise ValidationError({"error": "Local inconnu."})
        url = request.build_absolute_uri(f"/terrain/local/{depot.id}")
        return HttpResponse(generer_qr_image(url).getvalue(), content_type="image/png")

    def perform_destroy(self, instance):
        self._controler(instance.institution)
        if instance.mobilisations.exists():
            instance.actif = False
            instance.save(update_fields=["actif"])
            return
        instance.delete()

    def perform_update(self, serializer):
        super().perform_update(serializer)
        vehicule = serializer.instance
        if vehicule.depot_id and vehicule.depot.nom != _nom_depot(vehicule):
            vehicule.depot.nom = _nom_depot(vehicule)
            vehicule.depot.save(update_fields=["nom"])

    # ── Le matériel à bord (16/12/2026) ──────────────────────────────────────────────────
    # Le véhicule est un dépôt du stock de l'institution : charger du matériel, c'est une entrée
    # (ou un transfert depuis le local) ; le décharger, une sortie (ou un transfert retour). Ce
    # qui est à bord apparaît donc aussi dans le stock, au bon endroit, avec ses péremptions.

    def _depot(self, vehicule, creer=False):
        if vehicule.depot_id or not creer:
            return vehicule.depot
        depot = DepotStock.objects.create(institution=vehicule.institution, nom=_nom_depot(vehicule),
                                          environment=vehicule.environment)
        vehicule.depot = depot
        vehicule.save(update_fields=["depot"])
        return depot

    def _contenu(self, vehicule):
        from . import stocks
        depot = vehicule.depot
        lignes = []
        if depot is not None:
            for l in stocks.etat(vehicule.institution, vehicule.environment, depot=depot):
                if l["total"] <= 0:
                    continue
                a = l["article"]
                lignes.append({
                    "article": str(a.id), "reference": a.reference, "designation": a.designation,
                    "categorie": a.categorie, "unite": a.unite, "quantite": stocks._nombre(l["total"]),
                    "lots": [{"lot": x["lot"], "date_peremption": x["date_peremption"],
                              "quantite": stocks._nombre(x["quantite"])} for x in l["lots"] if x["quantite"] > 0],
                    "perime": stocks._nombre(l["perime"]), "bientot_perime": stocks._nombre(l["bientot_perime"]),
                })
        autres = DepotStock.objects.filter(institution=vehicule.institution, environment=vehicule.environment,
                                           actif=True).exclude(pk=getattr(depot, "pk", None)).order_by("nom")
        articles = ArticleStock.objects.filter(institution=vehicule.institution, environment=vehicule.environment,
                                               actif=True).order_by("designation")
        return {
            "vehicule": str(vehicule.id), "depot": str(depot.id) if depot else None, "lignes": lignes,
            "depots": [{"id": str(d.id), "nom": d.nom} for d in autres],
            "articles": [{"id": str(a.id), "designation": a.designation, "unite": a.unite, "reference": a.reference}
                         for a in articles],
            "categories": [{"code": c, "libelle": l} for c, l in MaterielCatalogueCategorie.choices],
        }

    @action(detail=True, methods=["get", "post"], url_path="materiel")
    def materiel(self, request, pk=None):
        """GET : ce qui est à bord. POST : charger du matériel.
        `{article}` ou `{designation, unite, categorie}` (article créé), `quantite`, et
        `depuis` (un dépôt de l'institution : transfert) ou rien (entrée en stock)."""
        from . import stocks
        vehicule = self.get_object()
        if request.method == "GET":
            return Response(self._contenu(vehicule))
        # Tout membre actif (16/12/2026) : le bénévole qui fait l'inventaire de son VPSP charge et
        # décharge ; chaque mouvement porte son nom. get_object a déjà filtré sur ses institutions.
        donnees = request.data
        try:
            with transaction.atomic():
                article = self._article(vehicule, donnees)
                depot = self._depot(vehicule, creer=True)
                commun = {"article": article, "quantite": donnees.get("quantite"), "auteur": request.user,
                          "lot": donnees.get("lot") or "", "date_peremption": donnees.get("date_peremption") or None}
                if donnees.get("depuis"):
                    source = DepotStock.objects.filter(pk=donnees["depuis"], institution=vehicule.institution).first()
                    if source is None:
                        raise stocks.ErreurStock("Dépôt de départ inconnu.")
                    stocks.transferer(source=source, destination=depot, motif=f"Chargé dans {vehicule.indicatif}", **commun)
                else:
                    stocks.enregistrer(depot=depot, type_mouvement=TypeMouvementStock.ENTREE,
                                       motif=f"Chargé dans {vehicule.indicatif}", **commun)
        except stocks.ErreurStock as e:
            raise ValidationError({"error": str(e)})
        return Response(self._contenu(Vehicule.objects.get(pk=vehicule.pk)))

    @action(detail=True, methods=["post"], url_path="materiel/retirer")
    def retirer_materiel(self, request, pk=None):
        """Décharge du matériel : `{article, quantite}`, et `vers` (dépôt : transfert retour) ou
        un `motif` (sortie : consommé, perdu, hors d'usage)."""
        from . import stocks
        vehicule = self.get_object()   # tout membre actif, comme le chargement
        depot = vehicule.depot
        donnees = request.data
        article = ArticleStock.objects.filter(pk=donnees.get("article"), institution=vehicule.institution).first()
        if depot is None or article is None:
            raise ValidationError({"error": "Ce matériel n'est pas à bord."})
        commun = {"article": article, "quantite": donnees.get("quantite"), "auteur": request.user,
                  "lot": donnees.get("lot") or "", "date_peremption": donnees.get("date_peremption") or None}
        try:
            with transaction.atomic():
                if donnees.get("vers"):
                    dest = DepotStock.objects.filter(pk=donnees["vers"], institution=vehicule.institution).first()
                    if dest is None:
                        raise stocks.ErreurStock("Dépôt d'arrivée inconnu.")
                    stocks.transferer(source=depot, destination=dest, motif=f"Déchargé de {vehicule.indicatif}", **commun)
                else:
                    motif = (donnees.get("motif") or "").strip()
                    if not motif:
                        raise stocks.ErreurStock("Dites pourquoi ce matériel sort (consommé, perdu, hors d'usage) "
                                                 "ou choisissez le dépôt où il retourne.")
                    stocks.enregistrer(depot=depot, type_mouvement=TypeMouvementStock.SORTIE, motif=motif, **commun)
        except stocks.ErreurStock as e:
            raise ValidationError({"error": str(e)})
        return Response(self._contenu(Vehicule.objects.get(pk=vehicule.pk)))

    def _article(self, vehicule, donnees):
        from . import stocks
        if donnees.get("article"):
            article = ArticleStock.objects.filter(pk=donnees["article"], institution=vehicule.institution,
                                                  environment=vehicule.environment).first()
            if article is None:
                raise stocks.ErreurStock("Article inconnu.")
            return article
        designation = (donnees.get("designation") or "").strip()
        if not designation:
            raise stocks.ErreurStock("Choisissez un article existant ou donnez le nom du matériel.")
        existant = ArticleStock.objects.filter(institution=vehicule.institution, environment=vehicule.environment,
                                               designation__iexact=designation).first()
        if existant is not None:
            return existant
        categorie = donnees.get("categorie") or ""
        if categorie and categorie not in MaterielCatalogueCategorie.values:
            raise stocks.ErreurStock("Catégorie inconnue.")
        return ArticleStock.objects.create(
            institution=vehicule.institution, environment=vehicule.environment,
            reference=_reference_libre(vehicule, designation), designation=designation[:200],
            categorie=categorie, unite=(donnees.get("unite") or "unité").strip()[:20] or "unité")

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
        self._controler_la_modification(serializer)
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




# ── Dotations personnelles : EPI, tenues, bips, badges, clés (16/12/2026) ─────────────────

class DotationSerializer(serializers.ModelSerializer):
    personne = serializers.SerializerMethodField()
    type_libelle = serializers.CharField(source="get_type_display", read_only=True)

    class Meta:
        from .models import DotationPersonnelle
        model = DotationPersonnelle
        fields = ["id", "institution", "utilisateur", "personne", "type", "type_libelle", "designation", "taille", "numero",
                  "remis_le", "rendu_le", "motif_retour", "controle_prochain_le", "commentaire"]
        read_only_fields = ["rendu_le", "motif_retour"]

    def get_personne(self, obj):
        return obj.utilisateur.get_full_name() or obj.utilisateur.email

    def validate(self, data):
        institution = data.get("institution") or getattr(self.instance, "institution", None)
        utilisateur = data.get("utilisateur") or getattr(self.instance, "utilisateur", None)
        if institution and utilisateur and not ContactInstitution.objects.filter(
                institution=institution, utilisateur=utilisateur, actif=True).exists():
            raise ValidationError({"utilisateur": "Cette personne n'est pas membre de l'institution."})
        return data


class DotationViewSet(_ParInstitution):
    """Le bureau remet, échange, reprend ; chacun voit ce qu'il a reçu (`?moi=1`)."""
    serializer_class = DotationSerializer

    @property
    def modele(self):
        from .models import DotationPersonnelle
        return DotationPersonnelle

    def get_queryset(self):
        qs = super().get_queryset().select_related("utilisateur")
        if self.request.query_params.get("moi"):
            qs = qs.filter(utilisateur=self.request.user)
        else:
            # Chacun voit ce qu'il a reçu ; le reste est pour ceux qui pilotent.
            from django.db.models import Q
            gerees = [i for i in qs.values_list("institution_id", flat=True).distinct()
                      if peut_gerer(self.request.user, _institution(i))]
            qs = qs.filter(Q(institution_id__in=gerees) | Q(utilisateur=self.request.user))
        if self.request.query_params.get("en_cours"):
            qs = qs.filter(rendu_le__isnull=True)
        return qs

    def perform_create(self, serializer):
        self._controler(serializer.validated_data["institution"])
        serializer.save(environment=get_active_environment(self.request), remis_par=self.request.user)

    @action(detail=True, methods=["post"], url_path="retour")
    def retour(self, request, pk=None):
        """`{motif: RENDU | ECHANGE | PERDU | HS}` : la dotation est reprise (un échange se
        complète par une nouvelle remise)."""
        d = self.get_object()
        self._controler(d.institution)
        motif = request.data.get("motif") or "RENDU"
        if motif not in ("RENDU", "ECHANGE", "PERDU", "HS"):
            raise ValidationError({"error": "Motif inconnu."})
        if d.rendu_le:
            raise ValidationError({"error": "Déjà reprise."})
        d.rendu_le, d.motif_retour = timezone.localdate(), motif
        d.save(update_fields=["rendu_le", "motif_retour"])
        return Response(self.get_serializer(d).data)


def _institution(pk):
    from .models import Institution
    return Institution.objects.get(pk=pk)
