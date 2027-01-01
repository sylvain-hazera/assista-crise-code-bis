"""Les alertes automatiques d'une collectivité (core/alertes_naturelles.py) : la matrice des
règles, l'historique des alertes, et les deux gestes qui en partent — ouvrir une crise,
demander les disponibilités (24/11/2026)."""
import datetime
import uuid

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import alertes_coordination, alertes_naturelles
from .audit import audit_log
from .heure_locale import fuseau_pour, heure_pour, libelle
from .models import AlerteNaturelle, Environment, Institution, PorteeAlerte, RegleAlerte, UserRole
from .permissions import INSTITUTIONAL_TYPES, administre, get_active_environment, get_effective_role


def _institution(request, institution_id, ecriture=False):
    from .perimetre_admin import institutions_visibles

    if not institution_id:
        institution_id = _par_defaut(request)
    if not institution_id:
        raise ValidationError({"institution": "Précisez la collectivité."})
    try:
        institution = Institution.objects.filter(pk=uuid.UUID(str(institution_id))).first()
    except (TypeError, ValueError, AttributeError):
        institution = None
    if institution is None:
        raise NotFound("Collectivité introuvable.")
    visibles = institutions_visibles(request)
    if visibles is not None and institution.pk not in set(visibles):
        raise PermissionDenied("Cette collectivité n'est pas la vôtre.")
    if ecriture and get_effective_role(request) not in INSTITUTIONAL_TYPES:
        raise PermissionDenied("Régler les alertes est réservé aux responsables de la collectivité.")
    # Le rôle d'administrateur prêté pour la formation ne règle que les institutions de formation.
    if ecriture and get_effective_role(request) == UserRole.ADMINISTRATOR and not administre(request, institution):
        raise PermissionDenied("En zone de formation, on ne règle pas les alertes d'une institution réelle.")
    return institution


def _equipe(request, institution, valeur, ecriture=False):
    """La coordination demandée (01/01/2027), ou None. L'écriture suit la règle de l'arbre :
    le bureau, les cadres de la coordination et ceux des coordinations au-dessus."""
    from .gestion_equipes import MESSAGE_REFUS, peut_gerer_equipe
    from .models import Team

    if not valeur:
        return None
    try:
        equipe = (Team.objects.select_related("institution", "equipe_parente")
                  .filter(pk=uuid.UUID(str(valeur)), institution=institution).first())
    except (TypeError, ValueError, AttributeError):
        equipe = None
    if equipe is None or not alertes_coordination.departement_de(equipe):
        raise NotFound("Coordination départementale introuvable.")
    if ecriture:
        _pas_depuis_la_formation(request, institution)
        if not peut_gerer_equipe(request, equipe):
            raise PermissionDenied(MESSAGE_REFUS)
    return equipe


def _pas_depuis_la_formation(request, institution):
    if get_effective_role(request) == UserRole.ADMINISTRATOR and not administre(request, institution):
        raise PermissionDenied("En zone de formation, on ne règle pas les alertes d'une institution réelle.")


def _peut_regler_le_modele(request, institution):
    """Le modèle vaut pour toute la France : le bureau, ou un administrateur."""
    from .recrutement_association import peut_instruire

    return administre(request, institution) or peut_instruire(request.user, institution)


def _cible(request):
    """(institution, coordination, portée) d'un réglage, droits vérifiés."""
    portee = _portee(request)
    vise_une_equipe = bool(request.data.get("equipe"))
    # Un cadre de coordination peut avoir un compte simple : c'est l'arbre qui décide, pas le type.
    institution = _institution(request, request.data.get("institution"),
                               ecriture=not vise_une_equipe and portee != PorteeAlerte.MODELE)
    equipe = _equipe(request, institution, request.data.get("equipe"), ecriture=True)
    if equipe is not None:
        return institution, equipe, PorteeAlerte.SECTEUR
    if portee == PorteeAlerte.MODELE:
        _pas_depuis_la_formation(request, institution)
        if not alertes_coordination.coordinations(institution):
            raise ValidationError({"portee": "Cette institution n'a pas de coordination départementale."})
        if not _peut_regler_le_modele(request, institution):
            raise PermissionDenied("Le modèle national se règle par le bureau de l'association.")
    return institution, None, portee


