export enum UserRole {
  ADMIN       = 'ADMIN',
  LOCAL_AUTH  = 'AUT_LOCALE',
  RESCUE      = 'SECOURS',
  SIMPLE_USER = 'UTIL_SIMPLE',
  REGULATEUR  = 'REGULATEUR'
}

/** Niveaux d'accès radio — miroir de `NiveauAccesRadio` (backend/core/models.py).
 * `OPERATEUR` est le droit intermédiaire : lecture de tout le réseau, simulations, et
 * administration de SES propres nœuds seulement. */
export type NiveauAccesRadio = 'AUCUN' | 'OPERATEUR' | 'ADMINISTRATEUR';

// Retourné par l'API en lecture
export interface User {
  id: string;                           // UUID (read-only, auto-généré)
  username: string;                     // AbstractUser
  email: string;
  first_name: string;                   // AbstractUser
  last_name: string;                    // AbstractUser
  phone_number: string | null;
  postal_code: string | null;
  photo_url: string | null;             // URL de prévisualisation contrôlée (/api/users/{id}/preview/) — jamais un chemin /media/ direct
  type: UserRole;
  institution_nom?: string | null;      // Nom de l'institution active de l'utilisateur (lecture seule)
  institution_id?: string | null;       // UUID de l'institution active de l'utilisateur (lecture seule)
  institution_type_code?: string | null; // Code type (MAIRIE/EPCI/SDIS/...) de l'institution active — voir AuthService.isAutoriteLocaleCommunale
  institution_departement_code?: string | null; // Département (ou territoire, « 988 ») de l'institution active (19/12/2026)

  needs_institution_setup?: boolean;    // Compte Autorité locale activé mais pas encore rattaché à une institution
  souhaite_rejoindre_reserve?: boolean; // Case cochée à l'inscription (voir register.component) — institutions marque blanche avec reserve_active
  reserve_verifiee?: boolean;           // Lecture seule — bascule via UserViewSet.verifier_reserve (responsable de la réserve), jamais par l'utilisateur lui-même
  reserve_a_verifier?: boolean;         // = souhaite_rejoindre_reserve && !reserve_verifiee (calculé côté backend) — pilote la bannière
  acces_registre_vulnerables?: boolean; // Calculé côté backend (RCSC/RESPONSABLE pour une mairie, délégation active sinon) — pilote le menu/garde du registre des personnes vulnérables, jamais recalculé côté client
  // Calcule cote backend (administrateur, compte rattache a une AASC, ou membre du bureau
  // d'une AASC meme rattache ailleurs) -- pilote le menu et la garde de « Membres
  // association ». Une institution non associative ne doit pas voir cette page.
  acces_membres_association?: boolean;
  /** Au bureau d'une association active : ouvre l'administration (Membres, Mobilisations)
   * même à un compte simple (16/12/2026). */
  bureau_association?: boolean;
  /** AASC absente de l'annuaire : fiche à remplir, en attente, ou refusée (14/12/2026). */
  association_a_declarer?: { nom: string; statut: 'A_DECLARER' | 'EN_ATTENTE' | 'REFUSEE'; motif?: string } | null;
  /** « Revue des droits » : administrateur, ou bureau / contact principal / responsable d'une institution. */
  acces_revue_droits?: boolean | null;
  /** Domaines fermés à ce compte parce que sa structure est à accès limité (backend/core/acces_limite.py). */
  acces_limite?: string[] | null;
  // Peut mener une campagne de disponibilite : bureau d'une association, agent ou elu d'une
  // collectivite, encadrant d'une equipe. Calcule cote serveur.
  acces_campagnes?: boolean;
  /** Parc radio : bureau, référent transmissions, ou institution (17/12/2026). */
  acces_parc_radio?: boolean;
  /** « Manifestations » (26/11/2026) : membre actif ou bureau d'une association. Calculé côté serveur. */
  acces_manifestations?: boolean;
  /** Organiser les manifestations et « Bénévolat » (valorisation, reçus) : bureau d'une association. */
  acces_benevolat?: boolean;
  /** Protection par code de sécurité. Complet pour soi ; `{ actif }` seulement quand un
   * administrateur regarde le compte d'un autre ; absent sinon. */
  second_facteur?: EtatSecondFacteur | { actif: boolean } | null;
  /** Collectivités dont ce compte doit accepter la nouvelle version de la convention. */
  conventions_a_renouveler?: { id: string; nom: string; version_acceptee: string | null }[];
  // Rattachement actif a une AASC -- pilote l'entree « Ma fiche de benevole ». Distinct de
  // acces_membres_association, qui dit qui ADMINISTRE des membres : un administrateur y est
  // vrai sans etre benevole de personne.
  est_benevole_association?: boolean;
  // Domaine radio. Calcule cote backend (noeud personnel actif, passerelle de l'institution,
  // ou droit accorde nominativement -- core/acces_radio.py) et renseigne pour le SEUL compte
  // de la requete : `undefined` sur les autres comptes d'une liste, ou le serializer ferait
  // quatre requetes par ligne. Pilote la visibilite des pages radio ; « Accueil radio » reste
  // visible sans ce droit, c'est elle qui permet de le demander.
  acces_radio?: boolean;
  niveau_acces_radio?: NiveauAccesRadio;
  ma_zone?: {
    niveau: string;
    nom: string | null;
    risques: { num_risque: string; libelle_risque_long: string }[];  // Aléas du territoire (API Géorisques) — voir Vue Ma Collectivité
    risques_date_maj: string | null;  // Date de dernière résolution des risques — voir bouton "Actualiser"
  } | null;  // Secteur effectif de l'institution (User.institution) — voir Vue Ma Collectivité
  demo_role: UserRole | null;           // Rôle en zone de démonstration — null = pas d'accès démo
  enabled: boolean;
  is_active?: boolean;                  // false = compte désactivé (politique de désactivation), lecture seule
  // M2M — listes d'UUID, non éditables directement
  validator?: string[];
  viewed_requests?: string[];
  viewed_informations?: string[];
  viewed_offers?: string[];
}

// Envoyé au backend pour la création / mise à jour du profil
export interface UserPayload {
  username?: string;
  email?: string;
  first_name?: string;
  last_name?: string;
  phone_number?: string;
  photo?: File;                         // Envoyé via FormData
  type?: UserRole;
  demo_role?: UserRole | null;
}

export type Environment = 'PROD' | 'DEMO';
/** Où en est la protection du compte par un code de sécurité (voir core/second_facteur.py). */
export interface EtatSecondFacteur {
  /** Faux sur un satellite : aucun code n'y est demandé. */
  applicable: boolean;
  actif: boolean;
  /** D'où vient le code : une application du téléphone, ou un e-mail envoyé à chaque connexion. */
  mode?: 'application' | 'email' | null;
  /** Le compte a des responsabilités : le code est obligatoire. */
  requis: boolean;
  /** Date limite d'activation (ISO), tant que le code est requis et pas encore actif. */
  date_limite: string | null;
  /** La date limite est passée : plus de session sans activation. */
  bloquant: boolean;
  codes_secours_restants: number;
  /** Faux pour un compte qui ne se connecte que par lien reçu par e-mail. */
  mot_de_passe_defini?: boolean;
}
