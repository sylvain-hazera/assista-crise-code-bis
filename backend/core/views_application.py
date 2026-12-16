"""Ce que l'application mobile demande au serveur, et rien que cela.

À part de `views.py` : ces vues ne servent qu'à un client, le téléphone, et tiennent sur une
page. Les y noyer ferait chercher « comment l'application sait-elle qu'un message est lu »
dans vingt-quatre mille lignes.

Toutes exigent un compte, et aucune ne lit ni n'écrit pour quelqu'un d'autre que l'appelant :
il n'y a pas d'identifiant de personne dans leurs paramètres, donc rien à deviner.
"""
import datetime
import uuid

from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from . import notifications_application as moteur
from .models import (
    CampagneDisponibilite, CibleCampagne, DemandeMobilisation, NotificationApplication,
    StatutCampagne,
)
from .permissions import get_active_environment
from .serializers import NotificationApplicationSerializer


def _uuids(valeurs):
    """Les identifiants bien formés, les autres ignorés : un accusé mal écrit ne doit pas
    faire échouer ceux qui l'accompagnent."""
    bons = []
    for valeur in valeurs if isinstance(valeurs, (list, tuple)) else []:
        try:
            bons.append(uuid.UUID(str(valeur)))
        except (TypeError, ValueError):
            continue
    return bons


class MonAppareilView(APIView):
    """Le téléphone se présente (POST) ou prend congé (DELETE).

    Appelé à chaque ouverture : c'est ce qui tient à jour « l'application peut joindre cette
    personne », sur quoi repose la portée annoncée du canal Application."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        installation = str(request.data.get("installation") or "").strip()
        if len(installation) < 16:
            return Response({"error": "Identifiant d'installation manquant."},
                            status=status.HTTP_400_BAD_REQUEST)
        from .web_push import AbonnementRefuse
        try:
            appareil = moteur.enregistrer_appareil(
                request.user, installation,
                plateforme=str(request.data.get("plateforme") or ""),
                version=str(request.data.get("version") or ""),
                notifications_autorisees=request.data.get("notifications_autorisees", True),
                # Application web : l'abonnement aux notifications poussées (absent ailleurs).
                abonnement_push=request.data.get("abonnement_push"),
                application=str(request.data.get("application") or ""),
            )
        except AbonnementRefuse as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        # Tablette déclarée perdue (04/12/2026) : l'ordre d'effacer passe dès l'ouverture.
        return Response({"id": appareil.id, "dernier_contact": appareil.dernier_contact,
                         "effacer": appareil.perdu_le is not None})

    def delete(self, request):
        installation = str(request.data.get("installation")
                           or request.query_params.get("installation") or "")
        moteur.oublier_appareil(request.user, installation)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MesNotificationsView(APIView):
    """Mes notifications récentes, la plus neuve d'abord.

    Lire cette liste n'accuse RIEN : c'est le téléphone qui dit ensuite ce qu'il en a fait
    (`AccuserNotificationsView`). Déduire « remise » d'un simple appel ferait compter comme
    prévenue une personne dont l'application a planté avant d'afficher quoi que ce soit."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        depuis = timezone.now() - datetime.timedelta(days=moteur.FENETRE_JOURS)
        notifications = list(
            NotificationApplication.objects.filter(
                utilisateur=request.user, date_creation__gte=depuis,
            ).select_related("institution", "campagne")[:100]
        )
        campagnes = {n.campagne_id for n in notifications if n.campagne_id}
        cibles = {
            c.campagne_id: c
            for c in CibleCampagne.objects.filter(
                utilisateur=request.user, campagne_id__in=campagnes)
        }
        return Response(NotificationApplicationSerializer(
            notifications, many=True, context={"request": request, "cibles": cibles},
        ).data)


