"""API des animaux d'élevage (12/12/2026) — règles dans core/elevage.py.

Trois publics, une seule API :
- le **détenteur** (tout compte) voit et gère SES lots, répond aux ordres, demande eau,
  nourriture, aide ou soins, suit ses transferts ;
- les **acteurs institutionnels** voient les lots de leur périmètre (zone_scoping : la mairie
  chez elle, les services de l'État sur toute la crise), déclarent pour autrui, émettent les
  ordres, organisent transferts et accueils ;
- l'**intervenant** (terrain, APK) signale troupeaux et animaux divagants, conduit les
  transferts qui lui sont confiés (son offre de transport ou son équipe).

Chaque écriture laisse sa ligne de main courante ; les lectures, le middleware s'en charge.
"""
import datetime
import json
import re
import uuid

from django.contrib.gis.geos import GEOSGeometry, Point
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import elevage, suivi_elevage
from .audit import audit_log
from .models import (
    AccueilAnimaux, AutonomieEvacuation, Crisis, EtatElectricite, LivraisonAnimaux, NatureLivraison, Offer,
    UserRole, StatutLivraison, DeclarantLot, EspeceElevage, LotAnimaux,
    LotOrdreAnimaux, NiveauOrdreAnimaux, OrdreEvacuationAnimaux, ReponseOrdreAnimaux,
    SignalementAnimaux, StatutSignalementAnimaux, StatutTransfert, TransfertAnimaux,
    SuiviAnimaux, TypeAccueilAnimaux, TypeSignalementAnimaux, Zone,
)
from .permissions import INSTITUTIONAL_TYPES, get_active_environment, get_effective_role
from .zone_scoping import SECTEUR_CHAMP_PAR_NIVEAU, filter_queryset_to_viewer_zone


def est_institutionnel(request) -> bool:
    return bool(request.user and request.user.is_authenticated
                and get_effective_role(request) in INSTITUTIONAL_TYPES)


def _institution(request):
    return getattr(request.user, "institution", None) if request.user.is_authenticated else None


def _point(data, obligatoire=True):
    lat, lon = data.get("latitude"), data.get("longitude")
    if lat in (None, "") or lon in (None, ""):
        if obligatoire:
            raise ValidationError({"position": "Placez le lieu sur la carte."})
        return None
    try:
        return Point(float(lon), float(lat), srid=4326)
    except (TypeError, ValueError):
        raise ValidationError({"position": "Position illisible."})


def _polygone(valeur):
    if not valeur:
        return None
    try:
        geom = GEOSGeometry(json.dumps(valeur) if isinstance(valeur, dict) else valeur, srid=4326)
    except Exception:
        raise ValidationError({"parcelle": "Contour illisible."})
    if geom.geom_type != "Polygon":
        raise ValidationError({"parcelle": "Le contour doit être un polygone."})
    return geom


def _champs_lot(prefixe):
    return {niveau: f"{prefixe}{champ}" for niveau, champ in SECTEUR_CHAMP_PAR_NIVEAU.items()}


# ── Sérialiseurs ──────────────────────────────────────────────────────────────────────────

class _PositionMixin(serializers.Serializer):
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()

    def get_latitude(self, obj):
        return obj.location.y if obj.location else None

    def get_longitude(self, obj):
        return obj.location.x if obj.location else None


class LotAnimauxSerializer(_PositionMixin, serializers.ModelSerializer):
    espece_libelle = serializers.CharField(source="get_espece_display", read_only=True)
    autonomie_libelle = serializers.CharField(source="get_autonomie_display", read_only=True)
    etat_libelle = serializers.CharField(source="get_etat_display", read_only=True)
    categorie_animaux = serializers.CharField(read_only=True)
    effectifs = serializers.SerializerMethodField()
    besoins = serializers.SerializerMethodField()
    parcelle = serializers.SerializerMethodField()
    ordre_en_cours = serializers.SerializerMethodField()
    suivi = serializers.SerializerMethodField()
    est_a_moi = serializers.SerializerMethodField()

    class Meta:
        model = LotAnimaux
        fields = [
            "id", "espece", "espece_libelle", "categorie_animaux", "nombre_tetes", "nom", "precisions",
            "latitude", "longitude", "parcelle", "lieu_dit", "commune_code", "zone",
            "detenteur_nom", "detenteur_telephone", "detenteur_email", "second_contact", "identifiants",
            "autonomie", "autonomie_libelle", "moyens_propres", "destination_prevue",
            "eau_litres_jour", "nourriture_kg_jour", "etat", "etat_libelle", "crise",
            "tetes_mortes", "tetes_perdues", "mise_a_l_abri", "declare_par", "institution",
            "date_creation", "date_maj", "date_verification", "actif",
            "effectifs", "besoins", "ordre_en_cours", "est_a_moi", "suivi",
            "electricite", "groupe_puissance_kva", "groupe_conso_l_h", "carburant_stock_l", "carburant_capacite_l",
            "carburant_releve_le", "eau_stock_l", "eau_capacite_l", "eau_releve_le", "eau_potable_requise",
            "autonomie_maintien", "au_domicile", "adresse", "consignes_acces", "a_consignes_acces", "seul_depuis",
        ]
        read_only_fields = ["commune_code", "etat", "crise", "declare_par", "institution",
                            "date_creation", "date_maj", "date_verification", "actif",
                            "carburant_releve_le", "eau_releve_le"]

    a_consignes_acces = serializers.SerializerMethodField()

    def get_a_consignes_acces(self, obj):
        return bool(obj.consignes_acces)

    def to_representation(self, instance):
        # Ce qui ouvre une porte ne se lit que chez l'habitant, ou dans le dossier par qui y va.
        data = super().to_representation(instance)
        if not data["est_a_moi"]:
            data.pop("consignes_acces", None)
        return data

    # Pas « autonomie » : c'est le champ d'évacuation (AUTONOME, AIDE_TOTALE…) du modèle.
    autonomie_maintien = serializers.SerializerMethodField()

    def get_autonomie_maintien(self, obj):
        return elevage.autonomie(obj) if elevage.est_maintenu_sur_place(obj) else None

    def get_effectifs(self, obj):
        return elevage.effectifs(obj, list(obj.transferts.all()))

    def get_besoins(self, obj):
        return elevage.besoins(obj)

    def get_parcelle(self, obj):
        return json.loads(obj.parcelle.geojson) if obj.parcelle else None

    def get_ordre_en_cours(self, obj):
        request = self.context.get("request")
        ligne = None
        for candidate in (obj.lignes_ordres.select_related("ordre", "ordre__crise")
                          .filter(ordre__crise__end_date__isnull=True).order_by("-ordre__date_emission")[:10]):
            # L'ordre d'une crise d'essai ne se montre pas à l'éleveur : il n'a pas été prévenu,
            # et y répondre ouvrirait une vraie demande. La cellule et l'auteur de l'essai le voient.
            if candidate.ordre.crise.essai and not (request and (
                    est_institutionnel(request) or candidate.ordre.emis_par_id == request.user.id)):
                continue
            ligne = candidate
            break
        if ligne is None:
            return None
        return {
            "exercice": bool(ligne.ordre.crise.essai),
            "ligne": str(ligne.id), "niveau": ligne.ordre.niveau, "niveau_libelle": ligne.ordre.get_niveau_display(),
            "message": ligne.ordre.message, "date": ligne.ordre.date_emission, "crise": str(ligne.ordre.crise_id),
            "reponse": ligne.reponse, "reponse_le": ligne.reponse_le, "demande": str(ligne.demande_id) if ligne.demande_id else None,
        }

    def get_suivi(self, obj):
        """Le dossier de crise de cet élevage (31/12/2026), pour l'éleveur comme pour la mairie."""
        request = self.context.get("request")
        for suivi in obj.suivis.select_related("dossier", "crise").filter(
                clos_le__isnull=True, crise__end_date__isnull=True).exclude(dossier__statut="CLOTURE").order_by("-date_creation"):
            if suivi.crise.essai and not (request and est_institutionnel(request)):
                continue
            return {"id": str(suivi.id), "crise": str(suivi.crise_id), "conduite": suivi.conduite,
                    "conduite_libelle": suivi.get_conduite_display(), "note": suivi.note, "decide_le": suivi.decide_le,
                    "dossier": str(suivi.dossier_id) if suivi.dossier_id else None,
                    "dossier_numero": suivi.dossier.numero if suivi.dossier_id else ""}
        return None

    def get_est_a_moi(self, obj):
        request = self.context.get("request")
        return bool(request and obj.detenteur_id and obj.detenteur_id == request.user.id)


