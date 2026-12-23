"""« Moyens d'alerte » d'une structure (canaux radio, passerelles de secours, essai) et choix de
réception de chacun (18/12/2026, core/alertes_radio.py)."""
import datetime

from django.utils import timezone
from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied, Throttled, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import alertes_radio
from .audit import audit_log
from .geo_reference import REGIONS
from .models import (
    AlerteNaturelle, CanalAlerte, CompagnonMeshCore, CompagnonMeshtastic, DiffusionAlerteRadio, MoyensAlerteRadio,
    NiveauReceptionAlerte, PasserelleAlerte, PreferencesAlertes,
)
from .permissions import IsAdministrator, get_active_environment
from .views_alertes_naturelles import _institution

PROTOCOLES = ("MESHCORE", "MESHTASTIC")
#: Le préfixe que le pont met devant un message de la plateforme (views._prefixe_expediteur_mesh_sortant).
PREFIXE_RADIO = "Assista-Crise"


def _apercu(institution, environment):
    """Le message tel qu'il partira : la dernière alerte de la structure, sinon un exemple."""
    derniere = AlerteNaturelle.objects.filter(institution=institution, environment=environment).order_by(
        "-emise_le").first()
    if derniere is None:
        from django.contrib.gis.geos import Point
        derniere = AlerteNaturelle(institution=institution, phenomene="ORAGES", niveau="EXCEPTIONNEL",
                                   titre=f"Orage intense sur {institution.nom}", emise_le=timezone.now(),
                                   lieu=Point(-0.58, 44.84, srid=4326) if institution.departement_code == "33" else None)
    else:
        derniere.niveau = "EXCEPTIONNEL"
    return f"{PREFIXE_RADIO}: {alertes_radio.texte_canal(derniere)}"


ORIGINES = {"STRUCTURE": "choisie par votre structure pour ce canal", "CANAL": "réglée pour ce canal",
            "INSTALLE": "le canal est installé dessus", "REGION": "passerelle de la région",
            "REPLI": "repli : passerelle connectée"}


def _radio_en_dict(c, origine=None):
    d = {"id": str(c.pk), "nom": c.nom, "etat": getattr(c, "dernier_etat", None) or "",
         "institution": c.institution.nom if getattr(c, "institution_id", None) else ""}
    if origine:
        d["origine"], d["pourquoi"] = origine, ORIGINES.get(origine, "")
    return d


def _passerelle_en_dict(p, institution):
    c = p.compagnon
    return {"id": str(p.id), "compagnon": str(c.pk) if c else None, "nom": c.nom if c else "?",
            "etat": getattr(c, "dernier_etat", None), "ordre": p.ordre,
            "secours": p.ajoutee_par_id is not None,
            "a_nous": institution is not None and p.ajoutee_par_id == institution.pk}


def _origine_canal(canal):
    if canal.institution_id is None:
        return "REGION"
    return "RADIO" if (canal.canal_meshcore_id or canal.canal_meshtastic_id) else "STRUCTURE"


def _prive(canal):
    from .models import CanalMeshCore

    if canal.protocole == "MESHCORE":
        return alertes_radio.cle_meshcore(canal) != CanalMeshCore.derive_cle_publique(canal.nom).lower()
    return alertes_radio.cle_meshtastic(canal) not in ("", alertes_radio.PSK_PAR_DEFAUT)


def canal_en_dict(canal, institution, environment, region, choisis=None, details=True):
    d = {"id": str(canal.id), "protocole": canal.protocole, "nom": canal.nom, "description": canal.description,
         "departement": canal.departement_code, "origine": _origine_canal(canal), "prive": _prive(canal),
         "par_defaut": canal.par_defaut, "repli": canal.repli, "actif": canal.actif,
         "region_radio": canal.region_radio if canal.protocole == "MESHCORE" else ""}
    if choisis is not None:
        d["choisi"] = canal.id in choisis
    if details:
        reglees, qui = alertes_radio.passerelles_reglees(canal, institution, environment)
        d["reglage"] = qui
        d["mes_passerelles"] = ([str(c.pk) for c in reglees] if qui == "STRUCTURE" else [])
        d["installe_sur"] = [c.nom for c in alertes_radio.radios_ou_installe(canal, institution, environment)]
        d["chaine"] = [_radio_en_dict(c, o) for c, o in alertes_radio.chaine(
            region, canal.protocole, environment, institution, canal)[:5]]
    return d


