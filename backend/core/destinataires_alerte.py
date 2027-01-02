"""Qui est prévenu, et de quoi (Sylvain, 01/01/2027) : le tableau des destinataires des alertes
automatiques d'une structure ou d'une coordination départementale.

Une ligne = une personne, un rôle (« Technicien d'astreinte », tenu par quelqu'un, au besoin par
périodes) ou l'astreinte du plan communal ; plus les alertes choisies, le niveau et les moyens.

Règles :
- tableau vide : tous les comptes de la structure sont prévenus, ou les cadres d'une association
  (alertes_naturelles.destinataires) ;
- RATTRAPAGE, non désactivable (Sylvain, 01/01/2027) : l'astreinte ou un rôle qui devait recevoir
  l'alerte n'est tenu par personne de joignable, ou personne n'a choisi cette alerte. Elle part
  alors, en plus de ceux déjà désignés, aux élus et à tous ceux qui ont des responsabilités dans la
  structure, sans tenir compte des moyens décochés ni des choix personnels ;
- la ligne ne veut que l'exceptionnel : l'alerte ordinaire ne part pas, c'est un choix ;
- le planning et les rôles sont lus à chaque envoi : rien à régler quand l'astreinte change.
"""
import logging
import re
from dataclasses import dataclass, field

from django.utils import timezone

logger = logging.getLogger(__name__)
LONGUEUR_SMS = 160


def _adresse(valeur):
    return (valeur or "").strip().lower()


@dataclass
class Joignable:
    """Quelqu'un à prévenir, une seule fois même s'il est sur plusieurs lignes : ses moyens s'ajoutent."""
    utilisateur: object = None
    nom: str = ""
    adresse: str = ""
    telephone: str = ""
    application: bool = False
    email: bool = False
    sms: bool = False
    titres: list = field(default_factory=list)


@dataclass
class Compte:
    utilisateur: object
    contact: object = None

    @property
    def fonction(self):
        return (self.contact.fonction if self.contact else "") or ""


def est_association(institution):
    code = (getattr(institution.type, "code", "") or "").upper()
    return code == "AASC" or "ASSOC" in code


def comptes_de(institution, equipe=None):
    """{identifiant: Compte} : les comptes actifs de la structure (ses contacts, et les comptes qui
    lui sont rattachés), ou ceux d'une coordination et des coordinations au-dessus d'elle."""
    from .models import ContactInstitution, Satellite, User

    contacts = {c.utilisateur_id: c for c in ContactInstitution.objects.filter(institution=institution)
                .select_related("utilisateur")}
    comptes = {pk: Compte(c.utilisateur, c) for pk, c in contacts.items() if c.actif and c.utilisateur.is_active}
    if equipe is not None:
        from .alertes_coordination import au_dessus, membres
        du_ressort = {u.pk for e in (equipe, *au_dessus(equipe)) for u in membres(e)}
        return {pk: c for pk, c in comptes.items() if pk in du_ressort}
    for u in User.objects.filter(institution=institution, is_active=True):
        # Un contact désactivé a quitté la structure : son compte ne l'y ramène pas.
        if u.pk not in contacts:
            comptes[u.pk] = Compte(u)
    # Ni satellite, ni pont radio, ni compte machine (02/01/2027) : personne ne lit leur alerte,
    # et l'adresse interne d'un satellite faisait échouer un courriel à chaque fois.
    satellites = set(Satellite.objects.filter(compte_service__in=list(comptes)).values_list("compte_service_id", flat=True))
    return {pk: c for pk, c in comptes.items() if pk not in satellites
            and not c.utilisateur.compte_service_pont and not c.utilisateur.compte_machine}


def nom_de(utilisateur):
    return (utilisateur.get_full_name() or "").strip() or utilisateur.email


def sms_possible(institution):
    from .envoi_institution import configuration_envoi

    config = configuration_envoi(institution)
    return bool(config is not None and config.sms_configure)


def lignes_de(institution, equipe_id, environment):
    from .models import DestinataireAlerte

    return list(DestinataireAlerte.objects.filter(institution=institution, equipe_id=equipe_id, environment=environment)
                .prefetch_related("titulaires__utilisateur"))