class AccuserNotificationsView(APIView):
    """Le téléphone dit où en sont des notifications : REMISE, VUE ou LUE."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        etape = str(request.data.get("etape") or "").upper()
        if etape not in (moteur.ETAPE_REMISE, moteur.ETAPE_VUE, moteur.ETAPE_LUE):
            return Response({"error": "Étape attendue : REMISE, VUE ou LUE."},
                            status=status.HTTP_400_BAD_REQUEST)
        avancees = moteur.accuser(request.user, _uuids(request.data.get("ids")), etape)
        return Response({"avancees": avancees})


class RepondreIndisponibleView(APIView):
    """« Je ne suis pas disponible sur cette période » — pour l'application ET pour le site.

    Le « oui » n'a pas de vue : il se dit en cochant des créneaux (`MesDisponibilitesView`),
    parce qu'un oui sans dates n'arme aucune garde."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from .campagnes_disponibilite import repondre_indisponible

        identifiants = _uuids([request.data.get("campagne")])
        campagne = CampagneDisponibilite.objects.filter(
            pk__in=identifiants, cibles__utilisateur=request.user,
        ).select_related("institution").first()
        # Même réponse que la campagne n'existe pas ou qu'on n'en soit pas la cible : ne pas
        # confirmer à qui devine un identifiant qu'il a deviné juste.
        if campagne is None:
            return Response({"error": "Cette demande ne vous est pas adressée."},
                            status=status.HTTP_404_NOT_FOUND)
        if campagne.statut == StatutCampagne.CLOTUREE:
            return Response({"error": "Cette demande est close : il n'y a plus à y répondre."},
                            status=status.HTTP_400_BAD_REQUEST)
        cible = repondre_indisponible(campagne, request.user)
        return Response({"etat": cible.etat, "creneaux_declares": cible.creneaux_declares,
                         "date_reponse": cible.date_reponse})