def _mes_institutions(request):
    """Les collectivités où l'appelant est membre actif (contact principal d'abord), puis la sienne.

    Un administrateur placé dans une institution (sélecteur) : celle-là d'abord, puis ses filles
    (18/12/2026 : placé dans l'Ordre de Malte 42, la page ouvrait sa propre structure et
    répondait 403)."""
    from .models import ContactInstitution
    from .perimetre_admin import admin_voit_tout, est_administrateur, institution_regardee, institutions_descendantes

    if est_administrateur(request) and not admin_voit_tout(request):
        regardee = institution_regardee(request)
        if regardee is not None:
            filles = (Institution.objects.filter(pk__in=institutions_descendantes({regardee.id}) - {regardee.id})
                      .order_by("nom"))
            return [regardee, *filles]

    contacts = (ContactInstitution.objects.filter(utilisateur=request.user, actif=True)
                .select_related("institution").order_by("-contact_principal"))
    choix = {c.institution_id: c.institution for c in contacts}
    if request.user.institution_id and request.user.institution_id not in choix:
        choix[request.user.institution_id] = request.user.institution
    return list(choix.values())


def _par_defaut(request):
    mes = _mes_institutions(request)
    return mes[0].pk if mes else None


def _regle_en_dict(regle):
    if regle is None:
        return None
    return {"id": str(regle.id), "actif": regle.actif, "seuils": regle._valeurs(), "application": regle.application, "email": regle.email,
            "radio_si_exceptionnel": regle.radio_si_exceptionnel, "silence_nuit": regle.silence_nuit,
            "destinataires": regle.destinataires, "suit_modele": regle.suit_modele, "modifie_le": regle.modifie_le}


def _etat_en_dict(alerte):
    """En cours, terminée, ou ancienne (plus de deux heures après sa fin : grisée sur la carte)."""
    code, fin, minutes = alertes_naturelles.etat(alerte)
    return {"etat": code, "fin_le": fin, "terminee_depuis_min": minutes, "suivi_le": alerte.suivi_le,
            "etat_texte": alertes_naturelles.texte_etat(alerte)}


def alerte_en_dict(alerte, complet=True):
    phenomene = alertes_naturelles.PAR_CODE.get(alerte.phenomene)
    return {
        "id": str(alerte.id), "phenomene": alerte.phenomene, "phenomene_libelle": phenomene.libelle if phenomene else alerte.phenomene,
        "famille": phenomene.famille if phenomene else "", "niveau": alerte.niveau, "valeur": alerte.valeur,
        "unite": phenomene.unite if phenomene else "", "titre": alerte.titre, "detail": alerte.detail,
        "latitude": alerte.lieu.y if alerte.lieu else None, "longitude": alerte.lieu.x if alerte.lieu else None,
        "emise_le": alerte.emise_le, "bilan": alerte.bilan or {}, "institution": str(alerte.institution_id),
        "portee": alerte.portee,
        "equipe": str(alerte.equipe_id) if alerte.equipe_id else None,
        "departement": (alertes_naturelles.nom_departement(alertes_coordination.departement_de(alerte.equipe))
                        if alerte.equipe_id else None),
        **_etat_en_dict(alerte),
        "crise": str(alerte.crise_id) if alerte.crise_id else None,
        "crise_nom": alerte.crise.name if alerte.crise_id else None,
        "campagne": str(alerte.campagne_id) if alerte.campagne_id else None,
        "type_crise": phenomene.type_crise if phenomene else "AUTRE",
        # 18/12/2026 : ce qui a réellement déclenché l'alerte, pourquoi ce niveau, et la carte du
        # phénomène à l'heure de l'alerte (vide pour les alertes d'avant).
        # Liste (complet=False) : sans la carte ni le pourquoi, lus à l'ouverture de l'alerte.
        "declencheurs": alerte.declencheurs or [],
        # « Détecté à l'instant », « prévu dans 3 h, vers 15h00 » (18/12/2026).
        "quand": alertes_naturelles.quand(alerte),
        "cause": (alerte.tempo or {}).get("cause", ""),
        "a_une_carte": bool(alerte.carte) or alerte.lieu is not None,
        **({"pourquoi": _pourquoi(alerte), "carte": alerte.carte} if complet else {}),
    }


