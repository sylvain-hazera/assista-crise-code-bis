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
"""
from django.db import IntegrityError, transaction

from .models import ContactInstitution, Institution, InstitutionType, User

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

    compteurs["desactives"] = (
        User.objects.filter(institution_id=infos["id"], is_active=True, is_superuser=False)
        .exclude(pk__in=recus).update(is_active=False)
    )
    if "rattachements" in donnees:   # un central plus ancien ne les envoie pas : on n'y touche pas
        compteurs["rattachements"] = appliquer_rattachements(infos["id"], donnees["rattachements"], recus)
    return compteurs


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