class MesMobilisationsView(APIView):
    """Les demandes de mobilisation adressées à l'appelant, pour qu'il présente son QR code.

    `DemandeMobilisationViewSet` est réservé aux acteurs institutionnels : un bénévole mobilisé
    n'y lit pas la demande qui le concerne, alors que c'est lui qui doit la montrer au bord de
    la route. Ici, rien que les siennes (`cible_utilisateur`), et rien que ce qu'il sait déjà :
    c'est le contenu de l'attestation qu'il a reçue.

    Le jeton est rendu : c'est ce que porte le QR code de son attestation. Le rendre à son
    titulaire ne donne rien de plus que le PDF — et le verdict d'un jeton ne révèle le nom et le
    lieu qu'à un compte connecté (`verdict_mobilisation`)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        demandes = DemandeMobilisation.objects.filter(
            cible_utilisateur=request.user, environment=get_active_environment(request),
            jeton_verification__isnull=False,
        ).select_related("crise", "institution_emettrice", "point_operationnel").order_by(
            "-date_creation")[:50]
        import base64

        from django.conf import settings

        from .attestation_mobilisation import generer_qr_image, url_verification

        def qr(demande):
            # La MÊME adresse et le MÊME dessin que sur l'attestation PDF : un QR code affiché
            # à l'écran doit se lire exactement comme celui du papier.
            adresse = url_verification(demande, settings.SERVER_URL)
            return adresse, base64.b64encode(generer_qr_image(adresse).getvalue()).decode("ascii")

        return Response([
            {
                **dict(zip(("adresse_verification", "qr_png"), qr(d))),
                "id": d.id,
                "crise_nom": d.crise.name,
                "institution_emettrice_nom": d.institution_emettrice.nom,
                "type_demande_libelle": d.get_type_demande_display(),
                "point_operationnel_nom": d.point_operationnel.nom if d.point_operationnel_id else None,
                "lieu_texte": d.lieu_texte,
                "statut": d.statut,
                "cible_utilisateur": request.user.id,
                "date_creation": d.date_creation,
                "jeton_verification": d.jeton_verification,
            }
            for d in demandes
        ])


# ── Coffre de la collectivité (04/12/2026, core/coffre_collectivite.py) ─────────────────────

def _mon_appareil(request, installation):
    from .models import AppareilMobile

    installation = str(installation or "").strip()
    if len(installation) < 16:
        return None
    return AppareilMobile.objects.filter(installation=installation[:64], utilisateur=request.user).first()


class MonCoffreView(APIView):
    """GET /api/mon-coffre/?installation=…&version=… : le coffre de la collectivité pour l'APK
    pilotage. Tablette perdue : `effacer`, rien d'autre. Même version : `inchange` (l'échéance
    repart quand même). Sinon le contenu entier, tracé à la main courante."""

    def get_permissions(self):
        from .permissions import IsInstitutionalActor
        return [IsInstitutionalActor()]

    def get(self, request):
        from . import coffre_collectivite
        from .audit import audit_log
        from .views_pcs import _institution, _nommer

        appareil = _mon_appareil(request, request.query_params.get("installation"))
        if appareil is None:
            return Response({"error": "Tablette inconnue : ouvrez l'application en ligne une première fois."},
                            status=status.HTTP_403_FORBIDDEN)
        if appareil.perdu_le is not None:
            return Response({"effacer": True})
        institution = _institution(request)
        maintenant = timezone.now()
        coffre = coffre_collectivite.contenu(request, institution, get_active_environment(request), _nommer(request))
        appareil.coffre_synchro_le = maintenant
        appareil.save(update_fields=["coffre_synchro_le"])
        expire = coffre_collectivite.echeance(maintenant)
        # En millisecondes aussi : l'APK compare sans bibliothèque de dates.
        horaires = {"genere_le": maintenant, "expire_le": expire,
                    "genere_le_ms": int(maintenant.timestamp() * 1000), "expire_le_ms": int(expire.timestamp() * 1000)}
        if request.query_params.get("version") == coffre["version"]:
            return Response({"inchange": True, "version": coffre["version"], **horaires})
        audit_log(request=request, action_code="TELECHARGEMENT", objet_type="CoffreCollectivite",
                  objet_id=appareil.id,
                  commentaire=f"Plan de « {institution.nom} » gardé hors ligne sur une tablette de pilotage")
        return Response({**coffre, **horaires})


class CoffreEffaceView(APIView):
    """POST /api/mon-coffre/efface/ {installation} : la tablette confirme l'effacement."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        appareil = _mon_appareil(request, request.data.get("installation"))
        if appareil is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        appareil.coffre_efface_le = timezone.now()
        appareil.save(update_fields=["coffre_efface_le"])
        return Response(status=status.HTTP_204_NO_CONTENT)


def _revoquer_sessions(utilisateur):
    """Les jetons de rafraîchissement de la personne passent en liste noire : la tablette volée
    ne peut plus renouveler sa session (l'accès en cours tombe à son expiration, une heure)."""
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

    n = 0
    for jeton in OutstandingToken.objects.filter(user=utilisateur, expires_at__gt=timezone.now()):
        _, cree = BlacklistedToken.objects.get_or_create(token=jeton)
        n += int(cree)
    return n


def _appareils_de_la_collectivite(request):
    from .models import AppareilMobile
    from .permissions import bureau_seul, institution_du_bureau
    from .views_pcs import _institution

    if bureau_seul(request):
        # Le bureau d'une association (16/12/2026) : les téléphones et tablettes de SES membres.
        institution = institution_du_bureau(request)
        if institution is None:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Vous n'êtes au bureau d'aucune association.")
        return institution, AppareilMobile.objects.filter(
            utilisateur__institutions__institution=institution,
            utilisateur__institutions__actif=True,
        ).distinct().select_related("utilisateur", "perdu_par")
    institution = _institution(request)
    return institution, AppareilMobile.objects.filter(utilisateur__institution=institution).select_related("utilisateur", "perdu_par")


#: Sans contact depuis plus longtemps, une installation passe dans « anciennes installations ».
INACTIF_APRES = datetime.timedelta(days=30)


