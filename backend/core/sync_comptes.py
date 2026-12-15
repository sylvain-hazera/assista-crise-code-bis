"""Copie locale, sur un satellite FULL, des comptes de son institution (SatelliteViewSet.comptes)
pour que chacun se connecte à l'instance locale avec ses identifiants habituels sans internet.

- L'institution est recopiée telle quelle (QuerySet : pas d'Institution.save(), qui interroge
  des services géographiques en ligne) ; son type est retrouvé par code, créé s'il manque.
- Un compte est créé ou mis à jour par id, mot de passe = hash reçu (jamais de clair). Le
  compte admin local du satellite et les comptes locaux d'une autre institution ne sont jamais
  touchés.
- Un compte de l'institution qui n'est plus dans la liste du central (parti, désactivé) est
  désactivé localement, pas supprimé : ses écritures locales gardent leur auteur.
- L'accès à la zone de démonstration (demo_role) suit celui du central.
- Les rattachements de ces comptes à l'institution (actif, bureau, statut) suivent aussi le
  central (15/12/2026) : sans eux, le bureau d'une association n'avait pas la main sur ses
  membres hors ligne. Écrits par QuerySet (pas de save(), qui provisionne les salons Matrix) ;
  un rattachement absent du central est désactivé, pas supprimé.
- Les candidatures à l'association (15/12/2026) : le satellite est la référence de son bureau.
  Les candidats en cours y ont leur compte, INACTIF jusqu'à l'acceptation. Une décision prise
  ici et pas encore remontée au central (file de synchronisation) n'est jamais écrasée.
"""
from django.db import IntegrityError, transaction
from django.utils.dateparse import parse_datetime

from .models import CandidatureAssociation, ContactInstitution, Institution, InstitutionType, User

CHAMPS_INSTITUTION = (
    "nom", "commune_code", "commune_nom", "epci_code", "departement_code", "region_code",
    "secteur_niveau_effectif", "secteur_nom", "environment",
)
CHAMPS_COMPTE = ("username", "email", "first_name", "last_name", "type")


@transaction.atomic
def appliquer_comptes(donnees: dict) -> dict:
    infos = donnees["institution"]
    type_institution, _ = InstitutionType.objects.get_or_create(
        code=infos["type_code"], defaults={"libelle": infos.get("type_libelle") or infos["type_code"]},
    )
    champs = {k: infos.get(k) for k in CHAMPS_INSTITUTION}
    champs["type"] = type_institution
    if Institution.objects.filter(pk=infos["id"]).exists():
        Institution.objects.filter(pk=infos["id"]).update(**champs)
    else:
        Institution.objects.bulk_create([Institution(id=infos["id"], **champs)])

    compteurs = {"crees": 0, "mis_a_jour": 0, "desactives": 0}
    recus = set()
    compteurs["ignores"] = 0
    for compte in donnees.get("comptes", []):
        recus.add(compte["id"])
        utilisateur = User.objects.filter(pk=compte["id"]).first()
        nouveau = utilisateur is None
        if nouveau:
            utilisateur = User(id=compte["id"])
        elif utilisateur.is_superuser:
            compteurs["ignores"] += 1   # jamais l'admin local
            continue
        for champ in CHAMPS_COMPTE:
            setattr(utilisateur, champ, compte.get(champ) or "")
        # Accès à la zone de démonstration (null = aucun) : recopié tel quel, pour qu'une démo
        # puisse se faire sur le satellite avec les mêmes droits qu'au central.
        utilisateur.demo_role = compte.get("demo_role") or None
        utilisateur.password = compte["password"]
        utilisateur.institution_id = infos["id"]
        utilisateur.is_active = True
        utilisateur.enabled = True
        utilisateur.is_staff = False
        try:
            with transaction.atomic():   # un email déjà pris localement ne bloque pas les autres
                utilisateur.save()
        except IntegrityError:
            compteurs["ignores"] += 1
            continue
        compteurs["crees" if nouveau else "mis_a_jour"] += 1

    # Accepté ici, pas encore remonté : le central ne le connaît pas encore comme membre, ce
    # n'est pas un départ.
    acceptes_en_attente = _acceptes_pas_encore_remontes(infos["id"])
    compteurs["desactives"] = (
        User.objects.filter(institution_id=infos["id"], is_active=True, is_superuser=False)
        .exclude(pk__in=recus).exclude(pk__in=acceptes_en_attente).update(is_active=False)
    )
    if "rattachements" in donnees:   # un central plus ancien ne les envoie pas : on n'y touche pas
        compteurs["rattachements"] = appliquer_rattachements(infos["id"], donnees["rattachements"], recus)
    if "candidatures" in donnees:
        compteurs["candidatures"] = appliquer_candidatures(
            infos["id"], donnees["candidatures"], donnees.get("candidats", []))
    return compteurs


