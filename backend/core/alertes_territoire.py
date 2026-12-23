"""Les alertes déclarées par l'autorité d'un territoire (19/12/2026, Nouvelle-Calédonie ;
21/12/2026, tout l'outre-mer, chaque bassin avec ses phases : voir CYCLONE_PAR_TERRITOIRE).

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

#: Les phases cycloniques n'ont pas le même nom partout (21/12/2026, tout l'outre-mer) :
#: chaque bassin a son dispositif, déclaré par le préfet ou le haut-commissaire. Niveau ->
#: (libellé, rang), dans l'ordre des phases. Le rang sert d'échelle commune aux seuils des
#: règles d'alerte (1 = se préparer, 2 = alerte, 3 = danger imminent, 4 = confinement strict
#: ou sauvegarde) : une règle « à partir de l'alerte 2 » vaut « à partir du rouge » aux Antilles.
CYCLONE_NC = {
    "PRE_ALERTE": ("Pré-alerte cyclonique", 1),
    "ALERTE_1": ("Alerte cyclonique de niveau 1", 2),
    "ALERTE_2": ("Alerte cyclonique de niveau 2", 3),
    "SAUVEGARDE": ("Phase de sauvegarde", 4),
}
#: Guadeloupe, Martinique, Saint-Barthélemy, Saint-Martin : vigilance cyclonique en couleurs.
CYCLONE_ANTILLES = {
    "JAUNE": ("Vigilance jaune cyclone : soyez attentifs", 1),
    "ORANGE": ("Vigilance orange cyclone : préparez-vous", 2),
    "ROUGE": ("Vigilance rouge cyclone : protégez-vous", 3),
    "VIOLET": ("Vigilance violette cyclone : confinez-vous", 4),
    "GRIS": ("Vigilance grise : restez prudents", 4),
}
#: La Réunion, Mayotte et la Polynésie française : vigilance, alertes orange, rouge,
#: violette (confinement strict), phase de sauvegarde.
CYCLONE_ALERTES_COULEURS = {
    "VIGILANCE_CYCLONIQUE": ("Vigilance cyclonique", 1),
    "ALERTE_ORANGE": ("Alerte orange cyclonique", 2),
    "ALERTE_ROUGE": ("Alerte rouge cyclonique", 3),
    "ALERTE_VIOLETTE": ("Alerte violette : confinement strict", 4),
    "SAUVEGARDE": ("Phase de sauvegarde", 4),
}
TSUNAMI_NIVEAUX = {
    "VIGILANCE": ("Vigilance tsunami", 2),
    "ALERTE": ("Alerte tsunami : évacuation des zones côtières", 4),
}
#: Territoire -> dispositif cyclonique. Absent : pas de saison cyclonique (Guyane,
#: Saint-Pierre-et-Miquelon), seule l'alerte tsunami est proposée.
CYCLONE_PAR_TERRITOIRE = {
    "988": CYCLONE_NC, "986": CYCLONE_NC,
    "971": CYCLONE_ANTILLES, "972": CYCLONE_ANTILLES, "977": CYCLONE_ANTILLES, "978": CYCLONE_ANTILLES,
    "974": CYCLONE_ALERTES_COULEURS, "976": CYCLONE_ALERTES_COULEURS, "987": CYCLONE_ALERTES_COULEURS,
}
#: Les territoires où une alerte peut être déclarée : collectivités et départements d'outre-mer.
TERRITOIRES_DECLARANTS = ("971", "972", "973", "974", "976", "975", "977", "978", "986", "987", "988")

#: Tous les niveaux connus, quel que soit le territoire (les codes ne se recouvrent pas, ou
#: désignent la même phase : SAUVEGARDE).
NIVEAUX = {
    CYCLONE: {**CYCLONE_NC, **CYCLONE_ANTILLES, **CYCLONE_ALERTES_COULEURS},
    TSUNAMI: TSUNAMI_NIVEAUX,
}


def niveaux_de(territoire):
    """Les natures et leurs phases, dans l'ordre, pour ce territoire."""
    niveaux = {}
    if str(territoire) in CYCLONE_PAR_TERRITOIRE:
        niveaux[CYCLONE] = CYCLONE_PAR_TERRITOIRE[str(territoire)]
    if str(territoire) in TERRITOIRES_DECLARANTS:
        niveaux[TSUNAMI] = TSUNAMI_NIVEAUX
    return niveaux


