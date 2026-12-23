"""Amorçage d'une commune seule (15/12/2026).

Demande de Sylvain : « comme on a l'amorçage pour un département, a-t-on un équivalent pour une
commune seule ? » Il n'y en avait pas. Une mairie qui arrivait seule n'avait que ses adresses
(chargées dès la création de l'institution). L'annuaire de crise, les risques, les sites
sensibles et les simulations attendaient que quelqu'un aille les chercher écran par écran.

Les mêmes briques que l'amorçage départemental (core/amorcage_departement.py), pour un seul
code INSEE, en une tâche de fond de quelques minutes :

1. **annuaire** : l'Annuaire de l'administration, interrogé pour la commune, ses voisines, le
   chef-lieu du département et celui de l'arrondissement. On reporte les coordonnées
   officielles de la mairie là où elle n'en a pas. Les services utiles en crise rejoignent
   l'annuaire PCS de la mairie :
   - à l'échelle du département (préfecture, SDIS, SAMU, ARS, DDT, groupement de gendarmerie),
     ceux du chef-lieu ;
   - la sous-préfecture de son arrondissement ;
   - la gendarmerie, le commissariat et le CCAS qui servent la commune ;
   - l'intercommunalité de la commune ;
   - les mairies voisines.
   Une fiche déjà présente (même identifiant Annuaire, par exemple venue d'un amorçage
   départemental) est rattachée et non recopiée. Rien n'est prévenu automatiquement :
   `prevenir_ouverture_crise` reste décoché.
2. **adresses** : la Base Adresse Nationale, si la commune n'en a encore aucune.
3. **risques** : `releve_georisques.relever_tout` (Géorisques, zonages, plans de prévention,
   Géoportail de l'urbanisme). Un relevé récent n'est pas refait.
4. **sites** : chaque source open data de sites sensibles, au périmètre de la commune, y compris
   l'annuaire des entreprises.
5. **simulations** : le pré-calcul de la simulation d'inondation et de ruissellement, sauf s'il
   est déjà fait.

Il est déclenché à la signature de la convention, au plus une fois par mois, par le bouton de
« Démarrer mon plan en une heure », et par la commande `amorcer_communes` pour rattraper les
communes déjà inscrites. Chaque étape est consignée dans `AmorcageCommune.etapes`. Après un
redéploiement, les étapes non faites reprennent (jeton anti-doublon, comme pour le
département). Seuls des codes de commune sortent du serveur.
"""
import datetime
import logging

from django.utils import timezone
from .territoires import departement_de_commune

logger = logging.getLogger(__name__)

ETAPES = ("annuaire", "adresses", "risques", "sites", "simulations")
LIBELLES = {
    "annuaire": "Annuaire de crise (services de l'État, secours, gendarmerie, intercommunalité, communes voisines)",
    "adresses": "Adresses de la commune",
    "risques": "Risques connus (Géorisques, plans de prévention, urbanisme)",
    "sites": "Sites sensibles (écoles, établissements de santé, installations classées, entreprises…)",
    "simulations": "Simulation d'inondation et de ruissellement",
}
#: Une convention renouvelée ne relance pas l'amorçage s'il date de moins d'un mois.
DELAI_RELANCE_AUTO_JOURS = 30
#: Au-delà, un amorçage sans fin consignée est tenu pour interrompu.
DUREE_MAX_HEURES = 2
SILENCE_MINUTES = 30

COG_DEPARTEMENTS = "https://www.insee.fr/fr/statistiques/fichier/8377162/v_departement_2025.csv"


def est_commune(institution) -> bool:
    return bool(institution and institution.commune_code and institution.type_id
                and (institution.type.code or "").lower() == "mairie")


def _nouveau_jeton():
    import uuid
    return uuid.uuid4().hex[:12]


# ── Lancement ──

def en_cours(institution):
    from .models import AmorcageCommune
    return next((a for a in AmorcageCommune.objects.filter(institution=institution, fin__isnull=True)
                 if not est_interrompu(a)), None)


def lancer(institution, par=None, declenchement="BOUTON", forcer=True):
    """Programme l'amorçage de la commune. Rend l'amorçage (celui en cours s'il y en a un), ou
    None si la commune ne s'y prête pas ou si, sans `forcer`, un amorçage récent existe déjà."""
    from django.db import transaction

    from .models import AmorcageCommune
    from .tasks import amorcer_commune_task

    if not est_commune(institution):
        return None
    deja = en_cours(institution)
    if deja is not None:
        return deja
    if not forcer and AmorcageCommune.objects.filter(
            institution=institution,
            debut__gte=timezone.now() - datetime.timedelta(days=DELAI_RELANCE_AUTO_JOURS)).exists():
        return None
    jeton = _nouveau_jeton()
    etapes = {e: {"statut": "EN_ATTENTE"} for e in ETAPES}
    etapes["_principal"] = {"jeton": jeton, "battement": timezone.now().isoformat()}
    amorcage = AmorcageCommune.objects.create(
        institution=institution, commune_code=institution.commune_code, lance_par=par,
        declenchement=declenchement, environment=institution.environment, etapes=etapes)
    transaction.on_commit(lambda: amorcer_commune_task.delay(str(amorcage.id), jeton))
    return amorcage


