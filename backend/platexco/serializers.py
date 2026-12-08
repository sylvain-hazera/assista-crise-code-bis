from rest_framework import serializers

from core.models import ContactInstitution, DepotStock, User
from core.permissions import get_active_environment

from .models import Annonce, Creneau, Disponibilite, Echange, EtatEchange, TypeAnnonce


class CreneauSerializer(serializers.ModelSerializer):
    class Meta:
        model = Creneau
        fields = ["id", "debut", "fin"]

    def validate(self, data):
        if data["fin"] < data["debut"]:
            raise serializers.ValidationError("La fin de la période précède son début.")
        return data


class CollectiviteCourteSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    nom = serializers.CharField()
    commune_nom = serializers.CharField(allow_null=True)
    departement_code = serializers.CharField(allow_null=True)


class AnnonceSerializer(serializers.ModelSerializer):
    institution = CollectiviteCourteSerializer(read_only=True)
    photos = serializers.SerializerMethodField()
    creneaux = CreneauSerializer(many=True, read_only=True)
    distance_km = serializers.SerializerMethodField()
    position = serializers.SerializerMethodField()
    est_a_nous = serializers.SerializerMethodField()
    type_libelle = serializers.CharField(source="get_type_display", read_only=True)
    nature_libelle = serializers.CharField(source="get_nature_display", read_only=True)
    categorie_libelle = serializers.CharField(source="get_categorie_display", read_only=True)
    lieu_stockage = serializers.PrimaryKeyRelatedField(
        queryset=DepotStock.objects.all(), required=False, allow_null=True)
    lieu_stockage_nom = serializers.SerializerMethodField()
    contact = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True)
    lieu_stockage_adresse = serializers.SerializerMethodField()

    class Meta:
        model = Annonce
        fields = [
            "id", "institution", "type", "type_libelle", "nature", "nature_libelle",
            "categorie", "categorie_libelle", "titre", "description", "quantite", "etoiles",
            "contrepartie_souhaitee", "disponibilite", "delai_jours",
            "mobilisable_crise", "lieu_stockage", "lieu_stockage_nom", "lieu_stockage_adresse",
            "contact", "contact_nom", "contact_fonction", "contact_telephone", "contact_email",
            "etat", "cree_le", "modifie_le", "publiee_le", "photos", "creneaux",
            "distance_km", "position", "est_a_nous",
        ]
        read_only_fields = ["etat", "cree_le", "modifie_le", "publiee_le"]

    def get_photos(self, obj):
        return [{"id": str(p.id), "url": f"/api/platexco/photos/{p.id}/"} for p in obj.photos.all()]

    def get_distance_km(self, obj):
        return self.context.get("distances", {}).get(obj.institution_id)

    def get_position(self, obj):
        """[lon, lat] du centre de la commune de la collectivite (donnee publique du referentiel),
        jamais l'adresse ou le lieu de remise ; None si la commune est inconnue."""
        centre = self.context.get("positions", {}).get(obj.institution.commune_code)
        return [centre[1], centre[0]] if centre else None

    def get_est_a_nous(self, obj):
        regard = self.context.get("collectivite")
        return bool(regard and obj.institution_id == regard.id)

    def get_lieu_stockage_nom(self, obj):
        return obj.lieu_stockage.nom if obj.lieu_stockage_id else None

    def get_lieu_stockage_adresse(self, obj):
        """L'adresse (chiffree) ne sort que pour la collectivite qui publie."""
        if obj.lieu_stockage_id and self.get_est_a_nous(obj):
            return obj.lieu_stockage.adresse or ""
        return None

    def validate_contact(self, utilisateur):
        regard = self.context.get("collectivite")
        if utilisateur is not None and (regard is None or not ContactInstitution.objects.filter(
                institution=regard, utilisateur=utilisateur, actif=True).exists()):
            raise serializers.ValidationError("Ce contact ne figure pas dans l'annuaire de votre collectivité.")
        return utilisateur

    def validate_lieu_stockage(self, lieu):
        regard = self.context.get("collectivite")
        if lieu is not None and (regard is None or lieu.institution_id != regard.id
                                 or lieu.point_id is not None or not lieu.actif
                                 or lieu.environment != get_active_environment(self.context["request"])):
            raise serializers.ValidationError("Ce lieu de stockage n'est pas un lieu de votre collectivité.")
        return lieu

    def validate(self, data):
        type_ = data.get("type", getattr(self.instance, "type", None))
        dispo = data.get("disponibilite", getattr(self.instance, "disponibilite", Disponibilite.IMMEDIATE))
        delai = data.get("delai_jours", getattr(self.instance, "delai_jours", None))
        if dispo == Disponibilite.DELAI and not delai:
            raise serializers.ValidationError({"delai_jours": "Indiquez le délai en jours."})
        if type_ == TypeAnnonce.DON and data.get("nature") == "SERVICE":
            raise serializers.ValidationError({"nature": "Un service se prête ou s'échange, il ne se donne pas."})
        return data


class EchangeSerializer(serializers.ModelSerializer):
    fournisseur = CollectiviteCourteSerializer(read_only=True)
    beneficiaire = CollectiviteCourteSerializer(read_only=True)
    annonce_id = serializers.UUIDField(required=False, allow_null=True)
    beneficiaire_id = serializers.UUIDField(write_only=True, required=False)
    crise_id = serializers.UUIDField(required=False, allow_null=True)
    crise_nom = serializers.SerializerMethodField()
    type_libelle = serializers.CharField(source="get_type_display", read_only=True)
    etat_libelle = serializers.CharField(source="get_etat_display", read_only=True)
    sens = serializers.SerializerMethodField()
    a_valider_par_nous = serializers.SerializerMethodField()
    nous_avons_valide = serializers.SerializerMethodField()

    class Meta:
        model = Echange
        fields = [
            "id", "annonce_id", "fournisseur", "beneficiaire", "beneficiaire_id",
            "titre", "type", "type_libelle", "nature", "categorie", "etoiles",
            "contrepartie", "etoiles_contrepartie", "debut", "fin", "message",
            "crise_id", "crise_nom", "etat", "etat_libelle", "propose_le",
            "valide_fournisseur_le", "valide_beneficiaire_le", "date_effet", "motif",
            "sens", "a_valider_par_nous", "nous_avons_valide",
        ]
        read_only_fields = ["titre", "type", "nature", "categorie", "etat", "propose_le",
                            "valide_fournisseur_le", "valide_beneficiaire_le", "date_effet", "motif"]
        extra_kwargs = {"etoiles": {"required": False}}

    def get_crise_nom(self, obj):
        return obj.crise.name if obj.crise_id else None

    def _cote(self, obj):
        regard = self.context.get("collectivite")
        if regard is None:
            return None
        if obj.fournisseur_id == regard.id:
            return "fournisseur"
        if obj.beneficiaire_id == regard.id:
            return "beneficiaire"
        return None

    def get_sens(self, obj):
        return {"fournisseur": "FOURNI", "beneficiaire": "RECU"}.get(self._cote(obj))

    def get_nous_avons_valide(self, obj):
        cote = self._cote(obj)
        return bool(cote and getattr(obj, f"valide_{cote}_le"))

    def get_a_valider_par_nous(self, obj):
        cote = self._cote(obj)
        return bool(cote and obj.etat == EtatEchange.PROPOSE and not getattr(obj, f"valide_{cote}_le"))

    def validate(self, data):
        if data.get("debut") and data.get("fin") and data["fin"] < data["debut"]:
            raise serializers.ValidationError({"fin": "La fin précède le début."})
        return data
