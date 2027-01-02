"""Les partenaires prévenus automatiquement des pré-alertes et activations de PCS (05/12/2026).

Demande de Sylvain : les institutions comme le SDIS, la préfecture ou la gendarmerie
enregistrent des adresses de contact (ContactActivationPCS) ; quand une commune de leur secteur
se met en pré-alerte, active son plan communal de sauvegarde ou le fait évoluer (post-urgence,
direction des opérations, fin de crise), elles sont prévenues sans que personne n'ait à y penser.

Différent de l'annuaire d'alerte de la commune (core/alertes_pcs.py) : là, c'est la commune qui
choisit qui prévenir et clique « envoyer ». Ici, c'est le partenaire qui s'abonne, et rien
n'attend de clic.

Garde-fous :
- seulement en production, jamais pour une crise d'essai ;
- seulement pour une commune (ou une intercommunalité, pour son PICS) ;
- une même nouvelle ne part qu'une fois vers la même adresse (EnvoiActivationPCS.cle) ;
- l'envoi se fait dans le worker, après l'enregistrement : il ne retarde ni ne fait échouer
  le geste de la cellule ;
- l'email accompagne l'information directe de la préfecture par la commune (téléphone à la
  permanence), il ne la remplace pas : la case « préfecture informée » reste cochée par la
  cellule (05/12/2026).

Le message est un point de situation daté (fiche_situation) : posture, direction des
opérations, contact (PC, astreinte), localisation, centres d'accueil, CRM, dernier point de
situation ou premiers éléments du recueil des faits. Chaque point de situation diffusé par la
commune repart en suivi.
"""
import logging

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from .heure_locale import fuseau_de_l_institution, fuseau_pour, heure_pour

logger = logging.getLogger(__name__)

#: Qui peut annoncer : une commune (PCS) ou une intercommunalité (PICS).
TYPES_ANNONCEURS = {"MAIRIE", "EPCI"}

#: Les partenaires dont une commune peut tenir ou compléter la fiche, et la catégorie de
#: l'annuaire de crise de la commune qui leur correspond. La sous-préfecture n'a pas encore de
#: fiche (son secteur est l'arrondissement) : seules les adresses de l'annuaire servent.
GENRES = {
    # En Nouvelle-Calédonie (19/12/2026), la sécurité civile du territoire (DSCGR) tient le rôle
    # de la préfecture : c'est elle que les communes préviennent (voir partenaire()).
    "prefecture": {"types": ("prefecture", "dscgr"), "categorie": "PREFECTURE", "libelle": "Préfecture",
                   "fiche": True},
    "sdis": {"types": ("sdis",), "categorie": "SDIS", "libelle": "SDIS", "fiche": True},
    "gendarmerie": {"types": ("gendarmerie",), "categorie": "GENDARMERIE_POLICE", "libelle": "Gendarmerie",
                    "fiche": True},
    "sous_pref": {"types": ("sous_pref",), "categorie": "SOUS_PREFECTURE", "libelle": "Sous-préfecture",
                  "fiche": False},
}
GENRE_PAR_CATEGORIE = {g["categorie"]: cle for cle, g in GENRES.items()}
GENRE_PAR_CATEGORIE["DSCGR"] = "prefecture"

#: Hors métropole, le partenaire d'un genre peut être une autre institution (19/12/2026).
PARTENAIRES_DU_TERRITOIRE = {
    ("988", "prefecture"): ("dscgr", "Sécurité civile de Nouvelle-Calédonie (DSCGR)"),
    ("987", "prefecture"): ("haut_commissariat", "Haut-commissariat de la République en Polynésie française"),
}


def genre_de(institution):
    code = (institution.type.code or "").lower() if institution and institution.type_id else ""
    return next((cle for cle, g in GENRES.items() if code in g["types"]), "")


