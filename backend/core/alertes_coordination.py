"""Alertes automatiques par coordination départementale (01/01/2027).

Une association nationale est UNE institution, organisée en coordinations (`Team.echelon` :
nationale, zone de défense, régionale, départementale). Ses alertes ne valaient que pour la
commune de son siège. Ici, chaque coordination départementale a les siennes : son département,
ses membres, ses seuils.

- **Le modèle national** : des règles de portée MODELE, jamais évaluées. Une coordination qu'on
  active en reçoit une copie ; tant qu'une ligne n'est pas modifiée sur place (`suit_modele`),
  elle suit les changements du modèle.
- **Les destinataires** : les cadres de la coordination encore rattachés à l'association (sans
  cadre, ses membres), ou son tableau « Qui est prévenu » (core/destinataires_alerte.py). Plus
  personne : la coordination au-dessus reçoit à sa place, pour qu'aucune alerte ne se perde.
- **Les échelons au-dessus** (région, zone, national) : prévenus dans l'application de
  l'EXCEPTIONNEL seulement, une fois par événement, et tout se lit dans la vue d'ensemble.
- **Qui règle** : la règle de l'arbre (core/gestion_equipes.py) ; le modèle, le bureau.
"""
import logging

from django.core.cache import cache
from django.db import transaction

logger = logging.getLogger(__name__)

#: Les régions d'outre-mer n'ont pas de coordination départementale : la régionale en tient lieu.
#: Code INSEE de région -> département.
REGIONS_MONODEPARTEMENTALES = {"01": "971", "02": "972", "03": "973", "04": "974", "06": "976"}
CHAMPS_DU_MODELE = ("actif", "seuils", "application", "email", "radio_si_exceptionnel", "silence_nuit", "destinataires")


class ActivationImpossible(ValueError):
    pass


def departement_de(equipe):
    """Le département qu'une coordination surveille, ou "" (ce n'est pas son rôle)."""
    if equipe is None:
        return ""
    if equipe.echelon == "DEPARTEMENTAL":
        return equipe.territoire_code or ""
    if equipe.echelon == "REGIONAL":
        return REGIONS_MONODEPARTEMENTALES.get(equipe.territoire_code, "")
    return ""


def coordinations(institution):
    """Les coordinations de l'institution qui peuvent porter des alertes, par département."""
    from .models import Team

    equipes = (Team.objects.filter(institution=institution, actif=True, echelon__in=("DEPARTEMENTAL", "REGIONAL"))
               .select_related("equipe_parente"))
    return sorted((e for e in equipes if departement_de(e)), key=departement_de)


# ── Les personnes ─────────────────────────────────────────────────────────────

def membres(equipe, cadres_seulement=False):
    """Les membres qui recevraient l'alerte : compte actif, toujours rattachés à l'association."""
    from .models import ContactInstitution

    rattaches = ContactInstitution.objects.filter(institution_id=equipe.institution_id, actif=True).values("utilisateur_id")
    personnes = {u.pk: u for u in equipe.members.filter(is_active=True, pk__in=rattaches)}
    if cadres_seulement:
        cadres = set(equipe.membres_encadrement.values_list("pk", flat=True)) | {equipe.leader_id}
        personnes = {pk: u for pk, u in personnes.items() if pk in cadres} or personnes
    return list(personnes.values())


def au_dessus(equipe):
    """Les coordinations au-dessus, de la plus proche à la nationale."""
    vus, courant, chaine = {equipe.pk}, equipe.equipe_parente, []
    while courant is not None and courant.pk not in vus:
        vus.add(courant.pk)
        if courant.echelon and courant.actif and courant.institution_id == equipe.institution_id:
            chaine.append(courant)
        courant = courant.equipe_parente
    return chaine


def destinataires(regle):
    """Les cadres de la coordination (01/01/2027) ; sans cadre, ses membres."""
    for equipe in (regle.equipe, *au_dessus(regle.equipe)):
        personnes = membres(equipe, cadres_seulement=True)
        if personnes:
            return personnes
    return []


