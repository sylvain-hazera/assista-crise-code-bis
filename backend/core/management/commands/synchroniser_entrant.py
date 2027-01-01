"""Applique localement le rafraîchissement central -> local (SatelliteViewSet.donnees) — deux
régimes, voir core/sync_outbox.py pour le détail complet de chacun :

- **Dossier/Mission** (MUTABLE, voir `appliquer_objet_mutable`) : un objet avec une écriture
  locale encore EN_ATTENTE est ignoré (jamais écrasé silencieusement — exactement ce que toute
  cette mécanique existe pour éviter). `modifie_le` posé à la valeur EXACTE reçue du central
  (pas "maintenant" — auto_now l'aurait sinon réécrasée) via `QuerySet.update()`, qui ne
  déclenche aucun signal : c'est ce qui permet à une future écriture locale de capturer une
  `version_de_base` qui correspond vraiment à ce que le central connaît, plutôt qu'un horodatage
  local arbitraire qui déclencherait un faux conflit au prochain envoi. Un conflit déjà tranché
  côté central (`ConflitSynchronisationViewSet.resoudre`) redescend donc automatiquement dès ce
  passage, puisque rien ne le bloque plus une fois résolu.
- **Crisis/Request/Offer/Information** (voir `sync_outbox.appliquer_payload_pull`) : upsert par
  id, jamais de conflit possible à détecter (pas dans `sync_outbox.MODELES_SYNCHRONISABLES` —
  jamais édités localement, alimentés par les citoyens via internet, le central fait toujours
  autorité). Les FK vers un catalogue partagé (RequestType/OfferType/InformationType/
  MaterielCatalogue/Competence, peuplé indépendamment par ses propres migrations sur chaque
  déploiement — un même uuid n'a AUCUNE raison de coïncider entre central et satellite) sont
  résolues par clé naturelle (nom métier) plutôt que par id, get_or_create localement si
  absentes — voir sync_outbox.MODELES_PULL_SEUL. Un auteur (`author`) pas encore connu
  localement (aucun mécanisme de synchronisation des comptes utilisateurs à ce jour) est mis à
  None plutôt que de bloquer tout l'enregistrement.
- **Comptes** de l'institution du satellite (voir core/sync_comptes.py) : connexion locale avec
  les identifiants habituels. Copiés en premier.
- **Équipes et radio** de l'institution (companions, canaux, contacts, nœuds attribués,
  répéteurs, voir core/sync_referentiel.py) : sans elles, le pont radio basculé sur le backend
  local hors ligne n'y trouvait pas son propre companion.
- Le tout deux fois : zone de production, puis zone de démonstration."""
import logging

import requests
from django.conf import settings
from django.core.management.base import BaseCommand

from core import jeton_central, sync_liens
from core.models import EtatEvenementSynchronisation, EvenementSynchronisation

logger = logging.getLogger(__name__)

# L'ordre compte : chacun après ce qu'il cite (un dossier cite une crise, une mission, une demande).
MODELES_ENTRANTS = ("Crisis", "Mission", "Request", "Offer", "Information", "Dossier")
MODELES_MUTABLES_ENTRANTS = ("Mission", "Dossier")
CLES_JSON_PAR_MODELE = {
    "Dossier": "dossiers", "Mission": "missions", "Habitation": "habitations",
    "Crisis": "crises", "Request": "demandes", "Offer": "offres", "Information": "signalements",
}


def appliquer_objet_mutable(apps_get_model, nom_modele, item, competences=None):
    """Renvoie "applique", "ignore_local_en_attente" ou "erreur" — jamais tout ou rien pour le
    lot entier (voir la docstring du module)."""
    objet_id = item["id"]
    if EvenementSynchronisation.objects.filter(
        modele=nom_modele, objet_id=objet_id, etat=EtatEvenementSynchronisation.EN_ATTENTE,
    ).exists():
        return "ignore_local_en_attente"

    ModeleClasse = apps_get_model('core', nom_modele)
    champs = sync_liens.recevoir_sur_le_satellite(
        nom_modele, {k: v for k, v in item.items() if k not in ("id", "modifie_le")}, competences)
    # Une géométrie arrive en GeoJSON : QuerySet.update() ne la convertit pas d'elle-même.
    from django.contrib.gis.db.models import GeometryField
    from django.contrib.gis.geos import GEOSGeometry
    for champ, valeur in list(champs.items()):
        try:
            nature = ModeleClasse._meta.get_field(champ[:-3] if champ.endswith("_id") else champ)
        except Exception:
            continue
        if isinstance(nature, GeometryField) and isinstance(valeur, str):
            champs[champ] = GEOSGeometry(valeur)
    modifie_le_central = item["modifie_le"]

    if ModeleClasse.objects.filter(pk=objet_id).exists():
        ModeleClasse.objects.filter(pk=objet_id).update(modifie_le=modifie_le_central, **champs)
    else:
        objet = ModeleClasse(id=objet_id, **champs)
        objet._synchronisation_entrante = True
        objet.save()
        ModeleClasse.objects.filter(pk=objet_id).update(modifie_le=modifie_le_central)

    # La copie centrale vient d'être acceptée comme nouvelle référence : un conflit resté en
    # l'état (déjà tranché côté central, voir ConflitSynchronisationViewSet.resoudre) n'a plus
    # lieu d'être bloquant localement.
    EvenementSynchronisation.objects.filter(
        modele=nom_modele, objet_id=objet_id, etat=EtatEvenementSynchronisation.CONFLIT,
    ).delete()
    return "applique"


