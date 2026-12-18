import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { fournisseursDeTest } from '../../testing/test-providers';
import { MoyensAlerte } from '../../services/alertes-automatiques.service';
import { MoyensAlerteComponent } from './moyens-alerte.component';

const api = `${environment.apiUrl}/alertes-automatiques/moyens`;

const moyens = (): MoyensAlerte => ({
  institution: 'i1', region: { code: '75', nom: 'Nouvelle-Aquitaine' },
  meshcore: false, meshtastic: false, niveau: 'EXCEPTIONNEL',
  canaux: { MESHCORE: ['#fr-naq', '#gironde'], MESHTASTIC: ['Gironde'] },
  canaux_par_defaut: { MESHCORE: ['#fr-naq', '#gironde'], MESHTASTIC: ['Gironde'] },
  passerelles: {
    MESHCORE: [
      { id: 'p1', compagnon: 'c5', nom: 'Bureau', etat: 'CONNECTE', ordre: 0, secours: false, a_nous: false },
      { id: 'p2', compagnon: 'c9', nom: 'Radio de Lanton', etat: 'DECONNECTE', ordre: 1, secours: true, a_nous: true },
    ],
    MESHTASTIC: [{ id: 'p3', compagnon: 'm2', nom: 'Bureau', etat: 'CONNECTE', ordre: 0, secours: false, a_nous: false }],
  },
  repli: { MESHCORE: [], MESHTASTIC: [] },
  mes_radios: { MESHCORE: [{ id: 'c10', nom: 'Radio du PC' }], MESHTASTIC: [] },
  apercu: 'Assista-Crise: ALERTE EXCEPTIONNELLE 18/12 14h05 : Orage intense sur Lanton',
  diffusions: [{
    id: 'd1', protocole: 'MESHCORE', canal: '#gironde', statut: 'ENTENDUE', essai: false, texte: 'ALERTE',
    passerelles: [{ id: 'c5', nom: 'Bureau', le: '' }, { id: 'c3', nom: 'FR40SAUG-SH3', le: '' }],
    date: '2026-12-18T13:05:00Z', entendue_le: '2026-12-18T13:06:00Z',
  }],
});

describe('Moyens d’alerte radio (18/12/2026)', () => {
  let http: HttpTestingController;

  function monter() {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(MoyensAlerteComponent);
    fixture.componentInstance.institution = 'i1';
    fixture.componentInstance.ngOnChanges();
    http.expectOne(r => r.url === `${api}/` && r.params.get('institution') === 'i1').flush(moyens());
    fixture.detectChanges();
    return { fixture, page: fixture.nativeElement as HTMLElement };
  }

  it('montre les canaux, les passerelles de la région, l’aperçu et les dernières diffusions', async () => {
    const { fixture, page } = monter();
    await fixture.whenStable();
    expect(page.querySelector('#titre-moyens')?.textContent).toContain('Moyens d\'alerte');
    expect((page.querySelector('[data-protocole="MESHCORE"] input[type="text"]') as HTMLInputElement).value)
      .toBe('#fr-naq, #gironde');
    const passerelles = page.querySelectorAll('[data-protocole="MESHCORE"] .passerelles li');
    expect(passerelles.length).toBe(2);
    expect(passerelles[1].textContent).toContain('secours');
    expect(page.querySelector('.apercu pre')?.textContent).toContain('ALERTE EXCEPTIONNELLE');
    const diffusion = page.querySelector('.diffusions li')?.textContent ?? '';
    expect(diffusion).toContain('entendue');
    expect(diffusion).toMatch(/FR40SAUG-SH3\s+\(réémise 1 fois\)/);
    // Rien de coché : pas d'essai possible.
    expect((page.querySelector('.apercu button') as HTMLButtonElement).disabled).toBeTrue();
  });

  it('coche MeshCore, change les canaux et envoie un essai', () => {
    const { fixture, page } = monter();
    (page.querySelector('[data-protocole="MESHCORE"] header input') as HTMLInputElement).click();
    let req = http.expectOne(`${api}/`);
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({ institution: 'i1', meshcore: true });
    req.flush({ ...moyens(), meshcore: true });
    fixture.detectChanges();

    const champ = page.querySelector('[data-protocole="MESHCORE"] input[type="text"]') as HTMLInputElement;
    champ.value = '#fr-naq, #landes';
    champ.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    (page.querySelector('[data-protocole="MESHCORE"] .actions .btn-petit') as HTMLButtonElement).click();
    req = http.expectOne(`${api}/`);
    expect(req.request.body).toEqual({ institution: 'i1', canaux_meshcore: ['#fr-naq', '#landes'] });
    req.flush({ ...moyens(), meshcore: true, canaux: { MESHCORE: ['#fr-naq', '#landes'], MESHTASTIC: ['Gironde'] } });
    fixture.detectChanges();
    expect(page.textContent).toContain('Revenir aux canaux par défaut');

    (page.querySelector('.apercu button') as HTMLButtonElement).click();
    req = http.expectOne(`${api}/essai/`);
    req.flush({ ...moyens(), meshcore: true, diffusions: [moyens().diffusions[0], moyens().diffusions[0]] });
    fixture.detectChanges();
    expect(page.querySelector('.bandeau.succes')?.textContent).toContain('Essai parti sur 2 canaux');
  });

  it('ajoute une de nos radios en secours, et peut la retirer', () => {
    const { fixture, page } = monter();
    const choix = page.querySelector('[data-protocole="MESHCORE"] .ajout select') as HTMLSelectElement;
    choix.value = 'c10';
    choix.dispatchEvent(new Event('change'));
    fixture.detectChanges();
    (page.querySelector('[data-protocole="MESHCORE"] .ajout button') as HTMLButtonElement).click();
    const req = http.expectOne(`${api}/passerelle/`);
    expect(req.request.body).toEqual({ institution: 'i1', protocole: 'MESHCORE', compagnon: 'c10' });
    req.flush(moyens());
    fixture.detectChanges();

    const retirer = page.querySelectorAll('[data-protocole="MESHCORE"] .passerelles li button');
    expect(retirer.length).toBe(1);                 // seulement la nôtre
    (retirer[0] as HTMLButtonElement).click();
    const del = http.expectOne(r => r.url === `${api}/passerelle/` && r.method === 'DELETE');
    expect(del.request.params.get('id')).toBe('p2');
  });
});