def _poste_appareil(a):
    """PILOTAGE, INTERVENANT, NAVIGATEUR ou INCONNU (APK d'avant la 0.48.3, qui ne disait pas
    laquelle elle était). Une ancienne APK qui a déjà gardé le plan est forcément la pilotage."""
    app = a.application or ""
    if app.endswith(".pilotage"):
        return "PILOTAGE"
    if app.endswith(".intervenant"):
        return "INTERVENANT"
    if app.startswith("web.") or a.plateforme == "WEB":
        return "NAVIGATEUR"
    if a.coffre_synchro_le or a.perdu_le:
        return "PILOTAGE"
    return "INCONNU"


def _remplacee(a, appareils):
    """Une installation que la même personne a remplacée : une autre de la même application, sur
    la même plateforme, est apparue après son dernier contact (réinstallation, appli effacée,
    navigateur vidé). Une mise à jour, elle, garde son identifiant."""
    for b in appareils:
        if (b.id != a.id and b.utilisateur_id == a.utilisateur_id and b.plateforme == a.plateforme
                and (not a.application or not b.application or a.application == b.application)
                and b.date_creation > a.dernier_contact):
            return True
    return False


class AppareilsCollectiviteView(APIView):
    """GET /api/appareils-collectivite/ : les téléphones et tablettes des membres de la
    collectivité, avec l'état de leur coffre (04/12/2026). Chaque ligne dit quelle application
    s'est présentée (`poste`) et si elle est encore en service (`active`) : une installation
    remplacée ou muette depuis 30 jours ne l'est plus (05/12/2026)."""

    def get_permissions(self):
        from .permissions import IsInstitutionalActorOrBureau
        return [IsInstitutionalActorOrBureau()]   # le bureau d'une association aussi (16/12/2026)

    def get(self, request):
        from . import coffre_collectivite
        from .views_pcs import _nommer

        _, appareils = _appareils_de_la_collectivite(request)
        appareils = list(appareils)
        nommer = _nommer(request)
        maintenant = timezone.now()
        lignes = []
        for a in appareils:
            if a.perdu_le and a.coffre_efface_le and a.coffre_efface_le >= a.perdu_le:
                etat = "EFFACE"
            elif a.perdu_le:
                etat = "PERDU"
            elif a.coffre_synchro_le:
                etat = "COFFRE"
            else:
                etat = "SANS_COFFRE"
            remplacee = _remplacee(a, appareils)
            # Une tablette perdue reste en vue tant que son plan n'est pas effacé.
            active = etat == "PERDU" or (not remplacee and maintenant - a.dernier_contact <= INACTIF_APRES)
            lignes.append({
                "id": a.id, "titulaire": nommer(a.utilisateur), "moi": a.utilisateur_id == request.user.id,
                "plateforme": a.plateforme, "version": a.version, "application": a.application,
                "poste": _poste_appareil(a), "active": active, "remplacee": remplacee,
                "date_creation": a.date_creation, "dernier_contact": a.dernier_contact,
                "coffre_synchro_le": a.coffre_synchro_le,
                # Plan effacé : plus d'échéance à annoncer.
                "coffre_expire_le": (coffre_collectivite.echeance(a.coffre_synchro_le)
                                     if a.coffre_synchro_le and etat != "EFFACE" else None),
                "perdu_le": a.perdu_le, "perdu_par": nommer(a.perdu_par) if a.perdu_par_id else "",
                "coffre_efface_le": a.coffre_efface_le, "etat": etat,
            })
        lignes.sort(key=lambda l: (l["titulaire"].lower(), -l["dernier_contact"].timestamp()))
        return Response(lignes)


