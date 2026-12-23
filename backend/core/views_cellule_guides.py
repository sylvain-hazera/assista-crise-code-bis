"""La cellule de crise conforme aux guides (29/11/2026).

Ce que ce module ajoute à la cellule (views_cellule.py), chaque élément d'après un texte publié :
- **posture et direction des opérations** (`EtatCellule`) : vigilance, PCS activé, post-urgence
  (guide PCS/PICS 2024 ; postures non numérotées d'ORSEC, G1 § 2.2.2) ; le préfet qui prend la
  direction des opérations de secours, le maire restant chargé de la sauvegarde (ORSEC G1 § 2.5,
  guide PCS fiche 10) ; l'information de la préfecture à l'activation (CGCT L2212-4) ;
- **postes de la cellule** (core/postes_cellule.py) ;
- **recueil des faits** à l'alerte (instruction de gestion de crise du ministère de la Justice,
  annexe 1) ;
- **anticipation** : situations envisageables, idées de manœuvre, moyens nécessaires face aux
  moyens disponibles (guide des sapeurs-pompiers « Exercice du commandement », § 5.7.4.5) ;
- **RETEX à froid** : plan d'action, qui et quel délai, report au plan (guide PCS fiche 30) ;
- **fiche d'animation d'exercice** (guide PCS fiche 29), sur une crise d'essai seulement ;
- **demande de déclenchement de FR-Alert** (guide PCS annexe 10) ;
- **compte rendu d'actions communales** en PDF, message de compte rendu et envoi aux partenaires
  (guide PCS annexe 8 ; guide des pompiers § 5.8).

Mêmes règles que le reste de la cellule : chaque institution tient SA cellule ; tout ce qui est
saisi est chiffré ; chaque geste écrit une ligne d'audit (sans le texte saisi) et une entrée de
main courante numérotée.
"""
import datetime

from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from . import documents_cellule, postes_cellule
from .audit import audit_log
from .models import (
    ActionCellule, DecisionCellule, EtatCellule, InjectExercice, MesureRetex, PointSituation, PosteCellule,
    RecueilFaits, SituationEnvisageable,
)
from .diffusion_pcs import annoncer
from .heure_locale import heure_pour
from .models import EvenementPCS
from .permissions import get_active_environment
from .views_cellule import _crise, _mc, _nom, institution_de_la_cellule


def _cellule(request, ident):
    crise = _crise(request, ident)
    return crise, institution_de_la_cellule(request, crise), get_active_environment(request)


def _texte(request, cle, longueur=4000):
    return (request.data.get(cle) or "").strip()[:longueur]


# ── Posture, direction des opérations, information de la préfecture ──────────────────────────

def etat_de(crise, institution, environment) -> EtatCellule:
    """L'état de la cellule, créé à la première lecture : PCS activé, depuis l'ouverture de la
    crise -- déclarer une crise vaut activation du plan dans cet outil (views.py, CrisisViewSet)."""
    etat, cree = EtatCellule.objects.get_or_create(
        crise=crise, institution=institution, environment=environment,
        defaults={"posture": EtatCellule.Posture.ACTIVE, "posture_depuis": crise.start_date or timezone.now(),
                  "active_le": crise.start_date or timezone.now()})
    return etat


def etat_en_dict(etat, institution, environment) -> dict:
    from .astreintes import astreinte_du_moment
    return {
        "posture": etat.posture, "posture_libelle": etat.get_posture_display(),
        "posture_depuis": etat.posture_depuis.isoformat() if etat.posture_depuis else None,
        "active_le": etat.active_le.isoformat() if etat.active_le else None,
        "dos": etat.dos, "dos_libelle": etat.get_dos_display(),
        "dos_depuis": etat.dos_depuis.isoformat() if etat.dos_depuis else None,
        "prefecture_informee_le": etat.prefecture_informee_le.isoformat() if etat.prefecture_informee_le else None,
        # Rappel tant que la préfecture n'est pas informée d'un plan activé (CGCT L2212-4).
        "rappel_prefecture": etat.posture == EtatCellule.Posture.ACTIVE and not etat.prefecture_informee_le,
        "astreinte": astreinte_du_moment(institution, environment),
    }