def partenaire(genre, departement_code, creer=False):
    """La fiche du partenaire de ce genre pour le département : l'institution existante, ou une
    fiche créée sans compte (si `creer`) que les communes rempliront et que le partenaire
    reprendra en créant son compte."""
    from .geo_reference import DEPARTEMENTS
    from .models import Institution, InstitutionType

    g = GENRES.get(genre)
    if not g or not g["fiche"] or not departement_code:
        return None
    # Les codes de type existent en minuscules et en majuscules selon l'époque (« sdis », « SDIS »).
    par_type = Q()
    for code in g["types"]:
        par_type |= Q(type__code__iexact=code)
    trouvee = (Institution.objects.filter(par_type, departement_code=departement_code, actif=True)
               .order_by("date_creation").first())
    if trouvee or not creer:
        return trouvee
    code_type, libelle = g["types"][0], g["libelle"]
    nom_dep = DEPARTEMENTS.get(departement_code, departement_code)
    nom = f"{libelle} — {nom_dep}"
    if (departement_code, genre) in PARTENAIRES_DU_TERRITOIRE:
        code_type, libelle = PARTENAIRES_DU_TERRITOIRE[(departement_code, genre)]
        nom = libelle
    itype = InstitutionType.objects.filter(code__iexact=code_type).first()
    if itype is None:
        itype = InstitutionType.objects.create(code=code_type, libelle=libelle, est_public=True)
    fiche = Institution.objects.create(nom=nom, type=itype, actif=True)
    # Sans commune du siège, save() ne calcule pas le secteur : on le pose.
    Institution.objects.filter(pk=fiche.pk).update(
        departement_code=departement_code, secteur_niveau_effectif="departement", secteur_nom=nom_dep)
    fiche.refresh_from_db()
    return fiche


def institutions_couvrant(commune):
    """Les institutions actives dont le secteur contient la commune, et qui ont au moins une
    adresse d'activation en service. La commune elle-même n'en fait jamais partie."""
    from .models import Institution

    secteur = Q(secteur_niveau_effectif="national")
    if commune.departement_code:
        secteur |= Q(secteur_niveau_effectif="departement", departement_code=commune.departement_code)
    if commune.region_code:
        secteur |= Q(secteur_niveau_effectif="region", region_code=commune.region_code)
    if commune.epci_code:
        secteur |= Q(secteur_niveau_effectif="epci", epci_code=commune.epci_code)
    if commune.commune_code:
        secteur |= Q(secteur_niveau_effectif="commune", commune_code=commune.commune_code)
    return (Institution.objects.filter(secteur, actif=True, contacts_activation_pcs__actif=True)
            .exclude(pk=commune.pk).distinct())


def annoncer(crise, commune, evenement, detail, cle, auteur=None):
    """À appeler au moment du geste (déclaration de crise, changement de posture…). Ne lève
    jamais. L'envoi part dans le worker, une fois la transaction enregistrée."""
    from .models import Environment

    try:
        type_code = (commune.type.code or "").upper() if commune.type_id else ""
        if crise.essai or crise.environment != Environment.PROD or type_code not in TYPES_ANNONCEURS:
            return False
        args = (str(crise.pk), str(commune.pk), evenement, detail, cle, str(auteur.pk) if auteur else None)

        def lancer():
            from .tasks import diffuser_activation_pcs_task
            try:
                diffuser_activation_pcs_task.delay(*args)
            except Exception:  # noqa: BLE001 -- file indisponible : on envoie sur place
                logger.warning("File de tâches indisponible : diffusion PCS sur place", exc_info=True)
                diffuser(*args)

        transaction.on_commit(lancer)
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Annonce PCS non préparée (crise %s, commune %s)", crise.pk, commune.pk)
        return False


#: Longueur gardée de chaque rubrique d'un point de situation dans l'email.
RUBRIQUE_MAX = 800


def _court(texte, n=RUBRIQUE_MAX):
    texte = " ".join((texte or "").split())
    return texte if len(texte) <= n else texte[: n - 1].rstrip() + "…"


def _heure(d, fuseau):
    """Heure courte, sans mention : le message dit une seule fois, en tête, le fuseau utilisé."""
    return heure_pour(d, "%d/%m à %Hh%M", fuseau=fuseau, mention=False) if d else ""


