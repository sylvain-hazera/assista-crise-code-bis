"""Les besoins relevés sur place, vus et servis par le PC (`/api/besoins-moyens/`, 01/01/2027).

La déclaration est un geste du dossier (`/api/dossiers/{id}/besoins/`) ; les règles sont dans
core/besoins_moyens.py. Chacun ne voit que les dossiers qu'il régule, et ne sert qu'avec son stock."""
from django.core.exceptions import ValidationError as IdentifiantInvalide
from django.db import transaction
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from . import besoins_moyens, role_crise, stocks
from .acces_limite import AccesParDomaineMixin, Domaine
from .audit import audit_log
from .models import ArticleStock, BesoinDossier, Crisis, DepotStock, Dossier, DossierHistorique, Mission, Team
from .permissions import IsInstitutionalActor, get_active_environment
from .serializers import DossierSerializer, validate_crisis_open
from .views_dossiers import DossierViewSet, _dossiers_consultables
from .views_equipes_outils import _definir_mission
from .views_socle import _peut_operer_equipe
from .views_stocks import _du_perimetre, institutions_visibles, objet_de_la_zone

S = BesoinDossier.Statut


class BesoinMoyensViewSet(AccesParDomaineMixin, viewsets.ViewSet):
    domaine_acces = Domaine.DOSSIERS
    permission_classes = [IsInstitutionalActor]

    def get_permissions(self):
        # « Plus nécessaire » et « toujours nécessaire » se disent aussi depuis le terrain.
        return [IsAuthenticated()] if self.action in ("annuler", "confirmer") else super().get_permissions()

    def _dossiers_regules(self, queryset):
        """Parmi les dossiers que l'appelant consulte, ceux qu'il régule."""
        pilotees, retenus = {}, []
        for d in queryset.filter(pk__in=_dossiers_consultables(self.request).values("pk")).select_related(
                "crise", "equipe", "demande", "information"):
            if d.crise_id not in pilotees:
                pilotees[d.crise_id] = bool(d.crise_id) and role_crise.est_gestionnaire(self.request, d.crise)
            if pilotees[d.crise_id] or role_crise.peut_reguler(self.request, d):
                retenus.append(d)
        return {d.pk: d for d in retenus}

    def _mes_institutions(self, crise):
        from .models import Institution
        visibles = institutions_visibles(self.request)
        institutions = Institution.objects.all()
        if visibles is None:   # administrateur : celles qui pilotent la crise
            return list(institutions.filter(implications__crise=crise, implications__actif=True).distinct())
        return list(institutions.filter(pk__in=visibles))

    def list(self, request):
        """`?crise=` : un groupe par besoin à trouver, avec ce que le stock permet de servir."""
        crise = objet_de_la_zone(request, Crisis, request.query_params.get("crise"))
        if crise is None:
            raise ValidationError({"error": "Crise introuvable."})
        besoins = list(BesoinDossier.objects.filter(
            dossier__crise=crise, statut__in=[S.DEMANDE, S.RESERVE], environment=get_active_environment(request)).exclude(
            dossier__statut__in=besoins_moyens.CLOS))
        dossiers = self._dossiers_regules(Dossier.objects.filter(pk__in={b.dossier_id for b in besoins})) if besoins else {}
        besoins = [b for b in besoins if b.dossier_id in dossiers]
        for b in besoins:
            b.dossier = dossiers[b.dossier_id]
        a_trouver = [b for b in besoins if b.statut == S.DEMANDE]
        lieux = besoins_moyens.lieux_du_stock(self._mes_institutions(crise), crise.environment) \
            if any(b.genre == BesoinDossier.Genre.MATERIEL for b in a_trouver) else []
        fiche = DossierSerializer(context={"request": request})
        return Response({
            "groupes": besoins_moyens.tableau(a_trouver, lieux, fiche.get_commune) if a_trouver else [],
            "a_mettre_en_place": len({b.dossier_id for b in besoins if b.statut == S.RESERVE}),
            "missions": [{"id": str(m.pk), "titre": m.titre} for m in Mission.objects.filter(crise=crise).exclude(
                statut=Mission.Statut.TERMINEE) if role_crise.peut_modifier_mission(request, m)] if a_trouver else [],
        })

    # ── Servir ──

    def _mission(self, request, crise, equipe):
        """La mission choisie, ou celle qui porte ce titre, ou une nouvelle : l'équipe y entre."""
        mission = objet_de_la_zone(request, Mission, request.data.get("mission"))
        titre = " ".join(str(request.data.get("mission_titre") or "").split())[:255]
        if request.data.get("mission") and (mission is None or mission.crise_id != crise.pk or mission.statut == Mission.Statut.TERMINEE
                                            or not role_crise.peut_modifier_mission(request, mission)):
            raise ValidationError({"error": "Cette mission n'est pas ouverte sur cette crise."})
        if mission is None and titre:
            # Les titres sont chiffrés : la comparaison se fait ici, pas en base.
            mission = next((m for m in Mission.objects.filter(crise=crise).exclude(statut=Mission.Statut.TERMINEE)
                            if m.titre.casefold() == titre.casefold() and role_crise.peut_modifier_mission(request, m)), None)
            if mission is None:
                mission = _definir_mission(request, equipe, titre, crise, remplacer=False)
                mission.statut = Mission.Statut.EN_COURS
                mission.save(update_fields=["statut"])
                return mission
        if mission is not None:
            mission.equipes.add(equipe)
            if equipe.mission_active_id is None:
                equipe.mission_active = mission
                equipe.save(update_fields=["mission_active"])
        return mission

    def _equipe(self, request, crise):
        from .mobilisations import regule_equipe
        equipe = objet_de_la_zone(request, Team, request.data.get("equipe"))
        if equipe is None or not equipe.actif:
            raise ValidationError({"error": "Choisissez l'équipe qui met en place."})
        if not equipe.assigned_crises.filter(pk=crise.pk).exists() and not equipe.missions.filter(crise=crise).exists() \
                and not _peut_operer_equipe(request, equipe) and not regule_equipe(request, equipe):
            raise PermissionDenied("Cette équipe n'est pas engagée sur la crise.")
        return equipe

    @action(detail=False, methods=["post"])
    def servir(self, request):
        """`{lignes: [{besoin, article, depot, quantite?}], equipe, mission | mission_titre}`. Tout ou
        rien : le stock est réservé, et chaque dossier confié à l'équipe, en un geste."""
        lignes = request.data.get("lignes")
        if not isinstance(lignes, list) or not lignes or len(lignes) > 200 or not all(isinstance(l, dict) for l in lignes):
            raise ValidationError({"error": "Choisissez au moins un dossier à servir."})
        demandees = {str(l.get("besoin")): l for l in lignes}
        environment = get_active_environment(request)
        with transaction.atomic():
            try:
                besoins = list(BesoinDossier.objects.select_for_update(of=("self",)).filter(
                    pk__in=list(demandees), environment=environment))
            except (ValueError, IdentifiantInvalide):
                raise ValidationError({"error": "Besoin illisible."})
            if len(besoins) != len(demandees) or any(b.statut != S.DEMANDE for b in besoins):
                raise ValidationError({"error": "Un de ces besoins a déjà été traité. Rechargez la liste."})
            dossiers = self._dossiers_regules(Dossier.objects.filter(pk__in={b.dossier_id for b in besoins}))
            if any(b.dossier_id not in dossiers for b in besoins):
                raise PermissionDenied("Un de ces dossiers est régulé par une autre collectivité.")
            if any(d.statut in besoins_moyens.CLOS for d in dossiers.values()):
                raise ValidationError({"error": "Un de ces dossiers est déjà clos. Rechargez la liste."})
            crises = {d.crise_id: d.crise for d in dossiers.values()}
            if len(crises) != 1:
                raise ValidationError({"error": "Servez une seule crise à la fois."})
            crise = next(iter(crises.values()))
            validate_crisis_open(crise)
            equipe = self._equipe(request, crise)
            for d in dossiers.values():
                if not role_crise.peut_reguler(request, d, equipe):
                    raise PermissionDenied("Dans le secteur qui vous est confié, vous affectez vos propres équipes.")
            for besoin in sorted(besoins, key=lambda b: b.date_creation):
                besoin.dossier = dossiers[besoin.dossier_id]
                if besoin.genre == BesoinDossier.Genre.MATERIEL:
                    self._mettre_de_cote(request, besoin, demandees[str(besoin.pk)], equipe)
                besoin.statut = S.RESERVE
                besoin.save(update_fields=["statut", "quantite", "reservation"])
            mission = self._mission(request, crise, equipe)
            vue = DossierViewSet(request=request, action="servir", kwargs={}, format_kwarg=None)
            for d in dossiers.values():
                siens = [b for b in besoins if b.dossier_id == d.pk]
                if mission is not None and d.mission_id != mission.pk:
                    d.mission = mission
                    d.save(update_fields=["mission"])
                DossierHistorique.objects.create(
                    dossier=d, auteur=request.user, environment=d.environment,
                    evenement=("Moyens trouvés : " + ", ".join(besoins_moyens._en_clair(b) for b in siens))[:255])
                vue._affecter_equipe_un_dossier(d, equipe, request, reprendre=True)
        return Response({"servis": len(besoins), "dossiers": len(dossiers), "equipe": equipe.name,
                         "mission": {"id": str(mission.pk), "titre": mission.titre} if mission is not None else None})

    def _mettre_de_cote(self, request, besoin, ligne, equipe):
        article = objet_de_la_zone(request, ArticleStock, ligne.get("article"))
        depot = objet_de_la_zone(request, DepotStock, ligne.get("depot"))
        if article is None or depot is None or article.institution_id != depot.institution_id \
                or not _du_perimetre(request, ArticleStock.objects.filter(pk=article.pk)).exists():
            raise ValidationError({"error": "Article ou dépôt introuvable dans votre stock."})
        try:
            quantite = int(ligne.get("quantite") or besoin.quantite)
        except (TypeError, ValueError):
            quantite = 0
        if quantite < 1:
            raise ValidationError({"error": "Quantité : nombre entier attendu."})
        try:
            besoins_moyens.mettre_de_cote(besoin, article=article, depot=depot, quantite=quantite, equipe=equipe, auteur=request.user)
        except stocks.ErreurStock as erreur:
            raise ValidationError({"error": str(erreur)})

    # ── Un besoin ──

    def _besoin(self, request, pk):
        """Le besoin d'un dossier que l'appelant mène (son équipe) ou régule."""
        besoin = objet_de_la_zone(request, BesoinDossier, pk)
        if besoin is None:
            raise NotFound("Besoin introuvable.")
        vue = DossierViewSet(request=request, action="besoin", kwargs={}, format_kwarg=None)
        if not vue._est_de_l_equipe(besoin.dossier) and not role_crise.peut_reguler(request, besoin.dossier):
            raise NotFound("Besoin introuvable.")
        return besoin

    def _geste(self, request, pk, geste, quoi):
        besoin = self._besoin(request, pk)
        try:
            geste(besoin)
        except ValueError as erreur:
            raise ValidationError({"error": str(erreur)})
        audit_log(request=request, action_code="MODIFICATION", objet_type="BesoinDossier", objet_id=besoin.pk, crise=besoin.dossier.crise,
                  commentaire=f"Dossier {besoin.dossier.numero} : {besoin.libelle}, {quoi}")
        besoin.refresh_from_db()
        besoin.dossier.refresh_from_db()
        return Response({**besoins_moyens.resume(besoin), "dossier_statut": besoin.dossier.statut})

    @action(detail=True, methods=["post"])
    def confirmer(self, request, pk=None):
        return self._geste(request, pk, lambda b: besoins_moyens.confirmer(b, request.user), "toujours nécessaire")

    @action(detail=True, methods=["post"])
    def annuler(self, request, pk=None):
        motif = str(request.data.get("motif") or "").strip()[:500]
        return self._geste(request, pk, lambda b: besoins_moyens.annuler(b, request.user, motif), "plus nécessaire")
