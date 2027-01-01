"""Le tableau « Qui est prévenu » des alertes automatiques (core/destinataires_alerte.py)."""
import uuid

from django.core.exceptions import ValidationError as ErreurDjango
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import permissions
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import alertes_coordination, alertes_naturelles, destinataires_alerte
from .audit import audit_log
from .models import DestinataireAlerte, PorteeAlerte, RegleAlerte, TitulaireAlerte
from .permissions import get_active_environment
from .views_alertes_naturelles import _equipe, _institution

LIGNES_MAX, TITULAIRES_MAX = 60, 60


def _cible(request, donnees):
    """Le tableau porte des téléphones : il se lit et se règle avec les droits de réglage."""
    equipe_demandee = donnees.get("equipe")
    institution = _institution(request, donnees.get("institution"), ecriture=not equipe_demandee)
    return institution, _equipe(request, institution, equipe_demandee, ecriture=True)


def tableau(request, institution, equipe):
    environment, jour = get_active_environment(request), timezone.localdate()
    comptes = destinataires_alerte.comptes_de(institution, equipe)
    sms_pret = destinataires_alerte.sms_possible(institution)
    lignes = destinataires_alerte.lignes_de(institution, equipe and equipe.pk, environment)
    if equipe is not None:
        catalogue = alertes_naturelles.catalogue_du_departement(alertes_coordination.departement_de(equipe))
    else:
        catalogue = alertes_naturelles.catalogue_de(institution)
    actives = set(RegleAlerte.objects.filter(institution=institution, equipe=equipe, environment=environment, actif=True)
                  .exclude(portee=PorteeAlerte.MODELE).values_list("phenomene", flat=True))
    codes = [p.code for p in catalogue if p.code in actives]
    rendues = []
    for ligne in lignes:
        du_jour = destinataires_alerte.tenue_par(ligne, comptes, jour)
        rendues.append({
            "id": str(ligne.pk), "genre": ligne.genre, "libelle": ligne.libelle, "toutes": ligne.toutes,
            "phenomenes": ligne.phenomenes or [], "exceptionnel_seulement": ligne.exceptionnel_seulement,
            "application": ligne.application, "email": ligne.email, "sms": ligne.sms,
            "titulaires": [{
                "utilisateur": str(t.utilisateur_id) if t.utilisateur_id else None,
                "nom": destinataires_alerte.nom_de(t.utilisateur) if t.utilisateur_id else t.nom,
                "courriel": t.courriel or "", "telephone": t.telephone or "", "debut": t.debut, "fin": t.fin,
                "parti": bool(t.utilisateur_id and t.utilisateur_id not in comptes),
            } for t in ligne.titulaires.all()],
            "aujourd_hui": [{"nom": p.nom, "compte": p.utilisateur is not None,
                             **destinataires_alerte.moyens_de(ligne, p, sms_pret)} for p in du_jour],
        })
    return {
        "lignes": rendues,
        "phenomenes": [{"code": p.code, "libelle": p.libelle, "famille": p.famille, "active": p.code in actives}
                       for p in catalogue],
        "contacts": sorted(({"id": str(pk), "nom": destinataires_alerte.nom_de(c.utilisateur), "fonction": c.fonction}
                            for pk, c in comptes.items()), key=lambda c: c["nom"].casefold()),
        "sms_pret": sms_pret,
        "association": destinataires_alerte.est_association(institution),
        "astreinte_possible": equipe is None,
        # Alertes actives qui partiraient aujourd'hui en rattrapage, et à qui.
        "a_rattraper": destinataires_alerte.a_rattraper(lignes, codes, comptes, sms_pret, jour) if lignes else [],
        "rattrapage": sorted((destinataires_alerte.nom_de(u) for u in destinataires_alerte.rattrapage(
            RegleAlerte(institution=institution, equipe=equipe, environment=environment))), key=str.casefold),
    }


def _date(valeur, champ):
    if not valeur:
        return None
    try:
        date = parse_date(str(valeur))
    except ValueError:
        date = None
    if date is None:
        raise ValidationError({champ: "Date illisible."})
    return date


def _titulaires(donnees, genre, institution, equipe):
    if genre == DestinataireAlerte.Genre.ASTREINTE:
        return []
    brut = donnees.get("titulaires")
    if not isinstance(brut, list) or not brut or len(brut) > TITULAIRES_MAX or not all(isinstance(t, dict) for t in brut):
        raise ValidationError({"titulaires": "Indiquez au moins une personne."})
    if genre == DestinataireAlerte.Genre.PERSONNE and len(brut) != 1:
        raise ValidationError({"titulaires": "Une seule personne par ligne ; pour plusieurs, créez un rôle."})
    comptes, resultat = destinataires_alerte.comptes_de(institution, equipe), []
    for t in brut:
        nom, courriel, telephone = (str(t.get(c) or "").strip() for c in ("nom", "courriel", "telephone"))
        debut, fin = _date(t.get("debut"), "debut"), _date(t.get("fin"), "fin")
        if debut and fin and fin < debut:
            raise ValidationError({"fin": "La fin précède le début."})
        if len(nom) > 200 or len(telephone) > 30:
            raise ValidationError({"titulaires": "Nom ou téléphone trop long."})
        if telephone and not 6 <= sum(c.isdigit() for c in telephone) <= 15:
            raise ValidationError({"telephone": f"Le téléphone « {telephone} » n'est pas valable."})
        utilisateur = None
        if t.get("utilisateur"):
            utilisateur = next((c for pk, c in comptes.items() if str(pk) == str(t["utilisateur"])), None)
            if utilisateur is None:
                raise ValidationError({"titulaires": "Cette personne ne fait pas (ou plus) partie de la structure."})
            nom, courriel = "", ""
        else:
            if not nom:
                raise ValidationError({"titulaires": "Indiquez le nom de la personne."})
            if not courriel and not telephone:
                raise ValidationError({"titulaires": f"{nom} : indiquez un courriel ou un téléphone."})
            if courriel:
                try:
                    validate_email(courriel)
                except ErreurDjango:
                    raise ValidationError({"courriel": f"L'adresse « {courriel} » n'est pas valable."})
        resultat.append(TitulaireAlerte(utilisateur=utilisateur and utilisateur.utilisateur, nom=nom, courriel=courriel,
                                        telephone=telephone, debut=debut, fin=fin))
    return resultat