class AccueilAnimauxSerializer(_PositionMixin, serializers.ModelSerializer):
    type_libelle = serializers.CharField(source="get_type_accueil_display", read_only=True)
    occupation = serializers.SerializerMethodField()
    valide = serializers.SerializerMethodField()

    class Meta:
        model = AccueilAnimaux
        fields = ["id", "nom", "type_accueil", "type_libelle", "latitude", "longitude", "adresse", "commune_code",
                  "capacites", "surface_ha", "eau_sur_place", "cloture", "abri", "contact_nom", "contact_telephone",
                  "commentaire", "crise", "institution", "valide", "valide_le", "actif", "date_creation", "occupation",
                  "reste_inscrit", "disponible", "confirme_le", "fraicheur"]
        read_only_fields = ["commune_code", "institution", "valide_le", "date_creation", "confirme_le"]

    fraicheur = serializers.SerializerMethodField()

    def get_fraicheur(self, obj):
        return elevage.fraicheur(obj)

    def get_occupation(self, obj):
        return elevage.occupation(obj)

    def get_valide(self, obj):
        return obj.valide_le is not None

    def validate_surface_ha(self, valeur):
        if valeur is not None and (valeur <= 0 or valeur > 10000):
            raise ValidationError("Surface en hectares, entre 0 et 10 000.")
        return valeur

    def validate(self, donnees):
        """Un pré se décrit par sa surface ; des box ou une stabulation par des places en têtes."""
        donnees = super().validate(donnees)
        inst = self.instance
        type_ = donnees.get("type_accueil", inst.type_accueil if inst else "PRE")
        surface = donnees.get("surface_ha", inst.surface_ha if inst else None)
        capacites = donnees.get("capacites", inst.capacites if inst else {}) or {}
        if self.partial and not ({"type_accueil", "surface_ha", "capacites"} & set(donnees)):
            return donnees
        if type_ == "PRE":
            if not surface:
                raise ValidationError({"surface_ha": "Indiquez la surface du pré, en hectares."})
            donnees["capacites"] = {}
        elif type_ == "MIXTE":
            if not surface and not capacites:
                raise ValidationError({"surface_ha": "Indiquez la surface du pré, ou les places dans les bâtiments."})
        elif not capacites:
            raise ValidationError({"capacites": "Indiquez combien de bêtes vos bâtiments peuvent recevoir."})
        return donnees

    def validate_capacites(self, valeur):
        if not isinstance(valeur, dict):
            raise ValidationError("Capacités : {espèce: têtes}.")
        propres = {}
        for espece, nombre in valeur.items():
            if espece not in EspeceElevage.values:
                raise ValidationError(f"Espèce inconnue : {espece}.")
            try:
                nombre = int(nombre)
            except (TypeError, ValueError):
                raise ValidationError(f"Capacité illisible pour {espece}.")
            if nombre > 0:
                propres[espece] = nombre
        return propres


class TransfertAnimauxSerializer(serializers.ModelSerializer):
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)
    sens_libelle = serializers.CharField(source="get_sens_display", read_only=True)
    lot_resume = serializers.SerializerMethodField()
    accueil_nom = serializers.SerializerMethodField()
    equipe_nom = serializers.CharField(source="equipe.name", read_only=True, default=None)
    ecart = serializers.IntegerField(read_only=True)

    class Meta:
        model = TransfertAnimaux
        fields = ["id", "lot", "lot_resume", "crise", "sens", "sens_libelle", "tetes_prevues", "tetes_chargees",
                  "tetes_arrivees", "ecart", "identifiants", "accueil", "accueil_nom", "destination_libre",
                  "offre_transport", "equipe", "equipe_nom", "par_detenteur", "conducteur", "vehicule",
                  "statut", "statut_libelle", "charge_le", "remis_par", "arrive_le", "recu_par", "commentaire",
                  "date_creation"]
        read_only_fields = ["tetes_chargees", "tetes_arrivees", "statut", "charge_le", "arrive_le",
                            "remis_par", "recu_par", "date_creation"]

    def get_lot_resume(self, obj):
        lot = obj.lot
        return {"id": str(lot.id), "espece": lot.espece, "espece_libelle": lot.get_espece_display(),
                "nombre_tetes": lot.nombre_tetes, "nom": lot.nom, "lieu_dit": lot.lieu_dit,
                "latitude": lot.location.y, "longitude": lot.location.x,
                "detenteur_nom": lot.detenteur_nom, "detenteur_telephone": lot.detenteur_telephone}

    def get_accueil_nom(self, obj):
        return obj.accueil.nom if obj.accueil_id else None


class SignalementAnimauxSerializer(_PositionMixin, serializers.ModelSerializer):
    type_libelle = serializers.CharField(source="get_type_signalement_display", read_only=True)
    espece_libelle = serializers.CharField(source="get_espece_display", read_only=True)
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)
    a_une_photo = serializers.SerializerMethodField()

    class Meta:
        model = SignalementAnimaux
        fields = ["id", "type_signalement", "type_libelle", "espece", "espece_libelle", "nombre", "latitude",
                  "longitude", "commune_code", "commentaire", "crise", "lot", "statut", "statut_libelle",
                  "demande", "date_signalement", "a_une_photo", "identifiant_client"]
        read_only_fields = ["commune_code", "lot", "statut", "demande", "date_signalement"]

    def validate_identifiant_client(self, valeur):
        valeur = (valeur or "").strip().lower()
        if valeur and not re.fullmatch(r"[0-9a-f]{6,16}", valeur):
            raise ValidationError("Code d'envoi illisible.")
        return valeur

    def get_a_une_photo(self, obj):
        return bool(obj.photo)


class OrdreSerializer(serializers.ModelSerializer):
    niveau_libelle = serializers.CharField(source="get_niveau_display", read_only=True)
    lignes = serializers.SerializerMethodField()
    bilan = serializers.SerializerMethodField()

    class Meta:
        model = OrdreEvacuationAnimaux
        fields = ["id", "crise", "niveau", "niveau_libelle", "zone", "message", "date_emission", "lignes", "bilan"]

    def _lignes(self, obj):
        if not hasattr(obj, "_lignes_cache"):
            obj._lignes_cache = list(obj.lignes.select_related("lot"))
        return obj._lignes_cache

    def get_lignes(self, obj):
        return [{
            "id": str(l.id), "lot": str(l.lot_id), "espece_libelle": l.lot.get_espece_display(),
            "nombre_tetes": l.lot.nombre_tetes, "lieu_dit": l.lot.lieu_dit, "detenteur_nom": l.lot.detenteur_nom,
            "detenteur_telephone": l.lot.detenteur_telephone, "autonomie": l.lot.autonomie,
            "prevenu_le": l.prevenu_le, "canaux": l.canaux, "reponse": l.reponse,
            "reponse_libelle": l.get_reponse_display() if l.reponse else None, "reponse_le": l.reponse_le,
            "destination": l.destination, "commentaire": l.commentaire,
            "demande": str(l.demande_id) if l.demande_id else None,
        } for l in self._lignes(obj)]

    def get_bilan(self, obj):
        lignes = self._lignes(obj)
        return {
            "lots": len(lignes),
            "prevenus": sum(1 for l in lignes if l.prevenu_le),
            "a_appeler": sum(1 for l in lignes if not l.prevenu_le and not l.reponse),
            "sans_reponse": sum(1 for l in lignes if not l.reponse),
            "besoin_aide": sum(1 for l in lignes if l.reponse == ReponseOrdreAnimaux.BESOIN_AIDE),
            "autonomes": sum(1 for l in lignes if l.reponse == ReponseOrdreAnimaux.AUTONOME),
        }


# ── Vues ──────────────────────────────────────────────────────────────────────────────────

class _Base(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]

    def _env(self):
        return get_active_environment(self.request)

    def _de_ma_zone(self, donnees, *champs):
        """Les objets rattachés (crise, équipe, lieu d'accueil, offre) sont de la zone active :
        rien de la formation ne se mêle à la production, ni l'inverse."""
        for champ in champs:
            objet = donnees.get(champ)
            if objet is not None and getattr(objet, "environment", self._env()) != self._env():
                raise ValidationError({champ: "Référence inconnue."})


