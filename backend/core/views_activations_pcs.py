"""Fiches des partenaires prévenus des activations de PCS, et le lien public de leurs messages
(05/12/2026, core/diffusion_pcs.py).

Deux façons de voir la même page :
- un partenaire (préfecture, SDIS, gendarmerie…) tient SA fiche : toutes ses adresses, y
  compris celles que des communes ont ajoutées ; les modifier les lui fait reprendre ;
- une commune voit les fiches des partenaires de son département, et les complète : elle peut
  ajouter une adresse, modifier ou retirer celles qu'elle a ajoutées, jamais celles du
  partenaire. Sans adresse dans une fiche, l'annuaire de crise de la commune sert de contact
  par défaut.

GET    /api/activations-pcs/
POST   /api/activations-pcs/                {genre?, service, libelle, email, pre_alerte, activation, suivi}
PATCH  /api/activations-pcs/<id>/
DELETE /api/activations-pcs/<id>/
GET    /api/suivi-pcs/<jeton>/              (public) ce que le lien du message désigne
POST   /api/suivi-pcs/<jeton>/bien-recu/    (public)
POST   /api/suivi-pcs/<jeton>/compte/       (public) {prenom, nom} : créer son compte
"""
import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from . import diffusion_pcs
from .audit import audit_log
from .crypto_fields import blind_index
from .geo_reference import SECTEUR_NIVEAU_LABEL
from .models import (
    ContactActivationPCS, EnvoiActivationPCS, InterlocuteurAlertePCS, ServicePartenairePCS, User, UserRole,
)
from .views_pcs import _institution

logger = logging.getLogger(__name__)

CHAMPS_BOOLEENS = ("pre_alerte", "activation", "suivi", "actif")
MAX_ADRESSES = 30
#: Ce qu'une même commune peut ajouter à la fiche d'un partenaire : la fiche sert à toutes les
#: communes du département, une seule ne la remplit pas.
MAX_ADRESSES_PAR_COMMUNE = 8


def _est_commune(institution):
    code = (institution.type.code or "").upper() if institution.type_id else ""
    return code in diffusion_pcs.TYPES_ANNONCEURS


def _a_un_compte(institution):
    return User.objects.filter(institution=institution, is_active=True).exists()


def _en_dict(c, moi):
    par_partenaire = c.ajoutee_par_institution_id is None
    return {
        "id": c.id, "service": c.service, "service_libelle": c.get_service_display(), "libelle": c.libelle,
        "email": c.email, "pre_alerte": c.pre_alerte, "activation": c.activation, "suivi": c.suivi, "actif": c.actif,
        "ajoutee_par": "" if par_partenaire else (c.ajoutee_par_institution.nom if c.ajoutee_par_institution else ""),
        "par_le_partenaire": par_partenaire,
        "modifiable": c.institution_id == moi.id or c.ajoutee_par_institution_id == moi.id,
    }


def _email(valeur):
    email = str(valeur or "").strip().lower()
    try:
        validate_email(email)
    except DjangoValidationError:
        return None
    return email


def _service(valeur):
    return valeur if valeur in ServicePartenairePCS.values else ServicePartenairePCS.AUTRE


class _Base(APIView):
    def get_permissions(self):
        from .permissions import IsInstitutionalActor
        return [IsInstitutionalActor()]


