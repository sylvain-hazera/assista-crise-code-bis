/** Configuration du menu de l'administration : données pures, aucune logique.
 * Ajouter une page = ajouter une entrée ici (voir DOCUMENTATION.md, § 6.4). */

/** `permanent` : toujours visible en haut. Les autres valeurs sont les cadres repliables, groupés
 * par moment d'usage dans le cycle d'une crise. */
export type GroupeNavId = 'permanent' | 'mon-activite' | 'crise' | 'post-critique' | 'preparation' | 'association' | 'communications' | 'administration';

/** Qui voit l'entrée (les gardes de route protègent aussi l'URL) :
 * - `institutionnel` (défaut) : rôle effectif institutionnel ;
 * - `tous` : toujours visible ;
 * - `sysadmin` : les quatre rôles institutionnels en PROD (AuthService.isSysAdmin) ;
 * - `admin-plateforme` : l'administrateur de la plateforme seul (type réel ADMIN) ;
 * - `validation-comptes` : rôle effectif admin ou autorité locale ;
 * - `autorite-locale` : collectivités territoriales (isAutoriteLocaleCommunale) ;
 * - `registre-vulnerables` : champ serveur `acces_registre_vulnerables` ;
 * - `membres-association` : champ serveur `acces_membres_association` ;
 * - `revue-droits` : champ serveur `acces_revue_droits` (bureau, contact principal, responsable) ;
 * - `campagnes` : champ serveur `acces_campagnes` (qui peut mener une campagne) ;
 * - `manifestations` : champ serveur `acces_manifestations` (membre ou bureau d'une association) ;
 * - `institutionnel-ou-bureau` : rôle effectif institutionnel, ou bureau d'une association ;
 * - `benevolat` : champ serveur `acces_benevolat` (bureau d'une association) ;
 * - `hors-metropole` : structure ou instance d'un territoire d'outre-mer (collectivités le
 *   19/12/2026, départements d'outre-mer le 21/12), ou administrateur de la plateforme ;
 * - `radio` : champ serveur `acces_radio` (nœud personnel, passerelle de l'institution, ou
 *   droit accordé — voir backend/core/acces_radio.py). L'entrée « Accueil radio » reste en
 *   `tous` : c'est elle qui explique ce qu'il faut et permet de le demander. */
export type VisibiliteNav =
  'institutionnel' | 'tous' | 'sysadmin' | 'admin-plateforme' | 'validation-comptes' | 'autorite-locale'
  | 'registre-vulnerables' | 'membres-association' | 'revue-droits' | 'campagnes' | 'radio'
  | 'manifestations' | 'benevolat' | 'institutionnel-ou-bureau' | 'parc-radio' | 'hors-metropole'
  | 'alertes-automatiques';

/** Second niveau de replis, à l'intérieur d'un cadre. N'existe que là où un même cadre
 * contient deux familles d'écrans qui ne se mélangent jamais : MeshCore et Meshtastic sont
 * deux protocoles radio distincts, avec leurs propres companions et leurs propres canaux, et
 * les sept entrées à plat se lisaient comme une liste de doublons. */
export type SousGroupeNavId =
  | 'crise-comprendre' | 'crise-alerter' | 'crise-recevoir' | 'crise-agir' | 'crise-suivre'
  | 'prep-connaitre' | 'prep-organiser' | 'prep-moyens' | 'prep-entrainer'
  | 'meshcore' | 'meshtastic';

/** Les compteurs que le serveur sert au menu (GET /api/compteurs-menu/). */
export type CompteurNav = 'signalements' | 'messages_a_relire' | 'demandes_mobilisation';

export interface NavItem {
  icon: string;
  label: string;
  route: string;
  groupe: GroupeNavId;
  /** Absent = entrée affichée directement dans le cadre, avant les sous-cadres. */
  sousGroupe?: SousGroupeNavId;
  /** Pour une association (16/12/2026) : l'entrée se range dans « Mon association », là où
   * le bureau la cherche, au lieu de son cadre habituel. Une seule entrée, une seule route. */
  rangeeAssociation?: boolean;
  /** Son nom quand elle est rangée dans « Mon association » (« Fiche de l'association »). */
  libelleAssociation?: string;
  /** Visible aussi dans « Mon association » pour qui y a accès sans être côté association
   * (l'administrateur, 17/12/2026) : l'entrée reste alors à sa place habituelle ET là. */
  aussiAssociation?: boolean;
  visibilite?: VisibiliteNav;
  /** Pastille : le nombre de choses qui attendent sur cette page. */
  compteur?: CompteurNav;
  /** Écran de spécialiste (04/12/2026) : mêmes droits, mais absent du menu (sauf pour
   * l'administrateur de la plateforme) ; on l'ouvre depuis le sommaire de l'Accueil radio. */
  avance?: boolean;
}