def _exiger_pilote(request, crise):
    from . import role_crise
    if not role_crise.est_gestionnaire(request, crise):
        raise PermissionDenied("La décision revient à la collectivité qui pilote la crise.")


class SuiviSerializer(serializers.ModelSerializer):
    conduite_libelle = serializers.CharField(source="get_conduite_display", read_only=True)
    dossier_numero = serializers.CharField(source="dossier.numero", read_only=True, default="")
    dossier_statut = serializers.CharField(source="dossier.get_statut_display", read_only=True, default="")
    equipe_nom = serializers.CharField(source="dossier.equipe.name", read_only=True, default=None)
    prochain_geste = serializers.SerializerMethodField()
    lot_resume = serializers.SerializerMethodField()

    class Meta:
        model = SuiviAnimaux
        fields = ["id", "lot", "lot_resume", "crise", "dossier", "dossier_numero", "dossier_statut", "equipe_nom",
                  "conduite", "conduite_libelle", "note", "decide_le", "dernier_ravitaillement_le", "prochain_geste",
                  "date_creation"]
        read_only_fields = fields

    def get_prochain_geste(self, obj):
        return suivi_elevage.prochain_geste(obj)

    def get_lot_resume(self, obj):
        lot = obj.lot
        return {"espece_libelle": lot.get_espece_display(), "nom": lot.nom, "lieu_dit": lot.lieu_dit,
                "commune_code": lot.commune_code, "nombre_tetes": lot.nombre_tetes, "autonomie": lot.autonomie,
                "autonomie_libelle": lot.get_autonomie_display(), "etat_libelle": lot.get_etat_display(),
                "detenteur_nom": lot.detenteur_nom, "detenteur_telephone": lot.detenteur_telephone,
                "a_un_compte": lot.detenteur_id is not None, "au_domicile": lot.au_domicile, "adresse": lot.adresse, "besoins": elevage.besoins(lot)}


class SuiviAnimauxViewSet(viewsets.ReadOnlyModelViewSet):
    """Le suivi des élevages d'une crise (31/12/2026, core/suivi_elevage.py) : la cellule décide,
    voit le prochain geste et clôt. L'éleveur lit le sien sur sa fiche et dans son dossier."""
    serializer_class = SuiviSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = None

    def get_queryset(self):
        if not est_institutionnel(self.request):
            return SuiviAnimaux.objects.none()
        qs = filter_queryset_to_viewer_zone(self.request, suivi_elevage.ouverts(get_active_environment(self.request)),
                                            champ_par_niveau=_champs_lot("lot__"))
        if self.request.query_params.get("crise"):
            try:
                qs = qs.filter(crise_id=uuid.UUID(self.request.query_params["crise"]))
            except ValueError:
                raise ValidationError({"crise": "Crise inconnue."})
        return qs

    def list(self, request, *args, **kwargs):
        """Le pressé d'abord, puis le plus ancien."""
        lignes = self.get_serializer(self.get_queryset(), many=True).data
        return Response(sorted(lignes, key=lambda l: (not l["prochain_geste"]["presse"], l["date_creation"])))

    def _geste(self, faire, action_code, libelle):
        suivi = self.get_object()
        _exiger_pilote(self.request, suivi.crise)
        try:
            suivi = faire(suivi) or suivi
        except suivi_elevage.DecisionRefusee as refus:
            raise ValidationError({"detail": str(refus)})
        audit_log(self.request, action_code, "SuiviAnimaux", objet_id=suivi.id, crise=suivi.crise,
                  commentaire=f"{libelle} ({suivi.lot.get_espece_display()}, {suivi.lot.nombre_tetes} têtes)")
        return Response(self.get_serializer(SuiviAnimaux.objects.get(pk=suivi.pk)).data)

    @action(detail=True, methods=["post"])
    def decider(self, request, pk=None):
        conduite, note = request.data.get("conduite"), str(request.data.get("note") or "").strip()[:1000]
        return self._geste(lambda s: suivi_elevage.decider(s, conduite, auteur=request.user, note=note,
                                                           institution=_institution(request)),
                           "MODIFICATION", f"Élevage, décision : {conduite}")

    @action(detail=True, methods=["post"])
    def ravitaille(self, request, pk=None):
        """« C'est fait », sans rotation enregistrée : un voisin, l'agent communal, l'éleveur."""
        def faire(suivi):
            if suivi.conduite != "NOURRIR":
                raise suivi_elevage.DecisionRefusee("Décidez d'abord de nourrir ces animaux sur place.")
            suivi_elevage.ravitaille(suivi.lot, suivi.crise, "Ravitaillement fait", request.user)
        return self._geste(faire, "MODIFICATION", "Élevage ravitaillé")

    @action(detail=True, methods=["post"])
    def clore(self, request, pk=None):
        motif = str(request.data.get("motif") or "").strip()[:1000]
        return self._geste(lambda s: suivi_elevage.clore(s, auteur=request.user, motif=motif), "CLOTURE", "Suivi d'élevage clos")


