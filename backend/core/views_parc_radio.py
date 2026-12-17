"""Parc radio et plans de canaux (17/12/2026) : voir core/plan_canaux.py.

Qui gère : le bureau d'une association et ses référents transmissions (désignés par le
bureau), les acteurs institutionnels pour leur propre institution, l'administrateur dans son
périmètre. Les membres voient en lecture les radios de leurs équipes et les plans de leurs
structures (`mes-radios/`).
"""
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import emplacements_plan as ep
from . import plan_canaux as pc
from .audit import audit_log
from .models import AppareilStock, CanalPlan, ContactInstitution, DepotStock, Institution, PlanCanaux, Team, Vehicule
from .permissions import INSTITUTIONAL_TYPES, associations_du_bureau, get_active_environment, get_effective_role


# ══ Droits ═══════════════════════════════════════════════════════════════════

def _referent_de(user):
    return set(ContactInstitution.objects.filter(utilisateur=user, actif=True, referent_transmissions=True,
                                                 institution__actif=True).values_list("institution_id", flat=True))


def institutions_gerees(request):
    """Les institutions dont l'appelant gère le parc radio ; None = toutes (administrateur)."""
    from .perimetre_admin import admin_voit_tout, est_administrateur, institutions_visibles
    if admin_voit_tout(request):
        return None
    ids = set()
    if est_administrateur(request):
        ids |= set(institutions_visibles(request) or [])
    elif get_effective_role(request) in INSTITUTIONAL_TYPES and request.user.institution_id:
        ids.add(request.user.institution_id)
    ids |= set(associations_du_bureau(request.user))
    ids |= _referent_de(request.user)
    return ids


def peut_gerer(request, institution_id):
    gerees = institutions_gerees(request)
    return gerees is None or institution_id in gerees


def peut_designer(request, institution_id):
    """Désigner un référent : le bureau, l'institution elle-même, l'administrateur -- pas un
    référent (il ne se nomme pas des collègues)."""
    from .perimetre_admin import admin_voit_tout, est_administrateur, institutions_visibles
    if admin_voit_tout(request):
        return True
    if est_administrateur(request) and institution_id in set(institutions_visibles(request) or []):
        return True
    if get_effective_role(request) in INSTITUTIONAL_TYPES and request.user.institution_id == institution_id:
        return True
    return institution_id in set(associations_du_bureau(request.user))


def acces_parc_radio(request) -> bool:
    gerees = institutions_gerees(request)
    return gerees is None or bool(gerees)


def _exiger(request, institution_id):
    if not peut_gerer(request, institution_id):
        raise PermissionDenied("Réservé au bureau, aux référents transmissions et à l'institution elle-même.")


def _institution(request, demandee):
    """L'institution demandée si l'appelant la gère, sinon la première qu'il gère."""
    gerees = institutions_gerees(request)
    if demandee:
        inst = Institution.objects.filter(pk=demandee).first() if _uuid(demandee) else None
        if inst is None or not (gerees is None or inst.id in gerees):
            raise PermissionDenied("Vous ne gérez pas le parc radio de cette structure.")
        return inst
    if gerees is None:
        inst = getattr(request.user, "institution", None)
    else:
        propre = request.user.institution_id
        choisie = propre if propre in gerees else (sorted(gerees, key=str)[0] if gerees else None)
        inst = Institution.objects.filter(pk=choisie).first() if choisie else None
    if inst is None:
        raise PermissionDenied("Aucune structure dont vous gérez le parc radio.")
    return inst


def _uuid(texte):
    import uuid
    try:
        uuid.UUID(str(texte))
        return True
    except ValueError:
        return False


def _membre(user, institution_id):
    return ContactInstitution.objects.filter(institution_id=institution_id, utilisateur=user, actif=True).exists()


def _nommer(request):
    from .views import _nommer_pour
    return _nommer_pour(request)


# ══ Présentation ═════════════════════════════════════════════════════════════

GENRES = ("PORTABLE", "MOBILE", "FIXE", "RELAIS", "BATTERIE", "CHARGEUR", "ANTENNE", "ACCESSOIRE")
#: Ceux qui émettent : ils ont un plan de canaux.
GENRES_RADIO = ("PORTABLE", "MOBILE", "FIXE", "RELAIS")

def _canal_en_dict(c):
    donnees = {"famille": c.famille, "frequence": c.frequence}
    numero = pc.canal_pmr446(c.frequence) if c.famille == "PMR446" else pc.canal_cb(c.frequence) if c.famille == "CB" else None
    return {
        "id": str(c.id), "position": c.position, "nom": c.nom, "famille": c.famille, "frequence": f"{c.frequence:.5f}",
        "canal": numero, "duplex": c.duplex, "decalage": f"{c.decalage:.5f}" if c.decalage is not None else None,
        "mode": c.mode, "tonalite_tx": f"{c.tonalite_tx:.1f}" if c.tonalite_tx is not None else None,
        "tonalite_rx": f"{c.tonalite_rx:.1f}" if c.tonalite_rx is not None else None,
        "dcs_tx": c.dcs_tx, "dcs_rx": c.dcs_rx, "dcs_polarite": c.dcs_polarite, "puissance": c.puissance,
        "dmr_couleur": c.dmr_couleur, "dmr_slot": c.dmr_slot, "dmr_groupe": c.dmr_groupe, "commentaire": c.commentaire,
        "licence": c.famille in pc.FAMILLES_LICENCE,
        "avertissements": pc.avertissements_canal({**donnees}),
    }


def _plan_en_dict(plan, detail=False):
    """Le plan, sans aucune clé de canal mesh (voir PlanMeshView pour les clés)."""
    canaux = list(plan.canaux.all())
    radios = list(plan.radios.filter(radio_genre__gt="").exclude(etat="REFORME"))
    d = {
        "id": str(plan.id), "institution": str(plan.institution_id), "institution_nom": plan.institution.nom,
        "nom": plan.nom, "description": plan.description, "version": plan.version, "mesh": plan.mesh or {},
        "actif": plan.actif, "nb_canaux": len(canaux), "nb_radios": len(radios),
        "a_reprogrammer": sum(1 for r in radios if r.plan_programme_version != plan.version),
        "licence": any(c.famille in pc.FAMILLES_LICENCE for c in canaux),
        "date_modification": plan.date_modification,
        "par_defaut": plan.par_defaut, "partage": plan.partage,
        "aligne_sur": _alignement(plan),
        "nb_emplacements_mesh": len(plan.emplacements_mesh.all()),
    }
    if detail:
        d["canaux"] = [_canal_en_dict(c) for c in canaux]
        mesh = ep.masquer(ep.decrire(plan))
        d["emplacements_mesh"] = {"meshtastic": mesh[ep.MESHTASTIC], "meshcore": mesh[ep.MESHCORE]}
    if d["licence"]:
        d["avertissement_licence"] = pc.AVERTISSEMENT_LICENCE
    return d