def _pourquoi(alerte):
    from .models import RegleAlerte

    regle = RegleAlerte.objects.filter(institution_id=alerte.institution_id, phenomene=alerte.phenomene,
                                       equipe_id=alerte.equipe_id, portee=alerte.portee, environment=alerte.environment).first()
    try:
        return alertes_naturelles.pourquoi(regle, alerte)
    except Exception:
        return ""


def matrice(request, institution, equipe=None):
    """La page : celle d'une institution (avec la vue d'ensemble de ses coordinations, si elle en
    a), ou celle d'une coordination départementale."""
    from . import sources_ouvertes
    from .gestion_equipes import peut_gerer_equipe

    environment = get_active_environment(request)
    regles = {(r.phenomene, r.portee): r for r in RegleAlerte.objects.filter(
        institution=institution, environment=environment, equipe=equipe)}
    emises = AlerteNaturelle.objects.filter(institution=institution, environment=environment)
    if equipe is not None:
        emises = emises.filter(equipe=equipe)
    vue = alertes_coordination.vue_d_ensemble(request, institution, environment) if equipe is None else None
    modele = alertes_coordination.modele(institution, environment) if vue is not None else {}
    dernieres = {}
    # La vue nationale réunit jusqu'à cent départements : ses douze heures ne tiennent pas en 60 lignes.
    alertes = list(emises.select_related("crise", "equipe")[:200 if vue is not None else 60])
    for alerte in alertes:
        dernieres.setdefault(alerte.phenomene, alerte.emise_le)
    perimetre = alertes_naturelles.perimetre_de(institution, equipe=equipe)
    lignes, muettes = [], {}
    if equipe is not None:
        phenomenes = alertes_naturelles.catalogue_du_departement(alertes_coordination.departement_de(equipe))
    else:
        # Le modèle couvre la France entière, phénomènes d'outre-mer compris.
        phenomenes = alertes_naturelles.CATALOGUE if vue is not None else alertes_naturelles.catalogue_de(institution)
    for p in phenomenes:
        # La source qui couvre ce périmètre (outre-mer compris), celle que lit le moteur.
        code_source = alertes_naturelles.source_de(p, perimetre) if perimetre is not None else p.source
        source = sources_ouvertes.resume(code_source) if code_source in sources_ouvertes.SOURCES else {}
        actives = [r for r in (regles.get((p.code, "SECTEUR")), regles.get((p.code, "DEPARTEMENT"))) if r and r.actif]
        if vue and any(c["active"] for c in vue) and modele[p.code].actif:
            actives.append(modele[p.code])
        if source.get("perime") and actives:
            muette = muettes.setdefault(code_source, {"source": source["source"], "depuis": source["releve_le"],
                                                      "phenomenes": []})
            muette["phenomenes"].append(p.libelle)
        lignes.append({
            "code": p.code, "libelle": p.libelle, "famille": p.famille, "unite": p.unite,
            "conseille": alertes_naturelles.valeurs_conseillees(p), "minimum": p.minimum, "maximum": p.maximum,
            "pas": p.pas, "radio_possible": p.radio,
            "reglages": {nom: {"defaut": d, "minimum": mi, "maximum": ma} for nom, (d, mi, ma) in p.reglages.items()},
            "echelle": {str(k): v for k, v in (p.echelle or {}).items()},
            "source": source, "regle": _regle_en_dict(regles.get((p.code, "SECTEUR"))),
            "regle_departement": _regle_en_dict(regles.get((p.code, "DEPARTEMENT"))),
            "regle_modele": _regle_en_dict(modele.get(p.code)),
            "derniere_alerte": dernieres.get(p.code),
        })
    choix = _mes_institutions(request)
    if institution.pk not in {i.pk for i in choix}:
        choix.insert(0, institution)
    return {
        "institution": {"id": str(institution.id), "nom": institution.nom},
        "choix": [{"id": str(i.pk), "nom": i.nom} for i in choix],
        "perimetre": _perimetre_en_dict(perimetre),
        "perimetre_departement": (_perimetre_en_dict(alertes_naturelles.perimetre_de(institution, "DEPARTEMENT"))
                                  if equipe is None else None),
        "options": _options(institution) if equipe is None else None,
        # Alertes par coordination départementale (01/01/2027, core/alertes_coordination.py).
        "coordinations": vue,
        "modele_modifiable": vue is not None and _peut_regler_le_modele(request, institution),
        "equipe": None if equipe is None else {
            "id": str(equipe.pk), "nom": equipe.name,
            "departement": alertes_naturelles.nom_departement(alertes_coordination.departement_de(equipe)),
            "active": alertes_coordination.actives(environment).filter(equipe=equipe).exists(),
            "destinataires": len(alertes_coordination.membres(equipe, cadres_seulement=True)),
            "peut_regler": peut_gerer_equipe(request, equipe)},
        "phenomenes": lignes,
        # Une source muette dont une alerte dépend (31/12/2026) : dite en tête de page, `depuis` =
        # son dernier relevé (vide : jamais relevée).
        "sources_muettes": list(muettes.values()),
        # 18/12/2026 : seules les alertes des douze dernières heures sont affichées ; les autres
        # restent lisibles dans l'historique (AlertesHistoriqueView), ouvert par un lien.
        "alertes": [alerte_en_dict(a, complet=False) for a in alertes if a.emise_le >= _limite_recente()],
        "alertes_anciennes": emises.filter(emise_le__lt=_limite_recente()).count(),
        "fenetre_heures": FENETRE_RECENTE_H,
    }