class EtatCelluleViewSet(viewsets.GenericViewSet):
    """GET ?crise= : posture, direction des opérations, rappel préfecture, astreinte du moment.
    POST {crise, posture? | dos? | prefecture_informee?} : changer l'un d'eux."""
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        crise, institution, env = _cellule(request, request.query_params.get("crise"))
        return Response(etat_en_dict(etat_de(crise, institution, env), institution, env))

    def create(self, request):
        crise, institution, env = _cellule(request, request.data.get("crise"))
        etat = etat_de(crise, institution, env)
        maintenant = timezone.now()
        posture, dos = request.data.get("posture"), request.data.get("dos")
        if posture:
            if posture not in EtatCellule.Posture.values:
                raise ValidationError({"error": "Posture inconnue."})
            if posture != etat.posture:
                ancienne = etat.get_posture_display()
                etat.posture, etat.posture_depuis = posture, maintenant
                premiere_activation = posture == EtatCellule.Posture.ACTIVE and not etat.active_le
                if premiere_activation:
                    etat.active_le = maintenant
                etat.save()
                audit_log(request=request, action_code="ACTIVATION" if posture == EtatCellule.Posture.ACTIVE else "MODIFICATION",
                          objet_type="EtatCellule", objet_id=etat.id, crise=crise,
                          commentaire=f"Posture de la cellule ({institution.nom}) : {etat.get_posture_display()}")
                texte = f"Posture : {etat.get_posture_display()} (était : {ancienne})."
                if posture == EtatCellule.Posture.ACTIVE:
                    texte += " La préfecture doit être informée de l'activation du plan (CGCT, art. L2212-4)."
                    _preparer_liste_a_prevenir(crise, institution)
                _mc(request, institution, crise, texte, importance="IMPORTANTE", lien=etat)
                # Partenaires abonnés prévenus (05/12/2026, core/diffusion_pcs.py).
                evenement, detail = {
                    EtatCellule.Posture.VIGILANCE: (EvenementPCS.PRE_ALERTE, "Pré-alerte"),
                    EtatCellule.Posture.ACTIVE: (EvenementPCS.ACTIVATION, "Activation du plan"),
                    EtatCellule.Posture.POST_URGENCE: (EvenementPCS.SUIVI, "Post-urgence"),
                }[posture]
                annoncer(crise, institution, evenement, detail, f"{evenement}:{maintenant.isoformat()}",
                         auteur=request.user)
        if dos:
            if dos not in EtatCellule.Dos.values:
                raise ValidationError({"error": "Direction des opérations : MAIRE ou PREFET."})
            if dos != etat.dos:
                etat.dos, etat.dos_depuis = dos, maintenant
                etat.save()
                audit_log(request=request, action_code="MODIFICATION", objet_type="EtatCellule", objet_id=etat.id, crise=crise,
                          commentaire=f"Direction des opérations de secours ({institution.nom}) : {etat.get_dos_display()}")
                texte = ("Le préfet prend la direction des opérations de secours ; le maire reste chargé des actions de "
                         "sauvegarde sur la commune." if dos == EtatCellule.Dos.PREFET
                         else "Le maire reprend la direction des opérations de secours.")
                _mc(request, institution, crise, texte, importance="CRITIQUE", lien=etat)
                annoncer(crise, institution, EvenementPCS.SUIVI,
                         "Le préfet prend la direction des opérations" if dos == EtatCellule.Dos.PREFET
                         else "Le maire reprend la direction des opérations",
                         f"SUIVI:dos:{maintenant.isoformat()}", auteur=request.user)
        if request.data.get("prefecture_informee") and not etat.prefecture_informee_le:
            etat.prefecture_informee_le = parse_datetime(request.data.get("prefecture_informee_le") or "") or maintenant
            etat.save()
            audit_log(request=request, action_code="MODIFICATION", objet_type="EtatCellule", objet_id=etat.id, crise=crise,
                      commentaire=f"Préfecture informée de l'activation du plan ({institution.nom})")
            _mc(request, institution, crise, "Préfecture informée de l'activation du plan communal de sauvegarde.",
                categorie="ACTION", importance="IMPORTANTE", lien=etat)
        return Response(etat_en_dict(etat, institution, env))


def _preparer_liste_a_prevenir(crise, institution):
    """La liste des interlocuteurs à prévenir (alertes_pcs), si elle n'existe pas déjà."""
    from .alertes_pcs import preparer_checklist_pcs
    from .models import NotificationAlertePCS
    if not NotificationAlertePCS.objects.filter(crise=crise, interlocuteur__institutions=institution).exists():
        try:
            preparer_checklist_pcs(crise, institution)
        except Exception:  # la liste ne doit jamais empêcher le changement de posture
            pass


# ── Postes ───────────────────────────────────────────────────────────────────────────────────

