# Filtres de recherche (offres, demandes, informations, crises).
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django_filters import rest_framework as filters
from django.db.models import Q
from .crypto_fields import blind_index
from .models import Crisis, Request, Offer, Information


class UUIDInFilter(filters.BaseInFilter, filters.UUIDFilter):
    """?ids=<uuid>,<uuid>,... -- liste d'identifiants séparés par des virgules."""


class AuthorEmailFilter(filters.FilterSet):
    author_email = filters.CharFilter(method='filter_author_email')
    # Base commune des trois FilterSet d'annonces (offres, demandes, informations) : l'export
    # de la page Signalements relit d'un coup les fiches affichées avec leurs coordonnées
    # (?ids=...&avec_coordonnees=1&motif=export), une seule ligne de main courante par type,
    # tracée comme export (voir core/tracabilite.py).
    ids = UUIDInFilter(field_name='id', lookup_expr='in')

    def filter_author_email(self, queryset, name, value):
        # author__email est chiffré (voir core/crypto_fields.py) : une recherche exacte passe
        # par l'index aveugle du compte auteur, jamais par le champ chiffré lui-même (une
        # comparaison SQL directe sur un ciphertext Fernet ne peut jamais correspondre, même
        # pour la même valeur en clair -- nonce aléatoire à chaque chiffrement).
        return queryset.filter(author__email_bidx=blind_index(value))


class OfferSearchFilter(AuthorEmailFilter):
    """Recherche texte libre (nom, email, titre) sur toutes les offres du système — utilisée
    pour recruter un bénévole individuel sur un point (PointOperationnelViewSet.
    inviter_benevole) : on cherche parmi TOUTES les offres, pas seulement celles de la crise en
    cours, décision actée avec l'utilisateur."""
    search = filters.CharFilter(method='filter_search')
    # Exclut un type d'offre (ex: "Bénévolat") — utilisé par le tableau de triage régulateur
    # (ReportingComponent) pour ne pas charger l'annuaire permanent de bénévoles au côté des
    # offres de crise en attente d'action : sémantiquement différent (pas de crise rattachée,
    # potentiellement des milliers de fiches), à consulter via /offres/vue_secteur/ à la place.
    exclude_type = filters.CharFilter(method='filter_exclude_type')
    # "Logement intervenants" (24/09) : ?accueil_intervenants=true liste les offres cochées
    # pour ça ; ?accueil_intervenants_valide=true restreint en plus aux offres déjà validées
    # par un régulateur (voir OfferViewSet.valider_accueil_intervenants) -- deux filtres
    # distincts pour que l'écran de validation régulateur puisse afficher les deux lots
    # (en attente vs déjà validées) sans requêtes séparées.
    accueil_intervenants = filters.BooleanFilter(field_name='accueil_intervenants')
    accueil_intervenants_valide = filters.BooleanFilter(method='filter_accueil_intervenants_valide')
    # Exact, en clair (Competence.nom, pas d'id) -- aligné sur ce que le select du front
    # (ReportingComponent) envoie déjà (le nom de la compétence, pas son UUID).
    competence = filters.CharFilter(field_name='competences__nom')

    def filter_accueil_intervenants_valide(self, queryset, name, value):
        return queryset.filter(accueil_intervenants_valide_par__isnull=not value)

    def filter_search(self, queryset, name, value):
        # first_name_offer/last_name_offer/email_offer (et author__email, via la relation) sont
        # chiffrés (voir core/crypto_fields.py) -- une recherche floue (icontains) ne peut pas
        # porter sur un ciphertext, ni même un index aveugle (qui ne sait tester qu'une égalité
        # exacte). Décision utilisateur du 2026-10-06 : filtrage côté Python après déchiffrement
        # plutôt que d'abandonner la recherche -- acceptable au volume actuel (quelques milliers
        # d'offres). Un seul passage couvre aussi title/author__first_name/author__last_name
        # (en clair) pour rester simple, plutôt que de mélanger un filtre SQL partiel et un
        # filtre Python -- queryset.filter(id__in=...) à la fin reste une QuerySet paresseuse,
        # chaînable normalement par le reste du pipeline DRF (pagination, tri...).
        value_lower = value.lower()
        ids = [
            o.id for o in queryset.select_related('author')
            if value_lower in (o.title or '').lower()
            or value_lower in (o.first_name_offer or '').lower()
            or value_lower in (o.last_name_offer or '').lower()
            or value_lower in (o.email_offer or '').lower()
            or (o.author_id and value_lower in (o.author.first_name or '').lower())
            or (o.author_id and value_lower in (o.author.last_name or '').lower())
            or (o.author_id and value_lower in (o.author.email or '').lower())
        ]
        return queryset.filter(id__in=ids)

    def filter_exclude_type(self, queryset, name, value):
        return queryset.exclude(offer_type__type=value)

    class Meta:
        model = Offer
        # Filtres exacts en plus des filtres déclarés ci-dessus -- ajoutés pour l'onglet
        # "Offres" de la page Cellule de crise (?crisis=&status=DISPONIBLE), absents jusqu'ici :
        # ce FilterSet n'exposait aucun filtre par crise/statut, silencieusement ignorés côté
        # django-filter (pas d'erreur, juste tout le catalogue retourné sans filtrage réel).
        # materiel_livraison ajouté pour le filtre dédié de ReportingComponent (offres de type
        # Matériel uniquement).
        fields = ['crisis', 'status', 'materiel_livraison']