def moyens_en_dict(institution, environment):
    alertes_radio.importer_canaux_des_radios(institution, environment)
    moyens = alertes_radio.moyens_de(institution, environment)
    region = alertes_radio.region_de(institution)
    choisis = {c.id for pr in PROTOCOLES for c in alertes_radio.canaux(moyens, pr)}
    proposes = {pr: [canal_en_dict(c, institution, environment, region, choisis)
                     for c in alertes_radio.canaux_proposes(institution, environment, pr)] for pr in PROTOCOLES}
    # Ses propres canaux retirés (repris d'une radio) : on peut les remettre.
    masques = [canal_en_dict(c, institution, environment, region, details=False) for c in CanalAlerte.objects.filter(
        institution=institution, environment=environment, actif=False)]
    liste = {pr: [_passerelle_en_dict(p, institution) for p in PasserelleAlerte.objects.filter(
        region_code=region, protocole=pr, actif=True, environment=environment, canal__isnull=True,
        institution__isnull=True).select_related("compagnon_meshcore", "compagnon_meshtastic")] for pr in PROTOCOLES}
    deja = {p["compagnon"] for pr in PROTOCOLES for p in liste[pr]}
    mes_radios = {pr: [_radio_en_dict(c) for c in alertes_radio.radios_de(institution, environment, pr)]
                  for pr in PROTOCOLES}
    siennes = {pr: [r for r in mes_radios[pr] if r["id"] not in deja] for pr in PROTOCOLES}
    # Ce qu'elle peut choisir pour un canal : ses radios et les passerelles de la région.
    choix = {pr: _choix_passerelles(region, pr, environment, mes_radios[pr]) for pr in PROTOCOLES}
    repli = {pr: [c.nom for c in alertes_radio.passerelles(region, pr, environment, institution)
                  if str(c.pk) not in deja][:3] for pr in PROTOCOLES}
    depuis = timezone.now() - datetime.timedelta(days=7)
    diffusions = DiffusionAlerteRadio.objects.filter(environment=environment, region_code=region,
                                                     date_creation__gte=depuis).order_by("-date_creation")[:10]
    return {
        "institution": str(institution.pk),
        "region": {"code": region, "nom": REGIONS.get(region, "")},
        "departement": alertes_radio.departement_code_de(institution),
        "meshcore": moyens.meshcore, "meshtastic": moyens.meshtastic, "niveau": moyens.niveau,
        "canaux_choisis": bool(moyens.pk and moyens.canaux_choisis),
        "canaux": proposes, "canaux_retires": masques,
        "passerelles": liste, "repli": repli, "mes_radios": siennes, "choix_passerelles": choix,
        "apercu": _apercu(institution, environment),
        "diffusions": [alertes_radio.diffusion_en_dict(d) for d in diffusions],
    }


def _choix_passerelles(region, protocole, environment, radios=()):
    """Les passerelles qu'on peut mettre sur un canal : celles déjà au service de la région, plus
    `radios`."""
    vues, sortie = set(), []
    for r in radios:
        vues.add(r["id"])
        sortie.append(r)
    for p in PasserelleAlerte.objects.filter(region_code=region, protocole=protocole, environment=environment,
                                             institution__isnull=True).select_related(
            "compagnon_meshcore", "compagnon_meshtastic"):
        c = p.compagnon
        if c is not None and c.actif and str(c.pk) not in vues:
            vues.add(str(c.pk))
            sortie.append(_radio_en_dict(c))
    return sortie