def fiche_situation(crise, commune, etat, fuseau=None):
    """La situation à date, en lignes de texte (05/12/2026) : ce que le SDIS, la préfecture ou
    le COD veulent savoir en ouvrant le message, sans avoir à rappeler la mairie. Rien n'y est
    inventé : une rubrique sans donnée est omise. Les heures sont dans `fuseau` (celui du
    destinataire, annoncé en tête du message), à défaut dans celui de la commune."""
    fuseau = fuseau or fuseau_pour(institution=commune)
    from .astreintes import astreinte_du_moment
    from .geo_lookup import commune_from_code_cached
    from .models import PointOperationnel, PointSituation, RecueilFaits

    lignes = [f"Événement : {crise.name} ({crise.get_type_display()}), déclaré le {_heure(crise.start_date, fuseau)}."]
    if etat is not None:
        lignes.append(f"Posture : {etat.get_posture_display()} depuis le {_heure(etat.posture_depuis, fuseau)}.")
        lignes.append(f"Direction des opérations de secours : {etat.get_dos_display()}.")

    # Contact
    contact = []
    points = list(PointOperationnel.objects.filter(crise=crise, actif=True, date_fermeture__isnull=True)
                  .select_related("type").order_by("date_ouverture"))
    pc = next((p for p in points if p.type and p.type.code == "CELLULE_CRISE"), None)
    if pc:
        contact.append(f"Poste de commandement : {pc.nom}" + (f", {_court(pc.adresse, 200)}" if pc.adresse else ""))
    try:
        astreinte = astreinte_du_moment(commune, crise.environment) or {}
    except Exception:  # noqa: BLE001
        astreinte = {}
    if astreinte.get("personne") or astreinte.get("telephone"):
        contact.append("Astreinte : " + " — ".join(p for p in (astreinte.get("personne"), astreinte.get("telephone")) if p))
    if commune.telephone:
        contact.append(f"Mairie : {commune.telephone}")
    if contact:
        lignes += ["", "CONTACT"] + [f"- {c}" for c in contact]

    # Localisation
    lieu = ["", "LOCALISATION"]
    from .territoire_crise import libelle as territoire_de
    territoire = territoire_de(crise)
    if territoire:
        lieu.append(f"- Territoire : {territoire}")
    elif crise.location:
        lat, lon = crise.location.y, crise.location.x
        lieu.append(f"- Point : {lat:.5f}, {lon:.5f} — https://www.openstreetmap.org/?mlat={lat:.5f}&mlon={lon:.5f}#map=14/{lat:.5f}/{lon:.5f}")
    if crise.radius and not territoire:
        lieu.append(f"- Rayon : {crise.radius} km")
    noms = [commune_from_code_cached(c) or c for c in (crise.zone_communes or [])[:15]]
    if noms:
        lieu.append("- Communes concernées : " + ", ".join(noms) + (" …" if len(crise.zone_communes) > 15 else ""))
    if len(lieu) > 2:
        lignes += lieu

    # Centres d'accueil, CRM, autres points
    def _point(p):
        bouts = [p.nom]
        if p.adresse:
            bouts.append(_court(p.adresse, 200))
        if p.capacite_accueil:
            bouts.append(f"{p.capacite_accueil} places")
        if p.date_ouverture:
            bouts.append(f"ouvert le {_heure(p.date_ouverture, fuseau)}")
        return "- " + ", ".join(bouts)

    accueil = [p for p in points if p.type and p.type.code == "HEBERGEMENT"]
    crm = [p for p in points if p.type and p.type.code == "REGROUPEMENT_MOYENS"]
    autres = [p for p in points if p.type and p.type.code not in ("HEBERGEMENT", "REGROUPEMENT_MOYENS", "CELLULE_CRISE")]
    if accueil:
        lignes += ["", "CENTRES D'ACCUEIL OUVERTS (CAI / CARE)"] + [_point(p) for p in accueil]
    if crm:
        lignes += ["", "CENTRE DE REGROUPEMENT DES MOYENS"] + [_point(p) for p in crm]
    if autres:
        compte = {}
        for p in autres:
            compte[p.type.libelle] = compte.get(p.type.libelle, 0) + 1
        lignes += ["", "AUTRES POINTS OUVERTS"] + [f"- {lib} : {n}" for lib, n in sorted(compte.items())]

    # Dernier point de situation, sinon le premier recueil des faits
    point = PointSituation.objects.filter(crise=crise, institution=commune).order_by("-diffuse_le").first()
    if point:
        lignes += ["", f"DERNIER POINT DE SITUATION (n° {point.numero or '?'}, {_heure(point.diffuse_le, fuseau)})"]
        for titre, texte in (("Bilan", point.bilan), ("Situation", point.situation), ("Évolution", point.evolution),
                             ("Actions en cours", point.actions_en_cours), ("Actions à prévoir", point.actions_a_prevoir),
                             ("Difficultés", point.difficultes), ("Observations", point.texte)):
            if (texte or "").strip():
                lignes.append(f"- {titre} : {_court(texte)}")
    else:
        recueil = RecueilFaits.objects.filter(crise=crise, institution=commune).order_by("-cree_le").first()
        if recueil:
            lignes += ["", f"PREMIERS ÉLÉMENTS (recueil des faits du {_heure(recueil.cree_le, fuseau)})"]
            for titre, texte in (("Faits", recueil.quoi), ("Où", recueil.ou), ("Impact humain", recueil.impact_humain),
                                 ("Mesures prises", recueil.mesures_prises)):
                if (texte or "").strip():
                    lignes.append(f"- {titre} : {_court(texte)}")
    if crise.cadence_points_h:
        lignes += ["", f"Points de situation prévus toutes les {crise.cadence_points_h} h."]
    return lignes