export interface SousGroupeNav {
  id: SousGroupeNavId;
  /** Cadre parent : un sous-cadre n'existe jamais seul. */
  groupe: Exclude<GroupeNavId, 'permanent'>;
  label: string;
  icon: string;
  /** Déplié tant que l'utilisateur ne l'a pas replié : les étapes d'une crise se lisent d'un
   * coup d'œil. Les protocoles radio, eux, restent repliés. */
  ouvertParDefaut?: boolean;
}

export interface GroupeNav {
  id: Exclude<GroupeNavId, 'permanent'>;
  label: string;
  icon: string;
}

/** Ordre d'affichage des cadres repliables (revue du menu du 19/11/2026, appliquée telle
 * quelle à la demande de Sylvain). Hors crise ouverte, le menu met « Préparer » devant
 * « Crise en cours » (voir AdminSidebarComponent.groupesNav) ; cet ordre-ci est celui d'une
 * crise en cours. */
export const GROUPES_NAV: GroupeNav[] = [
  { id: 'mon-activite', label: 'Mon activité', icon: 'person' },
  { id: 'crise', label: 'Crise en cours', icon: 'emergency' },
  { id: 'post-critique', label: 'Après la crise', icon: 'history' },
  { id: 'preparation', label: 'Préparer', icon: 'event_available' },
  // Cadre propre à la vie associative (11/11/2026). Il disparaît pour une mairie : toutes ses
  // entrées portent `membres-association`, et un cadre sans entrée visible n'est pas affiché.
  { id: 'association', label: 'Mon association', icon: 'diversity_3' },
  { id: 'communications', label: 'Radio', icon: 'settings_input_antenna' },
  { id: 'administration', label: 'Administration', icon: 'admin_panel_settings' },
];

/** Ordre d'affichage des sous-cadres, à l'intérieur de leur cadre. « Crise en cours » suit le
 * geste réel : comprendre, alerter, recevoir, agir, suivre. « Préparer » suit le plan
 * communal de sauvegarde : connaître, s'organiser, les moyens, s'entraîner. */
export const SOUS_GROUPES_NAV: SousGroupeNav[] = [
  { id: 'crise-comprendre', groupe: 'crise', label: 'Comprendre', icon: 'insights', ouvertParDefaut: true },
  { id: 'crise-alerter', groupe: 'crise', label: 'Alerter', icon: 'campaign', ouvertParDefaut: true },
  { id: 'crise-recevoir', groupe: 'crise', label: 'Recevoir', icon: 'call_received', ouvertParDefaut: true },
  { id: 'crise-agir', groupe: 'crise', label: 'Agir', icon: 'bolt', ouvertParDefaut: true },
  { id: 'crise-suivre', groupe: 'crise', label: 'Suivre', icon: 'track_changes', ouvertParDefaut: true },
  { id: 'prep-connaitre', groupe: 'preparation', label: 'Connaître', icon: 'travel_explore', ouvertParDefaut: true },
  { id: 'prep-organiser', groupe: 'preparation', label: "S'organiser", icon: 'account_tree', ouvertParDefaut: true },
  { id: 'prep-moyens', groupe: 'preparation', label: 'Moyens', icon: 'inventory', ouvertParDefaut: true },
  { id: 'prep-entrainer', groupe: 'preparation', label: "S'entraîner", icon: 'sports_score', ouvertParDefaut: true },
  { id: 'meshcore', groupe: 'communications', label: 'MeshCore', icon: 'hub' },
  { id: 'meshtastic', groupe: 'communications', label: 'Meshtastic', icon: 'lan' },
];

