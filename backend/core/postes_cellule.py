"""Les trois postes de la page Cellule de crise et qui les tient (29/11/2026).

Postes nommés comme les cellules des organigrammes types du guide PCS/PICS 2024 (annexe 7) :
Soutien des populations, Logistique et moyens, Coordination (le responsable des actions
communales, fiche 10). Décision de Sylvain : une personne peut tenir les trois postes (petite
commune) et plusieurs personnes peuvent tenir le même (grande commune). Rien n'empêche donc de
prendre un poste déjà tenu, ni d'en tenir plusieurs.

Prendre et quitter un poste sont tracés au journal d'audit (PRISE_PERMANENCE, FIN_PERMANENCE,
codes existants) et à la main courante de la cellule.
"""
from django.utils import timezone

from .audit import audit_log
from .main_courante_cellule import ecrire as ecrire_main_courante
from .permissions import get_active_environment

#: Poste de la cellule -> fonction de l'organigramme du PCS dont le titulaire est proposé.
FONCTION_DU_POSTE = {"SOUTIEN": "SOUTIEN", "LOGISTIQUE": "LOGISTIQUE", "COORDINATION": "COORDINATION"}


def _nom(u):
    return (f"{u.first_name} {u.last_name}".strip() or u.username) if u else ""


def tenues_ouvertes(crise, institution, environment):
    from .models import TenuePoste
    return (TenuePoste.objects.filter(crise=crise, institution=institution, environment=environment, fin__isnull=True)
            .select_related("utilisateur"))


def etat(crise, institution, environment, utilisateur) -> dict:
    """{postes: [{code, libelle, titulaires: [{id, nom}], propose, je_tiens}], mes_postes: [...]}"""
    from . import document_pcs
    from .models import FonctionPCS, PosteCellule

    tenues = list(tenues_ouvertes(crise, institution, environment))
    dossier = document_pcs.dossier_de(institution, environment)
    proposes = {}
    for f in FonctionPCS.objects.filter(dossier=dossier).select_related("equipe__leader"):
        personnes = document_pcs.personnes_de_la_fonction(f, _nom, zone_reelle=True)
        if personnes.get("titulaire"):
            proposes.setdefault(f.fonction, personnes["titulaire"])
    postes = []
    for code, libelle in PosteCellule.choices:
        titulaires = [{"id": str(t.utilisateur_id), "nom": _nom(t.utilisateur), "depuis": t.debut.isoformat()}
                      for t in tenues if t.poste == code]
        postes.append({"code": code, "libelle": libelle, "titulaires": titulaires,
                       "propose": proposes.get(FONCTION_DU_POSTE[code], ""),
                       "je_tiens": any(t["id"] == str(utilisateur.id) for t in titulaires)})
    return {"postes": postes, "mes_postes": [p["code"] for p in postes if p["je_tiens"]],
            "personne": not tenues}


def prendre(request, institution, crise, poste, utilisateur, ecrire=True):
    from .models import PosteCellule, TenuePoste
    env = get_active_environment(request)
    if tenues_ouvertes(crise, institution, env).filter(poste=poste, utilisateur=utilisateur).exists():
        return None
    tenue = TenuePoste.objects.create(crise=crise, institution=institution, poste=poste, utilisateur=utilisateur,
                                      environment=env)
    libelle = PosteCellule(poste).label
    audit_log(request=request, action_code="PRISE_PERMANENCE", objet_type="TenuePoste", objet_id=tenue.id, crise=crise,
              commentaire=f"Prise du poste {libelle} de la cellule ({institution.nom})")
    if ecrire:
        ecrire_main_courante(institution, crise, request.user, f"{_nom(utilisateur)} prend le poste {libelle}.",
                             origine=_nom(request.user), lien=tenue, environment=env)
    return tenue


def quitter(request, institution, crise, poste, utilisateur, ecrire=True) -> int:
    from .models import PosteCellule
    env = get_active_environment(request)
    tenues = list(tenues_ouvertes(crise, institution, env).filter(poste=poste, utilisateur=utilisateur))
    maintenant = timezone.now()
    libelle = PosteCellule(poste).label
    for tenue in tenues:
        tenue.fin = maintenant
        tenue.save(update_fields=["fin"])
        audit_log(request=request, action_code="FIN_PERMANENCE", objet_type="TenuePoste", objet_id=tenue.id, crise=crise,
                  commentaire=f"Fin du poste {libelle} de la cellule ({institution.nom})")
    if tenues and ecrire:
        ecrire_main_courante(institution, crise, request.user, f"{_nom(utilisateur)} quitte le poste {libelle}.",
                             origine=_nom(request.user), lien=tenues[0], environment=env)
    return len(tenues)