def _alignement(plan):
    src = plan.aligne_sur
    if src is None:
        return None
    return {"id": str(src.id), "nom": src.nom, "institution_nom": src.institution.nom, "version": src.version,
            "version_copiee": plan.aligne_version, "a_jour": plan.aligne_version == src.version,
            "toujours_partage": src.partage and src.actif}


def _radio_en_dict(r, nommer, gerer=False):
    plan = r.plan_canaux
    a_jour = None if plan is None else (r.plan_programme_version == plan.version)
    return {
        "id": str(r.id), "institution": str(r.institution_id), "institution_nom": r.institution.nom,
        "designation": r.designation, "numero": r.numero, "etat": r.etat, "etat_libelle": r.get_etat_display(),
        "radio_genre": r.radio_genre, "radio_genre_libelle": r.get_radio_genre_display(), "radio_familles": r.radio_familles or [],
        "marque": r.marque, "modele": r.modele, "indicatif": r.indicatif, "dmr_id": r.dmr_id,
        "depot": str(r.depot_id) if r.depot_id else None, "depot_nom": r.depot.nom if r.depot_id else "",
        "equipe": str(r.equipe_id) if r.equipe_id else None, "equipe_nom": r.equipe.name if r.equipe_id else "",
        "vehicule": str(r.vehicule_id) if r.vehicule_id else None, "vehicule_nom": r.vehicule.indicatif if r.vehicule_id else "",
        "detenteur": str(r.detenteur_id) if r.detenteur_id else None, "detenteur_nom": nommer(r.detenteur) if r.detenteur_id else "",
        "plan_canaux": str(plan.id) if plan else None, "plan_nom": plan.nom if plan else "",
        "plan_version": plan.version if plan else None, "plan_programme_version": r.plan_programme_version,
        "plan_programme_le": r.plan_programme_le, "a_jour": a_jour,
        "licence": any(f in pc.FAMILLES_LICENCE for f in (r.radio_familles or [])),
        "commentaire": r.commentaire if gerer else "",
        "date_acquisition": r.date_acquisition, "controle_prochain_le": r.controle_prochain_le,
        "peut_programmer": gerer, "lot": r.lot, "est_radio": r.radio_genre in GENRES_RADIO,
        "en_sortie": _en_sortie(r),
    }


def _en_sortie(appareil):
    from . import sorties_materiel as sm
    ligne = getattr(appareil, "_ligne_ouverte", "?")
    if ligne == "?":
        ligne = sm.ligne_ouverte(appareil)
    if ligne is None:
        return None
    s = ligne.sortie
    return {"ligne": str(ligne.id), "sortie": str(s.id), "reference": s.reference, "destinataire": sm.destinataire(s),
            "depuis": s.cree_le, "retour_prevu": s.retour_prevu, "manquant": ligne.etat_retour == "MANQUANT",
            "en_retard": bool(s.retour_prevu and s.retour_prevu < timezone.now()),
            "manifestation": str(s.manifestation_id) if s.manifestation_id else None}


def _avec_sorties(radios):
    """Pose la sortie en cours sur chaque appareil, en une requête."""
    from . import sorties_materiel as sm
    radios = list(radios)
    ouvertes = {l.appareil_id: l for l in sm.lignes_ouvertes().filter(appareil__in=radios)
                .select_related("sortie__equipe", "sortie__poste")}
    for r in radios:
        r._ligne_ouverte = ouvertes.get(r.id)
    return radios


def _radios(env):
    return (AppareilStock.objects.filter(environment=env).exclude(radio_genre="")
            .select_related("institution", "depot", "equipe", "vehicule", "detenteur", "plan_canaux"))


# ══ Écritures ════════════════════════════════════════════════════════════════

def _remplir_radio(request, radio, d, institution):
    env = get_active_environment(request)
    if "designation" in d or radio._state.adding:
        radio.designation = str(d.get("designation") or "").strip()[:200]
        if not radio.designation:
            raise ValidationError({"detail": "Donnez un nom à la radio (« Portable n° 3 », « Base du local »)."})
    if "radio_genre" in d or radio._state.adding:
        genre = str(d.get("radio_genre") or "PORTABLE").upper()
        if genre not in GENRES:
            raise ValidationError({"detail": "Genre inconnu."})
        radio.radio_genre = genre
    if "radio_familles" in d:
        familles = [str(f).upper() for f in (d.get("radio_familles") or [])]
        inconnues = [f for f in familles if f not in pc.FAMILLES_RADIO]
        if inconnues:
            raise ValidationError({"detail": f"Famille inconnue : {', '.join(inconnues)}."})
        radio.radio_familles = list(dict.fromkeys(familles))
    for champ, maxi in (("numero", 100), ("marque", 80), ("modele", 80), ("indicatif", 40), ("lot", 80)):
        if champ in d:
            setattr(radio, champ, str(d.get(champ) or "").strip()[:maxi])
    if "commentaire" in d:
        radio.commentaire = str(d.get("commentaire") or "")
    if "etat" in d:
        if d["etat"] not in ("EN_SERVICE", "EN_PANNE", "REFORME"):
            raise ValidationError({"detail": "État inconnu."})
        radio.etat = d["etat"]
    if "dmr_id" in d:
        try:
            radio.dmr_id = int(d["dmr_id"]) if d["dmr_id"] not in (None, "") else None
        except (TypeError, ValueError):
            raise ValidationError({"detail": "Identifiant DMR : un nombre."})
        if radio.dmr_id is not None and not (1 <= radio.dmr_id <= 16776415):
            raise ValidationError({"detail": "Identifiant DMR hors limites."})
    if "date_acquisition" in d:
        from . import stocks
        radio.date_acquisition = stocks._date(d["date_acquisition"]) if d["date_acquisition"] else None

    def lien(cle, modele, filtre):
        if cle not in d:
            return
        valeur = d.get(cle)
        if valeur in (None, ""):
            setattr(radio, cle, None)
            return
        objet = modele.objects.filter(pk=valeur, **filtre).first() if _uuid(valeur) else None
        if objet is None:
            raise ValidationError({"detail": {"depot": "Local introuvable dans cette structure.",
                                              "equipe": "Équipe introuvable dans cette structure.",
                                              "vehicule": "Véhicule introuvable dans cette structure.",
                                              "plan_canaux": "Plan de canaux introuvable dans cette structure."}[cle]})
        setattr(radio, cle, objet)

    lien("depot", DepotStock, {"institution": institution, "environment": env})
    lien("equipe", Team, {"institution": institution, "environment": env})
    lien("vehicule", Vehicule, {"institution": institution, "environment": env})
    lien("plan_canaux", PlanCanaux, {"institution": institution, "environment": env})
    if "detenteur" in d:
        valeur = d.get("detenteur")
        if valeur in (None, ""):
            radio.detenteur = None
        else:
            contact = ContactInstitution.objects.filter(institution=institution, actif=True, utilisateur_id=valeur).select_related(
                "utilisateur").first() if _uuid(valeur) else None
            if contact is None:
                raise ValidationError({"detail": "Le détenteur doit être un membre actif de la structure."})
            radio.detenteur = contact.utilisateur
    if "plan_canaux" in d and radio.plan_canaux_id is None:
        radio.plan_programme_version = None


