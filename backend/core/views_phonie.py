"""Plan de canaux phonie d'une institution (13/12/2026, core/phonie.py).

- GET    /api/phonie/plan/?institution=<id> : cellule + équipes, réglages, conflits, tables ;
- POST   /api/phonie/plan/proposer/  {institution} : donne un canal à qui n'en a pas ;
- PATCH  /api/phonie/plan/cellule/   {institution, phonie_…} : le canal de la cellule.

Le réglage d'une équipe se modifie par le PATCH ordinaire de l'équipe (TeamSerializer).
"""
from django.db import transaction
from django.db.models import Q
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import phonie
from .audit import audit_log
from .gestion_equipes import _contexte, peut_gerer_equipe
from .institution_courante import institutions_de
from .permissions import IsInstitutionalActor, get_active_environment


def _tables():
    return {
        "pmr446": [{"canal": c, "frequence_mhz": phonie.frequence_pmr446(c)} for c in phonie.PMR446_CANAUX_MANUEL],
        "ctcss": [{"code": i + 1, "hz": hz} for i, hz in enumerate(phonie.CTCSS_HZ)],
        "cb": [{"canal": c, "frequence_mhz": phonie.frequence_cb(c), "reserve": phonie.CB_RESERVES.get(c)}
               for c in phonie.CB_CANAUX],
        "modulations": [{"code": m, "libelle": phonie.LIBELLES_MODULATION[m]} for m in phonie.CB_MODULATIONS],
    }


class _Base(APIView):
    permission_classes = [IsInstitutionalActor]

    def _institution(self, request, ident):
        from .models import Institution

        env = get_active_environment(request)
        admin = _contexte(request)["admin"]
        miennes = institutions_de(request.user)
        if not ident:
            courante = getattr(request.user, "institution_id", None)
            ident = courante if any(i.id == courante for i in miennes) else (miennes[0].id if miennes else None)
        if not ident:
            raise NotFound("Aucune institution.")
        inst = Institution.objects.filter(pk=ident, environment=env).first()
        if inst is None or not (admin or any(i.id == inst.id for i in miennes)):
            raise NotFound("Institution introuvable.")
        return inst, miennes

    def _peut_ecrire(self, request, inst):
        ctx = _contexte(request)
        if ctx["admin"]:
            return True
        return inst.id in ctx["membre_de"] and (inst.id not in ctx["avec_bureau"] or inst.id in ctx["bureau_de"])

    def _equipes(self, request, inst):
        from .models import Team

        return list(Team.objects.filter(environment=get_active_environment(request), actif=True)
                    .filter(Q(institution=inst) | Q(institution_delegataire=inst)).order_by("name"))

    def _plan(self, request, inst, miennes):
        equipes = self._equipes(request, inst)
        unites = [("Cellule de crise", inst)] + [(t.name, t) for t in equipes]
        return {
            "institutions": [{"id": str(i.id), "nom": i.nom} for i in miennes],
            "institution": {"id": str(inst.id), "nom": inst.nom, "commune_code": inst.commune_code or ""},
            "peut_modifier": self._peut_ecrire(request, inst),
            "cellule": {**phonie.reglage(inst), "detaille": phonie.libelle_detaille(inst),
                        "avertissements": phonie.avertissements_reglage(inst)},
            "equipes": [{
                "id": str(t.id), "nom": t.name, "indicatif": t.indicatif or "", "couleur": t.color,
                "peut_modifier": peut_gerer_equipe(request, t),
                **phonie.reglage(t), "detaille": phonie.libelle_detaille(t),
                "avertissements": phonie.avertissements_reglage(t),
            } for t in equipes],
            "conflits": phonie.conflits(unites),
            "tables": _tables(),
        }


class PlanPhonieView(_Base):
    def get(self, request):
        inst, miennes = self._institution(request, request.query_params.get("institution"))
        return Response(self._plan(request, inst, miennes))


class ProposerPhonieView(_Base):
    def post(self, request):
        inst, miennes = self._institution(request, request.data.get("institution"))
        if not self._peut_ecrire(request, inst):
            raise PermissionDenied("Seul le bureau de l'institution peut établir son plan de canaux.")
        equipes = [t for t in self._equipes(request, inst) if peut_gerer_equipe(request, t)]
        with transaction.atomic():
            modifies = phonie.proposer([inst] + equipes, inst.commune_code or "")
            for o in modifies:
                # update() et non save() : pas de signal d'équipe ni de recalcul d'institution.
                type(o).objects.filter(pk=o.pk).update(**{c: getattr(o, c) for c in phonie.CHAMPS})
        if modifies:
            audit_log(request, "MODIFICATION", "Institution", objet_id=inst.id,
                      commentaire=f"Plan de canaux phonie : {len(modifies)} canal(aux) attribué(s) automatiquement")
        return Response(self._plan(request, inst, miennes))


class CellulePhonieView(_Base):
    def patch(self, request):
        inst, miennes = self._institution(request, request.data.get("institution"))
        if not self._peut_ecrire(request, inst):
            raise PermissionDenied("Seul le bureau de l'institution peut établir son plan de canaux.")
        try:
            propre = phonie.valider({c: request.data[c] for c in phonie.CHAMPS if c in request.data})
        except ValueError as e:
            raise ValidationError({"phonie": [str(e.args[0])]})
        for champ, valeur in propre.items():
            setattr(inst, champ, valeur)
        if propre:
            type(inst).objects.filter(pk=inst.pk).update(**propre)
            audit_log(request, "MODIFICATION", "Institution", objet_id=inst.id,
                      commentaire=f"Canal phonie de la cellule : {phonie.libelle(inst) or 'aucun'}")
        return Response(self._plan(request, inst, miennes))
