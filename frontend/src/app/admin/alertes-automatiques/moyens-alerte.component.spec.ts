import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { fournisseursDeTest } from '../../testing/test-providers';
import { CanalAlerte, MoyensAlerte } from '../../services/alertes-automatiques.service';
import { MoyensAlerteComponent } from './moyens-alerte.component';

const api = `${environment.apiUrl}/alertes-automatiques/moyens`;

const canal = (id: string, nom: string, extra: Partial<CanalAlerte> = {}): CanalAlerte => ({
  id, protocole: 'MESHCORE', nom, description: '', departement: '', origine: 'REGION', prive: false,
  par_defaut: true, repli: true, actif: true, choisi: true, reglage: null, mes_passerelles: [], installe_sur: [],
  chaine: [{ id: 'c5', nom: 'Bureau', etat: 'CONNECTE', institution: '', origine: 'REGION', pourquoi: 'passerelle de la région' },
           { id: 'c3', nom: 'FR40SAUG-SH3', etat: 'CONNECTE', institution: '', origine: 'REGION', pourquoi: 'passerelle de la région' }],
  ...extra,
});

const moyens = (): MoyensAlerte => ({
  institution: 'i1', region: { code: '75', nom: 'Nouvelle-Aquitaine' },
  meshcore: false, meshtastic: false, niveau: 'EXCEPTIONNEL', canaux_choisis: false,
  canaux: {
    MESHCORE: [
      canal('k1', '#fr-naq'),
      canal('k2', '#gironde', { departement: '33', installe_sur: ['Radio du PC'] }),
      canal('k3', '#landes', { departement: '40', choisi: false }),
      canal('k4', 'Lanton-PC', { origine: 'RADIO', prive: true, choisi: false, par_defaut: false }),
      canal('k5', '#bassin', { origine: 'STRUCTURE' }),
    ],
    MESHTASTIC: [canal('t1', 'Gironde', { protocole: 'MESHTASTIC', departement: '33' })],
  },
  canaux_retires: [],
  passerelles: {
    MESHCORE: [
      { id: 'p1', compagnon: 'c5', nom: 'Bureau', etat: 'CONNECTE', ordre: 0, secours: false, a_nous: false },
      { id: 'p2', compagnon: 'c9', nom: 'Radio de Lanton', etat: 'DECONNECTE', ordre: 1, secours: true, a_nous: true },
    ],
    MESHTASTIC: [{ id: 'p3', compagnon: 'm2', nom: 'Bureau', etat: 'CONNECTE', ordre: 0, secours: false, a_nous: false }],
  },
  repli: { MESHCORE: [], MESHTASTIC: [] },
  mes_radios: { MESHCORE: [{ id: 'c10', nom: 'Radio du PC', etat: 'CONNECTE', institution: 'Lanton' }], MESHTASTIC: [] },
  choix_passerelles: {
    MESHCORE: [{ id: 'c10', nom: 'Radio du PC', etat: 'CONNECTE', institution: 'Lanton' },
               { id: 'c5', nom: 'Bureau', etat: 'CONNECTE', institution: '' },
               { id: 'c3', nom: 'FR40SAUG-SH3', etat: 'CONNECTE', institution: '' }],
    MESHTASTIC: [],
  },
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

  const lignes = (page: HTMLElement) =>
    Array.from(page.querySelectorAll('[data-protocole="MESHCORE"] table.canaux tbody tr:not(.editeur)')) as HTMLElement[];
  const ligne = (page: HTMLElement, nom: string) => lignes(page).find(l => l.querySelector('.nom-canal')?.textContent === nom)!;

  it('montre les canaux (région, radios, les siens), leurs passerelles, l’aperçu et les diffusions', () => {
    const { page } = monter();
    expect(lignes(page).length).toBe(5);
    expect(ligne(page, '#gironde').textContent).toContain('Installé sur Radio du PC');
    expect(ligne(page, '#gironde').textContent).toContain('Bureau → FR40SAUG-SH3');
    expect(ligne(page, 'Lanton-PC').textContent).toContain('sur vos radios');
    expect(ligne(page, 'Lanton-PC').textContent).toContain('privé');
    expect((ligne(page, '#landes').querySelector('input') as HTMLInputElement).checked).toBeFalse();
    // Les canaux de la région ne se retirent pas ; les siens si.
    expect(ligne(page, '#fr-naq').textContent).not.toContain('Retirer');
    expect(ligne(page, '#bassin').textContent).toContain('Modifier');
    expect(page.querySelector('.apercu pre')?.textContent).toContain('ALERTE EXCEPTIONNELLE');
    expect(page.querySelector('.diffusions li')?.textContent ?? '').toMatch(/FR40SAUG-SH3\s+\(réémise 1 fois\)/);
    expect((page.querySelector('.apercu button') as HTMLButtonElement).disabled).toBeTrue();
  });

  it('coche des canaux et enregistre le choix, puis revient aux canaux proposés', () => {
    const { fixture, page } = monter();
    (ligne(page, '#landes').querySelector('input') as HTMLInputElement).click();
    (ligne(page, '#fr-naq').querySelector('input') as HTMLInputElement).click();
    fixture.detectChanges();
    (page.querySelector('.barre-choix .btn-primaire') as HTMLButtonElement).click();
    let req = http.expectOne(`${api}/`);
    expect(req.request.body.institution).toBe('i1');
    expect([...req.request.body.canaux].sort()).toEqual(['k2', 'k3', 'k5', 't1']);
    req.flush({ ...moyens(), canaux_choisis: true });
    fixture.detectChanges();
    (page.querySelector('.barre-choix .lien') as HTMLButtonElement).click();
    req = http.expectOne(`${api}/`);
    expect(req.request.body).toEqual({ institution: 'i1', canaux: null });
  });

  it('règle les passerelles d’un canal pour ses alertes', async () => {
    const { fixture, page } = monter();
    const boutons = Array.from(ligne(page, '#gironde').querySelectorAll('button')) as HTMLButtonElement[];
    boutons.find(b => b.textContent?.includes('Passerelles'))!.click();
    fixture.detectChanges();
    await fixture.whenStable();
    const editeur = page.querySelector('tr.editeur') as HTMLElement;
    const choix = editeur.querySelector('select') as HTMLSelectElement;
    choix.value = 'c10';
    choix.dispatchEvent(new Event('change'));
    fixture.detectChanges();
    (Array.from(editeur.querySelectorAll('button')) as HTMLButtonElement[]).find(b => b.textContent === 'Ajouter')!.click();
    choix.value = 'c3';
    choix.dispatchEvent(new Event('change'));
    fixture.detectChanges();
    (Array.from(editeur.querySelectorAll('button')) as HTMLButtonElement[]).find(b => b.textContent === 'Ajouter')!.click();
    fixture.detectChanges();
    // SH3 d'abord.
    (editeur.querySelector('[aria-label="Monter FR40SAUG-SH3"]') as HTMLButtonElement).click();
    fixture.detectChanges();
    (Array.from(editeur.querySelectorAll('button')) as HTMLButtonElement[])
      .find(b => b.textContent?.includes('Enregistrer l'))!.click();
    const req = http.expectOne(`${api}/canal/passerelles/`);
    expect(req.request.body).toEqual({ institution: 'i1', canal: 'k2', passerelles: ['c3', 'c10'] });
  });

  it('ajoute un canal privé, et essaie un seul canal', async () => {
    const { fixture, page } = monter();
    (Array.from(page.querySelectorAll('[data-protocole="MESHCORE"] .actions .lien')) as HTMLButtonElement[])
      .find(b => b.textContent?.includes('Ajouter un canal'))!.click();
    fixture.detectChanges();
    await fixture.whenStable();
    const form = page.querySelector('[data-protocole="MESHCORE"] form.saisie') as HTMLFormElement;
    const [nom, cle] = Array.from(form.querySelectorAll('input')) as HTMLInputElement[];
    nom.value = 'AlerteBassin'; nom.dispatchEvent(new Event('input'));
    cle.value = 'ABEiM0RVZneImaq7zN3u/w=='; cle.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    await fixture.whenStable();
    (form.querySelector('button[type="submit"]') as HTMLButtonElement).click();
    let req = http.expectOne(`${api}/canal/`);
    expect(req.request.body).toEqual({ institution: 'i1', protocole: 'MESHCORE', nom: 'AlerteBassin', description: '',
                                       cle: 'ABEiM0RVZneImaq7zN3u/w==' });
    req.flush(moyens());
    fixture.detectChanges();

    (Array.from(ligne(page, '#landes').querySelectorAll('button')) as HTMLButtonElement[])
      .find(b => b.textContent?.includes('Essai'))!.click();
    req = http.expectOne(`${api}/essai/`);
    expect(req.request.body).toEqual({ institution: 'i1', canal: 'k3' });
    req.flush({ ...moyens(), essai: [moyens().diffusions[0]] });
    fixture.detectChanges();
    expect(page.querySelector('.bandeau.succes')?.textContent).toContain('Essai parti sur 1 canal (par Bureau)');
  });

  it('ajoute une de nos radios en secours de la région, et peut la retirer', () => {
    const { fixture, page } = monter();
    const choix = page.querySelector('[data-protocole="MESHCORE"] .region .ajout select') as HTMLSelectElement;
    choix.value = 'c10';
    choix.dispatchEvent(new Event('change'));
    fixture.detectChanges();
    (page.querySelector('[data-protocole="MESHCORE"] .region .ajout button') as HTMLButtonElement).click();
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