#: Au-delà, une alerte ne s'affiche plus (carte, liste) : elle passe dans l'historique (18/12/2026).
FENETRE_RECENTE_H = 12
HISTORIQUE_PAR_PAGE = 50


def _limite_recente():
    return timezone.now() - datetime.timedelta(hours=FENETRE_RECENTE_H)


def _perimetre_en_dict(perimetre):
    if perimetre is None:
        return None
    return {"niveau": perimetre.niveau, "code": perimetre.code, "communes": len(perimetre.communes),
            "departements": perimetre.departements, "libelle": alertes_naturelles.libelle_perimetre(perimetre)}


def _options(institution):
    """Au-delà du secteur (18/12/2026) : les départements voisins pour une structure
    départementale, tout le département (seuils à part) pour une commune."""
    departement = alertes_naturelles.departement_de(institution)
    voisins = alertes_naturelles.departements_voisins(departement)
    return {
        "voisins": {"possible": alertes_naturelles.peut_voir_voisins(institution),
                    "actif": institution.alertes_departements_voisins,
                    "departements": [alertes_naturelles.nom_departement(d) for d in voisins]},
        "departement": {"possible": alertes_naturelles.peut_voir_departement(institution),
                        "actif": institution.alertes_departement,
                        "nom": alertes_naturelles.nom_departement(departement) if departement else ""},
    }


def _portee(request):
    portee = request.data.get("portee") or PorteeAlerte.SECTEUR
    if portee not in PorteeAlerte.values:
        raise ValidationError({"portee": "Portée inconnue."})
    return portee