def _canaux_propres(liste):
    """Valide une liste complète de canaux ; rend [(position, canal)] ou lève avec le numéro de ligne."""
    propres, positions = [], set()
    for i, brut in enumerate(liste or [], start=1):
        try:
            canal = pc.valider_canal(brut)
            position = int(brut.get("position") or i)
        except (pc.ErreurCanal, ValueError) as e:
            raise ValidationError({"detail": f"Canal {brut.get('position') or i} : {e}"})
        if not (1 <= position <= 999):
            raise ValidationError({"detail": f"Canal {position} : mémoire de 1 à 999."})
        if position in positions:
            raise ValidationError({"detail": f"Deux canaux à la mémoire {position}."})
        positions.add(position)
        propres.append((position, canal))
    return propres


def _ecrire_canaux(plan, propres):
    plan.canaux.all().delete()
    CanalPlan.objects.bulk_create([CanalPlan(plan=plan, position=p, **c) for p, c in propres])


# ══ Vues ═════════════════════════════════════════════════════════════════════

class ParcRadioView(APIView):
    """GET ?institution= : tout ce qu'il faut à la page Parc radio d'une structure."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        institution = _institution(request, request.query_params.get("institution"))
        env = get_active_environment(request)
        ep.plan_par_defaut(institution, env)
        nommer = _nommer(request)
        gerees = institutions_gerees(request)
        choix = Institution.objects.filter(actif=True, **({} if gerees is None else {"id__in": gerees})).order_by("nom")
        if gerees is None:
            choix = choix.filter(id=institution.id)
        contacts = (ContactInstitution.objects.filter(institution=institution, actif=True)
                    .select_related("utilisateur"))
        return Response({
            "institution": {"id": str(institution.id), "nom": institution.nom, "peut_designer": peut_designer(request, institution.id)},
            "institutions": [{"id": str(i.id), "nom": i.nom} for i in choix],
            "radios": [_radio_en_dict(r, nommer, True) for r in _avec_sorties(_radios(env).filter(institution=institution))],
            "plans": [_plan_en_dict(p) for p in PlanCanaux.objects.filter(institution=institution, environment=env)
                      .select_related("institution", "aligne_sur__institution").prefetch_related("canaux", "radios", "emplacements_mesh")],
            "equipes": [{"id": str(t.id), "nom": t.name} for t in Team.objects.filter(institution=institution, environment=env, actif=True).order_by("name")],
            "vehicules": [{"id": str(v.id), "nom": v.indicatif} for v in Vehicule.objects.filter(institution=institution, environment=env, actif=True)],
            "depots": [{"id": str(dp.id), "nom": dp.nom} for dp in DepotStock.objects.filter(institution=institution, environment=env, actif=True)],
            "membres": sorted(({"contact": str(c.id), "utilisateur": str(c.utilisateur_id), "nom": nommer(c.utilisateur),
                                "referent": c.referent_transmissions, "bureau": c.membre_bureau} for c in contacts),
                              key=lambda m: m["nom"].lower()),
            "familles": list(pc.FAMILLES_RADIO),
            "avertissement_licence": pc.AVERTISSEMENT_LICENCE,
            "canaux_structure": {cle: [{"id": str(c.pk), "nom": c.nom, "ouvert": ep.re_.est_ouvert(c)}
                                       for c in ep.re_.canaux_de_la_structure(institution, protocole)]
                                 for cle, protocole in ep.CLES_PROTOCOLE.items()},
        })


class RadiosView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        institution = _institution(request, request.data.get("institution"))
        try:
            nombre = int(request.data.get("nombre") or 1)
        except (TypeError, ValueError):
            nombre = 0
        if not (1 <= nombre <= 50):
            raise ValidationError({"detail": "Nombre d'exemplaires : de 1 à 50."})
        crees = []
        with transaction.atomic():
            for i in range(1, nombre + 1):
                radio = AppareilStock(institution=institution, environment=get_active_environment(request))
                _remplir_radio(request, radio, request.data, institution)
                if nombre > 1:
                    # Plusieurs exemplaires identiques (20 batteries) : numérotés à la suite.
                    radio.designation = f"{radio.designation} n° {i}"[:200]
                    radio.numero = ""
                radio.save()
                crees.append(radio)
        audit_log(request=request, action_code="CREATION", objet_type="AppareilStock", objet_id=crees[0].id,
                  commentaire=f"Parc radio : {crees[0].designation}" + (f" et {nombre - 1} autres" if nombre > 1 else ""))
        nommer = _nommer(request)
        donnees = [_radio_en_dict(_radios(r.environment).get(pk=r.pk), nommer, True) for r in crees]
        return Response(donnees[0] if nombre == 1 else donnees, status=status.HTTP_201_CREATED)


class RadioView(APIView):
    permission_classes = [IsAuthenticated]

    def _radio(self, request, rid):
        radio = get_object_or_404(_radios(get_active_environment(request)), pk=rid)
        _exiger(request, radio.institution_id)
        return radio

    def get(self, request, rid):
        """La fiche, ouverte aussi par le QR collé sur le matériel : les membres de la structure
        la lisent (et peuvent signaler une panne), les gérants y agissent."""
        radio = get_object_or_404(_radios(get_active_environment(request)), pk=rid)
        gerer = peut_gerer(request, radio.institution_id)
        if not gerer and not _membre(request.user, radio.institution_id):
            raise PermissionDenied("Ce matériel appartient à une structure dont vous n'êtes pas membre.")
        from . import sorties_materiel as sm
        d = _radio_en_dict(radio, _nommer(request), gerer)
        d["historique"] = [
            {"date": l.sortie.cree_le, "texte": f"Sorti ({l.sortie.reference}) vers {sm.destinataire(l.sortie)}"
                                                + (f", rentré {l.etat_retour.lower()} ({l.retour.reference})" if l.retour_id else
                                                   ", manquant" if l.etat_retour == "MANQUANT" else ", dehors")}
            for l in radio.sorties.select_related("sortie__equipe", "sortie__poste", "retour").order_by("-sortie__cree_le")[:20]
        ] + [{"date": c.date, "texte": ("Contrôle conforme" if c.conforme else "À reprendre") + (f" : {c.commentaire}" if c.commentaire else "")}
             for c in radio.controles.all()[:20]]
        if radio.plan_programme_le:
            d["historique"].append({"date": radio.plan_programme_le,
                                    "texte": f"Programmée ({radio.plan_canaux.nom if radio.plan_canaux else 'plan'} v{radio.plan_programme_version})"})
        d["historique"].sort(key=lambda h: str(h["date"]), reverse=True)
        return Response(d)

    def patch(self, request, rid):
        radio = self._radio(request, rid)
        _remplir_radio(request, radio, request.data, radio.institution)
        radio.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="AppareilStock", objet_id=radio.id,
                  commentaire=f"Radio modifiée : {radio.designation}")
        return Response(_radio_en_dict(_radios(radio.environment).get(pk=radio.pk), _nommer(request), True))

    def delete(self, request, rid):
        radio = self._radio(request, rid)
        if radio.mobilisations.exists():
            raise ValidationError({"detail": "Cette radio est partie en mobilisation : passez-la « Réformé » plutôt que de la supprimer."})
        audit_log(request=request, action_code="SUPPRESSION", objet_type="AppareilStock", objet_id=radio.id,
                  commentaire=f"Radio retirée du parc : {radio.designation}")
        radio.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class RadioProgrammeeView(APIView):
    """POST : la radio vient d'être programmée avec la version en cours de son plan."""
    permission_classes = [IsAuthenticated]

    def post(self, request, rid):
        radio = get_object_or_404(_radios(get_active_environment(request)), pk=rid)
        gerer = peut_gerer(request, radio.institution_id)
        # Le détenteur aussi (17/12/2026) : l'application vient d'écrire le plan sur sa radio.
        if not gerer and not _detient(request.user, radio):
            raise PermissionDenied("Réservé à qui gère le parc ou détient cette radio.")
        if radio.plan_canaux is None:
            # Sans plan désigné, la radio suit le plan de la structure.
            radio.plan_canaux = ep.plan_par_defaut(radio.institution, radio.environment, creer=False)
        if radio.plan_canaux is None:
            raise ValidationError({"detail": "Choisissez d'abord le plan de canaux de cette radio."})
        radio.plan_programme_version = radio.plan_canaux.version
        radio.plan_programme_le = timezone.now()
        radio.plan_programme_par = request.user
        radio.save(update_fields=["plan_canaux", "plan_programme_version", "plan_programme_le", "plan_programme_par"])
        audit_log(request=request, action_code="MODIFICATION", objet_type="AppareilStock", objet_id=radio.id,
                  commentaire=f"Radio programmée : {radio.designation}, {radio.plan_canaux.nom} v{radio.plan_canaux.version}")
        return Response(_radio_en_dict(radio, _nommer(request), gerer))


