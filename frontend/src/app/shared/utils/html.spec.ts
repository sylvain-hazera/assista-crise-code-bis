import { echapperHtml, html } from './html';

describe('html (bulles de carte)', () => {
  const piege = '<img src=x onerror="alert(1)">';

  it('échappe toute valeur insérée', () => {
    const boite = document.createElement('div');
    boite.innerHTML = html`<strong>${piege}</strong><br>${"d'ici & là"}`.toString();
    expect(boite.querySelector('img')).toBeNull();
    expect(boite.querySelector('strong')!.textContent).toBe(piege);
    expect(boite.textContent).toContain("d'ici & là");
  });

  it('laisse passer un fragment imbriqué, dont les valeurs sont échappées', () => {
    const texte = html`a${html`<br>${piege}`}${[html`<i>1</i>`, piege]}`.toString();
    expect(texte).toContain('<br>&#60;img');
    expect(texte).toContain('<i>1</i>&#60;img');
  });

  it('valeurs absentes, zéro et chaîne vide', () => {
    expect(html`[${null}${undefined}${''}${0}]`.toString()).toBe('[0]');
    expect(echapperHtml(null)).toBe('');
  });
});