def _astreintes(institution, environment, jour):
    from .models import AstreintePCS

    return AstreintePCS.objects.filter(dossier__institution=institution, environment=environment,
                                       debut__lte=jour, fin__gte=jour)


def tenue_par(ligne, comptes, jour, astreintes=None):
    """Les personnes derrière cette ligne ce jour-là : [Joignable], sans les moyens."""
    if ligne.genre == ligne.Genre.ASTREINTE:
        if astreintes is None:
            astreintes = _astreintes(ligne.institution, ligne.environment, jour)
        resultat = []
        for a in astreintes:
            # Ce que le planning ne dit pas vient du compte de la personne.
            u = _compte_de_l_astreinte(a, comptes)
            resultat.append(Joignable(utilisateur=u, nom=a.personne, adresse=a.courriel or (u and u.email) or "",
                                      telephone=a.telephone or (u and u.phone_number) or ""))
        return resultat
    resultat = []
    for t in ligne.titulaires.all():
        if (t.debut and t.debut > jour) or (t.fin and t.fin < jour):
            continue
        if t.utilisateur_id:
            # Parti de la structure, ou compte fermé : il ne reçoit plus ses alertes.
            if t.utilisateur_id not in comptes:
                continue
            u = comptes[t.utilisateur_id].utilisateur
            resultat.append(Joignable(utilisateur=u, nom=nom_de(u), adresse=u.email or "",
                                      telephone=t.telephone or u.phone_number or ""))
        else:
            resultat.append(Joignable(nom=t.nom, adresse=t.courriel or "", telephone=t.telephone or ""))
    return resultat


def _compte_de_l_astreinte(astreinte, comptes):
    """Le planning est tenu en noms : on retrouve le compte par l'adresse, sinon par le nom s'il
    ne désigne qu'une personne de la structure."""
    adresse = _adresse(astreinte.courriel or "")
    if adresse:
        return next((c.utilisateur for c in comptes.values() if _adresse(c.utilisateur.email or "") == adresse), None)
    nom = " ".join((astreinte.personne or "").split()).casefold()
    memes = [c.utilisateur for c in comptes.values() if nom and nom in (nom_de(c.utilisateur).casefold(),
                                                                       (c.utilisateur.email or "").casefold())]
    return memes[0] if len(memes) == 1 else None


def moyens_de(ligne, personne, sms_pret):
    """Ce qui atteindra vraiment cette personne : {application, email, sms}."""
    return {"application": bool(ligne.application and personne.utilisateur),
            "email": bool(ligne.email and "@" in (personne.adresse or "")),
            "sms": bool(ligne.sms and sms_pret and personne.telephone)}


def concerne(ligne, phenomene):
    return ligne.toutes or phenomene in (ligne.phenomenes or [])


#: Ce que dit la fonction saisie, quand le type de compte ne suffit pas. « Adjoint administratif »
#: ou « adjoint technique » sont des grades d'agents, pas des élus.
_RESPONSABLE = re.compile(
    r"\b(maire|[ée]lue?s?|conseill[eè]re?|adjointe?(?! (administrati|techni|d.animation|du patrimoine))|pr[ée]sidente?|vice|"
    r"directeur|directrice|direction|dgs|dga|dst|responsable|chef|cheffe|cadre|r[ée]f[ée]rente?|coordinat\w+|"
    r"secr[ée]taire g[ée]n[ée]rale?|pr[ée]f[eè]te?)\b", re.I)
_EXECUTANT = re.compile(
    r"\b(agente?|employ[ée]e?|magasini[eè]re?|stagiaire|b[ée]n[ée]vole|r[ée]serviste|volontaire|ouvri[eè]re?|intervenante?|"
    r"apprentie?|adjointe? (administrati|techni|d.animation|du patrimoine)\w*)\b", re.I)