class PostesCelluleViewSet(viewsets.GenericViewSet):
    """GET ?crise= : les trois postes, leurs titulaires, le titulaire proposé par l'organigramme.
    POST prendre/ et quitter/ {crise, poste}."""
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        crise, institution, env = _cellule(request, request.query_params.get("crise"))
        return Response(postes_cellule.etat(crise, institution, env, request.user))

    def _poste(self, request):
        poste = request.data.get("poste")
        if poste not in PosteCellule.values:
            raise ValidationError({"error": "Poste inconnu."})
        return poste

    @action(detail=False, methods=["post"])
    def prendre(self, request):
        crise, institution, env = _cellule(request, request.data.get("crise"))
        postes_cellule.prendre(request, institution, crise, self._poste(request), request.user)
        return Response(postes_cellule.etat(crise, institution, env, request.user))

    @action(detail=False, methods=["post"])
    def quitter(self, request):
        crise, institution, env = _cellule(request, request.data.get("crise"))
        postes_cellule.quitter(request, institution, crise, self._poste(request), request.user)
        return Response(postes_cellule.etat(crise, institution, env, request.user))


# ── Recueil des faits ────────────────────────────────────────────────────────────────────────

CHAMPS_RECUEIL = ("appelant", "fonction_appelant", "quoi", "qui", "quand", "ou", "comment", "mesures_prises",
                  "impact_humain", "impact_activites", "impact_image", "presents_internes", "presents_externes",
                  "sources_incertitudes")


def recueil_en_dict(r) -> dict:
    return {"id": str(r.id), "cree_le": r.cree_le.isoformat(), "auteur": _nom(r.auteur),
            "appel_le": r.appel_le.isoformat() if r.appel_le else None, **{c: getattr(r, c) or "" for c in CHAMPS_RECUEIL}}


class RecueilFaitsViewSet(viewsets.GenericViewSet):
    """GET ?crise= : les fiches de recueil des faits. POST : une fiche."""
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        crise, institution, env = _cellule(request, request.query_params.get("crise"))
        qs = RecueilFaits.objects.filter(crise=crise, institution=institution, environment=env).select_related("auteur")
        return Response([recueil_en_dict(r) for r in qs])

    def create(self, request):
        crise, institution, env = _cellule(request, request.data.get("crise"))
        champs = {c: _texte(request, c) for c in CHAMPS_RECUEIL}
        if not champs["quoi"]:
            raise ValidationError({"error": "Quoi ? La nature de l'évènement est le minimum d'une fiche."})
        recueil = RecueilFaits.objects.create(crise=crise, institution=institution, auteur=request.user, environment=env,
                                              appel_le=parse_datetime(request.data.get("appel_le") or "") or timezone.now(),
                                              **champs)
        audit_log(request=request, action_code="CREATION", objet_type="RecueilFaits", objet_id=recueil.id, crise=crise,
                  commentaire=f"Recueil des faits ({institution.nom})")
        resume = f"Recueil des faits : {recueil.quoi}" + (f" — {recueil.ou}" if recueil.ou else "")
        if recueil.sources_incertitudes:
            resume += f" (sources et incertitudes : {recueil.sources_incertitudes})"
        _mc(request, institution, crise, resume, importance="IMPORTANTE",
            origine=" — ".join(v for v in (recueil.appelant, recueil.fonction_appelant) if v) or _nom(request.user),
            lien=recueil)
        return Response(recueil_en_dict(recueil), status=status.HTTP_201_CREATED)


# ── Anticipation ─────────────────────────────────────────────────────────────────────────────

CHAMPS_SITUATION = ("situation", "consequences", "idee_manoeuvre", "avantages", "inconvenients", "moyens_necessaires")


def situation_en_dict(s) -> dict:
    return {"id": str(s.id), "cree_le": s.cree_le.isoformat(), "auteur": _nom(s.auteur),
            "retenue_le": s.retenue_le.isoformat() if s.retenue_le else None,
            "decision": str(s.decision_id) if s.decision_id else None, **{c: getattr(s, c) or "" for c in CHAMPS_SITUATION}}


def moyens_disponibles(crise, institution, environment) -> dict:
    """Les moyens disponibles que l'application connaît déjà, en face des moyens nécessaires
    (balance « moyens nécessaires / moyens disponibles » du guide des pompiers, § 5.7.4.5)."""
    from . import pilotage_situation
    from .models import Offer, Team
    accueil = {}
    try:
        tableaux = pilotage_situation.situation(crise, environment)
        accueil = tableaux.get("accueil") or {}
    except Exception:
        accueil = {}
    places, presents = accueil.get("places"), accueil.get("presents")
    equipes = Team.objects.filter(assigned_crises=crise, actif=True)
    return {
        "places_accueil_libres": (places - presents) if isinstance(places, int) and isinstance(presents, int) else None,
        "equipes_engagees": equipes.exclude(engagement_debut__isnull=True).count(),
        "equipes_au_repos": equipes.filter(engagement_debut__isnull=True).count(),
        "offres_disponibles": Offer.objects.filter(crisis=crise, status="DISPONIBLE", environment=environment).count(),
    }


