import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { ActivationsPcsComponent } from './activations-pcs.component';

const PAGE = {
  mode: 'partenaire', services: [['CODIS', 'CODIS'], ['AUTRE', 'Autre']],
  institution: 'SDIS 42',
  secteur: { niveau: 'departement', niveau_libelle: 'Départemental', nom: 'Loire' },
  contacts: [{ id: 'c1', service: 'CODIS', service_libelle: 'CODIS', libelle: '', email: 'codis@sdis42.fr', pre_alerte: true,
    activation: true, suivi: false, actif: true, ajoutee_par: '', par_le_partenaire: true, modifiable: true }],
  historique: [{ qui: 'Mairie de Feurs', crise: 'Crue', evenement: 'PRE_ALERTE', detail: 'Pré-alerte', envoye_le: '2026-12-05T08:00:00Z',
    adresses: 1, accuses: 0 }],
};

describe('ActivationsPcsComponent', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [ActivationsPcsComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('montre le secteur, les adresses et les activations reçues', () => {
    const f = TestBed.createComponent(ActivationsPcsComponent);
    f.detectChanges();
    http.expectOne(r => r.url.endsWith('/activations-pcs/')).flush(PAGE);
    f.detectChanges();
    const texte = (f.nativeElement as HTMLElement).textContent ?? '';
    expect(texte).toContain('Loire');
    expect(texte).toContain('codis@sdis42.fr');
    expect(texte).toContain('Mairie de Feurs');
  });

  it('bascule un abonnement puis relit', () => {
    const f = TestBed.createComponent(ActivationsPcsComponent);
    f.detectChanges();
    http.expectOne(r => r.url.endsWith('/activations-pcs/')).flush(PAGE);
    f.detectChanges();
    const cases = (f.nativeElement as HTMLElement).querySelectorAll<HTMLInputElement>('tbody input[type=checkbox]');
    cases[2].click();
    const req = http.expectOne(r => r.url.endsWith('/activations-pcs/c1/') && r.method === 'PATCH');
    expect(req.request.body).toEqual({ suivi: true });
    req.flush({});
    http.expectOne(r => r.url.endsWith('/activations-pcs/')).flush(PAGE);
  });

  it('côté commune : fiche du partenaire, adresse non modifiable, annuaire par défaut', () => {
    const f = TestBed.createComponent(ActivationsPcsComponent);
    f.detectChanges();
    http.expectOne(r => r.url.endsWith('/activations-pcs/')).flush({
      mode: 'commune', institution: 'Mairie de Feurs', services: [['COD', 'COD']], historique: [],
      fiches: [
        { genre: 'prefecture', libelle: 'Préfecture', fiche: true, institution: { id: 'p', nom: 'Préfecture — Loire', a_un_compte: true },
          contacts: [{ ...PAGE.contacts[0], email: 'sidpc@loire.gouv.fr', modifiable: false }], annuaire: [], annuaire_utilise: false },
        { genre: 'sdis', libelle: 'SDIS', fiche: true, institution: null, contacts: [],
          annuaire: [{ nom: 'Accueil', organisme: 'SDIS 42', email: 'accueil@sdis42.fr' }], annuaire_utilise: true },
      ],
    });
    f.detectChanges();
    const el = f.nativeElement as HTMLElement;
    expect(el.textContent).toContain('Préfecture — Loire');
    expect(el.textContent).toContain('non modifiable');
    expect(el.textContent).toContain('prévenu par défaut');
    expect(el.querySelector<HTMLInputElement>('tbody input[type=checkbox]')!.disabled).toBeTrue();
  });

  it('la préfecture ouvre son COD', () => {
    spyOn(window, 'confirm').and.returnValue(true);
    const f = TestBed.createComponent(ActivationsPcsComponent);
    f.detectChanges();
    http.expectOne(r => r.url.endsWith('/activations-pcs/')).flush({
      ...PAGE, institution: 'Préfecture de la Loire',
      cod: { ouvert: false, ouvert_le: null, ouvert_par: '', ferme_le: null, adresses_cod: 1 },
    });
    f.detectChanges();
    const bouton = [...(f.nativeElement as HTMLElement).querySelectorAll('button')].find(b => b.textContent?.includes('Ouvrir le COD'))!;
    bouton.click();
    const req = http.expectOne(r => r.url.endsWith('/activations-pcs/cod/'));
    expect(req.request.body).toEqual({ ouvert: true });
    req.flush({ ouvert: true, ouvert_le: '2026-12-05T10:00:00Z', ouvert_par: 'A. Préfet', ferme_le: null, adresses_cod: 1, prevenues: 1 });
    http.expectOne(r => r.url.endsWith('/activations-pcs/')).flush({ ...PAGE, cod: { ouvert: true, ouvert_le: '2026-12-05T10:00:00Z', ouvert_par: 'A. Préfet', ferme_le: null, adresses_cod: 1 } });
    f.detectChanges();
    expect((f.nativeElement as HTMLElement).textContent).toContain('COD ouvert');
  });
});