def _radios_par_ids(protocole, ids, permises, environment):
    """Les passerelles d'une liste ordonnée d'identifiants, chacune parmi `permises`."""
    modele = CompagnonMeshCore if protocole == "MESHCORE" else CompagnonMeshtastic
    if not isinstance(ids, list) or len(ids) > 8:
        raise ValidationError({"passerelles": "Une liste de 8 passerelles au plus."})
    sortie = []
    for i in ids:
        if str(i) not in permises:
            raise ValidationError({"passerelles": "Passerelle non disponible pour ce canal."})
        c = modele.objects.filter(pk=i, environment=environment).first()
        if c is not None and c not in sortie:
            sortie.append(c)
    return sortie


def _remplacer_passerelles(canal, protocole, region, environment, radios, institution=None):
    """Remplace les passerelles d'un canal (ou de la chaîne régionale si `canal` est None) par
    `radios`, dans l'ordre. Les radios de secours ajoutées par une structure restent."""
    champ = "compagnon_meshcore" if protocole == "MESHCORE" else "compagnon_meshtastic"
    qs = PasserelleAlerte.objects.filter(protocole=protocole, environment=environment, canal=canal,
                                         institution=institution)
    if canal is None:
        qs = qs.filter(region_code=region)
    gardees = {}
    for p in qs:
        c = p.compagnon
        if c in radios:
            gardees[c.pk] = p
        elif p.ajoutee_par_id is None or canal is not None:
            p.delete()
    for ordre, c in enumerate(radios):
        p = gardees.get(c.pk)
        if p is None:
            PasserelleAlerte.objects.create(region_code=region, protocole=protocole, environment=environment,
                                            canal=canal, institution=institution, ordre=ordre, **{champ: c})
        elif p.ordre != ordre or not p.actif:
            p.ordre, p.actif = ordre, True
            p.save(update_fields=["ordre", "actif"])


def _lire_canal_saisi(data, protocole, *, existant=None):
    """nom, clé (hexadécimal / base64) -> (nom normalisé, clé hex ou None si inchangée)."""
    cle_saisie = data.get("cle")
    cle = None
    if cle_saisie is not None:
        try:
            cle = alertes_radio.lire_cle(protocole, str(cle_saisie))
        except ValueError as e:
            raise ValidationError({"cle": str(e)})
    prive = bool(cle) if cle is not None else bool(existant is not None and existant.cle_hex)
    nom = alertes_radio.normaliser_canal(protocole, data.get("nom", existant.nom if existant else ""), prive)
    if not nom:
        raise ValidationError({"nom": "Le nom du canal."})
    return nom, cle


def _regler_region_radio(canal, data, *, creation=False):
    """La région radio MeshCore du canal (19/12/2026), saisie « fr-33 » ou « #fr-33 » ; à la
    création sans saisie, celle que nomme le canal ou celle de son département."""
    from .emission_meshcore import normaliser_region, region_par_defaut_du_canal

    if canal.protocole != "MESHCORE":
        canal.region_radio = ""
        return
    if "region_radio" in data:
        try:
            canal.region_radio = normaliser_region(str(data.get("region_radio") or ""))
        except ValueError as e:
            raise ValidationError({"region_radio": str(e)})
    elif creation:
        canal.region_radio = region_par_defaut_du_canal(canal.nom, canal.departement_code)


