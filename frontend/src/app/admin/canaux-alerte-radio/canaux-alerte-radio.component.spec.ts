import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { fournisseursDeTest } from '../../testing/test-providers';
import { CanalAlerte, CatalogueCanauxAlerte } from '../../services/alertes-automatiques.service';
import { CanauxAlerteRadioComponent } from './canaux-alerte-radio.component';

const api = `${environment.apiUrl}/canaux-alerte-radio/`;

const canal = (id: string, nom: string, extra: Partial<CanalAlerte> = {}): CanalAlerte => ({
  id, protocole: 'MESHCORE', nom, description: '', departement: '', origine: 'REGION', prive: false,
  par_defaut: true, repli: true, actif: true, passerelles: [], structures: 0, ...extra,
});

const catalogue = (): CatalogueCanauxAlerte => ({
  region: { code: '75', nom: 'Nouvelle-Aquitaine' },
  regions: [{ code: '84', nom: 'Auvergne-Rhône-Alpes' }, { code: '75', nom: 'Nouvelle-Aquitaine' }],
  departements: [{ code: '33', nom: 'Gironde' }, { code: '40', nom: 'Landes' }],
  canaux: {
    MESHCORE: [
      canal('k1', '#fr-naq', { structures: 3 }),
      canal('k2', '#landes', { departement: '40', region_radio: 'fr-40',
                               passerelles: [{ id: 'c3', nom: 'FR40SAUG-SH3', etat: 'CONNECTE', institution: '' }] }),
    ],
    MESHTASTIC: [canal('t1', 'Gironde', { protocole: 'MESHTASTIC', departement: '33' })],
  },
  chaine: {
    MESHCORE: [{ id: 'p1', compagnon: 'c5', nom: 'Bureau', etat: 'CONNECTE', ordre: 0, secours: false, a_nous: false },
               { id: 'p2', compagnon: 'c3', nom: 'FR40SAUG-SH3', etat: 'CONNECTE', ordre: 1, secours: false, a_nous: false }],
    MESHTASTIC: [],
  },
  candidates: {
    MESHCORE: [{ id: 'c5', nom: 'Bureau', etat: 'CONNECTE', institution: '' },
               { id: 'c3', nom: 'FR40SAUG-SH3', etat: 'CONNECTE', institution: '' }],
    MESHTASTIC: [],
  },
});

describe('Canaux d’alerte radio (administrateur, 18/12/2026)', () => {
  let http: HttpTestingController;

  function monter() {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(CanauxAlerteRadioComponent);
    fixture.detectChanges();
    http.expectOne(r => r.url === api && r.params.get('region') === '75').flush(catalogue());
    fixture.detectChanges();
    return { fixture, page: fixture.nativeElement as HTMLElement };
  }

  const ligne = (page: HTMLElement, nom: string) => (Array.from(page.querySelectorAll('table.canaux tbody tr')) as HTMLElement[])
    .find(l => l.querySelector('.nom-canal')?.textContent === nom)!;

  it('montre le catalogue, les passerelles de chaque canal et la chaîne de la région', () => {
    const { page } = monter();
    expect(ligne(page, '#landes').textContent).toContain('Landes (40)');
    expect(ligne(page, '#landes').textContent).toContain('FR40SAUG-SH3');
    expect(ligne(page, '#fr-naq').textContent).toContain('chaîne de la région');
    expect(ligne(page, '#fr-naq').querySelector('.nombre')?.textContent).toContain('3');
    expect(page.querySelector('[data-protocole="MESHCORE"] .chaine-region')?.textContent).toContain('Bureau');
  });

  it('coupe le repli d’un canal, met SH3 seule sur #fr-naq, et ajoute un canal privé', async () => {
    const { fixture, page } = monter();
    const cases = ligne(page, '#landes').querySelectorAll('input[type="checkbox"]');
    (cases[1] as HTMLInputElement).click();
    let req = http.expectOne(api);
    expect(req.request.body).toEqual({ id: 'k2', repli: false });
    req.flush(catalogue());
    fixture.detectChanges();

    (Array.from(ligne(page, '#fr-naq').querySelectorAll('button')) as HTMLButtonElement[])
      .find(b => b.textContent === 'Passerelles')!.click();
    fixture.detectChanges();
    await fixture.whenStable();
    const editeur = page.querySelector('tr.editeur') as HTMLElement;
    const choix = editeur.querySelector('select') as HTMLSelectElement;
    choix.value = 'c3';
    choix.dispatchEvent(new Event('change'));
    fixture.detectChanges();
    (Array.from(editeur.querySelectorAll('button')) as HTMLButtonElement[]).find(b => b.textContent === 'Ajouter')!.click();
    fixture.detectChanges();
    (Array.from(editeur.querySelectorAll('button')) as HTMLButtonElement[])
      .find(b => b.textContent?.includes('Enregistrer l'))!.click();
    req = http.expectOne(`${api}passerelles/`);
    expect(req.request.body).toEqual({ canal: 'k1', passerelles: ['c3'] });
    req.flush(catalogue());
    fixture.detectChanges();

    (Array.from(page.querySelectorAll('[data-protocole="MESHTASTIC"] > .lien')) as HTMLButtonElement[])[0].click();
    fixture.detectChanges();
    await fixture.whenStable();
    const form = page.querySelector('[data-protocole="MESHTASTIC"] form.saisie') as HTMLFormElement;
    const [nom, cle] = Array.from(form.querySelectorAll('input:not([type="checkbox"])')) as HTMLInputElement[];
    nom.value = 'NAQ-Secours'; nom.dispatchEvent(new Event('input'));
    cle.value = 'ESIzRFVmd4iZqrvM3e7/AA=='; cle.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    await fixture.whenStable();
    (form.querySelector('button[type="submit"]') as HTMLButtonElement).click();
    req = http.expectOne(api);
    expect(req.request.body).toEqual(jasmine.objectContaining({
      region: '75', protocole: 'MESHTASTIC', nom: 'NAQ-Secours', cle: 'ESIzRFVmd4iZqrvM3e7/AA==', repli: true }));
  });

  it('règle la région radio d’un canal MeshCore dans le tableau', () => {
    const { fixture, page } = monter();
    const champ = ligne(page, '#landes').querySelector('.region-radio input') as HTMLInputElement;
    expect(champ.value).toBe('fr-40');
    champ.value = '#fr-naq';
    champ.dispatchEvent(new Event('change'));
    const req = http.expectOne(api);
    expect(req.request.body).toEqual({ id: 'k2', region_radio: 'fr-naq' });
    req.flush(catalogue());
    fixture.detectChanges();
    expect(page.querySelector('[data-protocole="MESHTASTIC"] .region-radio input')).toBeNull();
  });

  it('change de région', () => {
    const { page } = monter();
    const choix = page.querySelector('.choix-region select') as HTMLSelectElement;
    choix.value = '84';
    choix.dispatchEvent(new Event('change'));
    http.expectOne(r => r.url === api && r.params.get('region') === '84');
  });
});