class SituationEnvisageableViewSet(viewsets.GenericViewSet):
    """GET ?crise= : les situations envisageables et les moyens disponibles. POST : une
    situation. PATCH <id>. POST <id>/retenir/ {actions?} : en faire une décision de la cellule."""
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        crise, institution, env = _cellule(request, request.query_params.get("crise"))
        qs = SituationEnvisageable.objects.filter(crise=crise, institution=institution, environment=env).select_related("auteur")
        return Response({"situations": [situation_en_dict(s) for s in qs],
                         "moyens_disponibles": moyens_disponibles(crise, institution, env)})

    def create(self, request):
        crise, institution, env = _cellule(request, request.data.get("crise"))
        champs = {c: _texte(request, c) for c in CHAMPS_SITUATION}
        if not champs["situation"]:
            raise ValidationError({"error": "Quelle situation envisagez-vous ?"})
        s = SituationEnvisageable.objects.create(crise=crise, institution=institution, auteur=request.user,
                                                 environment=env, **champs)
        audit_log(request=request, action_code="CREATION", objet_type="SituationEnvisageable", objet_id=s.id, crise=crise,
                  commentaire=f"Situation envisageable (anticipation, {institution.nom})")
        _mc(request, institution, crise, f"Anticipation — situation envisageable : {s.situation}", lien=s)
        return Response(situation_en_dict(s), status=status.HTTP_201_CREATED)

    def _objet(self, request, pk):
        s = SituationEnvisageable.objects.select_related("crise").filter(pk=pk).first()
        if s is None:
            raise ValidationError({"error": "Situation introuvable."})
        institution = institution_de_la_cellule(request, s.crise)
        if s.institution_id != institution.id:
            raise ValidationError({"error": "Cette situation n'est pas de votre cellule."})
        return s, institution

    def partial_update(self, request, pk=None):
        s, institution = self._objet(request, pk)
        for c in CHAMPS_SITUATION:
            if c in request.data:
                setattr(s, c, _texte(request, c))
        s.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="SituationEnvisageable", objet_id=s.id,
                  crise=s.crise, commentaire=f"Situation envisageable modifiée ({institution.nom})")
        return Response(situation_en_dict(s))

    @action(detail=True, methods=["post"])
    def retenir(self, request, pk=None):
        s, institution = self._objet(request, pk)
        if s.retenue_le:
            raise ValidationError({"error": "Déjà retenue."})
        # Contrôlé avant de créer la décision : rien ne s'écrit à moitié.
        actions = request.data.get("actions") or []
        if not isinstance(actions, list) or any(not isinstance(a, dict) for a in actions):
            raise ValidationError({"actions": "Une liste d'actions est attendue."})
        env = get_active_environment(request)
        decision = DecisionCellule.objects.create(
            crise=s.crise, institution=institution, auteur=request.user, environment=env,
            texte=f"Face à : {s.situation} — on retient : {s.idee_manoeuvre or 'la manœuvre envisagée'}")
        for a in actions:
            intitule = str(a.get("intitule") or "").strip()[:2000]
            if intitule:
                ActionCellule.objects.create(
                    crise=s.crise, institution=institution, decision=decision, intitule=intitule, cree_par=request.user,
                    responsable_libre=str(a.get("responsable_libre") or "")[:300], environment=env,
                    priorite=a.get("priorite") if a.get("priorite") in ActionCellule.Priorite.values else "P2",
                    poste=a.get("poste") if a.get("poste") in PosteCellule.values else "",
                    moyens=str(a.get("moyens") or s.moyens_necessaires or "")[:2000])
        s.retenue_le, s.decision = timezone.now(), decision
        s.save(update_fields=["retenue_le", "decision"])
        audit_log(request=request, action_code="CREATION", objet_type="DecisionCellule", objet_id=decision.id, crise=s.crise,
                  commentaire=f"Décision issue de l'anticipation ({institution.nom})")
        _mc(request, institution, s.crise, f"Décision : {decision.texte}", categorie="DECISION", importance="IMPORTANTE",
            lien=decision)
        return Response(situation_en_dict(s))


# ── RETEX à froid : plan d'action ────────────────────────────────────────────────────────────

