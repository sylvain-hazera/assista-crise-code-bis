"""Pousse vers le central les EvenementSynchronisation EN_ATTENTE accumulés localement — voir
core/sync_outbox.py pour le peuplement et SatelliteViewSet.synchroniser côté central pour
l'application. Exécuté en boucle par le conteneur `sync-sortant` (profil Full,
satellite/docker-compose.yml), toujours tenté que le central soit vu en ligne ou non par
etat_connectivite.py (décision utilisateur du 2026-09-18 : la synchro sortante ne dépend pas de
cet indicateur, elle échoue proprement toute seule si le central est injoignable).

Un coup par exécution, ou en boucle avec `--boucle SECONDES` (30/11/2026) : le jeton d'accès est
alors réutilisé d'un passage à l'autre au lieu d'une connexion par passage (core/jeton_central.py)."""
import logging

import requests
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from core import jeton_central
from core.models import EtatEvenementSynchronisation, EvenementSynchronisation

logger = logging.getLogger(__name__)


#: Messages radio dont l'état d'émission se relit au moment de la remontée (23/12/2026).
MODELES_MESSAGES_RADIO = ("MessageMeshLog", "MessageMeshtasticLog", "MessageCanalMeshCore", "MessageCanalMeshtastic")


def _payload_a_jour(evenement):
    """Le contenu de l'événement, avec l'état d'émission ACTUEL d'un message radio (23/12/2026).

    L'instantané pris à la création dit toujours « en attente ». Un message tapé ici pendant une
    coupure a pu être émis depuis par le pont, qui lisait alors la file locale : remonté « en
    attente », le central le remettait dans sa file et le pont, revenu sur le central, l'émettait
    une seconde fois."""
    payload = evenement.payload
    if evenement.modele not in MODELES_MESSAGES_RADIO or not isinstance(payload, dict):
        return payload
    from django.apps import apps
    modele = apps.get_model("core", evenement.modele)
    champs = [c for c in ("statut", "erreur", "date_envoi") if c in payload]
    actuel = modele.objects.filter(pk=evenement.objet_id).values(*champs).first() if champs else None
    if not actuel:
        return payload
    from core.sync_outbox import _valeur_serialisable
    return {**payload, **{c: _valeur_serialisable(v) for c, v in actuel.items()}}


def _remis_au_central(evenement):
    """Un message SORTANT remonté encore « en attente » est désormais dans la file du central, que
    le pont lit tant que le central répond : la copie locale ne doit plus partir à la coupure
    suivante (23/12/2026). QuerySet.update : aucun nouvel événement."""
    if evenement.modele not in MODELES_MESSAGES_RADIO:
        return
    from django.apps import apps

    from core.models import DirectionMessageMesh, StatutMessageMesh
    apps.get_model("core", evenement.modele).objects.filter(
        pk=evenement.objet_id, direction=DirectionMessageMesh.SORTANT, statut=StatutMessageMesh.EN_ATTENTE,
    ).update(statut=StatutMessageMesh.ENVOYE)


def _serialiser_evenement(evenement):
    return {
        "id": str(evenement.id),
        "modele": evenement.modele,
        "objet_id": str(evenement.objet_id),
        "action": evenement.action,
        "payload": _payload_a_jour(evenement),
        "version_de_base": evenement.version_de_base.isoformat() if evenement.version_de_base else None,
        "auteur_local_email": evenement.auteur_local_email,
        "auteur_local_nom": evenement.auteur_local_nom,
        # La zone de l'écriture locale (23/12/2026) : un exercice que rien ne rattachait à une
        # crise arrivait en production au central.
        "environment": evenement.environment,
    }


#: Événements par envoi (23/12/2026) : un lot unique dépassait les limites du WAF ou le délai de
#: la requête après une longue coupure, et repartait entier à chaque passage, sans fin.
EVENEMENTS_PAR_ENVOI = 20


def _realigner_version(evenement, modifie_le_central):
    """Pose ici le `modifie_le` du central sur l'objet qui vient d'être appliqué (23/12/2026),
    et sur les événements encore en attente pour lui : la modification locale suivante partait
    avec l'heure locale comme `version_de_base` et revenait en faux conflit."""
    from django.apps import apps
    from django.utils.dateparse import parse_datetime

    from core.sync_outbox import MUTABLE

    date = parse_datetime(modifie_le_central or "")
    if date is None or evenement.modele not in MUTABLE:
        return
    try:
        modele = apps.get_model("core", evenement.modele)
    except LookupError:
        return
    # QuerySet.update : ni auto_now ni signaux, donc aucun nouvel événement.
    modele.objects.filter(pk=evenement.objet_id).update(modifie_le=date)
    EvenementSynchronisation.objects.filter(
        modele=evenement.modele, objet_id=evenement.objet_id,
        etat=EtatEvenementSynchronisation.EN_ATTENTE,
    ).exclude(pk=evenement.pk).update(version_de_base=date)