CONSIGNES = {
    "PRE_ALERTE": "Préparez-vous : réserves d'eau et de vivres, radio à piles, mise à l'abri des objets.",
    "ALERTE_1": "Écoles et crèches fermées. Rentrez les objets, préparez l'abri, limitez les déplacements.",
    "ALERTE_2": "Interdiction de circuler. Restez à l'abri, ne sortez sous aucun prétexte.",
    "SAUVEGARDE": "Le danger est passé, mais restez prudents : lignes à terre, routes coupées, eau à faire bouillir.",
    "JAUNE": "Suivez l'évolution du phénomène : réserves d'eau et de vivres, radio à piles.",
    "ORANGE": "Préparez-vous : rentrez les objets, protégez les ouvertures, préparez l'abri.",
    "ROUGE": "Protégez-vous : restez chez vous ou rejoignez un abri, ne circulez pas.",
    "VIOLET": "Confinez-vous : ne sortez sous aucun prétexte, les secours ne peuvent plus intervenir.",
    "GRIS": "Le danger est passé, mais restez prudents : lignes à terre, routes coupées, eau à faire bouillir.",
    "VIGILANCE_CYCLONIQUE": "Préparez-vous : réserves d'eau et de vivres, radio à piles, mise à l'abri des objets.",
    "ALERTE_ORANGE": "Écoles fermées. Rentrez les objets, protégez les ouvertures, préparez l'abri.",
    "ALERTE_ROUGE": "Interdiction de circuler. Restez à l'abri, ne sortez sous aucun prétexte.",
    "ALERTE_VIOLETTE": "Confinement strict, y compris pour les secours : ne sortez sous aucun prétexte.",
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
    """Un administrateur de la plateforme, ou un compte de la sécurité civile, du
    haut-commissariat ou de la préfecture de ce territoire d'outre-mer."""
    from .models import UserRole

    if str(territoire) not in TERRITOIRES_DECLARANTS:
        return False
    if getattr(utilisateur, "type", None) == UserRole.ADMINISTRATOR:
        return True
    institution = getattr(utilisateur, "institution", None)
    if institution is None or not institution.type_id:
        return False
    type_code = (institution.type.code or "").lower()
    # Ailleurs qu'en Nouvelle-Calédonie, c'est la préfecture (départements d'outre-mer,
    # Saint-Pierre-et-Miquelon, Saint-Barthélemy et Saint-Martin, Wallis-et-Futuna).
    autorise = type_code in TYPES_DECLARANTS or (type_code == "prefecture" and territoire in TERRITOIRES_DECLARANTS)
    return autorise and institution.departement_code == territoire


def titre_de(alerte):
    t = libelle(alerte.nature, alerte.niveau)
    return f"{t} : {alerte.nom}" if alerte.nom else t


def texte_de(alerte):
    from .territoires import territoire_affichage

    t = territoire_affichage(alerte.territoire)
    lieu = ("communes : " + ", ".join(_noms_communes(alerte.communes))) if alerte.communes else \
        (t.nom if t else alerte.territoire)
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
    from .models import AlerteTerritoriale, Commune, Environment

    maintenant = maintenant or timezone.now()
    if not peut_declarer(utilisateur, territoire):
        raise DeclarationRefusee("Réservé à la sécurité civile, au haut-commissariat ou à la préfecture du territoire.")
    phases = niveaux_de(territoire)
    if nature not in phases:
        raise DeclarationRefusee("Nature d'alerte inconnue sur ce territoire : "
                                 + " ou ".join(phases) + ".")
    if niveau != LEVEE and niveau not in phases[nature]:
        raise DeclarationRefusee(f"Phase inconnue sur ce territoire : {', '.join(phases[nature])} ou LEVEE.")
    connues = set(Commune.objects.filter(departement_code=territoire).values_list("code", flat=True))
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
            # Second envoi de la même déclaration (l'écran a affiché une erreur, on a recliqué) :
            # c'est la même alerte, elle n'est ni recréée ni rediffusée (22/12/2026).
            for jumelle in AlerteTerritoriale.objects.filter(
                    territoire=territoire, nature=nature, niveau=niveau, levee_le__isnull=True,
                    environment=environment):
                if sorted(jumelle.communes or []) == sorted(communes):
                    return jumelle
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
    transaction.on_commit(lambda: confier_la_diffusion(alerte.pk))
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


def confier_la_diffusion(alerte_id):
    """La diffusion part en tâche de fond (22/12/2026) : faite dans la requête de celui qui
    déclare, elle était coupée au bout d'une minute et les structures en fin de liste n'avaient
    ni notification, ni courriel, ni radio. File injoignable : elle se fait ici."""
    try:
        from .tasks import diffuser_alerte_territoriale_task
        diffuser_alerte_territoriale_task.delay(str(alerte_id))
    except Exception:
        logger.exception("Alerte territoriale %s : file de tâches injoignable, diffusion directe.", alerte_id)
        diffuser(alerte_id)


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
