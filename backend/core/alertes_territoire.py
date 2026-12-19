"""Les alertes déclarées par l'autorité d'un territoire (19/12/2026, Nouvelle-Calédonie).

En Nouvelle-Calédonie, les phases cycloniques (pré-alerte, alerte de niveau 1, alerte de
niveau 2, phase de sauvegarde, puis levée) et l'alerte tsunami sont DÉCIDÉES par l'autorité,
pas lues dans un flux : ni la vigilance de Météo-France, ni aucune source ouverte ne les
publie sous une forme exploitable. La sécurité civile (DSCGR) ou le haut-commissariat les
saisissent ; Assista-Crise les porte :

1. à toutes les structures du territoire (ou des communes visées) : notification du site et de
   l'application, urgente à partir de l'alerte de niveau 2 et pour l'alerte tsunami ;
2. par le moteur des alertes automatiques (phénomènes CYCLONE et TSUNAMI de
   core/alertes_naturelles.py) : courriel et radio selon les règles de chaque structure.

Chaque changement de phase est un nouvel événement pour le moteur (la phase est dans sa clé) :
la structure est prévenue à chaque phase, jamais deux fois de la même.
"""
import logging

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

CYCLONE, TSUNAMI = "CYCLONE", "TSUNAMI"
LEVEE = "LEVEE"

#: Niveau -> (libellé, rang). Le rang sert d'échelle aux seuils des règles d'alerte
#: (alerte / exceptionnel).
NIVEAUX = {
    CYCLONE: {
        "PRE_ALERTE": ("Pré-alerte cyclonique", 1),
        "ALERTE_1": ("Alerte cyclonique de niveau 1", 2),
        "ALERTE_2": ("Alerte cyclonique de niveau 2", 3),
        "SAUVEGARDE": ("Phase de sauvegarde", 4),
    },
    TSUNAMI: {
        "VIGILANCE": ("Vigilance tsunami", 2),
        "ALERTE": ("Alerte tsunami : évacuation des zones côtières", 4),
    },
}
CONSIGNES = {
    "PRE_ALERTE": "Préparez-vous : réserves d'eau et de vivres, radio à piles, mise à l'abri des objets.",
    "ALERTE_1": "Écoles et crèches fermées. Rentrez les objets, préparez l'abri, limitez les déplacements.",
    "ALERTE_2": "Interdiction de circuler. Restez à l'abri, ne sortez sous aucun prétexte.",
    "SAUVEGARDE": "Le danger est passé, mais restez prudents : lignes à terre, routes coupées, eau à faire bouillir.",
    "VIGILANCE": "Éloignez-vous des plages et du bord de mer, écoutez la radio.",
    "ALERTE": "Évacuez immédiatement les zones côtières vers les hauteurs.",
}
#: À partir de ce rang, la notification est urgente (elle sonne même la nuit).
RANG_URGENT = 3
#: Les types d'institution qui peuvent déclarer (en minuscules).
TYPES_DECLARANTS = {"dscgr", "haut_commissariat"}


class DeclarationRefusee(Exception):
    pass


def libelle(nature, niveau):
    if niveau == LEVEE:
        return "Levée de l'alerte cyclonique" if nature == CYCLONE else "Levée de l'alerte tsunami"
    return NIVEAUX.get(nature, {}).get(niveau, (niveau, 0))[0]


def rang(nature, niveau):
    return NIVEAUX.get(nature, {}).get(niveau, ("", 0))[1]


def peut_declarer(utilisateur, territoire):
    """Un administrateur de la plateforme, ou un compte de la sécurité civile ou du
    haut-commissariat de ce territoire."""
    from .models import UserRole

    if getattr(utilisateur, "type", None) == UserRole.ADMINISTRATOR:
        return True
    institution = getattr(utilisateur, "institution", None)
    if institution is None or not institution.type_id:
        return False
    from .territoires import TERRITOIRES

    type_code = (institution.type.code or "").lower()
    # Dans les collectivités d'outre-mer sans sécurité civile propre (19/12/2026), c'est la
    # préfecture (Saint-Pierre-et-Miquelon, Saint-Barthélemy et Saint-Martin, Wallis-et-Futuna).
    autorise = type_code in TYPES_DECLARANTS or (type_code == "prefecture" and territoire in TERRITOIRES)
    return autorise and institution.departement_code == territoire


def titre_de(alerte):
    t = libelle(alerte.nature, alerte.niveau)
    return f"{t} : {alerte.nom}" if alerte.nom else t


def texte_de(alerte):
    from .territoires import TERRITOIRES

    lieu = ("communes : " + ", ".join(_noms_communes(alerte.communes))) if alerte.communes else \
        (TERRITOIRES[alerte.territoire].nom if alerte.territoire in TERRITOIRES else alerte.territoire)
    morceaux = [f"{titre_de(alerte)} ({lieu})."]
    if alerte.message:
        morceaux.append(alerte.message.strip())
    consigne = CONSIGNES.get(alerte.niveau)
    if consigne:
        morceaux.append(consigne)
    return " ".join(morceaux)


def _noms_communes(codes):
    from .models import Commune

    noms = dict(Commune.objects.filter(code__in=codes).values_list("code", "nom"))
    return [noms.get(c) or c for c in codes]


