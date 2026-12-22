import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from core.models import Besoin, BesoinCompetence, Competence, InformationType, MaterielCatalogue


@pytest.fixture
def authenticated_client(create_user):
    """Les référentiels s'écrivent par l'administrateur (22/12/2026)."""
    from rest_framework.test import APIClient
    user = create_user(type="ADMIN")
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.mark.django_db
class TestCompetenceKeywordSearch:

    def test_search_is_order_independent(self, authenticated_client):
        client, _ = authenticated_client
        Competence.objects.create(nom="Transport d'animaux")
        Competence.objects.create(nom="Nourriture et eau")

        r1 = client.get(reverse('competence-list'), {"q": "transport animaux"})
        r2 = client.get(reverse('competence-list'), {"q": "animaux transport"})

        assert r1.status_code == status.HTTP_200_OK
        names1 = {c["nom"] for c in r1.data}
        names2 = {c["nom"] for c in r2.data}
        assert names1 == names2 == {"Transport d'animaux"}

    def test_search_requires_all_tokens(self, authenticated_client):
        client, _ = authenticated_client
        Competence.objects.create(nom="Transport de matériel")
        Competence.objects.create(nom="Transport d'animaux")

        response = client.get(reverse('competence-list'), {"q": "transport animaux"})

        names = {c["nom"] for c in response.data}
        assert names == {"Transport d'animaux"}

    def test_search_expands_via_linked_besoin(self, authenticated_client):
        """Une compétence rattachée à un besoin dont le nom matche doit remonter, même si le
        mot-clé cherché n'apparaît pas dans le nom de la compétence elle-même."""
        client, _ = authenticated_client
        competence = Competence.objects.create(nom="Sauvetage")
        besoin = Besoin.objects.create(nom="Animaux en détresse")
        BesoinCompetence.objects.create(besoin=besoin, competence=competence)
        Competence.objects.create(nom="Autre compétence sans lien")

        response = client.get(reverse('competence-list'), {"q": "animaux"})

        names = {c["nom"] for c in response.data}
        assert names == {"Sauvetage"}

    def test_no_query_returns_full_list(self, authenticated_client):
        client, _ = authenticated_client
        # Ne pas supposer une table vide : les catégories groupantes (Secours & sécurité,
        # Interprétariat / traduction...) sont seedées par une migration de données et
        # existent donc aussi sur une base de test fraîche — voir migration 0139.
        avant = Competence.objects.count()
        Competence.objects.create(nom="Transport de bidons test")
        Competence.objects.create(nom="Nourriture test")

        response = client.get(reverse('competence-list'))

        assert len(response.data) == avant + 2
        noms = {c["nom"] for c in response.data}
        assert {"Transport de bidons test", "Nourriture test"} <= noms

    def test_create_reuses_case_insensitive_duplicate(self, authenticated_client):
        client, _ = authenticated_client
        existing = Competence.objects.create(nom="transport")

        response = client.post(reverse('competence-list'), {"nom": "Transport"}, format='json')

        assert response.status_code == status.HTTP_200_OK
        assert response.data["id"] == str(existing.id)
        assert Competence.objects.filter(nom__iexact="transport").count() == 1

    def test_create_new_theme_normalizes_whitespace(self, authenticated_client):
        client, _ = authenticated_client

        response = client.post(reverse('competence-list'), {"nom": "  Transport   Animaux  "}, format='json')

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["nom"] == "Transport Animaux"

    def test_anonymous_can_list_competences(self):
        """Régression : le formulaire public "Proposer mon aide" (accessible sans compte)
        affiche un champ de recherche de compétences — un visiteur anonyme doit pouvoir le
        lister/chercher, comme pour InformationType (other-declaration-form)."""
        Competence.objects.create(nom="Secourisme")
        client = APIClient()

        response = client.get(reverse('competence-list'), {"q": "secourisme"})

        assert response.status_code == status.HTTP_200_OK
        assert {c["nom"] for c in response.data} == {"Secourisme"}

    def test_anonymous_can_create_competence(self):
        """Un visiteur sans compte proposant son aide en personne doit pouvoir déclarer une
        compétence inédite, immédiatement réutilisable par d'autres ensuite — même traitement
        qu'InformationType, ouvert pour la même raison (formulaire public sans compte)."""
        client = APIClient()

        response = client.post(reverse('competence-list'), {"nom": "Nouveau theme"}, format='json')

        assert response.status_code == status.HTTP_201_CREATED
        assert Competence.objects.filter(nom="Nouveau theme").exists()


