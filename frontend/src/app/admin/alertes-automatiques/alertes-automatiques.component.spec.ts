import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { ActivatedRoute, Router, convertToParamMap } from '@angular/router';
import { environment } from '../../../environments/environment';
import { fournisseursDeTest } from '../../testing/test-providers';
import { AlerteNaturelle, MatriceAlertes, PhenomeneAlerte } from '../../services/alertes-automatiques.service';
import { AlertesAutomatiquesComponent } from './alertes-automatiques.component';

const api = `${environment.apiUrl}/alertes-automatiques`;

const phenomene = (champs: Partial<PhenomeneAlerte>): PhenomeneAlerte => ({
  code: 'SEISME', libelle: 'Séisme', famille: 'Terre', unite: 'magnitude', conseille: { alerte: 3.5, exceptionnel: 4.5, rayon_km: 100 },
  minimum: 2, maximum: 7, pas: 0.1, radio_possible: true, reglages: { rayon_km: { defaut: 100, minimum: 10, maximum: 300 } },
  echelle: {}, source: { perime: false }, regle: null, derniere_alerte: null, ...champs,
});

const alerte: AlerteNaturelle = {
  id: 'a1', phenomene: 'SEISME', phenomene_libelle: 'Séisme', famille: 'Terre', niveau: 'EXCEPTIONNEL', valeur: 4.8,
  unite: 'magnitude', titre: 'Séisme de magnitude 4.8 à 8 km de Saint-Étienne', detail: 'Source : BCSF-Rénass / EMSC.',
  latitude: 45.5, longitude: 4.4, emise_le: '2026-11-24T12:00:00Z', bilan: { personnes: 3, courriels: 2, radio: 1 },
  institution: 'i1', crise: null, crise_nom: null, campagne: null, type_crise: 'CATASTROPHE_NATURELLE',
};

const matrice = (): MatriceAlertes => ({
  institution: { id: 'i1', nom: 'Mairie de Saint-Étienne' }, choix: [{ id: 'i1', nom: 'Mairie de Saint-Étienne' }],
  perimetre: { niveau: 'commune', code: '42218', communes: 1 },
  options: { voisins: { possible: false, actif: false, departements: [] },
             departement: { possible: true, actif: false, nom: 'Loire (42)' } },
  phenomenes: [
    phenomene({}),
    phenomene({ code: 'VIGILANCE_METEO', libelle: 'Vigilance Météo-France', famille: 'Météo', unite: 'couleur',
                conseille: { alerte: 3, exceptionnel: 4 }, minimum: 2, maximum: 5, reglages: {},
                echelle: { '2': 'jaune', '3': 'orange', '4': 'rouge', '5': 'violet' },
                regle: { id: 'r1', actif: true, seuils: { alerte: 3, exceptionnel: 4 }, application: true, email: true, radio_si_exceptionnel: true,
                         silence_nuit: true, destinataires: 'CONTACTS' } }),
    phenomene({ code: 'RESTRICTIONS_EAU', libelle: "Restrictions d'eau", famille: 'Eau', radio_possible: false, reglages: {},
                source: { perime: true } }),
  ],
  alertes: [alerte],
});

