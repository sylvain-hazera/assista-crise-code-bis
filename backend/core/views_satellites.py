# Satellites : enrôlement, versions, synchronisation et conflits.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.apps import apps
from rest_framework.decorators import action
from rest_framework import viewsets, status, permissions, mixins
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
import datetime
import secrets
from .audit import audit_log
from .perimetre_admin import admin_sans_filtre, institution_regardee, institutions_visibles
from .permissions import (
    est_administrateur_reel,
    IsInstitutionalActor,
    IsInstitutionalActorOrBureau,
    IsAdministrator,
    DenyInDemo,
    get_active_environment,
    mask_email,
    mask_phone,
    nom_affichable,
)
from .zone_scoping import SECTEUR_CHAMP_PAR_NIVEAU, filter_queryset_to_viewer_zone
from django.contrib.gis.geos import GEOSGeometry
from .views_socle import (
    EnvironmentScopedViewSetMixin,
    _crisis_zone_resolver,
    _resolve_institution_or_400,
    _information_zone_resolver,
    _haversine_km,
    _logger_sync,
)
from .crypto_fields import empreinte_jeton
from .models import (
    Environment,
    UserRole,
    VisibiliteOffre,
    Institution,
    ContactInstitution,
    ImplicationInstitution,
    TypeImplication,
    StatutImplication,
    User,
    Crisis,
    Request,
    Offer,
    Information,
    CompagnonMeshCore,
    NoeudMeshUtilisateur,
    DirectionMessageMesh,
    StatutMessageMesh,
    CompagnonMeshtastic,
    NoeudUtilisateurMeshtastic,
    Satellite,
    JetonEnrolementSatellite,
    ProfilSatellite,
    StatutEnrolementSatellite,
    VersionSatellite,
    MiseAJourSatellite,
    StatutMiseAJour,
    ConflitSynchronisation,
    StatutConflitSynchronisation,
    ModeleSynchronisable,
    Notification,
    Dossier,
    Mission,
    AuditLog,
    Team,
    CandidatureAssociation,
    Commune,
    Habitation,
)
from .serializers import (
    SatelliteSerializer,
    VersionSatelliteSerializer,
    MiseAJourSatelliteSerializer,
    JetonEnrolementSatelliteSerializer,
    ConflitSynchronisationSerializer,
)
from django.shortcuts import get_object_or_404


def _communes_visibles_supervision(request):
    """Codes commune INSEE visibles par l'appelant pour la vue de supervision inter-
    collectivités (voir SatelliteViewSet.supervision et le cadrage "Chantier B" section 5) —
    plus large que filter_queryset_to_viewer_zone (limité à SA PROPRE zone) : une institution
    EPCI/département/région voit automatiquement toutes ses communes membres (mêmes champs
    dénormalisés que zone_scoping.py), une institution communale voit en plus les communes
    proches (approximation par distance de centroïde — le référentiel Commune ne conserve pas
    de géométrie précise, voir son docstring et SATELLITE_SUPERVISION_RAYON_LIMITROPHE_KM).
    None = pas de filtre (administrateur, voit tout) ; ensemble vide = rien de visible (institution
    sans commune connue) — jamais None par défaut faute de zone résolvable."""
    if admin_sans_filtre(request):
        return None
    institution = institution_regardee(request)
    if institution is None or not institution.commune_code:
        return set()

    niveau = institution.secteur_niveau_effectif
    if niveau == 'epci' and institution.epci_code:
        return set(Commune.objects.filter(epci_code=institution.epci_code).values_list('code', flat=True))
    if niveau == 'departement' and institution.departement_code:
        return set(Commune.objects.filter(departement_code=institution.departement_code).values_list('code', flat=True))
    if niveau == 'region' and institution.region_code:
        return set(Commune.objects.filter(region_code=institution.region_code).values_list('code', flat=True))
    if niveau == 'commune':
        propre = Commune.objects.filter(code=institution.commune_code).first()
        visibles = {institution.commune_code}
        if propre and propre.centre_latitude is not None and propre.centre_longitude is not None:
            candidates = Commune.objects.filter(departement_code=propre.departement_code).exclude(
                code=propre.code
            ).exclude(centre_latitude__isnull=True).exclude(centre_longitude__isnull=True)
            rayon = settings.SATELLITE_SUPERVISION_RAYON_LIMITROPHE_KM
            for commune in candidates:
                if _haversine_km(
                    propre.centre_latitude, propre.centre_longitude, commune.centre_latitude, commune.centre_longitude
                ) <= rayon:
                    visibles.add(commune.code)
        return visibles
    return set()


def _payload_donnees_mutable(obj, nom_modele):
    """Payload d'un objet MUTABLE (Dossier/Mission) pour le pull central -> local
    (SatelliteViewSet.donnees) — même extraction de champs que sync_outbox.construire_payload
    (payload sortant), plus `id`/`modifie_le` que le sens sortant n'a jamais besoin d'envoyer
    (gérés par le central côté sortant) mais dont le satellite a explicitement besoin ici pour
    poser une `version_de_base` correcte sur ses prochaines écritures locales."""
    from .sync_outbox import construire_payload
    payload = construire_payload(obj, nom_modele)
    payload["id"] = str(obj.id)
    payload["modifie_le"] = obj.modifie_le.isoformat()
    payload["environment"] = obj.environment
    return payload


def _notifier_conflit_synchronisation(satellite, nom_modele, objet_id):
    """Prévient les contacts actifs de l'institution du satellite — jamais résolu tout seul,
    voir ConflitSynchronisation.__doc__ : quelqu'un doit trancher explicitement."""
    destinataires = ContactInstitution.objects.filter(
        institution=satellite.institution, actif=True,
    ).select_related('utilisateur')
    for contact in destinataires:
        Notification.objects.create(
            utilisateur=contact.utilisateur,
            titre="Conflit de synchronisation satellite",
            message=(
                f"Le satellite {satellite.nom} a tenté de synchroniser un {nom_modele} "
                f"({objet_id}) déjà modifié côté central depuis sa dernière prise de contact. "
                f"Un arbitrage est nécessaire avant que cette modification ne soit appliquée."
            ),
            environment=satellite.environment,
        )


def _portee_evenement_satellite(satellite, nom_modele, payload, objet):
    """(environnement, motif de refus) d'un événement reçu d'un satellite (22/12/2026).

    - Un satellite n'écrit que chez lui (core/sync_pieces.dans_le_perimetre) : ses identifiants
      tiennent dans un fichier chez un tiers.
    - La zone est celle de la crise, du dossier ou du bien visé : un exercice mené sur un
      satellite arrivait en production."""
    from .sync_pieces import dans_le_perimetre, situation

    def lie(modele, cle):
        ident = getattr(objet, cle, None) or payload.get(cle)
        return apps.get_model('core', modele).objects.filter(pk=ident).first() if ident else None

    from . import sync_stock
    crise = Crisis.objects.filter(pk=payload["crise_id"]).values_list("environment", flat=True).first() \
        if payload.get("crise_id") else None
    if nom_modele in sync_stock.CHAMPS:
        # Le stock a son propre contrôle (celui de l'institution du satellite, plus bas) ; la crise
        # n'y est qu'un renseignement.
        return crise or satellite.environment, None
    # Le dossier ou le bien de l'objet, qu'il existe déjà ou non (23/12/2026) : un commentaire
    # renvoyé une seconde fois ne se situait plus que par lui-même.
    parent = lie("Dossier", "dossier_id") or lie("Habitation", "habitation_id")
    canal = lie("CanalMeshCore" if nom_modele == "MessageCanalMeshCore" else "CanalMeshtastic", "canal_id")
    # La radio d'un message doit être une radio du satellite (23/12/2026) : sinon un message
    # sortant déposé par synchronisation partait par la radio du central ou d'une autre structure.
    if payload.get("compagnon_id") or getattr(objet, "compagnon_id", None):
        from .acces_radio import q_radios_du_satellite
        modele_radio = CompagnonMeshCore if nom_modele == "MessageMeshLog" else CompagnonMeshtastic
        radio = getattr(objet, "compagnon_id", None) or payload.get("compagnon_id")
        if not modele_radio.objects.filter(q_radios_du_satellite(satellite)).filter(pk=radio).exists():
            return satellite.environment, "Cette radio n'est pas tenue par le satellite."
        radio_du_satellite = True
    else:
        radio_du_satellite = False
    # L'équipe, la demande, l'information visées se situent aussi (23/12/2026) : seuls la crise,
    # la commune et l'institution de l'événement étaient vérifiées.
    lies = [lie("Team", "equipe_id"), lie("Request", "demande_id"), lie("Information", "information_id")]
    lieux = [situation(o) for o in (objet, parent, canal) if o is not None]
    crise_visee = payload.get("crise_id") or getattr(objet, "crise_id", None) or getattr(parent, "crise_id", None)
    for o in lies:
        if o is not None:
            lieu = situation(o)
            lieu["crise"] = lieu["crise"] or getattr(o, "crisis_id", None)
            if isinstance(o, Team) and crise_visee and o.assigned_crises.filter(pk=crise_visee).exists():
                # L'équipe d'une autre structure engagée sur la crise : située par la crise.
                lieu["crise"] = crise_visee
            lieux.append(lieu)
    # Ce que l'événement annonce lui-même ; la crise de son dossier ou de son bien est déjà vue.
    vues = {str(l["crise"]) for l in lieux if l["crise"]}
    lieux.append({"crise": None if str(payload.get("crise_id")) in vues else payload.get("crise_id"), "commune": payload.get("commune_code"),
                  "institution": payload.get("institution_id"), "environment": None})
    # La crise visée ET celle de l'objet existant doivent être chez lui.
    for lieu in lieux:
        if not dans_le_perimetre(satellite, **{c: lieu[c] for c in ("crise", "commune", "institution")}):
            return satellite.environment, "Cet élément n'est pas dans le périmètre du satellite."
    # Rien ne situe l'événement : refusé plutôt qu'accepté (23/12/2026). Les types de bien sont
    # un référentiel commun, au même identifiant partout.
    if nom_modele != "TypeBien" and not radio_du_satellite \
            and not any(l["crise"] or l["commune"] or l["institution"] for l in lieux):
        return satellite.environment, "Rien ne situe cet élément (crise, commune, institution, radio ou canal)."
    environments = [l["environment"] for l in lieux if l["environment"]]
    return (environments[0] if environments else crise) or satellite.environment, None


#: Les champs « qui l'a fait » d'un événement de synchronisation.
CHAMPS_AUTEUR_SYNCHRONISATION = ("auteur_id", "expediteur_id", "declare_par_id", "evalue_par_id", "traite_par_id")


def _auteurs_du_satellite(satellite, nom_modele, payload):
    """Un satellite n'attribue un geste qu'à un compte de son institution (23/12/2026) ; sinon le
    geste est attribué à son compte de service. Un message ENTENDU garde le porteur du nœud qui
    l'a émis : c'est lui, quelle que soit sa structure. Le contenu n'est jamais touché."""
    from .acces_radio import institutions_de as institutions_radio

    for champ in CHAMPS_AUTEUR_SYNCHRONISATION:
        ident = payload.get(champ)
        if not ident:
            continue
        compte = User.objects.filter(pk=ident).first()
        if compte is not None and (compte.pk == satellite.compte_service_id
                                   or satellite.institution_id in institutions_radio(compte)):
            continue
        if compte is not None and champ == "expediteur_id" and payload.get("direction") == DirectionMessageMesh.ENTRANT:
            if payload.get("contact_pubkey_hex") and NoeudMeshUtilisateur.objects.filter(
                    utilisateur=compte, pubkey_hex=str(payload["contact_pubkey_hex"]).lower()).exists():
                continue
            if payload.get("contact_node_num") is not None and NoeudUtilisateurMeshtastic.objects.filter(
                    utilisateur=compte, node_num=payload["contact_node_num"]).exists():
                continue
        payload[champ] = satellite.compte_service_id
    return payload