class MoyensAlerteView(APIView):
    """GET ?institution= : les moyens d'alerte radio de la structure.
    POST {institution, meshcore?, meshtastic?, niveau?, canaux?: [id...]}."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        institution = _institution(request, request.query_params.get("institution"))
        return Response(moyens_en_dict(institution, get_active_environment(request)))

    def post(self, request):
        institution = _institution(request, request.data.get("institution"), ecriture=True)
        environment = get_active_environment(request)
        moyens = alertes_radio.moyens_de(institution, environment)
        for champ in ("meshcore", "meshtastic"):
            if champ in request.data:
                setattr(moyens, champ, bool(request.data[champ]))
        if "niveau" in request.data:
            if request.data["niveau"] not in ("EXCEPTIONNEL", "TOUT"):
                raise ValidationError({"niveau": "EXCEPTIONNEL ou TOUT."})
            moyens.niveau = request.data["niveau"]
        moyens.modifie_par = request.user
        if "canaux" in request.data:
            ids = request.data["canaux"]
            if ids is None:
                moyens.canaux_choisis = False   # revenir aux canaux proposés par défaut
                moyens.save()
                moyens.canaux.clear()
            else:
                if not isinstance(ids, list):
                    raise ValidationError({"canaux": "Une liste de canaux."})
                proposes = {str(c.id): c for c in alertes_radio.canaux_proposes(institution, environment)}
                if any(str(i) not in proposes for i in ids):
                    raise ValidationError({"canaux": "Canal inconnu ou non proposé à votre structure."})
                moyens.canaux_choisis = True
                moyens.save()
                moyens.canaux.set([proposes[str(i)] for i in ids])
        else:
            moyens.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="MoyensAlerteRadio", objet_id=moyens.id,
                  commentaire=f"Moyens d'alerte radio de {institution.nom} : MeshCore "
                              f"{'oui' if moyens.meshcore else 'non'}, Meshtastic {'oui' if moyens.meshtastic else 'non'}, "
                              f"niveau {moyens.niveau}.", institution=institution)
        return Response(moyens_en_dict(institution, environment))


class CanalStructureView(APIView):
    """Les canaux propres d'une structure.
    POST {institution, id?, protocole, nom, cle?, description?, region_radio?} : crée ou modifie (un canal créé est
    aussitôt choisi). DELETE ?institution=&id= : retire (un canal repris d'une radio est masqué,
    pour ne pas revenir au prochain relevé ; ?remettre=1 le remet)."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        institution = _institution(request, request.data.get("institution"), ecriture=True)
        environment = get_active_environment(request)
        existant = None
        if request.data.get("id"):
            existant = CanalAlerte.objects.filter(pk=request.data["id"], institution=institution,
                                                  environment=environment).first()
            if existant is None:
                raise ValidationError({"id": "Canal inconnu."})
        protocole = existant.protocole if existant else request.data.get("protocole")
        if protocole not in PROTOCOLES:
            raise ValidationError({"protocole": "MESHCORE ou MESHTASTIC."})
        if existant is not None and _origine_canal(existant) == "RADIO" and (
                "nom" in request.data or "cle" in request.data):
            raise ValidationError({"detail": "Ce canal vient de votre radio : son nom et sa clé se règlent sur la radio."})
        nom, cle = _lire_canal_saisi(request.data, protocole, existant=existant)
        doublon = CanalAlerte.objects.filter(institution=institution, environment=environment, protocole=protocole,
                                             nom__iexact=nom).exclude(pk=getattr(existant, "pk", None)).exists()
        if doublon:
            raise ValidationError({"nom": "Vous avez déjà un canal de ce nom."})
        canal = existant or CanalAlerte(institution=institution, environment=environment, protocole=protocole,
                                        region_code=alertes_radio.region_de(institution), par_defaut=True)
        canal.nom = nom
        if cle is not None:
            canal.cle_hex = cle or None
        if "description" in request.data:
            canal.description = str(request.data.get("description") or "")[:200]
        if "repli" in request.data:
            canal.repli = bool(request.data["repli"])
        _regler_region_radio(canal, request.data, creation=existant is None)
        canal.actif, canal.modifie_par = True, request.user
        canal.save()
        moyens = alertes_radio.moyens_de(institution, environment)
        if existant is None and moyens.pk and moyens.canaux_choisis:
            moyens.canaux.add(canal)
        audit_log(request=request, action_code="MODIFICATION" if existant else "CREATION", objet_type="CanalAlerte",
                  objet_id=canal.id, commentaire=f"{institution.nom} : canal d'alerte {canal} "
                                                 f"({'privé' if canal.cle_hex else 'public'}).", institution=institution)
        return Response(moyens_en_dict(institution, environment))

    def delete(self, request):
        institution = _institution(request, request.query_params.get("institution"), ecriture=True)
        environment = get_active_environment(request)
        canal = CanalAlerte.objects.filter(pk=request.query_params.get("id"), institution=institution,
                                           environment=environment).first()
        if canal is None:
            raise ValidationError({"id": "Canal inconnu (seuls vos propres canaux se retirent ici)."})
        if request.query_params.get("remettre"):
            canal.actif = True
            canal.save(update_fields=["actif"])
        elif _origine_canal(canal) == "RADIO":
            canal.actif = False
            canal.save(update_fields=["actif"])
        else:
            canal.delete()
        audit_log(request=request, action_code="SUPPRESSION", objet_type="CanalAlerte", objet_id=request.query_params.get("id"),
                  commentaire=f"{institution.nom} retire le canal d'alerte {canal}.", institution=institution)
        return Response(moyens_en_dict(institution, environment))