def _ecrire_emplacements(plan, saisis):
    """{meshtastic: [...], meshcore: [...]} → enregistré ; vrai si quelque chose a changé."""
    saisis = saisis or {}
    if not isinstance(saisis, dict):
        raise ValidationError({"detail": "Emplacements mesh illisibles."})
    autorisees = [plan.institution] + ([plan.aligne_sur.institution] if plan.aligne_sur_id else [])
    change = False
    for cle_p, protocole in ep.CLES_PROTOCOLE.items():
        if cle_p not in saisis:
            continue
        try:
            propres = ep.valider(protocole, saisis[cle_p], institutions_canaux=autorisees,
                                 anciennes=ep.anciennes_cles(plan, protocole))
        except pc.ErreurCanal as e:
            raise ValidationError({"detail": str(e)})
        avant = ep.signature(plan, protocole)
        ep.ecrire(plan, protocole, propres)
        change = change or ep.signature(plan, protocole) != avant
    return change


class PlansView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        institution = _institution(request, request.data.get("institution"))
        env = get_active_environment(request)
        nom = str(request.data.get("nom") or "").strip()[:120]
        if not nom:
            raise ValidationError({"detail": "Donnez un nom au plan (« Plan départemental », « Course du 12 mai »)."})
        if PlanCanaux.objects.filter(institution=institution, environment=env, nom__iexact=nom).exists():
            raise ValidationError({"detail": "Un plan porte déjà ce nom."})
        try:
            mesh = pc.valider_mesh(request.data.get("mesh"))
        except pc.ErreurCanal as e:
            raise ValidationError({"detail": str(e)})
        propres = _canaux_propres(request.data.get("canaux"))
        with transaction.atomic():
            plan = PlanCanaux.objects.create(institution=institution, environment=env, nom=nom, mesh=mesh,
                                             description=str(request.data.get("description") or ""))
            _ecrire_canaux(plan, propres)
            if request.data.get("emplacements_mesh"):
                _ecrire_emplacements(plan, request.data.get("emplacements_mesh"))
        audit_log(request=request, action_code="CREATION", objet_type="PlanCanaux", objet_id=plan.id,
                  commentaire=f"Plan de canaux créé : {plan.nom}")
        return Response(_plan_en_dict(plan, detail=True), status=status.HTTP_201_CREATED)


