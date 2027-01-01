# Outils des équipes : ressources, encadrement, créneaux, missions, canaux radio, notifications.
#
# Module sorti de core/views.py, qui réexporte tous ses noms : `from core.views import …` marche
# toujours. Le code a été déplacé tel quel. Règle à garder : ne jamais importer core.views au
# premier niveau d'ici (import circulaire) ; importer le module qui définit le nom.
from rest_framework.exceptions import PermissionDenied, ValidationError
import requests
import datetime
import secrets
from .audit import audit_log
from .permissions import get_active_environment
from .views_socle import logger, _institution_est_publique
from .views_mesh_commun import (
    MESHTASTIC_NOM_CANAL_MAX_OCTETS,
    nom_canal_meshtastic_valide,
    message_cle_canal_meshtastic,
)
from .liens_comptes import _vue_equipe_link
from .affectation_dossiers import (
    resolve_or_invite_benevole,
    send_engagement_confirmation_email,
    affecter_competences_aux_crises,
)
from .models import (
    UserRole,
    Institution,
    ContactInstitution,
    ImplicationInstitution,
    TypeImplication,
    StatutImplication,
    CreneauEquipe,
    StatutCreneauEquipe,
    CompagnonMeshCore,
    NoeudMeshUtilisateur,
    MessageMeshLog,
    DirectionMessageMesh,
    StatutMessageMesh,
    CanalMeshCore,
    CompagnonMeshtastic,
    NoeudUtilisateurMeshtastic,
    MessageMeshtasticLog,
    CanalMeshtastic,
    Notification,
    BesoinCompetence,
    Mission,
    Team,
    EngagementRessource,
    Status,
)
from .branding import send_branded_mail_env_aware
from .crypto_fields import blind_index


def _notifier_membres_equipe(request, team, titre, message, exclure_acteur=True, lien="", crise=None):
    """Angle mort relevé en audit : definir-mission/definir-delegation/retirer-delegation/
    lier-point/delier-point/assigner-crise ne notifiaient jamais personne (contrairement à
    assigner_ressource/provisionner_canal_meshcore sur le même ViewSet). Notifie chaque
    membre de l'équipe et son chef, sauf l'auteur de l'action lui-même. Par `prevenir`
    (31/12/2026) : l'application Android ne montrait aucune de ces notifications."""
    from .notifications_application import prevenir
    personnes = {u.pk: u for u in team.members.filter(is_active=True)}
    if team.leader_id and team.leader.is_active:
        personnes[team.leader_id] = team.leader
    if exclure_acteur:
        personnes.pop(request.user.id, None)
    for personne in personnes.values():
        prevenir(personne, titre, message, lien=lien, institution=team.institution, crise=crise,
                 environment=get_active_environment(request))


def _notifier_contacts_institution(request, institution, titre, message):
    """Notifie chaque contact actif d'une institution (ex: institution délégataire) —
    variante de _notifier_membres_equipe pour les notifications qui concernent une
    institution entière plutôt que les seuls membres d'une équipe."""
    from .notifications_application import prevenir
    contacts = ContactInstitution.objects.filter(institution=institution, actif=True).select_related("utilisateur")
    for contact in contacts:
        if contact.utilisateur_id == request.user.id:
            continue
        prevenir(contact.utilisateur, titre, message, institution=institution,
                 environment=get_active_environment(request))


def _refuser_equipe_homonyme(nom, institution, environment, sauf=None):
    """Une institution n'a pas deux équipes actives du même nom (13/12/2026).

    Relevé sur l'essai de Rion-des-Landes (15/10/2026) : « RCSC 1 Guidage » créée trois fois
    en six secondes, faute de retour visible après le clic. Comparaison sans casse ni accents
    (`nom_comparable`), dans la même institution et le même environnement. Les cellules de
    crise propres à chaque crise ne passent pas par ici (voir `_equipe_du_point`)."""
    if institution is None or not (nom or "").strip():
        return
    from .institution_attachment import nom_comparable

    cle = nom_comparable(nom)
    autres = Team.objects.filter(institution=institution, environment=environment, actif=True)
    if sauf is not None:
        autres = autres.exclude(pk=sauf.pk)
    if any(nom_comparable(t.name) == cle for t in autres.only("id", "name")):
        raise ValidationError({"name": [f"Une équipe « {nom.strip()} » existe déjà dans votre institution."]})


def _notify_institution_referent_of_team(team, institution, request):
    """Prévient le référent de l'institution qu'une équipe vient d'être créée sous son
    rattachement — le référent est le contact principal (ContactInstitution.contact_principal)
    s'il y en a un, sinon n'importe quel contact actif. Silencieux si l'institution n'a encore
    aucun contact enregistré : ne bloque pas la création de l'équipe pour autant."""
    referent_contact = (
        ContactInstitution.objects.filter(institution=institution, actif=True, contact_principal=True).first()
        or ContactInstitution.objects.filter(institution=institution, actif=True).first()
    )
    if referent_contact is None:
        return

    referent = referent_contact.utilisateur
    message = (
        f"L'équipe « {team.name} » vient d'être créée sous le rattachement de votre "
        f"institution ({institution.nom})."
    )
    Notification.objects.create(
        utilisateur=referent, titre="Nouvelle équipe créée sous votre institution",
        message=message, environment=team.environment,
    )
    try:
        send_branded_mail_env_aware(
            request, institution,
            subject=f"Nouvelle équipe créée sous {institution.nom}",
            message=(
                f"Bonjour {referent.first_name},\n\n{message}\n\n"
                "{signature}"
            ),
            recipient_list=[referent.email],
            fail_silently=True,
        )
    except Exception as e:
        print(f"Erreur envoi email référent institution (équipe) : {e}")


