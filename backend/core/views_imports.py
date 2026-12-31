# Imports de fichiers (personnel communal, institutions, correspondants, matériel, habitations).
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from django.http import HttpResponse
from rest_framework.views import APIView
from rest_framework import status, permissions
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from django.core.exceptions import ValidationError as DjangoValidationError
from . import role_crise
from .permissions import (
    administre,
    IsInstitutionalActor,
    IsInstitutionalActorOrBureau,
    DenyInDemo,
    get_active_environment,
    get_effective_role,
    _peut_gerer_stock_point,
)
from .imports import (
    CHAMPS_PERSONNEL_COMMUNAL,
    CHAMPS_INSTITUTIONS,
    CHAMPS_HABITATIONS,
    CHAMPS_CORRESPONDANTS_PCS,
    CHAMPS_INTERLOCUTEURS_PCS,
    CHAMPS_MATERIEL_POINT,
    exemple_csv_personnel_communal,
    exemple_csv_institutions,
    exemple_csv_habitations,
    exemple_csv_correspondants_pcs,
    exemple_csv_interlocuteurs_pcs,
    exemple_csv_materiel_point,
    mapping_depuis_entetes,
    LABELS_PERSONNEL_COMMUNAL,
    LABELS_INSTITUTIONS,
    LABELS_HABITATIONS,
    LABELS_CORRESPONDANTS_PCS,
    LABELS_INTERLOCUTEURS_PCS,
    LABELS_MATERIEL_POINT,
    importer_personnel_communal,
    importer_personnel_communal_saisie,
    importer_institutions,
    importer_habitations,
    importer_correspondants_pcs,
    importer_interlocuteurs_pcs,
    importer_materiel_point,
    parse_fichier,
)
from .models import UserRole, Institution, PointOperationnel, Crisis, Zone


def _mapping_import(request, champs, labels, colonnes):
    """Correspondance {champ_cible: colonne_source} pour un import.

    L'appelant qui fournit une correspondance explicite (`mapping_<champ>`) garde la main : c'est
    l'assistant en deux etapes, indispensable pour un fichier aux en-tetes maison. Quand il n'en
    fournit AUCUNE, elle est deduite des en-tetes (imports.mapping_depuis_entetes), ce qui permet
    au cas de loin le plus frequent -- telecharger le fichier d'exemple, le remplir, le renvoyer
    -- de passer sans etape de correspondance. L'etape manuelle est le moment ou un import se
    perd ; la supprimer quand elle n'apprend rien vaut mieux que de la decorer."""
    explicite = {champ: request.data.get(f"mapping_{champ}") for champ in champs}
    if any(explicite.values()):
        return explicite
    return mapping_depuis_entetes(colonnes, labels)


def _refus_mapping(mapping, requis, labels):
    """Message de refus NOMMANT les colonnes manquantes, ou None si l'import peut partir.

    « Les colonnes Email et Nom doivent etre associees » ne disait pas laquelle manquait, et ne
    disait pas non plus quoi faire. Ici on nomme ce qui n'a pas ete reconnu et on renvoie vers le
    fichier d'exemple, qui porte les bons en-tetes par construction."""
    manquants = [
        (labels.get(champ) or champ).split("(")[0].strip()
        for champ in requis if not mapping.get(champ)
    ]
    if not manquants:
        return None
    return (
        "Colonne(s) non reconnue(s) dans votre fichier : " + ", ".join(manquants)
        + ". Telechargez le fichier d'exemple et reprenez ses en-tetes, ou associez les colonnes "
          "a la main."
    )