def declarer(utilisateur, territoire, nature, niveau, nom="", communes=None, message="",
             alerte=None, environment=None, maintenant=None):
    """Déclare une alerte, ou fait changer de phase (ou lever, niveau LEVEE) l'alerte donnée.
    Rend l'alerte. Lève DeclarationRefusee avec un message pour l'utilisateur."""
    from .models import AlerteTerritoriale, Environment
    from .territoires import COMMUNES_PAR_TERRITOIRE

    maintenant = maintenant or timezone.now()
    if not peut_declarer(utilisateur, territoire):
        raise DeclarationRefusee("Réservé à la sécurité civile ou au haut-commissariat du territoire.")
    if nature not in NIVEAUX:
        raise DeclarationRefusee("Nature d'alerte inconnue (CYCLONE ou TSUNAMI).")
    if niveau != LEVEE and niveau not in NIVEAUX[nature]:
        raise DeclarationRefusee(f"Niveau inconnu pour {nature} : {', '.join(NIVEAUX[nature])} ou LEVEE.")
    connues = {ligne[0] for ligne in COMMUNES_PAR_TERRITOIRE.get(territoire, ())}
    communes = [str(c) for c in (communes or [])]
    inconnues = [c for c in communes if connues and c not in connues]
    if inconnues:
        raise DeclarationRefusee(f"Communes hors du territoire : {', '.join(inconnues)}.")
    environment = environment or Environment.PROD
    entree = {"niveau": niveau, "le": maintenant.isoformat(),
              "par": getattr(getattr(utilisateur, "institution", None), "nom", "") or "",
              "message": message or ""}
    with transaction.atomic():
        if alerte is None:
            if niveau == LEVEE:
                raise DeclarationRefusee("Rien à lever : aucune alerte en cours.")
            alerte = AlerteTerritoriale.objects.create(
                territoire=territoire, nature=nature, niveau=niveau, nom=(nom or "")[:80], communes=communes,
                message=message or "", declaree_par=getattr(utilisateur, "institution", None),
                declaree_par_utilisateur=utilisateur, declaree_le=maintenant, modifiee_le=maintenant,
                historique=[entree], environment=environment)
        else:
            if alerte.levee_le is not None:
                raise DeclarationRefusee("Cette alerte est déjà levée.")
            alerte.niveau = niveau
            alerte.message = message or ""
            if communes:
                alerte.communes = communes
            alerte.modifiee_le = maintenant
            alerte.historique = list(alerte.historique or []) + [entree]
            if niveau == LEVEE:
                alerte.levee_le = maintenant
            alerte.save()
    transaction.on_commit(lambda: diffuser(alerte.pk))
    return alerte


def institutions_concernees(alerte):
    """Les structures actives du territoire dont le secteur touche les communes visées (toutes
    si l'alerte vise tout le territoire)."""
    from django.db.models import Q

    from .models import Commune, Institution

    qs = Institution.objects.filter(actif=True, environment=alerte.environment,
                                    departement_code=alerte.territoire)
    if not alerte.communes:
        return list(qs)
    niveaux_inter = set(Commune.objects.filter(code__in=alerte.communes).values_list("epci_code", flat=True))
    return list(qs.filter(
        Q(secteur_niveau_effectif__in=["departement", "region", "national"])
        | Q(secteur_niveau_effectif="epci", epci_code__in=niveaux_inter)
        | Q(commune_code__in=alerte.communes)))


def personnes_de(institution):
    from .models import ContactInstitution, User
    from .permissions import INSTITUTIONAL_TYPES

    personnes = {c.utilisateur.pk: c.utilisateur for c in ContactInstitution.objects.filter(
        institution=institution, actif=True, utilisateur__is_active=True).select_related("utilisateur")}
    if not personnes:
        personnes = {u.pk: u for u in User.objects.filter(institution=institution, is_active=True,
                                                          type__in=INSTITUTIONAL_TYPES)}
    return list(personnes.values())


def diffuser(alerte_id):
    """Prévient les structures concernées, puis passe le moteur des alertes automatiques pour
    les règles CYCLONE et TSUNAMI (courriel, radio). Ne lève jamais."""
    from .models import AlerteTerritoriale
    from .notifications_application import prevenir

    alerte = AlerteTerritoriale.objects.filter(pk=alerte_id).first()
    if alerte is None:
        return 0
    urgent = rang(alerte.nature, alerte.niveau) >= RANG_URGENT
    titre, texte = titre_de(alerte), texte_de(alerte)
    prevenues = set()
    for institution in institutions_concernees(alerte):
        for personne in personnes_de(institution):
            if personne.pk in prevenues:
                continue
            prevenues.add(personne.pk)
            try:
                prevenir(personne, titre, texte, urgent=urgent, lien="/admin/alertes-territoire",
                         institution=institution, environment=alerte.environment)
            except Exception:
                logger.exception("Alerte territoriale %s : %s non prévenu.", alerte.pk, personne.pk)
    if alerte.niveau != LEVEE:
        try:
            from .alertes_naturelles import evaluer
            evaluer(phenomenes=[alerte.nature])
        except Exception:
            logger.exception("Alerte territoriale %s : moteur des alertes en échec.", alerte.pk)
    return len(prevenues)


def en_cours(territoire=None, environment=None):
    from .models import AlerteTerritoriale

    qs = AlerteTerritoriale.objects.filter(levee_le__isnull=True)
    if territoire:
        qs = qs.filter(territoire=territoire)
    if environment:
        qs = qs.filter(environment=environment)
    return qs


def en_dict(alerte):
    return {
        "id": str(alerte.pk), "territoire": alerte.territoire, "nature": alerte.nature,
        "niveau": alerte.niveau, "libelle": libelle(alerte.nature, alerte.niveau),
        "rang": rang(alerte.nature, alerte.niveau), "nom": alerte.nom, "communes": alerte.communes,
        "message": alerte.message, "consigne": CONSIGNES.get(alerte.niveau, ""),
        "declaree_par": alerte.declaree_par.nom if alerte.declaree_par_id else "",
        "declaree_le": alerte.declaree_le.isoformat(), "modifiee_le": alerte.modifiee_le.isoformat(),
        "levee_le": alerte.levee_le.isoformat() if alerte.levee_le else None,
        "historique": alerte.historique,
    }