class AppareilCollectiviteView(APIView):
    """DELETE /api/appareils-collectivite/<id>/ : retirer de la liste une ancienne installation
    (05/12/2026). Refusé pour une tablette perdue dont le plan n'est pas effacé : l'ordre
    d'effacer partirait avec la ligne. Un appareil encore en service revient à son prochain
    contact, et il ne reçoit plus de notifications d'ici là."""

    def get_permissions(self):
        from .permissions import IsInstitutionalActorOrBureau
        return [IsInstitutionalActorOrBureau()]   # le bureau d'une association aussi (16/12/2026)

    def delete(self, request, pk):
        from django.shortcuts import get_object_or_404
        from .audit import audit_log

        institution, appareils = _appareils_de_la_collectivite(request)
        appareil = get_object_or_404(appareils, pk=pk)
        if appareil.perdu_le and not (appareil.coffre_efface_le and appareil.coffre_efface_le >= appareil.perdu_le):
            return Response({"error": "Tablette déclarée perdue : elle reste dans la liste jusqu'à l'effacement de son plan."},
                            status=status.HTTP_409_CONFLICT)
        ident = appareil.id
        appareil.delete()
        audit_log(request=request, action_code="SUPPRESSION", objet_type="AppareilMobile", objet_id=ident,
                  commentaire=f"Ancienne installation retirée de la liste des tablettes ({institution.nom})",
                  institution=institution)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AppareilPerduView(APIView):
    """POST /api/appareils-collectivite/<id>/perdu/ : déclarer perdue (ou volée) une tablette
    d'un membre de la collectivité. DELETE : annuler, tant que l'effacement n'est pas confirmé.
    Tracé à la main courante ; les sessions du titulaire sont révoquées."""

    def get_permissions(self):
        from .permissions import IsInstitutionalActorOrBureau
        return [IsInstitutionalActorOrBureau()]   # le bureau d'une association aussi (16/12/2026)

    def _appareil(self, request, pk):
        from django.shortcuts import get_object_or_404
        institution, appareils = _appareils_de_la_collectivite(request)
        return institution, get_object_or_404(appareils, pk=pk)

    def post(self, request, pk):
        from .audit import audit_log

        institution, appareil = self._appareil(request, pk)
        if appareil.perdu_le is None:
            appareil.perdu_le, appareil.perdu_par, appareil.coffre_efface_le = timezone.now(), request.user, None
            appareil.save(update_fields=["perdu_le", "perdu_par", "coffre_efface_le"])
            revoques = _revoquer_sessions(appareil.utilisateur)
            audit_log(request=request, action_code="MODIFICATION", objet_type="AppareilMobile", objet_id=appareil.id,
                      commentaire=f"Appareil déclaré perdu ({institution.nom}) : coffre à effacer, "
                                  f"{revoques} session(s) révoquée(s)", institution=institution)
        return Response({"perdu_le": appareil.perdu_le})

    def delete(self, request, pk):
        from .audit import audit_log

        institution, appareil = self._appareil(request, pk)
        if appareil.coffre_efface_le is not None:
            return Response({"error": "Le coffre est déjà effacé : rien à annuler."}, status=status.HTTP_409_CONFLICT)
        if appareil.perdu_le is not None:
            appareil.perdu_le = appareil.perdu_par = None
            appareil.save(update_fields=["perdu_le", "perdu_par"])
            audit_log(request=request, action_code="MODIFICATION", objet_type="AppareilMobile", objet_id=appareil.id,
                      commentaire=f"Appareil retrouvé ({institution.nom}) : effacement annulé", institution=institution)
        return Response(status=status.HTTP_204_NO_CONTENT)