class Command(jeton_central.CommandeEnBoucle, BaseCommand):
    help = "Pousse les événements de synchronisation locale en attente vers le central."

    def un_passage(self, *args, **options):
        central_url = settings.SATELLITE_CENTRAL_URL
        satellite_id = settings.SATELLITE_ID
        email = settings.SATELLITE_EMAIL
        password = settings.SATELLITE_PASSWORD
        if not all([central_url, satellite_id, email, password]):
            self.stdout.write(
                "SATELLITE_CENTRAL_URL/SATELLITE_ID/SATELLITE_EMAIL/SATELLITE_PASSWORD non "
                "configurés — synchronisation sortante inactive (comportement historique)."
            )
            return

        from core import sync_pieces

        evenements = list(
            EvenementSynchronisation.objects
            .filter(etat=EtatEvenementSynchronisation.EN_ATTENTE)
            .order_by("cree_le")
        )
        # Les photos (core/sync_pieces.py) partent même quand aucun événement n'attend.
        if not evenements and not sync_pieces.a_envoyer().exists():
            return

        compte = jeton_central.pour(central_url, email, password)
        try:
            jeton = compte.jeton()
        except requests.RequestException as exc:
            logger.warning("Synchronisation sortante échouée (%s) — retentée au prochain passage.", exc)
            self.stdout.write(f"Échec de connexion au central : {exc}")
            return
        if evenements:
            self._envoyer_evenements(central_url, satellite_id, jeton, evenements)
        self._envoyer_pieces(central_url, satellite_id, jeton)

    def _envoyer_pieces(self, central_url, satellite_id, jeton):
        """Les photos des biens et des dossiers, après les événements (le bien d'abord)."""
        from core import sync_pieces

        def poster(donnees, fichiers):
            try:
                reponse = requests.post(f"{central_url.rstrip('/')}/api/satellites/{satellite_id}/pieces/",
                                        data=donnees, files=fichiers, headers={"Authorization": f"Bearer {jeton}"}, timeout=120)
            except requests.RequestException as exc:
                logger.warning("Envoi d'une photo échoué (%s) — retenté au prochain passage.", exc)
                return 0, {}
            # Une réponse qui n'est pas du JSON (page du WAF, 502 pendant un déploiement) ne doit
            # plus arrêter le passage sur cette pièce (23/12/2026).
            try:
                corps = reponse.json() if reponse.content else {}
            except ValueError:
                corps = {}
            return reponse.status_code, corps

        resultat = sync_pieces.envoyer(poster)
        if resultat["envoyees"] or resultat["en_attente"]:
            self.stdout.write(f"Photos : {resultat['envoyees']} envoyée(s), {resultat['en_attente']} en attente.")

    def _envoyer_evenements(self, central_url, satellite_id, jeton, evenements):
        """Par paquets ; le passage s'arrête au premier échec d'envoi (23/12/2026)."""
        for debut in range(0, len(evenements), EVENEMENTS_PAR_ENVOI):
            if not self._envoyer_paquet(central_url, satellite_id, jeton, evenements[debut:debut + EVENEMENTS_PAR_ENVOI]):
                return

    def _envoyer_paquet(self, central_url, satellite_id, jeton, evenements):
        try:
            reponse = requests.post(
                f"{central_url.rstrip('/')}/api/satellites/{satellite_id}/synchroniser/",
                json={"evenements": [_serialiser_evenement(e) for e in evenements]},
                headers={"Authorization": f"Bearer {jeton}"},
                timeout=60,
            )
            reponse.raise_for_status()
        except requests.RequestException as exc:
            # Central injoignable ou en erreur : rien à marquer, tout reste EN_ATTENTE pour le
            # prochain passage — jamais de connexion synchrone bloquante, voir la docstring du
            # module EvenementSynchronisation.
            logger.warning("Synchronisation sortante échouée (%s) — retentée au prochain passage.", exc)
            self.stdout.write(f"Échec de connexion au central : {exc}")
            return False

        try:
            resultats = reponse.json().get("resultats", [])
        except (ValueError, AttributeError):
            logger.warning("Réponse illisible du central à la synchronisation — retentée au prochain passage.")
            return False
        resultats_par_id = {r["id"]: r for r in resultats}
        applique, en_conflit, en_erreur = 0, 0, 0
        for evenement in evenements:
            resultat = resultats_par_id.get(str(evenement.id))
            if resultat is None:
                continue
            if resultat["resultat"] in ("applique", "deja_applique"):
                # filter().update : l'événement a pu être remplacé par une saisie locale faite
                # pendant l'envoi (sync_outbox.enregistrer_evenement le supprime alors).
                EvenementSynchronisation.objects.filter(pk=evenement.pk).update(
                    etat=EtatEvenementSynchronisation.SYNCHRONISE, synchronise_le=timezone.now())
                _realigner_version(evenement, resultat.get("modifie_le"))
                _remis_au_central(evenement)
                applique += 1
            elif resultat["resultat"] == "conflit":
                # Jamais retenté automatiquement : un administrateur doit arbitrer côté central
                # (ConflitSynchronisation) — retenter reposterait le même conflit en boucle.
                evenement.etat = EtatEvenementSynchronisation.CONFLIT
                evenement.erreur = resultat.get("detail", "")
                evenement.save(update_fields=["etat", "erreur"])
                en_conflit += 1
            else:
                # "erreur" : laissé EN_ATTENTE pour être retenté (peut être transitoire côté
                # central) — seul le message est mémorisé pour diagnostic.
                evenement.erreur = resultat.get("detail", "")
                evenement.save(update_fields=["erreur"])
                en_erreur += 1

        self.stdout.write(f"Synchronisation sortante : {applique} appliqué(s), {en_conflit} en conflit, {en_erreur} en erreur.")
        return True
