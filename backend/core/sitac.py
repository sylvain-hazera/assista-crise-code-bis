"""SITAC des collectivités locales (31/12/2026) : la situation d'une crise sur une carte.

Demande de Sylvain : « un vrai SITAC à destination des collectivités locales, y compris moyens
engagés ; il pourrait nourrir et se nourrir des signalements (exemple route barrée) ».

Cinq sources, une seule carte :
- le **dessin** de la collectivité (`ObjetSitac`) : secteurs, zones, axes, points, prévus
  (tireté) ou en place (plein) ;
- les **moyens** engagés, placés d'office (`moyens`) ;
- les **points opérationnels** de la crise (centres, PC) ;
- les **signalements** du terrain, du public et de la radio (`MarqueurTerrain`) ;
- les **demandes d'aide** pas encore résolues (`demandes`, 01/01/2027), sans rien qui nomme la
  personne, et seulement celles du secteur de l'appelant.

**Dans les deux sens** : une route barrée tracée ici pose son marqueur, donc un signalement, la
radio et le calcul d'itinéraire ; retirée, la route est déclarée libérée. À l'inverse, une route
libérée ou un marqueur clos par le terrain retire l'objet (`accorder_aux_signalements`).

Ce n'est pas la SITAC du commandant des opérations de secours, qui reste celle du SDIS : les
couleurs s'en rapprochent (rouge feu, bleu eau, vert personnes, orange danger, violet
commandement) pour que les deux se lisent ensemble."""
import datetime
import json
import logging

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from . import marqueurs_terrain as mt

logger = logging.getLogger(__name__)

ZONE, LIGNE, POINT = "ZONE", "LIGNE", "POINT"
ROUGE, BLEU, VERT, ORANGE, VIOLET, NOIR = "#c81e1e", "#1d4ed8", "#15803d", "#c2410c", "#6d28d9", "#1f2937"

#: code → (libellé, forme, couleur, sigle sur la carte, émoji du signalement, précision, publié d'office)
GENRES = {
    "SECTEUR": ("Secteur", ZONE, VIOLET, "", None, "", False),
    "EVACUATION": ("Zone à évacuer", ZONE, ROUGE, "", None, "", False),
    "CONFINEMENT": ("Zone à confiner", ZONE, ORANGE, "", None, "", False),
    "PERIMETRE": ("Périmètre interdit", ZONE, NOIR, "", None, "", False),
    "ZONE_INONDEE": ("Zone inondée", ZONE, BLEU, "", "🌊", "", False),
    "ZONE_FEU": ("Zone en feu ou brûlée", ZONE, ROUGE, "", "🔥", "", False),
    "ZONE_DANGER": ("Zone de danger", ZONE, ORANGE, "", "⚠️", "", False),
    "COUPURE_RESEAU": ("Coupure de réseau (eau, électricité, téléphone)", ZONE, NOIR, "", None, "", False),
    "ROUTE_COUPEE": ("Route barrée", LIGNE, ROUGE, "", "⛔", "2 sens", True),
    "ROUTE_1_SENS": ("Route barrée dans un sens", LIGNE, ORANGE, "", "⛔", "1 sens", True),
    "DEVIATION": ("Déviation", LIGNE, ORANGE, "", None, "", False),
    "ACCES_SECOURS": ("Accès réservé aux secours", LIGNE, VERT, "", None, "", False),
    "ITINERAIRE_EVAC": ("Itinéraire d'évacuation", LIGNE, VERT, "", None, "", False),
    "PROGRESSION": ("Axe de progression du sinistre", LIGNE, ROUGE, "", None, "", False),
    "PC": ("Poste de commandement", POINT, VIOLET, "PC", None, "", False),
    "CRM": ("Regroupement des moyens", POINT, VIOLET, "CRM", None, "", False),
    "REGROUPEMENT": ("Point de regroupement des habitants", POINT, VERT, "PR", None, "", False),
    "ACCUEIL": ("Lieu d'accueil", POINT, VERT, "ACC", None, "", False),
    "BARRAGE": ("Barrage filtrant", POINT, NOIR, "B", None, "", False),
    "DISTRIBUTION": ("Distribution (eau, vivres)", POINT, BLEU, "D", None, "", False),
    "HELICOPTERE": ("Aire d'hélicoptère", POINT, VERT, "H", None, "", False),
    "DANGER": ("Danger ponctuel", POINT, ORANGE, "!", "⚠️", "", True),
    "MOYEN": ("Moyen", POINT, BLEU, "", None, "", False),
    "TEXTE": ("Annotation", POINT, NOIR, "", None, "", False),
}
TYPES_GEOMETRIE = {ZONE: ("Polygon",), LIGNE: ("LineString",), POINT: ("Point",)}
SOMMETS_MAX = 2000
#: Au-delà, la position d'un téléphone ne dit plus où est l'équipe (même délai que la carte).
POSITION_TTL = datetime.timedelta(hours=3)