class MesureRetexSerializer(serializers.ModelSerializer):
    nature_libelle = serializers.CharField(source="get_nature_display", read_only=True)
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)

    class Meta:
        model = MesureRetex
        fields = ["id", "intitule", "nature", "nature_libelle", "responsable", "echeance", "statut", "statut_libelle",
                  "integree_au_plan_le", "cree_le"]
        read_only_fields = ["id", "integree_au_plan_le", "cree_le"]


class MesureRetexViewSet(viewsets.GenericViewSet):
    """GET ?crise= ; POST {crise, intitule, nature, responsable, echeance} ; PATCH <id> (statut,
    échéance…) ; POST <id>/integrer/ : la mesure est intégrée au plan (ligne au tableau des mises
    à jour du PCS)."""
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        crise, institution, env = _cellule(request, request.query_params.get("crise"))
        qs = MesureRetex.objects.filter(crise=crise, institution=institution, environment=env)
        return Response(MesureRetexSerializer(qs, many=True).data)

    def create(self, request):
        crise, institution, env = _cellule(request, request.data.get("crise"))
        s = MesureRetexSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        mesure = s.save(crise=crise, institution=institution, cree_par=request.user, environment=env)
        audit_log(request=request, action_code="CREATION", objet_type="MesureRetex", objet_id=mesure.id, crise=crise,
                  commentaire=f"Mesure du retour d'expérience ({institution.nom}) : {mesure.get_nature_display()}")
        _mc(request, institution, crise, f"RETEX — {mesure.get_nature_display().lower()} : {mesure.intitule}"
            + (f" ({mesure.responsable}" + (f", pour le {mesure.echeance:%d/%m/%Y}" if mesure.echeance else "") + ")"
               if mesure.responsable else ""), categorie="ACTION", lien=mesure)
        return Response(MesureRetexSerializer(mesure).data, status=status.HTTP_201_CREATED)

    def _objet(self, request, pk):
        m = MesureRetex.objects.select_related("crise").filter(pk=pk).first()
        if m is None:
            raise ValidationError({"error": "Mesure introuvable."})
        institution = institution_de_la_cellule(request, m.crise)
        if m.institution_id != institution.id:
            raise ValidationError({"error": "Cette mesure n'est pas de votre cellule."})
        return m, institution

    def partial_update(self, request, pk=None):
        m, institution = self._objet(request, pk)
        ancien = m.statut
        s = MesureRetexSerializer(m, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        m = s.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="MesureRetex", objet_id=m.id, crise=m.crise,
                  commentaire=f"Mesure du retour d'expérience : {m.get_statut_display()}")
        if ancien != m.statut:
            _mc(request, institution, m.crise, f"RETEX — « {m.intitule} » : {m.get_statut_display()}", categorie="ACTION", lien=m)
        return Response(MesureRetexSerializer(m).data)

    @action(detail=True, methods=["post"])
    def integrer(self, request, pk=None):
        m, institution = self._objet(request, pk)
        if m.integree_au_plan_le:
            raise ValidationError({"error": "Déjà intégrée au plan."})
        from . import document_pcs
        from .models import RevisionPCS
        env = get_active_environment(request)
        revision = RevisionPCS.objects.create(
            dossier=document_pcs.dossier_de(institution, env), environment=env, date=timezone.localdate(),
            objet=f"Suite au RETEX de « {m.crise.name} » : {m.intitule}"[:500], auteur=request.user)
        m.integree_au_plan_le = timezone.now()
        m.statut = MesureRetex.Statut.FAIT
        m.save(update_fields=["integree_au_plan_le", "statut"])
        audit_log(request=request, action_code="CREATION", objet_type="RevisionPCS", objet_id=revision.id, crise=m.crise,
                  commentaire="Mise à jour du plan communal de sauvegarde issue du retour d'expérience")
        _mc(request, institution, m.crise, f"RETEX — mesure intégrée au plan communal de sauvegarde : {m.intitule}",
            categorie="ACTION", lien=m)
        return Response(MesureRetexSerializer(m).data)


# ── Exercice : fiche d'animation (crise d'essai) ─────────────────────────────────────────────

class InjectSerializer(serializers.ModelSerializer):
    class Meta:
        model = InjectExercice
        fields = ["id", "heure_prevue", "vecteur", "destinataire", "contenu", "reaction_attendue", "joue_le", "observation"]
        read_only_fields = ["id", "joue_le"]


