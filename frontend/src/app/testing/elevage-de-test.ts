import { AccueilAnimaux, FraicheurAccueil, LivraisonAnimaux, LotAnimaux, MaintenuSynthese, SuiviAnimaux, TransfertAnimaux } from '../services/elevage.service';

/** Des animaux d'élevage de test (12/12/2026), partagés par les specs de l'administration, du
 * compte, du pilotage et du terrain. */

export const lotDeTest = (champs: Partial<LotAnimaux> = {}): LotAnimaux => ({
  id: 'l1', espece: 'EQUIDES', espece_libelle: 'Équidés (chevaux, poneys, ânes)', categorie_animaux: 'EQUIDES',
  nombre_tetes: 6, nom: 'Juments du haut', precisions: '', latitude: 45.44, longitude: 4.38, parcelle: null,
  lieu_dit: 'Le Pilat', commune_code: '42218', detenteur_nom: 'Paul Martin', detenteur_telephone: '0611223344',
  detenteur_email: '', second_contact: '', identifiants: '', autonomie: 'AIDE_TOTALE', autonomie_libelle: 'Aide totale',
  moyens_propres: '', destination_prevue: '', eau_litres_jour: null, nourriture_kg_jour: null, etat: 'EN_PLACE',
  etat_libelle: 'En place', crise: null, tetes_mortes: 0, tetes_perdues: 0, mise_a_l_abri: '', declare_par: 'MAIRIE',
  institution: 'i1', date_creation: '2026-12-01T08:00:00Z', date_maj: '2026-12-01T08:00:00Z',
  date_verification: '2026-12-01', actif: true,
  effectifs: { total: 6, sur_place: 6, en_route: 0, accueillis: 0, revenus: 0, morts: 0, perdus: 0, ecart: 0 },
  besoins: { tetes: 6, eau_litres_jour: 300, nourriture_kg_jour: 72, estime: true },
  ordre_en_cours: null, est_a_moi: false, ...champs,
});

export const accueilDeTest = (champs: Partial<AccueilAnimaux> = {}): AccueilAnimaux => ({
  id: 'a1', nom: 'Pré du Bessat', type_accueil: 'PRE', type_libelle: 'Pré', latitude: 45.37, longitude: 4.51, adresse: '',
  commune_code: '42017', capacites: { EQUIDES: 10 }, surface_ha: 3, eau_sur_place: true, cloture: true, abri: false,
  contact_nom: 'Anne', contact_telephone: '0600000000', commentaire: '', crise: null, institution: 'i1', valide: true,
  valide_le: '2026-12-01T08:00:00Z', actif: true, date_creation: '2026-12-01T08:00:00Z',
  occupation: { presents: {}, places_libres: { EQUIDES: 10 }, melanges: [] }, ...champs,
});

/** La fraîcheur d'un accueil suivi, en saison des feux (relance tous les 15 jours). */
export const fraicheurDeTest = (champs: Partial<FraicheurAccueil> = {}): FraicheurAccueil => ({
  suivi: true, confirme_le: '2026-12-01T08:00:00Z', jours: 11, periode_j: 15, saison_des_feux: true,
  a_confirmer: false, a_mettre_a_jour: false, ...champs,
});

export const transfertDeTest = (champs: Partial<TransfertAnimaux> = {}): TransfertAnimaux => ({
  id: 't1', lot: 'l1', lot_resume: { id: 'l1', espece: 'EQUIDES', espece_libelle: 'Équidés', nombre_tetes: 6, nom: 'Juments du haut',
    lieu_dit: 'Le Pilat', latitude: 45.44, longitude: 4.38, detenteur_nom: 'Paul Martin', detenteur_telephone: '0611223344' },
  crise: 'c1', sens: 'ALLER', sens_libelle: 'Aller', tetes_prevues: 6, tetes_chargees: null, tetes_arrivees: null, ecart: null,
  identifiants: '', accueil: 'a1', accueil_nom: 'Pré du Bessat', destination_libre: '', offre_transport: null, equipe: 'e1',
  equipe_nom: 'RCSC', par_detenteur: false, conducteur: '', vehicule: 'Van', statut: 'PREVU', statut_libelle: 'Prévu',
  charge_le: null, remis_par: '', arrive_le: null, recu_par: '', commentaire: '', date_creation: '2026-12-12T08:00:00Z',
  ...champs,
});