class PasserellesCanalStructureView(APIView):
    """POST {institution, canal, passerelles: [id...]} : pour les alertes de la structure, ce canal
    part par ces passerelles, dans l'ordre (ses radios ou celles de la région). Liste vide :
    revenir au réglage de l'administrateur."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        institution = _institution(request, request.data.get("institution"), ecriture=True)
        environment = get_active_environment(request)
        canal = alertes_radio.canaux_proposes(institution, environment).filter(pk=request.data.get("canal")).first()
        if canal is None:
            raise ValidationError({"canal": "Canal inconnu ou non proposé à votre structure."})
        region = alertes_radio.region_de(institution)
        mes_radios = [_radio_en_dict(c) for c in alertes_radio.radios_de(institution, environment, canal.protocole)]
        permises = {r["id"] for r in _choix_passerelles(region, canal.protocole, environment, mes_radios)}
        radios = _radios_par_ids(canal.protocole, request.data.get("passerelles") or [], permises, environment)
        _remplacer_passerelles(canal, canal.protocole, region, environment, radios, institution=institution)
        audit_log(request=request, action_code="MODIFICATION", objet_type="CanalAlerte", objet_id=canal.id,
                  commentaire=f"{institution.nom} : passerelles du canal {canal} pour ses alertes : "
                              f"{', '.join(c.nom for c in radios) or 'réglage de la région'}.", institution=institution)
        return Response(moyens_en_dict(institution, environment))


#: Entre deux essais d'une même structure sur un même canal.
PAUSE_ENTRE_ESSAIS_S = 120


class EssaiAlerteRadioView(APIView):
    """POST {institution, protocole?, canal?, passerelle?} : un message d'essai sur chaque canal
    choisi, ou sur un canal (éventuellement par une passerelle précise)."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        institution = _institution(request, request.data.get("institution"), ecriture=True)
        environment = get_active_environment(request)
        if environment != "PROD":
            raise ValidationError({"detail": "Pas d'émission radio depuis la démonstration."})
        protocole = request.data.get("protocole") or None
        if protocole is not None and protocole not in PROTOCOLES:
            raise ValidationError({"protocole": "MESHCORE ou MESHTASTIC."})
        canal = compagnon = None
        if request.data.get("canal"):
            canal = alertes_radio.canaux_proposes(institution, environment).filter(pk=request.data["canal"]).first()
            if canal is None:
                raise ValidationError({"canal": "Canal inconnu ou non proposé à votre structure."})
            if request.data.get("passerelle"):
                region = alertes_radio.region_de(institution)
                mes_radios = [_radio_en_dict(c) for c in alertes_radio.radios_de(institution, environment, canal.protocole)]
                permises = {r["id"] for r in _choix_passerelles(region, canal.protocole, environment, mes_radios)}
                compagnon = _radios_par_ids(canal.protocole, [request.data["passerelle"]], permises, environment)[0]
        # Les canaux d'alerte sont partagés et leur temps d'antenne compté : un essai par
        # structure et par canal, puis une pause, pour qu'une vraie alerte n'attende pas derrière.
        from django.core.cache import cache
        cle = f"essai-alerte-radio:{institution.pk}:{canal.pk if canal is not None else (protocole or 'tous')}"
        if not cache.add(cle, 1, PAUSE_ENTRE_ESSAIS_S):
            raise Throttled(detail="Un essai vient de partir sur ce canal : attendez deux minutes avant le suivant.")
        faites = alertes_radio.essai(institution, environment, protocole, canal=canal, compagnon=compagnon)
        audit_log(request=request, action_code="CREATION", objet_type="DiffusionAlerteRadio",
                  objet_id=faites[0].id if faites else None,
                  commentaire=f"Essai d'alerte radio de {institution.nom} sur {len(faites)} canal(aux).",
                  institution=institution)
        return Response({**moyens_en_dict(institution, environment),
                         "essai": [alertes_radio.diffusion_en_dict(d) for d in faites]})


