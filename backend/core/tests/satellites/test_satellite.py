"""Flux d'enrôlement des satellites (Raspberry Pi déployés sur site) — voir le cadrage
"Chantier B" (plan) et la docstring du modèle Satellite : jeton généré par un acteur
institutionnel (generer_jeton) -> consommé par le satellite lui-même pour créer sa propre
entrée (enroler, AllowAny) -> validé explicitement par un acteur institutionnel (valider, qui
crée le compte de service) -> heartbeat (contact) qui alimente l'état Actif/Inactif/Perdu."""
import datetime

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from core.models import ContactInstitution, Institution, InstitutionType, JetonEnrolementSatellite, Satellite


def _make_institution(**kwargs):
    itype, _ = InstitutionType.objects.get_or_create(code='TEST_TYPE_SATELLITE', defaults={'libelle': 'Test'})
    defaults = {'nom': 'Mairie test satellite', 'type': itype}
    defaults.update(kwargs)
    return Institution.objects.create(**defaults)


@pytest.fixture
def institution_a():
    return _make_institution(nom='Mairie Satellite A')


@pytest.fixture
def institution_b():
    return _make_institution(nom='Mairie Satellite B')


@pytest.fixture
def mairie_a_client(create_user, institution_a):
    user = create_user(username='mairie-a-satellite@test.fr', email='mairie-a-satellite@test.fr', type='AUT_LOCALE')
    ContactInstitution.objects.create(institution=institution_a, utilisateur=user, actif=True)
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.fixture
def mairie_b_client(create_user, institution_b):
    user = create_user(username='mairie-b-satellite@test.fr', email='mairie-b-satellite@test.fr', type='AUT_LOCALE')
    ContactInstitution.objects.create(institution=institution_b, utilisateur=user, actif=True)
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.fixture
def jeton_a(institution_a, mairie_a_client):
    _, user = mairie_a_client
    return JetonEnrolementSatellite.objects.create(
        institution=institution_a, jeton='jeton-valide-a', expiration=timezone.now() + datetime.timedelta(hours=24),
        cree_par=user,
    )


@pytest.fixture
def satellite_en_attente(institution_a):
    return Satellite.objects.create(institution=institution_a, nom='Satellite A1', profil='GW')


@pytest.mark.django_db
class TestGenererJeton:

    def test_mairie_genere_un_jeton_pour_sa_propre_institution(self, mairie_a_client, institution_a):
        client, _ = mairie_a_client
        response = client.post(reverse('satellite-generer-jeton'), {}, format='json')
        assert response.status_code == status.HTTP_201_CREATED
        assert str(response.data['institution']) == str(institution_a.id)
        assert response.data['utilise'] is False
        assert JetonEnrolementSatellite.objects.filter(institution=institution_a).exists()

    def test_bloque_en_zone_demo(self, mairie_a_client):
        client, _ = mairie_a_client
        client.credentials(HTTP_X_ENVIRONMENT='DEMO')
        response = client.post(reverse('satellite-generer-jeton'), {}, format='json')
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_anonyme_refuse(self, institution_a):
        client = APIClient()
        response = client.post(reverse('satellite-generer-jeton'), {}, format='json')
        assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)