def prevenir_au_dessus(regle, alerte, deja):
    """L'exceptionnel remonte, dans l'application seulement : un même événement sur cinq
    départements ne fait sonner la région qu'une fois. Rend le nombre de personnes prévenues."""
    from .alertes_naturelles import EXCEPTIONNEL, accepte, preferences_de, quand
    from .notifications_application import prevenir

    if alerte.niveau != EXCEPTIONNEL:
        return 0
    n, deja = 0, {p.pk for p in deja}
    for equipe in au_dessus(regle.equipe):
        personnes = [p for p in membres(equipe, cadres_seulement=True) if p.pk not in deja]
        choix = preferences_de(personnes)
        for personne in personnes:
            deja.add(personne.pk)
            verrou = f"alerte-coordination:{alerte.environment}:{personne.pk}:{alerte.phenomene}:{alerte.cle}"
            if not accepte(choix, personne, "application", alerte.niveau) or not cache.add(verrou, 1, 24 * 3600):
                continue
            tempo = quand(alerte)
            prevenir(personne, f"{regle.equipe.territoire_libelle or regle.equipe.name} : {alerte.titre}",
                     " ".join(t for t in (f"{tempo}." if tempo else "", alerte.detail) if t),
                     urgent=False, lien=lien(alerte, personne), institution=regle.institution,
                     environment=regle.environment)
            n += 1
    return n


def lien(alerte, personne=None):
    """La page de l'alerte ; rien pour un membre qui n'a pas accès à la page (le message porte
    déjà tout le texte)."""
    from .models import Team
    from .permissions import INSTITUTIONAL_TYPES

    if personne is not None and personne.type not in INSTITUTIONAL_TYPES:
        if not Team.objects.filter(membres_encadrement=personne, actif=True).exists():
            return ""
    return (f"/admin/alertes-automatiques?alerte={alerte.pk}&institution={alerte.institution_id}"
            f"&equipe={alerte.equipe_id}")


# ── Le modèle national et sa copie ────────────────────────────────────────────

def modele(institution, environment):
    """{phénomène: règle du modèle}. Une ligne jamais réglée vaut « active, valeurs conseillées »
    (objet non enregistré)."""
    from .alertes_naturelles import CATALOGUE, valeurs_conseillees
    from .models import RegleAlerte

    reglees = {r.phenomene: r for r in RegleAlerte.objects.filter(
        institution=institution, environment=environment, portee="MODELE", equipe=None)}
    return {p.code: reglees.get(p.code) or RegleAlerte(
        institution=institution, environment=environment, portee="MODELE", phenomene=p.code, actif=True,
        seuils=valeurs_conseillees(p)) for p in CATALOGUE}


def _copier(regle, source):
    for champ in CHAMPS_DU_MODELE:
        setattr(regle, champ, getattr(source, champ))
    regle.suit_modele = True


def completer(equipe, environment, par=None, reprendre=()):
    """Les règles d'une coordination : crée celles qui manquent d'après le modèle, et y ramène les
    phénomènes de `reprendre`. Les lignes adaptées sur place ne bougent pas."""
    from .alertes_naturelles import catalogue_du_departement
    from .models import RegleAlerte

    sources = modele(equipe.institution, environment)
    presentes = {r.phenomene: r for r in RegleAlerte.objects.filter(equipe=equipe, environment=environment)}
    for p in catalogue_du_departement(departement_de(equipe)):
        regle = presentes.get(p.code)
        if regle is not None and p.code not in reprendre:
            continue
        regle = regle or RegleAlerte(institution=equipe.institution, equipe=equipe, phenomene=p.code,
                                     environment=environment)
        _copier(regle, sources[p.code])
        regle.modifie_par = par
        regle.save()


def appliquer_modele(institution, environment, phenomenes=None):
    """Le modèle vient de changer : les lignes qui le suivent changent avec lui. Rend leur nombre."""
    from .models import RegleAlerte

    sources = modele(institution, environment)
    n = 0
    for regle in RegleAlerte.objects.filter(institution=institution, environment=environment, equipe__isnull=False,
                                            suit_modele=True):
        if regle.phenomene not in sources or (phenomenes is not None and regle.phenomene not in phenomenes):
            continue
        _copier(regle, sources[regle.phenomene])
        regle.save()
        n += 1
    return n