class PasserelleSecoursView(APIView):
    """POST {institution, protocole, compagnon} : la structure ajoute sa radio en secours pour sa
    région. DELETE ?institution=&id= : la retire (seulement la sienne)."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        institution = _institution(request, request.data.get("institution"), ecriture=True)
        environment = get_active_environment(request)
        protocole = request.data.get("protocole")
        if protocole not in PROTOCOLES:
            raise ValidationError({"protocole": "MESHCORE ou MESHTASTIC."})
        compagnon = alertes_radio.radios_de(institution, environment, protocole).filter(
            pk=request.data.get("compagnon")).first()
        if compagnon is None:
            raise ValidationError({"compagnon": "Une radio de votre structure."})
        region = alertes_radio.region_de(institution)
        if not region:
            raise ValidationError({"detail": "Région de la structure inconnue."})
        dernier = (PasserelleAlerte.objects.filter(region_code=region, protocole=protocole, environment=environment,
                                                   canal__isnull=True, institution__isnull=True)
                   .order_by("-ordre").first())
        champ = "compagnon_meshcore" if protocole == "MESHCORE" else "compagnon_meshtastic"
        p, _ = PasserelleAlerte.objects.get_or_create(
            region_code=region, protocole=protocole, environment=environment, canal=None, institution=None,
            **{champ: compagnon},
            defaults={"ordre": (dernier.ordre + 1) if dernier else 0, "ajoutee_par": institution})
        if not p.actif:
            # Une structure retire sa radio en la supprimant : une passerelle restée en base mais
            # coupée l'a été par l'administrateur de la région, et ne se rallume pas d'ici.
            raise ValidationError({"detail": "Cette radio a été retirée des passerelles de secours par "
                                             "l'administrateur : voyez avec lui pour la remettre."})
        audit_log(request=request, action_code="CREATION", objet_type="PasserelleAlerte", objet_id=p.id,
                  commentaire=f"{institution.nom} ajoute sa radio {compagnon.nom} en secours des alertes radio.",
                  institution=institution)
        return Response(moyens_en_dict(institution, environment))

    def delete(self, request):
        institution = _institution(request, request.query_params.get("institution"), ecriture=True)
        environment = get_active_environment(request)
        p = PasserelleAlerte.objects.filter(pk=request.query_params.get("id"), environment=environment).first()
        if p is None:
            raise ValidationError({"id": "Passerelle inconnue."})
        if p.ajoutee_par_id != institution.pk:
            raise PermissionDenied("Seules les radios ajoutées par votre structure se retirent ici.")
        p.delete()
        audit_log(request=request, action_code="SUPPRESSION", objet_type="PasserelleAlerte", objet_id=request.query_params.get("id"),
                  commentaire=f"{institution.nom} retire sa radio de secours des alertes radio.", institution=institution)
        return Response(moyens_en_dict(institution, environment))


# ── Administration : le catalogue d'une région ───────────────────────────────

def catalogue_en_dict(region, environment):
    from .models import Departement

    canaux = {pr: [] for pr in PROTOCOLES}
    for c in alertes_radio.catalogue(region, environment).order_by("protocole", "departement_code", "nom"):
        d = canal_en_dict(c, None, environment, region, details=False)
        reglees, _ = alertes_radio.passerelles_reglees(c, None, environment)
        d["passerelles"] = [_radio_en_dict(r) for r in reglees]
        d["structures"] = MoyensAlerteRadio.objects.filter(canaux=c, canaux_choisis=True).count()
        canaux[c.protocole].append(d)
    chaine = {pr: [_passerelle_en_dict(p, None) for p in PasserelleAlerte.objects.filter(
        region_code=region, protocole=pr, environment=environment, canal__isnull=True, institution__isnull=True,
        actif=True).select_related("compagnon_meshcore", "compagnon_meshtastic").order_by("ordre", "date_creation")]
        for pr in PROTOCOLES}
    candidates = {}
    for pr in PROTOCOLES:
        modele = CompagnonMeshCore if pr == "MESHCORE" else CompagnonMeshtastic
        candidates[pr] = [_radio_en_dict(c) for c in modele.objects.filter(actif=True, environment=environment)
                          .select_related("institution").order_by("nom")]
    return {
        "region": {"code": region, "nom": REGIONS.get(region, "")},
        "regions": [{"code": k, "nom": v} for k, v in sorted(REGIONS.items(), key=lambda kv: kv[1])],
        "departements": [{"code": d.code, "nom": d.nom} for d in Departement.objects.filter(region_code=region)],
        "canaux": canaux, "chaine": chaine, "candidates": candidates,
    }


class RegionRadioCanalView(APIView):
    """POST {institution, id, region_radio} : la région radio MeshCore d'un canal, depuis la page
    de la structure (19/12/2026). Ses propres canaux : la structure ; ceux de la région (le
    catalogue) : un administrateur seulement."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        institution = _institution(request, request.data.get("institution"), ecriture=True)
        environment = get_active_environment(request)
        canal = CanalAlerte.objects.filter(pk=request.data.get("id"), environment=environment).first()
        if canal is None or canal.institution_id not in (None, institution.pk):
            raise ValidationError({"id": "Canal inconnu."})
        if canal.institution_id is None and not IsAdministrator().has_permission(request, self):
            raise PermissionDenied("La région radio d'un canal de la région se règle par un administrateur.")
        if canal.protocole != "MESHCORE":
            raise ValidationError({"region_radio": "Seuls les canaux MeshCore ont une région radio."})
        _regler_region_radio(canal, {"region_radio": request.data.get("region_radio")})
        canal.modifie_par = request.user
        canal.save(update_fields=["region_radio", "modifie_par"])
        audit_log(request=request, action_code="MODIFICATION", objet_type="CanalAlerte", objet_id=canal.id,
                  commentaire=f"{canal} : région radio « {canal.region_radio or 'par défaut'} ».",
                  institution=institution)
        return Response(moyens_en_dict(institution, environment))