class AlertesAutomatiquesView(APIView):
    """GET : la matrice d'une collectivité (catalogue, sa règle par phénomène, l'état de chaque
    source) et ses dernières alertes."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        institution = _institution(request, request.query_params.get("institution"))
        return Response(matrice(request, institution, _equipe(request, institution, request.query_params.get("equipe"))))


class RegleAlerteView(APIView):
    """POST : enregistre une ligne de la matrice (créée au premier réglage)."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        institution, equipe, portee = _cible(request)
        phenomene = alertes_naturelles.PAR_CODE.get(request.data.get("phenomene"))
        if phenomene is None:
            raise ValidationError({"phenomene": "Phénomène inconnu."})
        environment = get_active_environment(request)
        regle = RegleAlerte.objects.filter(institution=institution, phenomene=phenomene.code, portee=portee,
                                           environment=environment, equipe=equipe).first()
        if regle is None and portee == PorteeAlerte.MODELE:
            regle = alertes_coordination.modele(institution, environment)[phenomene.code]
        regle = regle or RegleAlerte(institution=institution, phenomene=phenomene.code, portee=portee,
                                     environment=environment, equipe=equipe)
        try:
            regle.seuils = alertes_naturelles.valider_seuils(phenomene, request.data.get("seuils", regle.seuils))
        except (TypeError, ValueError) as erreur:
            raise ValidationError({"seuils": str(erreur)})
        for champ in ("actif", "application", "email", "radio_si_exceptionnel", "silence_nuit"):
            if champ in request.data:
                setattr(regle, champ, bool(request.data[champ]))
        if request.data.get("destinataires") in dict(RegleAlerte.DESTINATAIRES):
            regle.destinataires = request.data["destinataires"]
        regle.modifie_par = request.user
        regle.suit_modele = False
        regle.save()
        if portee == PorteeAlerte.MODELE:
            alertes_coordination.appliquer_modele(institution, environment, {phenomene.code})
        audit_log(request=request, action_code="MODIFICATION", objet_type="RegleAlerte", objet_id=regle.id,
                  commentaire=f"Alerte automatique « {phenomene.libelle} »"
                              f"{' (département)' if portee == PorteeAlerte.DEPARTEMENT else ''} "
                              f"{'(modèle des coordinations) ' if portee == PorteeAlerte.MODELE else ''}"
                              f"{'activée' if regle.actif else 'désactivée'} pour {alertes_naturelles.nom_de(regle)}",
                  institution=institution)
        return Response(_regle_en_dict(regle))


class OptionsAlertesView(APIView):
    """POST {institution, voisins?, departement?} (18/12/2026) : une structure départementale
    coche les alertes des départements voisins ; une commune, les alertes sur tout son
    département (avec les seuils de ses règles « département »)."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        institution = _institution(request, request.data.get("institution"), ecriture=True)
        # Ces deux réglages sont portés par la fiche de l'institution, commune aux deux zones.
        if get_active_environment(request) == Environment.DEMO and institution.environment != Environment.DEMO:
            raise PermissionDenied("Ce réglage est celui de la structure réelle : il se fait hors de la zone de formation.")
        changes = []
        if "voisins" in request.data:
            if not alertes_naturelles.peut_voir_voisins(institution):
                raise ValidationError({"voisins": "Réservé aux structures départementales."})
            institution.alertes_departements_voisins = bool(request.data["voisins"])
            changes.append(("alertes_departements_voisins", "alertes des départements voisins",
                            institution.alertes_departements_voisins))
        if "departement" in request.data:
            if not alertes_naturelles.peut_voir_departement(institution):
                raise ValidationError({"departement": "Réservé aux communes et intercommunalités."})
            institution.alertes_departement = bool(request.data["departement"])
            changes.append(("alertes_departement", "alertes sur le département", institution.alertes_departement))
        if not changes:
            raise ValidationError({"detail": "Rien à changer."})
        institution.save(update_fields=[champ for champ, _, _ in changes])
        for _, libelle, actif in changes:
            audit_log(request=request, action_code="MODIFICATION", objet_type="Institution", objet_id=institution.id,
                      commentaire=f"Alertes automatiques : {libelle} {'activées' if actif else 'coupées'} "
                                  f"({institution.nom})", institution=institution)
        return Response(matrice(request, institution))


class ToutesReglesAlerteView(APIView):
    """POST {institution, actif} : tout activer avec les valeurs conseillées, ou tout couper."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        institution, equipe, portee = _cible(request)
        actif, environment = bool(request.data.get("actif")), get_active_environment(request)
        alertes_naturelles.regler_toutes(institution, actif, environment, par=request.user, portee=portee, equipe=equipe)
        if portee == PorteeAlerte.MODELE:
            alertes_coordination.appliquer_modele(institution, environment)
        audit_log(request=request, action_code="MODIFICATION", objet_type="RegleAlerte",
                  commentaire=f"Toutes les alertes automatiques {'activées' if actif else 'désactivées'} pour "
                              f"{equipe.name + ', ' if equipe else ''}{institution.nom}"
                              f"{' (modèle des coordinations)' if portee == PorteeAlerte.MODELE else ''}",
                  institution=institution)
        return Response(matrice(request, institution, equipe))


