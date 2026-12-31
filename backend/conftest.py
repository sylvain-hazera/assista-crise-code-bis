import pytest
from rest_framework.test import APIClient
from django.contrib.auth import get_user_model
from core.models import RequestType, OfferType, InformationType

User = get_user_model()

@pytest.fixture
def api_client():
    """Client API pour les tests"""
    return APIClient()


@pytest.fixture(autouse=True)
def _pas_de_chargement_automatique_des_adresses(settings):
    """Une institution ou une crise créée charge ses adresses en tâche de fond depuis la Base
    Adresse Nationale (core/referentiel_adresses.py). Coupé pour toute la suite : des milliers de
    tests créent institutions et crises. Les tests du référentiel le rallument, sans réseau."""
    settings.CHARGEMENT_ADRESSES_AUTO = False


@pytest.fixture(autouse=True)
def _pas_de_canal_d_equipe_automatique(settings):
    """Une équipe créée reçoit d'office son indicatif et ses canaux radio (core/radio_equipe.py,
    25/11/2026). Coupé pour toute la suite : de nombreux tests créent eux-mêmes le canal d'une
    équipe. Les tests du canal d'équipe le rallument (tests/mesh/test_radio_equipe.py)."""
    settings.CANAUX_EQUIPE_AUTO = False


@pytest.fixture(autouse=True)
def _inscription_sans_controle_anti_robot(settings):
    """La création de compte passe par un contrôle anti-robot (core/defi_inscription.py) qui
    compte les demandes par adresse : laissé actif, il ferait dépendre chaque test qui crée
    plus de trois comptes d'une règle qui ne le concerne pas. Coupé pour toute la suite ; les
    tests du contrôle lui-même le rallument (tests/securite/test_defi_inscription.py)."""
    settings.INSCRIPTION_DEFI_ACTIF = False


@pytest.fixture(autouse=True)
def _mairie_sans_commune_toleree(monkeypatch):
    """Le modèle refuse de créer une mairie sans code commune (core/commune_obligatoire.py). Coupé
    pour toute la suite : de nombreux tests créent une mairie sans s'occuper de son périmètre. Les
    tests de la règle le rallument (tests/institutions/test_commune_obligatoire.py)."""
    from core import commune_obligatoire
    monkeypatch.setattr(commune_obligatoire, "VERROU", False)


@pytest.fixture(autouse=True)
def _main_courante_sans_dedoublonnage(settings):
    """Une consultation répétée à l'identique n'écrit plus de ligne pendant 15 min
    (AuditTraceMiddleware, 30/11/2026). Coupé pour toute la suite : de nombreux tests comptent
    les lignes de consultations successives. Les tests du dédoublonnage le rallument
    (tests/securite/test_main_courante_dedoublonnage.py)."""
    settings.AUDIT_LECTURE_DEDOUBLONNAGE_S = 0