def est_interrompu(amorcage) -> bool:
    return amorcage.fin is None and timezone.now() - amorcage.debut > datetime.timedelta(hours=DUREE_MAX_HEURES)


# ── Exécution ──

def executer(amorcage, jeton=None) -> None:
    """Déroule les étapes qui ne sont pas encore terminées, en consignant chacune avant et après."""
    from .models import AmorcageCommune

    for nom in ETAPES:
        amorcage.refresh_from_db(fields=["etapes"])
        principal = amorcage.etapes.get("_principal") or {}
        if jeton and principal.get("jeton") != jeton:
            return  # une reprise plus récente a pris la main
        if (amorcage.etapes.get(nom) or {}).get("statut") in ("TERMINEE", "ECHEC"):
            continue
        amorcage.etapes["_principal"] = {**principal, "battement": timezone.now().isoformat()}
        amorcage.etapes[nom] = {"statut": "EN_COURS", "debut": timezone.now().isoformat()}
        amorcage.save(update_fields=["etapes"])
        try:
            resultat = FONCTIONS[nom](amorcage)
            amorcage.etapes[nom] = {"statut": "TERMINEE", "fin": timezone.now().isoformat(), **resultat}
        except Exception as exc:  # noqa: BLE001 -- une étape en échec n'arrête pas les autres
            logger.exception("Amorçage de la commune %s : étape %s en échec", amorcage.commune_code, nom)
            amorcage.etapes[nom] = {"statut": "ECHEC", "fin": timezone.now().isoformat(), "erreur": str(exc)[:500]}
        amorcage.save(update_fields=["etapes"])
    AmorcageCommune.objects.filter(pk=amorcage.pk).update(fin=timezone.now())
    amorcage.fin = timezone.now()


def reprendre(silence_minutes=SILENCE_MINUTES, amorcage=None) -> int:
    """Relance les amorçages de commune coupés en route (redéploiement, redémarrage) : ceux sans
    fin, récents, dont la tâche ne bat plus depuis `silence_minutes`. Rend le nombre relancé."""
    from django.db import transaction
    from django.utils.dateparse import parse_datetime

    from .models import AmorcageCommune
    from .tasks import amorcer_commune_task

    limite = timezone.now() - datetime.timedelta(minutes=silence_minutes)
    candidats = [amorcage] if amorcage is not None else list(AmorcageCommune.objects.filter(
        fin__isnull=True, debut__gte=timezone.now() - datetime.timedelta(days=3)))
    relances = 0
    for a in candidats:
        with transaction.atomic():
            a = AmorcageCommune.objects.select_for_update().get(pk=a.pk)
            if a.fin is not None:
                continue
            principal = (a.etapes or {}).get("_principal") or {}
            battement = parse_datetime(principal.get("battement") or "") if principal.get("battement") else None
            if battement is not None and battement > limite:
                continue
            jeton = _nouveau_jeton()
            for nom in ETAPES:  # l'étape coupée en route est refaite
                if (a.etapes.get(nom) or {}).get("statut") == "EN_COURS":
                    a.etapes[nom] = {"statut": "EN_ATTENTE"}
            a.etapes["_principal"] = {"jeton": jeton, "battement": timezone.now().isoformat(),
                                      "reprises": int(principal.get("reprises") or 0) + 1}
            a.save(update_fields=["etapes"])
            transaction.on_commit(lambda ident=str(a.pk), j=jeton:
                                  amorcer_commune_task.apply_async(args=[ident, j], countdown=5))
            relances += 1
    return relances


# ── Les étapes ──

def _lire_cog(url):
    import csv
    import io

    from .repertoires_departement import _lire
    return list(csv.DictReader(io.StringIO(_lire(url).decode("utf-8"))))