export const NAV_ITEMS: NavItem[] = [
  // ── En haut, toujours visibles : les quatre piliers ──────────────────
  { icon: 'home', label: 'Accueil', route: '/admin/dashboard', groupe: 'permanent' },
  // Page à 3 panneaux pensée comme l'outil quotidien d'une cellule de crise.
  { icon: 'dashboard_customize', label: 'Cellule de crise', route: '/admin/cellule-crise', groupe: 'permanent' },
  { icon: 'map', label: 'Carte', route: '/admin/carte', groupe: 'permanent' },
  // Le journal de bord de la crise. Réservé aux comptes système (droit inchangé).
  { icon: 'fact_check', label: 'Main courante', route: '/admin/main-courante', groupe: 'permanent', visibilite: 'sysadmin' },

  // ── Mon activité : ce qui me concerne, moi ───────────────────────────
  // Route publique : un chef d'équipe peut être un simple citoyen.
  { icon: 'checklist', label: 'Mes interventions', route: '/mes-interventions', groupe: 'mon-activite', visibilite: 'tous' },
  // « Je pars », « je rentre » (backend/core/engagements_personnels.py). Un bénévole
  // d'association est un compte ordinaire.
  { icon: 'schedule', label: "Mon relevé d'heures", route: '/mon-releve', groupe: 'mon-activite', visibilite: 'tous' },
  // Visible même sans équipe : la page explique ce qu'il faut pour qu'elle se remplisse.
  { icon: 'bed', label: 'Hébergement', route: '/hebergement', groupe: 'mon-activite', visibilite: 'tous' },

  // ── Crise en cours › Comprendre ──────────────────────────────────────
  { icon: 'local_fire_department', label: 'Crises', route: '/admin/crises', groupe: 'crise', sousGroupe: 'crise-comprendre' },
  // Secteurs, routes barrées et moyens engagés sur une carte partagée (core/sitac.py).
  { icon: 'draw', label: 'SITAC', route: '/admin/sitac', groupe: 'crise', sousGroupe: 'crise-comprendre' },
  // Vigilance, routes, carburant : relevés par le serveur (core/sources_ouvertes.py).
  { icon: 'radar', label: 'Veille du territoire', route: '/admin/veille', groupe: 'crise', sousGroupe: 'crise-comprendre' },
  // Seuils par phénomène naturel, et ce qui part quand ils sont franchis (core/alertes_naturelles.py).
  { icon: 'notifications_active', label: 'Alertes automatiques', route: '/admin/alertes-automatiques', groupe: 'crise', sousGroupe: 'crise-comprendre', visibilite: 'alertes-automatiques' },
  // Phases cycloniques et alertes tsunami déclarées par l'autorité de chaque territoire d'outre-mer.
  { icon: 'cyclone', label: 'Alertes du territoire', route: '/admin/alertes-territoire', groupe: 'crise', sousGroupe: 'crise-comprendre', visibilite: 'hors-metropole' },
  // Pluie observée, orages, foudre et prévisions sur une carte, avec leur retranscription.
  { icon: 'thunderstorm', label: 'Carte météo', route: '/admin/carte-meteo', groupe: 'crise', sousGroupe: 'crise-comprendre' },
  // Les chiffres de la crise, pour le point avec la préfecture (core/point_situation.py).
  { icon: 'summarize', label: 'Point de situation', route: '/admin/point-de-situation', groupe: 'crise', sousGroupe: 'crise-comprendre' },
  { icon: 'visibility', label: 'Supervision PC Crise', route: '/admin/supervision-pc-crise', groupe: 'crise', sousGroupe: 'crise-comprendre' },

  // ── Crise en cours › Alerter ─────────────────────────────────────────
  { icon: 'notification_important', label: 'Alerter les habitants', route: '/admin/alerte-habitants', groupe: 'crise', sousGroupe: 'crise-alerter' },
  // Messages retenus avant envoi (core/brouillons_envoi.py) : ici, et non plus en
  // Administration, parce que ce sont des envois de la crise qui attendent qu'on les relise.
  { icon: 'drafts', label: 'Messages à relire', route: '/admin/messages-a-relire', groupe: 'crise', sousGroupe: 'crise-alerter', compteur: 'messages_a_relire' },

  // ── Crise en cours › Recevoir ────────────────────────────────────────
  // Une fiche par appel reçu au standard de la mairie (core/standard_crise.py) : le premier
  // écran dont on a besoin quand le téléphone sonne.
  { icon: 'support_agent', label: 'Standard de crise', route: '/admin/standard-crise', groupe: 'crise', sousGroupe: 'crise-recevoir' },
  { icon: 'flag', label: 'Signalements', route: '/admin/signalements', groupe: 'crise', sousGroupe: 'crise-recevoir', compteur: 'signalements' },
  { icon: 'search', label: 'Recherches de personnes', route: '/admin/recherches-personnes', groupe: 'crise', sousGroupe: 'crise-recevoir' },
  // Les personnes qui se déclarent en sécurité (« Sécurité » se lisait comme des réglages).
  { icon: 'verified_user', label: 'Personnes en sécurité', route: '/admin/declarations-securite', groupe: 'crise', sousGroupe: 'crise-recevoir' },

  // ── Crise en cours › Agir ────────────────────────────────────────────
  // Démarrer/clôturer une mission (Team.mission_active), condition du suivi de position MeshCore.
  { icon: 'directions_run', label: 'Missions', route: '/admin/missions', groupe: 'crise', sousGroupe: 'crise-agir' },
  { icon: 'campaign', label: 'Demandes de mobilisation', route: '/admin/demandes-mobilisation', groupe: 'crise', sousGroupe: 'crise-agir', compteur: 'demandes_mobilisation' },
  { icon: 'assignment', label: 'Affectations', route: '/admin/affectations', groupe: 'crise', sousGroupe: 'crise-agir' },
  // Qui tient quel créneau, jour par jour (le tour de garde, pas l'appartenance).
  { icon: 'calendar_month', label: 'Planning des équipes', route: '/admin/planning-equipes', groupe: 'crise', sousGroupe: 'crise-agir' },
  { icon: 'groups', label: 'Ressources mobilisées', route: '/admin/ressources-mobilisees', groupe: 'crise', sousGroupe: 'crise-agir' },
  // Ce que les collectivités autour de la crise prêtent ou donnent sur Platexco (06/12/2026).
  { icon: 'agriculture', label: 'Matériel des voisins', route: '/admin/materiel-voisins', groupe: 'crise', sousGroupe: 'crise-agir' },
  { icon: 'home_work', label: 'Centres', route: '/admin/centres', groupe: 'crise', sousGroupe: 'crise-agir' },
  // Questionnaires remplis sur place, même sans réseau (core/formulaires_terrain.py).
  { icon: 'edit_note', label: 'Formulaires de terrain', route: '/admin/formulaires-terrain', groupe: 'crise', sousGroupe: 'crise-agir' },

  // ── Crise en cours › Suivre ──────────────────────────────────────────
  { icon: 'folder', label: 'Dossiers', route: '/admin/dossiers', groupe: 'crise', sousGroupe: 'crise-suivre' },

  // ── Après la crise ───────────────────────────────────────────────────
  // Qui a été relogé, où, jusqu'à quand, et ce qui tient.
  { icon: 'family_restroom', label: 'Relogement des familles', route: '/admin/relogement-familles', groupe: 'post-critique' },
  // Le relogement des intervenants dure au-delà de la phase aiguë.
  { icon: 'night_shelter', label: 'Logement intervenants', route: '/admin/logement-intervenants', groupe: 'post-critique' },
  // « Résultats » retiré du menu le 18/11/2026 : la page n'a jamais été écrite.
  // Route publique ; les actions de gestion sont contrôlées côté backend (Habitation.peut_gerer).
  { icon: 'home_repair_service', label: 'Référencement des dégâts', route: '/referencement-degats', groupe: 'post-critique' },
  { icon: 'directions_car', label: 'Biens sinistrés', route: '/admin/biens-sinistres', groupe: 'post-critique' },
  // Besoins des foyers sinistrés, à la pièce près (core/appels_dons.py).
  { icon: 'volunteer_activism', label: 'Appels aux dons', route: '/admin/appels-dons', groupe: 'post-critique' },

  // ── Préparer ─────────────────────────────────────────────────────────
  // Dans l'ordre du plan communal de sauvegarde (16/11/2026 : « chaque paragraphe du PCS doit
  // avoir son menu ») : le plan et son document d'abord, puis les quatre temps.
  // Le minimum pour une première nuit de crise, en huit étapes (core/demarrage_pcs.py).
  { icon: 'rocket_launch', label: 'Démarrer mon plan', route: '/admin/demarrer-mon-plan', groupe: 'preparation', visibilite: 'autorite-locale' },
  { icon: 'policy', label: 'Mon plan de sauvegarde', route: '/admin/plans', groupe: 'preparation' },
  // Vue filtrée sur la commune de l'institution, hors crise.
  { icon: 'location_city', label: 'Vue ma collectivité', route: '/admin/vue-mairie', groupe: 'preparation' },

  // Préparer › Connaître
  { icon: 'warning_amber', label: 'Risques de la commune', route: '/admin/pcs-risques', groupe: 'preparation', sousGroupe: 'prep-connaitre' },
  { icon: 'flood', label: 'Enjeux exposés', route: '/admin/pcs-enjeux-exposes', groupe: 'preparation', sousGroupe: 'prep-connaitre' },
  { icon: 'domain', label: 'Sites sensibles', route: '/admin/sites-sensibles', groupe: 'preparation', sousGroupe: 'prep-connaitre' },
  // Points d'eau incendie (24/11/2026) : signalements terrain validés par la commune, base SDIS, OSM.
  { icon: 'fire_hydrant_alt', label: "Points d'eau incendie", route: '/admin/points-eau', groupe: 'preparation', sousGroupe: 'prep-connaitre' },
  // Troupeaux déclarés, lieux d'accueil ; en crise, ordres d'évacuation et transferts (onglet
  // « Pilotage de crise » de la même page : une seule entrée, les icônes du menu sont uniques).
  { icon: 'pets', label: 'Animaux', route: '/admin/animaux-elevage', groupe: 'preparation', sousGroupe: 'prep-connaitre' },
  { icon: 'accessible', label: 'Personnes vulnérables', route: '/admin/personnes-vulnerables', groupe: 'preparation', sousGroupe: 'prep-connaitre', visibilite: 'registre-vulnerables' },
  // Ce que les associations organisent sur la commune, et ce qu'elle leur partage (core/partage_manifestation.py).
  { icon: 'festival', label: 'Manifestations sur ma commune', route: '/admin/manifestations-commune', groupe: 'preparation', sousGroupe: 'prep-organiser', visibilite: 'autorite-locale' },
  { icon: 'verified', label: 'Habilitations registre', route: '/admin/habilitations-registre', groupe: 'preparation', sousGroupe: 'prep-connaitre', visibilite: 'autorite-locale' },
  { icon: 'border_outer', label: 'Zones', route: '/admin/zones', groupe: 'preparation', sousGroupe: 'prep-connaitre', visibilite: 'autorite-locale' },
  { icon: 'layers', label: 'Couches cartographiques', route: '/admin/couches-carto', groupe: 'preparation', sousGroupe: 'prep-connaitre' },
  { icon: 'water_drop', label: 'Simulation inondation', route: '/admin/simulation-inondation', groupe: 'preparation', sousGroupe: 'prep-connaitre', visibilite: 'autorite-locale' },

  // Préparer › S'organiser
  { icon: 'account_tree', label: 'Poste de commandement', route: '/admin/pcs-organisation', groupe: 'preparation', sousGroupe: 'prep-organiser' },
  { icon: 'menu_book', label: 'Fiches réflexes et conseils', route: '/admin/pcs-fiches', groupe: 'preparation', sousGroupe: 'prep-organiser' },
  { icon: 'contact_phone', label: 'Annuaire de crise', route: '/admin/pcs-annuaire', groupe: 'preparation', sousGroupe: 'prep-organiser' },
  // SDIS, préfecture, gendarmerie… : adresses prévenues des pré-alertes et activations de PCS des
  // communes du secteur (05/12/2026, backend/core/diffusion_pcs.py).
  { icon: 'crisis_alert', label: 'Activations de PCS', route: '/admin/activations-pcs', groupe: 'preparation', sousGroupe: 'prep-organiser' },
  // Astreinte de la commune (guide PCS 2024 fiche 13), 29/11/2026.
  { icon: 'phone_callback', label: 'Astreinte', route: '/admin/pcs-astreinte', groupe: 'preparation', sousGroupe: 'prep-organiser' },
  { icon: 'workspaces', label: 'Équipes', route: '/admin/equipes', groupe: 'preparation', sousGroupe: 'prep-organiser' },
  { icon: 'category', label: 'Compétences', route: '/admin/competences', groupe: 'preparation', sousGroupe: 'prep-organiser' },
  // Plan de canaux des talkies PMR446 et de la CB (13/12/2026, core/phonie.py).
  { icon: 'record_voice_over', label: 'Canaux phonie (talkies, CB)', route: '/admin/plan-phonie', groupe: 'preparation', sousGroupe: 'prep-organiser' },
  { icon: 'event_repeat', label: 'Campagnes de disponibilité', route: '/admin/campagnes-disponibilite', groupe: 'preparation', sousGroupe: 'prep-organiser', visibilite: 'campagnes', rangeeAssociation: true },

  // Préparer › Moyens
  { icon: 'speaker_phone', label: 'Alerte de la population', route: '/admin/pcs-alerte', groupe: 'preparation', sousGroupe: 'prep-moyens' },
  // Stock permanent de l'institution (core/stocks.py).
  // Ouvert aussi au bureau d'une association (16/12/2026) : son matériel, ses radios, ses bouteilles.
  { icon: 'warehouse', label: 'Stocks', route: '/admin/stocks', groupe: 'preparation', sousGroupe: 'prep-moyens', visibilite: 'institutionnel-ou-bureau', rangeeAssociation: true, aussiAssociation: true },
  // Catalogues : ramenés près des stocks (ils étaient en Administration).
  { icon: 'radio', label: 'Parc radio', route: '/admin/parc-radio', groupe: 'preparation', sousGroupe: 'prep-moyens', visibilite: 'parc-radio', rangeeAssociation: true, aussiAssociation: true },
  { icon: 'inventory_2', label: 'Matériel', route: '/admin/materiel', groupe: 'preparation', sousGroupe: 'prep-moyens' },
  { icon: 'playlist_add_check', label: 'Besoins', route: '/admin/besoins', groupe: 'preparation', sousGroupe: 'prep-moyens' },

  // Préparer › S'entraîner
  { icon: 'sports_score', label: 'Exercices', route: '/admin/pcs-exercices', groupe: 'preparation', sousGroupe: 'prep-entrainer' },

  // ── Mon association ──────────────────────────────────────────────────
  { icon: 'badge', label: 'Membres', route: '/admin/membres-association', groupe: 'association', visibilite: 'membres-association' },
  // Se mobiliser sur une crise (15/12/2026) : appel aux membres, équipes, matériel du stock,
  // proposition, ordres de départ (core/mobilisations.py). Réservé au bureau, comme Membres.
  { icon: 'emoji_people', label: 'Mobilisations', route: '/admin/mobilisations', groupe: 'association', visibilite: 'membres-association' },
  // Dispositifs et véhicules (16/12/2026) : modèles de dispositif (postes × n, plage
  // d'ouverture), parc de véhicules avec équipage, et prévision « combien puis-je en armer ? ».
  { icon: 'local_shipping', label: 'Dispositifs et véhicules', route: '/admin/dispositifs', groupe: 'association', visibilite: 'membres-association' },
  // Manifestations de mes associations (core/manifestations.py, 26/11/2026) : le bureau les
  // déclare et les organise (postes, publication, pointage), les membres s'y inscrivent. Rangée
  // ici et non dans « Mon activité » (14/12/2026) : c'est là qu'une association la cherche.
  { icon: 'event', label: 'Manifestations', route: '/manifestations', groupe: 'association', visibilite: 'manifestations' },
  // Heures et kilomètres validés, valorisation, abandons de frais et reçus fiscaux (core/benevolat.py).
  { icon: 'savings', label: 'Bénévolat', route: '/benevolat', groupe: 'association', visibilite: 'benevolat' },
  // Rejoindre une association déjà inscrite (15/12/2026) : annuaire ou lien d'invitation, la
  // candidature part au bureau, qui est prévenu. Ouvert à tous : un agent de mairie peut aussi
  // être bénévole.
  { icon: 'person_add', label: 'Rejoindre une association', route: '/candidater-association', groupe: 'association', visibilite: 'tous' },

  // ── Communications / Radio ───────────────────────────────────────────
  // Menu court (04/12/2026, revue « débutant ») : l'essentiel ici ; tableau, diagnostic,
  // planification, administration à distance et canaux bruts sont sur l'Accueil radio
  // (sommaire), et restent au menu de l'administrateur de la plateforme.
  // « Accueil radio » est en `tous` : une institution sans radio doit pouvoir apprendre ce
  // qu'il lui faut et demander le droit. C'est aussi là que `radioGuard` renvoie.
  { icon: 'settings_input_antenna', label: 'Accueil radio', route: '/admin/radio', groupe: 'communications', visibilite: 'tous' },
  // Relais radio depuis un poste où l'on ne peut rien installer. Visible de tous, en tête de
  // la radio : on ne doit pas le chercher le jour où on en a besoin.
  { icon: 'usb', label: 'Devenir passerelle', route: '/devenir-passerelle', groupe: 'communications', visibilite: 'tous' },
  // APK « Pilotage » (01/12/2026) : application Android de la cellule de crise, passerelle radio
  // et mode dégradé hors connexion. Jamais publique : téléchargée ici seulement.
  { icon: 'tablet_android', label: 'Application Pilotage', route: '/admin/application-pilotage', groupe: 'communications', visibilite: 'institutionnel-ou-bureau', rangeeAssociation: true },
  { icon: 'phonelink_lock', label: 'Tablettes de pilotage', route: '/admin/tablettes-pilotage', groupe: 'communications', visibilite: 'institutionnel-ou-bureau', rangeeAssociation: true },
  // Plan d'emplacements des radios des membres (03/12/2026) : rôles et canaux de la structure.
  // Toute la carte du réseau radio (10/11/2026).
  { icon: 'travel_explore', label: 'Carte radio', route: '/admin/carte-radio', groupe: 'communications', visibilite: 'radio' },
  // Occupation du canal, trafic par type, nœuds, traceroutes d'une passerelle (19/11/2026).
  { icon: 'insights', label: 'Tableau radio', route: '/admin/tableau-radio', groupe: 'communications', visibilite: 'radio', avance: true },
  // Relais sourds, liaisons à sens unique (backend/core/analyse_liaisons.py).
  { icon: 'troubleshoot', label: 'Diagnostic radio', route: '/admin/diagnostic-radio', groupe: 'communications', visibilite: 'radio', avance: true },
  // Jusqu'où porte un site (backend/core/relief_radio.py).
  { icon: 'cell_tower', label: 'Planification radio', route: '/admin/couverture-radio', groupe: 'communications', visibilite: 'radio', avance: true },
  // Boîtiers déployés sur site (satellite/README.md) : une machine, pas un poste radio.
  // Catalogue des canaux où partent les alertes automatiques, et leurs passerelles (18/12/2026).
  { icon: 'podcasts', label: "Canaux d'alerte radio", route: '/admin/canaux-alerte-radio', groupe: 'communications', visibilite: 'admin-plateforme' },
  { icon: 'router', label: 'Satellites', route: '/admin/satellites', groupe: 'communications', visibilite: 'institutionnel-ou-bureau', rangeeAssociation: true },

  // Sous-cadre MeshCore
  { icon: 'smartphone', label: 'Passerelles MeshCore', route: '/admin/meshcore-companions', groupe: 'communications', sousGroupe: 'meshcore', visibilite: 'radio' },
  { icon: 'forum', label: 'Canaux MeshCore (test)', route: '/admin/meshcore-canaux', groupe: 'communications', sousGroupe: 'meshcore', visibilite: 'radio', avance: true },
  // Réclamer un répéteur, prouver qu'on le contrôle, puis l'administrer (TacheAdminMeshCore).
  { icon: 'settings_remote', label: 'Administration MeshCore', route: '/admin/meshcore-administration', groupe: 'communications', sousGroupe: 'meshcore', visibilite: 'radio' },
  // Brokers où des répéteurs observateurs republient ce qu'ils entendent (19/11/2026).
  { icon: 'hub', label: 'Brokers MQTT MeshCore', route: '/admin/brokers-meshcore', groupe: 'communications', sousGroupe: 'meshcore', visibilite: 'radio', avance: true },

  // Sous-cadre Meshtastic
  { icon: 'phone_android', label: 'Passerelles Meshtastic', route: '/admin/meshtastic-companions', groupe: 'communications', sousGroupe: 'meshtastic', visibilite: 'radio' },
  { icon: 'chat', label: 'Canaux Meshtastic (test)', route: '/admin/meshtastic-canaux', groupe: 'communications', sousGroupe: 'meshtastic', visibilite: 'radio', avance: true },
  // Lire et modifier la configuration d'un nœud par la radio (TacheAdminMeshtastic).
  { icon: 'tune', label: 'Administration Meshtastic', route: '/admin/meshtastic-administration', groupe: 'communications', sousGroupe: 'meshtastic', visibilite: 'radio', avance: true },

  // ── Administration : la plateforme et ses comptes ────────────────────
  // Ouvert à tout compte institutionnel : c'est là que le bureau d'une association configure
  // ses envois ; la CRÉATION est encadrée (core/creation_institution.py).
  // Le bureau d'une association, même en compte simple (16/12/2026), y tient la fiche de son
  // association : coordonnées, envois, ce qu'elle peut apporter.
  { icon: 'apartment', label: 'Institutions', route: '/admin/institutions', groupe: 'administration',
    visibilite: 'institutionnel-ou-bureau', rangeeAssociation: true, libelleAssociation: "Fiche de l'association" },
  // Inviter ses collègues, voir qui a activé son compte (31/12/2026).
  { icon: 'person_add_alt', label: 'Personnel', route: '/admin/personnel', groupe: 'administration' },
  // Qui est membre de quelle institution, par la personne.
  { icon: 'switch_account', label: 'Rattachements', route: '/admin/rattachements', groupe: 'administration' },
  { icon: 'rule', label: 'Revue des droits', route: '/admin/revue-droits', groupe: 'administration', visibilite: 'revue-droits' },
  // Ce qu'une association non agréée ou une entreprise peut faire, et ce qu'on lui a ouvert (22/12/2026).
  { icon: 'lock_open', label: 'Accès limité', route: '/admin/acces-limite', groupe: 'administration', visibilite: 'institutionnel-ou-bureau' },
  { icon: 'handshake', label: 'Délégations de gestion', route: '/admin/delegations-gestion', groupe: 'administration' },
  { icon: 'query_stats', label: 'Suivi du département', route: '/admin/suivi-departement', groupe: 'administration' },
  { icon: 'group', label: 'Utilisateurs', route: '/admin/utilisateurs', groupe: 'administration', visibilite: 'sysadmin' },
  // Comptes Secours en attente de validation (accountValidationGuard).
  { icon: 'how_to_reg', label: 'Validations de comptes', route: '/admin/validations-comptes', groupe: 'administration', visibilite: 'validation-comptes' },
  // Deux écrans d'exploitation de la plateforme (revue d'accès du 12/11/2026).
  { icon: 'sync_problem', label: 'Conflits de synchronisation', route: '/admin/conflits-synchronisation', groupe: 'administration', visibilite: 'sysadmin' },
  { icon: 'link', label: 'Correspondances', route: '/admin/correspondances', groupe: 'administration', visibilite: 'sysadmin' },
  // Tableaux Grafana ; le jeton n'est délivré qu'aux administrateurs (core/grafana.py).
  // Associations existantes qui demandent à rejoindre le réseau : vérifier les doublons, valider (core/adhesion_association.py).
  { icon: 'group_add', label: "Adhésions d'associations", route: '/admin/adhesions-associations', groupe: 'administration', visibilite: 'admin-plateforme' },
  // Fraîcheur des sources externes relevées par le serveur (core/sante_sources.py).
  { icon: 'sensors', label: 'Santé des sources', route: '/admin/sante-sources', groupe: 'administration', visibilite: 'admin-plateforme' },
  { icon: 'monitor_heart', label: 'Supervision technique', route: '/admin/monitoring', groupe: 'administration', visibilite: 'admin-plateforme' },
  // Un compte par passerelle radio du site (CompteMqtt).
  { icon: 'vpn_key', label: 'Comptes MQTT', route: '/admin/comptes-mqtt', groupe: 'administration', visibilite: 'admin-plateforme' },
];