class CoordinationsAlertesView(APIView):
    """POST {institution, equipes: [id…], active} : allume ou coupe les alertes de coordinations
    départementales. Chacune est traitée à part ; `refus` dit lesquelles ne l'ont pas été et
    pourquoi (personne à prévenir, coordination qu'on ne gère pas)."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        institution = _institution(request, request.data.get("institution"))
        demandees, active = request.data.get("equipes"), request.data.get("active")
        if not isinstance(demandees, list) or not 0 < len(demandees) <= 150:
            raise ValidationError({"equipes": "Indiquez les coordinations concernées."})
        if not isinstance(active, bool):
            raise ValidationError({"active": "Indiquez s'il faut activer ou couper."})
        environment, faites, refus = get_active_environment(request), [], []
        for valeur in demandees:
            try:
                equipe = _equipe(request, institution, valeur or "-", ecriture=True)
                alertes_coordination.regler_activation(equipe, active, environment, par=request.user)
            except (PermissionDenied, NotFound) as erreur:
                refus.append({"equipe": str(valeur), "motif": str(erreur.detail)})
                continue
            except alertes_coordination.ActivationImpossible as erreur:
                refus.append({"equipe": str(valeur), "motif": str(erreur)})
                continue
            faites.append(equipe.name)
        if faites:
            audit_log(request=request, action_code="MODIFICATION", objet_type="RegleAlerte",
                      commentaire=f"Alertes automatiques {'activées' if active else 'coupées'} : {', '.join(faites)} "
                                  f"({institution.nom})"[:1000], institution=institution)
        return Response({"faites": len(faites), "refus": refus, **matrice(request, institution)})


class ReprendreModeleView(APIView):
    """POST {institution, equipe, phenomene?} : ramène une coordination aux réglages du modèle
    national, pour un phénomène ou pour tous."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        institution = _institution(request, request.data.get("institution"))
        equipe = _equipe(request, institution, request.data.get("equipe") or "-", ecriture=True)
        phenomene = request.data.get("phenomene")
        if phenomene and phenomene not in alertes_naturelles.PAR_CODE:
            raise ValidationError({"phenomene": "Phénomène inconnu."})
        alertes_coordination.completer(equipe, get_active_environment(request), par=request.user,
                                       reprendre={phenomene} if phenomene else set(alertes_naturelles.PAR_CODE))
        audit_log(request=request, action_code="MODIFICATION", objet_type="RegleAlerte",
                  commentaire=f"Réglages du modèle national repris pour {equipe.name}", institution=institution)
        return Response(matrice(request, institution, equipe))