@pytest.mark.django_db
class TestCompetenceParent:
    """Regroupement optionnel des compétences (sous-compétences), pour l'affichage en menu
    déroulant côté équipe (voir TeamsComponent.competenceGroups)."""

    def test_parent_is_writable_and_readable(self, authenticated_client):
        client, _ = authenticated_client
        parent = Competence.objects.create(nom="Secourisme")
        enfant = Competence.objects.create(nom="PSC1")

        response = client.patch(
            reverse('competence-detail', args=[enfant.id]), {"parent": str(parent.id)}, format='json',
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.data["parent"] == parent.id
        enfant.refresh_from_db()
        assert enfant.parent_id == parent.id

    def test_parent_defaults_to_null(self, authenticated_client):
        client, _ = authenticated_client
        response = client.post(reverse('competence-list'), {"nom": "Autonome"}, format='json')

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["parent"] is None


@pytest.mark.django_db
class TestBesoinKeywordSearch:
    """Même mécanisme TagLikeViewSetMixin que CompetenceViewSet (recherche par mots-clés,
    dédoublonnage insensible à la casse à la création) — utilisé par l'admin Besoins
    (app-tag-search-input, voir BesoinsComponent). Contrairement à Competence, reste réservé
    aux comptes authentifiés (pas d'usage depuis un formulaire public anonyme)."""

    def test_search_is_order_independent(self, authenticated_client):
        # Noms distincts du seed applicatif (migration 0095, "Transport d'animaux" existe
        # déjà) pour ne jamais entrer en collision avec les vrais besoins de référence.
        client, _ = authenticated_client
        Besoin.objects.create(nom="Transport de bidons test")
        Besoin.objects.create(nom="Nourriture et eau test")

        r1 = client.get(reverse('besoin-list'), {"q": "transport bidons"})
        r2 = client.get(reverse('besoin-list'), {"q": "bidons transport"})

        assert r1.status_code == status.HTTP_200_OK
        names1 = {b["nom"] for b in r1.data}
        names2 = {b["nom"] for b in r2.data}
        assert names1 == names2 == {"Transport de bidons test"}

    def test_create_reuses_case_insensitive_duplicate(self, authenticated_client):
        client, _ = authenticated_client
        existing = Besoin.objects.create(nom="traduction anglais")

        response = client.post(reverse('besoin-list'), {"nom": "Traduction Anglais"}, format='json')

        assert response.status_code == status.HTTP_200_OK
        assert response.data["id"] == str(existing.id)
        assert Besoin.objects.filter(nom__iexact="traduction anglais").count() == 1

    def test_anonymous_cannot_list_besoins(self):
        """Contrairement à Competence (AllowAny, formulaire public "Proposer mon aide") :
        Besoin n'est consommé que côté déclaration de crise, déjà réservée aux comptes
        institutionnels — jamais un accès anonyme à ouvrir ici."""
        client = APIClient()
        response = client.get(reverse('besoin-list'))
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)