class SitacRefusee(Exception):
    pass


def genres():
    return [{"code": code, "libelle": g[0], "forme": g[1], "couleur": g[2], "sigle": g[3],
             "publiable": g[4] is not None, "publie_d_office": g[6]}
            for code, g in GENRES.items()]


# ── Droits ────────────────────────────────────────────────────────────────────────────────

def peut_lire(request, crise) -> bool:
    """Les membres de la crise, et les intervenants d'une équipe qui y est engagée."""
    from .permissions import get_active_environment
    return crise.environment == get_active_environment(request) and mt.voit_la_crise(request.user, crise, request=request)


def peut_ecrire(request, crise) -> bool:
    from . import role_crise
    return crise.end_date is None and role_crise.est_gestionnaire(request, crise)


def peut_modifier(request, objet) -> bool:
    """Chaque collectivité tient son dessin ; elle voit celui des autres sans y toucher."""
    from . import role_crise
    if not peut_ecrire(request, objet.crise):
        return False
    return (role_crise._est_administrateur(request) or objet.pose_par_id == request.user.id
            or (objet.institution_id is not None and objet.institution_id in role_crise.institutions_de(request)))


# ── Géométrie ─────────────────────────────────────────────────────────────────────────────

def lire_geometrie(genre, geojson):
    from django.contrib.gis.geos import GEOSGeometry
    if genre not in GENRES:
        raise SitacRefusee("Ce type d'objet n'existe pas.")
    try:
        g = GEOSGeometry(json.dumps(geojson), srid=4326)
    except Exception:  # noqa: BLE001 - GDAL, GEOS ou JSON : illisible dans tous les cas
        raise SitacRefusee("Le tracé est illisible : recommencez-le.")
    if g.geom_type not in TYPES_GEOMETRIE[GENRES[genre][1]]:
        raise SitacRefusee("Ce tracé ne convient pas à ce type d'objet.")
    if g.empty or g.num_coords > SOMMETS_MAX:
        raise SitacRefusee("Tracé vide ou trop détaillé.")
    x0, y0, x1, y1 = g.extent
    if not (-180 <= x0 <= x1 <= 180 and -90 <= y0 <= y1 <= 90):
        raise SitacRefusee("Le tracé sort de la carte.")
    if not g.valid:
        raise SitacRefusee("Le contour se croise lui-même : recommencez-le.")
    return g


def _milieu(geometrie):
    """Où poser le signalement : le milieu d'un axe (sur la route), un point dans la zone."""
    if geometrie.geom_type == "LineString":
        return geometrie.interpolate_normalized(0.5)
    return geometrie.point_on_surface if geometrie.geom_type == "Polygon" else geometrie


# ── Signalements, dans les deux sens ──────────────────────────────────────────────────────

