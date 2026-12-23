import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { fournisseursDeTest } from '../../testing/test-providers';
import { CanalAlerte, MoyensAlerte } from '../../services/alertes-automatiques.service';
import { AuthService } from '../../auth/services/auth.service';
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
      canal('k2', '#gironde', { departement: '33', installe_sur: ['Radio du PC'], region_radio: 'fr-33' }),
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
  }, {
    id: 'd2', protocole: 'MESHCORE', canal: '#fr-naq', statut: 'ENTENDUE', essai: false, texte: 'ALERTE',
    passerelles: [{ id: 'c5', nom: 'Bureau', le: '' }, { id: 'c3', nom: 'FR40SAUG-SH3', le: '', a_entendu: true }],
    date: '2026-12-18T13:05:00Z', entendue_le: '2026-12-18T13:05:30Z',
  }],
});

describe('Moyens d’alerte radio (18/12/2026)', () => {
  let http: HttpTestingController;

  function monter(administrateur = false) {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    if (administrateur) { spyOn(TestBed.inject(AuthService), 'isAdminPlateforme').and.returnValue(true); }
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
    const diffusions = page.querySelectorAll('.diffusions li');
    expect(diffusions[0].textContent).toContain('par Bureau, puis FR40SAUG-SH3');
    // SH3 avait reçu le message : il ne l'a pas réémis.
    expect(diffusions[1].textContent).toContain('par Bureau · déjà reçue par FR40SAUG-SH3');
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

    // Sans espion, la vraie boîte de confirmation fige le navigateur de test.
    spyOn(window, 'confirm').and.returnValue(true);
    (Array.from(ligne(page, '#landes').querySelectorAll('button')) as HTMLButtonElement[])
      .find(b => b.textContent?.includes('Essai'))!.click();
    req = http.expectOne(`${api}/essai/`);
    expect(req.request.body).toEqual({ institution: 'i1', canal: 'k3' });
    req.flush({ ...moyens(), essai: [moyens().diffusions[0]] });
    fixture.detectChanges();
    expect(page.querySelector('.bandeau.succes')?.textContent).toContain('Essai parti sur 1 canal (par Bureau)');
  });

  it('règle la région radio de ses canaux ; celle d’un canal de la région reste à l’administrateur', () => {
    const { fixture, page } = monter();
    expect(ligne(page, '#gironde').querySelector('.region-radio input')).toBeNull();
    expect(ligne(page, '#gironde').querySelector('.region-radio')?.textContent).toContain('Région radio fr-33');
    expect(page.querySelector('[data-protocole="MESHTASTIC"] .region-radio')).toBeNull();

    const champ = ligne(page, '#bassin').querySelector('.region-radio input') as HTMLInputElement;
    champ.value = '#FR-33';
    champ.dispatchEvent(new Event('change'));
    const req = http.expectOne(`${api}/canal/region/`);
    expect(req.request.body).toEqual({ institution: 'i1', id: 'k5', region_radio: 'fr-33' });
    req.flush(moyens());
    fixture.detectChanges();
    expect(page.textContent).toContain('#bassin : émis dans la région fr-33.');
  });

  it('l’administrateur règle aussi la région radio d’un canal de la région', () => {
    const { page } = monter(true);
    const champ = ligne(page, '#gironde').querySelector('.region-radio input') as HTMLInputElement;
    expect(champ.value).toBe('fr-33');
    champ.value = 'fr-naq';
    champ.dispatchEvent(new Event('change'));
    expect(http.expectOne(`${api}/canal/region/`).request.body).toEqual({ institution: 'i1', id: 'k2', region_radio: 'fr-naq' });
  });

  it('ajoute une de nos radios en secours de la région, et peut la retirer', () => {
    const { fixture, page } = monter();
    // Sans espion, la vraie boîte de confirmation fige le navigateur de test.
    const question = spyOn(window, 'confirm').and.returnValue(true);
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
    expect(question.calls.mostRecent().args[0]).toContain('Radio de Lanton');
  });

  // ── 22/12/2026 : un essai est une vraie émission ; les cases en attente ne se perdent pas ──
  it('un essai demande confirmation, et sans elle rien ne part', () => {
    const { page } = monter();
    const question = spyOn(window, 'confirm').and.returnValue(false);
    (Array.from(ligne(page, '#gironde').querySelectorAll('button')) as HTMLButtonElement[])
      .find(b => b.textContent?.includes('Essai'))!.click();
    http.expectNone(`${api}/essai/`);
    expect(question.calls.mostRecent().args[0]).toContain('#gironde');
  });

  it('avec des cases en attente : l’essai général est refusé, l’essai d’un canal les garde cochées', () => {
    const { fixture, page } = monter();
    spyOn(window, 'confirm').and.returnValue(true);
    (ligne(page, '#landes').querySelector('input') as HTMLInputElement).click();
    fixture.detectChanges();
    const c = fixture.componentInstance;
    c.essayer();
    http.expectNone(`${api}/essai/`);
    expect(c.erreur).toContain('Enregistrez');
    c.essayer({ canal: 'k2' });
    http.expectOne(`${api}/essai/`).flush({ ...moyens(), essai: [] });
    expect(c.coches.has('k3')).toBeTrue();
    expect(c.choixModifie()).toBeTrue();
  });

  it('retirer un canal ou une radio de secours demande confirmation', () => {
    const { fixture } = monter();
    spyOn(window, 'confirm').and.returnValue(false);
    const c = fixture.componentInstance;
    c.retirerCanal(c.moyens!.canaux.MESHCORE[4]);
    c.retirerPasserelle('p2', 'Radio de Lanton');
    http.expectNone(() => true);
    expect((window.confirm as jasmine.Spy).calls.count()).toBe(2);
  });
});