def _alerte(request, alerte_id):
    alerte = get_object_or_404(AlerteNaturelle.objects.select_related("institution", "crise", "equipe"), pk=alerte_id,
                               environment=get_active_environment(request))
    _institution(request, alerte.institution_id)
    return alerte


class AlertesSurLaCarteView(APIView):
    """GET /api/alertes-automatiques/carte/?heures=24 (18/12/2026) : les alertes récentes des
    collectivités de l'appelant, avec leur carte, pour la couche « Alertes automatiques » de la
    grande carte. `institution` : une seule collectivité (contrôlée comme le reste)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        try:
            heures = min(max(int(request.query_params.get("heures", FENETRE_RECENTE_H)), 1), 24 * 7)
        except ValueError:
            heures = FENETRE_RECENTE_H
        if request.query_params.get("institution"):
            institutions = [_institution(request, request.query_params["institution"]).pk]
        else:
            institutions = [i.pk for i in _mes_institutions(request)]
        # D'une association nationale, les coordinations qu'on suit : pas la France entière sur la
        # carte d'un membre des Landes (01/01/2027).
        from django.db.models import Q
        alertes = AlerteNaturelle.objects.filter(
            institution_id__in=institutions, environment=get_active_environment(request),
            emise_le__gte=timezone.now() - datetime.timedelta(hours=heures))
        if get_effective_role(request) != UserRole.ADMINISTRATOR:
            alertes = alertes.filter(Q(equipe=None) | Q(
                equipe__in=alertes_coordination.equipes_suivies(request.user, institutions)))
        alertes = alertes.select_related("crise", "equipe")[:100]
        return Response({"heures": heures, "alertes": [
            {**alerte_en_dict(a, complet=False), "carte": a.carte} for a in alertes
            if a.carte or a.lieu is not None]})


class AlertesHistoriqueView(APIView):
    """GET /api/alertes-automatiques/historique/?institution=&avant=<iso> (18/12/2026) : les
    alertes de plus de douze heures, de la plus récente à la plus ancienne, par pages de 50.
    `suivant` : la valeur `avant` de la page d'après (absente à la dernière)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        institution = _institution(request, request.query_params.get("institution"))
        limite = _limite_recente()
        avant = request.query_params.get("avant")
        if avant:
            try:
                borne = datetime.datetime.fromisoformat(avant.replace("Z", "+00:00"))
            except ValueError:
                raise ValidationError({"avant": "Date illisible."})
            if timezone.is_naive(borne):
                borne = timezone.make_aware(borne)
            limite = min(limite, borne)
        equipe = _equipe(request, institution, request.query_params.get("equipe"))
        alertes = list(AlerteNaturelle.objects.filter(institution=institution, environment=get_active_environment(request),
                                                      emise_le__lt=limite, **({"equipe": equipe} if equipe else {}))
                       .select_related("crise", "equipe").order_by("-emise_le")[:HISTORIQUE_PAR_PAGE + 1])
        suite = len(alertes) > HISTORIQUE_PAR_PAGE
        alertes = alertes[:HISTORIQUE_PAR_PAGE]
        return Response({"alertes": [alerte_en_dict(a, complet=False) for a in alertes],
                         "suivant": alertes[-1].emise_le.isoformat() if suite else None})


class AlerteNaturelleView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, alerte_id):
        return Response(alerte_en_dict(_alerte(request, alerte_id)))