def _creer_equipe_pour_point(point, nom, institution, request):
    """Crée une équipe et l'assigne à ce point — factorisé entre la création du point
    (PointOperationnelViewSet.perform_create) et son édition ultérieure (perform_update),
    qui permettent toutes deux de créer une équipe à la volée plutôt que d'imposer un
    aller-retour séparé par l'écran équipes."""
    from .institution_attachment import nom_comparable as normaliser_nom
    cellule = bool(point.type_id and point.type.code == "CELLULE_CRISE")
    # Une équipe de même nom dans l'institution (casse, accents, espaces ignorés) est REPRISE
    # au lieu d'être recréée (21/11/2026) : relancer l'assistant ou retaper un nom existant
    # fabriquait des homonymes sans avertissement. Exception : la cellule de crise reste propre
    # à sa crise (elle porte le salon de la crise) ; si son nom est déjà pris ailleurs, elle
    # prend le nom de la crise en plus, pour qu'on les distingue dans les listes.
    existante = None
    if institution is not None:
        cle = normaliser_nom(nom)
        homonymes = [e for e in Team.objects.filter(institution=institution, actif=True,
                                                     environment=point.environment)
                     if normaliser_nom(e.name) == cle]
        if cellule:
            existante = next((e for e in homonymes
                              if point.crise_id and e.points_operationnels.filter(crise_id=point.crise_id).exists()), None)
            if existante is None and homonymes and point.crise_id:
                nom = f"{nom} — {point.crise.name}"[:100]
        else:
            existante = homonymes[0] if homonymes else None
    if existante is not None:
        point.equipe = existante
        point.save(update_fields=['equipe'])
        audit_log(request=request, action_code="MODIFICATION", objet_type="Team", objet_id=existante.id,
                  crise=point.crise, commentaire=f"Équipe existante reprise pour le point {point.nom}")
        return existante
    team = Team.objects.create(name=nom, institution=institution, environment=point.environment)
    point.equipe = team
    point.save(update_fields=['equipe'])
    # La cellule de crise est la seule équipe qui DOIT être propre à chaque crise : c'est elle
    # qui porte le salon de la crise (un salon par crise). Elle reprend donc d'office le
    # responsable, l'encadrement et les membres de l'équipe permanente que l'organigramme du
    # plan de sauvegarde désigne : les personnes ne sont nommées qu'une fois.
    # Les autres points (centre d'accueil, regroupement des moyens) RÉUTILISENT leur équipe
    # permanente, proposée par l'assistant de démarrage : une équipe créée ici pour eux est un
    # choix délibéré de ne pas la réutiliser, et on ne la remplit donc pas d'office.
    if institution is not None and point.type_id and point.type.code == "CELLULE_CRISE":
        from .document_pcs import composer_depuis_le_plan

        composer_depuis_le_plan(team, institution, point.environment, point.type.code)
    audit_log(
        request=request,
        action_code="CREATION",
        objet_type="Team",
        objet_id=team.id,
        crise=point.crise,
        commentaire=f"Équipe créée avec le point opérationnel {point.nom}",
    )
    if institution is not None:
        _notify_institution_referent_of_team(team, institution, request)
    return team


def _notify_new_team_member(team, membre, request):
    """Email envoyé à un bénévole qui vient d'être ajouté aux membres d'une équipe (cas
    générique, ex: édition de l'équipe côté admin) : l'informe de l'association et lui
    transmet le lien vers sa "vue équipe". Silencieux si l'envoi échoue (jamais bloquant)."""
    if not membre.email:
        return
    try:
        send_branded_mail_env_aware(
            request, team.institution,
            subject=f"Vous avez été associé(e) à l'équipe {team.name}",
            message=(
                f"Bonjour {membre.first_name},\n\n"
                f"Vous avez été associé(e) à l'équipe « {team.name} ».\n\n"
                "Vous pouvez consulter à tout moment la zone, les membres, les missions et les "
                f"dossiers de votre équipe ici :\n{_vue_equipe_link(request, team, membre)}\n\n"
                "{signature}"
            ),
            recipient_list=[membre.email],
            fail_silently=True,
        )
    except Exception as e:
        print(f"Erreur envoi email association équipe : {e}")


