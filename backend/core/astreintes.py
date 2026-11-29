"""L'astreinte de la commune (29/11/2026) : qui reçoit l'alerte, à toute heure.

Guide PCS/PICS 2024, fiche 13 : « la commune doit s'organiser pour assurer la bonne réception
d'une alerte en toutes circonstances […] la solution la plus fréquente repose sur un système
d'astreinte » ; annexe 13 : « le contact de l'astreinte doit être transmis [à la préfecture] ».
ORSEC G1, annexe 3 : chaque acteur décrit ses « dispositions internes pour recevoir ou
transmettre une alerte à tout moment (permanence, astreinte…) ».
"""
from django.utils import timezone


def astreinte_du_moment(institution, environment) -> dict | None:
    """{personne, telephone, jusqu_au} pour l'astreinte en cours, sinon None. Le téléphone est
    une coordonnée : il ne sort qu'en zone réelle, comme partout ailleurs."""
    from .models import AstreintePCS, Environment
    aujourd_hui = timezone.localdate()
    astreinte = (AstreintePCS.objects.filter(dossier__institution=institution, environment=environment,
                                             debut__lte=aujourd_hui, fin__gte=aujourd_hui).order_by("-debut").first())
    if astreinte is None:
        return None
    return {"personne": astreinte.personne, "jusqu_au": astreinte.fin.isoformat(),
            "telephone": astreinte.telephone if environment != Environment.DEMO else ""}


def manques(astreintes, transmise_le) -> list[str]:
    """Ce qui manque au plan côté astreinte, pour la liste « ce qui manque » du document PCS.
    `astreintes` : [{debut, fin}] (dates)."""
    aujourd_hui = timezone.localdate()
    if not astreintes:
        return ["Aucune astreinte n'est organisée : qui reçoit l'alerte la nuit, le week-end, en congés ?"]
    resultat = []
    if not any(a["debut"] <= aujourd_hui <= a["fin"] for a in astreintes):
        resultat.append("Aucune astreinte ne couvre aujourd'hui : le planning est périmé ou incomplet.")
    if not transmise_le:
        resultat.append("Le contact d'astreinte n'a pas été transmis à la préfecture : elle ne saura pas qui alerter.")
    return resultat