/** Pour qui le menu met en avant ses pages essentielles (31/12/2026). */
export type ProfilNav = 'plateforme' | 'association' | 'commune' | 'service';

/** « Essentiel » : les quelques pages dont chacun a besoin d'abord, selon son rôle et selon qu'une
 * crise est ouverte. Ce sont des raccourcis : chaque page garde sa place dans son cadre, et une
 * page à laquelle le compte n'a pas droit n'y paraît pas. Six au plus.
 * Uniquement le métier, la gestion de crise et sa préparation (Sylvain, 02/01/2027) : comptes,
 * institutions et supervision technique restent dans « Administration », même pour un administrateur. */
export const ESSENTIELS_NAV: Record<ProfilNav, { crise: string[]; horsCrise: string[] }> = {
  commune: {
    crise: ['/admin/standard-crise', '/admin/signalements', '/admin/alerte-habitants', '/admin/dossiers',
            '/admin/centres', '/admin/point-de-situation'],
    horsCrise: ['/admin/demarrer-mon-plan', '/admin/plans', '/admin/pcs-annuaire', '/admin/pcs-astreinte',
                '/admin/personnes-vulnerables', '/admin/veille'],
  },
  service: {
    crise: ['/admin/crises', '/admin/point-de-situation', '/admin/activations-pcs', '/admin/signalements',
            '/admin/demandes-mobilisation', '/admin/dossiers'],
    horsCrise: ['/admin/veille', '/admin/crises', '/admin/activations-pcs', '/admin/pcs-annuaire',
                '/admin/suivi-departement', '/admin/equipes'],
  },
  association: {
    crise: ['/admin/mobilisations', '/mes-interventions', '/admin/membres-association', '/admin/dispositifs',
            '/admin/stocks', '/mon-releve'],
    horsCrise: ['/admin/membres-association', '/manifestations', '/admin/dispositifs', '/admin/stocks',
                '/admin/campagnes-disponibilite', '/mon-releve'],
  },
  plateforme: {
    crise: ['/admin/crises', '/admin/signalements', '/admin/dossiers', '/admin/sitac',
            '/admin/alerte-habitants', '/admin/point-de-situation'],
    horsCrise: ['/admin/veille', '/admin/crises', '/admin/plans', '/admin/pcs-annuaire',
                '/admin/pcs-astreinte', '/admin/equipes'],
  },
};