def _affecter_ressource(request, team, offer):
    """Ajoute une offre aux ressources de l'équipe, rattachée à sa mission active s'il y en a
    une : commun à TeamViewSet.assigner_ressource (une offre) et assigner_ressources
    (sélection de la page Signalements). L'appelant a déjà vérifié le périmètre.
    Sans mission (non bloquant en crise, demande utilisateur du 20/10/2026), l'offre est
    rattachée à l'équipe seule, puis à sa mission dès qu'elle est définie (definir_mission)."""
    # Une ressource retenue (matériel avec ou sans l'offreur, ou bénévolat) ne doit plus
    # apparaître comme disponible dans le tableau des offres/bénévoles pendant qu'un
    # régulateur cherche des moyens — sinon deux équipes pouvaient la retenir en même
    # temps. Symétrique avec TeamViewSet.retirer_ressource, qui la repasse disponible.
    offer.mission = team.mission_active
    offer.status = Status.UNAVAILABLE
    offer.save(update_fields=['mission', 'status'])
    # Une ressource n'appartient qu'à une équipe à la fois (un seul engagement, voir plus bas) :
    # réaffectée ici, elle quitte l'équipe précédente -- sinon elle restait listée dans les deux
    # (relecture du 20/10/2026, facile à provoquer depuis l'affectation groupée).
    for ancienne in offer.assigned_teams.exclude(pk=team.pk):
        ancienne.assigned_offers.remove(offer)
        audit_log(
            request=request, action_code="SUPPRESSION", objet_type="Team", objet_id=ancienne.id,
            commentaire=f"Ressource « {offer.title} » réaffectée à l'équipe {team.name}",
        )
    team.assigned_offers.add(offer)
    # N'ajoute comme membre que si la présence physique n'est pas explicitement exclue
    # (ex: un simple prêteur de chambre) — None (offres antérieures à ce champ) garde
    # l'ancien comportement, seul False l'exclut désormais. offer.author_id seul ne
    # suffisait pas : la quasi-totalité des offres viennent du formulaire public
    # (propose-help-form), soumis SANS compte — author restait alors toujours None,
    # donc aucun bénévole n'était jamais ajouté comme membre en pratique (personne seule,
    # avec matériel, ou matériel seul : le compteur "Membres" restait à 0 dans tous les
    # cas). resolve_or_invite_benevole (déjà utilisé par PointOperationnelViewSet.
    # inviter_benevole) résout aussi via email_offer/first_name_offer/last_name_offer,
    # créant un compte à la volée si besoin — même principe que resolve_or_invite_demandeur.
    if offer.presence_physique is not False:
        benevole, _created = resolve_or_invite_benevole(offer, request)
        if benevole:
            team.members.add(benevole)

    # Un engagement neuf à chaque affectation — jamais partagé entre deux affectations
    # successives, comme offer.mission (une réaffectation ailleurs repart de zéro).
    EngagementRessource.objects.filter(offer=offer).delete()
    engagement = EngagementRessource.objects.create(
        offer=offer, team=team, token_confirmation=secrets.token_urlsafe(32),
        environment=get_active_environment(request),
    )
    send_engagement_confirmation_email(request, engagement)

    audit_log(
        request=request,
        action_code="AFFECTATION",
        objet_type="Team",
        objet_id=team.id,
        commentaire=f"Ressource ajoutée : « {offer.title} »" + (
            f" (mission : {team.mission_active.titre})" if team.mission_active_id else " (équipe sans mission)"
        ),
    )


def _ressource_retenue_par_equipe(team, offer) -> bool:
    """L'offre est-elle retenue par CETTE équipe (et donc à libérer quand elle la quitte) ?
    Jamais si une autre équipe la retient (engagement, mission ou affectation), pour ne pas
    couper une réaffectation faite entre-temps. Sinon oui : engagement à son nom
    (assigner_ressource), mission de cette équipe, ou -- offres d'une équipe créée depuis la
    page Signalements sans mission (bulk_create_team, ni engagement ni mission) -- simple
    affectation à cette seule équipe. Ce dernier cas restait « Indisponible » pour toujours
    une fois l'offre retirée ou l'équipe supprimée (relecture du 20/10/2026)."""
    engagement = EngagementRessource.objects.filter(offer=offer).only('team_id').first()
    if engagement is not None:
        return engagement.team_id == team.pk
    if offer.mission_id:
        return offer.mission.equipes.filter(pk=team.pk).exists()
    return not offer.assigned_teams.exclude(pk=team.pk).exists()


def _liberer_ressource(team, offer):
    """Inverse d'_affecter_ressource pour une offre retenue par l'équipe : sans mission et de
    nouveau disponible pour une autre équipe."""
    if _ressource_retenue_par_equipe(team, offer):
        offer.mission = None
        offer.status = Status.AVAILABLE
        offer.save(update_fields=['mission', 'status'])
    EngagementRessource.objects.filter(offer=offer, team=team).delete()


def repondre_a_l_affectation(engagement, accepte: bool):
    """La personne a répondu au lien reçu. Un refus la sort de l'équipe (elle ne doit pas voir les
    dossiers des habitants) et rend l'offre disponible ; le chef et le régulateur de l'équipe, ou
    à défaut les contacts de sa collectivité, apprennent la réponse (31/12/2026)."""
    from .models import User
    from .notifications_application import prevenir

    team, offer = engagement.team, engagement.offer
    if not accepte:
        personne = offer.author or (
            User.objects.filter(email_bidx=blind_index(offer.email_offer)).first() if offer.email_offer else None)
        team.assigned_offers.remove(offer)
        offer.mission = None
        offer.status = Status.AVAILABLE
        offer.save(update_fields=['mission', 'status'])
        # Membre par cette seule offre publique : un bénévole d'association reste dans la sienne.
        garde = personne is None or offer.institution_id or personne.id in (team.leader_id, team.regulateur_id) \
            or team.assigned_offers.filter(author=personne).exists()
        if not garde:
            team.members.remove(personne)
    destinataires = [u for u in (team.leader, team.regulateur) if u is not None]
    if not destinataires and team.institution_id:
        destinataires = [c.utilisateur for c in ContactInstitution.objects.filter(
            institution_id=team.institution_id, actif=True).select_related('utilisateur')]
    verbe = "a confirmé" if accepte else "a décliné"
    for u in {u.id: u for u in destinataires}.values():
        prevenir(u, f"{team.name} : une ressource {verbe}",
                 f"« {offer.title} » {verbe} son affectation à l'équipe {team.name}."
                 + ("" if accepte else " Elle est de nouveau disponible."),
                 lien=f"/admin/equipes?id={team.id}", environment=engagement.environment)