describe('Alertes automatiques (24/11/2026)', () => {
  let http: HttpTestingController;

  function creer() {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(AlertesAutomatiquesComponent);
    fixture.detectChanges();
    http.expectOne(`${api}/`).flush(matrice());
    fixture.detectChanges();
    return fixture;
  }

  it('la matrice par famille, avec les valeurs conseillées et l’état des sources', () => {
    const fixture = creer();
    const page = fixture.nativeElement as HTMLElement;
    const familles = [...page.querySelectorAll('tr.famille')].map(e => e.textContent?.trim());
    expect(familles).toEqual(['Terre', 'Météo', 'Eau']);
    expect(page.textContent).toContain('1 alerte active sur 3');
    expect(page.querySelector('[data-code="RESTRICTIONS_EAU"]')?.textContent).toContain('en retard');
    // Pas de radio pour les restrictions d'eau.
    expect(page.querySelector('[data-code="RESTRICTIONS_EAU"] input[aria-label^="Radio"]')).toBeNull();
    const vigilance = page.querySelector('[data-code="VIGILANCE_METEO"] select') as HTMLSelectElement;
    expect([...vigilance.options].map(o => o.textContent?.trim())).toEqual(['jaune', 'orange', 'rouge', 'violet']);
  });

  it('une source muette est dite en tête de page, avec depuis quand', () => {
    const fixture = creer();
    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('.source-muette')).toBeNull();
    fixture.componentInstance.charger();
    http.expectOne(r => r.url === `${api}/`).flush({ ...matrice(), sources_muettes: [
      { source: 'Météo-France', depuis: '2026-12-30T12:00:00Z', phenomenes: ['Vigilance Météo-France'] },
      { source: 'Vigicrues', depuis: null, phenomenes: ['Crues'] }] });
    fixture.detectChanges();
    const bandeaux = [...page.querySelectorAll('.source-muette[role="alert"]')].map(b => b.textContent);
    expect(bandeaux.length).toBe(2);
    expect(bandeaux[0]).toContain('30/12/2026');
    expect(bandeaux[1]).toContain('aucun relevé reçu');
  });

  it('activer une ligne l’enregistre avec ses seuils', () => {
    const fixture = creer();
    (fixture.nativeElement.querySelector('[data-code="SEISME"] .interrupteur') as HTMLButtonElement).click();
    const requete = http.expectOne(`${api}/regle/`);
    expect(requete.request.body).toEqual(jasmine.objectContaining({
      institution: 'i1', phenomene: 'SEISME', actif: true, email: true, radio_si_exceptionnel: true,
      seuils: { alerte: 3.5, exceptionnel: 4.5, rayon_km: 100 },
    }));
    requete.flush({ id: 'r2', actif: true, seuils: { alerte: 3.5, exceptionnel: 4.5, rayon_km: 100 }, email: true,
                    radio_si_exceptionnel: true, silence_nuit: true, destinataires: 'CONTACTS' });
    fixture.detectChanges();
    expect(fixture.componentInstance.message).toContain('Séisme : alerte active');
  });

  it('une alerte ouverte propose d’ouvrir une crise préremplie et de demander les disponibilités', () => {
    const fixture = creer();
    const router = TestBed.inject(Router);
    const navigation = spyOn(router, 'navigate').and.resolveTo(true);
    (fixture.nativeElement.querySelector('.alerte-ligne') as HTMLButtonElement).click();
    fixture.detectChanges();
    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('Ouvrir une crise');
    expect(texte).toContain('Préparer le déclenchement : demander les disponibilités');
    expect(texte).toContain('1 message(s) radio direct(s)');

    fixture.componentInstance.ouvrirUneCrise(alerte);
    http.expectOne(`${api}/a1/crise/`).flush({ type: 'CATASTROPHE_NATURELLE', titre: alerte.titre, description: 'x',
                                               latitude: 45.5, longitude: 4.4, institution: 'i1' });
    expect(navigation).toHaveBeenCalledWith(['/crisis-declaration'], jasmine.objectContaining({
      queryParams: jasmine.objectContaining({ type: 'CATASTROPHE_NATURELLE', alerte: 'a1' }),
    }));

    fixture.componentInstance.demanderDisponibilites(alerte);
    http.expectOne(`${api}/a1/disponibilites/`).flush({ ...alerte, campagne: 'c9', campagne_creee: true });
    expect(navigation).toHaveBeenCalledWith(['/admin/campagnes-disponibilite'],
                                            { queryParams: { institution: 'i1', campagne: 'c9' } });
  });

  it('une alerte ouverte dit quand, pourquoi, ce qui a été relevé, et mène à la grande carte (18/12/2026)', () => {
    const fixture = creer();
    (fixture.nativeElement.querySelector('.alerte-ligne') as HTMLButtonElement).click();
    http.expectOne(`${api}/a1/`).flush({
      ...alerte, phenomene: 'ORAGES', phenomene_libelle: 'Orages intenses (radar)', famille: 'Météo',
      titre: 'Orage intense sur Lanton (33) (43 mm/h, grêle prévue par Météo-France)',
      quand: 'Détecté à l’instant (relevé de 08h10), sur Lanton (33) en ce moment',
      cause: 'Grêle prévue par Météo-France (modèle AROME-PI)',
      pourquoi: 'Relevé : 43 mm/h, au-dessus de votre seuil d’alerte (30 mm/h).',
      declencheurs: ['Pluie de 43 mm/h au plus fort', 'Grêle prévue par Météo-France (modèle AROME-PI)'],
      etat: 'en_cours', etat_texte: 'En cours (relevé de 08h20)', suivi_le: '2026-12-18T08:22:00Z',
      carte: { type: 'FeatureCollection', features: [
        { type: 'Feature', geometry: { type: 'Point', coordinates: [-1.05, 44.7] }, properties: { role: 'centre' } }] },
    });
    fixture.detectChanges();
    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('.etat-suivi')?.textContent).toMatch(/En cours \(relevé de 08h20\)\s+· la carte suit l'événement/);
    expect(page.querySelector('.quand')?.textContent).toContain('Détecté à l’instant (relevé de 08h10)');
    expect(page.querySelector('.cause')?.textContent).toContain('Déclenchée par : Grêle prévue par Météo-France');
    expect(page.querySelector('.pourquoi')?.textContent).toContain('43 mm/h');
    expect([...page.querySelectorAll('.declencheurs li')].map(e => e.textContent?.trim()))
      .toEqual(['Pluie de 43 mm/h au plus fort', 'Grêle prévue par Météo-France (modèle AROME-PI)']);
    expect(page.querySelector('app-carte-alerte')).not.toBeNull();
    const lien = [...page.querySelectorAll('a')].find(a => a.textContent?.includes('Voir sur la grande carte'));
    expect(lien?.getAttribute('href')).toBe('/admin/carte?alerte=a1');
  });

  it('une commune voit les alertes sur le département, avec ses propres seuils (18/12/2026)', () => {
    const fixture = creer();
    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('.portees')).toBeNull();
    const caseDepartement = page.querySelector('input[name="departement"]') as HTMLInputElement;
    expect(caseDepartement.closest('label')?.textContent).toContain('Voir les alertes sur le département Loire (42)');
    caseDepartement.click();
    const requete = http.expectOne(`${api}/options/`);
    expect(requete.request.body).toEqual({ institution: 'i1', departement: true });
    const avecDepartement = matrice();
    avecDepartement.options!.departement.actif = true;
    avecDepartement.perimetre_departement = { niveau: 'departement', code: '42', communes: 320, libelle: 'département Loire (42)' };
    avecDepartement.phenomenes[0].regle = { id: 'r9', actif: true, seuils: { alerte: 3, exceptionnel: 4, rayon_km: 20 },
      application: true, email: true, radio_si_exceptionnel: true, silence_nuit: true, destinataires: 'CONTACTS' };
    requete.flush(avecDepartement);
    fixture.detectChanges();
    // Ouvert sur l'onglet du département : la ligne Séisme y est encore inactive, aux valeurs conseillées.
    expect(fixture.componentInstance.portee).toBe('DEPARTEMENT');
    const onglets = [...page.querySelectorAll('.portees [role="tab"]')].map(o => o.textContent?.trim());
    expect(onglets).toEqual(['Ma commune', 'Le département Loire (42)']);
    const seisme = fixture.componentInstance.familles[0].lignes[0];
    expect(seisme.actif).toBeFalse();
    expect(seisme.alerte).toBe(3.5);
    (page.querySelector('[data-code="SEISME"] .interrupteur') as HTMLButtonElement).click();
    const regle = http.expectOne(`${api}/regle/`);
    expect(regle.request.body).toEqual(jasmine.objectContaining({ phenomene: 'SEISME', portee: 'DEPARTEMENT', actif: true }));
    regle.flush({ id: 'r10', actif: true, seuils: { alerte: 3.5, exceptionnel: 4.5, rayon_km: 100 }, email: true,
                  radio_si_exceptionnel: true, silence_nuit: true, destinataires: 'CONTACTS' });
    // L'onglet de la commune garde ses seuils à elle.
    fixture.componentInstance.changerPortee('SECTEUR');
    expect(fixture.componentInstance.familles[0].lignes[0].alerte).toBe(3);
  });

  it('une structure départementale coche les départements voisins (18/12/2026)', () => {
    const fixture = creer();
    const page = fixture.nativeElement as HTMLElement;
    const departementale = matrice();
    departementale.options = { voisins: { possible: true, actif: false, departements: ['Allier (03)', 'Haute-Loire (43)'] },
                               departement: { possible: false, actif: false, nom: 'Loire (42)' } };
    fixture.componentInstance['appliquer'](departementale);
    fixture.detectChanges();
    expect(page.querySelector('input[name="departement"]')).toBeNull();
    expect(page.querySelector('.au-dela')?.textContent).toContain('Allier (03), Haute-Loire (43)');
    (page.querySelector('input[name="voisins"]') as HTMLInputElement).click();
    const requete = http.expectOne(`${api}/options/`);
    expect(requete.request.body).toEqual({ institution: 'i1', voisins: true });
  });

  it('au-delà de 12 h, les alertes sont dans l’historique, ouvert par un lien (18/12/2026)', () => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(AlertesAutomatiquesComponent);
    fixture.detectChanges();
    http.expectOne(`${api}/`).flush({ ...matrice(), alertes: [], alertes_anciennes: 51, fenetre_heures: 12 });
    fixture.detectChanges();
    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('#titre-historique')?.textContent).toContain('Alertes des 12 dernières heures');
    expect(page.querySelector('.vide')?.textContent).toContain('Aucune alerte depuis 12 h');
    const lien = page.querySelector('.lien-historique button') as HTMLButtonElement;
    expect(lien.textContent).toContain('Historique : 51 alertes plus anciennes');
    lien.click();
    http.expectOne(r => r.url === `${api}/historique/` && r.params.get('institution') === 'i1')
      .flush({ alertes: [alerte], suivant: '2026-11-20T08:00:00Z' });
    fixture.detectChanges();
    expect(page.querySelectorAll('.liste-historique li.alerte').length).toBe(1);
    (page.querySelector('.liste-historique .btn-secondaire') as HTMLButtonElement).click();
    http.expectOne(r => r.url === `${api}/historique/` && r.params.get('avant') === '2026-11-20T08:00:00Z')
      .flush({ alertes: [{ ...alerte, id: 'a2' }], suivant: null });
    fixture.detectChanges();
    expect(page.querySelectorAll('.liste-historique li.alerte').length).toBe(2);
    expect(page.querySelector('.liste-historique .btn-secondaire')).toBeNull();
  });

  it('le lien d’un courriel vers une alerte de plus de 12 h l’ouvre en tête de l’historique', () => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest(),
      { provide: ActivatedRoute, useValue: { snapshot: { queryParamMap: convertToParamMap({ alerte: 'vieille' }) } } }] });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(AlertesAutomatiquesComponent);
    fixture.detectChanges();
    http.expectOne(`${api}/`).flush({ ...matrice(), alertes: [alerte], alertes_anciennes: 80, fenetre_heures: 12 });
    http.expectOne(r => r.url === `${api}/historique/`).flush({ alertes: [], suivant: '2026-11-01T00:00:00Z' });
    http.expectOne(`${api}/vieille/`).flush({ ...alerte, id: 'vieille', titre: 'Séisme du mois dernier' });
    fixture.detectChanges();
    const page = fixture.nativeElement as HTMLElement;
    const lignes = page.querySelectorAll('.liste-historique li.alerte');
    expect(lignes.length).toBe(1);
    expect(lignes[0].classList).toContain('ouverte');
    expect(lignes[0].textContent).toContain('Séisme du mois dernier');
  });

  // ── 22/12/2026 : institution changée, échec d'une bascule, coupure générale ──
  it('la matrice d’une institution quittée entre-temps est ignorée', () => {
    const fixture = creer();
    const c = fixture.componentInstance;
    c.changerInstitution('i2');
    const lente = http.expectOne(r => r.url === `${api}/` && r.params.get('institution') === 'i2');
    c.changerInstitution('i3');
    const rapide = http.expectOne(r => r.url === `${api}/` && r.params.get('institution') === 'i3');
    rapide.flush({ ...matrice(), institution: { id: 'i3', nom: 'Mairie de Firminy' } });
    lente.flush({ ...matrice(), institution: { id: 'i2', nom: 'Mairie de Roanne' } });
    expect(c.institution).toBe('i3');
    expect(c.matrice?.institution.nom).toBe('Mairie de Firminy');
  });

  it('une bascule refusée remet l’interrupteur où le serveur l’a laissé', () => {
    const fixture = creer();
    (fixture.nativeElement.querySelector('[data-code="SEISME"] .interrupteur') as HTMLButtonElement).click();
    http.expectOne(`${api}/regle/`).flush('', { status: 502, statusText: 'Bad Gateway' });
    const seisme = fixture.componentInstance.familles.flatMap(f => f.lignes).find(l => l.phenomene.code === 'SEISME')!;
    expect(seisme.actif).toBeFalse();
    expect(fixture.componentInstance.erreur).toBeTruthy();
  });

  it('« Tout couper » demande confirmation', () => {
    const fixture = creer();
    const question = spyOn(window, 'confirm').and.returnValue(false);
    fixture.componentInstance.tout(false);
    http.expectNone(`${api}/toutes/`);
    expect(question.calls.mostRecent().args[0]).toContain('Mairie de Saint-Étienne');
    question.and.returnValue(true);
    fixture.componentInstance.tout(false);
    expect(http.expectOne(`${api}/toutes/`).request.body).toEqual(jasmine.objectContaining({ institution: 'i1', actif: false }));
  });
});