class ActivationsPCSView(_Base):

    def get(self, request):
        moi = _institution(request)
        if _est_commune(moi):
            return Response(self._vue_commune(moi))
        return Response(self._vue_partenaire(moi))

    def _vue_partenaire(self, moi):
        niveau = moi.secteur_niveau_effectif or ""
        recus = EnvoiActivationPCS.objects.filter(destinataire=moi, statut=EnvoiActivationPCS.Statut.ENVOYE) \
            .select_related("crise", "commune")[:300]
        return {
            "mode": "partenaire", "institution": moi.nom,
            "secteur": {"niveau": niveau, "niveau_libelle": SECTEUR_NIVEAU_LABEL.get(niveau, ""),
                        "nom": moi.secteur_nom or ""},
            "contacts": [_en_dict(c, moi) for c in moi.contacts_activation_pcs.select_related("ajoutee_par_institution")],
            "cod": _cod(moi) if diffusion_pcs.genre_de(moi) == "prefecture" else None,
            "historique": _historique(recus, lambda e: e.commune.nom),
            "services": ServicePartenairePCS.choices,
        }

    def _vue_commune(self, moi):
        fiches = []
        for genre, g in diffusion_pcs.GENRES.items():
            inst = diffusion_pcs.partenaire(genre, moi.departement_code) if g["fiche"] else None
            contacts = list(inst.contacts_activation_pcs.select_related("ajoutee_par_institution")) if inst else []
            annuaire = [{"nom": i.nom, "organisme": i.organisme, "email": i.email}
                        for i in InterlocuteurAlertePCS.objects.filter(institutions=moi, actif=True, categorie=g["categorie"])
                        if i.email]
            fiches.append({
                "genre": genre, "libelle": g["libelle"], "fiche": g["fiche"],
                "institution": {"id": inst.id, "nom": inst.nom, "a_un_compte": _a_un_compte(inst)} if inst else None,
                "contacts": [_en_dict(c, moi) for c in contacts],
                "annuaire": annuaire,
                # L'annuaire sert tant que la fiche n'a aucune adresse en service.
                "annuaire_utilise": not g["fiche"] or inst is None or not diffusion_pcs.adresses_en_service(inst),
                "cod": _cod(inst) if genre == "prefecture" and inst else None,
                # Sans compte, le COD de la préfecture se bascule aussi depuis une commune.
                "peut_basculer_cod": genre == "prefecture" and inst is not None and not _a_un_compte(inst),
            })
        envois = EnvoiActivationPCS.objects.filter(commune=moi, statut=EnvoiActivationPCS.Statut.ENVOYE) \
            .select_related("crise")[:300]
        return {"mode": "commune", "institution": moi.nom, "fiches": fiches,
                "historique": _historique(envois, lambda e: e.destinataire_nom, accuses=True),
                "services": ServicePartenairePCS.choices}

    def post(self, request):
        moi = _institution(request)
        email = _email(request.data.get("email"))
        if not email:
            return Response({"error": "Adresse email invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if _est_commune(moi):
            genre = str(request.data.get("genre") or "")
            fiche = diffusion_pcs.partenaire(genre, moi.departement_code, creer=True)
            if fiche is None:
                return Response({"error": "Partenaire inconnu, ou département de la commune non renseigné."},
                                status=status.HTTP_400_BAD_REQUEST)
            ajoutee_par = moi
        else:
            fiche, ajoutee_par = moi, None
        existants = list(fiche.contacts_activation_pcs.all())
        if any(c.email_bidx == blind_index(email) for c in existants):
            return Response({"error": "Cette adresse est déjà dans la fiche."}, status=status.HTTP_409_CONFLICT)
        if len(existants) >= MAX_ADRESSES:
            return Response({"error": f"{MAX_ADRESSES} adresses au plus par fiche."}, status=status.HTTP_400_BAD_REQUEST)
        if ajoutee_par is not None and sum(
                1 for c in existants if c.ajoutee_par_institution_id == ajoutee_par.id) >= MAX_ADRESSES_PAR_COMMUNE:
            return Response({"error": f"Votre commune a déjà ajouté {MAX_ADRESSES_PAR_COMMUNE} adresses à cette fiche : "
                                      "retirez-en une, ou laissez le partenaire compléter."},
                            status=status.HTTP_400_BAD_REQUEST)
        contact = ContactActivationPCS.objects.create(
            institution=fiche, email=email, service=_service(request.data.get("service")),
            libelle=str(request.data.get("libelle") or "").strip()[:120], ajoutee_par_institution=ajoutee_par,
            cree_par=request.user, environment=fiche.environment,
            **{k: bool(request.data.get(k, True)) for k in ("pre_alerte", "activation", "suivi")})
        audit_log(request=request, action_code="CREATION", objet_type="ContactActivationPCS", objet_id=contact.id,
                  commentaire=f"Adresse d'activation de PCS ajoutée à la fiche {fiche.nom}"
                              + (f" par {moi.nom}" if ajoutee_par else ""), institution=moi)
        if ajoutee_par is not None:
            _prevenir_le_partenaire(fiche, moi, contact)
        return Response(_en_dict(contact, moi), status=status.HTTP_201_CREATED)


def _prevenir_le_partenaire(fiche, commune, contact):
    """Le partenaire qui tient sa fiche apprend qu'une commune y a ajouté une adresse : cette
    adresse recevra les nouvelles de toutes les communes du département, c'est à lui de la
    garder ou de la retirer."""
    from .notifications_application import prevenir

    for membre in User.objects.filter(institution=fiche, is_active=True)[:50]:
        prevenir(membre, f"Adresse ajoutée à votre fiche par {commune.nom}"[:200],
                 f"{commune.nom} a ajouté l'adresse {contact.email} à la fiche de {fiche.nom} : elle recevra les "
                 "pré-alertes et activations de PCS des communes du département. Vous pouvez la reprendre à votre "
                 "compte ou la retirer.", lien="/admin/activations-pcs", institution=fiche, environment=fiche.environment)


def _cod(prefecture):
    from .models import OuvertureCOD, ServicePartenairePCS
    ouverture = OuvertureCOD.en_cours(prefecture)
    derniere = ouverture or OuvertureCOD.objects.filter(institution=prefecture).first()
    return {
        "ouvert": ouverture is not None,
        "ouvert_le": ouverture.ouvert_le if ouverture else None,
        "ouvert_par": (ouverture.ouvert_par.get_full_name() if ouverture and ouverture.ouvert_par else ""),
        "ferme_le": derniere.ferme_le if derniere and not ouverture else None,
        "adresses_cod": prefecture.contacts_activation_pcs.filter(actif=True, service=ServicePartenairePCS.COD).count(),
    }


class CODView(_Base):
    """POST /api/activations-pcs/cod/ {ouvert: true|false}. La préfecture bascule son COD ; une
    commune ne le fait que pour une préfecture sans compte (fiche tenue par les communes)."""

    def post(self, request):
        moi = _institution(request)
        if _est_commune(moi):
            prefecture = diffusion_pcs.partenaire("prefecture", moi.departement_code)
            if prefecture is None:
                return Response({"error": "Aucune fiche de préfecture pour votre département."},
                                status=status.HTTP_400_BAD_REQUEST)
            if _a_un_compte(prefecture):
                return Response({"error": "La préfecture tient elle-même l'état de son COD."},
                                status=status.HTTP_403_FORBIDDEN)
        elif diffusion_pcs.genre_de(moi) == "prefecture":
            prefecture = moi
        else:
            return Response({"error": "Seule une préfecture a un COD."}, status=status.HTTP_403_FORBIDDEN)
        if request.data.get("ouvert"):
            _ouverture, prevenues = diffusion_pcs.ouvrir_cod(prefecture, request.user)
            commentaire = f"COD ouvert ({prefecture.nom}), {prevenues} adresse(s) COD prévenue(s)"
        else:
            diffusion_pcs.fermer_cod(prefecture, request.user)
            prevenues, commentaire = 0, f"COD fermé ({prefecture.nom})"
        audit_log(request=request, action_code="MODIFICATION", objet_type="OuvertureCOD", objet_id=prefecture.id,
                  commentaire=commentaire, institution=moi)
        return Response({**_cod(prefecture), "prevenues": prevenues})


class ActivationPCSView(_Base):

    def _contact(self, request, pk):
        moi = _institution(request)
        contact = get_object_or_404(ContactActivationPCS.objects.select_related("ajoutee_par_institution"), pk=pk)
        if contact.institution_id != moi.id and contact.ajoutee_par_institution_id != moi.id:
            if contact.institution_id and _est_commune(moi) and diffusion_pcs.genre_de(contact.institution):
                raise _Refus("Adresse tenue par le partenaire ou une autre commune : vous ne pouvez pas la modifier.")
            raise _Introuvable()
        return moi, contact

    def patch(self, request, pk):
        try:
            moi, contact = self._contact(request, pk)
        except _Refus as refus:
            return Response({"error": str(refus)}, status=status.HTTP_403_FORBIDDEN)
        except _Introuvable:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if "email" in request.data:
            email = _email(request.data.get("email"))
            if not email:
                return Response({"error": "Adresse email invalide."}, status=status.HTTP_400_BAD_REQUEST)
            contact.email = email
        if "libelle" in request.data:
            contact.libelle = str(request.data.get("libelle") or "").strip()[:120]
        if "service" in request.data:
            contact.service = _service(request.data.get("service"))
        for champ in CHAMPS_BOOLEENS:
            if champ in request.data:
                setattr(contact, champ, bool(request.data.get(champ)))
        # Le partenaire qui touche une adresse ajoutée par une commune la reprend à son compte.
        if contact.institution_id == moi.id:
            contact.ajoutee_par_institution = None
        contact.save()
        audit_log(request=request, action_code="MODIFICATION", objet_type="ContactActivationPCS", objet_id=contact.id,
                  commentaire=f"Adresse d'activation de PCS modifiée (fiche {contact.institution.nom})", institution=moi)
        return Response(_en_dict(contact, moi))

    def delete(self, request, pk):
        try:
            moi, contact = self._contact(request, pk)
        except _Refus as refus:
            return Response({"error": str(refus)}, status=status.HTTP_403_FORBIDDEN)
        except _Introuvable:
            return Response(status=status.HTTP_404_NOT_FOUND)
        fiche, ident = contact.institution, contact.id
        contact.delete()
        audit_log(request=request, action_code="SUPPRESSION", objet_type="ContactActivationPCS", objet_id=ident,
                  commentaire=f"Adresse d'activation de PCS retirée (fiche {fiche.nom})", institution=moi)
        return Response(status=status.HTTP_204_NO_CONTENT)


class _Refus(Exception):
    pass


class _Introuvable(Exception):
    pass


def _historique(envois, qui, accuses=False):
    """Un envoi par adresse : regroupé par nouvelle."""
    groupes, ordre = {}, []
    for e in envois:
        cle = (e.crise_id, e.commune_id, e.cle, qui(e) if accuses else "")
        if cle not in groupes:
            groupes[cle] = {"qui": qui(e), "crise": e.crise.name, "evenement": e.evenement, "detail": e.detail,
                            "envoye_le": e.envoye_le, "adresses": 0, "accuses": 0}
            ordre.append(cle)
        groupes[cle]["adresses"] += 1
        groupes[cle]["accuses"] += 1 if e.accuse_le else 0
        if len(ordre) >= 50:
            break
    return [groupes[c] for c in ordre]


# ── Lien public du message ────────────────────────────────────────────────────────────────

class _Public(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def _envoi(self, jeton):
        return get_object_or_404(EnvoiActivationPCS.objects.select_related("crise", "commune", "destinataire"),
                                 jeton=jeton)


class SuiviPCSPublicView(_Public):

    def get(self, request, jeton):
        e = self._envoi(jeton)
        utilisateur = User.objects.filter(email_bidx=blind_index(e.email)).first()
        return Response({
            "commune": e.commune.nom, "crise": e.crise.name, "evenement": e.evenement, "detail": e.detail,
            "envoye_le": e.envoye_le, "destinataire": e.destinataire.nom if e.destinataire else e.destinataire_nom,
            "accuse_le": e.accuse_le, "compte_existant": utilisateur is not None,
            "peut_creer_compte": utilisateur is None and _fiche_pour_compte(e) is not None,
        })


class SuiviPCSBienRecuView(_Public):

    def post(self, request, jeton):
        e = self._envoi(jeton)
        if e.accuse_le is None:
            e.accuse_le = timezone.now()
            e.save(update_fields=["accuse_le"])
            # Toutes les nouvelles déjà reçues par cette adresse sur cette crise sont lues.
            EnvoiActivationPCS.objects.filter(crise=e.crise, commune=e.commune, email_bidx=e.email_bidx,
                                              accuse_le__isnull=True).update(accuse_le=e.accuse_le)
            try:
                from .main_courante_cellule import ecrire
                ecrire(e.commune, e.crise, None, f"{e.destinataire_nom or 'Un partenaire'} a accusé réception ({e.detail}).",
                       categorie="INFORMATION", origine="Diffusion automatique", environment=e.crise.environment)
            except Exception:  # noqa: BLE001
                logger.warning("Main courante non écrite pour l'accusé de réception %s", e.pk, exc_info=True)
        return Response({"accuse_le": e.accuse_le})


def _fiche_pour_compte(envoi):
    """Le service auquel le compte serait rattaché : la fiche du message, sinon le genre de
    partenaire pour lequel une fiche serait créée."""
    if envoi.destinataire_id:
        return envoi.destinataire
    if diffusion_pcs.GENRES.get(envoi.genre, {}).get("fiche") and envoi.commune.departement_code:
        return envoi.genre
    return None


#: Les domaines qui, à eux seuls, désignent le service : ceux de l'État pour une préfecture ou
#: une gendarmerie, un nom en « sdis… » pour un SDIS. Tout autre cas attend un administrateur.
DOMAINES_ETAT = ("gouv.fr", "gouv.nc", "gouv.pf")


def _adresse_du_service(envoi, fiche, domaine) -> bool:
    """L'adresse du message est-elle bien celle du partenaire ? Oui si c'est lui qui l'a posée
    dans sa fiche (ou reprise à son compte), ou si son domaine est celui de ce genre de service.
    Une adresse ajoutée par une commune, ou tirée de son annuaire, ne prouve rien d'autre."""
    contact = envoi.contact if envoi.contact_id else None
    if contact is not None and contact.ajoutee_par_institution_id is None and contact.institution_id == fiche.id:
        return True
    domaine = (domaine or "").lower().rstrip(".")
    genre = diffusion_pcs.genre_de(fiche) or envoi.genre
    if genre in ("prefecture", "gendarmerie", "sous_pref"):
        return any(domaine == d or domaine.endswith("." + d) for d in DOMAINES_ETAT)
    if genre == "sdis":
        return any(partie.startswith(("sdis", "sdmis")) for partie in domaine.split("."))
    return False


class SuiviPCSCompteView(_Public):
    """Créer son compte depuis le lien du message, pour suivre la crise en ligne et tenir la
    fiche de son service. Adresse institutionnelle (xxx.gouv.fr, sdisNN.fr…) : rattachée
    directement au partenaire, une fois l'adresse confirmée par le lien d'activation. Autre
    adresse : c'est une commune qui l'a saisie, le rattachement attend un administrateur."""

    def post(self, request, jeton):
        from .auth_validation import InstitutionEmailValidator, est_messagerie_publique
        from .institution_attachment import attach_user_with_role
        from .notifications_admin import notifier_administrateurs

        e = self._envoi(jeton)
        prenom = str(request.data.get("prenom") or "").strip()[:150]
        nom = str(request.data.get("nom") or "").strip()[:150]
        if not prenom or not nom:
            return Response({"error": "Prénom et nom sont obligatoires."}, status=status.HTTP_400_BAD_REQUEST)
        if User.objects.filter(email_bidx=blind_index(e.email)).exists():
            return Response({"error": "Un compte existe déjà pour cette adresse : connectez-vous."},
                            status=status.HTTP_409_CONFLICT)
        # Le lien sert à suivre la crise en cours : une fois la crise close, il n'ouvre plus de compte.
        if e.crise.end_date is not None:
            return Response({"error": "Cette crise est close : ce lien ne sert plus à créer un compte. "
                                      "Inscrivez-vous depuis la page d'accueil."}, status=status.HTTP_410_GONE)
        fiche = e.destinataire or diffusion_pcs.partenaire(e.genre, e.commune.departement_code, creer=True)
        if fiche is None:
            return Response({"error": "Ce message ne désigne pas de service à rattacher."},
                            status=status.HTTP_400_BAD_REQUEST)
        domaine = e.email.rsplit("@", 1)[-1]
        # Une adresse « d'allure institutionnelle » ne suffit pas : celle d'une mairie l'est
        # aussi. Le rattachement d'office demande que ce soit bien une adresse DE CE service.
        institutionnelle = (InstitutionEmailValidator.validate_email_domain(e.email)[0]
                            and not est_messagerie_publique(domaine)
                            and _adresse_du_service(e, fiche, domaine))
        user = User.objects.create_user(
            username=e.email, email=e.email, first_name=prenom, last_name=nom, password=None,
            type=UserRole.LOCAL_AUTHORITY, enabled=False, is_active=False)
        if institutionnelle:
            attach_user_with_role(user, fiche, "REFERENT", fonction="Membre")
        else:
            notifier_administrateurs(
                f"Compte partenaire à rattacher : {fiche.nom}",
                f"{prenom} {nom} ({e.email}) a créé son compte depuis un message d'activation de PCS de "
                f"{e.commune.nom}, pour suivre la crise au titre de « {fiche.nom} ».\n\n"
                "L'adresse n'est pas institutionnelle et a été saisie par une commune : le rattachement à "
                "cette institution attend votre validation (Administration > Utilisateurs).")
        from .views import send_institution_account_email
        send_institution_account_email(request, user)
        audit_log(request=request, action_code="CREATION", objet_type="User", objet_id=user.id,
                  commentaire=f"Compte créé depuis un message d'activation de PCS ({fiche.nom}) : "
                              + ("rattaché" if institutionnelle else "rattachement à valider"))
        return Response({"rattache": institutionnelle, "institution": fiche.nom}, status=status.HTTP_201_CREATED)