def publier(objet, auteur):
    """Pose le pendant de l'objet : marqueur, donc signalement, radio et itinéraires."""
    from .models import MarqueurTerrain
    _l, _f, _c, _s, emoji, precision, _d = GENRES[objet.genre]
    if emoji is None or objet.etat != objet.Etat.EN_PLACE or (objet.marqueur_id and objet.marqueur.actif):
        return None
    ou = _milieu(objet.geometrie)
    note = mt._SEPARATEUR.join(x for x in (precision, objet.libelle.strip()) if x)
    marqueur, _cree = mt.enregistrer(objet.environment, emoji, ou.y, ou.x, note, crise=objet.crise, auteur=auteur,
                                     source=MarqueurTerrain.Source.SITE, diffuser_radio=True)
    objet.marqueur = marqueur
    objet.save(update_fields=["marqueur", "modifie_le"])
    return marqueur


def _fermer_le_signalement(objet, auteur):
    """Retiré de la SITAC : la route est libérée, ou le marqueur clos, et le signalement avec."""
    from .models import Information, MarqueurTerrain
    m = objet.marqueur
    if m is None or not m.actif or type(objet).objects.filter(marqueur=m, retire_le__isnull=True).exclude(pk=objet.pk).exists():
        return
    if m.genre in mt.ROUTES:
        mt.enregistrer(m.environment, mt.ETATS_ROUTE["ROUTE_LIBEREE"][0], m.location.y, m.location.x, mt.note_libre(m.note),
                       crise=m.crise, auteur=auteur, source=MarqueurTerrain.Source.SITE, diffuser_radio=True)
        return
    m.actif, m.decision, m.traite_par, m.traite_le = False, MarqueurTerrain.Decision.CLOS, auteur, timezone.now()
    m.save(update_fields=["actif", "decision", "traite_par", "traite_le", "modifie_le"])
    for info in Information.objects.filter(id=m.signalement_id, actif=True) if m.signalement_id else []:
        info.actif = False
        info.save(update_fields=["actif"])


def accorder_aux_signalements(crise) -> int:
    """Le terrain a changé l'état d'un marqueur lié : l'objet suit. Relu à chaque affichage, donc
    vrai aussi pour ce qui arrive par radio ou par un satellite. Rend les objets retirés."""
    from .models import MarqueurTerrain, ObjetSitac
    retires = 0
    for objet in (ObjetSitac.objects.filter(crise=crise, retire_le__isnull=True, marqueur__actif=False)
                  .select_related("marqueur")):
        suivant, vus = objet.marqueur, set()
        while suivant is not None and not suivant.actif and suivant.pk not in vus:
            vus.add(suivant.pk)
            suivant = MarqueurTerrain.objects.filter(remplace=suivant).order_by("-cree_le").first()
        if suivant is not None and suivant.actif and suivant.genre != "ROUTE_LIBEREE":
            ObjetSitac.objects.filter(pk=objet.pk).update(
                marqueur=suivant, genre={"ROUTE_COUPEE_2S": "ROUTE_COUPEE", "ROUTE_COUPEE": "ROUTE_COUPEE",
                                         }.get(suivant.genre, "ROUTE_1_SENS") if suivant.genre in mt.ROUTES else objet.genre)
            continue
        ObjetSitac.objects.filter(pk=objet.pk).update(retire_le=timezone.now())
        retires += 1
    return retires


def retirer(objet, auteur):
    if objet.retire_le is not None:
        return
    objet.retire_le, objet.retire_par = timezone.now(), auteur
    objet.save(update_fields=["retire_le", "retire_par", "modifie_le"])
    _fermer_le_signalement(objet, auteur)


# ── Moyens engagés ────────────────────────────────────────────────────────────────────────

def _equipes(crise):
    from .models import Dossier, Mission, Team
    return (Team.objects.filter(environment=crise.environment, actif=True).filter(
        Q(assigned_crises=crise) | Q(missions__crise=crise, missions__statut=Mission.Statut.EN_COURS)
        | Q(pk__in=Dossier.objects.filter(crise=crise, equipe__isnull=False,
                                          statut__in=[Dossier.Statut.AFFECTE, Dossier.Statut.EN_COURS]).values("equipe")))
        .select_related("institution", "mission_active").prefetch_related("members").distinct())


