import { grilleConseillee, versLignes, versSaisie } from './emplacements-mesh.component';

describe('Emplacements mesh d’un plan', () => {
  it('montre toujours les 8 emplacements Meshtastic et seulement les remplis en MeshCore', () => {
    expect(versLignes('meshtastic', []).map(l => l.emplacement)).toEqual([0, 1, 2, 3, 4, 5, 6, 7]);
    expect(versLignes('meshcore', []).length).toBe(0);
  });

  it('relit la grille du serveur et la renvoie sans clé (la clé enregistrée est gardée)', () => {
    const lignes = versLignes('meshcore', [
      { emplacement: 0, genre: 'COMMUNAUTAIRE', role: '', nom: 'Public', code: 'Public', libelle: 'Public', cle_hex: null, ouvert: true, a_remplir: false, canal: null },
      { emplacement: 3, genre: 'PRIVE', role: '', nom: 'Bureau', libelle: '', cle_hex: null, empreinte: 'AB12CD34', ouvert: false, a_remplir: false, canal: null },
      { emplacement: 39, genre: 'ROLE', role: 'commune', nom: '', libelle: 'Commune', cle_hex: null, ouvert: false, a_remplir: true, canal: null },
    ]);
    expect(lignes.map(l => l.quoi)).toEqual(['COMMUNAUTAIRE:Public', 'PRIVE', 'ROLE:commune']);
    expect(lignes[1].empreinte).toBe('AB12CD34');
    expect(versSaisie(lignes)).toEqual([
      { emplacement: 0, genre: 'COMMUNAUTAIRE', libelle: '', nom: 'Public' },
      { emplacement: 3, genre: 'PRIVE', libelle: '', nom: 'Bureau' },
      { emplacement: 39, genre: 'ROLE', libelle: '', role: 'commune' },
    ]);
  });

  it('propose la grille de l’application : primaire, alertes, crise, équipe, commune', () => {
    const mt = versSaisie(grilleConseillee('meshtastic'));
    expect(mt.map(e => e['emplacement'])).toEqual([0, 1, 4, 5, 6, 7]);
    expect(mt[5]).toEqual({ emplacement: 7, genre: 'ROLE', libelle: '', role: 'commune' });
    expect(versSaisie(grilleConseillee('meshcore')).map(e => e['emplacement'])).toEqual([0, 36, 37, 38, 39]);
  });

  it('demande une clé générée sans en transmettre', () => {
    const [l] = versLignes('meshcore', []).concat([{ emplacement: 2, quoi: 'PRIVE', nom: 'Équipe A', cle: '', generer: true, libelle: '' }]);
    expect(versSaisie([l])).toEqual([{ emplacement: 2, genre: 'PRIVE', libelle: '', nom: 'Équipe A', generer: true }]);
  });
});
