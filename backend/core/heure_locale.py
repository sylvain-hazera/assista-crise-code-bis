"""L'heure telle que la lit le destinataire (20/12/2026, décision de Sylvain).

Tout est stocké en UTC. Une heure écrite par le serveur pour un humain -- mail, PDF, export,
notification -- l'est dans le fuseau du DESTINATAIRE, et le dit : « le 20/12/2026 à 18:25
(heure de Paris) ». Le fuseau se déduit du département, sinon de la structure, sinon de la
personne (sa fiche de bénévole, puis ses rattachements), sinon c'est celui de l'instance
(settings.TIME_ZONE : Paris, ou Nouméa pour une instance calédonienne).

Les messages radio n'ont pas la place d'une mention : ils restent à l'heure locale du
département annoncé (core/lieu_radio.py), sans libellé.
"""
import datetime
from zoneinfo import ZoneInfo

from django.utils import timezone

PARIS = "Europe/Paris"


def _nom_des_fuseaux():
    from .territoires import DEPARTEMENTS_OUTRE_MER, TERRITOIRES
    noms = {}
    for t in list(DEPARTEMENTS_OUTRE_MER.values()) + list(TERRITOIRES.values()):
        noms.setdefault(t.fuseau, t.nom)
    noms.update({"America/Miquelon": "Saint-Pierre-et-Miquelon",
                 "America/St_Barthelemy": "Saint-Barthélemy", "America/Marigot": "Saint-Martin",
                 "Pacific/Wallis": "Wallis-et-Futuna", "Pacific/Tahiti": "Polynésie française",
                 "Pacific/Noumea": "Nouvelle-Calédonie"})
    return noms


def fuseau_du_departement(code):
    from .meteo_france import fuseau_de
    return fuseau_de(str(code)) if code else timezone.get_default_timezone()


def fuseau_de_l_institution(institution):
    if institution is None:
        return None
    from .meteo_france import departement_de
    try:
        code = departement_de(institution)
    except Exception:
        code = None
    return fuseau_du_departement(code) if code else None


def fuseau_de_l_utilisateur(utilisateur):
    if utilisateur is None or not getattr(utilisateur, "pk", None):
        return None
    from .rattachement_departemental import departement_de, institutions_du_benevole
    code = departement_de(utilisateur)
    if code:
        return fuseau_du_departement(code)
    from .models import Institution
    for institution in Institution.objects.filter(pk__in=institutions_du_benevole(utilisateur))[:1]:
        return fuseau_de_l_institution(institution)
    return None


def fuseau_pour(utilisateur=None, institution=None, departement=None):
    """Le fuseau du destinataire : département donné, sinon structure, sinon personne."""
    if departement:
        return fuseau_du_departement(departement)
    return (fuseau_de_l_institution(institution) or fuseau_de_l_utilisateur(utilisateur)
            or timezone.get_default_timezone())


def libelle(fuseau, instant=None):
    """« heure de Paris », ou « heure de La Réunion, UTC+4 » ailleurs."""
    cle = getattr(fuseau, "key", str(fuseau))
    if cle == PARIS:
        return "heure de Paris"
    nom = _nom_des_fuseaux().get(cle, cle)
    decalage = (instant or timezone.now()).astimezone(ZoneInfo(cle)).utcoffset() or datetime.timedelta()
    total = int(decalage.total_seconds()) // 60
    signe = "+" if total >= 0 else "-"
    heures, reste = divmod(abs(total), 60)
    minutes = f":{reste:02d}" if reste else ""
    return f"heure de {nom}, UTC{signe}{heures}{minutes}"


def heure_pour(instant, format="%d/%m/%Y à %H:%M", *, utilisateur=None, institution=None,
               departement=None, fuseau=None, mention=True):
    """L'instant mis en forme dans le fuseau du destinataire, avec le fuseau entre parenthèses."""
    if instant is None:
        return ""
    fz = fuseau or fuseau_pour(utilisateur, institution, departement)
    texte = instant.astimezone(fz).strftime(format)
    return f"{texte} ({libelle(fz, instant)})" if mention else texte


def localiser(instant, **destinataire):
    """L'instant dans le fuseau du destinataire, sans mise en forme (calculs de jour, CSV)."""
    if instant is None:
        return None
    return instant.astimezone(destinataire.pop("fuseau", None) or fuseau_pour(**destinataire))