def moyens(crise, request=None) -> list:
    """Chaque équipe engagée, avec la meilleure position connue et d'où elle vient. Sans position,
    elle reste dans la liste : la cellule la pose à la main.

    1. la plus récente entre le téléphone d'un équipier (3 h au plus) et la pose à la main ;
    2. le centre ou le point que l'équipe tient ;
    3. son intervention en cours, à une centaine de mètres près : jamais l'adresse d'un habitant."""
    from .models import DernierePositionUtilisateur, Dossier, ObjetSitac, PointOperationnel, VehiculeMobilise

    equipes = list(_equipes(crise))
    if request is not None:
        from . import role_crise
        from .acces_limite import Domaine, ferme_pour
        if ferme_pour(request, Domaine.DOSSIERS):
            miennes = set(role_crise.institutions_de(request))
            equipes = [e for e in equipes if e.institution_id in miennes]
    ids = [e.pk for e in equipes]
    maintenant = timezone.now()
    membres = {}
    for e in equipes:
        for pk in {u.pk for u in e.members.all()} | {e.leader_id} - {None}:
            membres.setdefault(pk, []).append(e.pk)
    telephones, poses, points, interventions, dossiers, vehicules = {}, {}, {}, {}, {}, {}
    for p in (DernierePositionUtilisateur.objects.filter(environment=crise.environment, utilisateur_id__in=membres,
                                                         horodatage__gte=maintenant - POSITION_TTL).order_by("horodatage")):
        for equipe in membres[p.utilisateur_id]:
            telephones[equipe] = p
    for o in ObjetSitac.objects.filter(crise=crise, equipe_id__in=ids, retire_le__isnull=True, etat="EN_PLACE").order_by("modifie_le"):
        poses[o.equipe_id] = o
    for p in PointOperationnel.objects.filter(crise=crise, equipe_id__in=ids, actif=True, location__isnull=False):
        points[p.equipe_id] = p
    for d in (Dossier.objects.filter(crise=crise, equipe_id__in=ids, statut__in=[Dossier.Statut.AFFECTE, Dossier.Statut.EN_COURS])
              .select_related("demande", "information").order_by("modifie_le")):
        dossiers[d.equipe_id] = dossiers.get(d.equipe_id, 0) + 1
        origine = d.demande or d.information
        if origine is not None and origine.location is not None:
            interventions[d.equipe_id] = d, origine.location
    for v in VehiculeMobilise.objects.filter(equipe_id__in=ids, rendu_le__isnull=True).select_related("vehicule"):
        vehicules.setdefault(v.equipe_id, []).append(str(v.vehicule))

    lignes = []
    for e in equipes:
        tel, pose = telephones.get(e.pk), poses.get(e.pk)
        position, source, quand = None, "INCONNUE", None
        if tel is not None and (pose is None or tel.horodatage >= pose.modifie_le):
            position, source, quand = (tel.location.x, tel.location.y), "TELEPHONE", tel.horodatage
        elif pose is not None:
            position, source, quand = (pose.geometrie.x, pose.geometrie.y), "POSEE", pose.modifie_le
        elif e.pk in points:
            position, source = (points[e.pk].location.x, points[e.pk].location.y), "POINT"
        elif e.pk in interventions:
            _d, ou = interventions[e.pk]
            position, source = (round(ou.x, 3), round(ou.y, 3)), "INTERVENTION"
        libelle = {"TELEPHONE": "position du téléphone", "POSEE": "posée à la main", "INCONNUE": "position inconnue",
                   "POINT": f"tient « {points[e.pk].nom} »" if e.pk in points else "",
                   "INTERVENTION": "près de son intervention"}[source]
        lignes.append({
            "id": str(e.pk), "nom": e.name, "institution_id": str(e.institution_id) if e.institution_id else None,
            "institution": (e.institution.nom if e.institution_id else ""), "effectif": len({u.pk for u in e.members.all()} | {e.leader_id} - {None}),
            "vehicules": vehicules.get(e.pk, []), "dossiers": dossiers.get(e.pk, 0),
            "statut": "EN_INTERVENTION" if dossiers.get(e.pk) or e.mission_active_id else "DISPONIBLE",
            "mission": e.mission_active.titre if e.mission_active_id and e.mission_active.crise_id == crise.pk else "",
            "position": list(position) if position else None, "source": source, "source_libelle": libelle,
            "horodatage": quand.isoformat() if quand else None, "pose": str(pose.pk) if pose is not None else None,
        })
    return sorted(lignes, key=lambda l: (l["position"] is not None, l["nom"].lower()))