class Command(jeton_central.CommandeEnBoucle, BaseCommand):
    help = "Applique localement le rafraîchissement central -> local (SatelliteViewSet.donnees)."

    def un_passage(self, *args, **options):
        central_url = settings.SATELLITE_CENTRAL_URL
        satellite_id = settings.SATELLITE_ID
        email = settings.SATELLITE_EMAIL
        password = settings.SATELLITE_PASSWORD
        if not all([central_url, satellite_id, email, password]):
            self.stdout.write(
                "SATELLITE_CENTRAL_URL/SATELLITE_ID/SATELLITE_EMAIL/SATELLITE_PASSWORD non "
                "configurés — synchronisation entrante inactive (comportement historique)."
            )
            return

        base = f"{central_url.rstrip('/')}/api/satellites/{satellite_id}"
        compte = jeton_central.pour(central_url, email, password)
        try:
            jeton = compte.jeton()
        except requests.RequestException as exc:
            logger.warning("Synchronisation entrante échouée (%s) — retentée au prochain passage.", exc)
            self.stdout.write(f"Échec de connexion au central : {exc}")
            return

        # Comptes d'abord : les équipes (membres) et les nœuds radio attribués à une personne
        # (core/sync_referentiel.py) ne peuvent citer que des comptes déjà présents localement.
        self._copier_comptes(base, jeton)
        # Adresses de la commune (core/sync_adresses.py) : rien quand rien n'a changé.
        self._copier_adresses(base, jeton)

        # Production puis zone de démonstration (21/10/2026) : la même copie pour chacune, le
        # central choisit la zone d'après l'en-tête X-Environment (get_active_environment). Une
        # passe en échec n'empêche pas l'autre -- un central pas encore à jour refuse la démo
        # (compte de service sans demo_role, voir migration 0211) sans bloquer la production.
        for environnement in ("PROD", "DEMO"):
            try:
                reponse = requests.get(
                    f"{base}/donnees/",
                    headers={"Authorization": f"Bearer {jeton}", "X-Environment": environnement},
                    timeout=60,
                )
                reponse.raise_for_status()
            except requests.RequestException as exc:
                compte.oublier_si_refuse(exc)
                logger.warning("Synchronisation entrante %s échouée (%s) — retentée au prochain passage.", environnement, exc)
                self.stdout.write(f"Échec de la synchronisation {environnement} : {exc}")
                continue
            self._appliquer_donnees(environnement, reponse.json())
            self._rapatrier_pieces(base, jeton, environnement)

    def _appliquer_donnees(self, environnement, donnees):
        from django.apps import apps

        from core.sync_outbox import appliquer_payload_pull
        from core.sync_referentiel import appliquer_referentiel

        compteurs = {"applique": 0, "ignore_local_en_attente": 0, "erreur": 0}

        competences = {}
        try:
            competences = sync_liens.inscrire_structures(donnees.get("structures"))
        except Exception:
            logger.exception("Échec de l'inscription des structures citées")
        for nom_modele in MODELES_ENTRANTS:
            ModeleClasse = apps.get_model('core', nom_modele)
            for item in donnees.get(CLES_JSON_PAR_MODELE[nom_modele], []):
                try:
                    if nom_modele in MODELES_MUTABLES_ENTRANTS:
                        resultat = appliquer_objet_mutable(apps.get_model, nom_modele, item, competences)
                    else:
                        appliquer_payload_pull(apps.get_model, ModeleClasse, nom_modele, item)
                        resultat = "applique"
                except Exception:
                    logger.exception("Échec application entrante %s %s", nom_modele, item.get("id"))
                    resultat = "erreur"
                compteurs[resultat] += 1

        # Crises closes au central (23/12/2026) : closes ici aussi. QuerySet.update : aucun signal,
        # rien qui reparte vers le central. Les données qu'elles portent restent sur le satellite.
        from django.utils.dateparse import parse_datetime

        from core.models import Crisis
        for item in donnees.get("crises_closes", []):
            fin = parse_datetime(str(item.get("end_date") or ""))
            if fin is not None:
                Crisis.objects.filter(pk=item.get("id"), end_date__isnull=True).update(end_date=fin)

        # Biens évalués des crises (core/evaluation_terrain.py) : après les crises qu'ils citent,
        # et après le catalogue des types de bien (même identifiant partout, TypeBien.id_de).
        from core.models import TypeBien
        for item in donnees.get("types_bien", []):
            try:
                if not TypeBien.objects.filter(pk=item["id"]).exists():
                    TypeBien.objects.bulk_create([TypeBien(id=item["id"], nom=item["nom"], cle=item["cle"],
                                                           a_une_adresse=item["a_une_adresse"], ordre=item["ordre"])],
                                                 ignore_conflicts=True)
            except Exception:
                logger.exception("Échec application entrante TypeBien %s", item.get("id"))
        for item in donnees.get("habitations", []):
            try:
                resultat = appliquer_objet_mutable(apps.get_model, "Habitation", item)
            except Exception:
                logger.exception("Échec application entrante Habitation %s", item.get("id"))
                resultat = "erreur"
            compteurs[resultat] += 1

        # Équipes et radio (core/sync_referentiel.py) : après les crises, missions et annonces,
        # qu'une équipe ou un canal peut citer.
        referentiel = appliquer_referentiel(donnees.get("referentiel") or {})
        # Le stock de l'institution (core/sync_stock.py) : après le référentiel, parce qu'un
        # mouvement cite une équipe et un dépôt de point cite son point.
        from core.sync_stock import appliquer as appliquer_stock
        stock = appliquer_stock(donnees.get("stock") or {})
        self.stdout.write(f"Stock : {stock['applique']} ligne(s) inscrite(s), {stock['ignore']} déjà là, {stock['erreur']} erreur(s).")

        self.stdout.write(
            f"Synchronisation entrante {environnement} : {compteurs['applique']} appliqué(s), "
            f"{compteurs['ignore_local_en_attente']} ignoré(s) (écriture locale en attente), "
            f"{compteurs['erreur']} erreur(s) ; équipes et radio : {referentiel['applique']} appliqué(s), "
            f"{referentiel['ignore']} ignoré(s), {referentiel['erreur']} erreur(s)."
        )

    def _rapatrier_pieces(self, base, jeton, environnement):
        """Les fichiers joints au plan dont la ligne est arrivée mais pas encore le contenu : on
        les demande un par un, une seule fois, et on les range chiffrés avec la clé du satellite.
        Une pièce en échec est retentée au passage suivant."""
        from django.core.files.base import ContentFile

        from core.models import PieceJointePCS

        faits = echecs = 0
        for piece in PieceJointePCS.objects.filter(environment=environnement):
            stockage = piece.fichier.storage
            if piece.fichier.name and stockage.exists(piece.fichier.name):
                continue
            try:
                reponse = requests.get(f"{base}/piece-plan/{piece.id}/", headers={
                    "Authorization": f"Bearer {jeton}", "X-Environment": environnement}, timeout=120)
                reponse.raise_for_status()
                nom = stockage.save(piece.fichier.name or f"documents/{piece.id}", ContentFile(reponse.content))
                if nom != piece.fichier.name:
                    PieceJointePCS.objects.filter(pk=piece.pk).update(fichier=nom)
                faits += 1
            except Exception as exc:  # noqa: BLE001 -- retenté au passage suivant
                logger.warning("Fichier du plan %s non rapatrié (%s).", piece.id, type(exc).__name__)
                echecs += 1
        if faits or echecs:
            self.stdout.write(f"Fichiers du plan {environnement} : {faits} rapatrié(s), {echecs} en échec.")

    def _copier_adresses(self, base, jeton):
        """Référentiel d'adresses (rattachement du registre, secteurs, dégâts hors ligne). Une
        panne ici n'empêche pas le reste de la synchronisation."""
        from core import sync_adresses

        def lire(params):
            reponse = requests.get(f"{base}/adresses/", params=params,
                                   headers={"Authorization": f"Bearer {jeton}"}, timeout=120)
            reponse.raise_for_status()
            return reponse.json()

        try:
            resultat = sync_adresses.copier(lire)
            if resultat["ecrites"]:
                self.stdout.write(f"Adresses : {resultat['ecrites']} copiée(s), "
                                  f"{resultat['communes_nouvelles']} commune(s) nouvelle(s).")
        except requests.RequestException as exc:
            logger.warning("Copie des adresses échouée (%s) — retentée au prochain passage.", exc)
        except Exception:
            logger.exception("Échec de la copie des adresses")

    def _copier_comptes(self, base, jeton):
        """Comptes de l'institution (connexion locale sans internet, voir core/sync_comptes.py)."""
        try:
            reponse_comptes = requests.get(
                f"{base}/comptes/", headers={"Authorization": f"Bearer {jeton}"}, timeout=60,
            )
            reponse_comptes.raise_for_status()
            from core.sync_comptes import appliquer_comptes
            resultat_comptes = appliquer_comptes(reponse_comptes.json())
            self.stdout.write(
                f"Comptes : {resultat_comptes['crees']} créé(s), {resultat_comptes['mis_a_jour']} mis à jour, "
                f"{resultat_comptes['desactives']} désactivé(s), {resultat_comptes['ignores']} ignoré(s)."
            )
        except requests.RequestException as exc:
            logger.warning("Copie des comptes échouée (%s) — retentée au prochain passage.", exc)
        except Exception:
            logger.exception("Échec de l'application des comptes")