class PlanView(APIView):
    permission_classes = [IsAuthenticated]

    def _plan(self, request, pid, gerer=True):
        plan = get_object_or_404(PlanCanaux.objects.select_related("institution"), pk=pid, environment=get_active_environment(request))
        if gerer:
            _exiger(request, plan.institution_id)
        elif not (peut_gerer(request, plan.institution_id) or ContactInstitution.objects.filter(
                institution_id=plan.institution_id, utilisateur=request.user, actif=True).exists()):
            raise PermissionDenied("Plan réservé aux membres de la structure.")
        return plan

    def get(self, request, pid):
        return Response(_plan_en_dict(self._plan(request, pid, gerer=False), detail=True))

    def patch(self, request, pid):
        plan = self._plan(request, pid)
        d = request.data
        change = False
        if "nom" in d:
            nom = str(d.get("nom") or "").strip()[:120]
            if not nom:
                raise ValidationError({"detail": "Le plan doit garder un nom."})
            if PlanCanaux.objects.filter(institution=plan.institution, environment=plan.environment,
                                         nom__iexact=nom).exclude(pk=plan.pk).exists():
                raise ValidationError({"detail": "Un plan porte déjà ce nom."})
            plan.nom = nom
        if "description" in d:
            plan.description = str(d.get("description") or "")
        if "actif" in d:
            if plan.par_defaut and not d["actif"]:
                raise ValidationError({"detail": "Le plan de la structure reste actif (choisissez-en un autre par défaut d'abord)."})
            plan.actif = bool(d["actif"])
        if "partage" in d:
            plan.partage = bool(d["partage"])
        if d.get("par_defaut") and not plan.par_defaut:
            PlanCanaux.objects.filter(institution=plan.institution, environment=plan.environment, par_defaut=True).update(par_defaut=False)
            plan.par_defaut, plan.actif = True, True
        if "mesh" in d:
            try:
                mesh = pc.valider_mesh(d.get("mesh"))
            except pc.ErreurCanal as e:
                raise ValidationError({"detail": str(e)})
            change = change or mesh != (plan.mesh or {})
            plan.mesh = mesh
        with transaction.atomic():
            if "canaux" in d:
                propres = _canaux_propres(d.get("canaux"))
                avant = [(c.position, pc.valider_canal(_canal_en_dict(c) | {"frequence": c.frequence})) for c in plan.canaux.all()]
                if sorted(avant, key=lambda x: x[0]) != sorted(propres, key=lambda x: x[0]):
                    _ecrire_canaux(plan, propres)
                    change = True
            if "emplacements_mesh" in d:
                change = _ecrire_emplacements(plan, d.get("emplacements_mesh")) or change
            if change:
                plan.version += 1
            plan.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="PlanCanaux", objet_id=plan.id,
                  commentaire=f"Plan de canaux modifié : {plan.nom}" + (f", version {plan.version}" if change else ""))
        return Response(_plan_en_dict(plan, detail=True))

    def delete(self, request, pid):
        plan = self._plan(request, pid)
        if plan.par_defaut:
            raise ValidationError({"detail": "Le plan de la structure ne se supprime pas (choisissez-en un autre par défaut d'abord)."})
        audit_log(request=request, action_code="SUPPRESSION", objet_type="PlanCanaux", objet_id=plan.id,
                  commentaire=f"Plan de canaux supprimé : {plan.nom}")
        plan.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PlanChirpView(APIView):
    """GET : le plan en fichier CHIRP. POST {contenu, mode: ajouter|remplacer} : import."""
    permission_classes = [IsAuthenticated]

    def get(self, request, pid):
        plan = PlanView()._plan(request, pid, gerer=False)
        reponse = HttpResponse(pc.exporter_chirp(plan), content_type="text/csv; charset=utf-8")
        nom = "".join(ch if ch.isalnum() else "-" for ch in plan.nom).strip("-")[:60] or "plan"
        reponse["Content-Disposition"] = f'attachment; filename="{nom}-v{plan.version}-chirp.csv"'
        return reponse

    def post(self, request, pid):
        plan = PlanView()._plan(request, pid)
        contenu = request.data.get("contenu")
        fichier = request.FILES.get("fichier")
        if fichier is not None:
            contenu = fichier.read(2_000_000).decode("utf-8", errors="replace")
        if not contenu:
            raise ValidationError({"detail": "Fichier CHIRP vide."})
        try:
            bons, erreurs = pc.lire_chirp(str(contenu))
        except pc.ErreurCanal as e:
            raise ValidationError({"detail": str(e)})
        remplacer = request.data.get("mode") == "remplacer"
        existants = [] if remplacer else [(c.position, pc.valider_canal(_canal_en_dict(c) | {"frequence": c.frequence}))
                                          for c in plan.canaux.all()]
        pris = {p for p, _ in existants}
        suivante = max(pris, default=0)
        ajoutes = []
        for position, canal in bons:
            if position < 1 or position in pris or position > 999:
                suivante += 1
                while suivante in pris:
                    suivante += 1
                position = suivante
            if position > 999:
                erreurs.append((0, "Plus de 999 mémoires : la suite n'est pas importée."))
                break
            pris.add(position)
            suivante = max(suivante, position)
            ajoutes.append((position, canal))
        if ajoutes or remplacer:
            with transaction.atomic():
                _ecrire_canaux(plan, existants + ajoutes)
                plan.version += 1
                plan.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="PlanCanaux", objet_id=plan.id,
                  commentaire=f"Import CHIRP : {len(ajoutes)} canaux, {len(erreurs)} refusés")
        return Response({"plan": _plan_en_dict(plan, detail=True), "importes": len(ajoutes),
                         "erreurs": [{"ligne": n, "message": m} for n, m in erreurs]})


class ReferentTransmissionsView(APIView):
    """POST {contact, referent} : le bureau désigne (ou retire) un référent transmissions."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        contact = get_object_or_404(ContactInstitution.objects.select_related("institution"),
                                    pk=request.data.get("contact") if _uuid(request.data.get("contact")) else None)
        if not peut_designer(request, contact.institution_id):
            raise PermissionDenied("Seul le bureau désigne les référents transmissions.")
        contact.referent_transmissions = bool(request.data.get("referent"))
        contact.save(update_fields=["referent_transmissions"])
        audit_log(request=request, action_code="MODIFICATION", objet_type="ContactInstitution", objet_id=contact.id,
                  commentaire="Référent transmissions " + ("désigné" if contact.referent_transmissions else "retiré"))
        return Response({"contact": str(contact.id), "referent": contact.referent_transmissions})


class MesRadiosView(APIView):
    """GET : mes radios (celles que je détiens et celles de mes équipes) et les plans de canaux
    de mes structures, en lecture ; pour le terrain, l'application et le pilotage."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from django.db.models import Q
        env = get_active_environment(request)
        nommer = _nommer(request)
        mes_structures = set(ContactInstitution.objects.filter(utilisateur=request.user, actif=True)
                             .values_list("institution_id", flat=True))
        radios = list(_radios(env).filter(Q(detenteur=request.user) | Q(equipe__members=request.user))
                      .exclude(etat="REFORME").distinct())
        plans_ids = {r.plan_canaux_id for r in radios if r.plan_canaux_id}
        plans = (PlanCanaux.objects.filter(environment=env, actif=True)
                 .filter(Q(id__in=plans_ids) | Q(institution_id__in=mes_structures))
                 .select_related("institution", "aligne_sur__institution").prefetch_related("canaux", "radios", "emplacements_mesh")
                 .order_by("institution__nom", "nom"))
        plans = [_plan_en_dict(p, detail=True) for p in plans]
        return Response({
            "radios": [_radio_en_dict(r, nommer, peut_gerer(request, r.institution_id)) for r in radios],
            "plans": plans,
            "avertissement_licence": pc.AVERTISSEMENT_LICENCE if any(p["licence"] for p in plans) else "",
        })


class RadioPanneView(APIView):
    """POST {commentaire} : un membre signale une panne ; le matériel passe « en panne »."""
    permission_classes = [IsAuthenticated]

    def post(self, request, rid):
        from .models import ControleAppareilStock
        radio = get_object_or_404(_radios(get_active_environment(request)), pk=rid)
        if not (peut_gerer(request, radio.institution_id) or _membre(request.user, radio.institution_id)):
            raise PermissionDenied("Ce matériel appartient à une structure dont vous n'êtes pas membre.")
        commentaire = str(request.data.get("commentaire") or "").strip()[:500]
        if not commentaire:
            raise ValidationError({"detail": "Dites ce qui ne va pas (« ne s'allume plus », « antenne cassée »)."})
        radio.etat = "EN_PANNE"
        radio.save(update_fields=["etat"])
        ControleAppareilStock.objects.create(appareil=radio, date=timezone.localdate(), conforme=False, auteur=request.user,
                                             commentaire=f"Panne signalée : {commentaire}")
        audit_log(request=request, action_code="MODIFICATION", objet_type="AppareilStock", objet_id=radio.id,
                  commentaire=f"Panne signalée : {radio.designation}")
        return Response(_radio_en_dict(radio, _nommer(request), peut_gerer(request, radio.institution_id)))