def _message(crise, commune, destinataire, nom, evenement, detail, etat, lien_personnel):
    from .models import EvenementPCS

    fuseau = fuseau_de_l_institution(destinataire) or fuseau_pour(institution=commune)
    quand = heure_pour(timezone.now(), "%d/%m/%Y à %Hh%M", fuseau=fuseau)
    titre = {
        EvenementPCS.PRE_ALERTE: f"Pré-alerte : {commune.nom} se met en vigilance",
        EvenementPCS.ACTIVATION: f"PCS activé : {commune.nom}",
        EvenementPCS.SUIVI: f"Suivi PCS : {commune.nom} — {detail}",
    }[evenement]
    lignes = [f"{titre}.", f"Situation au {quand}.", ""] + fiche_situation(crise, commune, etat, fuseau)
    lignes += [
        "",
        "Ce message accompagne l'information directe de la commune ; il ne la remplace pas.",
        "",
        f"Bien reçu, ou suivre la crise en ligne (création de compte pour {nom}) :",
        lien_personnel,
        "",
        f"Message automatique : cette adresse figure dans la fiche de {nom} pour les activations de PCS "
        f"(tenue par le service, ou complétée par les communes). Pour la corriger : Assista-Crise, menu "
        "« Activations de PCS ».",
        "",
        "{signature}",
    ]
    return titre, "\n".join(lignes)


def adresses_en_service(institution):
    """Les adresses de la fiche qui reçoivent en ce moment : actives, et pour une adresse « COD »,
    seulement pendant une ouverture du COD. Une fiche dont rien n'est en service laisse
    l'annuaire de la commune servir de contact par défaut."""
    from .models import OuvertureCOD, ServicePartenairePCS

    actives = list(institution.contacts_activation_pcs.filter(actif=True))
    if any(c.service == ServicePartenairePCS.COD for c in actives) and OuvertureCOD.en_cours(institution) is None:
        actives = [c for c in actives if c.service != ServicePartenairePCS.COD]
    return actives


def communes_en_crise(departement_code):
    """Les communes du département en vigilance ou PCS activé, sur une crise réelle en cours."""
    from .models import Environment, EtatCellule

    if not departement_code:
        return []
    return list(EtatCellule.objects.filter(
        environment=Environment.PROD, crise__end_date__isnull=True, crise__essai=False,
        institution__departement_code=departement_code,
        posture__in=[EtatCellule.Posture.VIGILANCE, EtatCellule.Posture.ACTIVE],
    ).select_related("crise", "institution", "institution__type").order_by("institution__nom")[:40])