def _decisions_locales_en_attente():
    """Ids des candidatures décidées ici dont l'événement n'est pas encore parti au central."""
    from .models import EtatEvenementSynchronisation, EvenementSynchronisation
    return {str(i) for i in EvenementSynchronisation.objects.filter(
        modele="CandidatureAssociation").exclude(etat=EtatEvenementSynchronisation.SYNCHRONISE)
        .values_list("objet_id", flat=True)}


def _acceptes_pas_encore_remontes(institution_id):
    en_attente = _decisions_locales_en_attente()
    return list(CandidatureAssociation.objects.filter(
        institution_id=institution_id, etape=CandidatureAssociation.Etape.ACCEPTE, pk__in=en_attente)
        .values_list("utilisateur_id", flat=True))


def appliquer_candidatures(institution_id, candidatures, candidats) -> int:
    """Crée les comptes des candidats (inactifs), puis crée ou met à jour les candidatures par
    QuerySet (aucun signal : rien ne repart vers le central). Rend le nombre de candidatures."""
    for compte in candidats:
        if User.objects.filter(pk=compte["id"]).exists():
            continue   # déjà là (accepté ici, ou membre ailleurs) : on ne touche à rien
        utilisateur = User(id=compte["id"], is_active=False, enabled=False, is_staff=False,
                           demo_role=compte.get("demo_role") or None, password=compte["password"])
        for champ in CHAMPS_COMPTE:
            setattr(utilisateur, champ, compte.get(champ) or "")
        try:
            with transaction.atomic():
                utilisateur.save()
        except IntegrityError:
            continue

    en_attente = _decisions_locales_en_attente()
    nombre = 0
    for c in candidatures:
        if c["id"] in en_attente:
            continue   # la décision prise ici part au central : elle fait foi jusque-là
        if not User.objects.filter(pk=c["utilisateur"]).exists():
            continue
        champs = {"etape": c["etape"], "message_candidat": c.get("message_candidat") or None,
                  "motif_refus": c.get("motif_refus") or "", "environment": c.get("environment") or "PROD"}
        if c.get("date_decision"):
            champs["date_decision"] = parse_datetime(c["date_decision"])
        existante = CandidatureAssociation.objects.filter(pk=c["id"])
        if existante.exists():
            existante.update(**champs)
        else:
            try:
                with transaction.atomic():
                    CandidatureAssociation.objects.bulk_create([CandidatureAssociation(
                        id=c["id"], institution_id=institution_id, utilisateur_id=c["utilisateur"], **champs)])
            except IntegrityError:
                continue
            if c.get("date_demande"):
                CandidatureAssociation.objects.filter(pk=c["id"]).update(date_demande=parse_datetime(c["date_demande"]))
        nombre += 1
    return nombre


CHAMPS_RATTACHEMENT = ("actif", "membre_bureau", "contact_principal", "statut", "environment")


def appliquer_rattachements(institution_id, rattachements, comptes_recus) -> int:
    """Crée ou met à jour les rattachements reçus ; désactive ceux des comptes du central qui n'y
    sont plus. Un rattachement dont le compte n'a pas pu être copié est ignoré."""
    presents = set(User.objects.filter(pk__in=[r["utilisateur"] for r in rattachements]).values_list("pk", flat=True))
    presents = {str(pk) for pk in presents}
    gardes = set()
    # Le contact principal est unique par institution : on le retire d'abord partout, puis on
    # le repose sur celui que désigne le central.
    ContactInstitution.objects.filter(institution_id=institution_id, contact_principal=True).update(contact_principal=False)
    for r in rattachements:
        if r["utilisateur"] not in presents:
            continue
        champs = {k: r.get(k) for k in CHAMPS_RATTACHEMENT if r.get(k) is not None}
        existant = ContactInstitution.objects.filter(pk=r["id"])
        if not existant.exists():
            # Même personne déjà rattachée localement sous un autre identifiant : on la reprend.
            existant = ContactInstitution.objects.filter(
                institution_id=institution_id, utilisateur_id=r["utilisateur"], environment=r.get("environment"))
        if existant.exists():
            existant.update(**champs)
            gardes.update(str(pk) for pk in existant.values_list("pk", flat=True))
        else:
            try:
                with transaction.atomic():
                    ContactInstitution.objects.bulk_create([ContactInstitution(
                        id=r["id"], institution_id=institution_id, utilisateur_id=r["utilisateur"], **champs)])
                gardes.add(r["id"])
            except IntegrityError:
                continue
    (ContactInstitution.objects.filter(institution_id=institution_id, utilisateur_id__in=comptes_recus, actif=True)
     .exclude(pk__in=gardes).update(actif=False, membre_bureau=False))
    return len(gardes)