def a_des_responsabilites(compte):
    """Élu, responsable ou compte à responsabilités ; ni simple intervenant, ni bénévole, ni employé."""
    from .permissions import INSTITUTIONAL_TYPES

    contact = compte.contact
    if contact and (contact.contact_principal or contact.membre_bureau):
        return True
    if _RESPONSABLE.search(compte.fonction):
        return True
    return compte.utilisateur.type in INSTITUTIONAL_TYPES and not _EXECUTANT.search(compte.fonction)


def rattrapage(regle):
    """Les personnes du rattrapage. Sans personne à responsabilités, tout le monde."""
    from .alertes_naturelles import destinataires

    if regle.equipe_id or est_association(regle.institution):
        return destinataires(regle)                              # les cadres
    comptes = comptes_de(regle.institution)
    return [c.utilisateur for c in comptes.values() if a_des_responsabilites(c)] or [c.utilisateur for c in comptes.values()]


def pour_alerte(regle, niveau, maintenant=None):
    """([Joignable], rattrapage à faire ?) d'après le tableau, ou None s'il est vide."""
    toutes = lignes_de(regle.institution, regle.equipe_id, regle.environment)
    if not toutes:
        return None
    lignes = [ligne for ligne in toutes if concerne(ligne, regle.phenomene)]
    voulues = [ligne for ligne in lignes if niveau == "EXCEPTIONNEL" or not ligne.exceptionnel_seulement]
    if lignes and not voulues:
        return [], False                                         # exceptionnel seulement : un choix
    jour = timezone.localdate(maintenant)
    comptes, sms_pret = comptes_de(regle.institution, regle.equipe), sms_possible(regle.institution)
    retenus, vacante = {}, False
    for ligne in voulues:
        tenue = False
        for personne in tenue_par(ligne, comptes, jour):
            # Les moyens de la règle bornent ceux de la ligne.
            moyens = moyens_de(ligne, personne, sms_pret)
            moyens["application"] &= regle.application
            moyens["email"] &= regle.email
            if not any(moyens.values()):
                continue
            tenue = True
            cle = (personne.utilisateur.pk if personne.utilisateur
                   else _adresse(personne.adresse) or personne.telephone)
            garde = retenus.setdefault(cle, personne)
            garde.adresse, garde.telephone = garde.adresse or personne.adresse, garde.telephone or personne.telephone
            for moyen, oui in moyens.items():
                setattr(garde, moyen, getattr(garde, moyen) or oui)
        vacante |= not tenue and ligne.genre != ligne.Genre.PERSONNE
    return list(retenus.values()), vacante or not retenus


def texte_sms(alerte, tempo):
    from .alertes_naturelles import EXCEPTIONNEL

    tete = "ALERTE EXCEPTIONNELLE" if alerte.niveau == EXCEPTIONNEL else "ALERTE"
    texte = f"{tete} - {alerte.titre}"
    if tempo and len(texte) + len(tempo) + 3 <= LONGUEUR_SMS:
        texte = f"{texte}. {tempo}."
    return texte[:LONGUEUR_SMS]


def envoyer_sms(regle, alerte, joignables, tempo):
    from .envoi_sms import envoyer_sms_pour_institution

    texte, partis, numeros = texte_sms(alerte, tempo), 0, set()
    for j in joignables:
        numero = "".join((j.telephone or "").split())
        if not j.sms or not numero or numero in numeros:
            continue
        numeros.add(numero)
        parti, _motif = envoyer_sms_pour_institution(regle.institution, numero, texte)
        partis += bool(parti)
    return partis


def a_rattraper(lignes, phenomenes_actifs, comptes, sms_pret, jour):
    """Les alertes actives qui partiraient aujourd'hui en rattrapage."""
    joignables = {ligne.pk for ligne in lignes
                  if any(any(moyens_de(ligne, p, sms_pret).values()) for p in tenue_par(ligne, comptes, jour))}
    resultat = []
    for code in phenomenes_actifs:
        siennes = [ligne for ligne in lignes if concerne(ligne, code)]
        if (not any(ligne.pk in joignables for ligne in siennes)
                or any(ligne.pk not in joignables and ligne.genre != ligne.Genre.PERSONNE for ligne in siennes)):
            resultat.append(code)
    return resultat