export const livraisonDeTest = (champs: Partial<LivraisonAnimaux> = {}): LivraisonAnimaux => ({
  id: 'r1', lot: 'l1', lot_resume: { id: 'l1', espece_libelle: 'Porcins', nombre_tetes: 800, nom: 'Engraissement', lieu_dit: 'La Grange',
    latitude: 45.44, longitude: 4.38, detenteur_nom: 'EARL Dubois', detenteur_telephone: '0477112233', eau_potable_requise: true },
  crise: 'c1', nature: 'GAZOLE', nature_libelle: 'Gazole (groupe électrogène)', quantite: 1000, quantite_livree: null,
  prevue_pour: '2026-12-12T18:00:00Z', offre: null, equipe: 'e1', equipe_nom: 'RCSC', conducteur: '', vehicule: 'Citerne 3 m³',
  provenance: 'Dépôt de Rive-de-Gier', statut: 'PREVUE', statut_libelle: 'Prévue', parti_le: null, livree_le: null, recu_par: '',
  commentaire: '', date_creation: '2026-12-12T12:00:00Z', ...champs,
});

export const maintenuDeTest = (champs: Partial<MaintenuSynthese> = {}): MaintenuSynthese => ({
  lot: 'l1', espece_libelle: 'Porcins', nombre_tetes: 800, nom: 'Engraissement', lieu_dit: 'La Grange', detenteur_nom: 'EARL Dubois',
  detenteur_telephone: '0477112233', latitude: 45.44, longitude: 4.38, electricite: 'GROUPE',
  carburant: { stock_l: 60, conso_l_h: 15, heures: 4, epuise_vers: '2026-12-12T20:00:00Z', a_completer_l: 940, niveau: 'CRITIQUE' },
  eau: { stock_l: 9000, conso_l_h: 1000, heures: 9, epuise_vers: '2026-12-13T01:00:00Z', a_completer_l: 1000, niveau: 'BAS' },
  niveau: 'CRITIQUE', heures_min: 4, eau_potable_requise: true,
  livraisons_en_cours: [{ id: 'r1', nature: 'GAZOLE', quantite: 1000, statut: 'PREVUE', prevue_pour: '2026-12-12T18:00:00Z' }],
  ...champs,
});

export const suiviDeTest = (champs: Partial<SuiviAnimaux> = {}): SuiviAnimaux => ({
  id: 's1', lot: 'l1', crise: 'c1', dossier: 'd1', dossier_numero: 'DOS-1234', dossier_statut: 'En cours', equipe_nom: null,
  conduite: 'A_DECIDER', conduite_libelle: 'À décider', note: '', decide_le: null, dernier_ravitaillement_le: null,
  prochain_geste: { code: 'DECIDER', libelle: 'Décider : nourrir, évacuer ou surveiller', presse: true },
  lot_resume: { espece_libelle: 'Équidés', nom: 'Juments du haut', lieu_dit: 'Le Pilat', commune_code: '42218', nombre_tetes: 6,
    autonomie: 'AIDE_TOTALE', autonomie_libelle: 'Aide totale', etat_libelle: 'En place', detenteur_nom: 'Paul Martin',
    detenteur_telephone: '0611223344', a_un_compte: false,
    besoins: { tetes: 6, eau_litres_jour: 300, nourriture_kg_jour: 72, estime: true } },
  date_creation: '2026-12-31T08:00:00Z', ...champs,
});