class InjectExerciceViewSet(viewsets.GenericViewSet):
    """La fiche d'animation d'un exercice joué sur une crise d'essai. GET ?crise= ; POST ;
    PATCH <id> (observation…) ; POST <id>/jouer/."""
    permission_classes = [permissions.IsAuthenticated]

    def _essai(self, request, ident):
        crise, institution, env = _cellule(request, ident)
        if not crise.essai:
            raise ValidationError({"error": "La fiche d'animation ne sert que sur une crise d'essai (exercice)."})
        return crise, institution, env

    def list(self, request):
        crise, institution, env = self._essai(request, request.query_params.get("crise"))
        qs = InjectExercice.objects.filter(crise=crise, institution=institution, environment=env)
        return Response(InjectSerializer(qs, many=True).data)

    def create(self, request):
        crise, institution, env = self._essai(request, request.data.get("crise"))
        s = InjectSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        inject = s.save(crise=crise, institution=institution, cree_par=request.user, environment=env)
        audit_log(request=request, action_code="CREATION", objet_type="InjectExercice", objet_id=inject.id, crise=crise,
                  commentaire=f"Fiche d'animation de l'exercice ({institution.nom})")
        return Response(InjectSerializer(inject).data, status=status.HTTP_201_CREATED)

    def _objet(self, request, pk):
        i = InjectExercice.objects.select_related("crise").filter(pk=pk).first()
        if i is None:
            raise ValidationError({"error": "Injection introuvable."})
        institution = institution_de_la_cellule(request, i.crise)
        if i.institution_id != institution.id:
            raise ValidationError({"error": "Cette injection n'est pas de votre cellule."})
        return i, institution

    def partial_update(self, request, pk=None):
        i, institution = self._objet(request, pk)
        s = InjectSerializer(i, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        i = s.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="InjectExercice", objet_id=i.id, crise=i.crise,
                  commentaire="Fiche d'animation de l'exercice modifiée")
        return Response(InjectSerializer(i).data)

    @action(detail=True, methods=["post"])
    def jouer(self, request, pk=None):
        i, institution = self._objet(request, pk)
        if not i.joue_le:
            i.joue_le = timezone.now()
            i.save(update_fields=["joue_le"])
            audit_log(request=request, action_code="MODIFICATION", objet_type="InjectExercice", objet_id=i.id, crise=i.crise,
                      commentaire="Injection d'exercice jouée")
            _mc(request, institution, i.crise, f"[EXERCICE] Injection transmise ({i.vecteur or 'vecteur non précisé'}"
                + (f", à {i.destinataire}" if i.destinataire else "") + f") : {i.contenu}", origine="Animation de l'exercice",
                lien=i)
        return Response(InjectSerializer(i).data)


def reporter_retex_sur_exercice(retex, institution, crise, environment):
    """Le RETEX d'une crise d'essai préremplit l'exercice du plan qui s'y rattache, créé au
    besoin (guide PCS fiche 29 : « à l'issue de l'exercice, un retour d'expérience est réalisé »)."""
    from . import document_pcs
    from .models import ExercicePCS
    dossier = document_pcs.dossier_de(institution, environment)
    exercice = ExercicePCS.objects.filter(dossier=dossier, crise=crise).first()
    if exercice is None:
        exercice = ExercicePCS(dossier=dossier, crise=crise, environment=environment,
                               date=timezone.localdate(crise.start_date) if crise.start_date else timezone.localdate(),
                               theme=crise.name[:255])
    if retex.ce_qui_a_marche or retex.ce_qui_a_manque:
        exercice.enseignements = "\n".join(v for v in (
            f"Ce qui a marché : {retex.ce_qui_a_marche}" if retex.ce_qui_a_marche else "",
            f"Ce qui a manqué : {retex.ce_qui_a_manque}" if retex.ce_qui_a_manque else "") if v)
    if retex.ameliorations:
        exercice.actions = retex.ameliorations
    exercice.save()


# ── Demande de déclenchement de FR-Alert ─────────────────────────────────────────────────────