def chefs_lieux(departement, arrondissement, lire=_lire_cog) -> tuple:
    """(chef-lieu du département, chef-lieu de l'arrondissement), d'après le COG de l'INSEE.
    None pour ce qui ne se lit pas."""
    from django.core.cache import cache

    from .repertoires_departement import COG_ARRONDISSEMENTS

    def table(url, cle_code):
        cle = f"cog:chefs-lieux:{cle_code}"
        valeur = cache.get(cle)
        if valeur is None:
            try:
                valeur = {l[cle_code]: l.get("CHEFLIEU") for l in lire(url) if l.get(cle_code)}
            except Exception:  # noqa: BLE001
                logger.exception("Code officiel géographique illisible (%s)", url)
                return {}
            cache.set(cle, valeur, 7 * 24 * 3600)
        return valeur

    return (table(COG_DEPARTEMENTS, "DEP").get(departement),
            table(COG_ARRONDISSEMENTS, "ARR").get(arrondissement) if arrondissement else None)


def _retenir(type_service, interrogee, commune, servies, chef_lieu_dep, chef_lieu_arr) -> bool:
    """Ce service de l'Annuaire concerne-t-il la commune ?"""
    from .repertoires_departement import ECHELLE_DEPARTEMENT
    if type_service in ECHELLE_DEPARTEMENT:
        return interrogee == chef_lieu_dep
    if type_service == "sous_pref":
        return interrogee == chef_lieu_arr
    return commune in servies if servies else interrogee == commune


def etape_annuaire(amorcage, interroger=None, voisines_de=None, chefs=None, pause=None) -> dict:
    from .amorcage_departement import PAUSE_ENTRE_APPELS, SERVICES_CRISE, _completer, interroger_annuaire, \
        lire_enregistrement
    from .models import CategorieInterlocuteurPCS as C
    from .models import Commune, Institution, InterlocuteurAlertePCS
    from .repertoires_departement import arrondissements, competence, copie, voisines

    import time

    interroger = interroger or interroger_annuaire
    pause = PAUSE_ENTRE_APPELS if pause is None else pause
    mairie = amorcage.institution
    code = amorcage.commune_code
    env = amorcage.environment
    fiche_commune = Commune.objects.filter(code=code).first()
    departement = (fiche_commune.departement_code if fiche_commune else None) or \
        departement_de_commune(code)
    epci_code = fiche_commune.epci_code if fiche_commune else None
    erreurs = []

    try:
        autour = sorted((voisines_de or voisines)(departement).get(code, set()))
    except Exception as exc:  # noqa: BLE001
        autour = []
        erreurs.append(f"Communes voisines : contours illisibles ({exc})"[:200])
    if chefs is None:
        chef_dep, chef_arr = chefs_lieux(departement, arrondissements(departement).get(code))
    else:
        chef_dep, chef_arr = chefs
    a_interroger = list(dict.fromkeys([code, *autour, chef_dep, chef_arr]))
    a_interroger = [c for c in a_interroger if c]

    comptes = {"communes_interrogees": 0, "mairie_completee": False, "annuaire_ajoutes": 0,
               "annuaire_rattaches": 0, "voisines": 0, "intercommunalite": False}
    deja = set(mairie.interlocuteurs_alerte_pcs.values_list("id", flat=True))
    manuelles = {(i.nom, i.categorie) for i in mairie.interlocuteurs_alerte_pcs.filter(cle_source="")}

    def verser(fiche, categorie, organisme, interrogee):
        # Sans identifiant Annuaire (rare), une clé stable tirée du service et de son lieu.
        cle = fiche["id"] or f"annuaire:{organisme}:{interrogee}:{fiche['nom']}"[:80]
        contact = InterlocuteurAlertePCS.objects.filter(cle_source=cle, environment=env).first()
        if contact is None:
            if (fiche["nom"], categorie) in manuelles:
                return  # déjà saisie à la main par la mairie
            contact = InterlocuteurAlertePCS.objects.create(
                nom=fiche["nom"], organisme=organisme, categorie=categorie, email=fiche["email"],
                telephone=fiche["telephone"], departement_code=departement, notes=fiche["adresse"] or None,
                prevenir_ouverture_crise=False, environment=env, cle_source=cle)
            comptes["annuaire_ajoutes"] += 1
        elif contact.id in deja:
            return
        else:
            comptes["annuaire_rattaches"] += 1
        contact.institutions.add(mairie)
        deja.add(contact.id)
        if categorie == C.COMMUNE_VOISINE:
            comptes["voisines"] += 1
        if categorie == C.EPCI_INTERCOMMUNALITE:
            comptes["intercommunalite"] = True

    for interrogee in a_interroger:
        try:
            records = interroger(interrogee)
        except Exception as exc:  # noqa: BLE001
            erreurs.append(f"{interrogee} : {exc}"[:200])
            continue
        comptes["communes_interrogees"] += 1
        for record in records:
            fiche = lire_enregistrement(record)
            type_service = fiche["type"]
            if type_service == "mairie":
                if interrogee == code:
                    comptes["mairie_completee"] = _completer(mairie, fiche) or comptes["mairie_completee"]
                elif interrogee in autour:
                    verser(fiche, C.COMMUNE_VOISINE, "mairie", interrogee)
            elif type_service == "epci":
                if (epci_code and (fiche["siret"] or "").startswith(epci_code)) or code in competence(record, "epci"):
                    verser(fiche, C.EPCI_INTERCOMMUNALITE, "epci", interrogee)
            elif type_service in SERVICES_CRISE and _retenir(
                    type_service, interrogee, code, competence(record, type_service), chef_dep, chef_arr):
                verser(fiche, SERVICES_CRISE[type_service], type_service, interrogee)
        if pause:
            time.sleep(pause)

    # L'intercommunalité que l'Annuaire n'a pas rendue (siège hors des communes interrogées) :
    # sa fiche d'institution, si elle est connue ici.
    if not comptes["intercommunalite"] and epci_code:
        # Même zone que la mairie (23/12/2026) : une mairie de démonstration ne reçoit pas la
        # fiche d'un EPCI réel, ni l'inverse.
        epci = Institution.objects.filter(type__code__iexact="epci", epci_code=epci_code, actif=True,
                                          environment=env).order_by("date_creation").first()
        if epci is not None:
            fiche_epci = copie(epci, "institution", C.EPCI_INTERCOMMUNALITE, "epci")
            if fiche_epci.id not in deja:
                fiche_epci.institutions.add(mairie)
                comptes["annuaire_rattaches"] += 1
            comptes["intercommunalite"] = True
    return {"comptes": comptes, "erreurs": erreurs[:20]}