@pytest.fixture(autouse=True)
def _alerte_d_erreur_sans_file(monkeypatch):
    """Une erreur journalisée part aux administrateurs par une tâche (core/logging_handlers.py).
    Sans file de tâches dans les essais, la confier faisait attendre la connexion au serveur de
    la file (vingt essais), et chaque essai raté, journalisé à son tour, ajoutait un courriel
    aux administrateurs dans la boîte des essais. Ici, rien n'est confié ; les essais du
    gestionnaire lui-même remplacent la tâche à leur tour."""
    from core import tasks

    monkeypatch.setattr(tasks.alerter_administrateurs_erreur_task, "apply_async", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _alerte_aux_habitants_sans_file(monkeypatch):
    """L'alerte aux habitants part en tâche de fond (22/12/2026). Sans file de tâches dans les
    essais, la tâche s'exécute sur place : le bilan est complet dès la réponse."""
    from core import alerte_population, tasks

    monkeypatch.setattr(tasks.envoyer_alerte_population_task, "delay",
                        lambda alerte_id, jeton: alerte_population.poursuivre(alerte_id, jeton))
    # Même chose pour la phase cyclonique : diffusée sur place.
    from core import alertes_territoire
    monkeypatch.setattr(tasks.diffuser_alerte_territoriale_task, "delay",
                        lambda alerte_id: alertes_territoire.diffuser(alerte_id))
    # Et pour les alertes automatiques : portées sur place, bilan complet au retour du moteur.
    import datetime

    from core import alertes_naturelles
    def lire(texte):
        return datetime.datetime.fromisoformat(texte) if texte else None
    monkeypatch.setattr(tasks.prevenir_alerte_naturelle_task, "delay",
                        lambda alerte_id, regle_id, heure=None, maintenant=None: alertes_naturelles.prevenir_alerte(
                            alerte_id, regle_id, lire(heure), lire(maintenant)))


@pytest.fixture(autouse=True)
def _coffre_local_neuf():
    """Sous pytest le coffre tourne en mémoire (core/coffre.py, clé tirée par config/settings.py)
    et compte les fiches ouvertes par heure. Chaque test repart d'un coffre neuf : sinon les
    ouvertures des tests précédents finiraient par atteindre ses plafonds."""
    from core import coffre
    coffre._local = None
    yield
    coffre._local = None


@pytest.fixture(autouse=True)
def _jetons_centraux_oublies():
    """Les synchronisations du satellite gardent leur jeton d'accès en mémoire tout au long du
    processus (core/jeton_central.py, 30/11/2026). Chaque test repart sans : sinon un jeton
    obtenu par un test servirait au suivant, qui ne verrait jamais sa propre connexion."""
    from core import jeton_central
    jeton_central._jetons.clear()
    yield
    jeton_central._jetons.clear()


@pytest.fixture(autouse=True)
def _reset_geo_resolution_budget():
    """core.geo_lookup._budget est un threading.local posé par GeoResolutionBudgetMiddleware à
    CHAQUE requête HTTP réelle (donc jamais un problème en production) — mais pytest exécute
    tous les tests dans le même process/thread : un test appelant un endpoint (donc passant par
    le middleware) épuise le budget pour le reste de la suite, faisant échouer silencieusement
    tout test suivant qui appelle core.geo_lookup directement (sans requête HTTP pour le
    réinitialiser). Autouse : protège toute la suite, pas seulement les tests qui connaissent
    ce mécanisme (voir l'incident du 14/09 constaté sur test_geo_lookup_db_cache.py/
    test_commune_risques.py après l'ajout du budget)."""
    from core.geo_lookup import _budget
    if hasattr(_budget, "remaining"):
        del _budget.remaining
    yield
    if hasattr(_budget, "remaining"):
        del _budget.remaining

@pytest.fixture
def user_data():
    """Données utilisateur pour les tests"""
    return {
        'username': 'test@test.com',
        'email': 'test@test.com',
        'password': 'TestPass123!',
        'first_name': 'Test',
        'last_name': 'User',
        'type': 'UTIL_SIMPLE',
        'phone_number': '0123456789',
        'postal_code': '38000',
    }

@pytest.fixture
def create_user(db, user_data):
    """Fixture pour créer un utilisateur"""
    def make_user(**kwargs):
        data = user_data.copy()
        data.update(kwargs)
        password = data.pop('password')
        user = User.objects.create_user(**data)
        user.set_password(password)
        user.enabled = True
        user.save()
        return user
    return make_user

@pytest.fixture
def authenticated_client(api_client, create_user):
    """Client authentifié"""
    user = create_user()
    api_client.force_authenticate(user=user)
    return api_client, user

@pytest.fixture
def request_type(db):
    """Créer un type de demande"""
    return RequestType.objects.create(
        type='Aide urgente',
        description='Demande d\'aide urgente'
    )

@pytest.fixture
def offer_type(db):
    """Créer un type d'offre"""
    return OfferType.objects.create(
        type='Hébergement',
        description='Offre d\'hébergement'
    )

@pytest.fixture
def information_type(db):
    """Créer un type d'information"""
    return InformationType.objects.create(
        type='Info utile',
        description='Information utile'
    )


# ── Garde-fou : aucun tri SQL sur une colonne chiffrée ───────────────────────────────────────
# Le tri porterait sur le texte chiffré, donc dans un ordre aléatoire, sans erreur. Les filtres
# et recherches sont gardés par EncryptedTextField.get_lookup ; le tri ne passe pas par là,
# d'où ce contrôle au moment où la requête est compilée (essais seulement).
def _colonnes(expression):
    from django.db.models.expressions import Col
    if isinstance(expression, Col):
        yield expression
    for enfant in getattr(expression, "get_source_expressions", lambda: [])():
        if enfant is not None:
            yield from _colonnes(enfant)


@pytest.fixture(autouse=True, scope="session")
def _pas_de_tri_sur_colonne_chiffree():
    from django.db.models.sql.compiler import SQLCompiler
    from core.crypto_fields import EncryptedTextField, RequeteSurChampChiffre

    origine = SQLCompiler.get_order_by

    def get_order_by(self):
        resultat = origine(self)
        for expression, _ in resultat:
            for colonne in _colonnes(expression):
                if isinstance(colonne.target, EncryptedTextField):
                    raise RequeteSurChampChiffre(
                        f"Tri SQL sur la colonne chiffrée {colonne.target.model.__name__}.{colonne.target.name} : "
                        "trier en Python après déchiffrement.")
        return resultat

    SQLCompiler.get_order_by = get_order_by
    yield
    SQLCompiler.get_order_by = origine
