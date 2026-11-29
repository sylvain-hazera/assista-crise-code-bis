"""La page Cellule de crise en trois postes : ce qui revient à chacun, et ce qui attend
(29/11/2026, demande de Sylvain : « rendre fluide et efficace » la coordination).

**Quel poste pour quel dossier** (`poste_du_dossier`) -- même règle côté serveur et côté page,
pour que les compteurs égalent les listes :
- le poste où un autre poste l'a transmis (`Dossier.poste_cellule`), s'il y en a un ;
- sinon un **signalement** (fiche d'information du public) revient à la **Coordination**, qui
  l'évalue d'abord (fonction renseignement) ;
- une demande de **matériel** revient à la **Logistique** ;
- toute autre demande (compétence, geste mixte, non qualifiée) au **Soutien des populations**.

**Ce qui attend** (`compteurs`) : un seul appel pour toute la tête de page -- par poste, les
dossiers en attente, dont urgents (priorité urgente ou signalés importants), les affectations
à confirmer, les alertes du terrain non prises en compte, les messages urgents des dernières
24 heures, les actions décidées en retard, le point de situation dû, la relève non reprise.
"""
import datetime

from django.db.models import Q
from django.utils import timezone

EN_ATTENTE = ("EN_ATTENTE_AFFECTATION", "EN_ATTENTE_DISTRIBUTION")


def poste_du_dossier(poste_cellule, est_signalement, nature_besoin) -> str:
    if poste_cellule:
        return poste_cellule
    if est_signalement:
        return "COORDINATION"
    if nature_besoin == "MATERIEL":
        return "LOGISTIQUE"
    return "SOUTIEN"


def compteurs(crise, institution, environment) -> dict:
    from .models import ActionCellule, Dossier, MessageTerrain, PointSituation, ReleveCellule

    vides = {"en_attente": 0, "urgents": 0, "a_confirmer": 0, "actions_en_retard": 0}
    postes = {p: dict(vides) for p in ("SOUTIEN", "LOGISTIQUE", "COORDINATION")}
    lignes = (Dossier.objects.filter(crise=crise, statut__in=EN_ATTENTE)
              .values_list("poste_cellule", "information_id", "besoin__nature", "priorite", "important", "equipe_id"))
    for poste_cellule, information, nature, priorite, important, equipe in lignes:
        p = postes[poste_du_dossier(poste_cellule, bool(information), nature)]
        p["en_attente"] += 1
        if priorite == "URGENTE" or important:
            p["urgents"] += 1
        if equipe:
            p["a_confirmer"] += 1
    maintenant = timezone.now()
    for poste in ActionCellule.objects.filter(crise=crise, institution=institution, environment=environment,
                                              statut__in=["A_FAIRE", "EN_COURS"], echeance__lt=maintenant
                                              ).values_list("poste", flat=True):
        postes[poste or "COORDINATION"]["actions_en_retard"] += 1
    alertes = MessageTerrain.objects.filter(crise=crise, environment=environment, type__in=["DANGER", "PREMIERS_SECOURS"],
                                            pris_en_compte_le__isnull=True).count()
    postes["COORDINATION"]["alertes_terrain"] = alertes
    postes["COORDINATION"]["urgences"] = messages_urgents(crise, environment, compter=True)

    dernier = PointSituation.objects.filter(crise=crise, institution=institution, environment=environment).first()
    depuis = dernier.diffuse_le if dernier else crise.start_date
    point_du = bool(crise.cadence_points_h and depuis
                    and depuis + datetime.timedelta(hours=crise.cadence_points_h) <= maintenant)
    releves = ReleveCellule.objects.filter(crise=crise, institution=institution, environment=environment,
                                           reprise_le__isnull=True).count()
    return {"postes": postes, "point_du": point_du, "releves_en_attente": releves}


def messages_urgents(crise, environment, compter=False, limite=50):
    """Les messages marqués urgents des dernières 24 heures, dans la conversation de la crise et
    dans celles des équipes engagées sur la crise -- en une requête, au lieu d'une par équipe."""
    from .models import MessageConversation
    depuis = timezone.now() - datetime.timedelta(hours=24)
    qs = MessageConversation.objects.filter(
        Q(conversation__crise=crise) | Q(conversation__equipe__assigned_crises=crise, conversation__crise__isnull=True),
        urgent=True, emis_le__gte=depuis, environment=environment).distinct()
    if compter:
        return qs.count()
    return list(qs.select_related("auteur", "conversation__equipe").order_by("-emis_le")[:limite])