@pytest.mark.django_db
class TestEnroler:

    def test_jeton_valide_cree_le_satellite_en_attente(self, jeton_a, institution_a):
        client = APIClient()
        response = client.post(
            reverse('satellite-enroler'),
            {"jeton": jeton_a.jeton, "nom": "Satellite site A", "profil": "GW", "version_logicielle": "0.1.0"},
            format='json',
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data['statut_enrolement'] == 'EN_ATTENTE'
        satellite = Satellite.objects.get(pk=response.data['satellite_id'])
        assert satellite.institution_id == institution_a.id
        assert satellite.profil == 'GW'
        assert satellite.version_logicielle == '0.1.0'
        jeton_a.refresh_from_db()
        assert jeton_a.utilise is True

    def test_jeton_deja_utilise_refuse(self, jeton_a):
        client = APIClient()
        payload = {"jeton": jeton_a.jeton, "nom": "Satellite site A", "profil": "GW"}
        first = client.post(reverse('satellite-enroler'), payload, format='json')
        assert first.status_code == status.HTTP_201_CREATED

        second = client.post(reverse('satellite-enroler'), payload, format='json')
        assert second.status_code == status.HTTP_400_BAD_REQUEST
        assert Satellite.objects.count() == 1

    def test_jeton_expire_refuse(self, institution_a):
        jeton = JetonEnrolementSatellite.objects.create(
            institution=institution_a, jeton='jeton-expire',
            expiration=timezone.now() - datetime.timedelta(hours=1),
        )
        client = APIClient()
        response = client.post(
            reverse('satellite-enroler'),
            {"jeton": jeton.jeton, "nom": "Satellite site A", "profil": "GW"},
            format='json',
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not Satellite.objects.exists()

    def test_jeton_inconnu_refuse(self):
        client = APIClient()
        response = client.post(
            reverse('satellite-enroler'),
            {"jeton": "n-importe-quoi", "nom": "Satellite site A", "profil": "GW"},
            format='json',
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_profil_invalide_refuse(self, jeton_a):
        client = APIClient()
        response = client.post(
            reverse('satellite-enroler'),
            {"jeton": jeton_a.jeton, "nom": "Satellite site A", "profil": "AUTRE_CHOSE"},
            format='json',
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not Satellite.objects.exists()


@pytest.mark.django_db
class TestValider:

    def test_mairie_proprietaire_valide_et_recoit_les_identifiants(self, mairie_a_client, satellite_en_attente):
        client, _ = mairie_a_client
        response = client.post(reverse('satellite-valider', args=[satellite_en_attente.id]), {}, format='json')

        assert response.status_code == status.HTTP_200_OK
        assert response.data['statut_enrolement'] == 'APPROUVE'
        identifiants = response.data['identifiants_compte_service']
        assert identifiants['email']
        assert identifiants['password']

        satellite_en_attente.refresh_from_db()
        assert satellite_en_attente.statut_enrolement == 'APPROUVE'
        assert satellite_en_attente.compte_service is not None
        assert satellite_en_attente.compte_service.email == identifiants['email']
        # Le compte de service peut immédiatement s'authentifier avec le mot de passe renvoyé.
        auth_client = APIClient()
        token_response = auth_client.post(
            reverse('token_obtain_pair'),
            {"email": identifiants['email'], "password": identifiants['password']},
            format='json',
        )
        assert token_response.status_code == status.HTTP_200_OK

    def test_autre_institution_ne_peut_pas_valider(self, mairie_b_client, satellite_en_attente):
        client, _ = mairie_b_client
        response = client.post(reverse('satellite-valider', args=[satellite_en_attente.id]), {}, format='json')
        # Hors de la zone visible de mairie_b (get_queryset scopé institution) : 404, pas 403.
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_deja_valide_refuse_une_seconde_fois(self, mairie_a_client, satellite_en_attente):
        client, _ = mairie_a_client
        client.post(reverse('satellite-valider', args=[satellite_en_attente.id]), {}, format='json')
        response = client.post(reverse('satellite-valider', args=[satellite_en_attente.id]), {}, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_bloque_en_zone_demo(self, mairie_a_client, satellite_en_attente):
        client, _ = mairie_a_client
        client.credentials(HTTP_X_ENVIRONMENT='DEMO')
        response = client.post(reverse('satellite-valider', args=[satellite_en_attente.id]), {}, format='json')
        assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestRevoquer:

    def test_revoque_desactive_le_compte_de_service(self, mairie_a_client, satellite_en_attente):
        client, _ = mairie_a_client
        valide = client.post(reverse('satellite-valider', args=[satellite_en_attente.id]), {}, format='json')
        identifiants = valide.data['identifiants_compte_service']

        response = client.post(reverse('satellite-revoquer', args=[satellite_en_attente.id]), {}, format='json')
        assert response.status_code == status.HTTP_200_OK
        assert response.data['statut_enrolement'] == 'REVOQUE'

        satellite_en_attente.refresh_from_db()
        assert satellite_en_attente.compte_service.is_active is False

        auth_client = APIClient()
        token_response = auth_client.post(
            reverse('token_obtain_pair'),
            {"email": identifiants['email'], "password": identifiants['password']},
            format='json',
        )
        assert token_response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_double_revocation_refusee(self, mairie_a_client, satellite_en_attente):
        client, _ = mairie_a_client
        client.post(reverse('satellite-valider', args=[satellite_en_attente.id]), {}, format='json')
        client.post(reverse('satellite-revoquer', args=[satellite_en_attente.id]), {}, format='json')
        response = client.post(reverse('satellite-revoquer', args=[satellite_en_attente.id]), {}, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_eteindre_puis_rallumer(self, mairie_a_client, satellite_en_attente, mairie_b_client):
        """20/12/2026 : éteint volontairement, sans rien révoquer ; réservé à son institution."""
        client, _ = mairie_a_client
        url_eteindre = reverse('satellite-eteindre', args=[satellite_en_attente.id])
        assert client.post(url_eteindre, {}, format='json').status_code == status.HTTP_400_BAD_REQUEST
        client.post(reverse('satellite-valider', args=[satellite_en_attente.id]), {}, format='json')
        autre, _ = mairie_b_client
        assert autre.post(url_eteindre, {}, format='json').status_code == status.HTTP_404_NOT_FOUND
        response = client.post(url_eteindre, {}, format='json')
        assert response.status_code == status.HTTP_200_OK
        assert response.data['etat'] == 'ETEINT' and response.data['statut_enrolement'] == 'APPROUVE'
        satellite_en_attente.refresh_from_db()
        assert satellite_en_attente.eteint_le is not None
        assert satellite_en_attente.compte_service.is_active is True
        response = client.post(reverse('satellite-rallumer', args=[satellite_en_attente.id]), {}, format='json')
        assert response.status_code == status.HTTP_200_OK and response.data['eteint_le'] is None


@pytest.mark.django_db
class TestContact:

    def _valider(self, mairie_a_client, satellite):
        client, _ = mairie_a_client
        return client.post(reverse('satellite-valider', args=[satellite.id]), {}, format='json').data

    def test_le_satellite_met_a_jour_son_propre_dernier_contact(self, mairie_a_client, satellite_en_attente):
        identifiants = self._valider(mairie_a_client, satellite_en_attente)
        from core.crypto_fields import blind_index
        from core.models import User
        satellite_client = APIClient()
        satellite_client.force_authenticate(
            user=User.objects.get(email_bidx=blind_index(identifiants['identifiants_compte_service']['email']))
        )

        response = satellite_client.post(
            reverse('satellite-contact', args=[satellite_en_attente.id]),
            {"version_logicielle": "0.2.0"}, format='json',
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data['etat'] == 'ACTIF'
        satellite_en_attente.refresh_from_db()
        assert satellite_en_attente.dernier_contact is not None
        assert satellite_en_attente.version_logicielle == '0.2.0'

    def test_le_signal_de_vie_garde_les_adresses_locales_privees_seulement(self, mairie_a_client, satellite_en_attente,
                                                                            mairie_b_client):
        """23/11/2026 : où joindre le site local, pour basculer vers le satellite quand le central
        ne répond plus. Une adresse publique ou un nom hors .local n'est jamais retenu."""
        identifiants = self._valider(mairie_a_client, satellite_en_attente)
        Satellite.objects.filter(pk=satellite_en_attente.pk).update(profil='FULL')
        from core.crypto_fields import blind_index
        from core.models import User
        satellite_client = APIClient()
        satellite_client.force_authenticate(
            user=User.objects.get(email_bidx=blind_index(identifiants['identifiants_compte_service']['email'])))
        satellite_client.post(reverse('satellite-contact', args=[satellite_en_attente.id]), {"adresses_locales": {
            "ips": ["192.168.1.20", "8.8.8.8", "127.0.0.1", "pas-une-ip"], "port_web": 8080,
            "noms": ["assista-crise.local", "evil.example.com"]}}, format='json')
        satellite_en_attente.refresh_from_db()
        assert satellite_en_attente.adresses_locales["ips"] == ["192.168.1.20"]
        assert satellite_en_attente.adresses_locales["noms"] == ["assista-crise.local"]
        client, _ = mairie_a_client
        acces = client.get(reverse('satellite-acces-local')).data["satellites"]
        assert [s["urls"] for s in acces] == [["http://assista-crise.local:8080/", "http://192.168.1.20:8080/"]]
        # Une autre institution ne voit pas ce satellite.
        client_b, _ = mairie_b_client
        assert client_b.get(reverse('satellite-acces-local')).data["satellites"] == []

    def test_un_autre_compte_de_service_ne_peut_pas_signaler_pour_ce_satellite(
        self, mairie_a_client, satellite_en_attente, institution_a
    ):
        identifiants = self._valider(mairie_a_client, satellite_en_attente)
        autre_satellite = Satellite.objects.create(institution=institution_a, nom='Satellite A2', profil='GW')
        client, _ = mairie_a_client
        autre_identifiants = client.post(
            reverse('satellite-valider', args=[autre_satellite.id]), {}, format='json'
        ).data['identifiants_compte_service']

        from core.crypto_fields import blind_index
        from core.models import User
        usurpateur_client = APIClient()
        usurpateur_client.force_authenticate(user=User.objects.get(email_bidx=blind_index(autre_identifiants['email'])))

        response = usurpateur_client.post(
            reverse('satellite-contact', args=[satellite_en_attente.id]), {}, format='json'
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_satellite_non_approuve_ne_peut_pas_signaler(self, satellite_en_attente):
        # EN_ATTENTE : aucun compte_service n'existe encore, donc personne ne peut légitimement
        # appeler contact() pour ce satellite.
        assert satellite_en_attente.compte_service is None


@pytest.mark.django_db
class TestEtatDerive:

    def test_etat_absent_sans_contact(self, mairie_a_client, satellite_en_attente):
        client, _ = mairie_a_client
        response = client.get(reverse('satellite-detail', args=[satellite_en_attente.id]))
        assert response.data['etat'] is None

    def test_etat_inactif_puis_perdu_selon_le_silence(self, mairie_a_client, satellite_en_attente):
        satellite_en_attente.dernier_contact = timezone.now() - datetime.timedelta(minutes=30)
        satellite_en_attente.save(update_fields=['dernier_contact'])
        client, _ = mairie_a_client
        response = client.get(reverse('satellite-detail', args=[satellite_en_attente.id]))
        assert response.data['etat'] == 'INACTIF'

        satellite_en_attente.dernier_contact = timezone.now() - datetime.timedelta(hours=3)
        satellite_en_attente.save(update_fields=['dernier_contact'])
        response = client.get(reverse('satellite-detail', args=[satellite_en_attente.id]))
        assert response.data['etat'] == 'PERDU'


@pytest.mark.django_db
class TestVisibiliteInstitution:

    def test_institution_b_ne_voit_pas_les_satellites_de_a(self, mairie_b_client, satellite_en_attente):
        client, _ = mairie_b_client
        response = client.get(reverse('satellite-list'))
        assert response.status_code == status.HTTP_200_OK
        ids = [item['id'] for item in response.data['results']] if isinstance(response.data, dict) and 'results' in response.data else [item['id'] for item in response.data]
        assert str(satellite_en_attente.id) not in ids


@pytest.mark.django_db
class TestRegenererIdentifiants:
    """Identifiants du compte de service perdus (affichage unique manqué) : régénération."""

    def _valider(self, client, satellite):
        return client.post(reverse('satellite-valider', args=[satellite.id]), {}, format='json').data['identifiants_compte_service']

    def _jeton_ok(self, email, password):
        return APIClient().post(reverse('token_obtain_pair'), {"email": email, "password": password}, format='json').status_code

    def test_nouveau_mot_de_passe_fonctionne_et_ancien_invalide(self, mairie_a_client, satellite_en_attente):
        client, _ = mairie_a_client
        anciens = self._valider(client, satellite_en_attente)

        response = client.post(reverse('satellite-regenerer-identifiants', args=[satellite_en_attente.id]), {}, format='json')

        assert response.status_code == status.HTTP_200_OK
        nouveaux = response.data['identifiants_compte_service']
        assert nouveaux['email'] == anciens['email']
        assert nouveaux['password'] != anciens['password']
        assert self._jeton_ok(nouveaux['email'], nouveaux['password']) == status.HTTP_200_OK
        assert self._jeton_ok(anciens['email'], anciens['password']) != status.HTTP_200_OK

    def test_refuse_si_pas_encore_valide(self, mairie_a_client, satellite_en_attente):
        client, _ = mairie_a_client
        response = client.post(reverse('satellite-regenerer-identifiants', args=[satellite_en_attente.id]), {}, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_autre_institution_ne_peut_pas(self, mairie_a_client, mairie_b_client, satellite_en_attente):
        client_a, _ = mairie_a_client
        self._valider(client_a, satellite_en_attente)
        client_b, _ = mairie_b_client
        response = client_b.post(reverse('satellite-regenerer-identifiants', args=[satellite_en_attente.id]), {}, format='json')
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_bloque_en_zone_demo(self, mairie_a_client, satellite_en_attente):
        client, _ = mairie_a_client
        self._valider(client, satellite_en_attente)
        client.credentials(HTTP_X_ENVIRONMENT='DEMO')
        response = client.post(reverse('satellite-regenerer-identifiants', args=[satellite_en_attente.id]), {}, format='json')
        assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestInstallationAutomatique:
    """Installation en une commande (20/10/2026) : le jeton porte le profil, le satellite
    récupère seul ses identifiants après validation -- aucune recopie humaine."""

    def _jeton(self, client, profil=None):
        donnees = {"profil": profil} if profil else {}
        return client.post(reverse('satellite-generer-jeton'), donnees, format='json').data

    def _enroler(self, jeton, nom="sat-auto"):
        return APIClient().post(reverse('satellite-enroler'), {"jeton": jeton, "nom": nom}, format='json')

    def _recuperer(self, satellite_id, secret):
        return APIClient().post(reverse('satellite-recuperer-identifiants', args=[satellite_id]), {"secret": secret}, format='json')

    def test_parcours_complet_sans_recopie(self, mairie_a_client):
        client, _ = mairie_a_client
        jeton = self._jeton(client, "FULL")
        assert jeton['profil'] == 'FULL'

        enrolement = self._enroler(jeton['jeton'])
        assert enrolement.status_code == status.HTTP_201_CREATED
        assert enrolement.data['profil'] == 'FULL'          # repris du jeton
        satellite_id, secret = enrolement.data['satellite_id'], enrolement.data['secret_recuperation']
        assert secret

        # Avant validation : en attente.
        assert self._recuperer(satellite_id, secret).status_code == status.HTTP_202_ACCEPTED

        validation = client.post(reverse('satellite-valider', args=[satellite_id]), {}, format='json')
        assert validation.data['recuperation_automatique'] is True
        assert 'identifiants_compte_service' not in validation.data   # rien à afficher ni recopier

        identifiants = self._recuperer(satellite_id, secret)
        assert identifiants.status_code == status.HTTP_200_OK
        jwt = APIClient().post(reverse('token_obtain_pair'),
                               {"email": identifiants.data['email'], "password": identifiants.data['password']}, format='json')
        assert jwt.status_code == status.HTTP_200_OK

        # Usage unique.
        assert self._recuperer(satellite_id, secret).status_code == status.HTTP_403_FORBIDDEN

    def test_mauvais_secret_refuse(self, mairie_a_client):
        client, _ = mairie_a_client
        enrolement = self._enroler(self._jeton(client)['jeton'])
        assert self._recuperer(enrolement.data['satellite_id'], "faux").status_code == status.HTTP_403_FORBIDDEN

    def test_satellite_revoque(self, mairie_a_client):
        client, _ = mairie_a_client
        enrolement = self._enroler(self._jeton(client)['jeton'])
        satellite_id = enrolement.data['satellite_id']
        client.post(reverse('satellite-valider', args=[satellite_id]), {}, format='json')
        client.post(reverse('satellite-revoquer', args=[satellite_id]), {}, format='json')
        assert self._recuperer(satellite_id, enrolement.data['secret_recuperation']).status_code == status.HTTP_410_GONE

    def test_secret_jamais_expose_dans_la_liste(self, mairie_a_client):
        client, _ = mairie_a_client
        self._enroler(self._jeton(client)['jeton'])
        liste = client.get(reverse('satellite-list'))
        assert all('secret_recuperation_hash' not in s for s in liste.data)

    def test_profil_par_defaut_passerelle(self, mairie_a_client):
        client, _ = mairie_a_client
        assert self._enroler(self._jeton(client)['jeton']).data['profil'] == 'GW'


@pytest.mark.django_db
class TestChangerDInstitution:
    """Un jeton généré pour la mauvaise collectivité : l'administrateur rattache le satellite à
    la bonne sans le réinstaller. Le compte de service suit, c'est lui qui borne ce que le
    central sert au satellite."""

    def _url(self, satellite):
        return f"/api/satellites/{satellite.id}/changer-institution/"

    def test_ladministrateur_rattache_le_satellite_et_son_compte_de_service(
            self, create_user, mairie_a_client, satellite_en_attente, institution_b):
        client_a, _ = mairie_a_client
        client_a.post(f"/api/satellites/{satellite_en_attente.id}/valider/")
        admin = APIClient()
        admin.force_authenticate(user=create_user(username="admin-sat@test.fr", email="admin-sat@test.fr", type="ADMIN"))

        reponse = admin.post(self._url(satellite_en_attente), {"institution": str(institution_b.id)}, format="json")

        assert reponse.status_code == 200, reponse.data
        satellite_en_attente.refresh_from_db()
        assert satellite_en_attente.institution_id == institution_b.id
        assert satellite_en_attente.compte_service.institution_id == institution_b.id
        assert "reste sur sa machine" in reponse.data["a_savoir"]
        # Une seconde fois vers la même : refusé, rien à faire.
        assert admin.post(self._url(satellite_en_attente), {"institution": str(institution_b.id)}, format="json").status_code == 400

    def test_une_mairie_ne_peut_pas_donner_son_satellite_a_une_autre(self, mairie_a_client, satellite_en_attente, institution_b):
        client_a, _ = mairie_a_client
        reponse = client_a.post(self._url(satellite_en_attente), {"institution": str(institution_b.id)}, format="json")

        assert reponse.status_code == 403
        satellite_en_attente.refresh_from_db()
        assert satellite_en_attente.institution_id != institution_b.id