def _deja_le_contenu(objet, nom_modele, payload) -> bool:
    """L'objet porte déjà, champ pour champ, ce que l'événement apporte (rejeu)."""
    from .sync_outbox import construire_payload
    try:
        actuel = construire_payload(objet, nom_modele)
    except Exception:  # noqa: BLE001
        return False

    def norme(valeur):
        if isinstance(valeur, str):
            try:
                return GEOSGeometry(valeur).wkt if valeur.lstrip().startswith("{") else valeur
            except Exception:  # noqa: BLE001
                return valeur
        return None if valeur is None else str(valeur)

    return bool(payload) and all(norme(actuel.get(c)) == norme(v) for c, v in payload.items())


def _appliquer_evenement_synchronisation(satellite, evenement, request):
    """Applique (ou met en conflit) un événement de synchronisation local -> central — voir
    SatelliteViewSet.synchroniser et core/sync_outbox.py pour le contexte complet. Ne lève
    jamais : toute erreur devient un résultat "erreur" pour ne pas bloquer les événements
    suivants du même lot."""
    from .sync_outbox import APPEND_ONLY, CHAMPS_PAR_MODELE, MUTABLE, construire_payload

    evenement_id = evenement.get('id')
    nom_modele = evenement.get('modele')
    try:
        objet_id = evenement['objet_id']
        payload = dict(evenement['payload'])
    except (KeyError, TypeError):
        return {"id": evenement_id, "resultat": "erreur", "detail": "Événement incomplet."}

    if nom_modele not in ModeleSynchronisable.values:
        return {"id": evenement_id, "resultat": "erreur", "detail": f"Modèle non synchronisable : {nom_modele}."}
    ModeleClasse = apps.get_model('core', nom_modele)

    auteur_local = evenement.get('auteur_local_email') or 'auteur local inconnu'

    if nom_modele == "CandidatureAssociation":
        return _appliquer_decision_candidature(satellite, evenement, objet_id, payload, request)

    # Seulement les champs prévus : tout autre passait par `setattr` (22/12/2026).
    # `catalogue_cle` n'est pas un champ : core/sync_stock.preparer y retrouve le catalogue.
    from . import sync_liens
    prevus = set(CHAMPS_PAR_MODELE[nom_modele]) | sync_liens.champs_en_plus(nom_modele) | ({"catalogue_cle"} if nom_modele == "ArticleStock" else set())
    payload = {c: v for c, v in payload.items() if c in prevus}
    # Message radio SORTANT encore EN_ATTENTE (23/12/2026) : laissé tel quel, exprès. En ligne,
    # le pont du satellite ne lit que la file du central ; un message tapé sur le site local doit
    # donc y attendre son émission. Le satellite envoie désormais l'état LOCAL du message au moment
    # de la remontée (synchroniser_sortant) : ce que son pont a déjà émis hors ligne arrive ENVOYE.
    # La radio est contrôlée plus bas (_portee_evenement_satellite : une radio du satellite).
    try:
        with transaction.atomic():
            existant = ModeleClasse.objects.filter(pk=objet_id).first()
            payload = sync_liens.recevoir_au_central(nom_modele, payload, existant)
            environnement, refus = _portee_evenement_satellite(satellite, nom_modele, payload, existant)
            if evenement.get("environment") == Environment.DEMO:
                # Un exercice reste un exercice (23/12/2026) ; se dire en production ne gagne rien.
                environnement = Environment.DEMO
            payload = _auteurs_du_satellite(satellite, nom_modele, payload)
            if refus:
                _logger_sync.warning("Synchronisation du satellite %s refusée (%s %s) : %s",
                                     satellite.nom, nom_modele, objet_id, refus)
                return {"id": evenement_id, "resultat": "erreur", "detail": refus}
            if nom_modele in APPEND_ONLY:
                from . import sync_stock
                if nom_modele in sync_stock.CHAMPS:
                    # Stock tenu sur le satellite : le catalogue se retrouve par son nom, un lien
                    # inconnu ici est laissé vide, et le satellite ne remonte que le stock de SON
                    # institution -- jamais celui d'une autre.
                    payload = sync_stock.preparer(nom_modele, payload)
                    proprietaire = (payload.get("institution_id") if nom_modele != "MouvementStock" else str(
                        apps.get_model("core", "ArticleStock").objects.filter(pk=payload.get("article_id")).values_list("institution_id", flat=True).first() or ""))
                    if str(proprietaire) != str(satellite.institution_id):
                        return {"id": evenement_id, "resultat": "erreur", "detail": "Ce stock n'est pas celui de l'institution du satellite."}
                zone = {"environment": environnement} if hasattr(ModeleClasse, "environment") else {}
                _, cree = ModeleClasse.objects.get_or_create(id=objet_id, defaults={**payload, **zone})
                if cree and nom_modele in sync_stock.CHAMPS:
                    sync_stock.apres(nom_modele, objet_id)
                if cree and nom_modele == "BesoinDossier":
                    from .besoins_moyens import recu_d_un_satellite
                    recu_d_un_satellite(objet_id)
                resultat = "applique" if cree else "deja_applique"
                if cree:
                    audit_log(
                        request=request, action_code="CREATION", objet_type=nom_modele, objet_id=objet_id,
                        commentaire=f"Reçu par synchronisation du satellite {satellite.nom} (auteur local : {auteur_local}).",
                    )
                return {"id": evenement_id, "resultat": resultat}

            # MUTABLE (Dossier, Mission) : conflit possible, voir la docstring du module sync_outbox.
            objet_existant = existant
            if objet_existant is None:
                cree = ModeleClasse.objects.create(id=objet_id, environment=environnement, **payload)
                if nom_modele == "MarqueurTerrain":
                    # Reçu par la radio d'un satellite : la régulation du central est prévenue à son tour.
                    from .marqueurs_terrain import prevenir_regulation
                    transaction.on_commit(lambda: prevenir_regulation(cree))
                audit_log(
                    request=request, action_code="CREATION", objet_type=nom_modele, objet_id=objet_id,
                    commentaire=f"Créé par synchronisation du satellite {satellite.nom} (auteur local : {auteur_local}).",
                )
                return {"id": evenement_id, "resultat": "applique", "detail": "créé côté central",
                        "modifie_le": cree.modifie_le.isoformat() if getattr(cree, "modifie_le", None) else None}

            version_centrale = objet_existant.modifie_le.isoformat() if objet_existant.modifie_le else None
            if evenement.get('version_de_base') != version_centrale and _deja_le_contenu(objet_existant, nom_modele, payload):
                # Rejeu d'un événement déjà appliqué (réponse perdue) : pas un conflit (23/12/2026).
                return {"id": evenement_id, "resultat": "deja_applique", "modifie_le": version_centrale}
            if evenement.get('version_de_base') != version_centrale:
                ConflitSynchronisation.objects.create(
                    satellite=satellite, modele=nom_modele, objet_id=objet_id,
                    payload_local=payload,
                    etat_central_au_conflit=construire_payload(objet_existant, nom_modele),
                    environment=satellite.environment,
                )
                _notifier_conflit_synchronisation(satellite, nom_modele, objet_id)
                return {"id": evenement_id, "resultat": "conflit", "detail": "version centrale différente"}

            for champ, valeur in payload.items():
                setattr(objet_existant, champ, valeur)
            objet_existant.save()
            audit_log(
                request=request, action_code="MODIFICATION", objet_type=nom_modele, objet_id=objet_id,
                commentaire=f"Modifié par synchronisation du satellite {satellite.nom} (auteur local : {auteur_local}).",
            )
            # Le `modifie_le` du central, que le satellite pose chez lui (23/12/2026) : sans lui,
            # la saisie locale suivante partait en faux conflit. Ignoré des satellites anciens.
            objet_existant.refresh_from_db(fields=["modifie_le"])
            return {"id": evenement_id, "resultat": "applique",
                    "modifie_le": objet_existant.modifie_le.isoformat() if objet_existant.modifie_le else None}
    except Exception as exc:
        _logger_sync.exception("Échec application événement de synchronisation %s (%s)", evenement_id, nom_modele)
        return {"id": evenement_id, "resultat": "erreur", "detail": str(exc)}


def _dossiers_et_biens_du_satellite(request, satellite, qs, modele):
    """Réduit les dossiers ou les biens d'une descente vers un satellite à sa zone (23/12/2026)."""
    institution_id = satellite.institution_id

    def par_commune(champ_commune):
        def resolver(niveau, code):
            champ = SECTEUR_CHAMP_PAR_NIVEAU[niveau]
            if niveau == "commune":
                return Q(**{champ_commune: code})
            return Q(**{f"{champ_commune}__in": Commune.objects.filter(**{champ: code}).values("code")})
        return resolver

    if modele == "Habitation":
        zone = filter_queryset_to_viewer_zone(request, qs, resolver=par_commune("commune_code"))
        return qs.filter(Q(pk__in=zone.values("pk")) | Q(commune_code__isnull=True) | Q(commune_code=""))

    def resolver(niveau, code):
        champ = SECTEUR_CHAMP_PAR_NIVEAU[niveau]
        return (Q(**{f"demande__{champ}": code})
                | Q(information__in=Information.objects.filter(_information_zone_resolver(niveau, code))))
    zone = filter_queryset_to_viewer_zone(request, Dossier._base_manager.filter(pk__in=qs.values("pk")), resolver=resolver)
    a_elle = Q(equipe__institution_id=institution_id) | Q(equipe__institution_delegataire_id=institution_id)
    muets = Q(demande__isnull=True, information__isnull=True, equipe__isnull=True)
    return qs.filter(Q(pk__in=zone.values("pk")) | a_elle | muets).distinct()


def _compte_ferme_au_central(compte) -> bool:
    """Désactivé après avoir servi (23/12/2026), à distinguer d'un compte jamais activé (une
    inscription qui attend sa candidature) : celui-là, l'acceptation l'ouvre normalement."""
    return (not compte.is_active or not getattr(compte, "enabled", True)) and compte.last_login is not None