class ImportApercuView(APIView):
    """Étape 1 de l'import CSV/XLS (n'importe quel type de liste, voir imports.py) : renvoie les
    en-têtes détectées et un aperçu (10 premières lignes) pour que l'utilisateur associe chaque
    colonne de son fichier à un champ cible avant de lancer l'import réel — jamais d'import à
    l'aveugle sur la seule foi de l'ordre des colonnes."""
    permission_classes = [IsInstitutionalActor]

    def post(self, request):
        fichier = request.FILES.get('fichier')
        if not fichier:
            return Response({"error": "Aucun fichier reçu."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            colonnes, lignes = parse_fichier(fichier)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            return Response(
                {"error": "Impossible de lire ce fichier — vérifiez qu'il s'agit bien d'un CSV ou XLSX valide."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({
            "colonnes": colonnes,
            "apercu": lignes[:10],
            "total_lignes": len(lignes),
        })


def _refuser_au_titre_d_une_delegation(request):
    """Une association qui gère une collectivité par délégation n'y fait entrer personne : le
    compte ajouté devenait membre de la mairie, se désignait au registre des personnes vulnérables
    et le lisait (31/12/2026). Même refus que `contacts-institutions/`."""
    from .delegation_gestion import contexte_delegue
    if contexte_delegue(request) is not None:
        raise PermissionDenied("Vous agissez pour cette collectivité par délégation : elle seule ajoute ses membres.")


class ImportPersonnelCommunalView(APIView):
    """Étape 2 : import réel du personnel communal/élus de l'institution de l'utilisateur
    appelant, en comptes complets (voir imports.importer_personnel_communal) — jamais une
    donnée de santé : seuls prénom/nom/email/téléphone/fonction sont lus, quelle que soit la
    colonne du fichier source qui leur est associée.

    16/12/2026 : le bureau d'une association importe ses membres depuis la page Membres en
    nommant l'association (`institution`) ; il n'a pas besoin d'un compte institutionnel."""
    # Jamais depuis la zone de formation (23/12/2026) : `User` est commun aux deux zones, ces
    # imports y créaient ou promouvaient de vrais comptes et envoyaient de vrais courriels.
    permission_classes = [IsInstitutionalActorOrBureau, DenyInDemo]

    def post(self, request):
        from .recrutement_association import peut_instruire
        # Le bureau qui nomme SON association n'agit pas pour la collectivité.
        if not request.data.get('institution') or str(request.data['institution']) == str(request.user.institution_id):
            _refuser_au_titre_d_une_delegation(request)
        institution = getattr(request.user, 'institution', None)
        demandee = request.data.get('institution')
        if demandee:
            try:
                choisie = Institution.objects.filter(pk=demandee).first()
            except (ValueError, DjangoValidationError):
                choisie = None
            if choisie is None:
                return Response({"error": "Institution introuvable."}, status=status.HTTP_400_BAD_REQUEST)
            if choisie != institution and not peut_instruire(request.user, choisie):
                return Response({"error": "Seul le bureau de l'association peut y importer des membres."},
                                status=status.HTTP_403_FORBIDDEN)
            institution = choisie
        elif not IsInstitutionalActor().has_permission(request, self):
            return Response({"error": "Indiquez l'association."}, status=status.HTTP_400_BAD_REQUEST)
        if institution is None:
            return Response(
                {"error": "Aucune institution associée à votre compte."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        fichier = request.FILES.get('fichier')
        if not fichier:
            return Response({"error": "Aucun fichier reçu."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            colonnes, lignes = parse_fichier(fichier)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        mapping = _mapping_import(request, CHAMPS_PERSONNEL_COMMUNAL, LABELS_PERSONNEL_COMMUNAL, colonnes)
        refus = _refus_mapping(mapping, ["email", "nom"], LABELS_PERSONNEL_COMMUNAL)
        if refus:
            return Response({"error": refus}, status=status.HTTP_400_BAD_REQUEST)
        resultat = importer_personnel_communal(request, institution, lignes, mapping)
        return Response(resultat)


class SaisiePersonnelCommunalView(APIView):
    """Saisie à la main du personnel communal, à côté de l'import de fichier : quelques lignes
    tapées directement dans la page plutôt qu'un CSV à fabriquer pour deux agents (voir
    imports.importer_personnel_communal_saisie). Mêmes permissions et même traitement que
    l'import de fichier — c'est la même page et la même institution."""
    # Jamais depuis la zone de formation (23/12/2026) : `User` est commun aux deux zones, ces
    # imports y créaient ou promouvaient de vrais comptes et envoyaient de vrais courriels.
    permission_classes = [IsInstitutionalActor, DenyInDemo]

    # Au-delà, c'est un fichier qu'il faut : le formulaire de saisie n'a pas de sens à cette
    # taille, et une boucle de création de comptes doit rester bornée.
    MAX_PERSONNES = 100

    def post(self, request):
        _refuser_au_titre_d_une_delegation(request)
        institution = getattr(request.user, 'institution', None)
        if institution is None:
            return Response(
                {"error": "Aucune institution associée à votre compte."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        personnes = request.data.get('personnes')
        if not isinstance(personnes, list) or not personnes:
            return Response(
                {"error": "Aucune personne à enregistrer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(personnes) > self.MAX_PERSONNES:
            return Response(
                {"error": f"Pas plus de {self.MAX_PERSONNES} personnes à la fois — au-delà, utilisez l'import de fichier."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not all(isinstance(p, dict) for p in personnes):
            return Response(
                {"error": "Format de saisie invalide."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        resultat = importer_personnel_communal_saisie(request, institution, personnes)
        return Response(resultat)


class ImportPersonnelCommunalExempleView(APIView):
    """Fichier CSV d'exemple téléchargeable juste à côté du formulaire d'import, pour que la
    mairie prépare son propre fichier dans le bon format avant de l'envoyer."""
    permission_classes = [IsInstitutionalActorOrBureau]

    def get(self, request):
        response = HttpResponse(exemple_csv_personnel_communal(), content_type="text/csv; charset=utf-8")
        response['Content-Disposition'] = 'attachment; filename="exemple-personnel-communal.csv"'
        return response


class ImportInstitutionsView(APIView):
    """Étape 2 de l'import d'institutions (étape 1 = ImportApercuView, générique) : crée les
    institutions du fichier (voir imports.importer_institutions) — même permission que l'import
    personnel/élus, pas réservé aux administrateurs (cohérent avec la création d'institution à
    l'unité via InstitutionViewSet.create, ouverte à tout compte authentifié)."""
    permission_classes = [IsInstitutionalActor]

    def post(self, request):
        # L'import crée des institutions SANS mère (voir imports.importer_institutions) : il
        # alimente le référentiel national, ce que la règle du 12/11/2026 réserve aux
        # administrateurs. La création à l'unité, elle, reste ouverte — elle rattache d'office
        # (voir InstitutionViewSet.perform_create et core/creation_institution.py).
        if get_effective_role(request) != UserRole.ADMINISTRATOR:
            return Response(
                {"error": "L'import en masse alimente le référentiel national des "
                          "institutions : il est réservé aux administrateurs de la "
                          "plateforme. Pour créer une entité qui dépend de la vôtre (CCAS, "
                          "régie, comité départemental), utilisez « Nouvelle institution »."},
                status=status.HTTP_403_FORBIDDEN,
            )
        fichier = request.FILES.get('fichier')
        if not fichier:
            return Response({"error": "Aucun fichier reçu."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            colonnes, lignes = parse_fichier(fichier)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        mapping = _mapping_import(request, CHAMPS_INSTITUTIONS, LABELS_INSTITUTIONS, colonnes)
        refus = _refus_mapping(mapping, ["nom", "type"], LABELS_INSTITUTIONS)
        if refus:
            return Response({"error": refus}, status=status.HTTP_400_BAD_REQUEST)
        resultat = importer_institutions(request, lignes, mapping)
        return Response(resultat)


class ImportInstitutionsExempleView(APIView):
    """Fichier CSV d'exemple téléchargeable juste à côté du formulaire d'import d'institutions."""
    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        response = HttpResponse(exemple_csv_institutions(), content_type="text/csv; charset=utf-8")
        response['Content-Disposition'] = 'attachment; filename="exemple-institutions.csv"'
        return response


class ImportCorrespondantsPCSView(APIView):
    """Étape 2 de l'import des correspondants PCS (annuaire de rôles -- voir
    imports.importer_correspondants_pcs) -- mêmes garde-fous que ImportPersonnelCommunalView."""
    # Jamais depuis la zone de formation (23/12/2026) : `User` est commun aux deux zones, ces
    # imports y créaient ou promouvaient de vrais comptes et envoyaient de vrais courriels.
    permission_classes = [IsInstitutionalActor, DenyInDemo]

    def post(self, request):
        _refuser_au_titre_d_une_delegation(request)
        institution = getattr(request.user, 'institution', None)
        if institution is None:
            return Response({"error": "Aucune institution associée à votre compte."}, status=status.HTTP_400_BAD_REQUEST)
        fichier = request.FILES.get('fichier')
        if not fichier:
            return Response({"error": "Aucun fichier reçu."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            colonnes, lignes = parse_fichier(fichier)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        mapping = _mapping_import(request, CHAMPS_CORRESPONDANTS_PCS, LABELS_CORRESPONDANTS_PCS, colonnes)
        refus = _refus_mapping(mapping, ["email", "nom"], LABELS_CORRESPONDANTS_PCS)
        if refus:
            return Response({"error": refus}, status=status.HTTP_400_BAD_REQUEST)
        resultat = importer_correspondants_pcs(request, institution, lignes, mapping)
        return Response(resultat)


class ImportCorrespondantsPCSExempleView(APIView):
    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        response = HttpResponse(exemple_csv_correspondants_pcs(), content_type="text/csv; charset=utf-8")
        response['Content-Disposition'] = 'attachment; filename="exemple-correspondants-pcs.csv"'
        return response


class ImportInterlocuteursPCSView(APIView):
    """Étape 2 de l'import de l'annuaire PCS (voir imports.importer_interlocuteurs_pcs)."""
    permission_classes = [IsInstitutionalActor]

    def post(self, request):
        institution = getattr(request.user, 'institution', None)
        if institution is None:
            return Response({"error": "Aucune institution associée à votre compte."}, status=status.HTTP_400_BAD_REQUEST)
        fichier = request.FILES.get('fichier')
        if not fichier:
            return Response({"error": "Aucun fichier reçu."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            colonnes, lignes = parse_fichier(fichier)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        mapping = _mapping_import(request, CHAMPS_INTERLOCUTEURS_PCS, LABELS_INTERLOCUTEURS_PCS, colonnes)
        refus = _refus_mapping(mapping, ["nom"], LABELS_INTERLOCUTEURS_PCS)
        if refus:
            return Response({"error": refus}, status=status.HTTP_400_BAD_REQUEST)
        resultat = importer_interlocuteurs_pcs(request, institution, lignes, mapping)
        return Response(resultat)


class ImportInterlocuteursPCSExempleView(APIView):
    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        response = HttpResponse(exemple_csv_interlocuteurs_pcs(), content_type="text/csv; charset=utf-8")
        response['Content-Disposition'] = 'attachment; filename="exemple-interlocuteurs-pcs.csv"'
        return response


class ImportMaterielPointView(APIView):
    """Étape 2 de l'import du matériel d'UN point (voir imports.importer_materiel_point) --
    cible toujours un seul point, passé en paramètre (`point_id`), jamais une colonne du
    fichier. Même garde-fou de permission que le reste de la gestion de stock d'un point
    (_peut_gerer_stock_point, voir point-inventaire-modal)."""
    permission_classes = [IsInstitutionalActor]

    def post(self, request):
        point_id = request.data.get('point_id')
        point = PointOperationnel.objects.filter(pk=point_id).first() if point_id else None
        if point is None:
            return Response({"error": "Point opérationnel introuvable."}, status=status.HTTP_400_BAD_REQUEST)
        if not _peut_gerer_stock_point(request, point):
            return Response({"error": "Vous n'êtes pas autorisé à gérer le stock de ce point."}, status=status.HTTP_403_FORBIDDEN)
        fichier = request.FILES.get('fichier')
        if not fichier:
            return Response({"error": "Aucun fichier reçu."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            colonnes, lignes = parse_fichier(fichier)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        mapping = _mapping_import(request, CHAMPS_MATERIEL_POINT, LABELS_MATERIEL_POINT, colonnes)
        refus = _refus_mapping(mapping, ["nom_item"], LABELS_MATERIEL_POINT)
        if refus:
            return Response({"error": refus}, status=status.HTTP_400_BAD_REQUEST)
        resultat = importer_materiel_point(request, point, lignes, mapping)
        return Response(resultat)


class ImportMaterielPointExempleView(APIView):
    permission_classes = [IsInstitutionalActor]

    def get(self, request):
        response = HttpResponse(exemple_csv_materiel_point(), content_type="text/csv; charset=utf-8")
        response['Content-Disposition'] = 'attachment; filename="exemple-materiel-point.csv"'
        return response


class ImportHabitationsView(APIView):
    """Import CSV/XLS d'un référencement de dégâts (voir imports.importer_habitations) --
    réservé aux institutions ayant délégation sur AU MOINS UNE commune (vérifié précisément par
    ligne n'est pas fait ici : le fichier n'indique pas toujours de commune avant géocodage,
    voir importer_habitations) ; la restriction fine par commune reste appliquée à la lecture/
    écriture de chaque Habitation via HabitationViewSet."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from .habitations import communes_accessibles
        if communes_accessibles(request) == []:
            return Response(
                {"error": "Aucune délégation sur une commune ne vous permet cet import."},
                status=status.HTTP_403_FORBIDDEN,
            )
        fichier = request.FILES.get('fichier')
        if not fichier:
            return Response({"error": "Aucun fichier reçu."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            colonnes, lignes = parse_fichier(fichier)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        mapping = _mapping_import(request, CHAMPS_HABITATIONS, LABELS_HABITATIONS, colonnes)
        refus = _refus_mapping(mapping, ["adresse"], LABELS_HABITATIONS)
        if refus:
            return Response({"error": refus}, status=status.HTTP_400_BAD_REQUEST)
        # La crise et la zone de dessin sont celles de la zone active (22/12/2026) : prises telles
        # quelles dans le corps, elles pouvaient être celles de l'autre zone, ou ne pas exister
        # (l'import partait alors « sans crise », visible du public).
        environment = get_active_environment(request)
        crise_id, zone_id = request.data.get('crise'), request.data.get('zone')
        try:
            crise = Crisis.objects.filter(pk=crise_id, environment=environment).first() if crise_id else None
            zone = Zone.objects.filter(pk=zone_id, environment=environment).first() if zone_id else None
        except (ValueError, DjangoValidationError):
            crise = zone = None
        if (crise_id and crise is None) or (zone_id and zone is None):
            return Response({"error": "Crise ou zone inconnue."}, status=status.HTTP_400_BAD_REQUEST)
        # La zone de dessin est l'une des siennes (23/12/2026).
        if zone is not None and not administre(request, zone) \
                and zone.institution_id not in role_crise.institutions_de(request):
            return Response({"error": "Cette zone n'est pas l'une des vôtres."}, status=status.HTTP_403_FORBIDDEN)
        resultat = importer_habitations(request, lignes, mapping, crise=crise, zone=zone)
        return Response(resultat)


class ImportHabitationsExempleView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        response = HttpResponse(exemple_csv_habitations(), content_type="text/csv; charset=utf-8")
        response['Content-Disposition'] = 'attachment; filename="exemple-habitations.csv"'
        return response
