"""Ce qu'une collectivité voit des communes voisines sur une crise commune (décision du
12/12/2026).

Jusque-là, une mairie qui se déclarait acteur d'une crise à plusieurs communes était acceptée
d'office pour TOUTE la crise : elle voyait les demandes, signalements et dossiers de ses
voisines, nominatifs compris, sans l'accord de leurs maires. Désormais :

- **chez soi, tout le détail** : la zone propre de la collectivité, comme avant ;
- **chez les voisines, une synthèse** : des chiffres par commune (demandes, signalements,
  dossiers en cours, personnes accueillies) et les moyens disponibles (lieux d'accueil et
  places libres, nombre d'équipes), jamais une fiche ni un nom ;
- **le maire peut ouvrir** le détail de sa commune aux autres collectivités de la crise
  (`Crisis.communes_detail_ouvert`) : c'est son accord, tracé en main courante ;
- **la vue de toute la crise** reste aux services de l'État (préfecture, sous-préfecture, SDIS)
  et à qui l'a reçue par un accord (association acceptée en bloc par le département).

Les associations et les réserves venues en renfort ne changent pas : elles voient ce que
chaque maire leur a accordé (core/accords_communes.py).
"""
from django.db.models import Q, Sum

from .models import TYPES_COLLECTIVITE_TERRITORIALE


def est_collectivite(institution) -> bool:
    return (getattr(getattr(institution, "type", None), "code", "") or "").upper() in TYPES_COLLECTIVITE_TERRITORIALE


def _crises_de(institution, zone_propre, environment):
    """Crises en cours auxquelles la collectivité prend part : acteur validé, ou crise qui
    touche sa commune. Dans la zone demandée seulement : une crise d'exercice n'ouvre rien en
    production (22/12/2026)."""
    from .models import Crisis, ImplicationInstitution, StatutImplication, TypeImplication

    filtre = Q(pk__in=ImplicationInstitution.objects.filter(
        institution=institution, type_implication=TypeImplication.ACTEUR,
        statut=StatutImplication.VALIDEE, actif=True,
    ).values("crise_id"))
    if zone_propre and zone_propre[0] == "commune" and zone_propre[1]:
        filtre |= Q(zone_communes__contains=[zone_propre[1]])
    return Crisis.objects.filter(filtre, end_date__isnull=True, environment=environment)


def communes_ouvertes_a(institution, zone_propre, environment) -> set:
    """Communes dont le détail a été ouvert, sur les crises en cours de cette collectivité."""
    ouvertes = set()
    for zone, ouvert in _crises_de(institution, zone_propre, environment).values_list("zone_communes", "communes_detail_ouvert"):
        ouvertes.update(c for c in (ouvert or []) if c and c in set(zone or []))
    return ouvertes


def ouvrir(crise, codes, ouvrir_=True) -> list:
    """Ouvre (ou referme) le détail de ces communes. Rend la liste à jour. Le droit de le faire
    est vérifié par l'appelant (communes_delegables : on n'ouvre que chez soi)."""
    actuelles = set(crise.communes_detail_ouvert or [])
    actuelles = (actuelles | set(codes)) if ouvrir_ else (actuelles - set(codes))
    crise.communes_detail_ouvert = sorted(c for c in actuelles if c in set(crise.zone_communes or []))
    crise.save(update_fields=["communes_detail_ouvert"])
    return crise.communes_detail_ouvert