class CatalogueCanauxAlerteView(APIView):
    """Administrateur. GET ?region= : le catalogue. POST {region, id?, protocole, nom, cle?,
    departement?, description?, par_defaut?, repli?, actif?, region_radio?} : crée ou modifie un canal.
    DELETE ?id= : le supprime."""
    permission_classes = [IsAdministrator]

    def get(self, request):
        region = request.query_params.get("region") or "75"
        if region not in REGIONS:
            raise ValidationError({"region": "Région inconnue."})
        return Response(catalogue_en_dict(region, get_active_environment(request)))

    def post(self, request):
        environment = get_active_environment(request)
        existant = None
        if request.data.get("id"):
            existant = CanalAlerte.objects.filter(pk=request.data["id"], institution__isnull=True,
                                                  environment=environment).first()
            if existant is None:
                raise ValidationError({"id": "Canal inconnu."})
        region = existant.region_code if existant else request.data.get("region")
        if region not in REGIONS:
            raise ValidationError({"region": "Région inconnue."})
        protocole = existant.protocole if existant else request.data.get("protocole")
        if protocole not in PROTOCOLES:
            raise ValidationError({"protocole": "MESHCORE ou MESHTASTIC."})
        nom, cle = _lire_canal_saisi(request.data, protocole, existant=existant)
        if CanalAlerte.objects.filter(institution__isnull=True, region_code=region, environment=environment,
                                      protocole=protocole, nom__iexact=nom).exclude(
                pk=getattr(existant, "pk", None)).exists():
            raise ValidationError({"nom": "Ce canal existe déjà dans la région."})
        canal = existant or CanalAlerte(region_code=region, environment=environment, protocole=protocole)
        canal.nom = nom
        if cle is not None:
            canal.cle_hex = cle or None
        if "departement" in request.data:
            dep = str(request.data.get("departement") or "")
            from .models import Departement
            if dep and not Departement.objects.filter(code=dep, region_code=region).exists():
                raise ValidationError({"departement": "Un département de la région."})
            canal.departement_code = dep
        if "description" in request.data:
            canal.description = str(request.data.get("description") or "")[:200]
        for champ in ("par_defaut", "repli", "actif"):
            if champ in request.data:
                setattr(canal, champ, bool(request.data[champ]))
        _regler_region_radio(canal, request.data, creation=existant is None)
        canal.modifie_par = request.user
        canal.save()
        audit_log(request=request, action_code="MODIFICATION" if existant else "CREATION", objet_type="CanalAlerte",
                  objet_id=canal.id, commentaire=f"Catalogue des alertes radio ({REGIONS.get(region, region)}) : {canal}.")
        return Response(catalogue_en_dict(region, environment))

    def delete(self, request):
        environment = get_active_environment(request)
        canal = CanalAlerte.objects.filter(pk=request.query_params.get("id"), institution__isnull=True,
                                           environment=environment).first()
        if canal is None:
            raise ValidationError({"id": "Canal inconnu."})
        region = canal.region_code
        audit_log(request=request, action_code="SUPPRESSION", objet_type="CanalAlerte", objet_id=canal.id,
                  commentaire=f"Catalogue des alertes radio ({REGIONS.get(region, region)}) : {canal} supprimé.")
        canal.delete()
        return Response(catalogue_en_dict(region, environment))