class DemandeFRAlertViewSet(viewsets.GenericViewSet):
    """GET apercu/?crise= : la fiche préremplie (demandeur, zone d'après la crise, adresse de
    la préfecture). POST pdf/ : la fiche en PDF. POST envoyee/ {crise} : « j'ai envoyé la fiche
    et appelé la préfecture », inscrit à la main courante."""
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=["get"])
    def apercu(self, request):
        crise, institution, env = _cellule(request, request.query_params.get("crise"))
        from .models import CategorieInterlocuteurPCS, InterlocuteurAlertePCS
        prefecture = [{"nom": i.organisme or i.nom, "email": i.email or ""} for i in InterlocuteurAlertePCS.objects.filter(
            institutions=institution, actif=True,
            categorie__in=[CategorieInterlocuteurPCS.PREFECTURE, CategorieInterlocuteurPCS.SOUS_PREFECTURE]) if i.email]
        u = request.user
        return Response({
            # L'heure de la commune qui saisit la préfecture, pas celle du serveur.
            "saisine_le": heure_pour(timezone.now(), "%d/%m/%Y %H:%M", institution=institution, mention=False),
            "demandeur": _nom(u), "fonction": "", "telephone": u.phone_number or "", "courriel": u.email or "",
            "commune": institution.nom.replace("Mairie de ", "").replace("Commune de ", ""),
            "type_evenement": crise.get_type_display(),
            "localisation": crise.name,
            "centre": f"{crise.location.y:.5f}, {crise.location.x:.5f}" if crise.location else "",
            "rayon_m": int((crise.radius or 0) * 1000) or None,
            "duree_min": 60,
            "limites": {"SMS": documents_cellule.LIMITE_SMS, "DIFFUSION_CELLULAIRE": documents_cellule.LIMITE_DIFFUSION_CELLULAIRE},
            "prefecture": prefecture,
        })

    @action(detail=False, methods=["post"])
    def message(self, request):
        crise, institution, env = _cellule(request, request.data.get("crise"))
        texte = documents_cellule.message_fr_alert(_texte(request, "nature", 120), _texte(request, "commune", 120),
                                                   _texte(request, "zone", 200), request.data.get("consignes") or [])
        return Response({"message": texte, "longueur": len(texte)})

    @action(detail=False, methods=["post"])
    def pdf(self, request):
        crise, institution, env = _cellule(request, request.data.get("crise"))
        champs = ("saisine_le", "demandeur", "fonction", "telephone", "courriel", "type_evenement", "localisation",
                  "centre", "rayon_m", "duree_min", "message")
        donnees = {c: str(request.data.get(c) or "")[:2000] for c in champs}
        donnees["vecteurs"] = [v for v in (request.data.get("vecteurs") or []) if v in ("SMS", "DIFFUSION_CELLULAIRE")]
        contenu = documents_cellule.pdf_demande_fr_alert(donnees, _nom(request.user))
        audit_log(request=request, action_code="TELECHARGEMENT", objet_type="FRAlert", crise=crise,
                  commentaire=f"Fiche de demande FR-Alert éditée ({institution.nom})")
        reponse = HttpResponse(contenu, content_type="application/pdf")
        reponse["Content-Disposition"] = 'attachment; filename="demande-fr-alert.pdf"'
        return reponse

    @action(detail=False, methods=["post"])
    def envoyee(self, request):
        crise, institution, env = _cellule(request, request.data.get("crise"))
        quand = parse_datetime(request.data.get("le") or "") or timezone.now()
        audit_log(request=request, action_code="MODIFICATION", objet_type="FRAlert", crise=crise,
                  commentaire=f"Demande FR-Alert transmise à la préfecture ({institution.nom})")
        entree = _mc(request, institution, crise,
                     f"Demande de déclenchement FR-Alert envoyée par courriel à la préfecture et doublée d'un appel, à "
                     f"{heure_pour(quand, '%H:%M', institution=institution, mention=False)}." + (f" Message : {_texte(request, 'message', 700)}" if request.data.get("message") else ""),
                     categorie="ACTION", importance="CRITIQUE", lien=("FRAlert", crise.id))
        return Response({"ok": True, "numero": entree.numero})


# ── Compte rendu d'actions communales : PDF, message, envoi ──────────────────────────────────

def _point(request, pk):
    point = PointSituation.objects.select_related("crise", "redige_par").filter(pk=pk).first()
    if point is None:
        raise ValidationError({"error": "Point de situation introuvable."})
    institution = institution_de_la_cellule(request, point.crise)
    if point.institution_id != institution.id:
        raise ValidationError({"error": "Ce point n'est pas de votre cellule."})
    return point, institution


def _contenu_pdf(point, institution, edite_par):
    decisions = []
    for d in point.decisions.all().prefetch_related("actions__responsable"):
        decisions.append((d.texte, [(a.intitule, _nom(a.responsable) if a.responsable_id else a.responsable_libre,
                                     heure_pour(a.echeance, "%d/%m %H:%M", institution=institution, mention=False),
                                     a.priorite, a.get_statut_display()) for a in d.actions.all()]))
    suivi = [(a.get("intitule", ""), a.get("responsable", ""), a.get("statut", ""), "oui" if a.get("en_retard") else "")
             for a in ((point.instantane or {}).get("suivi_actions") or [])] if isinstance(point.instantane, dict) else []
    return documents_cellule.pdf_compte_rendu(point, institution, decisions, suivi, edite_par)