def synthese(crise, environment, visibles=()) -> list:
    """Chiffres par commune de la crise, sans aucune fiche ni aucun nom. `visibles` : communes
    dont l'appelant voit déjà le détail (signalées comme telles à l'écran)."""
    from .models import (
        Commune, Dossier, Information, PointOperationnel, RegistrePresence, Request, Team,
        TypePersonneAccueillie,
    )

    codes = [c for c in (crise.zone_communes or []) if c]
    noms = dict(Commune.objects.filter(code__in=codes).values_list("code", "nom"))
    ouvertes = set(crise.communes_detail_ouvert or [])
    fermes = [getattr(Dossier.Statut, s) for s in ("RESOLU", "CLOTURE", "CLOS") if hasattr(Dossier.Statut, s)]
    resultat = []
    for code in codes:
        dossiers = Dossier.objects.filter(
            Q(demande__commune_code=code) | Q(information__commune_code=code),
            crise=crise, environment=environment).distinct()
        points = PointOperationnel.objects.filter(
            Q(equipe__institution__commune_code=code) | Q(zone__institution__commune_code=code),
            crise=crise, environment=environment, actif=True).distinct()
        lieux = []
        for point in points.only("id", "nom", "capacite_accueil"):
            presents = RegistrePresence.objects.filter(
                point=point, date_depart__isnull=True,
                type_personne=TypePersonneAccueillie.EVACUE).aggregate(n=Sum("nombre"))["n"] or 0
            lieux.append({
                "nom": point.nom, "capacite": point.capacite_accueil, "accueillis": presents,
                "places_libres": max(point.capacite_accueil - presents, 0) if point.capacite_accueil else None,
            })
        resultat.append({
            "code": code,
            "nom": noms.get(code) or code,
            "detail_visible": code in set(visibles),
            "detail_ouvert": code in ouvertes,
            "demandes": Request.objects.filter(crisis=crise, environment=environment, commune_code=code).count(),
            "signalements": Information.objects.filter(crisis=crise, environment=environment, commune_code=code).count(),
            "dossiers_en_cours": dossiers.exclude(statut__in=fermes).count() if fermes else dossiers.count(),
            "personnes_accueillies": sum(l["accueillis"] for l in lieux),
            "lieux_accueil": lieux,
            # Moyens en disponibilité : combien d'équipes, jamais qui (décision du 12/12/2026).
            "equipes": Team.objects.filter(institution__commune_code=code, environment=environment, actif=True).count(),
        })
    resultat.sort(key=lambda c: c["nom"])
    return resultat


# ── API ─────────────────────────────────────────────────────────────────────────────────────
from rest_framework.exceptions import PermissionDenied, ValidationError  # noqa: E402
from rest_framework.response import Response  # noqa: E402
from rest_framework.views import APIView  # noqa: E402

from .permissions import IsInstitutionalActor, get_active_environment  # noqa: E402


def _crise(request, ident):
    from .models import Crisis
    crise = Crisis.objects.filter(id=ident, environment=get_active_environment(request)).first() if ident else None
    if crise is None:
        raise ValidationError({"crise": "Indiquez la crise."})
    return crise


class SyntheseCommunesView(APIView):
    """GET  /api/synthese-communes/?crise=<id> — chiffres par commune de la crise, et ce que
    l'appelant peut ouvrir chez lui.
    POST /api/synthese-communes/ {crise, ouvrir: bool} — le maire ouvre (ou referme) le détail
    de ses communes aux autres collectivités de la crise."""
    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        from types import SimpleNamespace

        from .zone_scoping import communes_delegables, object_in_viewer_zone_via_commune
        crise = _crise(request, request.query_params.get("crise"))
        visibles = [c for c in (crise.zone_communes or []) if c and object_in_viewer_zone_via_commune(
            request, SimpleNamespace(commune_code=c))]
        siennes = [c["code"] for c in communes_delegables(request, crise)]
        return Response({
            "communes": synthese(crise, get_active_environment(request), visibles),
            "mes_communes": siennes,
            "mes_communes_ouvertes": [c for c in siennes if c in set(crise.communes_detail_ouvert or [])],
        })

    def post(self, request):
        from .audit import audit_log
        from .zone_scoping import communes_delegables
        crise = _crise(request, request.data.get("crise"))
        siennes = [c["code"] for c in communes_delegables(request, crise)]
        if not siennes:
            raise PermissionDenied("Vous n'avez autorité sur aucune commune de cette crise.")
        ouvrir_ = bool(request.data.get("ouvrir"))
        ouvrir(crise, siennes, ouvrir_)
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Crisis", objet_id=crise.id, crise=crise,
            commentaire=("Détail ouvert aux autres collectivités de la crise : " if ouvrir_
                         else "Détail refermé aux autres collectivités de la crise : ") + ", ".join(siennes),
        )
        return Response({"mes_communes_ouvertes": siennes if ouvrir_ else []})