def _synchroniser_competences_des_domaines(team, anciens_domaine_ids):
    """Domaines d'intervention (Team.themes, des Besoin) -> compétences de l'équipe, via les
    Correspondances (BesoinCompetence), demande utilisateur du 20/10/2026 : on choisit ce que
    l'équipe prend en charge, les compétences qui orientent dossiers et bénévoles suivent.
    Domaine ajouté : ses compétences liées sont ajoutées. Domaine retiré : ses compétences
    liées sont retirées, sauf si un domaine restant y mène aussi. Les compétences ajoutées à
    la main sans lien avec un domaine ne sont jamais touchées."""
    domaine_ids = set(team.themes.values_list('id', flat=True))
    ajoutes, retires = domaine_ids - set(anciens_domaine_ids), set(anciens_domaine_ids) - domaine_ids
    if ajoutes:
        team.competences.add(*BesoinCompetence.objects.filter(besoin_id__in=ajoutes).values_list('competence_id', flat=True))
    if retires:
        gardees = set(BesoinCompetence.objects.filter(besoin_id__in=domaine_ids).values_list('competence_id', flat=True))
        a_retirer = set(BesoinCompetence.objects.filter(besoin_id__in=retires).values_list('competence_id', flat=True)) - gardees
        if a_retirer:
            team.competences.remove(*a_retirer)


def _poser_encadrement(request, team, membres):
    """Pose l'encadrement de `team` (remplace la liste) : promotion des comptes simples et
    journal. Commun à `definir-encadrement` et `creer-equipe`. Les membres sont déjà
    vérifiés comme membres de l'équipe par l'appelant."""
    avant = {str(u.id) for u in team.membres_encadrement.all()}
    team.membres_encadrement.set(membres)
    apres = {str(m.id) for m in membres}

    # PROMOTION À L'ENCADREMENT (arbitrage du 11/11/2026). Un bénévole est importé en
    # UTIL_SIMPLE : il n'a aucun pouvoir sur la plateforme, ce qui est juste pour quelqu'un
    # qui n'est qu'adhérent. Mais encadrer, c'est gérer les autres — il faut donc l'accès
    # institutionnel, et le demander par un second geste dans un autre écran serait oublié
    # une fois sur deux.
    #
    # JAMAIS DE RÉTROGRADATION en sens inverse : retirer quelqu'un de l'encadrement ne lui
    # retire pas son type de compte. Il peut l'avoir pour une autre raison (membre du
    # bureau, agent d'une mairie), et une rétrogradation automatique le priverait d'accès
    # sans que personne ne l'ait décidé. Même principe que l'import de personnel, qui ne
    # rétrograde jamais un compte déjà institutionnel.
    promus = [m for m in membres if m.type == UserRole.SIMPLE_USER]
    for membre in promus:
        membre.type = UserRole.ORGANIZED_RESCUE
        membre.save(update_fields=['type'])
        audit_log(
            request=request, action_code="MODIFICATION", objet_type="User",
            objet_id=membre.id,
            commentaire=(
                f"Compte promu « secours organisés » : désigné encadrement de l'équipe "
                f"« {team.name} ». La promotion suit la désignation, elle ne se retire pas "
                "automatiquement."
            ),
        )

    audit_log(
        request=request,
        action_code="MODIFICATION",
        objet_type="Team",
        objet_id=team.id,
        commentaire=(
            f"Encadrement de l'équipe « {team.name} » : {len(apres)} membre(s) "
            f"(+{len(apres - avant)}, -{len(avant - apres)})."
        ),
    )



def _trier_personnes_affectables(institution_ids, demandes):
    """Sépare, parmi les identifiants demandés, qui peut rejoindre l'équipe et qui ne peut pas.

    Commun à `TeamViewSet.ajouter_membres` (équipe existante) et `creer_avec_membres` (équipe
    neuve) : les deux affectent une sélection prise dans l'annuaire d'une association, et les
    mêmes deux garde-fous valent dans les deux cas.

    - on ne peut affecter que des gens **rattachés à l'institution de l'équipe** (ou à son
      institution délégataire). Sans ce test, l'action serait un moyen détourné d'ajouter
      n'importe quel compte de la plateforme à n'importe quelle équipe ;
    - un membre **SORTI** est refusé nommément. Il est encore dans l'annuaire — on a besoin de
      savoir qui était là — mais l'envoyer en intervention serait une erreur, et la refuser en
      silence laisserait croire qu'il est parti sur le terrain.

    La recherche est volontairement SANS `actif=True` : sortir un membre désactive son
    rattachement (règle tenue au modèle), donc filtrer dessus ici l'aurait fait disparaître
    avant qu'on puisse dire POURQUOI il est refusé. L'appelant aurait lu « n'est pas membre de
    cette institution » d'une personne qu'il voit dans l'annuaire — trouvé par un test, pas à
    l'œil.
    """
    rattachements = {
        str(c.utilisateur_id): c
        for c in ContactInstitution.objects.filter(
            institution_id__in=[i for i in institution_ids if i],
            utilisateur_id__in=[str(u) for u in demandes],
        )
    }
    a_ajouter, refuses = [], []
    for identifiant in sorted({str(u) for u in demandes}):
        contact = rattachements.get(identifiant)
        if contact is None:
            refuses.append({"utilisateur": identifiant,
                            "motif": "N'est pas membre de l'institution de l'équipe."})
        elif contact.statut == ContactInstitution.StatutMembre.SORTI or not contact.actif:
            refuses.append({"utilisateur": identifiant,
                            "motif": "Membre sorti de l'association, ou rattachement "
                                     "désactivé."})
        else:
            a_ajouter.append(contact.utilisateur_id)
    return a_ajouter, refuses