class CriseDepuisAlerteView(APIView):
    """GET : ce qui préremplit la déclaration de crise ; POST {crise} : relie la crise créée."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, alerte_id):
        alerte = _alerte(request, alerte_id)
        donnees = alerte_en_dict(alerte)
        fuseau = fuseau_pour(institution=alerte.institution,
                             departement=alertes_coordination.departement_de(alerte.equipe) or None)
        emise = heure_pour(alerte.emise_le, "%d/%m/%Y à %H h %M", fuseau=fuseau, mention=False)
        return Response({"type": donnees["type_crise"], "titre": alerte.titre[:120],
                         "description": f"{alerte.titre}\n\n{alerte.detail}\n\n(Ouverte depuis une alerte automatique du "
                                        f"{emise}, {libelle(fuseau, alerte.emise_le)}.)",
                         "latitude": donnees["latitude"], "longitude": donnees["longitude"],
                         "institution": str(alerte.institution_id)})

    def post(self, request, alerte_id):
        from .models import Crisis

        alerte = _alerte(request, alerte_id)
        if get_effective_role(request) not in INSTITUTIONAL_TYPES:
            raise PermissionDenied()
        from . import role_crise

        # La crise reliée est une crise de la même zone, sur laquelle l'appelant est engagé.
        try:
            crise = Crisis.objects.filter(pk=uuid.UUID(str(request.data.get("crise"))), environment=alerte.environment).first()
        except (TypeError, ValueError, AttributeError):
            crise = None
        if crise is None or not role_crise.est_membre(request, crise):
            raise NotFound("Crise introuvable.")
        alerte.crise = crise
        alerte.save(update_fields=["crise"])
        audit_log(request=request, action_code="MODIFICATION", objet_type="AlerteNaturelle", objet_id=alerte.id,
                  crise=crise, commentaire="Crise ouverte depuis une alerte automatique", institution=alerte.institution)
        return Response(alerte_en_dict(alerte))


def _ciblage(institution, equipe=None):
    """Le territoire de la coordination ou de la collectivité : sa commune, ou son département ;
    national sinon."""
    departement = alertes_coordination.departement_de(equipe)
    if departement:
        return {"echelon": "DEPARTEMENT", "territoire_code": departement, "equipe": equipe}
    niveau = institution.secteur_niveau_effectif or "commune"
    if niveau == "commune" and institution.commune_code:
        return {"echelon": "COMMUNE", "territoire_code": institution.commune_code}
    if niveau in ("epci", "departement") and institution.departement_code:
        return {"echelon": "DEPARTEMENT", "territoire_code": institution.departement_code}
    if niveau == "region" and institution.region_code:
        return {"echelon": "REGION", "territoire_code": institution.region_code}
    return {}


class DisponibilitesDepuisAlerteView(APIView):
    """POST : prépare une campagne de disponibilités « Crise à venir » en brouillon. Rien ne part :
    la campagne s'ouvre dans son écran pour être relue et envoyée."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, alerte_id):
        from .campagnes_disponibilite import peut_lancer_campagne
        from .canaux_campagne import CANAL_APPLICATION, CANAL_EMAIL
        from .models import CampagneDisponibilite

        alerte = _alerte(request, alerte_id)
        if alerte.campagne_id:
            return Response({**alerte_en_dict(alerte), "campagne_creee": False})
        if not peut_lancer_campagne(request.user, alerte.institution, alerte.equipe):
            raise PermissionDenied("Demander les disponibilités est réservé aux responsables de la collectivité.")
        aujourd_hui = timezone.localdate()
        campagne = CampagneDisponibilite.objects.create(
            institution=alerte.institution, cree_par=request.user, motif="CRISE_A_VENIR",
            intitule=f"Préparation : {alerte.titre}"[:200],
            texte=f"{alerte.titre}.\n{alerte.detail}\n\nMerci d'indiquer vos disponibilités pour les jours qui viennent.",
            crise=alerte.crise, periode_debut=aujourd_hui, periode_fin=aujourd_hui + datetime.timedelta(days=2),
            canaux=[CANAL_APPLICATION, CANAL_EMAIL], environment=alerte.environment, **_ciblage(alerte.institution, alerte.equipe))
        alerte.campagne = campagne
        alerte.save(update_fields=["campagne"])
        audit_log(request=request, action_code="CREATION", objet_type="CampagneDisponibilite", objet_id=campagne.id,
                  commentaire="Campagne « Crise à venir » préparée depuis une alerte automatique", institution=alerte.institution)
        return Response({**alerte_en_dict(alerte), "campagne_creee": True}, status=201)