def ouvrir_cod(prefecture, auteur):
    """Ouvre le COD et envoie aux adresses « COD » la situation de chaque commune du département
    en vigilance ou PCS activé : le COD part de l'état connu, pas d'une page blanche. Rend
    (ouverture, nombre d'adresses prévenues). Déjà ouvert : rien ne change, rien ne part."""
    from .branding import send_branded_mail
    from .models import Environment, OuvertureCOD, ServicePartenairePCS

    deja = OuvertureCOD.en_cours(prefecture)
    if deja:
        return deja, 0
    with transaction.atomic():
        ouverture = OuvertureCOD.objects.create(institution=prefecture, ouvert_par=auteur,
                                                environment=getattr(prefecture, "environment", Environment.PROD))
    adresses = [c.email for c in prefecture.contacts_activation_pcs.filter(actif=True, service=ServicePartenairePCS.COD)]
    if not adresses:
        return ouverture, 0
    etats = communes_en_crise(prefecture.departement_code)
    fuseau = fuseau_pour(institution=prefecture)
    quand = heure_pour(ouverture.ouvert_le, "%d/%m/%Y à %Hh%M", fuseau=fuseau)
    lignes = [f"COD ouvert le {quand}.", ""]
    if not etats:
        lignes.append("Aucune commune du département n'est en vigilance ni n'a activé son PCS pour l'instant.")
    else:
        lignes.append(f"{len(etats)} commune(s) du département en vigilance ou PCS activé :")
        for etat in etats:
            lignes += ["", "—" * 20, f"{etat.institution.nom} · {etat.crise.name}"]
            lignes += fiche_situation(etat.crise, etat.institution, etat, fuseau)
    lignes += ["", "Vous recevrez désormais les activations et les points de situation des communes, "
                   "jusqu'à la fermeture du COD dans Assista-Crise (menu « Activations de PCS »).", "", "{signature}"]
    prevenues = 0
    for email in adresses:
        try:
            send_branded_mail(None, prefecture, subject=f"COD ouvert : situation des communes ({len(etats)})",
                              message="\n".join(lignes), recipient_list=[email], fail_silently=False)
            prevenues += 1
        except Exception:  # noqa: BLE001
            logger.warning("Récapitulatif d'ouverture du COD non envoyé", exc_info=True)
    return ouverture, prevenues


def fermer_cod(prefecture, auteur):
    from .models import OuvertureCOD

    ouverture = OuvertureCOD.en_cours(prefecture)
    if ouverture:
        ouverture.ferme_le, ouverture.ferme_par = timezone.now(), auteur
        ouverture.save(update_fields=["ferme_le", "ferme_par"])
    return ouverture


def destinations(commune, evenement):
    """Les adresses à prévenir pour cette commune et cet événement, sans doublon :
    1. la fiche de chaque partenaire dont le secteur contient la commune ;
    2. à défaut, pour un genre de partenaire dont la fiche n'a aucune adresse en service,
       les adresses de l'annuaire de crise de la commune (souvent l'accueil général) --
       « contact par défaut tant qu'il n'y en a pas d'autre ».
    Rend [(email, contact, interlocuteur, institution, genre, nom)]."""
    from .crypto_fields import blind_index
    from .models import InterlocuteurAlertePCS

    vues, resultat, genres_tenus = set(), [], set()
    for inst in institutions_couvrant(commune).select_related("type"):
        actives = adresses_en_service(inst)
        if actives:
            genres_tenus.add(genre_de(inst))
        for c in actives:
            if c.recoit(evenement) and c.email_bidx not in vues:
                vues.add(c.email_bidx)
                resultat.append((c.email, c, None, inst, genre_de(inst), inst.nom))
    for i in InterlocuteurAlertePCS.objects.filter(institutions=commune, actif=True):
        genre = GENRE_PAR_CATEGORIE.get(i.categorie)
        if not genre or not i.email or (GENRES[genre]["fiche"] and genre in genres_tenus):
            continue
        empreinte = blind_index(i.email.strip().lower())
        if empreinte in vues:
            continue
        vues.add(empreinte)
        inst = partenaire(genre, commune.departement_code)
        resultat.append((i.email.strip().lower(), None, i, inst, genre, i.organisme or (inst.nom if inst else i.nom)))
    return resultat


def lien(envoi):
    from django.conf import settings
    return f"{settings.SERVER_URL.rstrip('/')}/suivi-pcs/{envoi.jeton}"