class RadioEtiquetteView(APIView):
    """GET : le QR code à coller sur le matériel ; il ouvre sa fiche sur /terrain."""
    permission_classes = [IsAuthenticated]

    def get(self, request, rid):
        from .attestation_mobilisation import generer_qr_image
        radio = get_object_or_404(_radios(get_active_environment(request)), pk=rid)
        _exiger(request, radio.institution_id)
        url = request.build_absolute_uri(f"/terrain/materiel-radio/{radio.id}")
        reponse = HttpResponse(generer_qr_image(url).getvalue(), content_type="image/png")
        reponse["Content-Disposition"] = f'inline; filename="qr-{radio.id}.png"'
        return reponse


# ══ Sorties et retours ═══════════════════════════════════════════════════════

def _signature_en_dict(sig, nommer):
    return {"role": sig.role, "nom": sig.nom, "image": sig.image, "signe_le": sig.signe_le}


def _sortie_en_dict(s, nommer, images=False):
    from . import sorties_materiel as sm
    lignes = list(s.lignes.all())
    signatures = {sig.role: sig for sig in s.signatures.all()}
    return {
        "id": str(s.id), "reference": s.reference, "destinataire": sm.destinataire(s),
        "equipe": str(s.equipe_id) if s.equipe_id else None, "poste": str(s.poste_id) if s.poste_id else None,
        "nom": s.destinataire, "manifestation": str(s.manifestation_id) if s.manifestation_id else None,
        "manifestation_titre": s.manifestation.titre if s.manifestation_id else "", "evenement": s.evenement,
        "retour_prevu": s.retour_prevu, "notes": s.notes, "cree_le": s.cree_le, "cree_par": nommer(s.cree_par) if s.cree_par_id else "",
        "en_retard": bool(s.retour_prevu and s.retour_prevu < timezone.now() and any(l.rendu_le is None for l in lignes)),
        "lignes": [{"id": str(l.id), "appareil": str(l.appareil_id), "designation": l.appareil.designation,
                    "genre": l.appareil.get_radio_genre_display(), "indicatif": l.appareil.indicatif, "lot": l.appareil.lot,
                    "rendu_le": l.rendu_le, "etat_retour": l.etat_retour,
                    "retour": l.retour.reference if l.retour_id else None, "retour_id": str(l.retour_id) if l.retour_id else None}
                   for l in lignes],
        "signatures": {role: (_signature_en_dict(sig, nommer) if images else {"nom": sig.nom, "signe_le": sig.signe_le})
                       for role, sig in signatures.items()},
        "a_signer": [r for r in ("REMET", "RECOIT") if r not in signatures],
    }


def _retour_en_dict(r, nommer, images=False):
    signatures = {sig.role: sig for sig in r.signatures.all()}
    return {
        "id": str(r.id), "reference": r.reference, "bilan": r.bilan, "notes": r.notes, "cree_le": r.cree_le,
        "cree_par": nommer(r.cree_par) if r.cree_par_id else "",
        "lignes": [{"designation": l.appareil.designation, "etat_retour": l.etat_retour, "sortie": l.sortie.reference,
                    "destinataire": __import__("core.sorties_materiel", fromlist=["x"]).destinataire(l.sortie)}
                   for l in r.lignes.select_related("appareil", "sortie__equipe", "sortie__poste")],
        "signatures": {role: (_signature_en_dict(sig, nommer) if images else {"nom": sig.nom, "signe_le": sig.signe_le})
                       for role, sig in signatures.items()},
        "a_signer": [x for x in ("REND", "CONTROLE") if x not in signatures],
    }


def _sorties_qs(env):
    from .models import SortieMateriel
    return (SortieMateriel.objects.filter(environment=env)
            .select_related("equipe", "poste", "manifestation", "cree_par")
            .prefetch_related("lignes__appareil", "lignes__retour", "signatures"))


