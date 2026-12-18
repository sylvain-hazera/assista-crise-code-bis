"""« Moyens d'alerte » d'une structure (canaux radio, passerelles de secours, essai) et choix de
réception de chacun (18/12/2026, core/alertes_radio.py)."""
import datetime

from django.utils import timezone
from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import alertes_radio
from .audit import audit_log
from .geo_reference import REGIONS
from .models import (
    AlerteNaturelle, CompagnonMeshCore, CompagnonMeshtastic, DiffusionAlerteRadio, MoyensAlerteRadio,
    NiveauReceptionAlerte, PasserelleAlerte, PreferencesAlertes,
)
from .permissions import get_active_environment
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


def _passerelle_en_dict(p, institution):
    c = p.compagnon
    return {"id": str(p.id), "compagnon": str(c.pk) if c else None, "nom": c.nom if c else "?",
            "etat": getattr(c, "dernier_etat", None), "ordre": p.ordre,
            "secours": p.ajoutee_par_id is not None,
            "a_nous": p.ajoutee_par_id == institution.pk}


def moyens_en_dict(institution, environment):
    moyens = alertes_radio.moyens_de(institution, environment)
    region = alertes_radio.region_de(institution)
    defaut = alertes_radio.canaux_par_defaut(institution)
    liste = {pr: [_passerelle_en_dict(p, institution) for p in PasserelleAlerte.objects.filter(
        region_code=region, protocole=pr, actif=True, environment=environment).select_related(
        "compagnon_meshcore", "compagnon_meshtastic")] for pr in PROTOCOLES}
    # Ses propres radios, qu'elle peut ajouter en secours.
    deja = {p["compagnon"] for pr in PROTOCOLES for p in liste[pr]}
    siennes = {
        "MESHCORE": [{"id": str(c.pk), "nom": c.nom} for c in CompagnonMeshCore.objects.filter(
            institution=institution, actif=True, environment=environment) if str(c.pk) not in deja],
        "MESHTASTIC": [{"id": str(c.pk), "nom": c.nom} for c in CompagnonMeshtastic.objects.filter(
            institution=institution, actif=True, environment=environment) if str(c.pk) not in deja],
    }
    repli = {pr: [c.nom for c in alertes_radio.passerelles(region, pr, environment, institution)
                  if str(c.pk) not in deja][:3] for pr in PROTOCOLES}
    depuis = timezone.now() - datetime.timedelta(days=7)
    diffusions = DiffusionAlerteRadio.objects.filter(environment=environment, region_code=region,
                                                     date_creation__gte=depuis).order_by("-date_creation")[:10]
    return {
        "institution": str(institution.pk),
        "region": {"code": region, "nom": REGIONS.get(region, "")},
        "meshcore": moyens.meshcore, "meshtastic": moyens.meshtastic, "niveau": moyens.niveau,
        "canaux": {"MESHCORE": alertes_radio.canaux(moyens, "MESHCORE"),
                   "MESHTASTIC": alertes_radio.canaux(moyens, "MESHTASTIC")},
        "canaux_par_defaut": defaut,
        "passerelles": liste, "repli": repli, "mes_radios": siennes,
        "apercu": _apercu(institution, environment),
        "diffusions": [alertes_radio.diffusion_en_dict(d) for d in diffusions],
    }


class MoyensAlerteView(APIView):
    """GET ?institution= : les moyens d'alerte radio de la structure.
    POST {institution, meshcore?, meshtastic?, niveau?, canaux_meshcore?, canaux_meshtastic?}."""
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
        for champ, protocole in (("canaux_meshcore", "MESHCORE"), ("canaux_meshtastic", "MESHTASTIC")):
            if champ in request.data:
                valeurs = request.data[champ] or []
                if not isinstance(valeurs, list):
                    raise ValidationError({champ: "Une liste de canaux."})
                propres = []
                for v in valeurs[:6]:
                    n = alertes_radio.normaliser_canal(protocole, str(v))
                    if n and n not in propres:
                        propres.append(n)
                # Les canaux par défaut ne sont pas figés : liste vide = suivre la région et le département.
                setattr(moyens, champ, [] if propres == alertes_radio.canaux_par_defaut(institution)[protocole]
                        else propres)
        moyens.modifie_par = request.user
        moyens.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="MoyensAlerteRadio", objet_id=moyens.id,
                  commentaire=f"Moyens d'alerte radio de {institution.nom} : MeshCore "
                              f"{'oui' if moyens.meshcore else 'non'}, Meshtastic {'oui' if moyens.meshtastic else 'non'}, "
                              f"niveau {moyens.niveau}.", institution=institution)
        return Response(moyens_en_dict(institution, environment))


class EssaiAlerteRadioView(APIView):
    """POST {institution, protocole?} : un message d'essai sur chaque canal choisi."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        institution = _institution(request, request.data.get("institution"), ecriture=True)
        environment = get_active_environment(request)
        if environment != "PROD":
            raise ValidationError({"detail": "Pas d'émission radio depuis la démonstration."})
        protocole = request.data.get("protocole") or None
        if protocole is not None and protocole not in PROTOCOLES:
            raise ValidationError({"protocole": "MESHCORE ou MESHTASTIC."})
        faites = alertes_radio.essai(institution, environment, protocole)
        audit_log(request=request, action_code="CREATION", objet_type="DiffusionAlerteRadio",
                  objet_id=faites[0].id if faites else None,
                  commentaire=f"Essai d'alerte radio de {institution.nom} sur {len(faites)} canal(aux).",
                  institution=institution)
        return Response({"diffusions": [alertes_radio.diffusion_en_dict(d) for d in faites],
                         **moyens_en_dict(institution, environment)})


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
        modele = CompagnonMeshCore if protocole == "MESHCORE" else CompagnonMeshtastic
        compagnon = modele.objects.filter(pk=request.data.get("compagnon"), institution=institution).first()
        if compagnon is None:
            raise ValidationError({"compagnon": "Une radio de votre structure."})
        region = alertes_radio.region_de(institution)
        if not region:
            raise ValidationError({"detail": "Région de la structure inconnue."})
        dernier = (PasserelleAlerte.objects.filter(region_code=region, protocole=protocole, environment=environment)
                   .order_by("-ordre").first())
        champ = "compagnon_meshcore" if protocole == "MESHCORE" else "compagnon_meshtastic"
        p, _ = PasserelleAlerte.objects.get_or_create(
            region_code=region, protocole=protocole, environment=environment, **{champ: compagnon},
            defaults={"ordre": (dernier.ordre + 1) if dernier else 0, "ajoutee_par": institution})
        if not p.actif:
            p.actif = True
            p.save(update_fields=["actif"])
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