def etape_adresses(amorcage) -> dict:
    from .referentiel_adresses import charger_communes, communes_manquantes
    if not communes_manquantes([amorcage.commune_code]):
        return {"comptes": {"deja_chargees": True}}
    return {"comptes": charger_communes([amorcage.commune_code])}


def etape_risques(amorcage) -> dict:
    from .releve_georisques import relever_tout
    bilan = relever_tout(amorcage.commune_code, amorcage.environment) or {}
    erreurs = [f"{k} : {v}" for k, v in (bilan.get("erreurs") or {}).items()]
    return {"comptes": {"relevees": len(bilan.get("relevees") or []), "deja_a_jour": len(bilan.get("ignorees") or [])},
            "erreurs": erreurs[:20]}


def etape_sites(amorcage) -> dict:
    from .opendata import CONNECTEURS
    from .sites_sensibles import executer_import
    comptes, erreurs = {}, []
    for source in CONNECTEURS:
        try:
            resultat = executer_import(amorcage.institution, source,
                                       {"niveau": "commune", "code": amorcage.commune_code},
                                       environment=amorcage.environment) or {}
        except Exception as exc:  # noqa: BLE001 -- une source en panne n'arrête pas les autres
            logger.exception("Amorçage de la commune %s : source %s", amorcage.commune_code, source)
            erreurs.append(f"{source} : {exc}"[:200])
            continue
        if resultat.get("erreur"):
            erreurs.append(f"{source} : {resultat['erreur']}"[:200])
        comptes[str(source)] = int(resultat.get("crees") or 0)
    return {"comptes": comptes, "erreurs": erreurs}


def etape_simulations(amorcage) -> dict:
    from .amorcage_departement import simulations_commune
    from .models import TacheSimulationInondation
    statuts = list(TacheSimulationInondation.objects.filter(
        commune_code=amorcage.commune_code, environment=amorcage.environment).values_list("statut", flat=True))
    if len(statuts) >= 3 and all(s == "TERMINEE" for s in statuts):
        return {"comptes": {"deja_calculees": True}}
    simulations_commune(amorcage.commune_code, amorcage.environment)
    return {"comptes": {"programmees": 3}}


FONCTIONS = {"annuaire": etape_annuaire, "adresses": etape_adresses, "risques": etape_risques,
             "sites": etape_sites, "simulations": etape_simulations}


def etat(amorcage) -> dict | None:
    """Pour l'écran : les étapes lisibles, sans jeton."""
    if amorcage is None:
        return None
    return {
        "id": str(amorcage.id), "debut": amorcage.debut, "fin": amorcage.fin,
        "interrompu": est_interrompu(amorcage),
        "etapes": [{"code": e, "libelle": LIBELLES[e], **{k: v for k, v in (amorcage.etapes.get(e) or {}).items()}}
                   for e in ETAPES],
    }