class PasserellesCatalogueView(APIView):
    """Administrateur. POST {region, protocole, canal?, passerelles: [id...]} : les passerelles d'un
    canal, ou (sans canal) la chaîne de la région, dans l'ordre."""
    permission_classes = [IsAdministrator]

    def post(self, request):
        environment = get_active_environment(request)
        canal = None
        if request.data.get("canal"):
            canal = CanalAlerte.objects.filter(pk=request.data["canal"], institution__isnull=True,
                                               environment=environment).first()
            if canal is None:
                raise ValidationError({"canal": "Canal inconnu."})
        region = canal.region_code if canal else request.data.get("region")
        protocole = canal.protocole if canal else request.data.get("protocole")
        if region not in REGIONS or protocole not in PROTOCOLES:
            raise ValidationError({"detail": "Région et protocole."})
        modele = CompagnonMeshCore if protocole == "MESHCORE" else CompagnonMeshtastic
        permises = {str(i) for i in modele.objects.filter(actif=True, environment=environment).values_list("pk", flat=True)}
        radios = _radios_par_ids(protocole, request.data.get("passerelles") or [], permises, environment)
        _remplacer_passerelles(canal, protocole, region, environment, radios)
        audit_log(request=request, action_code="MODIFICATION", objet_type="PasserelleAlerte", objet_id=getattr(canal, "id", None),
                  commentaire=f"Alertes radio ({REGIONS.get(region, region)}) : passerelles "
                              f"{'du canal ' + str(canal) if canal else 'de la région'} : "
                              f"{', '.join(c.nom for c in radios) or 'aucune'}.")
        return Response(catalogue_en_dict(region, environment))


def _preferences_en_dict(p):
    return {"application": p.application, "courriel": p.courriel, "radio": p.radio,
            "choix": [{"valeur": v, "libelle": l} for v, l in NiveauReceptionAlerte.choices]}


class MesPreferencesAlertesView(APIView):
    """GET / POST {application?, courriel?, radio?} : ce que je reçois des alertes automatiques,
    canal par canal (TOUT, EXCEPTIONNEL, RIEN)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        p = PreferencesAlertes.objects.filter(utilisateur=request.user).first() or PreferencesAlertes(
            utilisateur=request.user)
        return Response(_preferences_en_dict(p))

    def post(self, request):
        p, _ = PreferencesAlertes.objects.get_or_create(utilisateur=request.user)
        for canal in ("application", "courriel", "radio"):
            if canal in request.data:
                if request.data[canal] not in NiveauReceptionAlerte.values:
                    raise ValidationError({canal: "TOUT, EXCEPTIONNEL ou RIEN."})
                setattr(p, canal, request.data[canal])
        p.save()
        return Response(_preferences_en_dict(p))