def points_operationnels(crise) -> list:
    from .models import PointOperationnel
    return [{"id": str(p.pk), "nom": p.nom, "type": str(p.type) if p.type_id else "", "position": [p.location.x, p.location.y],
             "ouvert": p.date_ouverture is not None and p.date_fermeture is None}
            for p in PointOperationnel.objects.filter(crise=crise, actif=True, location__isnull=False).select_related("type")]


def signalements(crise, request) -> list:
    """Les marqueurs actifs qui n'ont pas déjà leur tracé sur la SITAC."""
    from .models import MarqueurTerrain, ObjetSitac
    traces = ObjetSitac.objects.filter(crise=crise, retire_le__isnull=True, marqueur__isnull=False).values("marqueur_id")
    qs = (MarqueurTerrain.objects.filter(crise=crise, actif=True).exclude(decision=MarqueurTerrain.Decision.CLOS)
          .exclude(genre="ROUTE_LIBEREE").exclude(pk__in=traces))
    return [{"id": str(m.pk), "emoji": m.emoji, "genre": m.genre, "libelle": mt.libelle(m), "note": mt.note_libre(m.note),
             "source": m.get_source_display(), "position": [m.location.x, m.location.y], "cree_le": m.cree_le.isoformat(),
             "route": m.genre in mt.ROUTES}
            for m in mt.visibles_par(request.user, crise.environment, request=request, parmi=qs).order_by("-cree_le")[:300]]


def demandes(crise, request) -> list:
    """Les demandes d'aide ouvertes, pour voir les besoins à côté des moyens. Réservées aux
    membres de la crise (un intervenant a déjà les dossiers de son équipe) et à leur secteur :
    le détail reste chez soi. Ni nom, ni téléphone, ni titre (texte libre), ni adresse."""
    from . import acces_limite, role_crise
    from .models import Dossier, Request, Status
    from .zone_scoping import filter_queryset_to_viewer_zone
    if not role_crise.est_membre(request, crise) or acces_limite.ferme_pour(request, acces_limite.Domaine.DEMANDES):
        return []
    qs = filter_queryset_to_viewer_zone(request, Request.objects.filter(
        crisis=crise, environment=crise.environment, actif=True, location__isnull=False).exclude(status=Status.PROCESSED))
    qs = list(qs.select_related("request_type").order_by("-created_at").distinct()[:500])
    finis = {Dossier.Statut.RESOLU, Dossier.Statut.CLOTURE}
    dossiers = {}
    for d in Dossier.objects.filter(demande__in=[r.pk for r in qs]).select_related("equipe"):
        dossiers.setdefault(d.demande_id, []).append(d)
    sortie = []
    for r in qs:
        siens = dossiers.get(r.pk, [])
        ouverts = [d for d in siens if d.statut not in finis]
        if siens and not ouverts:
            continue
        pris = next((d for d in ouverts if d.equipe_id and d.statut in (Dossier.Statut.AFFECTE, Dossier.Statut.EN_COURS)), None)
        sortie.append({
            "id": str(r.pk), "type": str(r.request_type.type or "") if r.request_type_id else "",
            "beneficiaire": r.get_beneficiaire_display() or "", "position": [r.location.x, r.location.y],
            "urgente": any(d.priorite == Dossier.Priorite.URGENTE for d in ouverts),
            "prise_en_charge": pris is not None, "equipe": pris.equipe.name if pris else "",
            "dossier": (pris or ouverts[0]).numero if ouverts else "", "cree_le": r.created_at.isoformat(),
        })
    return sortie


# ── État complet et versions figées ───────────────────────────────────────────────────────