def _creneaux_choisis(demandes, utilisateurs_retenus):
    """Normalise les créneaux pointés à la main dans la grille.

    Demande de Sylvain du 12/11/2026 : « il fut un temps où tu me proposais de sélectionner
    les personnes mais aussi avec la précision du créneau horaire sur lequel on les
    sélectionnait, en cliquant sur les créneaux en question ». C'est le geste du modal de
    recrutement d'un point opérationnel (`recrutement-benevoles-modal`), porté ici sur la
    grille de l'association.

    Rend `(creneaux, ignores)` : une liste de triplets `(utilisateur, date, creneau)` propres,
    et la liste nommée de ce qui a été écarté. Un créneau pointé pour quelqu'un que
    l'affectation a refusé est écarté **avec son motif** plutôt que silencieusement : sinon on
    croirait avoir couvert une garde qui ne l'est pas.
    """
    from .models import Creneau

    retenus = {str(u) for u in utilisateurs_retenus}
    creneaux, ignores = [], []
    for entree in demandes or []:
        if not isinstance(entree, dict):
            continue
        identifiant = str(entree.get("utilisateur") or "")
        creneau = (entree.get("creneau") or "").upper()
        brute = entree.get("date")
        try:
            jour = datetime.date.fromisoformat(str(brute))
        except (TypeError, ValueError):
            ignores.append({"utilisateur": identifiant, "date": brute, "creneau": creneau,
                            "motif": "Date illisible."})
            continue
        if creneau not in Creneau.values:
            ignores.append({"utilisateur": identifiant, "date": brute, "creneau": creneau,
                            "motif": "Créneau inconnu."})
            continue
        if identifiant not in retenus:
            ignores.append({"utilisateur": identifiant, "date": brute, "creneau": creneau,
                            "motif": "Personne non affectée : son créneau est sans objet."})
            continue
        creneaux.append((identifiant, jour, creneau))
    return creneaux, ignores


def _poser_creneaux_planning(request, team, creneaux):
    """Écrit les créneaux pointés dans le PLANNING de l'équipe.

    Ajouté le 12/11/2026 avec `CreneauEquipe`. Jusque-là, pointer un créneau hors campagne ne
    laissait qu'une ligne au journal d'audit : plus rien ensuite ne savait dire « cette équipe
    tient le soir du 14 ».

    **Les deux écritures coexistent et ne font pas doublon.** Une affectation de rotation
    (`AffectationRotation`) répond à « qui arme ce tour de garde de cette campagne » ; une
    ligne de planning répond à « qui tient ce créneau pour cette équipe ». Pointer depuis une
    grille ouverte sur une campagne produit donc les deux — ce sont deux questions, posées par
    deux écrans, et n'en écrire qu'une laisserait l'autre vide.

    `CONFIRME` et non `PREVU` : un humain vient de cocher la case. Le statut par défaut sert
    aux plannings composés à l'avance, pas à une décision prise devant l'écran.
    """
    from .planning_equipe import doubles_engagements

    if not creneaux:
        return 0, []

    # `request` transmise : sans elle, `nom_affichable` rend le vrai nom même en
    # zone de démonstration.
    conflits = doubles_engagements(team, creneaux, request)
    environnement = get_active_environment(request)
    crise = team.mission_active.crise if (
        team.mission_active_id and team.mission_active.crise_id) else None
    poses = 0
    for utilisateur_id, jour, creneau in creneaux:
        _, cree = CreneauEquipe.objects.update_or_create(
            equipe=team, utilisateur_id=utilisateur_id, date=jour, creneau=creneau,
            defaults={
                "statut": StatutCreneauEquipe.CONFIRME,
                "mission": team.mission_active, "crise": crise,
                "cree_par": request.user, "environment": environnement,
            },
        )
        if cree:
            poses += 1
    return poses, conflits