class DestinatairesAlerteView(APIView):
    """GET ?institution&equipe : le tableau. POST : crée ou modifie (`id`) une ligne. DELETE ?id :
    la retire. Chaque écriture rend le tableau entier."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(tableau(request, *_cible(request, request.query_params)))

    def _ligne(self, request, institution, equipe, identifiant):
        try:
            ligne = DestinataireAlerte.objects.filter(
                pk=uuid.UUID(str(identifiant)), institution=institution, equipe=equipe,
                environment=get_active_environment(request)).first()
        except (TypeError, ValueError):
            ligne = None
        if ligne is None:
            raise NotFound("Cette ligne n'existe plus.")
        return ligne

    def post(self, request):
        donnees = request.data
        institution, equipe = _cible(request, donnees)
        environment = get_active_environment(request)
        ligne = self._ligne(request, institution, equipe, donnees["id"]) if donnees.get("id") else DestinataireAlerte(
            institution=institution, equipe=equipe, environment=environment)
        creation = not donnees.get("id")
        du_tableau = DestinataireAlerte.objects.filter(institution=institution, equipe=equipe, environment=environment)
        if creation and du_tableau.count() >= LIGNES_MAX:
            raise ValidationError({"detail": f"Le tableau est limité à {LIGNES_MAX} lignes."})
        genre = donnees.get("genre", ligne.genre)
        if genre not in DestinataireAlerte.Genre.values:
            raise ValidationError({"genre": "Choisissez une personne, un rôle ou l'astreinte."})
        if genre == DestinataireAlerte.Genre.ASTREINTE:
            if equipe is not None:
                raise ValidationError({"genre": "Le planning d'astreinte est celui du plan communal."})
            if du_tableau.filter(genre=genre).exclude(pk=ligne.pk).exists():
                raise ValidationError({"genre": "L'astreinte est déjà dans le tableau."})
        ligne.genre = genre
        ligne.libelle = ("" if genre == DestinataireAlerte.Genre.PERSONNE
                         else str(donnees.get("libelle", ligne.libelle) or "").strip()[:120])
        if genre == DestinataireAlerte.Genre.ROLE and not ligne.libelle:
            raise ValidationError({"libelle": "Donnez un nom à ce rôle."})
        for champ in ("toutes", "exceptionnel_seulement", "application", "email", "sms"):
            if champ in donnees:
                if not isinstance(donnees[champ], bool):
                    raise ValidationError({champ: "Oui ou non."})
                setattr(ligne, champ, donnees[champ])
        codes = donnees.get("phenomenes", ligne.phenomenes)
        if not isinstance(codes, list) or any(not isinstance(c, str) or c not in alertes_naturelles.PAR_CODE for c in codes):
            raise ValidationError({"phenomenes": "Alerte inconnue."})
        ligne.phenomenes = [] if ligne.toutes else sorted(set(codes))
        if not ligne.toutes and not codes:
            raise ValidationError({"phenomenes": "Choisissez au moins une alerte."})
        if not (ligne.application or ligne.email or ligne.sms):
            raise ValidationError({"moyens": "Choisissez au moins un moyen de prévenir."})
        ligne.modifie_par = request.user
        titulaires = _titulaires(donnees, genre, institution, equipe)
        with transaction.atomic():
            ligne.save()
            ligne.titulaires.all().delete()
            for t in titulaires:
                t.destinataire = ligne
                t.save()
        self._noter(request, ligne, "CREATION" if creation else "MODIFICATION", institution, equipe)
        return Response(tableau(request, institution, equipe))

    def delete(self, request):
        institution, equipe = _cible(request, request.query_params)
        ligne = self._ligne(request, institution, equipe, request.query_params.get("id"))
        self._noter(request, ligne, "SUPPRESSION", institution, equipe)
        ligne.delete()
        return Response(tableau(request, institution, equipe))

    def _noter(self, request, ligne, action, institution, equipe):
        # Jamais de nom : le journal dit la ligne, pas la personne.
        quoi = ligne.libelle or ligne.get_genre_display()
        audit_log(request=request, action_code=action, objet_type="DestinataireAlerte", objet_id=ligne.pk,
                  commentaire=f"Destinataires des alertes automatiques : {quoi}, "
                              f"{'toutes les alertes' if ligne.toutes else str(len(ligne.phenomenes)) + ' alerte(s)'} "
                              f"({equipe.name + ', ' if equipe else ''}{institution.nom})"[:1000], institution=institution)