def objet_en_dict(o, request=None):
    genre = GENRES.get(o.genre, GENRES["TEXTE"])
    return {
        "id": str(o.pk), "genre": o.genre, "genre_libelle": genre[0], "forme": genre[1], "couleur": genre[2], "sigle": genre[3],
        "geometrie": json.loads(o.geometrie.geojson), "libelle": o.libelle, "note": o.note, "responsable": o.responsable,
        "canal": o.canal, "etat": o.etat, "etat_libelle": o.get_etat_display(),
        "equipe": str(o.equipe_id) if o.equipe_id else None,
        "publie": bool(o.marqueur_id and o.marqueur.actif), "institution": o.institution.nom if o.institution_id else "",
        "cree_le": o.cree_le.isoformat(), "modifie_le": o.modifie_le.isoformat(),
        "modifiable": bool(request is not None and peut_modifier(request, o)),
    }


def objets(crise):
    from .models import ObjetSitac
    return (ObjetSitac.objects.filter(crise=crise, retire_le__isnull=True)
            .select_related("crise", "marqueur", "institution"))


def etat(crise, request) -> dict:
    accorder_aux_signalements(crise)
    return {
        "crise": {"id": str(crise.pk), "nom": crise.name, "essai": bool(crise.essai), "close": crise.end_date is not None,
                  "position": [crise.location.x, crise.location.y] if crise.location else None},
        "etablie_le": timezone.now().isoformat(), "peut_ecrire": peut_ecrire(request, crise),
        "objets": [objet_en_dict(o, request) for o in objets(crise) if o.equipe_id is None or o.etat == "PREVU"],
        "moyens": moyens(crise, request), "points": points_operationnels(crise), "signalements": signalements(crise, request),
        "demandes": demandes(crise, request),
    }


def photographie(crise, request) -> dict:
    """Ce qu'une version figée garde : la carte lisible des mois plus tard, sans les notes des
    signalements (écrites par le public), les domiciles des demandeurs ni les droits du moment."""
    vue = etat(crise, request)
    vue.pop("peut_ecrire")
    vue["demandes"] = []
    for o in vue["objets"]:
        o["modifiable"] = False
    for s in vue["signalements"]:
        s["note"] = ""
    return vue


def figer(crise, request, titre="", commentaire="", institution=None):
    from .models import Crisis, SitacFigee
    vue = photographie(crise, request)
    with transaction.atomic():
        Crisis.objects.select_for_update().filter(pk=crise.pk).first()   # un numéro chacune
        numero = (SitacFigee.objects.filter(crise=crise).aggregate(m=Max("numero"))["m"] or 0) + 1
        return SitacFigee.objects.create(crise=crise, institution=institution, numero=numero, titre=titre[:200],
                                         commentaire=commentaire[:4000], instantane=vue, figee_par=request.user,
                                         environment=crise.environment)


def figer_avec_le_point(crise, request, institution, numero_point):
    """Un point de situation garde la carte du moment. Rien si la SITAC est vide ; ne lève jamais."""
    try:
        from .models import ObjetSitac
        if not peut_ecrire(request, crise) or not ObjetSitac.objects.filter(crise=crise, retire_le__isnull=True).exists():
            return None
        return figer(crise, request, titre=f"Point de situation n° {numero_point}", institution=institution)
    except Exception:  # noqa: BLE001
        logger.exception("SITAC de la crise %s non figée avec le point de situation", crise.pk)
        return None


def purger(crise) -> int:
    """À la purge des données d'une crise close : le dessin reste (retour d'expérience), les
    textes libres qui peuvent nommer quelqu'un partent, y compris dans les versions figées."""
    from .models import ObjetSitac, SitacFigee
    n = ObjetSitac.objects.filter(crise=crise).update(note="", responsable="", canal="")
    for version in SitacFigee.objects.filter(crise=crise):
        for o in version.instantane.get("objets", []):
            o["note"] = o["responsable"] = o["canal"] = ""
        version.commentaire = ""
        version.save(update_fields=["instantane", "commentaire"])
    return n