def regler_activation(equipe, active, environment, par=None):
    """Allume ou coupe une coordination. Les réglages sont gardés quand on coupe."""
    from .models import AlertesCoordination

    if not departement_de(equipe):
        raise ActivationImpossible(f"{equipe.name} n'est pas une coordination départementale.")
    if active and not membres(equipe):
        raise ActivationImpossible(f"{equipe.name} : personne à prévenir. Ajoutez d'abord un membre à cette coordination.")
    with transaction.atomic():
        if active:
            completer(equipe, environment, par)
        reglage, _ = AlertesCoordination.objects.update_or_create(
            equipe=equipe, environment=environment, defaults={"active": active, "modifie_par": par})
    return reglage


# ── La vue d'ensemble ─────────────────────────────────────────────────────────

def vue_d_ensemble(request, institution, environment):
    """Une ligne par département ; None pour une institution sans coordination."""
    from django.db.models import Count, Max, Q

    from .alertes_naturelles import nom_departement
    from .gestion_equipes import peut_gerer_equipe
    from .models import AlerteNaturelle, ContactInstitution, RegleAlerte, Team

    equipes = coordinations(institution)
    if not equipes:
        return None
    ids = [e.pk for e in equipes]
    allumees = set(actives(environment).filter(equipe__in=ids).values_list("equipe_id", flat=True))
    regles = {r["equipe"]: r for r in RegleAlerte.objects.filter(equipe__in=ids, environment=environment).values("equipe")
              .annotate(actives=Count("id", filter=Q(actif=True)), adaptees=Count("id", filter=Q(suit_modele=False)))}
    valides = set(ContactInstitution.objects.filter(institution=institution, actif=True, utilisateur__is_active=True)
                  .values_list("utilisateur_id", flat=True))
    personnes = {}
    for e in Team.objects.filter(pk__in=ids).prefetch_related("members", "membres_encadrement"):
        siens = {u.pk for u in e.members.all()} & valides
        personnes[e.pk] = len(siens & ({u.pk for u in e.membres_encadrement.all()} | {e.leader_id}) or siens)
    dernieres = dict(AlerteNaturelle.objects.filter(equipe__in=ids, environment=environment).values("equipe")
                     .annotate(le=Max("emise_le")).values_list("equipe", "le"))
    return [{
        "id": str(e.pk), "nom": e.name, "departement": departement_de(e), "libelle": nom_departement(departement_de(e)),
        "region": e.equipe_parente.territoire_libelle if e.echelon == "DEPARTEMENTAL" and e.equipe_parente else e.territoire_libelle,
        "active": e.pk in allumees, "destinataires": personnes.get(e.pk, 0),
        "phenomenes_actifs": regles.get(e.pk, {}).get("actives", 0), "adaptees": regles.get(e.pk, {}).get("adaptees", 0),
        "derniere_alerte": dernieres.get(e.pk), "peut_regler": peut_gerer_equipe(request, e),
    } for e in equipes]


def actives(environment):
    from .models import AlertesCoordination
    return AlertesCoordination.objects.filter(active=True, equipe__actif=True, environment=environment)


def equipes_suivies(utilisateur, institutions):
    """Pour la grande carte : les coordinations dont il est membre, et celles en dessous ; toutes
    pour le bureau."""
    from .models import ContactInstitution, Team
    from .visibilite_membres import _equipes_descendantes

    bureau = ContactInstitution.objects.filter(utilisateur=utilisateur, actif=True, membre_bureau=True,
                                               institution__in=institutions).values("institution_id")
    toutes = set(Team.objects.filter(institution__in=bureau).exclude(echelon="").values_list("pk", flat=True))
    siennes = list(Team.objects.filter(institution__in=institutions, members=utilisateur).exclude(echelon="")
                   .values_list("pk", flat=True))
    return toutes | set(_equipes_descendantes(siennes))
