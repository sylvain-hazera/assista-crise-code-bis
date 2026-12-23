"""Sorties et retours du matériel radio, hors mobilisation (17/12/2026).

D'après l'outil « Parc Transmissions » d'un bénévole, que Sylvain nous a montré : le jour J d'un
DPS, le matériel sort vers une équipe ou un poste sur un bon signé par qui remet et qui reçoit ;
il rentre sur un bon de retour signé par qui rend et qui contrôle. Le tableau dit à tout moment
ce qui est au local, ce qui est dehors et chez qui ; une manifestation ne se termine pas tant
que du matériel manque.
"""
from django.db import transaction
from django.utils import timezone

from .models import AppareilStock, ControleAppareilStock, LigneSortieMateriel, RetourMateriel, SignatureBon, SortieMateriel

ROLES_SORTIE = ("REMET", "RECOIT")
ROLES_RETOUR = ("REND", "CONTROLE")
ETATS_RETOUR = ("RENDU", "HS", "MANQUANT")
#: Une signature : une image PNG en data-URL, pas plus de 300 ko.
TAILLE_MAX_SIGNATURE = 300_000


class ErreurSortie(ValueError):
    pass


def lignes_ouvertes():
    return LigneSortieMateriel.objects.filter(rendu_le__isnull=True)


def ligne_ouverte(appareil):
    return lignes_ouvertes().filter(appareil=appareil).select_related("sortie").first()


def _reference(modele, prefixe, institution, environment):
    """La référence suivante de l'année. À appeler dans une transaction : la fiche de
    l'institution est verrouillée le temps de numéroter, deux bons simultanés ne prennent pas
    le même numéro."""
    from .models import Institution
    Institution.objects.select_for_update().filter(pk=institution.pk).values_list("pk", flat=True).first()
    annee = timezone.localdate().year
    n = modele.objects.filter(institution=institution, environment=environment, cree_le__year=annee).count() + 1
    return f"{prefixe}-{annee}-{n:04d}"


def destinataire(sortie):
    """« Équipe Alpha », « Poste Carrefour D936 », « Jean Dupont »."""
    morceaux = []
    if sortie.equipe_id:
        morceaux.append(f"Équipe {sortie.equipe.name}")
    if sortie.poste_id:
        morceaux.append(f"Poste {sortie.poste.intitule}")
    if sortie.destinataire:
        morceaux.append(sortie.destinataire)
    return " · ".join(morceaux) or "Sans destinataire"


@transaction.atomic
def sortir(institution, environment, appareils, par, *, manifestation=None, evenement="", equipe=None, poste=None,
           nom="", retour_prevu=None, notes=""):
    if not appareils:
        raise ErreurSortie("Choisissez le matériel qui sort.")
    if not (equipe or poste or nom.strip()):
        raise ErreurSortie("Indiquez à qui le matériel est remis : une équipe, un poste ou une personne.")
    refus = []
    verrouilles = list(AppareilStock.objects.select_for_update().filter(pk__in=[a.pk for a in appareils]))
    for a in verrouilles:
        if a.institution_id != institution.id:
            refus.append(f"{a.designation} : n'appartient pas à cette structure")
        elif a.etat != "EN_SERVICE":
            refus.append(f"{a.designation} : {a.get_etat_display().lower()}")
        else:
            ouverte = ligne_ouverte(a)
            if ouverte is not None:
                refus.append(f"{a.designation} : déjà sorti ({ouverte.sortie.reference}, {destinataire(ouverte.sortie)})")
            elif a.mobilisations.filter(rendu_le__isnull=True, mobilisation__statut="ENGAGEE").exists():
                refus.append(f"{a.designation} : parti en mobilisation")
    if refus:
        raise ErreurSortie("Refusé : " + " ; ".join(refus) + ".")
    sortie = SortieMateriel.objects.create(
        institution=institution, environment=environment, reference=_reference(SortieMateriel, "S", institution, environment),
        manifestation=manifestation, evenement=evenement[:200], equipe=equipe, poste=poste, destinataire=nom.strip()[:200],
        retour_prevu=retour_prevu, notes=notes, cree_par=par)
    LigneSortieMateriel.objects.bulk_create([LigneSortieMateriel(sortie=sortie, appareil=a) for a in verrouilles])
    return sortie


