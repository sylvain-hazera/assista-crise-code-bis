from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        from . import metrics
        metrics.register()
        
        # Connectés inconditionnellement : chaque fonction se désactive elle-même si
        # settings.INSTANCE_SATELLITE_LOCALE est faux (voir core/sync_outbox.py) — pas de coût
        # au-delà d'un dispatch de signal côté central.
        from django.db.models.signals import post_save, pre_save

        from . import notifications_admin, sync_outbox
        from .models import ContactInstitution, Institution

        post_save.connect(notifications_admin.institution_creee, sender=Institution, dispatch_uid="notif_admin_institution_creee")
        # Une nouvelle mairie reçoit d'office les alertes automatiques conseillées (31/12/2026).
        from . import alertes_naturelles
        post_save.connect(alertes_naturelles.mairie_creee, sender=Institution, dispatch_uid="alertes_mairie_creee")
        post_save.connect(alertes_naturelles.premier_membre_arrive, sender=ContactInstitution, dispatch_uid="alertes_premier_membre")
        # Messages radio de la zone de formation : toujours marqués « [démo] » (22/12/2026).
        from . import radio_demo
        radio_demo.brancher()
        # Animaux d'élevage : un point « Accueil d'animaux » posé sur la carte des plans devient
        # un lieu d'accueil validé (core/elevage.py).
        from . import elevage
        from .models import PointOperationnel
        post_save.connect(elevage.point_accueil_enregistre, sender=PointOperationnel, dispatch_uid="elevage_point_accueil")
        # La demande de l'habitant suit le statut de son dossier (31/12/2026).
        from . import suivi_demandeur
        from .models import Dossier as DossierSuivi
        post_save.connect(suivi_demandeur.dossier_enregistre, sender=DossierSuivi, dispatch_uid="statut_de_la_demande")
        from .models import (
            AlerteMeshSOS, CanalMeshCore, CanalMeshtastic, DeclarationSecurite, Dossier,
            DossierCommentaire, DossierHistorique, MessageCanalMeshCore, MessageCanalMeshtastic,
            MessageMeshLog, MessageMeshtasticLog, Mission,
            DepotStock, ArticleStock, MouvementStock,
            ConstatTerrain, Habitation, HabitationCommentaire, HabitationHistorique, TypeBien,
            MarqueurTerrain, CandidatureAssociation, BesoinDossier, ReservationStock,
        )

        # L'ordre de cette liste n'a aucune importance : les événements sont rejoués chez le
        # central dans l'ordre de CRÉATION des objets (`order_by("cree_le")`), pas dans celui des
        # signaux.
        for modele in (
            Dossier, DossierCommentaire, DossierHistorique, DeclarationSecurite, Mission,
            MessageMeshLog, CanalMeshCore, CanalMeshtastic, MessageCanalMeshCore,
            MessageMeshtasticLog, MessageCanalMeshtastic, AlerteMeshSOS,
            DepotStock, ArticleStock, MouvementStock,
            TypeBien, Habitation, HabitationHistorique, HabitationCommentaire, ConstatTerrain,
            MarqueurTerrain, CandidatureAssociation, BesoinDossier,
        ):
            post_save.connect(sync_outbox.enregistrer_evenement, sender=modele, dispatch_uid=f"sync_outbox_{modele.__name__}")
        for modele in (Dossier, Mission, Habitation, MarqueurTerrain):
            pre_save.connect(sync_outbox.capturer_version_avant_ecriture, sender=modele, dispatch_uid=f"sync_outbox_pre_{modele.__name__}")

        # Besoins de moyens (01/01/2027) : du stock arrive ou se libère, un dossier se clôt.
        from . import besoins_moyens
        post_save.connect(besoins_moyens.mouvement_enregistre, sender=MouvementStock, dispatch_uid="besoins_mouvement")
        post_save.connect(besoins_moyens.reservation_enregistree, sender=ReservationStock, dispatch_uid="besoins_reservation")
        post_save.connect(besoins_moyens.dossier_enregistre, sender=Dossier, dispatch_uid="besoins_dossier")

        # Signalement du public → marqueur de sa crise, sur les cartes et par radio (26/11/2026).
        from .models import Information
        from .marqueurs_terrain import signalement_enregistre
        post_save.connect(signalement_enregistre, sender=Information, dispatch_uid="marqueur_du_signalement")

        # Salons Matrix d'office (16/11/2026) : une mission reçoit son salon dès qu'une équipe
        # lui est affectée, une institution les siens à son premier rattachement (les équipes
        # ont déjà les leurs à la création, voir matrix.provisionner_salons_equipe). Voir
        # core/salons_matrix.py. Pas sur un satellite : le pont Matrix tourne au central, et la
        # mission y arrive par la synchronisation, où le même signal crée son salon.
        from .instance import sur_satellite

        if not sur_satellite():
            from django.db.models.signals import m2m_changed

            # Référentiel d'adresses (20/11/2026, core/referentiel_adresses.py) : une institution
            # communale ou intercommunale, une crise ouverte ou une commune ajoutée à sa zone
            # chargent leurs adresses. Pas sur un satellite : il les reçoit du central.
            from . import referentiel_adresses
            from .models import Crisis

            post_save.connect(referentiel_adresses.institution_enregistree, sender=Institution,
                              dispatch_uid="referentiel_adresses_institution")
            post_save.connect(referentiel_adresses.crise_enregistree, sender=Crisis,
                              dispatch_uid="referentiel_adresses_crise")

            # Indicatif et canal radio par défaut de chaque équipe (25/11/2026,
            # core/radio_equipe.py). Au central seulement : les équipes y naissent.
            from . import radio_equipe
            from .models import Team

            post_save.connect(radio_equipe.equipe_enregistree, sender=Team, dispatch_uid="radio_equipe_defaut")

            # Notifications de l'administration poussées vers les appareils abonnés (poste de
            # pilotage installé sur iPad, DOSSIER-PWA-INTERVENANTS.md).
            from . import notifications_application
            from .models import Notification

            post_save.connect(notifications_application.notification_site_creee, sender=Notification,
                              dispatch_uid="poussee_notification_site")

            # Crise sur la commune d'une manifestation (26/11/2026, core/partage_manifestation.py).
            from . import partage_manifestation
            post_save.connect(partage_manifestation.crise_enregistree, sender=Crisis,
                              dispatch_uid="partage_manifestation_crise")

            from . import salons_matrix
            from .models import ContactInstitution

            m2m_changed.connect(salons_matrix.equipes_de_mission_modifiees, sender=Mission.equipes.through,
                                dispatch_uid="salons_matrix_mission_equipes")
            post_save.connect(salons_matrix.rattachement_enregistre, sender=ContactInstitution,
                              dispatch_uid="salons_matrix_rattachement")

        # Une ligne supprimée emporte son fichier (23/12/2026, core/fichiers_orphelins.py).
        from . import fichiers_orphelins
        fichiers_orphelins.brancher()

        # La sonnette (30/11/2026, core/sonnette.py) : prévenir les téléphones de ce qui les
        # concerne, au lieu d'une relève complète chaque minute.
        from . import sonnette
        sonnette.brancher()