class SortiesView(APIView):
    """GET ?institution=&manifestation= : le tableau du jour J (dehors, au local, indisponible, bons
    à signer). POST : une sortie."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from django.db.models import Q
        from .models import Manifestation, RetourMateriel
        institution = _institution(request, request.query_params.get("institution"))
        env = get_active_environment(request)
        nommer = _nommer(request)
        sorties = _sorties_qs(env).filter(institution=institution)
        manif = request.query_params.get("manifestation")
        if manif and _uuid(manif):
            sorties = sorties.filter(manifestation_id=manif)
        ouvertes = [s for s in sorties.filter(lignes__rendu_le__isnull=True).distinct()]
        recentes = list(sorties.filter(~Q(id__in=[s.id for s in ouvertes]))[:20])
        materiel = list(_radios(env).filter(institution=institution).exclude(etat="REFORME"))
        dehors = {str(l["appareil"]) for s in ouvertes for l in _sortie_en_dict(s, nommer)["lignes"] if not l["rendu_le"]}
        retours = (RetourMateriel.objects.filter(institution=institution, environment=env)
                   .prefetch_related("signatures", "lignes__appareil", "lignes__sortie__equipe", "lignes__sortie__poste")[:20])
        manifestations = (Manifestation.objects.filter(institution=institution, environment=env, statut__in=["BROUILLON", "PUBLIEE"])
                          .prefetch_related("postes").order_by("debut"))
        return Response({
            "institution": {"id": str(institution.id), "nom": institution.nom},
            "dehors": [_sortie_en_dict(s, nommer) for s in ouvertes],
            "recentes": [_sortie_en_dict(s, nommer) for s in recentes],
            "retours": [_retour_en_dict(r, nommer) for r in retours],
            "au_local": [{"id": str(a.id), "designation": a.designation, "genre": a.get_radio_genre_display(), "lot": a.lot,
                          "indicatif": a.indicatif} for a in materiel if a.etat == "EN_SERVICE" and str(a.id) not in dehors],
            "indisponible": [{"id": str(a.id), "designation": a.designation, "etat": a.get_etat_display()}
                             for a in materiel if a.etat != "EN_SERVICE" and str(a.id) not in dehors],
            "equipes": [{"id": str(t.id), "nom": t.name} for t in Team.objects.filter(institution=institution, environment=env, actif=True).order_by("name")],
            "manifestations": [{"id": str(m.id), "titre": m.titre, "debut": m.debut,
                                "postes": [{"id": str(p.id), "intitule": p.intitule} for p in m.postes.all()]} for m in manifestations],
        })

    def post(self, request):
        from . import sorties_materiel as sm
        from .models import Manifestation, PosteManifestation
        institution = _institution(request, request.data.get("institution"))
        env = get_active_environment(request)
        ids = [i for i in (request.data.get("appareils") or []) if _uuid(i)]
        appareils = list(AppareilStock.objects.filter(pk__in=ids, environment=env))
        if len(appareils) != len(set(ids)):
            raise ValidationError({"detail": "Matériel introuvable."})
        manifestation = poste = equipe = None
        if request.data.get("manifestation"):
            manifestation = Manifestation.objects.filter(pk=request.data["manifestation"], institution=institution, environment=env).first() \
                if _uuid(request.data["manifestation"]) else None
            if manifestation is None:
                raise ValidationError({"detail": "Manifestation introuvable dans cette structure."})
        if request.data.get("poste"):
            poste = PosteManifestation.objects.filter(pk=request.data["poste"], manifestation__institution=institution).first() \
                if _uuid(request.data["poste"]) else None
            if poste is None:
                raise ValidationError({"detail": "Poste introuvable."})
            manifestation = manifestation or poste.manifestation
        if request.data.get("equipe"):
            equipe = Team.objects.filter(pk=request.data["equipe"], institution=institution, environment=env).first() \
                if _uuid(request.data["equipe"]) else None
            if equipe is None:
                raise ValidationError({"detail": "Équipe introuvable dans cette structure."})
        retour_prevu = None
        if request.data.get("retour_prevu"):
            from django.utils.dateparse import parse_datetime
            retour_prevu = parse_datetime(str(request.data["retour_prevu"]))
            if retour_prevu is None:
                raise ValidationError({"detail": "Date de retour prévue invalide."})
            if timezone.is_naive(retour_prevu):
                retour_prevu = timezone.make_aware(retour_prevu)
        try:
            sortie = sm.sortir(institution, env, appareils, request.user, manifestation=manifestation, poste=poste,
                               equipe=equipe, nom=str(request.data.get("nom") or ""), evenement=str(request.data.get("evenement") or ""),
                               retour_prevu=retour_prevu, notes=str(request.data.get("notes") or ""))
        except sm.ErreurSortie as e:
            raise ValidationError({"detail": str(e)})
        audit_log(request=request, action_code="CREATION", objet_type="SortieMateriel", objet_id=sortie.id,
                  commentaire=f"Sortie {sortie.reference} : {len(appareils)} matériel(s) vers {sm.destinataire(sortie)}")
        return Response(_sortie_en_dict(_sorties_qs(env).get(pk=sortie.pk), _nommer(request)), status=status.HTTP_201_CREATED)


class RetoursView(APIView):
    """POST {institution, lignes: [id] | appareils: [id] | sortie: id (tout rentrer), etats: {ligne: RENDU|HS|MANQUANT}, notes}."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from . import sorties_materiel as sm
        from .models import RetourMateriel
        institution = _institution(request, request.data.get("institution"))
        env = get_active_environment(request)
        lignes = sm.lignes_ouvertes().filter(sortie__institution=institution, sortie__environment=env).select_related(
            "sortie", "appareil")
        if request.data.get("sortie"):
            lignes = lignes.filter(sortie_id=request.data["sortie"]) if _uuid(request.data["sortie"]) else lignes.none()
        elif request.data.get("equipe"):
            lignes = lignes.filter(sortie__equipe_id=request.data["equipe"]) if _uuid(request.data["equipe"]) else lignes.none()
        else:
            ids_l = [i for i in (request.data.get("lignes") or []) if _uuid(i)]
            ids_a = [i for i in (request.data.get("appareils") or []) if _uuid(i)]
            lignes = lignes.filter(pk__in=ids_l) | lignes.filter(appareil_id__in=ids_a)
        try:
            retour = sm.rentrer(institution, env, list(lignes), request.user,
                                etats={str(k): str(v).upper() for k, v in (request.data.get("etats") or {}).items()},
                                notes=str(request.data.get("notes") or ""))
        except sm.ErreurSortie as e:
            raise ValidationError({"detail": str(e)})
        audit_log(request=request, action_code="MODIFICATION", objet_type="RetourMateriel", objet_id=retour.id,
                  commentaire=f"Retour {retour.reference} ({retour.bilan})")
        return Response(_retour_en_dict(RetourMateriel.objects.get(pk=retour.pk), _nommer(request)), status=status.HTTP_201_CREATED)


class BonView(APIView):
    """GET : un bon de sortie ou de retour, signatures comprises, pour l'imprimer.
    POST {role, nom, image} : une signature à l'écran."""
    permission_classes = [IsAuthenticated]

    def _bon(self, request, nature, bid):
        from .models import RetourMateriel
        env = get_active_environment(request)
        if nature == "sortie":
            bon = get_object_or_404(_sorties_qs(env), pk=bid)
        elif nature == "retour":
            bon = get_object_or_404(RetourMateriel.objects.filter(environment=env).prefetch_related("signatures"), pk=bid)
        else:
            raise ValidationError({"detail": "Bon inconnu."})
        _exiger(request, bon.institution_id)
        return bon

    def get(self, request, nature, bid):
        bon = self._bon(request, nature, bid)
        nommer = _nommer(request)
        d = _sortie_en_dict(bon, nommer, images=True) if nature == "sortie" else _retour_en_dict(bon, nommer, images=True)
        d["institution_nom"] = bon.institution.nom
        d["nature"] = nature
        return Response(d)

    def post(self, request, nature, bid):
        from . import sorties_materiel as sm
        bon = self._bon(request, nature, bid)
        try:
            sm.signer(bon, str(request.data.get("role") or "").upper(), request.data.get("nom"), str(request.data.get("image") or ""),
                      request.user)
        except sm.ErreurSortie as e:
            raise ValidationError({"detail": str(e)})
        audit_log(request=request, action_code="MODIFICATION", objet_type="SortieMateriel" if nature == "sortie" else "RetourMateriel",
                  objet_id=bon.id, commentaire=f"Bon {bon.reference} signé ({request.data.get('role')})")
        return self.get(request, nature, bid)