@transaction.atomic
def rentrer(institution, environment, lignes, par, *, etats=None, notes=""):
    """`lignes` : lignes ouvertes ; `etats` : {ligne_id: RENDU | HS | MANQUANT} (RENDU par défaut).
    Un appareil rendu HS passe « en panne », avec la note au carnet de contrôle."""
    # Relues sous verrou : un bon de retour envoyé deux fois ne rentre le matériel qu'une fois.
    lignes = list(LigneSortieMateriel.objects.select_for_update(of=("self",)).filter(
        pk__in=[l.pk for l in lignes], rendu_le__isnull=True).select_related("sortie", "appareil"))
    if not lignes:
        raise ErreurSortie("Rien à rentrer : ce matériel est déjà au local.")
    if any(l.sortie.institution_id != institution.id for l in lignes):
        raise ErreurSortie("Ce matériel n'appartient pas à cette structure.")
    etats = etats or {}
    if all(l.etat_retour == "MANQUANT" and etats.get(str(l.id), "RENDU") == "MANQUANT" for l in lignes):
        raise ErreurSortie("Ce matériel est déjà noté manquant.")
    probleme = any(etats.get(str(l.id), "RENDU") != "RENDU" for l in lignes)
    retour = RetourMateriel.objects.create(
        institution=institution, environment=environment, reference=_reference(RetourMateriel, "R", institution, environment),
        bilan="PROBLEME" if probleme or notes.strip() else "RAS", notes=notes, cree_par=par)
    maintenant = timezone.now()
    for l in lignes:
        etat = etats.get(str(l.id), "RENDU")
        if etat not in ETATS_RETOUR:
            raise ErreurSortie("État au retour : RENDU, HS ou MANQUANT.")
        if etat == "MANQUANT":
            # Pas rendu : la ligne reste ouverte, le retour le note.
            l.etat_retour = "MANQUANT"
            l.save(update_fields=["etat_retour"])
            continue
        l.retour, l.rendu_le, l.etat_retour = retour, maintenant, etat
        l.save(update_fields=["retour", "rendu_le", "etat_retour"])
        if etat == "HS":
            a = l.appareil
            a.etat = "EN_PANNE"
            a.save(update_fields=["etat"])
            ControleAppareilStock.objects.create(appareil=a, date=timezone.localdate(), conforme=False, auteur=par,
                                                 commentaire=f"Rendu hors service ({retour.reference}). {notes}".strip())
    return retour


def signer(bon, role, nom, image, par):
    roles = ROLES_SORTIE if isinstance(bon, SortieMateriel) else ROLES_RETOUR
    if role not in roles:
        raise ErreurSortie("Signature : " + " ou ".join(roles) + ".")
    if not str(image).startswith("data:image/png;base64,") or len(image) > TAILLE_MAX_SIGNATURE:
        raise ErreurSortie("Signature illisible.")
    if not str(nom or "").strip():
        raise ErreurSortie("Indiquez le nom de la personne qui signe.")
    champ = {"sortie": bon} if isinstance(bon, SortieMateriel) else {"retour": bon}
    if SignatureBon.objects.filter(role=role, **champ).exists():
        raise ErreurSortie("Ce bon est déjà signé à cette place.")
    return SignatureBon.objects.create(role=role, nom=str(nom).strip()[:200], image=image, utilisateur=par, **champ)


def materiel_dehors(manifestation):
    return lignes_ouvertes().filter(sortie__manifestation=manifestation)


def materiel_attendu(manifestation):
    """Ce qui doit encore rentrer avant de terminer la manifestation. Un appareil déclaré
    manquant sur un bon de retour n'est plus attendu : la perte est notée, le bilan peut se faire."""
    return materiel_dehors(manifestation).exclude(etat_retour="MANQUANT")
