import type { ResteEnCours } from '../models/crisis.model';

/** Quand la lecture échoue : la clôture reste possible, mais on ne laisse pas croire que tout est fini. */
export const RESTE_INCONNU = 'Ce qui est encore en cours n\'a pas pu être lu : vérifiez les dossiers, les équipes et les centres avant de confirmer.';

/** La phrase à lire avant de clore : dossiers ouverts, équipes engagées, personnes en centre. */
export function phraseReste(r: ResteEnCours): string {
  const pluriel = (n: number, un: string, plusieurs: string) => `${n} ${n > 1 ? plusieurs : un}`;
  const lignes = [
    r.dossiers_ouverts ? pluriel(r.dossiers_ouverts, 'dossier encore ouvert', 'dossiers encore ouverts') : '',
    r.equipes_engagees ? pluriel(r.equipes_engagees, 'équipe engagée', 'équipes engagées') : '',
    r.personnes_en_centre ? pluriel(r.personnes_en_centre, 'personne présente en centre', 'personnes présentes en centre') : '',
  ].filter(Boolean);
  return lignes.length
    ? `Encore en cours :\n- ${lignes.join('\n- ')}`
    : 'Aucun dossier ouvert, aucune équipe engagée, personne en centre.';
}