def diffuser(crise_id, commune_id, evenement, detail, cle, auteur_id=None):
    """Envoie la nouvelle à chaque adresse (voir `destinations`). Rend le nombre d'adresses
    prévenues. Chaque message porte ses propres liens « bien reçu » et « suivre en ligne »."""
    import secrets

    from .branding import send_branded_mail
    from .crypto_fields import blind_index
    from .main_courante_cellule import ecrire
    from .models import Crisis, EnvoiActivationPCS, EtatCellule, Institution, User

    crise = Crisis.objects.filter(pk=crise_id).first()
    commune = Institution.objects.filter(pk=commune_id).select_related("type").first()
    if crise is None or commune is None:
        return 0
    etat = EtatCellule.objects.filter(crise=crise, institution=commune, environment=crise.environment).first()
    prevenus = {}
    for email, contact, interlocuteur, inst, genre, nom in destinations(commune, evenement):
        try:
            with transaction.atomic():
                envoi = EnvoiActivationPCS.objects.create(
                    crise=crise, commune=commune, destinataire=inst, destinataire_nom=nom[:255], genre=genre,
                    contact=contact, interlocuteur=interlocuteur, email=email, email_bidx=blind_index(email),
                    evenement=evenement, detail=detail[:200], cle=cle[:120], jeton=secrets.token_urlsafe(32),
                    # « Pas encore parti » tant que le message n'est pas remis au relais
                    # (22/12/2026) : créée ENVOYE, la ligne le restait si la tâche mourait avant
                    # l'envoi, et un échec n'était jamais repris.
                    statut=EnvoiActivationPCS.Statut.ECHEC,
                    environment=crise.environment)
        except IntegrityError:
            # Déjà envoyée à cette adresse... sauf si l'envoi avait échoué : on le reprend.
            envoi = EnvoiActivationPCS.objects.filter(
                crise=crise, commune=commune, cle=cle[:120], email_bidx=blind_index(email),
                statut=EnvoiActivationPCS.Statut.ECHEC).first()
            if envoi is None:
                continue
        titre, message = _message(crise, commune, inst, nom, evenement, detail, etat, lien(envoi))
        try:
            send_branded_mail(None, commune, subject=titre, message=message, recipient_list=[email],
                              fail_silently=False)
        except Exception:  # noqa: BLE001
            logger.warning("Activation PCS non envoyée (envoi %s)", envoi.pk, exc_info=True)
            EnvoiActivationPCS.objects.filter(pk=envoi.pk).update(statut=EnvoiActivationPCS.Statut.ECHEC)
            continue
        EnvoiActivationPCS.objects.filter(pk=envoi.pk).update(statut=EnvoiActivationPCS.Statut.ENVOYE)
        prevenus[nom] = prevenus.get(nom, 0) + 1
    if not prevenus:
        return 0

    auteur = User.objects.filter(pk=auteur_id).first() if auteur_id else None
    liste = ", ".join(f"{nom} ({n} adresse{'s' if n > 1 else ''})" for nom, n in sorted(prevenus.items()))
    try:
        ecrire(commune, crise, auteur, f"Prévenus automatiquement ({detail}) : {liste}.",
               categorie="ACTION", importance="IMPORTANTE", origine="Diffusion automatique",
               environment=crise.environment)
    except Exception:  # noqa: BLE001
        logger.warning("Main courante non écrite après diffusion PCS", exc_info=True)
    return sum(prevenus.values())


def reste_a_envoyer(crise_id, commune_id, cle) -> int:
    """Combien d'adresses n'ont pas reçu cette nouvelle (envoi en échec ou jamais conclu)."""
    from .models import EnvoiActivationPCS

    return EnvoiActivationPCS.objects.filter(crise_id=crise_id, commune_id=commune_id, cle=cle[:120],
                                             statut=EnvoiActivationPCS.Statut.ECHEC).count()


def noter_les_echecs(crise_id, commune_id, cle, auteur_id=None) -> int:
    """Après le dernier essai : la main courante de la commune nomme les partenaires que le
    message n'a pas atteints, pour qu'on les prévienne par téléphone. Jusqu'au 22/12/2026 un
    échec ne se voyait nulle part, et la cellule croyait ses partenaires prévenus."""
    from .main_courante_cellule import ecrire
    from .models import Crisis, EnvoiActivationPCS, Institution, User

    echecs = list(EnvoiActivationPCS.objects.filter(crise_id=crise_id, commune_id=commune_id, cle=cle[:120],
                                                    statut=EnvoiActivationPCS.Statut.ECHEC))
    if not echecs:
        return 0
    crise = Crisis.objects.filter(pk=crise_id).first()
    commune = Institution.objects.filter(pk=commune_id).first()
    if crise is None or commune is None:
        return len(echecs)
    noms = sorted({e.destinataire_nom or "partenaire sans nom" for e in echecs})
    try:
        ecrire(commune, crise, User.objects.filter(pk=auteur_id).first() if auteur_id else None,
               "Message automatique NON REMIS à : " + ", ".join(noms) + ". Prévenez-les par téléphone.",
               categorie="ACTION", importance="IMPORTANTE", origine="Diffusion automatique",
               environment=crise.environment)
    except Exception:  # noqa: BLE001
        logger.warning("Main courante non écrite après échec de diffusion PCS", exc_info=True)
    return len(echecs)