@pytest.mark.django_db
class TestBesoinParent:
    """Même patron que TestCompetenceParent (Competence.parent) : regroupement optionnel des
    thèmes (sous-thèmes), pour l'affichage en menu déroulant pliable côté déclaration de crise
    (voir DeclareCrisisFormComponent.besoinGroups)."""

    def test_parent_is_writable_and_readable(self, authenticated_client):
        client, _ = authenticated_client
        parent = Besoin.objects.create(nom="Traducteur")
        enfant = Besoin.objects.create(nom="traduction anglais")

        response = client.patch(
            reverse('besoin-detail', args=[enfant.id]), {"parent": str(parent.id)}, format='json',
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.data["parent"] == parent.id
        enfant.refresh_from_db()
        assert enfant.parent_id == parent.id

    def test_parent_defaults_to_null(self, authenticated_client):
        client, _ = authenticated_client
        response = client.post(reverse('besoin-list'), {"nom": "Autonome"}, format='json')

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["parent"] is None


@pytest.mark.django_db
class TestMaterielCatalogueParentAndActif:
    """Même patron que TestCompetenceParent/TestBesoinParent (MaterielCatalogue.parent) —
    organisation catégorie/sous-catégorie du catalogue matériel public, voir MaterielComponent
    (admin) et ProposeHelpFormComponent.materielGroups. `actif` (nouveau lui aussi) permet de
    retirer une entrée en doublon de la sélection sans la supprimer."""

    def test_parent_is_writable_and_readable(self, authenticated_client):
        client, _ = authenticated_client
        parent = MaterielCatalogue.objects.create(nom="Matériel de chantier test")
        enfant = MaterielCatalogue.objects.create(nom="Débroussailleuse test")

        response = client.patch(
            reverse('materielcatalogue-detail', args=[enfant.id]), {"parent": str(parent.id)}, format='json',
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.data["parent"] == parent.id
        enfant.refresh_from_db()
        assert enfant.parent_id == parent.id

    def test_parent_and_actif_default(self, authenticated_client):
        client, _ = authenticated_client
        response = client.post(reverse('materielcatalogue-list'), {"nom": "Autonome test"}, format='json')

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["parent"] is None
        assert response.data["actif"] is True

    def test_actif_is_patchable(self, authenticated_client):
        client, _ = authenticated_client
        item = MaterielCatalogue.objects.create(nom="Pompe en doublon test")

        response = client.patch(
            reverse('materielcatalogue-detail', args=[item.id]), {"actif": False}, format='json',
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.data["actif"] is False
        item.refresh_from_db()
        assert item.actif is False

    def test_anonymous_cannot_patch_parent_or_actif(self, db):
        """update reste réservé aux comptes authentifiés (AllowAny ne couvre que list/retrieve/
        create, voir MaterielCatalogueViewSet.get_permissions) — inchangé par cet ajout."""
        item = MaterielCatalogue.objects.create(nom="Item protege test")
        client = APIClient()

        response = client.patch(reverse('materielcatalogue-detail', args=[item.id]), {"actif": False}, format='json')

        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)


@pytest.mark.django_db
class TestInformationTypeKeywordSearchAndPublicAccess:

    def test_anonymous_can_list_types(self):
        """Régression : la page de signalement (other-declaration-form) est publique, sans
        compte, mais chargeait un 401 sur le sélecteur de type avant ce correctif."""
        InformationType.objects.create(type="Danger imminent")
        client = APIClient()

        response = client.get(reverse('informationtype-list'))

        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1

    def test_anonymous_can_create_new_type(self):
        """Un passant doit pouvoir signaler avec un type inédit (ex: 'Arbre sur la chaussée')
        sans avoir de compte, et ce type devient réutilisable par d'autres ensuite."""
        client = APIClient()

        response = client.post(reverse('informationtype-list'), {"type": "Arbre sur la chaussée"}, format='json')

        assert response.status_code == status.HTTP_201_CREATED
        assert InformationType.objects.filter(type="Arbre sur la chaussée").exists()

    def test_anonymous_create_reuses_existing_type(self):
        existing = InformationType.objects.create(type="Route inondée")
        client = APIClient()

        response = client.post(reverse('informationtype-list'), {"type": "route inondée"}, format='json')

        assert response.status_code == status.HTTP_200_OK
        assert response.data["id"] == str(existing.id)
        assert InformationType.objects.count() == 1

    def test_search_order_independent(self):
        InformationType.objects.create(type="Route inondée")
        InformationType.objects.create(type="Arbre sur la chaussée")
        client = APIClient()

        r1 = client.get(reverse('informationtype-list'), {"q": "route inondée"})
        r2 = client.get(reverse('informationtype-list'), {"q": "inondée route"})

        types1 = {t["type"] for t in r1.data}
        types2 = {t["type"] for t in r2.data}
        assert types1 == types2 == {"Route inondée"}
