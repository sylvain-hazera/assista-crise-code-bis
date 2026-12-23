import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { TablettesPilotageComponent } from './tablettes-pilotage.component';

const TABLETTE = {
  id: 't1', titulaire: 'Marie Durand', moi: false, plateforme: 'ANDROID', version: '0.48.0',
  application: 'assista-crise.pilotage', poste: 'PILOTAGE', active: true, remplacee: false,
  date_creation: '2026-12-01T10:00:00Z', dernier_contact: '2026-12-04T14:00:00Z', coffre_synchro_le: '2026-12-04T14:00:00Z',
  coffre_expire_le: '2027-03-04T14:00:00Z', perdu_le: null, perdu_par: '', coffre_efface_le: null, etat: 'COFFRE',
};

describe('TablettesPilotageComponent', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [TablettesPilotageComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('liste les tablettes et l\'échéance du plan hors ligne', () => {
    const f = TestBed.createComponent(TablettesPilotageComponent);
    f.detectChanges();
    http.expectOne(r => r.url.endsWith('/appareils-collectivite/')).flush([TABLETTE]);
    f.detectChanges();
    const texte = (f.nativeElement as HTMLElement).textContent ?? '';
    expect(texte).toContain('Marie Durand');
    expect(texte).toContain('Plan hors ligne à jour');
    expect(texte).toContain('04/03/2027');
  });

  it('déclare perdue après confirmation, puis relit la liste', () => {
    spyOn(window, 'confirm').and.returnValue(true);
    const f = TestBed.createComponent(TablettesPilotageComponent);
    f.detectChanges();
    http.expectOne(r => r.url.endsWith('/appareils-collectivite/')).flush([TABLETTE]);
    f.detectChanges();
    (f.nativeElement as HTMLElement).querySelector<HTMLButtonElement>('.btn-danger')!.click();
    http.expectOne(r => r.url.endsWith('/appareils-collectivite/t1/perdu/') && r.method === 'POST').flush({});
    http.expectOne(r => r.url.endsWith('/appareils-collectivite/')).flush([{ ...TABLETTE, etat: 'PERDU', perdu_le: '2026-12-04T15:00:00Z' }]);
    f.detectChanges();
    expect((f.nativeElement as HTMLElement).textContent).toContain('Retrouvée');
  });

  it('ne retire une tablette de la liste qu’après confirmation', () => {
    const question = spyOn(window, 'confirm').and.returnValue(false);
    const f = TestBed.createComponent(TablettesPilotageComponent);
    f.detectChanges();
    http.expectOne(r => r.url.endsWith('/appareils-collectivite/')).flush([TABLETTE]);

    f.componentInstance.retirer(TABLETTE as any);
    http.expectNone(r => r.method === 'DELETE');

    question.and.returnValue(true);
    f.componentInstance.retirer(TABLETTE as any);
    http.expectOne(r => r.method === 'DELETE' && r.url.endsWith('/appareils-collectivite/t1/')).flush(null);
    http.expectOne(r => r.url.endsWith('/appareils-collectivite/')).flush([]);
  });

  it('montre les tablettes de pilotage, range les anciennes installations à part et les retire', () => {
    spyOn(window, 'confirm').and.returnValue(true);
    const f = TestBed.createComponent(TablettesPilotageComponent);
    f.detectChanges();
    http.expectOne(r => r.url.endsWith('/appareils-collectivite/')).flush([
      TABLETTE,
      { ...TABLETTE, id: 't2', application: 'assista-crise.intervenant', poste: 'INTERVENANT', coffre_synchro_le: null, etat: 'SANS_COFFRE' },
      { ...TABLETTE, id: 't3', active: false, remplacee: true },
    ]);
    f.detectChanges();
    const el = f.nativeElement as HTMLElement;
    const lignesVisibles = () => el.querySelectorAll(':scope > .tableau tbody tr').length;
    expect(lignesVisibles()).toBe(1);
    expect(el.querySelector('.anciennes summary')!.textContent).toContain('1');
    el.querySelectorAll<HTMLButtonElement>('.filtre button')[1].click();
    f.detectChanges();
    expect(lignesVisibles()).toBe(2);
    el.querySelector<HTMLButtonElement>('.anciennes > button')!.click();
    http.expectOne(r => r.url.endsWith('/appareils-collectivite/t3/') && r.method === 'DELETE').flush(null);
    http.expectOne(r => r.url.endsWith('/appareils-collectivite/')).flush([TABLETTE]);
  });
});