def _confirmer_tours_de_garde(request, campagne, creneaux):
    """Écrit les créneaux pointés dans les tours de garde de la campagne.

    **Pourquoi seulement en campagne.** Rien, dans le modèle, ne stocke « cette équipe tient le
    soir du 14 » : une équipe a des membres et une mission, pas un planning. Les tours de garde
    d'une campagne, eux, sont exactement cela (`AffectationRotation` : une rotation, une
    personne, un créneau) — et ils sont déjà lus par le planificateur. Quand la grille est
    ouverte sur une campagne, le créneau pointé à la main y va donc, en `CONFIRMEE` : un humain
    l'a choisi, ce n'est pas une proposition du planificateur.

    **La maille est la rotation, pas le jour**, et c'est une limite à connaître : une rotation
    couvre plusieurs jours (`duree_rotation_jours`), et son unicité porte sur
    `(rotation, utilisateur, créneau)`. Pointer le soir du 14 et le soir du 15 dans la même
    rotation produit donc UNE affectation « soir » sur cette rotation, pas deux. Hors campagne,
    ou pour une campagne sans tours de garde, rien n'est écrit : les créneaux restent dans le
    journal d'audit et dans le récapitulatif rendu à l'appelant, et l'écran le dit.
    """
    from .models import AffectationRotation, RotationCampagne, StatutAffectationRotation

    if campagne is None or not creneaux:
        return 0, []

    rotations = list(RotationCampagne.objects.filter(campagne=campagne).order_by("numero"))
    if not rotations:
        return 0, [{"motif": "La campagne n'a pas de tours de garde : les créneaux pointés "
                             "ne sont pas enregistrés."}]

    environnement = get_active_environment(request)
    ecrits, hors_periode = 0, []
    for identifiant, jour, creneau in creneaux:
        rotation = next(
            (r for r in rotations if r.date_debut <= jour <= r.date_fin), None)
        if rotation is None:
            hors_periode.append({
                "utilisateur": identifiant, "date": jour.isoformat(), "creneau": creneau,
                "motif": "Hors des tours de garde de la campagne.",
            })
            continue
        _, cree = AffectationRotation.objects.get_or_create(
            rotation=rotation, utilisateur_id=identifiant, creneau=creneau,
            defaults={
                "statut": StatutAffectationRotation.CONFIRMEE,
                "motif": "Pointé à la main sur la grille de disponibilités.",
                "environment": environnement,
            },
        )
        if cree:
            ecrits += 1
        else:
            # Une PROPOSEE que l'encadrement vient de pointer devient CONFIRMEE : c'est la
            # décision humaine que le modèle attend, et la laisser « proposée » ferait
            # disparaître le choix au prochain recalcul du planificateur.
            AffectationRotation.objects.filter(
                rotation=rotation, utilisateur_id=identifiant, creneau=creneau,
                statut=StatutAffectationRotation.PROPOSEE,
            ).update(statut=StatutAffectationRotation.CONFIRMEE)
    return ecrits, hors_periode


def _definir_mission(request, team, titre, crise=None, remplacer=True):
    """`remplacer=False` : une mission de plus, menée de front ; la mission principale ne change que
    s'il n'y en avait pas. Sinon, définit (ou remplace) la mission active de l'équipe : TeamViewSet.definir_mission et
    création d'équipe depuis la page Signalements (OfferViewSet.bulk_create_team)."""
    if crise:
        refus = _refus_equipe_privee_sur_crise(team, crise)
        if refus:
            raise PermissionDenied(refus)
    # L'institution de l'équipe : sans elle, une mission hors crise n'était à personne.
    mission = Mission.objects.create(titre=titre, crise=crise, institution=team.institution,
                                     environment=get_active_environment(request))
    mission.equipes.add(team)
    if remplacer or team.mission_active is None or team.mission_active.statut == Mission.Statut.TERMINEE:
        team.mission_active = mission
        team.save(update_fields=['mission_active'])
    # Ressources affectées pendant que l'équipe n'avait pas de mission (non bloquant en crise) :
    # rattachées à la première mission définie. Celles d'une mission précédente n'en changent pas.
    team.assigned_offers.filter(mission__isnull=True).update(mission=mission)
    # Synchronise le chemin d'écriture équipe<->crise séparé (assigned_crises, voir
    # TeamViewSet.assigner_crise) — sans ça, une équipe affectée à une mission d'une crise
    # peut rester absente de assigned_crises, invisible du recrutement/matching hébergement/
    # stats qui filtrent dessus (voir doc de conception, doublon relevé explicitement).
    if crise:
        _rattacher_equipe_a_crise(team, crise)
        affecter_competences_aux_crises(team, request)
        _assurer_implication_impliquee(request, team.institution_id, crise)

    _notifier_membres_equipe(
        request, team, "Nouvelle mission",
        f"Votre équipe a une nouvelle mission : « {mission.titre} »"
        + (f" (crise : {crise.name})" if crise else "") + ".",
        lien="/terrain/missions", crise=crise,
    )

    audit_log(
        request=request,
        action_code="MODIFICATION",
        objet_type="Team",
        objet_id=team.id,
        commentaire=(
            f"Mission de l'équipe définie : « {mission.titre} »"
            + (f" (crise : {crise.name})" if crise else "")
        ),
    )
    return mission


def _refus_equipe_privee_sur_crise(team, crise):
    """Une équipe d'association (ou de son institution délégataire) ne se rattache à une crise
    qu'une fois son institution acceptée comme acteur par une mairie (15/12/2026). Rend le
    message de refus, ou None."""
    institutions = [i for i in (team.institution, team.institution_delegataire) if i is not None]
    if not institutions or any(_institution_est_publique(i) for i in institutions):
        return None
    if ImplicationInstitution.objects.filter(
            crise=crise, institution__in=institutions, type_implication=TypeImplication.ACTEUR,
            statut=StatutImplication.VALIDEE, actif=True).exists():
        return None
    return ("Votre association n'est pas encore acceptée sur cette crise : proposez votre aide, "
            "l'équipe y sera rattachée quand une mairie l'acceptera.")