class JetonsPageView(APIView):
    """POST : une connexion à part pour la page web que l'application ouvre (pilotage).

    Avant le 17/12/2026, l'application prêtait sa propre connexion à la page : les deux se
    renouvelaient avec le même jeton, à usage unique, et la seconde se faisait déconnecter."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from rest_framework_simplejwt.tokens import RefreshToken
        from . import connexion
        # Même règle que le renouvellement : pas de nouvelle session pour un compte qui doit
        # d'abord activer son second facteur.
        if not connexion.session_encore_permise(request.user):
            raise PermissionDenied("Activez d'abord votre second facteur.")
        jeton = RefreshToken.for_user(request.user)
        return Response({"access": str(jeton.access_token), "refresh": str(jeton)})


# ══ Emplacements mesh : clés, liens à scanner, alignement (17/12/2026) ═══════════

def _radio_du_plan(radio, plan):
    return radio.plan_canaux_id == plan.id or (radio.plan_canaux_id is None and plan.par_defaut
                                                and radio.institution_id == plan.institution_id)


def _detient(user, radio):
    return radio.detenteur_id == user.id or (radio.equipe_id is not None and radio.equipe.members.filter(pk=user.pk).exists())


def _acces_mesh(request, plan, radio_id=None):
    """(voit les clés, équipe pour les rôles) ; PermissionDenied si rien à voir."""
    env = get_active_environment(request)
    user = request.user
    radio = None
    if radio_id:
        radio = get_object_or_404(_radios(env), pk=radio_id if _uuid(radio_id) else None)
        if not _radio_du_plan(radio, plan):
            raise ValidationError({"detail": "Cette radio suit un autre plan."})
    equipes = Team.objects.filter(members=user, institution_id=plan.institution_id, environment=env, actif=True)
    equipe = (radio.equipe if radio is not None and radio.equipe_id else None) or equipes.order_by("name").first()
    if peut_gerer(request, plan.institution_id):
        return True, equipe
    if radio is not None:
        if _detient(user, radio):
            return True, equipe
        raise PermissionDenied("Cette radio n'est ni à vous ni à votre équipe.")
    from django.db.models import Q
    mes_radios = _radios(env).filter(Q(detenteur=user) | Q(equipe__members=user)).exclude(etat="REFORME")
    if any(_radio_du_plan(r, plan) for r in mes_radios):
        return True, equipe
    if plan.par_defaut and equipes.exists():
        return True, equipe
    if _membre(user, plan.institution_id):
        return False, equipe
    raise PermissionDenied("Plan réservé aux membres de la structure.")


class PlanMeshView(APIView):
    """GET ?radio= : les emplacements mesh du plan tels qu'ils s'écrivent sur la radio, rôles
    résolus pour la personne (son équipe, sa crise), avec les clés et les liens à scanner pour
    qui gère le parc ou détient une radio du plan ; sans les clés pour les autres membres."""
    permission_classes = [IsAuthenticated]

    def get(self, request, pid):
        plan = get_object_or_404(PlanCanaux.objects.select_related("institution"), pk=pid,
                                 environment=get_active_environment(request))
        cles, equipe = _acces_mesh(request, plan, request.query_params.get("radio"))
        description = ep.decrire(plan, ep.roles_pour(equipe, get_active_environment(request)) if cles else None)
        reponse = {"plan": str(plan.id), "nom": plan.nom, "version": plan.version, "mesh": plan.mesh or {},
                   "cles": cles, "equipe_nom": equipe.name if equipe else ""}
        if cles:
            reponse["liens"] = ep.avec_liens(description, plan.mesh)
            audit_log(request=request, action_code="LECTURE", objet_type="PlanCanaux", objet_id=plan.id,
                      commentaire="Clés des canaux mesh consultées")
        else:
            description = ep.masquer(description)
        reponse["meshtastic"], reponse["meshcore"] = description[ep.MESHTASTIC], description[ep.MESHCORE]
        return Response(reponse)


class PlanMeshQrView(APIView):
    """GET ?radio=&canal=<n> : le QR code du plan Meshtastic, ou d'un canal MeshCore (emplacement n)."""
    permission_classes = [IsAuthenticated]

    def get(self, request, pid):
        from .attestation_mobilisation import generer_qr_image
        plan = get_object_or_404(PlanCanaux, pk=pid, environment=get_active_environment(request))
        cles, equipe = _acces_mesh(request, plan, request.query_params.get("radio"))
        if not cles:
            raise PermissionDenied("Le QR code porte les clés : réservé à qui gère le parc ou détient une radio du plan.")
        description = ep.decrire(plan, ep.roles_pour(equipe, get_active_environment(request)))
        liens = ep.avec_liens(description, plan.mesh)
        canal = request.query_params.get("canal")
        if canal not in (None, ""):
            lien = next((d.get("lien") for d in description[ep.MESHCORE] if str(d["emplacement"]) == str(canal)), None)
        else:
            lien = liens["meshtastic"]
        if not lien:
            raise ValidationError({"detail": "Rien à mettre dans ce QR code."})
        return HttpResponse(generer_qr_image(lien).getvalue(), content_type="image/png")


class PlansPartagesView(APIView):
    """GET ?institution= : les plans que d'autres structures proposent de suivre."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        institution = _institution(request, request.query_params.get("institution"))
        env = get_active_environment(request)
        plans = (PlanCanaux.objects.filter(environment=env, partage=True, actif=True).exclude(institution=institution)
                 .select_related("institution").order_by("institution__nom", "nom"))
        return Response([{"id": str(p.id), "nom": p.nom, "institution_nom": p.institution.nom, "version": p.version,
                          "description": p.description} for p in plans])


class PlanAlignerView(APIView):
    """POST {source} : le plan recopie le plan partagé d'une autre structure (et le suit).
    POST {} sur un plan déjà aligné : réaligner. DELETE : ne plus suivre (le contenu reste)."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pid):
        plan = PlanView()._plan(request, pid)
        sid = request.data.get("source") or (str(plan.aligne_sur_id) if plan.aligne_sur_id else None)
        source = get_object_or_404(PlanCanaux.objects.select_related("institution"),
                                   pk=sid if _uuid(sid) else None, environment=plan.environment)
        if source.institution_id != plan.institution_id and not (source.partage and source.actif):
            raise PermissionDenied("Ce plan n'est pas partagé par sa structure.")
        try:
            with transaction.atomic():
                ep.aligner(plan, source)
        except pc.ErreurCanal as e:
            raise ValidationError({"detail": str(e)})
        audit_log(request=request, action_code="MODIFICATION", objet_type="PlanCanaux", objet_id=plan.id,
                  commentaire=f"Plan aligné sur « {source.nom} » ({source.institution.nom}), version {source.version}")
        return Response(_plan_en_dict(plan, detail=True))

    def delete(self, request, pid):
        plan = PlanView()._plan(request, pid)
        plan.aligne_sur, plan.aligne_version = None, None
        plan.save(update_fields=["aligne_sur", "aligne_version", "date_modification"])
        audit_log(request=request, action_code="MODIFICATION", objet_type="PlanCanaux", objet_id=plan.id,
                  commentaire="Plan détaché du plan suivi")
        return Response(_plan_en_dict(plan, detail=True))
