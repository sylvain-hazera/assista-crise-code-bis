import { phraseReste } from './reste-crise';

describe('phraseReste', () => {
  it('compte ce qui reste, au singulier et au pluriel', () => {
    const phrase = phraseReste({ dossiers_ouverts: 3, equipes_engagees: 1, personnes_en_centre: 0 });
    expect(phrase).toContain('3 dossiers encore ouverts');
    expect(phrase).toContain('1 équipe engagée');
    expect(phrase).not.toContain('centre');
  });

  it('dit que rien ne reste', () => {
    expect(phraseReste({ dossiers_ouverts: 0, equipes_engagees: 0, personnes_en_centre: 0 })).toContain('Aucun dossier ouvert');
  });
});