def _rattacher_equipe_a_crise(team, crise, exiger=True):
    """LE seul chemin pour rattacher une équipe à une crise (22/12/2026). La règle du 15/12 (une
    association n'intervient qu'une fois acceptée par une mairie) n'était vérifiée que dans trois
    chemins sur neuf."""
    if team.assigned_crises.filter(pk=crise.pk).exists():
        return   # déjà engagée : enregistrer une fiche ne rejuge pas le passé
    if not exiger and _refus_equipe_privee_sur_crise(team, crise):
        return   # l'appelant a vérifié ce qui CHANGE ; l'ancien lien reste comme il est
    _exiger_equipe_admise(team, crise)
    team.assigned_crises.add(crise)


def _exiger_equipe_admise(team, crise):
    """À appeler AVANT d'écrire quoi que ce soit : il n'y a pas de transaction par requête, et un
    refus après coup laissait une mission, un point ou une équipe à moitié créés."""
    if team is None or crise is None:
        return
    if getattr(team, 'pk', None) and team.assigned_crises.filter(pk=crise.pk).exists():
        return
    refus = _refus_equipe_privee_sur_crise(team, crise)
    if refus:
        raise PermissionDenied(refus)


def _assurer_implication_impliquee(request, institution_id, crise):
    """Garantit qu'une institution assignée à une crise (équipe rattachée via
    assigner_crise/definir_mission) y a au moins un statut officiel — IMPLIQUE, toujours
    auto-validée (voir ImplicationInstitutionViewSet.perform_create), jamais un mandat ACTEUR.
    N'écrase jamais une implication existante (IMPLIQUE ou ACTEUR), ne fait qu'en garantir
    une au minimum. Doublon structurel relevé en audit : sans ça, une équipe pouvait
    apparaître opérationnelle sur une crise sans que son institution y ait le moindre statut."""
    if not institution_id:
        return
    if ImplicationInstitution.objects.filter(crise=crise, institution_id=institution_id).exists():
        return
    # Jamais pour une institution privée (15/12/2026) : ce serait une implication validée sans
    # l'accord d'aucune mairie. Elle passe par « Proposer notre aide ».
    institution = Institution.objects.filter(pk=institution_id).select_related("type").first()
    if institution is None or not _institution_est_publique(institution):
        return
    ImplicationInstitution.objects.create(
        crise=crise, institution_id=institution_id, type_implication=TypeImplication.IMPLIQUE,
        statut=StatutImplication.VALIDEE, utilisateur=request.user, actif=True,
        environment=get_active_environment(request),
    )


def _nom_canal_meshtastic_equipe(team) -> str:
    """"Equipe" + nom d'équipe (sans le doubler quand le nom commence déjà par "Équipe") si ça
    tient dans la limite du firmware, sinon le nom de l'équipe seul -- « EquipeCAI », mais
    « LesCuvesPom » plutôt que « EquipeLes C » (voir MESHTASTIC_NOM_CANAL_MAX_OCTETS)."""
    nom_equipe = nom_canal_meshtastic_valide(team.name.strip())
    if nom_equipe.lower().startswith('equipe'):
        return nom_equipe
    avec_prefixe = f"Equipe{nom_equipe}"
    return avec_prefixe if len(avec_prefixe) <= MESHTASTIC_NOM_CANAL_MAX_OCTETS else nom_equipe


def _compagnon_pour_equipe(modele_compagnon, team):
    """Radio qui envoie les clés d'un canal d'équipe à ses membres : celle de l'institution de
    l'équipe d'abord (radio de son satellite, à portée de ses membres -- une clé partie de
    Bordeaux n'atteint pas la Loire), puis la radio principale, puis n'importe laquelle.

    Jamais une radio de navigateur sans relais vivant (14/11/2026) : la clé du canal y attendrait
    qu'on la rebranche. Une radio MQTT Meshtastic reste éligible — c'est un émetteur réel."""
    from .relais_navigateur import emetteurs
    actifs = emetteurs(modele_compagnon.objects.filter(actif=True))
    if team.institution_id:
        locale = actifs.filter(institution_id=team.institution_id).order_by('-principal').first()
        if locale is not None:
            return locale
    return actifs.filter(principal=True).first() or actifs.first()


def _assurer_canal_meshtastic_et_notifier(request, team, user):
    """Si `user` a un nœud Meshtastic personnel actif, s'assure que l'équipe a déjà un canal
    Meshtastic (le crée s'il n'existe pas encore — ne le régénère JAMAIS ici, contrairement à
    TeamViewSet.provisionner_canal_meshtastic qui, lui, notifie tous les membres à la fois) et
    envoie ses informations en DM à CE seul membre — c'est le déclenchement automatique "à
    l'affectation" (voir docstring de provisionner_canal_meshtastic pour le détail du
    fonctionnement PKI/repli canal principal, identique ici)."""
    noeud = NoeudUtilisateurMeshtastic.objects.filter(utilisateur=user, actif=True).first()
    if noeud is None:
        return

    canal = getattr(team, 'canal_meshtastic', None)
    if canal is None:
        canal = CanalMeshtastic.objects.create(
            equipe=team, institution=team.institution,
            nom=_nom_canal_meshtastic_equipe(team),
            psk_hex=secrets.token_hex(16),
            environment=get_active_environment(request),
        )

    compagnon = _compagnon_pour_equipe(CompagnonMeshtastic, team)
    if compagnon is None:
        return

    MessageMeshtasticLog.objects.create(
        compagnon=compagnon,
        canal=None,
        direction=DirectionMessageMesh.SORTANT,
        contact_node_num=noeud.node_num,
        contenu=message_cle_canal_meshtastic(canal),
        statut=StatutMessageMesh.EN_ATTENTE,
        expediteur=request.user if request.user.is_authenticated else None,
        equipe=team,
        environment=get_active_environment(request),
    )