class RadioParInternetView(APIView):
    """Messages de canal reçus par le serveur, pour la messagerie radio de l'APK (04/12/2026).

    Constat du 04/12/2026 : la radio du bureau n'entend presque rien sur l'air ; ce qui arrive sur
    Fr_BlaBla ou Fr_Tech passe par Internet (MQTT Gaulix, observateurs MeshCore) et le serveur
    l'enregistre, mais l'APK ne voyait que ce que sa radio captait. Demande de Sylvain : les
    remettre à l'APK par la synchro, marqués « via Internet ». Rien n'est réémis sur l'air.

    GET ?protocole=MESHTASTIC|MESHCORE&canaux=Fr_Tech,Fr_BlaBla&depuis_ms=…
    - seulement les canaux nommés (ceux de la radio de la tablette), communautaires ou de
      l'institution de l'appelant, jamais un canal d'équipe (il a sa messagerie à lui) ;
    - au plus `FENETRE` en arrière et `MAX` messages, du plus ancien au plus récent.
    Rend {messages: [{id, canal, de, auteur, texte, recu_le_ms}], maintenant_ms}."""
    MAX = 200
    FENETRE = datetime.timedelta(hours=24)

    def get_permissions(self):
        from .permissions import IsInstitutionalActor
        return [IsInstitutionalActor()]

    def get(self, request):
        from django.db.models import Q

        from .models import (CanalMeshCore, CanalMeshtastic, ContactMeshtastic, DirectionMessageMesh,
                             MessageCanalMeshCore, MessageCanalMeshtastic)

        protocole = (request.query_params.get("protocole") or "").upper()
        if protocole not in ("MESHTASTIC", "MESHCORE"):
            return Response({"error": "protocole : MESHTASTIC ou MESHCORE."}, status=status.HTTP_400_BAD_REQUEST)
        maintenant = timezone.now()
        noms = {n.strip().lstrip("#").lower() for n in (request.query_params.get("canaux") or "").split(",") if n.strip()}
        if not noms:
            return Response({"messages": [], "maintenant_ms": int(maintenant.timestamp() * 1000)})
        depuis = maintenant - self.FENETRE
        try:
            ms = int(request.query_params.get("depuis_ms") or 0)
            if ms > 0:
                depuis = max(depuis, datetime.datetime.fromtimestamp(ms / 1000, tz=datetime.timezone.utc))
        except (TypeError, ValueError, OverflowError, OSError):
            pass

        modele_canal, modele_msg = ((CanalMeshtastic, MessageCanalMeshtastic) if protocole == "MESHTASTIC"
                                    else (CanalMeshCore, MessageCanalMeshCore))
        institution_id = getattr(request.user, "institution_id", None)
        # Noms de canal en clair (un nom de canal radio est public) : jamais une colonne chiffrée.
        canaux = {c.id: c.nom for c in modele_canal.objects.filter(actif=True, equipe__isnull=True)
                  .filter(Q(institution__isnull=True) | Q(institution_id=institution_id))
                  if c.nom.lstrip("#").lower() in noms}
        if not canaux:
            return Response({"messages": [], "maintenant_ms": int(maintenant.timestamp() * 1000)})
        qs = (modele_msg.objects.filter(environment=get_active_environment(request), canal_id__in=canaux,
                                        direction=DirectionMessageMesh.ENTRANT, date_creation__gt=depuis)
              .select_related("expediteur").order_by("date_creation")[: self.MAX])
        lus = list(qs)
        noms_noeuds = {}
        if protocole == "MESHTASTIC":
            nums = {m.contact_node_num for m in lus if m.contact_node_num}
            # long_name est chiffré : filtré sur node_num (en clair) seulement, le reste en Python.
            for contact in ContactMeshtastic.objects.filter(node_num__in=nums).only("node_num", "long_name"):
                if contact.long_name:
                    noms_noeuds.setdefault(contact.node_num, contact.long_name)
        messages = []
        for m in lus:
            num = getattr(m, "contact_node_num", None)
            auteur = noms_noeuds.get(num) or (m.expediteur.get_full_name() if m.expediteur_id else "") or ""
            messages.append({
                "id": str(m.id), "canal": canaux[m.canal_id],
                "de": f"!{num:08x}" if num else None, "auteur": auteur,
                "texte": m.contenu, "recu_le_ms": int(m.date_creation.timestamp() * 1000),
            })
        return Response({"messages": messages, "maintenant_ms": int(maintenant.timestamp() * 1000)})
