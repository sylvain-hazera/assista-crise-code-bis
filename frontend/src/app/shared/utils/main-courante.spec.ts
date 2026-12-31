import { JournalCollectivite } from '../models/journal-collectivite.model';
import { filDeLaCellule, radioPublique } from './main-courante';

describe('main courante de la cellule', () => {
  const e = (id: string, plus: Partial<JournalCollectivite> = {}) => ({ id, contenu: '', categorie: 'INFORMATION', importance: 'NORMALE', ...plus }) as JournalCollectivite;
  const tout = [e('1'), e('2', { radio_publique: true }), e('3', { categorie: 'DECISION' }), e('4', { importance: 'CRITIQUE' })];

  it('range à part les canaux radio publics', () => {
    expect(filDeLaCellule(tout).map(x => x.id)).toEqual(['1', '3', '4']);
    expect(radioPublique(tout).map(x => x.id)).toEqual(['2']);
  });
  it('se filtre par catégorie ou par importance', () => {
    expect(filDeLaCellule(tout, 'DECISION').map(x => x.id)).toEqual(['3']);
    expect(filDeLaCellule(tout, 'IMPORTANT').map(x => x.id)).toEqual(['4']);
    expect(filDeLaCellule(tout, 'RADIO').map(x => x.id)).toEqual(['2']);
  });
});