def _assurer_canal_meshcore_et_notifier(request, team, user):
    """Miroir exact de `_assurer_canal_meshtastic_et_notifier` (voir sa docstring) pour
    MeshCore : si `user` a un nœud MeshCore personnel actif, s'assure que l'équipe a déjà un
    canal (le crée s'il n'existe pas encore -- ne le régénère JAMAIS ici, voir
    TeamViewSet.provisionner_canal_meshcore pour la régénération/notification groupée) et
    envoie ses informations en DM à CE seul membre. Même convention de nom de canal que
    provisionner_canal_meshcore (`nom=f"Équipe {team.name}"[:32]`)."""
    noeud = NoeudMeshUtilisateur.objects.filter(utilisateur=user, actif=True).first()
    if noeud is None:
        return

    canal = getattr(team, 'canal_meshcore', None)
    if canal is None:
        canal = CanalMeshCore.objects.create(
            equipe=team, institution=team.institution,
            nom=f"Équipe {team.name}"[:32],
            cle_partagee_hex=secrets.token_hex(16),
            # Créé à la main (pas le canal par défaut, core/radio_equipe.py) : installé sur les
            # passerelles, comme avant le 25/11/2026.
            sur_passerelle=True, personnalise=True,
            environment=get_active_environment(request),
        )

    compagnon = _compagnon_pour_equipe(CompagnonMeshCore, team)
    if compagnon is None:
        return

    MessageMeshLog.objects.create(
        compagnon=compagnon,
        direction=DirectionMessageMesh.SORTANT,
        contact_pubkey_hex=noeud.pubkey_hex,
        contenu=f"{canal.cle_partagee_hex} - {canal.nom}",
        statut=StatutMessageMesh.EN_ATTENTE,
        expediteur=request.user if request.user.is_authenticated else None,
        equipe=team,
        environment=get_active_environment(request),
    )


def _institutions_liees(team):
    """Institutions considérées comme "déjà liées" à l'institution de `team` : celles co-
    impliquées avec elle (ImplicationInstitution, au sens le plus large — peu importe le type
    d'implication) sur au moins une des crises auxquelles CETTE ÉQUIPE est effectivement
    affectée (team.assigned_crises) — le périmètre retenu pour autoriser le recrutement, dans
    une équipe, d'un membre appartenant à une institution tierce (voir TeamViewSet.
    perform_update/institutions_liees), en plus de l'institution délégataire qui l'est déjà par
    ailleurs.

    AVANT ce correctif, le périmètre se basait sur TOUTES les crises où l'institution de
    l'équipe est impliquée, sans lien avec cette équipe précise : une équipe sans aucune crise
    assignée proposait quand même tout le personnel d'une institution voisine, simplement parce
    que sa propre institution était par ailleurs actrice d'un incident sans rapport avec cette
    équipe (ex: une équipe généraliste d'une mairie exposant le personnel d'une mairie voisine
    co-actrice d'un feu de forêt local, alors que cette équipe n'a jamais été affectée à ce
    feu)."""
    if not team.institution_id:
        return Institution.objects.none()
    crise_ids = team.assigned_crises.values_list('id', flat=True)
    if not crise_ids:
        return Institution.objects.none()
    return Institution.objects.filter(
        implications_crises__crise_id__in=crise_ids,
    ).exclude(pk=team.institution_id).distinct()


def _institutions_acteurs_liees(team):
    """Institutions ACTEUR (validées) sur au moins une des crises auxquelles `team` est
    effectivement affectée — périmètre retenu pour "institution délégataire" d'une équipe
    (TeamViewSet.institutions_liees?type=acteur) : contrairement à _institutions_liees (plus
    large, IMPLIQUE compris, pour le recrutement de membres), déléguer une compétence n'a de
    sens que vers une institution réellement actrice de LA crise de cette équipe — même
    correctif de portée que _institutions_liees ci-dessus (scopé à team.assigned_crises, pas à
    toute crise où l'institution de l'équipe est impliquée par ailleurs)."""
    if not team.institution_id:
        return Institution.objects.none()
    crise_ids = team.assigned_crises.values_list('id', flat=True)
    if not crise_ids:
        return Institution.objects.none()
    return Institution.objects.filter(
        implications_crises__crise_id__in=crise_ids,
        implications_crises__type_implication=TypeImplication.ACTEUR,
        implications_crises__statut=StatutImplication.VALIDEE,
    ).exclude(pk=team.institution_id).distinct()


def _assurer_membre_salon_sans_bloquer(user, room_id, nom):
    """Fait rejoindre le salon Matrix de l'équipe à un cadre qui la consulte sans en être membre
    (voir matrix.assurer_membre_salon). Un confort, pas une condition : si Synapse refuse
    (débit limité, indisponible), les messages s'affichent quand même -- c'était une erreur 500
    sur tout le panneau jusqu'au 22/10/2026. Retenté au rafraîchissement suivant."""
    from .matrix import assurer_membre_salon
    try:
        assurer_membre_salon(user, room_id, displayname=nom)
    except requests.RequestException as exc:
        logger.warning("Adhésion au salon Matrix %s reportée pour %s : %s", room_id, user.pk, exc)