class LotAnimauxViewSet(_Base):
    serializer_class = LotAnimauxSerializer

    def get_queryset(self):
        qs = LotAnimaux.objects.filter(environment=self._env()).prefetch_related("transferts")
        p = self.request.query_params
        if p.get("actifs", "1") == "1":
            qs = qs.filter(actif=True)
        miens = qs.filter(detenteur=self.request.user)
        if p.get("miens") == "1" or not est_institutionnel(self.request):
            return miens
        qs = filter_queryset_to_viewer_zone(self.request, qs) | miens
        if p.get("crise"):
            qs = qs.filter(Q(crise_id=p["crise"]) | Q(commune_code__in=self._communes_crise(p["crise"])))
        if p.get("espece"):
            qs = qs.filter(espece=p["espece"])
        if p.get("etat"):
            qs = qs.filter(etat=p["etat"])
        if p.get("a_verifier") == "1":
            un_an = timezone.localdate().replace(year=timezone.localdate().year - 1)
            qs = qs.filter(Q(date_verification__isnull=True) | Q(date_verification__lt=un_an))
        return qs.distinct()

    def _communes_crise(self, crise_id):
        crise = Crisis.objects.filter(id=crise_id, environment=self._env()).first()
        return [c for c in (crise.zone_communes or []) if c] if crise else []

    def _peut_modifier(self, lot):
        if lot.detenteur_id == self.request.user.id:
            return True
        return est_institutionnel(self.request) and \
            filter_queryset_to_viewer_zone(self.request, LotAnimaux.objects.filter(pk=lot.pk)).exists()

    def perform_create(self, serializer):
        institutionnel = est_institutionnel(self.request)
        pour_autrui = self.request.data.get("pour_autrui") in (True, "true", "1", 1)
        declare_par = self.request.data.get("declare_par")
        if not (institutionnel and pour_autrui):
            declare_par = DeclarantLot.TERRAIN if declare_par == DeclarantLot.TERRAIN else DeclarantLot.DETENTEUR
        elif declare_par not in (DeclarantLot.MAIRIE, DeclarantLot.TERRAIN):
            declare_par = DeclarantLot.MAIRIE
        user = self.request.user
        detenteur = user if declare_par == DeclarantLot.DETENTEUR else None
        extra = {}
        if detenteur is not None:
            extra = {"detenteur_nom": serializer.validated_data.get("detenteur_nom") or user.get_full_name() or user.username,
                     "detenteur_email": serializer.validated_data.get("detenteur_email") or user.email or ""}
        lot = serializer.save(
            environment=self._env(), location=_point(self.request.data), parcelle=_polygone(self.request.data.get("parcelle")),
            detenteur=detenteur, declare_par=declare_par, cree_par=user, institution=_institution(self.request)
            if declare_par != DeclarantLot.DETENTEUR else None, date_verification=timezone.localdate(), **extra,
        )
        elevage.localiser(lot)
        lot.save(update_fields=["commune_code", "epci_code", "departement_code", "region_code"])
        audit_log(self.request, "CREATION", "LotAnimaux", objet_id=lot.id,
                  commentaire=f"Lot d'animaux déclaré ({lot.get_espece_display()}, {lot.nombre_tetes} têtes, "
                              f"{lot.get_declare_par_display().lower()})")
        elevage.avertir_lot_hors_ordre(lot, sauf=self.request.user)

    def perform_update(self, serializer):
        lot = serializer.instance
        if not self._peut_modifier(lot):
            raise PermissionDenied("Ce lot n'est pas dans votre périmètre.")
        extra = {}
        if "latitude" in self.request.data:
            extra["location"] = _point(self.request.data)
        if "parcelle" in self.request.data:
            extra["parcelle"] = _polygone(self.request.data.get("parcelle"))
        lot = serializer.save(date_verification=timezone.localdate(), **extra)
        if "location" in extra:
            elevage.localiser(lot)
            lot.save(update_fields=["commune_code", "epci_code", "departement_code", "region_code"])
        audit_log(self.request, "MODIFICATION", "LotAnimaux", objet_id=lot.id, commentaire="Lot d'animaux mis à jour")
        if "consignes_acces" in self.request.data:
            suivi_elevage.consignes_changees(lot, self.request.user)

    def perform_destroy(self, lot):
        if not self._peut_modifier(lot):
            raise PermissionDenied("Ce lot n'est pas dans votre périmètre.")
        lot.actif = False
        lot.desactive_le = timezone.now()
        lot.save(update_fields=["actif", "desactive_le", "date_maj"])
        audit_log(self.request, "SUPPRESSION", "LotAnimaux", objet_id=lot.id, commentaire="Lot d'animaux retiré du registre")

    def _lot_modifiable(self):
        lot = self.get_object()
        if not self._peut_modifier(lot):
            raise PermissionDenied("Ce lot n'est pas dans votre périmètre.")
        return lot

    def _crise_de(self, lot):
        ident = self.request.data.get("crise") or lot.crise_id
        crise = Crisis.objects.filter(id=ident, environment=self._env(), end_date__isnull=True).first() if ident else None
        if crise is None and lot.commune_code:
            crise = Crisis.objects.filter(environment=self._env(), end_date__isnull=True,
                                          zone_communes__contains=[lot.commune_code]).order_by("-start_date").first()
        return crise

    @action(detail=True, methods=["post"])
    def recupere(self, request, pk=None):
        """« J'ai récupéré mon animal » : plus personne n'a à y aller."""
        lot = self._lot_modifiable()
        if not lot.au_domicile:
            raise ValidationError({"detail": "Cette fiche n'est pas celle d'un animal resté au domicile."})
        try:
            suivi_elevage.recupere(lot, request.user)
        except suivi_elevage.DecisionRefusee as refus:
            raise ValidationError({"detail": str(refus)})
        audit_log(request, "MODIFICATION", "LotAnimaux", objet_id=lot.id, commentaire="Animal récupéré, fiche retirée")
        return Response({"recupere": True})

    @action(detail=True, methods=["post"], url_path="ouvrir-suivi")
    def ouvrir_suivi(self, request, pk=None):
        """Ouvre à la main le dossier de crise d'un élevage du registre."""
        if not est_institutionnel(request):
            raise PermissionDenied("Réservé à la cellule de crise.")
        lot = self._lot_modifiable()
        crise = self._crise_de(lot)
        if crise is None:
            raise ValidationError({"crise": "Choisissez une crise en cours."})
        _exiger_pilote(request, crise)
        suivi, _ = suivi_elevage.ouvrir(lot, crise, auteur=request.user, motif="Ouvert par la cellule")
        audit_log(request, "CREATION", "SuiviAnimaux", objet_id=suivi.id, crise=crise, commentaire="Suivi d'un élevage ouvert")
        return Response(SuiviSerializer(suivi).data, status=status.HTTP_201_CREATED)

    def _demande(self, famille, libelle):
        lot = self._lot_modifiable()
        note = self.request.data.get("note", "")
        crise = self._crise_de(lot)
        if famille == elevage.FAMILLE_RAVITAILLEMENT:
            demande = elevage.demander_ravitaillement(lot, self.request.user, note, crise)
        else:
            demande = elevage.creer_demande(lot, famille, self.request.user, note, crise)
        audit_log(self.request, "CREATION", "Request", objet_id=demande.id, crise=crise,
                  commentaire=f"{libelle} pour un lot d'animaux ({lot.get_espece_display()}, {lot.nombre_tetes} têtes)")
        return Response({"demande": str(demande.id), "crise": str(crise.id) if crise else None},
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def ravitaillement(self, request, pk=None):
        return self._demande(elevage.FAMILLE_RAVITAILLEMENT, "Demande d'eau et de nourriture")

    @action(detail=True, methods=["post"])
    def aide(self, request, pk=None):
        return self._demande(elevage.FAMILLE_EVACUATION, "Demande d'aide à l'évacuation")

    @action(detail=True, methods=["post"])
    def soins(self, request, pk=None):
        return self._demande(elevage.FAMILLE_SOINS, "Demande de soins")

    @action(detail=True, methods=["post"])
    def maintien(self, request, pk=None):
        """Maintien sur place : électricité, groupe, cuves. Un stock donné vaut relevé (il remet
        l'estimation à l'heure)."""
        lot = self._lot_modifiable()
        d = request.data
        champs = ["date_maj"]
        if "electricite" in d:
            if d["electricite"] not in EtatElectricite.values:
                raise ValidationError({"electricite": "État inconnu."})
            lot.electricite = d["electricite"]
            champs.append("electricite")
        for champ in ("groupe_puissance_kva", "groupe_conso_l_h", "carburant_capacite_l", "eau_capacite_l"):
            if champ in d:
                try:
                    valeur = None if d[champ] in (None, "") else float(d[champ])
                except (TypeError, ValueError):
                    raise ValidationError({champ: "Nombre attendu."})
                setattr(lot, champ, int(valeur) if champ == "groupe_puissance_kva" and valeur is not None else valeur)
                champs.append(champ)
        if "eau_potable_requise" in d:
            lot.eau_potable_requise = d["eau_potable_requise"] in (True, "true", "1", 1)
            champs.append("eau_potable_requise")
        if "note" in d:
            lot.mise_a_l_abri = d.get("note") or ""
            champs.append("mise_a_l_abri")
        if lot.etat == "EN_PLACE" and lot.electricite in (EtatElectricite.GROUPE, EtatElectricite.COUPEE):
            lot.etat = "MIS_A_L_ABRI"
            champs.append("etat")
        lot.save(update_fields=champs)
        try:
            carburant = float(d["carburant_stock_l"]) if d.get("carburant_stock_l") not in (None, "") else None
            eau = float(d["eau_stock_l"]) if d.get("eau_stock_l") not in (None, "") else None
        except (TypeError, ValueError):
            raise ValidationError({"detail": "Stocks : nombres attendus."})
        if carburant is not None or eau is not None:
            elevage.releve(lot, carburant_l=carburant, eau_l=eau)
        a = elevage.autonomie(lot)
        audit_log(request, "MODIFICATION", "LotAnimaux", objet_id=lot.id, crise=lot.crise,
                  commentaire=f"Maintien sur place : {lot.get_electricite_display().lower()}"
                              + (f", {a['heures_min']:g} h d'autonomie" if a["heures_min"] is not None else ""))
        return Response(self.get_serializer(lot).data)

    @action(detail=True, methods=["post"])
    def groupe(self, request, pk=None):
        lot = self._lot_modifiable()
        crise = self._crise_de(lot)
        demande = elevage.demander_groupe(lot, request.user, request.data.get("note", ""), crise)
        audit_log(request, "CREATION", "Request", objet_id=demande.id, crise=crise,
                  commentaire="Demande de groupe électrogène pour un élevage")
        return Response({"demande": str(demande.id), "crise": str(crise.id) if crise else None},
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def confirmer(self, request, pk=None):
        lot = self._lot_modifiable()
        lot.date_verification = timezone.localdate()
        lot.save(update_fields=["date_verification", "date_maj"])
        return Response(self.get_serializer(lot).data)

    @action(detail=True, methods=["post"])
    def pertes(self, request, pk=None):
        """Têtes mortes ou perdues (compte cumulé, saisi tel qu'il est)."""
        lot = self._lot_modifiable()
        for champ in ("tetes_mortes", "tetes_perdues"):
            if champ in request.data:
                try:
                    setattr(lot, champ, max(int(request.data[champ]), 0))
                except (TypeError, ValueError):
                    raise ValidationError({champ: "Nombre attendu."})
        if lot.tetes_mortes + lot.tetes_perdues > lot.nombre_tetes:
            raise ValidationError({"detail": "Plus de têtes perdues ou mortes que le lot n'en compte."})
        lot.save(update_fields=["tetes_mortes", "tetes_perdues", "date_maj"])
        audit_log(request, "MODIFICATION", "LotAnimaux", objet_id=lot.id,
                  commentaire=f"Pertes : {lot.tetes_mortes} mortes, {lot.tetes_perdues} perdues")
        suivi_elevage.tracer(lot, lot.crise, f"Pertes : {lot.tetes_mortes} morte(s), {lot.tetes_perdues} perdue(s)",
                             auteur=request.user)
        return Response(self.get_serializer(lot).data)

    @action(detail=True, methods=["post"], url_path="mise-a-l-abri")
    def mise_a_l_abri(self, request, pk=None):
        lot = self._lot_modifiable()
        lot.etat = "MIS_A_L_ABRI" if request.data.get("abri", True) not in (False, "false", 0) else "EN_PLACE"
        if "note" in request.data:
            lot.mise_a_l_abri = request.data.get("note") or ""
        lot.save(update_fields=["etat", "mise_a_l_abri", "date_maj"])
        audit_log(request, "MODIFICATION", "LotAnimaux", objet_id=lot.id, commentaire=f"État : {lot.get_etat_display()}")
        return Response(self.get_serializer(lot).data)

    @action(detail=False, methods=["post"], url_path="importer-installations-classees")
    def importer_installations_classees(self, request):
        """Les élevages ICPE des communes de mon périmètre, en lots à confirmer."""
        if not est_institutionnel(request):
            raise PermissionDenied("Réservé aux collectivités.")
        # Une entreprise ou une structure à accès limité remplissait le registre de la commune
        # avec les coordonnées des exploitants (31/12/2026).
        from .acces_limite import est_limitee, institutions_limitees_de
        sienne = _institution(request)
        if get_effective_role(request) != UserRole.ADMINISTRATOR and (
                sienne is None or est_limitee(sienne) or institutions_limitees_de(request)):
            raise PermissionDenied("Réservé aux collectivités et aux services publics.")
        from .models import Commune
        communes = list(filter_queryset_to_viewer_zone(request, Commune.objects.all(),
                                                       champ_par_niveau={"commune": "code", "epci": "epci_code",
                                                                         "departement": "departement_code",
                                                                         "region": "region_code"})
                        .values_list("code", flat=True)[:2000])
        n = elevage.importer_elevages_icpe(self._env(), communes, _institution(request), request.user)
        audit_log(request, "CREATION", "LotAnimaux", commentaire=f"{n} lot(s) importé(s) des installations classées")
        return Response({"crees": n})

    @action(detail=False, methods=["get"])
    def reference(self, request):
        """Les listes de choix et les besoins par tête, pour les formulaires (web, terrain, APK)."""
        return Response({
            "especes": [{"code": c, "libelle": l, "eau_litres_tete": elevage.BESOINS_PAR_TETE[c][0],
                         "nourriture_kg_tete": elevage.BESOINS_PAR_TETE[c][1]} for c, l in EspeceElevage.choices],
            "autonomies": [{"code": c, "libelle": l} for c, l in AutonomieEvacuation.choices],
            "types_accueil": [{"code": c, "libelle": l} for c, l in TypeAccueilAnimaux.choices],
            "types_signalement": [{"code": c, "libelle": l} for c, l in TypeSignalementAnimaux.choices],
            "reponses_ordre": [{"code": c, "libelle": l} for c, l in ReponseOrdreAnimaux.choices],
            "niveaux_ordre": [{"code": c, "libelle": l} for c, l in NiveauOrdreAnimaux.choices],
            "etats_electricite": [{"code": c, "libelle": l} for c, l in EtatElectricite.choices],
            "natures_livraison": [{"code": c, "libelle": l} for c, l in NatureLivraison.choices],
            "seuil_autonomie_h": elevage.SEUIL_AUTONOMIE_H,
        })


class AccueilAnimauxViewSet(_Base):
    """Lieux d'accueil. Un particulier propose le sien (non validé) ; la collectivité valide,
    et c'est seulement validé qu'il est proposé aux transferts."""
    serializer_class = AccueilAnimauxSerializer

    def get_queryset(self):
        qs = AccueilAnimaux.objects.filter(environment=self._env(), actif=True)
        miens = qs.filter(cree_par=self.request.user)
        if not est_institutionnel(self.request):
            return miens
        qs = filter_queryset_to_viewer_zone(self.request, qs) | miens
        if self.request.query_params.get("valides") == "1":
            qs = qs.filter(valide_le__isnull=False)
        return qs.distinct()

    def perform_create(self, serializer):
        institutionnel = est_institutionnel(self.request)
        accueil = serializer.save(
            environment=self._env(), location=_point(self.request.data), cree_par=self.request.user,
            institution=_institution(self.request) if institutionnel else None,
            # Préparé par la collectivité : validé d'office.
            valide_le=timezone.now() if institutionnel else None, confirme_le=timezone.now(),
            valide_par=self.request.user if institutionnel else None,
        )
        elevage.localiser(accueil)
        accueil.save(update_fields=["commune_code", "epci_code", "departement_code", "region_code"])
        audit_log(self.request, "CREATION", "AccueilAnimaux", objet_id=accueil.id,
                  commentaire="Lieu d'accueil pour animaux " + ("préparé par la collectivité" if institutionnel else "proposé"))

    def _modifiable(self, accueil):
        if accueil.cree_par_id == self.request.user.id:
            return True
        return est_institutionnel(self.request) and filter_queryset_to_viewer_zone(
            self.request, AccueilAnimaux.objects.filter(pk=accueil.pk)).exists()

    def perform_update(self, serializer):
        if not self._modifiable(serializer.instance):
            raise PermissionDenied("Ce lieu n'est pas dans votre périmètre.")
        extra = {"location": _point(self.request.data)} if "latitude" in self.request.data else {}
        accueil = serializer.save(**extra)
        if extra:
            elevage.localiser(accueil)
            accueil.save(update_fields=["commune_code", "epci_code", "departement_code", "region_code"])

    def perform_destroy(self, accueil):
        if not self._modifiable(accueil):
            raise PermissionDenied("Ce lieu n'est pas dans votre périmètre.")
        accueil.actif = False
        accueil.save(update_fields=["actif"])

    @action(detail=True, methods=["post"])
    def confirmer(self, request, pk=None):
        """« Toujours disponible » d'un geste, ou les places libres à jour, ou « plus disponible »."""
        accueil = self.get_object()
        if not self._modifiable(accueil):
            raise PermissionDenied("Ce lieu n'est pas le vôtre.")
        capacites = surface = None
        champs = {k: request.data[k] for k in ("capacites", "surface_ha") if k in request.data}
        if champs:
            s = self.get_serializer(accueil, data=champs, partial=True)
            s.is_valid(raise_exception=True)
            capacites = s.validated_data.get("capacites") if "capacites" in champs else None
            surface = s.validated_data.get("surface_ha")
        disponible = request.data.get("disponible", True) not in (False, "false", 0, "0")
        elevage.confirmer_accueil(accueil, disponible=disponible, capacites=capacites, surface_ha=surface)
        audit_log(request, "MODIFICATION", "AccueilAnimaux", objet_id=accueil.id,
                  commentaire="Accueil d'animaux : " + ("disponibilité confirmée" if disponible else "plus disponible")
                              + (", places mises à jour" if capacites is not None or surface is not None else ""))
        return Response(self.get_serializer(accueil).data)

    @action(detail=True, methods=["post"])
    def valider(self, request, pk=None):
        accueil = self.get_object()
        if not est_institutionnel(request) or not self._modifiable(accueil):
            raise PermissionDenied("Seule la collectivité valide un lieu d'accueil.")
        accueil.valide_le, accueil.valide_par = timezone.now(), request.user
        accueil.save(update_fields=["valide_le", "valide_par"])
        audit_log(request, "MODIFICATION", "AccueilAnimaux", objet_id=accueil.id, commentaire="Lieu d'accueil validé")
        return Response(self.get_serializer(accueil).data)


class TransfertAnimauxViewSet(_Base):
    serializer_class = TransfertAnimauxSerializer
    # Pas de modification après coup : un transfert se crée (contrôles de `perform_create`),
    # puis avance par `avancer`. Se tromper, c'est annuler et recréer.
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        user = self.request.user
        qs = TransfertAnimaux.objects.filter(environment=self._env()).select_related("lot", "accueil", "equipe")
        a_moi = qs.filter(Q(lot__detenteur=user) | Q(offre_transport__author=user) | Q(equipe__members=user)
                          | Q(equipe__leader=user))
        if est_institutionnel(self.request):
            qs = filter_queryset_to_viewer_zone(self.request, qs, champ_par_niveau=_champs_lot("lot__")) | a_moi
        else:
            qs = a_moi
        p = self.request.query_params
        if p.get("lot"):
            qs = qs.filter(lot_id=p["lot"])
        if p.get("crise"):
            qs = qs.filter(crise_id=p["crise"])
        if p.get("en_cours") == "1":
            qs = qs.filter(statut__in=[StatutTransfert.PREVU, StatutTransfert.CHARGE, StatutTransfert.EN_ROUTE])
        return qs.distinct()

    def perform_create(self, serializer):
        lot = serializer.validated_data["lot"]
        if lot.environment != self._env():
            raise ValidationError({"lot": "Lot inconnu."})
        detenteur = lot.detenteur_id == self.request.user.id
        if not (detenteur or (est_institutionnel(self.request) and filter_queryset_to_viewer_zone(
                self.request, LotAnimaux.objects.filter(pk=lot.pk)).exists())):
            raise PermissionDenied("Ce lot n'est pas dans votre périmètre.")
        self._de_ma_zone(serializer.validated_data, "crise", "accueil", "equipe", "offre_transport")
        if serializer.validated_data["tetes_prevues"] < 1 or serializer.validated_data["tetes_prevues"] > lot.nombre_tetes:
            raise ValidationError({"tetes_prevues": f"Entre 1 et {lot.nombre_tetes} têtes."})
        accueil = serializer.validated_data.get("accueil")
        if accueil is not None and accueil.valide_le is None:
            raise ValidationError({"accueil": "Ce lieu d'accueil n'est pas encore validé par la collectivité."})
        if accueil is not None and not accueil.disponible and serializer.validated_data.get("sens", "ALLER") == "ALLER":
            raise ValidationError({"accueil": "Ce lieu d'accueil s'est déclaré indisponible."})
        transfert = serializer.save(environment=self._env(), cree_par=self.request.user,
                                    crise=serializer.validated_data.get("crise") or lot.crise,
                                    par_detenteur=serializer.validated_data.get("par_detenteur", False) or (
                                        detenteur and not est_institutionnel(self.request)))
        audit_log(self.request, "CREATION", "TransfertAnimaux", objet_id=transfert.id, crise=transfert.crise,
                  commentaire=f"Transfert prévu : {transfert.tetes_prevues} têtes ({lot.get_espece_display()}), "
                              f"{transfert.get_sens_display().lower()}")
        suivi_elevage.tracer(lot, transfert.crise, f"Voyage prévu ({transfert.get_sens_display().lower()}) : "
                             f"{transfert.tetes_prevues} tête(s)", auteur=self.request.user)

    @action(detail=True, methods=["post"])
    def avancer(self, request, pk=None):
        transfert = self.get_object()
        tetes = request.data.get("tetes")
        try:
            tetes = int(tetes) if tetes not in (None, "") else None
        except (TypeError, ValueError):
            raise ValidationError({"tetes": "Nombre attendu."})
        try:
            elevage.avancer_transfert(transfert, request.data.get("statut"), tetes=tetes,
                                      personne=request.data.get("personne", ""), auteur=request.user)
        except elevage.TransfertRefuse as refus:
            raise ValidationError({"detail": str(refus)})
        audit_log(request, "MODIFICATION", "TransfertAnimaux", objet_id=transfert.id, crise=transfert.crise,
                  commentaire=f"Transfert : {transfert.get_statut_display().lower()}"
                              + (f" ({transfert.tetes_arrivees} têtes arrivées sur {transfert.tetes_chargees})"
                                 if transfert.statut == StatutTransfert.ARRIVE else ""))
        return Response(self.get_serializer(transfert).data)


class LivraisonAnimauxSerializer(serializers.ModelSerializer):
    nature_libelle = serializers.CharField(source="get_nature_display", read_only=True)
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)
    equipe_nom = serializers.CharField(source="equipe.name", read_only=True, default=None)
    lot_resume = serializers.SerializerMethodField()

    class Meta:
        model = LivraisonAnimaux
        fields = ["id", "lot", "lot_resume", "crise", "nature", "nature_libelle", "quantite", "quantite_livree",
                  "prevue_pour", "offre", "equipe", "equipe_nom", "conducteur", "vehicule", "provenance", "statut",
                  "statut_libelle", "parti_le", "livree_le", "recu_par", "commentaire", "date_creation"]
        read_only_fields = ["quantite_livree", "statut", "parti_le", "livree_le", "recu_par", "date_creation"]

    def get_lot_resume(self, obj):
        lot = obj.lot
        return {"id": str(lot.id), "espece_libelle": lot.get_espece_display(), "nombre_tetes": lot.nombre_tetes,
                "nom": lot.nom, "lieu_dit": lot.lieu_dit, "latitude": lot.location.y, "longitude": lot.location.x,
                "detenteur_nom": lot.detenteur_nom, "detenteur_telephone": lot.detenteur_telephone,
                "eau_potable_requise": lot.eau_potable_requise}


class LivraisonAnimauxViewSet(_Base):
    """Les rotations des norias (eau, gazole, fourrage, pose d'un groupe) vers les élevages
    maintenus sur place. Le chauffeur (son équipe, ou l'auteur de l'offre de citerne) les
    avance depuis le terrain."""
    serializer_class = LivraisonAnimauxSerializer
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        user = self.request.user
        qs = LivraisonAnimaux.objects.filter(environment=self._env()).select_related("lot", "equipe")
        a_moi = qs.filter(Q(lot__detenteur=user) | Q(offre__author=user) | Q(equipe__members=user) | Q(equipe__leader=user))
        if est_institutionnel(self.request):
            qs = filter_queryset_to_viewer_zone(self.request, qs, champ_par_niveau=_champs_lot("lot__")) | a_moi
        else:
            qs = a_moi
        p = self.request.query_params
        if p.get("lot"):
            qs = qs.filter(lot_id=p["lot"])
        if p.get("crise"):
            qs = qs.filter(crise_id=p["crise"])
        if p.get("en_cours") == "1":
            qs = qs.filter(statut__in=[StatutLivraison.PREVUE, StatutLivraison.EN_ROUTE])
        return qs.distinct()

    def perform_create(self, serializer):
        if not est_institutionnel(self.request):
            raise PermissionDenied("Les norias s'organisent depuis la cellule de crise.")
        lot = serializer.validated_data["lot"]
        if lot.environment != self._env() or not filter_queryset_to_viewer_zone(
                self.request, LotAnimaux.objects.filter(pk=lot.pk)).exists():
            raise PermissionDenied("Ce lot n'est pas dans votre périmètre.")
        self._de_ma_zone(serializer.validated_data, "crise", "equipe", "offre")
        quantite = serializer.validated_data.get("quantite")
        if quantite is not None and quantite < 0:
            raise ValidationError({"quantite": "La quantité ne peut pas être négative."})
        livraison = serializer.save(environment=self._env(), cree_par=self.request.user,
                                    crise=serializer.validated_data.get("crise") or lot.crise)
        audit_log(self.request, "CREATION", "LivraisonAnimaux", objet_id=livraison.id, crise=livraison.crise,
                  commentaire=f"Livraison prévue : {livraison.get_nature_display().lower()}"
                              + (f", {livraison.quantite:g}" if livraison.quantite else ""))
        suivi_elevage.tracer(lot, livraison.crise, f"{livraison.get_nature_display()} : livraison prévue",
                             auteur=self.request.user)

    @action(detail=True, methods=["post"])
    def avancer(self, request, pk=None):
        livraison = self.get_object()
        quantite = request.data.get("quantite")
        try:
            quantite = float(quantite) if quantite not in (None, "") else None
        except (TypeError, ValueError):
            raise ValidationError({"quantite": "Nombre attendu."})
        try:
            elevage.avancer_livraison(livraison, request.data.get("statut"), quantite=quantite, auteur=request.user,
                                      personne=request.data.get("personne", ""))
        except elevage.LivraisonRefusee as refus:
            raise ValidationError({"detail": str(refus)})
        audit_log(request, "MODIFICATION", "LivraisonAnimaux", objet_id=livraison.id, crise=livraison.crise,
                  commentaire=f"Livraison {livraison.get_nature_display().lower()} : {livraison.get_statut_display().lower()}")
        return Response(self.get_serializer(livraison).data)

    @action(detail=False, methods=["get"])
    def citernes(self, request):
        """Les citernes (eau ou carburant) et groupes proposés dans mon périmètre, pour armer une
        noria. ?nature=EAU|GAZOLE|GROUPE."""
        if not est_institutionnel(request):
            raise PermissionDenied()
        nature = request.query_params.get("nature", "EAU")
        qs = filter_queryset_to_viewer_zone(request, Offer.objects.filter(environment=self._env()))
        if nature == "GROUPE":
            qs = qs.filter(Q(materiel_catalogue__nom__icontains="groupe") | Q(offer_type__type__icontains="groupe"))
        else:
            qs = qs.filter(materiel_type="CUVE", cuve_contenu="EAU" if nature == "EAU" else "CARBURANT")
        return Response([{"id": str(o.id), "titre": o.title, "quantite": o.quantite, "commune_code": o.commune_code,
                          "latitude": o.location.y if o.location else None,
                          "longitude": o.location.x if o.location else None} for o in qs[:200]])


class SignalementAnimauxViewSet(_Base):
    serializer_class = SignalementAnimauxSerializer
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        qs = SignalementAnimaux.objects.filter(environment=self._env())
        miens = qs.filter(signale_par=self.request.user)
        if not est_institutionnel(self.request):
            return miens
        qs = filter_queryset_to_viewer_zone(self.request, qs) | miens
        if self.request.query_params.get("ouverts") == "1":
            qs = qs.exclude(statut=StatutSignalementAnimaux.CLOS)
        if self.request.query_params.get("crise"):
            qs = qs.filter(crise_id=self.request.query_params["crise"])
        return qs.distinct()

    def create(self, request, *args, **kwargs):
        """Le code unique de l'envoi : déjà arrivé (par la radio, ou un premier envoi dont
        l'accusé s'est perdu), on rend l'existant — et on y joint la photo si elle manquait."""
        ident = (request.data.get("identifiant_client") or "").strip().lower()
        if ident:
            existant = SignalementAnimaux.objects.filter(environment=self._env(), signale_par=request.user,
                                                         identifiant_client=ident).first()
            if existant is not None:
                photo = request.FILES.get("photo")
                if photo and not existant.photo:
                    existant.photo = photo
                    existant.save(update_fields=["photo"])
                return Response(self.get_serializer(existant).data, status=status.HTTP_200_OK)
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        self._de_ma_zone(serializer.validated_data, "crise")
        signalement = serializer.save(environment=self._env(), location=_point(self.request.data),
                                      signale_par=self.request.user, photo=self.request.FILES.get("photo"))
        elevage.localiser(signalement)
        signalement.crise = signalement.crise or elevage.crise_de_la_commune(signalement.commune_code, signalement.environment)
        signalement.save(update_fields=["commune_code", "epci_code", "departement_code", "region_code", "crise"])
        audit_log(self.request, "CREATION", "SignalementAnimaux", objet_id=signalement.id, crise=signalement.crise,
                  commentaire=f"{signalement.get_type_signalement_display()} : {signalement.nombre} "
                              f"({signalement.get_espece_display()})")

    @action(detail=True, methods=["get"])
    def candidats(self, request, pk=None):
        if not est_institutionnel(request):
            raise PermissionDenied()
        return Response(LotAnimauxSerializer(elevage.rapprocher(self.get_object()), many=True,
                                             context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def traiter(self, request, pk=None):
        """Rapprocher d'un lot, prendre en charge (ouvre la demande qui convient : soins pour un
        blessé, enlèvement pour des morts, capture pour des divagants), clore."""
        if not est_institutionnel(request):
            raise PermissionDenied("Réservé à la cellule de crise.")
        s = self.get_object()
        if request.data.get("lot"):
            try:
                lot = filter_queryset_to_viewer_zone(request, LotAnimaux.objects.filter(
                    id=request.data["lot"], environment=self._env())).first()
            except (TypeError, ValueError, DjangoValidationError):
                lot = None
            if lot is None:
                raise ValidationError({"lot": "Lot inconnu."})
            # Les morts ne se comptent qu'au premier rapprochement : un second appel (double
            # appui, second agent) retirait deux fois les bêtes du lot.
            deja_rapproche = s.lot_id == lot.id
            s.lot, s.statut = lot, StatutSignalementAnimaux.RAPPROCHE
            if s.type_signalement == TypeSignalementAnimaux.MORT and not deja_rapproche:
                lot.tetes_mortes = min(lot.tetes_mortes + s.nombre, lot.nombre_tetes)
                lot.save(update_fields=["tetes_mortes", "date_maj"])
        if request.data.get("prendre_en_charge") and s.demande_id is None:
            famille = {TypeSignalementAnimaux.BLESSE: elevage.FAMILLE_SOINS,
                       TypeSignalementAnimaux.DIVAGANT: elevage.FAMILLE_EVACUATION}.get(s.type_signalement,
                                                                                         elevage.FAMILLE_AUTRE)
            cible = s.lot or LotAnimaux(espece=s.espece, nombre_tetes=s.nombre, location=s.location,
                                       commune_code=s.commune_code, environment=s.environment, crise=s.crise)
            if s.lot is None:
                cible.pk = None
            demande = elevage.creer_demande(cible, famille, request.user,
                                            f"{s.get_type_signalement_display()} — {s.commentaire}".strip(" —"),
                                            s.crise) if s.lot else _demande_sans_lot(s, famille, request.user)
            s.demande, s.statut = demande, StatutSignalementAnimaux.PRIS_EN_CHARGE
        if request.data.get("clore"):
            s.statut = StatutSignalementAnimaux.CLOS
        s.save()
        audit_log(request, "MODIFICATION", "SignalementAnimaux", objet_id=s.id, crise=s.crise,
                  commentaire=f"Signalement d'animaux : {s.get_statut_display().lower()}")
        return Response(self.get_serializer(s).data)


def _demande_sans_lot(signalement, famille, auteur):
    """Animaux sans détenteur connu : la demande porte la position et l'espèce, sans lot."""
    import uuid as _uuid

    from .classement import choisir, competences_pour_demande
    from .models import CATEGORIE_PAR_ESPECE, Dossier, Request, RequestType
    from .views import populate_dossier_participants_and_notify, resolve_besoin_for_request

    type_ = (RequestType.objects.filter(code=famille, parent__isnull=True, actif=True).first()
             or RequestType.objects.filter(code="AUTRE", parent__isnull=True).first())
    demande = Request.objects.create(
        title=f"{signalement.get_type_signalement_display()} : {signalement.nombre} "
              f"({signalement.get_espece_display().split(' (')[0].lower()})"[:150],
        description=signalement.commentaire or None, first_name_request=auteur.first_name or "Cellule",
        last_name_request=auteur.last_name or "", email_request=auteur.email or "", phone_request="",
        request_type=type_, crisis=signalement.crise, author=auteur, location=signalement.location,
        commune_code=signalement.commune_code, beneficiaire="ANIMAUX",
        categorie_animaux=CATEGORIE_PAR_ESPECE.get(signalement.espece, "AUTRES"), nombre_animaux=signalement.nombre,
        environment=signalement.environment,
    )
    if signalement.crise is not None:
        competence, equipe = choisir(signalement.crise, competences_pour_demande(demande), demande)
        dossier = Dossier.objects.create(
            numero=f"DOS-{_uuid.uuid4().hex[:8].upper()}", crise=signalement.crise, competence=competence,
            besoin=resolve_besoin_for_request(demande), equipe=equipe, demande=demande, titre=demande.title,
            description="", statut=Dossier.Statut.EN_ATTENTE_AFFECTATION, environment=signalement.environment,
        )
        populate_dossier_participants_and_notify(dossier, equipe=equipe)
    return demande


class OrdreAnimauxViewSet(viewsets.ReadOnlyModelViewSet):
    """Ordres d'évacuation : émis par la cellule, lus par elle ; le détenteur répond par
    `LigneOrdreReponseView` et voit son ordre sur sa fiche de lot."""
    serializer_class = OrdreSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        if not est_institutionnel(self.request):
            return OrdreEvacuationAnimaux.objects.none()
        from . import role_crise
        env = get_active_environment(self.request)
        qs = OrdreEvacuationAnimaux.objects.filter(environment=env)
        # Noms, téléphones et lieux-dits des éleveurs : ceux de ma zone, ou que ma structure a
        # émis (22/12/2026 : toute institution lisait ceux de tout le pays).
        if get_effective_role(self.request) != UserRole.ADMINISTRATOR:
            lots = filter_queryset_to_viewer_zone(self.request, LotAnimaux.objects.filter(environment=env))
            qs = qs.filter(Q(lignes__lot__in=lots.values("pk"))
                           | Q(institution_id__in=role_crise.institutions_de(self.request))).distinct()
        if self.request.query_params.get("crise"):
            qs = qs.filter(crise_id=self.request.query_params["crise"])
        return qs

    def create(self, request):
        if not est_institutionnel(request):
            raise PermissionDenied("Réservé à la cellule de crise.")
        env = get_active_environment(request)
        crise = Crisis.objects.filter(id=request.data.get("crise"), environment=env, end_date__isnull=True).first()
        if crise is None:
            raise ValidationError({"crise": "Choisissez une crise en cours."})
        from . import role_crise
        if not role_crise.est_gestionnaire(request, crise):
            raise PermissionDenied("Un ordre d'évacuation est émis par la collectivité qui pilote la crise.")
        niveau = request.data.get("niveau")
        if niveau not in NiveauOrdreAnimaux.values:
            raise ValidationError({"niveau": "Niveau inconnu."})
        try:
            zone = (Zone.objects.filter(id=request.data.get("zone"), environment=env).first()
                    if request.data.get("zone") else None)
        except (TypeError, ValueError, DjangoValidationError):
            zone = None
        if request.data.get("zone") and zone is None:
            raise ValidationError({"zone": "Zone inconnue."})
        perimetre = _polygone(request.data.get("perimetre"))
        lots = request.data.get("lots") or None
        # Les lots visés, toujours ramenés à ma zone. Une liste choisie mais entièrement hors zone
        # devenait vide, donc « pas de choix », et l'ordre partait à TOUS les lots (22/12/2026).
        vises = elevage.lots_vises(env, zone=zone, perimetre=perimetre, lots=lots,
                                   communes=[c for c in (crise.zone_communes or []) if c])
        visibles = filter_queryset_to_viewer_zone(
            request, LotAnimaux.objects.filter(id__in=[l.id for l in vises], environment=env))
        lots = [str(i) for i in visibles.values_list("id", flat=True)]
        if request.data.get("lots") and not lots:
            raise ValidationError({"lots": "Aucun des lots choisis n'est dans votre zone."})
        # Le même ordre renvoyé dans la minute (double appui, réponse perdue) rend le premier :
        # les éleveurs ne reçoivent pas deux fois « évacuation demandée ».
        recent = (OrdreEvacuationAnimaux.objects.filter(
            crise=crise, niveau=niveau, emis_par=request.user, environment=env,
            date_emission__gte=timezone.now() - datetime.timedelta(seconds=60)).order_by("-date_emission").first())
        if recent is not None and {str(i) for i in recent.lignes.values_list("lot_id", flat=True)} == set(lots):
            return Response(self.get_serializer(recent).data, status=status.HTTP_200_OK)
        ordre = elevage.emettre_ordre(crise, niveau, auteur=request.user, institution=_institution(request),
                                      zone=zone, perimetre=perimetre, lots=lots, message=request.data.get("message", ""))
        audit_log(request, "CREATION", "OrdreEvacuationAnimaux", objet_id=ordre.id, crise=crise,
                  commentaire=f"Ordre « {ordre.get_niveau_display()} » pour {ordre.lignes.count()} lot(s) d'animaux")
        return Response(self.get_serializer(ordre).data, status=status.HTTP_201_CREATED)


class ReponseOrdreView(APIView):
    """POST /api/animaux/reponse-ordre/ {ligne, reponse, destination?, commentaire?} — le détenteur
    répond, ou la mairie pour lui (après l'avoir eu au téléphone)."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        ligne = LotOrdreAnimaux.objects.select_related("lot", "ordre", "ordre__crise").filter(
            id=request.data.get("ligne"), environment=get_active_environment(request)).first()
        if ligne is None:
            raise ValidationError({"ligne": "Ordre inconnu."})
        a_moi = ligne.lot.detenteur_id == request.user.id
        if not a_moi and not (est_institutionnel(request) and filter_queryset_to_viewer_zone(
                request, LotAnimaux.objects.filter(pk=ligne.lot_id)).exists()):
            raise PermissionDenied("Ce lot n'est pas le vôtre.")
        reponse = request.data.get("reponse")
        if reponse not in ReponseOrdreAnimaux.values:
            raise ValidationError({"reponse": "Réponse inconnue."})
        elevage.repondre(ligne, reponse, auteur=request.user, destination=request.data.get("destination", ""),
                         commentaire=request.data.get("commentaire", ""))
        audit_log(request, "MODIFICATION", "LotOrdreAnimaux", objet_id=ligne.id, crise=ligne.ordre.crise,
                  commentaire=f"Réponse à l'ordre : {ligne.get_reponse_display()}"
                              + ("" if a_moi else " (saisie par la collectivité)"))
        return Response({"reponse": ligne.reponse, "demande": str(ligne.demande_id) if ligne.demande_id else None})


class SyntheseAnimauxView(APIView):
    """GET /api/animaux/synthese/?crise= — chiffres par espèce, ordres, transferts, accueils."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if not est_institutionnel(request):
            raise PermissionDenied()
        env = get_active_environment(request)
        crise = Crisis.objects.filter(id=request.query_params.get("crise"), environment=env).first()
        if crise is None:
            raise ValidationError({"crise": "Indiquez la crise."})
        communes = [c for c in (crise.zone_communes or []) if c]
        lots = filter_queryset_to_viewer_zone(request, LotAnimaux.objects.filter(
            Q(crise=crise) | Q(commune_code__in=communes), environment=env, actif=True)).distinct()
        resume = elevage.synthese(crise, lots)
        accueils = filter_queryset_to_viewer_zone(request, AccueilAnimaux.objects.filter(
            environment=env, actif=True, valide_le__isnull=False)).filter(Q(crise=crise) | Q(crise__isnull=True))
        resume["accueils"] = [{"id": str(a.id), "nom": a.nom, "disponible": a.disponible,
                               "a_confirmer": elevage.fraicheur(a)["a_confirmer"], **elevage.occupation(a)} for a in accueils]
        resume["melanges"] = [a for a in resume["accueils"] if a["melanges"]]
        resume["maintenus"] = elevage.maintenus(lots.prefetch_related("livraisons"))
        livraisons = LivraisonAnimaux.objects.filter(crise=crise, environment=env)
        resume["livraisons"] = {
            "en_cours": livraisons.filter(statut__in=[StatutLivraison.PREVUE, StatutLivraison.EN_ROUTE]).count(),
            "eau_livree_l": round(sum(l.quantite_livree or 0 for l in livraisons.filter(nature="EAU", statut="LIVREE"))),
            "gazole_livre_l": round(sum(l.quantite_livree or 0 for l in livraisons.filter(nature="GAZOLE", statut="LIVREE"))),
            "rotations": livraisons.filter(statut="LIVREE").count(),
        }
        resume["signalements_ouverts"] = filter_queryset_to_viewer_zone(request, SignalementAnimaux.objects.filter(
            environment=env, crise=crise).exclude(statut=StatutSignalementAnimaux.CLOS)).count()
        return Response(resume)