class RequestSearchFilter(AuthorEmailFilter):
    """Même principe qu'OfferSearchFilter (recherche texte + crise/statut), dupliqué plutôt que
    mutualisé en mixin -- chaque modèle déchiffre son propre jeu de champs, et ce FilterSet
    reste assez court pour que dupliquer soit plus lisible qu'une abstraction à un seul autre
    point d'usage pour l'instant (voir OfferSearchFilter.filter_search, même raisonnement).
    Alimente la page Signalements (ReportingComponent), onglet Demandes."""
    search = filters.CharFilter(method='filter_search')
    # ?motif_demande=<uuid> : ce motif et ses précisions (« Matériel » rend aussi « Pompage »).
    motif_demande = filters.UUIDFilter(method='filter_motif')

    def filter_motif(self, queryset, name, value):
        return queryset.filter(Q(request_type=value) | Q(request_type__parent=value))

    def filter_search(self, queryset, name, value):
        value_lower = value.lower()
        ids = [
            r.id for r in queryset.select_related('author')
            if value_lower in (r.title or '').lower()
            or value_lower in (r.first_name_request or '').lower()
            or value_lower in (r.last_name_request or '').lower()
            or value_lower in (r.email_request or '').lower()
            or (r.author_id and value_lower in (r.author.first_name or '').lower())
            or (r.author_id and value_lower in (r.author.last_name or '').lower())
            or (r.author_id and value_lower in (r.author.email or '').lower())
        ]
        return queryset.filter(id__in=ids)

    class Meta:
        model = Request
        fields = ['crisis', 'status']


class InformationSearchFilter(AuthorEmailFilter):
    """Voir RequestSearchFilter -- même principe, pour l'onglet Informations de la page
    Signalements."""
    search = filters.CharFilter(method='filter_search')

    def filter_search(self, queryset, name, value):
        value_lower = value.lower()
        ids = [
            i.id for i in queryset.select_related('author')
            if value_lower in (i.title or '').lower()
            or value_lower in (i.first_name_information or '').lower()
            or value_lower in (i.last_name_information or '').lower()
            or value_lower in (i.email_information or '').lower()
            or (i.author_id and value_lower in (i.author.first_name or '').lower())
            or (i.author_id and value_lower in (i.author.last_name or '').lower())
            or (i.author_id and value_lower in (i.author.email or '').lower())
        ]
        return queryset.filter(id__in=ids)

    class Meta:
        model = Information
        fields = ['crisis', 'status']


class CrisisSearchFilter(AuthorEmailFilter):
    """Contrairement à Offer/Request/Information, Crisis.name/description sont en clair (pas
    EncryptedTextField) -- recherche SQL directe, pas de déchiffrement Python nécessaire."""
    search = filters.CharFilter(method='filter_search')

    def filter_search(self, queryset, name, value):
        return queryset.filter(Q(name__icontains=value) | Q(description__icontains=value))

    class Meta:
        model = Crisis
        fields = []