class CompteRenduViewSet(viewsets.GenericViewSet):
    """GET <id>/pdf/ ; GET <id>/message/ (format « je suis, je vois, je prévois, je fais, je
    demande ») ; GET destinataires/?crise= (interlocuteurs du PCS qui ont une adresse) ; POST
    <id>/envoyer/ {destinataires: [ids]} : PDF en pièce jointe."""
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        point, institution = _point(request, pk)
        contenu = _contenu_pdf(point, institution, _nom(request.user))
        audit_log(request=request, action_code="TELECHARGEMENT", objet_type="PointSituation", objet_id=point.id,
                  crise=point.crise, commentaire=f"Compte rendu d'actions communales n° {point.numero} édité")
        reponse = HttpResponse(contenu, content_type="application/pdf")
        reponse["Content-Disposition"] = f'attachment; filename="compte-rendu-{point.numero or "x"}.pdf"'
        return reponse

    @action(detail=True, methods=["get"])
    def message(self, request, pk=None):
        point, institution = _point(request, pk)
        return Response({"message": documents_cellule.message_compte_rendu(point, institution)})

    @action(detail=False, methods=["get"])
    def destinataires(self, request):
        crise, institution, env = _cellule(request, request.query_params.get("crise"))
        from .models import InterlocuteurAlertePCS
        return Response([{"id": str(i.id), "nom": i.organisme or i.nom, "categorie": i.get_categorie_display()}
                         for i in InterlocuteurAlertePCS.objects.filter(institutions=institution, actif=True)
                         .order_by("ordre") if i.email])

    @action(detail=True, methods=["post"])
    def envoyer(self, request, pk=None):
        from .audit import send_mail_with_attachment_logged
        from .models import Environment, InterlocuteurAlertePCS
        point, institution = _point(request, pk)
        ids = [i for i in (request.data.get("destinataires") or []) if i]
        choisis = [i for i in InterlocuteurAlertePCS.objects.filter(pk__in=ids, institutions=institution, actif=True) if i.email]
        if not choisis:
            raise ValidationError({"error": "Choisissez au moins un destinataire de l'annuaire qui a une adresse."})
        contenu = _contenu_pdf(point, institution, _nom(request.user))
        sujet = f"{documents_cellule.titre_compte_rendu(point)} — {institution.nom} — {point.crise.name}"
        corps = (f"Bonjour,\n\nVeuillez trouver ci-joint le {documents_cellule.titre_compte_rendu(point).lower()} de "
                 f"{institution.nom}, établi le {heure_pour(point.diffuse_le, '%d/%m/%Y à %H:%M', institution=institution)}.\n\n"
                 f"{documents_cellule.message_compte_rendu(point, institution)}\n")
        adresses = [i.email for i in choisis]
        from .alerte_population import est_exercice
        exercice = est_exercice(point.crise)
        if get_active_environment(request) == Environment.DEMO:
            # Zone de démonstration : comme send_mail_env_aware, l'envoi revient à l'auteur seul.
            adresses, sujet = [request.user.email], f"[DEMO] {sujet}"
        elif exercice:
            # Crise d'essai : rien ne part chez les partenaires, l'auteur reçoit ce qui serait parti.
            adresses, sujet = [request.user.email], f"[EXERCICE] {sujet}"
            corps = ("EXERCICE : crise d'essai. Ce compte rendu n'a PAS été envoyé aux partenaires choisis ("
                     + ", ".join(i.organisme or i.nom for i in choisis) + ").\n\n" + corps)
        send_mail_with_attachment_logged(request, sujet, corps, None, adresses,
                                         f"compte-rendu-{point.numero or 'x'}.pdf", contenu, "application/pdf")
        noms = ", ".join(i.organisme or i.nom for i in choisis)
        audit_log(request=request, action_code="ENVOI_EMAIL", objet_type="PointSituation", objet_id=point.id, crise=point.crise,
                  commentaire=f"Compte rendu n° {point.numero} envoyé à {len(choisis)} partenaire(s)")
        _mc(request, institution, point.crise,
            (f"[EXERCICE] Compte rendu d'actions communales n° {point.numero} : envoi retenu (crise d'essai), "
             f"destinataires prévus : {noms}." if exercice
             else f"Compte rendu d'actions communales n° {point.numero} envoyé à : {noms}."),
            categorie="ACTION", lien=point)
        return Response({"envoye_a": noms, "exercice": exercice})
