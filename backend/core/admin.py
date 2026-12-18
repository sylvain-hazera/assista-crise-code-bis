from django.contrib import admin

from django.contrib.gis.admin import GISModelAdmin
from .models import (
    CanalAlerte, Departement, DiffusionAlerteRadio, PasserelleAlerte,
    User, Crisis, Request, Offer, Information,
    RequestType, OfferType, InformationType,
    InstitutionType,
    Institution,
    RoleOperationnel,
    ContactInstitution,
    InstitutionDomaine,
    InstitutionCompetence,
    AffectationRoleOperationnel,
    DisponibiliteOperationnelle,
    DelegationCompetence,
    PointType,
    PointOperationnel,
    AuditAction,
    AuditLog,
    CompagnonMeshCore,
    NoeudMeshUtilisateur,
    MessageMeshLog,
    RelaisMeshCore,
    CanalMeshCore,
    MessageCanalMeshCore,
    ContactMeshCore,
)


@admin.register(Crisis)
class CrisisAdmin(GISModelAdmin):
    """Admin pour les crises"""
    list_display = ('name', 'start_date', 'validator')
    search_fields = ('name',)

@admin.register(Request)
class RequestAdmin(GISModelAdmin):
    """Admin pour les demandes d'aide"""
    list_display = ('title', 'status', 'request_type', 'author')
    list_filter = ('status', 'request_type')

@admin.register(Offer)
class OfferAdmin(GISModelAdmin):
    """Admin pour les offres d'aide"""
    list_display = ('title', 'status', 'offer_type', 'author')
    list_filter = ('status', 'offer_type')

@admin.register(Information)
class InformationAdmin(GISModelAdmin):
    """Admin pour les informations"""
    list_display = ('title', 'status', 'information_type')


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    """Admin pour les utilisateurs"""
    list_display = ('username', 'email', 'type', 'affected_crisis')
    list_filter = ('type',)

admin.site.register(RequestType)
admin.site.register(OfferType)
admin.site.register(InformationType)
admin.site.register(InstitutionType)
admin.site.register(Institution)
admin.site.register(RoleOperationnel)
admin.site.register(InstitutionCompetence)
admin.site.register(AffectationRoleOperationnel)
admin.site.register(DisponibiliteOperationnelle)
admin.site.register(DelegationCompetence)
admin.site.register(PointType)
admin.site.register(PointOperationnel)
admin.site.register(AuditAction)
admin.site.register(AuditLog)
admin.site.register(ContactInstitution)
admin.site.register(InstitutionDomaine)



@admin.register(CompagnonMeshCore)
class CompagnonMeshCoreAdmin(admin.ModelAdmin):
    """Config rapide pour la phase de test MeshCore (voir meshcore-bridge/) — pas encore de
    page Angular dédiée tant que le matériel n'a pas confirmé l'usage."""
    list_display = ('nom', 'connexion_type', 'institution', 'actif', 'dernier_etat', 'derniere_connexion')
    list_filter = ('connexion_type', 'actif', 'dernier_etat')
    readonly_fields = ('pubkey_hex', 'derniere_connexion', 'dernier_etat', 'derniere_erreur', 'date_creation')


@admin.register(NoeudMeshUtilisateur)
class NoeudMeshUtilisateurAdmin(admin.ModelAdmin):
    list_display = ('pubkey_hex', 'utilisateur', 'nom_noeud', 'actif')
    search_fields = ('pubkey_hex', 'utilisateur__email', 'nom_noeud')


@admin.register(MessageMeshLog)
class MessageMeshLogAdmin(admin.ModelAdmin):
    list_display = ('compagnon', 'direction', 'statut', 'contact_pubkey_hex', 'expediteur', 'date_creation')
    list_filter = ('direction', 'statut', 'compagnon')
    readonly_fields = ('date_creation',)


@admin.register(RelaisMeshCore)
class RelaisMeshCoreAdmin(GISModelAdmin):
    list_display = ('nom', 'institution', 'actif', 'pubkey_hex')


@admin.register(CanalMeshCore)
class CanalMeshCoreAdmin(admin.ModelAdmin):
    list_display = ('nom', 'institution', 'crise', 'actif')


@admin.register(MessageCanalMeshCore)
class MessageCanalMeshCoreAdmin(admin.ModelAdmin):
    list_display = ('canal', 'direction', 'statut', 'expediteur', 'date_creation')
    list_filter = ('direction', 'statut', 'canal')


@admin.register(ContactMeshCore)
class ContactMeshCoreAdmin(GISModelAdmin):
    list_display = ('nom', 'type_contact', 'compagnon', 'pubkey_hex', 'date_synchronisation')
    list_filter = ('type_contact', 'compagnon')


@admin.register(Departement)
class DepartementAdmin(admin.ModelAdmin):
    """Table des départements limitrophes (18/12/2026) : se corrige ici, symétriquement."""
    list_display = ("code", "nom", "region_code")
    list_filter = ("region_code",)
    search_fields = ("code", "nom")
    filter_horizontal = ("limitrophes",)


@admin.register(CanalAlerte)
class CanalAlerteAdmin(admin.ModelAdmin):
    """Catalogue des canaux d'alerte radio (18/12/2026) ; la page « Canaux d'alerte radio » fait de même."""
    list_display = ("nom", "protocole", "region_code", "departement_code", "institution", "par_defaut", "repli",
                    "actif", "environment")
    list_filter = ("protocole", "region_code", "par_defaut", "actif", "environment")
    search_fields = ("nom",)
    raw_id_fields = ("institution", "canal_meshcore", "canal_meshtastic", "modifie_par")
    exclude = ("cle_hex",)


@admin.register(PasserelleAlerte)
class PasserelleAlerteAdmin(admin.ModelAdmin):
    """Passerelles des alertes radio par région, dans l'ordre (18/12/2026, core/alertes_radio.py)."""
    list_display = ("region_code", "protocole", "canal", "compagnon_meshcore", "compagnon_meshtastic", "ordre", "actif",
                    "institution", "ajoutee_par", "environment")
    list_filter = ("region_code", "protocole", "actif", "environment")
    list_editable = ("ordre", "actif")
    raw_id_fields = ("ajoutee_par", "institution", "canal")


@admin.register(DiffusionAlerteRadio)
class DiffusionAlerteRadioAdmin(admin.ModelAdmin):
    list_display = ("date_creation", "protocole", "canal", "statut", "essai", "region_code")
    list_filter = ("protocole", "statut", "essai", "region_code")
    readonly_fields = [f.name for f in DiffusionAlerteRadio._meta.fields]
