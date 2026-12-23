import { ouvrirPiece } from './ouvrir-piece';

describe('ouvrirPiece', () => {
  let ouverture: jasmine.Spy;
  let clics: HTMLAnchorElement[];

  beforeEach(() => {
    ouverture = spyOn(window, 'open').and.returnValue(null);
    clics = [];
    spyOn(HTMLAnchorElement.prototype, 'click').and.callFake(function (this: HTMLAnchorElement) { clics.push(this); });
  });

  it('affiche un PDF ou une image dans un nouvel onglet', () => {
    expect(ouvrirPiece(new Blob(['%PDF-1.7'], { type: 'application/pdf' }))).toBe('affichee');
    expect(ouvrirPiece(new Blob(['x'], { type: 'image/jpeg' }))).toBe('affichee');
    expect(ouverture).toHaveBeenCalledTimes(2);
    expect(clics.length).toBe(0);
  });

  it('télécharge tout autre type au lieu de l\'ouvrir dans le site', () => {
    for (const type of ['text/html', 'image/svg+xml', 'application/xhtml+xml', 'application/rss+xml', '']) {
      expect(ouvrirPiece(new Blob(['<script>1</script>'], { type }), 'diplome')).toBe('telechargee');
    }
    expect(ouverture).not.toHaveBeenCalled();
    expect(clics.length).toBe(5);
    expect(clics[0].download).toBe('diplome');
  });

  it('ne se laisse pas tromper par un paramètre ou la casse du type', () => {
    expect(ouvrirPiece(new Blob(['x'], { type: 'Application/PDF' }))).toBe('affichee');
  });
});