def _appliquer_decision_candidature(satellite, evenement, objet_id, payload, request):
    """Une décision du bureau prise sur le satellite (15/12/2026) : le central REJOUE le geste
    (prendre en charge, vérifier, accepter, refuser) au nom de la personne qui l'a fait, avec
    ses effets (accepter active le compte et pose le rattachement). Jamais une recopie de
    champs. Seulement pour l'association du satellite, et seulement par un membre de son
    bureau (ou un administrateur). Une candidature déjà tranchée autrement ici devient un
    conflit à arbitrer, pas un écrasement."""
    from . import recrutement_association as ra
    from .crypto_fields import blind_index

    evenement_id = evenement.get('id')
    email = (evenement.get('auteur_local_email') or '').strip()
    try:
        with transaction.atomic():
            par = User.objects.filter(email_bidx=blind_index(email)).first() if email else None
            candidature = CandidatureAssociation.objects.filter(
                pk=objet_id, institution_id=satellite.institution_id).select_related("institution", "utilisateur").first()
            if candidature is None:
                # Déposée sur le satellite par un compte qui y existe : la même demande ici.
                if evenement.get('action') != 'CREATION' or str(payload.get("institution_id")) != str(satellite.institution_id):
                    return {"id": evenement_id, "resultat": "erreur", "detail": "Candidature inconnue pour cette association."}
                candidat = User.objects.filter(pk=payload.get("utilisateur_id")).first()
                if candidat is None:
                    return {"id": evenement_id, "resultat": "erreur", "detail": "Candidat inconnu du central."}
                if _compte_ferme_au_central(candidat):
                    return {"id": evenement_id, "resultat": "erreur",
                            "detail": "Ce compte a été désactivé au central : la candidature se traite au central."}
                candidature, _ = ra.demander_a_rejoindre(satellite.institution, candidat,
                                                         message=payload.get("message_candidat") or None)
                ra.prevenir_bureau(candidature, request=request)
            vers = payload.get("etape")
            if not vers or vers == candidature.etape or vers == CandidatureAssociation.Etape.DEMANDE:
                return {"id": evenement_id, "resultat": "deja_applique"}
            if par is None or not ra.peut_instruire(par, candidature.institution):
                return {"id": evenement_id, "resultat": "erreur",
                        "detail": "Décision prise par une personne qui n'est pas au bureau de l'association."}
            if candidature.etape in (CandidatureAssociation.Etape.ACCEPTE, CandidatureAssociation.Etape.REFUSE):
                ConflitSynchronisation.objects.create(
                    satellite=satellite, modele="CandidatureAssociation", objet_id=objet_id,
                    payload_local=payload, etat_central_au_conflit={"etape": candidature.etape},
                    environment=satellite.environment,
                )
                _notifier_conflit_synchronisation(satellite, "CandidatureAssociation", objet_id)
                return {"id": evenement_id, "resultat": "conflit", "detail": "candidature déjà tranchée au central"}
            gestes = {
                CandidatureAssociation.Etape.PRISE_EN_CHARGE: lambda: ra.prendre_en_charge(candidature, par, request),
                CandidatureAssociation.Etape.VERIFICATION: lambda: ra.marquer_verifiee(candidature, par, request),
                CandidatureAssociation.Etape.ACCEPTE: lambda: ra.accepter(candidature, par, request),
                CandidatureAssociation.Etape.REFUSE: lambda: ra.refuser(candidature, par, payload.get("motif_refus"), request),
            }
            if vers not in gestes:
                return {"id": evenement_id, "resultat": "erreur", "detail": f"Étape inconnue : {vers}."}
            if vers == CandidatureAssociation.Etape.ACCEPTE and _compte_ferme_au_central(candidature.utilisateur):
                # « Accepter » réactive le compte : jamais, par ce chemin, un compte qui a déjà
                # servi puis a été désactivé (23/12/2026). La décision se prend alors au central.
                return {"id": evenement_id, "resultat": "erreur",
                        "detail": "Ce compte a été désactivé au central : l'acceptation se fait au central."}
            gestes[vers]()
            return {"id": evenement_id, "resultat": "applique"}
    except (PermissionError, ValueError) as exc:
        return {"id": evenement_id, "resultat": "erreur", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001
        _logger_sync.exception("Décision de candidature non appliquée (%s)", objet_id)
        return {"id": evenement_id, "resultat": "erreur", "detail": str(exc)}


def _branding_pour_satellite(request, institution):
    """La charte à recopier sur un satellite : nom, couleurs, polices, logo en URL absolue.

    URL absolue et non relative : le satellite télécharge le fichier depuis le central au
    moment de l'enrôlement, alors qu'il a encore internet. Ensuite il le sert lui-même, hors
    ligne — c'est tout l'intérêt."""
    logo = None
    if getattr(institution, "logo", None):
        try:
            logo = request.build_absolute_uri(institution.logo.url)
        except Exception:   # noqa: BLE001 - un logo illisible ne doit pas casser l'enrôlement
            logo = None
    return {
        "nom_affichage": institution.nom_affichage or institution.nom,
        "logo_url": logo,
        "couleur_primaire": institution.couleur_primaire or "",
        "couleur_secondaire": institution.couleur_secondaire or "",
        "police_titre": institution.police_titre or "",
        "police_texte": institution.police_texte or "",
        "reserve_active": bool(institution.reserve_active),
    }


class VersionSatelliteViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    """Versions signées que les satellites acceptent d'installer.

    **Lire** : tout acteur institutionnel — il doit pouvoir dire vers quoi son satellite sera
    mis à jour. **Publier ou retirer** : l'administrateur seul. Publier n'est pas un pouvoir en
    soi — sans la clé privée, on ne peut rien publier d'installable — mais la liste des
    versions de référence est une décision d'exploitation de la plateforme, pas d'une
    institution.

    La signature est vérifiée ICI, à la publication, pour qu'une erreur de copier-coller se
    voie tout de suite et non au premier satellite qui refuse."""

    queryset = VersionSatellite.objects.select_related('publiee_par').all()
    serializer_class = VersionSatelliteSerializer

    def get_permissions(self):
        if self.action in ('create', 'retirer', 'a_signer'):
            return [IsAdministrator(), DenyInDemo()]
        return [IsInstitutionalActor()]

    @action(detail=False, methods=['get'], url_path='a-signer')
    def a_signer(self, request):
        """Ce qu'il faut au navigateur de l'administrateur pour signer la dernière version
        poussée : son numéro, et la clé emballée (chiffrée par la phrase de passe, que seul le
        navigateur connaîtra -- voir core/signature_satellites.py). Le serveur ne signe pas.

        Chaque remise de la clé emballée est tracée : elle ne sert à rien sans la phrase de
        passe, mais savoir qui l'a demandée et quand fait partie de la garde de cette clé."""
        from .signature_satellites import SignatureInvalide, cle_emballee, derniere_version_poussee

        version, erreur = None, None
        try:
            version = derniere_version_poussee()
        except SignatureInvalide as refus:
            erreur = str(refus)
        cle = cle_emballee()
        if cle is not None:
            audit_log(
                request=request, action_code="LECTURE", objet_type="CleSignatureSatellites",
                commentaire="Clé de signature des satellites remise, chiffrée, pour une signature dans le navigateur.",
            )
        reponse = Response({
            "version": version,
            "erreur_depot": erreur,
            "deja_publiee": bool(version) and VersionSatellite.objects.filter(commit=version["commit"]).exists(),
            "cle": cle,
        })
        reponse["Cache-Control"] = "no-store"
        return reponse

    def list(self, request, *args, **kwargs):
        from .signature_satellites import cles_publiques

        return Response({
            "cle_configuree": bool(cles_publiques()),
            "versions": self.get_serializer(self.get_queryset(), many=True).data,
        })

    def create(self, request, *args, **kwargs):
        from .signature_satellites import SignatureInvalide, verifier

        commit = str(request.data.get('commit') or '').strip().lower()
        signature = str(request.data.get('signature') or '').strip()
        try:
            verifier(commit, signature)
        except SignatureInvalide as refus:
            return Response({"error": str(refus)}, status=status.HTTP_400_BAD_REQUEST)
        if VersionSatellite.objects.filter(commit=commit).exists():
            return Response({"error": "Cette version est déjà publiée."},
                            status=status.HTTP_400_BAD_REQUEST)
        version = VersionSatellite.objects.create(
            commit=commit, signature=signature,
            libelle=str(request.data.get('libelle') or '').strip()[:120],
            publiee_par=request.user,
        )
        audit_log(
            request=request, action_code="CREATION", objet_type="VersionSatellite", objet_id=version.id,
            commentaire=f"Version de satellite {commit[:10]} publiée (signature vérifiée).",
        )
        return Response(self.get_serializer(version).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def retirer(self, request, pk=None):
        """Ne plus proposer cette version. Les ordres déjà donnés vers elle sont annulés s'ils
        n'ont pas commencé : une version retirée l'est parce qu'elle pose problème."""
        version = self.get_object()
        version.retiree = True
        version.save(update_fields=['retiree'])
        MiseAJourSatellite.objects.filter(
            version=version, statut=StatutMiseAJour.DEMANDEE,
        ).update(statut=StatutMiseAJour.ANNULEE, date_fin=timezone.now(),
                 etape="Version retirée avant le démarrage.")
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="VersionSatellite", objet_id=version.id,
            commentaire=f"Version de satellite {version.commit[:10]} retirée.",
        )
        return Response(self.get_serializer(version).data)



def _adresses_locales_valides(donnees):
    """Les adresses locales rapportées par un satellite, nettoyées : IP privées (RFC 1918, pas
    de bouclage), port valide, noms en .local. None si rien d'exploitable (23/11/2026)."""
    import ipaddress
    import re

    if not isinstance(donnees, dict):
        return None
    ips = []
    for brute in (donnees.get('ips') or [])[:4]:
        try:
            ip = ipaddress.ip_address(str(brute))
        except ValueError:
            continue
        if ip.is_private and not ip.is_loopback and not ip.is_link_local:
            ips.append(str(ip))
    try:
        port = int(donnees.get('port_web') or 80)
    except (TypeError, ValueError):
        port = 80
    if not 1 <= port <= 65535:
        port = 80
    noms = [n.lower() for n in (donnees.get('noms') or [])[:4]
            if isinstance(n, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}\.local", n.lower())]
    if not ips and not noms:
        return None
    return {"ips": ips, "port_web": port, "noms": noms}

class SatelliteViewSet(
    EnvironmentScopedViewSetMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Boîtiers déployés sur site (Raspberry Pi) — voir docstring du modèle Satellite et le
    cadrage "Chantier B" (plan). Aucun create/update/destroy générique exposé (ListModelMixin/
    RetrieveModelMixin seulement) : l'enrôlement se fait en 3 temps par les actions dédiées
    ci-dessous — un acteur institutionnel génère un jeton pour son institution
    (generer_jeton), le satellite le consomme pour créer sa propre entrée (enroler, AllowAny —
    il n'a par définition aucun identifiant à ce stade), puis un acteur institutionnel valide
    explicitement (valider) avant que le satellite reçoive un compte de service durable —
    jamais de compte actif sans cette double validation, même principe que le workflow
    d'acceptation ACTEUR non-AUT_LOCALE (ImplicationInstitutionViewSet)."""

    queryset = Satellite.objects.select_related('institution', 'compte_service').all()
    serializer_class = SatelliteSerializer

    def get_permissions(self):
        if self.action in ('enroler', 'recuperer_identifiants'):
            return [AllowAny()]
        # mesh_a_emettre / mesh_emis : comme synchroniser, le contrôle d'identité réel est dans
        # l'action (_exiger_compte_service) — le compte de service d'un satellite est un
        # UTIL_SIMPLE, IsInstitutionalActor le refuserait avant d'y arriver.
        if self.action in ('contact', 'donnees', 'comptes', 'adresses', 'pieces', 'synchroniser', 'mesh_a_emettre', 'mesh_emis',
                           'ordre_mise_a_jour', 'rapport_mise_a_jour', 'piece_plan'):
            return [permissions.IsAuthenticated()]
        if self.action == 'acces_local':
            return [permissions.IsAuthenticated()]
        # Le bureau d'une association aussi (16/12/2026) : le satellite de SES associations.
        if self.action in ('generer_jeton', 'valider', 'revoquer', 'regenerer_identifiants',
                           'mettre_a_jour', 'annuler_mise_a_jour', 'eteindre', 'rallumer'):
            return [IsInstitutionalActorOrBureau(), DenyInDemo()]
        return [IsInstitutionalActorOrBureau()]

    def get_queryset(self):
        if self.action in ('contact', 'donnees', 'comptes', 'adresses', 'pieces', 'synchroniser', 'recuperer_identifiants',
                           'mesh_a_emettre', 'mesh_emis', 'ordre_mise_a_jour', 'rapport_mise_a_jour', 'piece_plan'):
            # Le contrôle d'identité se fait dans l'action elle-même (compte_service ==
            # request.user) — le compte de service d'un satellite n'a volontairement aucun
            # ContactInstitution (voir SatelliteViewSet.valider), donc le filtrage par
            # institution ci-dessous l'exclurait à tort de sa PROPRE fiche.
            # Sans filtre de zone non plus : le satellite est enregistré en production, mais
            # `donnees` est aussi appelée en zone démo pour en recopier les données (21/10/2026)
            # -- c'est le contenu renvoyé qui suit la zone demandée, pas la fiche du satellite.
            return self.queryset.all()
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        from .permissions import associations_du_bureau, bureau_seul
        if bureau_seul(self.request):
            return qs.filter(institution_id__in=associations_du_bureau(self.request.user))
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(institution_id__in=mes_institutions)

    @action(detail=False, methods=['post'], url_path='generer-jeton')
    def generer_jeton(self, request):
        from .permissions import bureau_seul, institution_du_bureau
        if bureau_seul(request):
            institution = institution_du_bureau(request, request.data.get('institution'))
            if institution is None:
                return Response({"error": "Vous n'êtes au bureau d'aucune association : pas de satellite à enrôler."},
                                status=status.HTTP_403_FORBIDDEN)
        else:
            institution = _resolve_institution_or_400(request)
        if isinstance(institution, Response):
            return institution
        profil = request.data.get('profil') or ProfilSatellite.GW
        if profil not in ProfilSatellite.values:
            return Response({"error": "profil doit être GW ou FULL."}, status=status.HTTP_400_BAD_REQUEST)
        jeton = JetonEnrolementSatellite.objects.create(
            institution=institution,
            profil=profil,
            jeton=secrets.token_urlsafe(32),
            expiration=timezone.now() + datetime.timedelta(hours=24),
            cree_par=request.user,
            environment=get_active_environment(request),
        )
        audit_log(
            request=request, action_code="CREATION", objet_type="JetonEnrolementSatellite",
            objet_id=jeton.id,
            commentaire=f"Jeton d'enrôlement satellite généré pour {institution.nom}.",
        )
        return Response(JetonEnrolementSatelliteSerializer(jeton).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='enroler')
    def enroler(self, request):
        """Le satellite consomme le jeton reçu hors-bande pour créer sa propre entrée — AllowAny
        car il n'a par définition aucun identifiant à ce stade (voir docstring de la classe)."""
        from django.contrib.auth.hashers import make_password

        jeton_valeur = request.data.get('jeton')
        nom = (request.data.get('nom') or '').strip()
        if not jeton_valeur or not nom:
            return Response({"error": "jeton et nom sont requis."}, status=status.HTTP_400_BAD_REQUEST)

        jeton = JetonEnrolementSatellite.objects.filter(jeton_empreinte=empreinte_jeton(jeton_valeur), utilise=False).first()
        if not jeton or jeton.expiration < timezone.now():
            return Response({"error": "Jeton invalide, déjà utilisé ou expiré."}, status=status.HTTP_400_BAD_REQUEST)

        # Profil : celui choisi à la génération du jeton ; un profil explicite reste accepté
        # (anciens installeurs, `installer.sh enroler <jeton> <nom> <profil>`).
        profil = request.data.get('profil') or jeton.profil
        if profil not in ProfilSatellite.values:
            return Response({"error": "profil doit être GW ou FULL."}, status=status.HTTP_400_BAD_REQUEST)

        # Secret remis UNE fois au satellite : lui seul pourra récupérer ses identifiants après
        # validation (recuperer_identifiants), sans recopie humaine.
        secret = secrets.token_urlsafe(32)
        satellite = Satellite.objects.create(
            institution=jeton.institution, nom=nom, profil=profil,
            version_logicielle=request.data.get('version_logicielle', ''),
            environment=jeton.environment,
            secret_recuperation_hash=make_password(secret),
        )
        jeton.utilise = True
        jeton.save(update_fields=['utilise'])

        return Response(
            {
                "satellite_id": str(satellite.id),
                "statut_enrolement": satellite.statut_enrolement,
                "secret_recuperation": secret,
                "profil": satellite.profil,
                "nom": satellite.nom,
                "institution_nom": jeton.institution.nom,
                # Département de l'institution : zone des cartes hors ligne (profil full).
                "departement": jeton.institution.departement_code or "",
                # CHARTE GRAPHIQUE, figée ici (13/11/2026). Un satellite s'ouvre par son IP
                # locale : aucun InstitutionWebDomaine ne correspond, et il affichait donc
                # « Assista-Crise » même déployé au nom d'une association. L'enrôlement est le
                # seul moment où il apprend à qui il appartient — c'est donc ici qu'on la lui
                # donne. `installer.sh` l'écrit dans son .env ; elle ne bouge plus jusqu'à la
                # prochaine mise à jour, choix assumé de ne pas rafraîchir en continu.
                "branding": _branding_pour_satellite(request, jeton.institution),
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['post'], url_path='recuperer-identifiants')
    def recuperer_identifiants(self, request, pk=None):
        """Interrogé en boucle par l'installeur du satellite (`installer.sh installer`) avec le
        secret reçu à l'enrôlement : 202 tant qu'un administrateur n'a pas validé, puis les
        identifiants du compte de service, UNE seule fois (secret effacé ensuite). Remplace la
        recopie manuelle des identifiants affichés à l'administrateur (20/10/2026)."""
        from django.contrib.auth.hashers import check_password

        satellite = self.get_object()
        secret = request.data.get('secret') or ''
        if not satellite.secret_recuperation_hash or not check_password(secret, satellite.secret_recuperation_hash):
            return Response(
                {"error": "Secret invalide ou identifiants déjà récupérés. Un administrateur peut les "
                          "régénérer depuis la page Satellites."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if satellite.statut_enrolement == StatutEnrolementSatellite.REVOQUE:
            return Response({"error": "Ce satellite a été révoqué."}, status=status.HTTP_410_GONE)
        if satellite.statut_enrolement != StatutEnrolementSatellite.APPROUVE or satellite.compte_service is None:
            return Response({"statut_enrolement": satellite.statut_enrolement}, status=status.HTTP_202_ACCEPTED)

        mot_de_passe = secrets.token_urlsafe(24)
        compte = satellite.compte_service
        compte.set_password(mot_de_passe)
        compte.save(update_fields=['password'])
        satellite.secret_recuperation_hash = None
        satellite.save(update_fields=['secret_recuperation_hash'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Satellite", objet_id=satellite.id,
            commentaire=f"Satellite {satellite.nom} ({satellite.institution.nom}) — identifiants récupérés automatiquement par le satellite.",
        )
        return Response({
            "statut_enrolement": satellite.statut_enrolement,
            "email": compte.email,
            "password": mot_de_passe,
        })

    @action(detail=True, methods=['post'], url_path='valider')
    def valider(self, request, pk=None):
        satellite = self.get_object()
        if satellite.statut_enrolement != StatutEnrolementSatellite.EN_ATTENTE:
            return Response(
                {"error": "Ce satellite n'est pas en attente de validation."}, status=status.HTTP_400_BAD_REQUEST
            )

        # Compte de service dédié, jamais partagé — authentifié en JWT par le satellite
        # exactement comme le pont MeshCore le fait déjà (meshcore-bridge/bridge.py:
        # DjangoClient), aucun ContactInstitution créé (ce n'est pas un membre humain de
        # l'institution, voir get_queryset ci-dessus).
        mot_de_passe = secrets.token_urlsafe(24)
        email_service = f"satellite-{satellite.id}@service.assista-crise.local"
        # demo_role : le satellite recopie aussi la zone de démonstration (crises, équipes de
        # démo), que le central ne sert qu'à un compte qui y a accès (get_effective_role).
        compte_service = User.objects.create_user(
            username=email_service, email=email_service, password=mot_de_passe,
            type=UserRole.SIMPLE_USER, demo_role=UserRole.SIMPLE_USER, institution=satellite.institution,
            enabled=True, is_active=True,
        )
        satellite.compte_service = compte_service
        satellite.statut_enrolement = StatutEnrolementSatellite.APPROUVE
        satellite.valide_par = request.user
        satellite.valide_par_administrateur = est_administrateur_reel(request)
        satellite.save(update_fields=['compte_service', 'statut_enrolement', 'valide_par',
                                      'valide_par_administrateur'])

        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Satellite", objet_id=satellite.id,
            commentaire=f"Satellite {satellite.nom} ({satellite.institution.nom}) approuvé — compte de service créé.",
        )

        if satellite.secret_recuperation_hash:
            # Installeur récent : le satellite récupère seul ses identifiants (recuperer_identifiants)
            # -- rien à afficher ni à recopier, le mot de passe ci-dessus sera remplacé.
            return Response({**SatelliteSerializer(satellite).data, "recuperation_automatique": True})
        return Response({
            **SatelliteSerializer(satellite).data,
            # Identifiants renvoyés UNE SEULE FOIS ici — le mot de passe n'est jamais stocké en
            # clair (User.set_password via create_user) et n'est plus jamais relisible ensuite.
            "identifiants_compte_service": {"email": email_service, "password": mot_de_passe},
        })

    @action(detail=True, methods=['post'], url_path='confirmer')
    def confirmer(self, request, pk=None):
        """L'administrateur réel confirme un satellite que son institution a validé seule
        (23/12/2026) : il reçoit alors les empreintes des mots de passe (`comptes`), donc la
        connexion hors ligne. Jamais depuis la zone de formation."""
        if not est_administrateur_reel(request) or get_active_environment(request) == Environment.DEMO:
            raise PermissionDenied("Réservé à l'administrateur de la plateforme.")
        satellite = self.get_object()
        if satellite.statut_enrolement != StatutEnrolementSatellite.APPROUVE:
            return Response({"error": "Seul un satellite validé se confirme."}, status=status.HTTP_400_BAD_REQUEST)
        satellite.valide_par_administrateur = True
        satellite.save(update_fields=['valide_par_administrateur'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Satellite", objet_id=satellite.id,
            commentaire=f"Satellite {satellite.nom} ({satellite.institution.nom}) confirmé par l'administrateur.",
        )
        return Response(SatelliteSerializer(satellite).data)

    @action(detail=True, methods=['post'], url_path='regenerer-identifiants')
    def regenerer_identifiants(self, request, pk=None):
        """Nouveau mot de passe pour le compte de service d'un satellite VALIDÉ -- l'ancien cesse
        immédiatement de fonctionner. Les identifiants de `valider` ne s'affichent qu'une fois et
        ne sont jamais relisibles : sans cette action, un affichage manqué (constaté le
        20/10/2026, panneau hors de l'écran) obligeait à révoquer et réenrôler le satellite."""
        satellite = self.get_object()
        if satellite.statut_enrolement != StatutEnrolementSatellite.APPROUVE or satellite.compte_service is None:
            return Response(
                {"error": "Seul un satellite validé (et non révoqué) a des identifiants à régénérer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        mot_de_passe = secrets.token_urlsafe(24)
        compte = satellite.compte_service
        compte.set_password(mot_de_passe)
        compte.save(update_fields=['password'])

        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Satellite", objet_id=satellite.id,
            commentaire=f"Satellite {satellite.nom} ({satellite.institution.nom}) — identifiants du compte de service régénérés.",
        )
        return Response({
            **SatelliteSerializer(satellite).data,
            "identifiants_compte_service": {"email": compte.email, "password": mot_de_passe},
        })

    @action(detail=True, methods=['post'], url_path='changer-institution')
    def changer_institution(self, request, pk=None):
        """POST /api/satellites/<id>/changer-institution/ {institution} -- rattache un satellite
        à une autre collectivité sans le réinstaller (jeton généré pour la mauvaise institution,
        constaté le 16/11/2026). Réservé à l'administrateur de la plateforme : c'est le seul à
        voir les deux collectivités.

        Le satellite et son compte de service changent ensemble : c'est l'institution du compte
        de service qui borne ce que le central lui sert (données, comptes, équipes, radios). À
        sa prochaine synchronisation il reçoit donc ceux de la nouvelle collectivité. Ce qu'il
        avait déjà recopié de l'ancienne RESTE sur sa machine (core/sync_comptes.py ne touche
        jamais aux comptes d'une autre institution) : la réponse le rappelle."""
        if not est_administrateur_reel(request):
            raise PermissionDenied("Seul un administrateur de la plateforme peut changer la collectivité d'un satellite.")
        satellite = Satellite.objects.select_related('institution', 'compte_service').filter(
            pk=pk, environment=get_active_environment(request)).first()
        if satellite is None:
            raise NotFound()
        nouvelle = Institution.objects.filter(pk=request.data.get('institution')).first()
        if nouvelle is None:
            return Response({"error": "Collectivité inconnue."}, status=status.HTTP_400_BAD_REQUEST)
        if satellite.statut_enrolement == StatutEnrolementSatellite.REVOQUE:
            return Response({"error": "Ce satellite est révoqué."}, status=status.HTTP_400_BAD_REQUEST)
        ancienne = satellite.institution
        if nouvelle.pk == ancienne.pk:
            return Response({"error": "Ce satellite appartient déjà à cette collectivité."}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            satellite.institution = nouvelle
            satellite.save(update_fields=['institution'])
            if satellite.compte_service:
                satellite.compte_service.institution = nouvelle
                satellite.compte_service.save(update_fields=['institution'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Satellite", objet_id=satellite.id,
            commentaire=f"Satellite {satellite.nom} : collectivité changée de « {ancienne.nom} » à « {nouvelle.nom} ».",
        )
        return Response({
            **SatelliteSerializer(satellite).data,
            "a_savoir": f"Ce que ce satellite avait déjà recopié de « {ancienne.nom} » (comptes, équipes, radios) "
                        "reste sur sa machine : pour repartir d'une base propre, il faut le réinstaller.",
        })

    @action(detail=True, methods=['post'], url_path='revoquer')
    def revoquer(self, request, pk=None):
        satellite = self.get_object()
        if satellite.statut_enrolement == StatutEnrolementSatellite.REVOQUE:
            return Response({"error": "Ce satellite est déjà révoqué."}, status=status.HTTP_400_BAD_REQUEST)

        satellite.statut_enrolement = StatutEnrolementSatellite.REVOQUE
        if satellite.compte_service:
            satellite.compte_service.enabled = False
            satellite.compte_service.is_active = False
            satellite.compte_service.save(update_fields=['enabled', 'is_active'])
        satellite.save(update_fields=['statut_enrolement'])

        audit_log(
            request=request, action_code="DESACTIVATION", objet_type="Satellite", objet_id=satellite.id,
            commentaire=f"Satellite {satellite.nom} ({satellite.institution.nom}) révoqué.",
        )
        return Response(SatelliteSerializer(satellite).data)

    @action(detail=True, methods=['post'], url_path='eteindre')
    def eteindre(self, request, pk=None):
        """Éteint volontairement (20/12/2026) : rangé, débranché exprès. Le satellite et ses
        passerelles sortent des alertes, sans rien révoquer ; il revient tout seul à son
        prochain signe de vie (Satellite.save)."""
        satellite = self.get_object()
        if satellite.statut_enrolement != StatutEnrolementSatellite.APPROUVE:
            return Response({"error": "Seul un satellite approuvé peut être marqué éteint."},
                            status=status.HTTP_400_BAD_REQUEST)
        if satellite.eteint_le is None:
            satellite.eteint_le = timezone.now()
            satellite.eteint_par = request.user
            satellite.save(update_fields=['eteint_le', 'eteint_par'])
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Satellite", objet_id=satellite.id,
                commentaire=f"Satellite {satellite.nom} ({satellite.institution.nom}) marqué éteint volontairement.",
            )
        return Response(SatelliteSerializer(satellite).data)

    @action(detail=True, methods=['post'], url_path='rallumer')
    def rallumer(self, request, pk=None):
        """Remis en service à la main : ses silences redeviennent des alertes."""
        satellite = self.get_object()
        if satellite.eteint_le is not None:
            satellite.eteint_le = None
            satellite.eteint_par = None
            satellite.save(update_fields=['eteint_le', 'eteint_par'])
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Satellite", objet_id=satellite.id,
                commentaire=f"Satellite {satellite.nom} ({satellite.institution.nom}) remis en service.",
            )
        return Response(SatelliteSerializer(satellite).data)

    @action(detail=False, methods=['get'], url_path='acces-local')
    def acces_local(self, request):
        """GET /api/satellites/acces-local/ -- les satellites complets des institutions de
        l'appelant, et où joindre leur site sur le réseau du site (23/11/2026). La PWA et
        l'application les gardent pour proposer le satellite quand le central ne répond plus.
        Aucun secret : un nom, des adresses privées, un port."""
        from .models import ContactInstitution, ProfilSatellite, Satellite, StatutEnrolementSatellite

        ids = set(ContactInstitution.objects.filter(utilisateur=request.user, actif=True)
                  .values_list('institution_id', flat=True))
        if getattr(request.user, 'institution_id', None):
            ids.add(request.user.institution_id)
        resultat = []
        for s in Satellite.objects.filter(institution_id__in=ids, profil=ProfilSatellite.FULL,
                                          statut_enrolement=StatutEnrolementSatellite.APPROUVE).select_related('institution'):
            a = s.adresses_locales or {}
            port = a.get('port_web') or 80
            suffixe = '' if port == 80 else f':{port}'
            urls = [f"http://{nom}{suffixe}/" for nom in (a.get('noms') or ['assista-crise.local'])]
            urls += [f"http://{ip}{suffixe}/" for ip in a.get('ips') or []]
            resultat.append({
                "id": str(s.id), "nom": s.nom, "institution": s.institution.nom_affichage or s.institution.nom,
                "urls": list(dict.fromkeys(urls)), "ips": a.get('ips') or [], "port_web": port,
                "dernier_contact": s.dernier_contact.isoformat() if s.dernier_contact else None,
                "adresses_recues_le": a.get('recu_le'),
            })
        return Response({"satellites": resultat})

    @action(detail=True, methods=['post'], url_path='contact')
    def contact(self, request, pk=None):
        """Appelé périodiquement par le satellite lui-même (compte de service authentifié) —
        met à jour dernier_contact, base de l'état Actif/Inactif/Perdu (voir
        SatelliteSerializer.get_etat). Pas de heartbeat séparé : tout futur endpoint de
        synchronisation de données devra faire de même (voir docstring du modèle, et donnees()
        ci-dessous)."""
        satellite = self.get_object()
        self._exiger_compte_service(request, satellite)

        satellite.dernier_contact = timezone.now()
        update_fields = ['dernier_contact']
        # Où joindre le site local (23/11/2026) : seulement des adresses privées et des noms
        # en .local -- jamais une adresse publique qu'on proposerait ensuite aux téléphones.
        adresses = _adresses_locales_valides(request.data.get('adresses_locales'))
        if adresses is not None:
            satellite.adresses_locales = {**adresses, "recu_le": timezone.now().isoformat()}
            update_fields.append('adresses_locales')
        version = request.data.get('version_logicielle')
        if version:
            satellite.version_logicielle = version
            update_fields.append('version_logicielle')
        satellite.save(update_fields=update_fields)

        return Response(SatelliteSerializer(satellite).data)

    # ── Mises à jour ordonnées depuis le central (core/mises_a_jour_satellites.py) ──────────

    @action(detail=True, methods=['post'], url_path='mettre-a-jour')
    def mettre_a_jour(self, request, pk=None):
        """Ordonne la mise à jour de ce satellite vers une version SIGNÉE.

        Qui : l'administrateur, et ceux qui administrent ce satellite — les mêmes que pour le
        valider ou le révoquer (acteur institutionnel de son institution, voir get_queryset).
        Décision de Sylvain du 14/11/2026.

        L'ordre n'exécute rien ici : il attend que le satellite vienne le chercher, et le
        satellite revérifie la signature avec sa propre copie de la clé avant de s'en servir.

        Pendant une crise, la réponse est un 409 qui nomme les crises ; l'écran doit alors
        demander confirmation et renvoyer `malgre_crise: true`."""
        from .mises_a_jour_satellites import MiseAJourRefusee, demander

        satellite = self.get_object()
        version = None
        if request.data.get('version'):
            version = VersionSatellite.objects.filter(pk=request.data.get('version')).first()
            if version is None:
                return Response({"error": "Version inconnue."}, status=status.HTTP_404_NOT_FOUND)
        try:
            ordre = demander(satellite, request.user, version=version,
                             malgre_crise=bool(request.data.get('malgre_crise')))
        except MiseAJourRefusee as refus:
            code = status.HTTP_409_CONFLICT if refus.code == "CRISE_EN_COURS" \
                else status.HTTP_400_BAD_REQUEST
            return Response({"error": refus.message, "code": refus.code, **refus.details},
                            status=code)
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Satellite", objet_id=satellite.id,
            institution=satellite.institution,
            commentaire=f"Mise à jour du satellite {satellite.nom} demandée vers {ordre.version.commit[:10]}"
                        + (" (malgré une crise en cours)" if ordre.malgre_crise else "") + ".",
        )
        return Response(SatelliteSerializer(satellite, context={'request': request}).data,
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='demander-action')
    def demander_action(self, request, pk=None):
        """Demande à ce satellite un DIAGNOSTIC ou un REDEMARRAGE de ses services (17/11/2026).

        Mêmes personnes que pour le mettre à jour. Rien n'est exécuté ici : l'ordre attend le
        prochain passage de l'agent, qui ne connaît que ces deux mots et ne reçoit aucune
        commande. Le résultat se lit dans l'historique du satellite, comme une mise à jour."""
        from .mises_a_jour_satellites import MiseAJourRefusee
        from .mises_a_jour_satellites import demander_action as demander

        satellite = self.get_object()
        try:
            ordre = demander(satellite, request.user, str(request.data.get('action') or ''))
        except MiseAJourRefusee as refus:
            return Response({"error": refus.message, "code": refus.code},
                            status=status.HTTP_400_BAD_REQUEST)
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Satellite", objet_id=satellite.id,
            institution=satellite.institution,
            commentaire=f"{ordre.get_action_display()} demandé au satellite {satellite.nom}.",
        )
        return Response(SatelliteSerializer(satellite, context={'request': request}).data,
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='annuler-mise-a-jour')
    def annuler_mise_a_jour(self, request, pk=None):
        """Annule un ordre que le satellite n'a pas encore pris."""
        from .mises_a_jour_satellites import MiseAJourRefusee, annuler

        satellite = self.get_object()
        try:
            annuler(satellite)
        except MiseAJourRefusee as refus:
            return Response({"error": refus.message, "code": refus.code},
                            status=status.HTTP_400_BAD_REQUEST)
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="Satellite", objet_id=satellite.id,
            institution=satellite.institution,
            commentaire=f"Mise à jour du satellite {satellite.nom} annulée avant son démarrage.",
        )
        return Response(SatelliteSerializer(satellite, context={'request': request}).data)

    @action(detail=True, methods=['get'], url_path='mises-a-jour')
    def mises_a_jour(self, request, pk=None):
        """Les dix dernières mises à jour de ce satellite, avec leur journal."""
        from .mises_a_jour_satellites import rafraichir

        satellite = self.get_object()
        rafraichir(satellite)
        ordres = satellite.mises_a_jour.select_related('version', 'demandee_par')[:10]
        return Response(MiseAJourSatelliteSerializer(
            ordres, many=True, context={'request': request, 'avec_journal': True}).data)

    @action(detail=True, methods=['get'], url_path='ordre-mise-a-jour')
    def ordre_mise_a_jour(self, request, pk=None):
        """Appelé par l'AGENT du satellite : y a-t-il une mise à jour à faire ?

        Rend `{"ordre": null}` ou l'ordre avec le commit et sa signature — que l'agent
        revérifie lui-même. Ce passage est aussi ce qui dit au central que ce satellite a un
        agent (`agent_mise_a_jour_vu`) : sans lui, l'écran ne propose pas la mise à jour."""
        from .mises_a_jour_satellites import ordre_ouvert

        satellite = self.get_object()
        self._exiger_compte_service(request, satellite)
        satellite.agent_mise_a_jour_vu = timezone.now()
        satellite.dernier_contact = satellite.agent_mise_a_jour_vu
        champs = ['agent_mise_a_jour_vu', 'dernier_contact']
        # Ce que l'agent dit savoir faire. On ne retient que des mots de NOTRE liste : ce
        # champ décide de ce que l'écran propose, il ne doit rien contenir d'autre.
        from .models import ActionSatellite
        annoncees = sorted(
            {a for a in str(request.query_params.get('actions') or '').split(',') if a}
            & (set(ActionSatellite.values) - {ActionSatellite.MISE_A_JOUR}))
        if annoncees != (satellite.actions_agent or []):
            satellite.actions_agent = annoncees
            champs.append('actions_agent')
        # L'agent connaît le commit exact installé : plus fiable que la valeur figée dans
        # l'environnement du conteneur au dernier démarrage.
        version = request.query_params.get('version')
        if version:
            satellite.version_logicielle = version[:50]
            champs.append('version_logicielle')
        satellite.save(update_fields=champs)

        ordre = ordre_ouvert(satellite)
        if ordre is None:
            return Response({"ordre": None})
        return Response({"ordre": {
            "id": str(ordre.id), "statut": ordre.statut, "action": ordre.action,
            # Vides pour un diagnostic ou un redémarrage : ils ne font entrer aucune version.
            "commit": ordre.version.commit if ordre.version_id else "",
            "signature": ordre.version.signature if ordre.version_id else "",
        }})

    @action(detail=True, methods=['post'], url_path='rapport-mise-a-jour')
    def rapport_mise_a_jour(self, request, pk=None):
        """Appelé par l'AGENT : où en est la mise à jour.

        409 = « arrêtez-vous » (ordre annulé ou expiré). L'agent doit faire accepter un premier
        rapport `EN_COURS` avant de toucher à quoi que ce soit."""
        from .mises_a_jour_satellites import enregistrer_rapport

        satellite = self.get_object()
        self._exiger_compte_service(request, satellite)
        ordre = MiseAJourSatellite.objects.filter(
            pk=request.data.get('ordre'), satellite=satellite,
        ).select_related('version', 'satellite').first()
        if ordre is None:
            return Response({"error": "Ordre inconnu pour ce satellite."},
                            status=status.HTTP_404_NOT_FOUND)
        etait_fini = ordre.date_fin is not None
        accepte = enregistrer_rapport(
            ordre, str(request.data.get('statut') or ''),
            etape=str(request.data.get('etape') or ''),
            journal=str(request.data.get('journal') or ''),
            version=str(request.data.get('version') or ''),
        )
        if not accepte:
            return Response({"error": "Cet ordre n'est plus à exécuter.", "statut": ordre.statut},
                            status=status.HTTP_409_CONFLICT)
        if ordre.date_fin is not None and not etait_fini:
            # Écrite par le compte de service du satellite, mais ce n'est pas du bruit
            # d'automate : c'est le RÉSULTAT d'un ordre donné par quelqu'un. La main courante
            # masque par défaut les comptes système — cette ligne y échappait (18/11/2026).
            audit_log(
                request=request, action_code="MODIFICATION", objet_type="Satellite", objet_id=satellite.id,
                institution=satellite.institution, compte_systeme=False,
                commentaire=(
                    f"Mise à jour du satellite {satellite.nom} vers {ordre.version.commit[:10]}"
                    if ordre.version_id else f"{ordre.get_action_display()} du satellite {satellite.nom}"
                ) + f" : {ordre.get_statut_display().lower()} ({ordre.etape}).",
            )
        return Response({"statut": ordre.statut})

    @action(detail=True, methods=['get'], url_path=r'piece-plan/(?P<piece_id>[^/.]+)')
    def piece_plan(self, request, pk=None, piece_id=None):
        """GET /api/satellites/<id>/piece-plan/<piece>/ -- le fichier d'une pièce jointe au plan de
        l'institution du satellite, pour qu'il le garde hors ligne (18/11/2026). Réservé au compte
        de service de CE satellite, et aux seules pièces de SON institution. Déchiffré ici, il
        voyage en HTTPS et le satellite le rechiffre avec sa propre clé."""
        from django.http import FileResponse

        from .models import PieceJointePCS
        satellite = self.get_object()
        self._exiger_compte_service(request, satellite)
        piece = get_object_or_404(PieceJointePCS, pk=piece_id, dossier__institution_id=satellite.institution_id)
        audit_log(request=request, action_code="TELECHARGEMENT", objet_type="PieceJointePCS", objet_id=piece.id,
                  institution=satellite.institution, commentaire=f"Fichier du plan copié sur le satellite {satellite.nom}.")
        return FileResponse(piece.fichier.open("rb"), content_type="application/octet-stream")

    def _exiger_compte_service(self, request, satellite):
        """Garde commune à contact()/donnees() : seul le compte de service DE CE satellite,
        approuvé, peut appeler ces actions — voir docstring de contact()."""
        if satellite.compte_service_id != request.user.id:
            raise PermissionDenied("Ce compte n'est pas le compte de service de ce satellite.")
        if satellite.statut_enrolement != StatutEnrolementSatellite.APPROUVE:
            raise PermissionDenied("Ce satellite n'est pas (ou plus) approuvé.")

    @action(detail=True, methods=['get'], url_path='donnees')
    def donnees(self, request, pk=None):
        """Rafraîchissement périodique central -> local (voir cadrage "Chantier B" section 4) :
        renvoie, scopées à la zone de l'institution du satellite via filter_queryset_to_viewer_
        zone (le compte de service a bien `institution` renseignée, donc ce même mécanisme déjà
        utilisé par les vues admin s'applique tel quel — aucune logique de zone dupliquée ici),
        les crises actives et ce qui les concerne : demandes d'aide, offres et signalements —
        y compris ceux soumis par un citoyen directement au site public, qui n'atteindraient
        sinon jamais un satellite resté hors-ligne au moment de leur arrivée. Limité aux données
        rattachées à une crise active (`crisis__isnull=True` inclus : pas encore triées) — pas
        les données de référence (équipes, catalogue), à ajouter dans un futur endpoint dédié.
        Même mise à jour de dernier_contact que contact() : cet appel EST un contact."""
        satellite = self.get_object()
        self._exiger_compte_service(request, satellite)

        satellite.dernier_contact = timezone.now()
        satellite.save(update_fields=['dernier_contact'])

        env = get_active_environment(request)
        crises_qs = filter_queryset_to_viewer_zone(
            request, Crisis.objects.filter(environment=env, end_date__isnull=True),
            resolver=_crisis_zone_resolver,
        )
        crise_ids = list(crises_qs.values_list('id', flat=True))
        filtre_crise = Q(crisis_id__in=crise_ids) | Q(crisis__isnull=True)

        demandes_qs = filter_queryset_to_viewer_zone(
            request, Request.objects.filter(environment=env, actif=True).filter(filtre_crise)
        )
        offres_qs = filter_queryset_to_viewer_zone(
            # Jamais les offres internes : un satellite sert le public de son territoire, et
            # rien ne l'autorise à détenir l'annuaire des bénévoles d'une association.
            request, Offer.objects.filter(
                environment=env, actif=True, visibilite=VisibiliteOffre.PUBLIQUE,
            ).filter(filtre_crise).prefetch_related('competences')
        )
        signalements_qs = filter_queryset_to_viewer_zone(
            request, Information.objects.filter(environment=env).filter(filtre_crise),
            resolver=_information_zone_resolver,
        )
        # Dossier/Mission (mutables, voir core/sync_outbox.py) : déjà scopés via crise_ids
        # (lui-même déjà passé par filter_queryset_to_viewer_zone ci-dessus) — pas besoin de
        # ré-appliquer filter_queryset_to_viewer_zone, ces modèles n'ont pas de champ de zone
        # propre. `modifie_le` inclus explicitement : le satellite en a besoin pour poser la
        # bonne `version_de_base` sur ses PROCHAINES écritures locales (voir
        # synchroniser_entrant côté satellite) — un payload de sync sortant ne l'inclut jamais
        # (géré par le central), mais un payload de PULL entrant le doit.
        dossiers_qs = Dossier.objects.filter(environment=env, crise_id__in=crise_ids)
        # Les dossiers et les biens de SA zone, comme la liste du site (23/12/2026) : sur une
        # crise de plusieurs communes, le satellite d'une commune recevait ceux de toutes les
        # autres. Ce que rien ne situe (ni demande, ni signalement, ni équipe ; bien sans
        # commune) reste servi : c'est le travail de toute la crise.
        dossiers_qs = _dossiers_et_biens_du_satellite(request, satellite, dossiers_qs, "Dossier")
        missions_qs = Mission.objects.filter(environment=env).filter(
            Q(crise_id__in=Crisis.objects.filter(pk__in=crise_ids, zone_departements=[]).values("pk"))
            # Crise départementale ou plus (02/01/2027) : les siennes, pas celles du pays.
            | Q(crise_id__in=crise_ids, institution=satellite.institution)
            | Q(crise_id__in=crise_ids, equipes__institution=satellite.institution)
            # Hors crise : les siennes, pas celles de toute la plateforme (22/12/2026).
            | Q(crise__isnull=True, institution=satellite.institution)
            | Q(crise__isnull=True, equipes__institution=satellite.institution)).distinct()

        from . import sync_liens
        from .sync_outbox import construire_payload_pull
        from .sync_referentiel import referentiel_pour_satellite
        # Équipes et radio de l'institution (voir core/sync_referentiel.py) : seulement pour un
        # satellite FULL, le seul à avoir une instance locale où les appliquer.
        referentiel = (
            referentiel_pour_satellite(satellite.institution, env)
            if satellite.profil == ProfilSatellite.FULL else {}
        )
        from . import sync_stock
        dossiers, missions = list(dossiers_qs.select_related("competence")), list(missions_qs)
        return Response({
            "referentiel": referentiel,
            # Le nom des équipes et institutions que ces dossiers et missions citent.
            "structures": sync_liens.structures_citees(dossiers, missions) if satellite.profil == ProfilSatellite.FULL else {},
            # Le stock de l'institution (core/sync_stock.py) : pour un satellite FULL, le seul à
            # avoir une instance locale où le tenir hors connexion.
            "stock": sync_stock.pour_satellite(satellite.institution, env) if satellite.profil == ProfilSatellite.FULL else {},
            "crises": [construire_payload_pull(c, "Crisis") for c in crises_qs],
            # Les crises closes depuis peu (23/12/2026) : la descente n'ajoutait ou ne mettait à
            # jour que les crises ouvertes ; une crise close au central restait ouverte ici.
            "crises_closes": [{"id": str(i), "end_date": f.isoformat()} for i, f in filter_queryset_to_viewer_zone(
                request, Crisis.objects.filter(environment=env, end_date__gte=timezone.now() - datetime.timedelta(days=30)),
                resolver=_crisis_zone_resolver).values_list("id", "end_date")],
            "demandes": [construire_payload_pull(d, "Request") for d in demandes_qs],
            "dossiers": [_payload_donnees_mutable(d, "Dossier") for d in dossiers],
            # L'évaluation des dégâts hors ligne (core/evaluation_terrain.py) : les biens déjà
            # référencés des crises, et le catalogue des types qu'ils citent.
            "habitations": [_payload_donnees_mutable(h, "Habitation")
                            for h in _dossiers_et_biens_du_satellite(
                                request, satellite, Habitation.objects.filter(environment=env, crise_id__in=crise_ids), "Habitation")]
                           if satellite.profil == ProfilSatellite.FULL else [],
            "types_bien": [{"id": str(t.id), "nom": t.nom, "cle": t.cle, "a_une_adresse": t.a_une_adresse, "ordre": t.ordre}
                           for t in apps.get_model("core", "TypeBien").objects.filter(actif=True)] if satellite.profil == ProfilSatellite.FULL else [],
            "missions": [_payload_donnees_mutable(m, "Mission") for m in missions],
            "offres": [construire_payload_pull(o, "Offer") for o in offres_qs],
            "signalements": [construire_payload_pull(s, "Information") for s in signalements_qs],
        })

    @action(detail=True, methods=['post'], url_path='pieces')
    def pieces(self, request, pk=None):
        """POST /api/satellites/<id>/pieces/ (multipart) -- une photo d'un bien ou d'un dossier
        déposée sur le satellite (core/sync_pieces.py). L'empreinte SHA-256 des octets reçus doit
        être celle annoncée ; une pièce déjà reçue n'est pas doublée."""
        from . import sync_pieces

        satellite = self.get_object()
        self._exiger_compte_service(request, satellite)
        if satellite.profil != ProfilSatellite.FULL:
            raise PermissionDenied("Seul un satellite FULL héberge une instance locale.")
        try:
            document, cree = sync_pieces.recevoir(satellite, request.data, request.FILES.get("fichier"))
        except sync_pieces.PieceRefusee as exc:
            return Response({"error": str(exc)}, status=exc.code)
        if cree:
            audit_log(request=request, action_code="CREATION", objet_type="Document", objet_id=document.id,
                      commentaire=f"Photo reçue du satellite {satellite.nom} (empreinte vérifiée).")
        return Response({"id": str(document.id), "sha256": document.sha256, "deja_recue": not cree},
                        status=status.HTTP_201_CREATED if cree else status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='adresses')
    def adresses(self, request, pk=None):
        """Référentiel d'adresses des communes du satellite (core/sync_adresses.py) : son
        territoire et les communes des crises ouvertes qui le concernent. `?communes_voulues=1`
        rend la liste ; `?communes=a,b` toutes les adresses de ces communes ; `?depuis=&apres=`
        ce qui a changé, par pages. Compte de service de CE satellite, profil FULL. Donnée
        publique : rien à masquer, rien de personnel."""
        from . import sync_adresses

        satellite = self.get_object()
        self._exiger_compte_service(request, satellite)
        if satellite.profil != ProfilSatellite.FULL:
            raise PermissionDenied("Seul un satellite FULL héberge une instance locale.")
        crises = filter_queryset_to_viewer_zone(
            request, Crisis.objects.filter(environment=get_active_environment(request), end_date__isnull=True),
            resolver=_crisis_zone_resolver,
        )
        voulues = sync_adresses.communes_pour_satellite(satellite, crises)
        if request.query_params.get("communes_voulues"):
            return Response({"communes": sorted(voulues)})
        try:
            depuis, apres, communes = sync_adresses.lire_curseur(request.query_params)
        except ValueError as exc:
            raise ValidationError({"depuis": str(exc)})
        perimetre = voulues & set(communes) if communes else voulues
        return Response(sync_adresses.page(perimetre, depuis, apres))

    @action(detail=True, methods=['get'], url_path='comptes')
    def comptes(self, request, pk=None):
        """Comptes de l'institution du satellite, copiés sur son instance locale (profil FULL)
        pour que chacun s'y connecte avec ses identifiants habituels sans internet. Le mot de
        passe ne voyage que sous forme de hash Django (jamais en clair) ; données réduites au
        nécessaire pour se connecter (pas de téléphone ni d'adresse). Comptes de service exclus."""
        satellite = self.get_object()
        self._exiger_compte_service(request, satellite)
        if satellite.profil != ProfilSatellite.FULL:
            raise PermissionDenied("Seul un satellite FULL héberge une instance locale.")

        institution = satellite.institution
        utilisateurs = (
            User.objects.filter(institution=institution, is_active=True, enabled=True)
            .exclude(pk=request.user.pk)
        )
        if not satellite.valide_par_administrateur:
            # Un satellite que l'institution a validé elle-même ne reçoit pas l'empreinte du mot
            # de passe d'un administrateur de la plateforme rattaché à elle (22/12/2026).
            utilisateurs = utilisateurs.exclude(type=UserRole.ADMINISTRATOR).exclude(is_superuser=True)
        # EXEMPTÉ du masquage DEMO, volontairement : ce n'est pas un affichage mais une
        # RÉPLICATION vers l'instance Django locale d'un satellite, qui doit pouvoir
        # authentifier les mêmes personnes hors ligne. Un email pseudonymisé y rendrait la
        # connexion impossible. Protégé par _exiger_compte_service (compte de service du
        # satellite concerné, profil FULL) et journalisé en EXPORT.
        comptes = [
            {
                "id": str(u.id), "username": u.username, "email": u.email,
                # nom-reel-assume: réplication vers le Django local d'un satellite (voir ci-dessus)
                "first_name": u.first_name, "last_name": u.last_name, "type": u.type,
                "demo_role": u.demo_role,
                # Un satellite approuvé qui se synchronise reçoit les empreintes des comptes de
                # son institution (décision de Sylvain, 23/12/2026) : la confirmation par
                # l'administrateur réel n'ouvre plus que les comptes d'administrateur de la
                # plateforme, écartés plus haut.
                "password": u.password,
            }
            for u in utilisateurs
            if not (u.email or "").endswith(".assista-crise.local")
        ]
        # Les rattachements de ces comptes à l'institution (15/12/2026) : sans eux, le bureau
        # d'une association n'était plus qu'un compte « rattaché » sur le satellite, et la page
        # Membres lui restait fermée hors ligne. Seulement l'état (actif, bureau, statut) : ni
        # fonction ni dates, qui n'y servent pas.
        ids_comptes = {c["id"] for c in comptes}
        rattachements = [
            {"id": str(r.id), "utilisateur": str(r.utilisateur_id), "actif": r.actif,
             "membre_bureau": r.membre_bureau, "contact_principal": r.contact_principal,
             "statut": r.statut, "environment": r.environment}
            for r in ContactInstitution.objects.filter(institution=institution)
            if str(r.utilisateur_id) in ids_comptes
        ]
        # Les candidatures (15/12/2026) : le satellite est la référence de son bureau, qui les
        # instruit sur place. Celles en cours, et les décisions des 30 derniers jours pour que le
        # satellite ferme ce qui a été tranché ici. Les candidats en cours voyagent avec : leur
        # compte y reste inactif tant que la candidature n'est pas acceptée.
        from datetime import timedelta
        ouvertes = [CandidatureAssociation.Etape.DEMANDE, CandidatureAssociation.Etape.PRISE_EN_CHARGE,
                    CandidatureAssociation.Etape.VERIFICATION]
        candidatures_qs = CandidatureAssociation.objects.filter(institution=institution).filter(
            Q(etape__in=ouvertes) | Q(date_decision__gte=timezone.now() - timedelta(days=30))
        ).select_related("utilisateur", "invitation")
        candidatures, candidats = [], {}
        for c in candidatures_qs:
            candidatures.append({
                "id": str(c.id), "utilisateur": str(c.utilisateur_id), "etape": c.etape,
                "message_candidat": c.message_candidat or "", "motif_refus": c.motif_refus or "",
                "date_demande": c.date_demande.isoformat() if c.date_demande else None,
                "date_decision": c.date_decision.isoformat() if c.date_decision else None,
                "invitation_libelle": c.invitation.libelle if c.invitation_id else "",
                "environment": c.environment,
            })
            u = c.utilisateur
            if c.etape in ouvertes and str(u.id) not in ids_comptes:
                # nom-reel-assume: le bureau instruit la candidature, il doit savoir qui la dépose.
                candidats[str(u.id)] = {
                    "id": str(u.id), "username": u.username, "email": u.email,
                    "first_name": u.first_name, "last_name": u.last_name, "type": u.type,
                    # Pas membre : son empreinte ne voyage pas (22/12/2026). Elle arrivera avec
                    # les comptes quand la candidature sera acceptée.
                    "demo_role": u.demo_role, "password": "!",
                }
        audit_log(
            request=request, action_code="EXPORT", objet_type="Satellite", objet_id=satellite.id,
            commentaire=f"Copie des comptes de « {institution.nom} » vers le satellite {satellite.nom} : "
                        f"{len(comptes)} compte(s), {len(rattachements)} rattachement(s), "
                        f"{len(candidatures)} candidature(s)",
        )
        return Response({
            "institution": {
                "id": str(institution.id), "nom": institution.nom,
                "type_code": institution.type.code, "type_libelle": institution.type.libelle,
                "commune_code": institution.commune_code, "commune_nom": institution.commune_nom,
                "epci_code": institution.epci_code, "departement_code": institution.departement_code,
                "region_code": institution.region_code,
                "secteur_niveau_effectif": institution.secteur_niveau_effectif,
                "secteur_nom": institution.secteur_nom, "environment": institution.environment,
            },
            "comptes": comptes,
            "rattachements": rattachements,
            "candidatures": candidatures,
            "candidats": list(candidats.values()),
        })

    @action(detail=True, methods=['post'], url_path='synchroniser')
    def synchroniser(self, request, pk=None):
        """Synchronisation local -> central (cadrage "Chantier B", décisions du 2026-09-18) :
        reçoit un lot d'EvenementSynchronisation accumulés côté satellite
        (core/sync_outbox.py) dans l'ordre chronologique et les applique un par un — jamais
        tout ou rien, l'échec ou le conflit d'un événement ne bloque pas les suivants. Payload
        attendu : {"evenements": [{"id", "modele", "objet_id", "action", "payload",
        "version_de_base", "auteur_local_email", "auteur_local_nom"}, ...]}. Renvoie le
        résultat par événement — la commande synchroniser_sortant côté satellite ne marque
        comme synchronisé QUE ce qui revient "applique"/"deja_applique" (jamais un conflit ou
        une erreur, qui doivent être retentés ou arbitrés, pas oubliés silencieusement)."""
        satellite = self.get_object()
        self._exiger_compte_service(request, satellite)

        satellite.dernier_contact = timezone.now()
        satellite.save(update_fields=['dernier_contact'])

        resultats = [
            _appliquer_evenement_synchronisation(satellite, evenement, request)
            for evenement in request.data.get('evenements', [])
        ]
        return Response({"resultats": resultats})

    # ---- Ordres d'envoi mesh central -> satellite (06/11/2026) -------------------------------
    # Pourquoi un canal dédié et pas la synchronisation générique : celle-ci ne descend que des
    # données citoyennes en lecture (upsert), et sa file montante ne suit que les CRÉATIONS
    # (APPEND_ONLY, voir core/sync_outbox.py) -- le passage EN_ATTENTE -> ENVOYE n'y remonterait
    # donc jamais. Or un opérateur du central qui envoie un message vers une radio distante a
    # besoin de savoir s'il est parti. Ici l'aller et l'accusé sont explicites.
    #
    # Pourquoi pas un pont MQTT entre les brokers (décision du 06/11/2026) : il faudrait exposer
    # le broker du central sur Internet, et il n'éviterait aucun travail -- tout ce qui arrive
    # doit de toute façon être écrit dans ces modèles pour être exploitable. Il n'achèterait que
    # la latence, qu'on traite par un appel court (~30 s) initié par le satellite : rien à
    # exposer, traverse le NAT, tolère une liaison médiocre (un satellite peut être à La Réunion).
    #
    # Meshtastic seulement : le rattachement à un satellite passe par CompagnonMeshtastic.satellite,
    # qui existe. CompagnonMeshCore n'a pas ce champ -- l'étendre à MeshCore demande d'abord de
    # l'ajouter, ce n'est pas fait ici.
    _MODELES_MESH_DESCENDANTS = {
        "MessageMeshtasticLog": [
            "compagnon_id", "canal_id", "direction", "contact_node_num", "expediteur_id",
            "equipe_id", "contenu", "statut",
        ],
        "MessageCanalMeshtastic": [
            "canal_id", "direction", "expediteur_id", "compagnon_id", "contact_node_num",
            "contenu", "statut",
        ],
    }
    _CHAMPS_CANAL_MESHTASTIC = [
        "institution_id", "crise_id", "equipe_id", "nom", "psk_hex", "compagnon_id",
        "principal", "actif",
    ]

    @action(detail=True, methods=['get'], url_path='mesh-a-emettre')
    def mesh_a_emettre(self, request, pk=None):
        """Messages mesh que CE satellite doit émettre sur sa radio. Renvoie d'abord les canaux
        nécessaires puis les messages : le satellite doit créer les canaux en premier, sinon la
        FK `canal` est introuvable chez lui (il ne reçoit pas les canaux par ailleurs).

        Un message de canal sans companion désigné n'est jamais renvoyé : sans lui on ne sait pas
        à quel satellite il appartient, et il relève des companions du central."""
        # Même sérialisation que la file montante (dates en ISO, uuid en str) : une seule règle
        # pour les deux sens, plutôt qu'un helper de plus.
        from .sync_outbox import _valeur_serialisable

        satellite = self.get_object()
        self._exiger_compte_service(request, satellite)
        satellite.dernier_contact = timezone.now()
        satellite.save(update_fields=['dernier_contact'])

        messages, canaux = [], {}
        for nom_modele, champs in self._MODELES_MESH_DESCENDANTS.items():
            Modele = apps.get_model('core', nom_modele)
            qs = Modele.objects.filter(
                direction=DirectionMessageMesh.SORTANT,
                statut=StatutMessageMesh.EN_ATTENTE,
                compagnon__satellite=satellite,
                environment=satellite.environment,
            ).select_related('canal').order_by('date_creation')
            for objet in qs:
                messages.append({
                    "modele": nom_modele,
                    "id": str(objet.id),
                    **{c: _valeur_serialisable(getattr(objet, c)) for c in champs},
                })
                if objet.canal_id and objet.canal_id not in canaux:
                    canaux[objet.canal_id] = {
                        "id": str(objet.canal_id),
                        **{c: _valeur_serialisable(getattr(objet.canal, c))
                           for c in self._CHAMPS_CANAL_MESHTASTIC},
                    }
        return Response({"canaux": list(canaux.values()), "messages": messages})

    @action(detail=True, methods=['post'], url_path='mesh-emis')
    def mesh_emis(self, request, pk=None):
        """Accusé : le satellite rapporte l'état local des messages qu'il a tenté d'émettre.
        Payload : {"rapports": [{"modele", "id", "statut", "erreur"}, ...]}.

        Idempotent et sans tout-ou-rien : un rapport invalide n'empêche pas les suivants. Seuls
        les messages SORTANT des companions de CE satellite sont touchés -- un satellite ne peut
        pas modifier l'état d'un message qui n'est pas le sien."""
        satellite = self.get_object()
        self._exiger_compte_service(request, satellite)

        resultats = []
        for rapport in request.data.get('rapports', []):
            nom_modele = (rapport or {}).get('modele')
            objet_id = (rapport or {}).get('id')
            statut = (rapport or {}).get('statut')
            if nom_modele not in self._MODELES_MESH_DESCENDANTS:
                resultats.append({"id": objet_id, "resultat": "erreur", "detail": "Modèle inattendu."})
                continue
            if statut not in StatutMessageMesh.values:
                resultats.append({"id": objet_id, "resultat": "erreur", "detail": "Statut inconnu."})
                continue
            Modele = apps.get_model('core', nom_modele)
            a_poser = {"statut": statut, "erreur": rapport.get('erreur') or None}
            # date_envoi n'existe que sur MessageMeshtasticLog (les messages de canal n'en ont
            # pas) : on ne la pose donc que là, et seulement pour un envoi réellement abouti.
            if nom_modele == "MessageMeshtasticLog" and statut == StatutMessageMesh.ENVOYE:
                a_poser["date_envoi"] = timezone.now()
            try:
                touches = Modele.objects.filter(
                    id=objet_id, direction=DirectionMessageMesh.SORTANT,
                    compagnon__satellite=satellite, environment=satellite.environment,
                ).update(**a_poser)
            except (ValueError, ValidationError, DjangoValidationError):
                # id mal formé : un rapport invalide ne doit pas faire échouer le lot.
                resultats.append({"id": objet_id, "resultat": "erreur", "detail": "Identifiant invalide."})
                continue
            resultats.append({"id": objet_id, "resultat": "applique" if touches else "inconnu"})
        return Response({"resultats": resultats})

    @action(detail=False, methods=['get'], url_path='supervision')
    def supervision(self, request):
        """Vue de supervision inter-collectivités (communes voisines -> préfecture) : pour
        chaque crise active dans le périmètre du viewer (voir _communes_visibles_supervision),
        l'état du/des PC Crise (satellite) de(s) institution(s) mairie/EPCI actrice(s), et les
        contacts de secours de l'institution dès que ce PC Crise n'est pas Actif — cadrage
        "Chantier B" section 5."""
        # Les coordonnées des élus et agents d'une mairie ne vont pas à une structure à accès
        # limité (association non agréée, entreprise) tant qu'on ne lui a rien ouvert.
        from .acces_limite import MESSAGE, Domaine, ferme_pour
        if ferme_pour(request, Domaine.DOSSIERS):
            raise PermissionDenied(MESSAGE)
        communes_visibles = _communes_visibles_supervision(request)
        crises_qs = Crisis.objects.filter(environment=get_active_environment(request), end_date__isnull=True)
        if communes_visibles is None:
            crises = list(crises_qs)
        elif not communes_visibles:
            crises = []
        else:
            crises = [c for c in crises_qs if any(code in communes_visibles for code in c.zone_communes)]

        resultats = []
        # Dernière activité HUMAINE (distincte du dernier contact SATELLITE ci-dessus, qui n'est
        # qu'une synchronisation machine) : dernière ligne de main courante (AuditLog) posée par
        # n'importe quel utilisateur de cette institution, tous objets confondus — pas restreint
        # à CETTE crise précise, car la quasi-totalité des requêtes de consultation (LECTURE,
        # voir AuditTraceMiddleware) ne portent pas de `crise` explicite ; ça resterait un
        # indicateur honnête de "quelqu'un de cette collectivité utilise la plateforme en ce
        # moment", ce qui est le besoin exprimé, plutôt qu'un traçage précis par crise. Mis en
        # cache par institution le temps de la requête : plusieurs crises peuvent partager la
        # même institution actrice.
        cache_derniere_activite = {}

        def derniere_activite_humaine(institution):
            if institution.id not in cache_derniere_activite:
                dernier_log = AuditLog.objects.filter(institution=institution).order_by('-date_action').first()
                cache_derniere_activite[institution.id] = dernier_log.date_action if dernier_log else None
            return cache_derniere_activite[institution.id]

        for crise in crises:
            implications = ImplicationInstitution.objects.filter(
                crise=crise, type_implication=TypeImplication.ACTEUR, statut=StatutImplication.VALIDEE,
            ).select_related('institution', 'institution__type')
            for implication in implications:
                institution = implication.institution
                if (institution.type.code or '').upper() not in ('MAIRIE', 'EPCI'):
                    continue
                satellite = Satellite.objects.filter(
                    institution=institution, statut_enrolement=StatutEnrolementSatellite.APPROUVE,
                ).order_by('-dernier_contact').first()
                etat = SatelliteSerializer(satellite).data['etat'] if satellite else None
                contacts = []
                if etat != 'ACTIF':
                    # Coordonnées de personnes réelles (téléphone et adresse d'un contact de
                    # mairie) : masquées en zone DEMO comme partout ailleurs. Cette liste est
                    # faite pour joindre une collectivité voisine dont le satellite ne répond
                    # plus — en démonstration, il n'y a personne à joindre.
                    demo = get_active_environment(request) == Environment.DEMO
                    contacts = [
                        {
                            "nom": nom_affichable(c.utilisateur, request) or c.utilisateur.email,
                            "fonction": c.fonction,
                            "telephone": mask_phone(c.utilisateur.phone_number) if demo else c.utilisateur.phone_number,
                            "email": mask_email(c.utilisateur.email) if demo else c.utilisateur.email,
                        }
                        for c in ContactInstitution.objects.filter(institution=institution, actif=True)
                        .select_related('utilisateur').order_by('-contact_principal')
                    ]
                resultats.append({
                    "crise_id": str(crise.id), "crise_nom": crise.name,
                    "institution_id": str(institution.id), "institution_nom": institution.nom,
                    "satellite_id": str(satellite.id) if satellite else None,
                    "satellite_etat": etat,
                    "satellite_dernier_contact": satellite.dernier_contact if satellite else None,
                    "derniere_activite_humaine": derniere_activite_humaine(institution),
                    "contacts_secours": contacts,
                })
        return Response(resultats)


class ConflitSynchronisationViewSet(
    EnvironmentScopedViewSetMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Conflits levés par SatelliteViewSet.synchroniser quand un événement mutable (Dossier/
    Mission) arrive avec une version_de_base périmée — jamais résolus automatiquement, voir
    ConflitSynchronisation.__doc__. Pas encore de page frontend dédiée à ce jour (2026-09-18) :
    endpoint consommable directement (Django admin ou un futur écran) en attendant."""

    queryset = ConflitSynchronisation.objects.select_related('satellite', 'satellite__institution', 'resolu_par').all()
    serializer_class = ConflitSynchronisationSerializer
    permission_classes = [IsInstitutionalActor]

    def get_queryset(self):
        qs = super().get_queryset()
        if admin_sans_filtre(self.request, self):
            return qs
        # Ses rattachements actifs ; pour un administrateur, l'institution qu'il regarde.
        mes_institutions = institutions_visibles(self.request)
        return qs.filter(satellite__institution_id__in=mes_institutions)

    @action(detail=True, methods=['post'], url_path='resoudre')
    def resoudre(self, request, pk=None):
        """Body : {"choix": "GARDE_CENTRAL"|"GARDE_LOCAL"}. GARDE_LOCAL applique
        `payload_local` sur l'objet central (le satellite avait raison) ; GARDE_CENTRAL ne
        touche à rien (l'état central actuel est conservé tel quel). Dans les deux cas, la
        copie locale du satellite reste divergente tant qu'un futur mécanisme de rafraîchissement
        Dossier/Mission (SatelliteViewSet.donnees ne couvre aujourd'hui que Crisis/Request/
        Offer/Information) ne la corrige pas — limite connue, non résolue à ce jour."""
        conflit = self.get_object()
        if conflit.statut != StatutConflitSynchronisation.EN_ATTENTE:
            raise ValidationError("Ce conflit a déjà été résolu.")
        # Vocabulaire d'API volontairement plus court que les valeurs stockées
        # (RESOLU_GARDE_CENTRAL/RESOLU_GARDE_LOCAL) : le client choisit une action
        # ("GARDE_CENTRAL"/"GARDE_LOCAL"), pas un état déjà résolu.
        choix_vers_statut = {
            "GARDE_CENTRAL": StatutConflitSynchronisation.RESOLU_GARDE_CENTRAL,
            "GARDE_LOCAL": StatutConflitSynchronisation.RESOLU_GARDE_LOCAL,
        }
        choix = choix_vers_statut.get(request.data.get('choix'))
        if choix is None:
            raise ValidationError("choix doit être GARDE_CENTRAL ou GARDE_LOCAL.")

        if choix == StatutConflitSynchronisation.RESOLU_GARDE_LOCAL:
            ModeleClasse = apps.get_model('core', conflit.modele)
            objet = ModeleClasse.objects.filter(pk=conflit.objet_id).first()
            if objet is not None:
                for champ, valeur in conflit.payload_local.items():
                    setattr(objet, champ, valeur)
                objet.save()

        conflit.statut = choix
        conflit.resolu_le = timezone.now()
        conflit.resolu_par = request.user
        conflit.save(update_fields=['statut', 'resolu_le', 'resolu_par'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="ConflitSynchronisation", objet_id=conflit.id,
            commentaire=f"Conflit de synchronisation résolu : {choix}.",
        )
        return Response(ConflitSynchronisationSerializer(conflit).data)
