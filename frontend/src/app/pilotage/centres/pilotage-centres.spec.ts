import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { ActivatedRoute, convertToParamMap } from '@angular/router';
import { fournisseursDeTest } from '../../testing/test-providers';
import { environment } from '../../../environments/environment';
import { CentrePilotage, PilotageService } from '../pilotage.service';
import { PilotageCentresComponent, niveauJauge } from './pilotage-centres.component';
import { PilotageCentreComponent } from './pilotage-centre.component';

const api = environment.apiUrl;
const attendre = (ms = 20) => new Promise(r => setTimeout(r, ms));
const centre = (champs: Partial<CentrePilotage> = {}): CentrePilotage => ({
  id: 'p1', nom: 'Gymnase', type: 'HEBERGEMENT', type_libelle: "Centre d'accueil des personnes", etat: 'OUVERT',
  ouvert_le: '2026-11-23T08:00:00Z', ferme_le: null,
  occupation: { presents: 9, capacite: 10, taux: 0.9, presque_plein: true, plein: false,
                par_type: [{ type: 'EVACUE', libelle: 'Personne évacuée', nombre: 7 }], arrivees_24h: 12, departs_24h: 3 },
  manques: [{ article: 'Eau (pack)', niveau: 'FAIBLE' }], equipes: [{ id: 't1', nom: 'Gymnase', effectif: 4 }],
  sur_place_creneau: 2, responsables: [{ nom: 'Camille', telephone: '0600000000' }], peut_gerer: true, accepte_animaux: false,
  ...champs,
});

describe('Pilotage — centres (23/11/2026)', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    localStorage.removeItem('pilotage-crise');
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest(),
      { provide: ActivatedRoute, useValue: { snapshot: { paramMap: convertToParamMap({ id: 'p1' }), queryParamMap: convertToParamMap({ onglet: 'registre' }) } } }] });
    http = TestBed.inject(HttpTestingController);
  });

  it('la jauge passe à l\'orange à 90 %, au rouge plein', () => {
    expect(niveauJauge(centre())).toBe('presque');
    expect(niveauJauge(centre({ occupation: { ...centre().occupation, presque_plein: false, taux: 0.5 } }))).toBe('ok');
    expect(niveauJauge(centre({ occupation: { ...centre().occupation, plein: true } }))).toBe('plein');
    expect(niveauJauge(centre({ occupation: { ...centre().occupation, capacite: null } }))).toBe('inconnu');
  });

  it('la liste : orientation, jauge, manques, et l\'admission complète par le secrétariat du site', async () => {
    const pilotage = TestBed.inject(PilotageService);
    pilotage.choisir('c1');
    const fixture = TestBed.createComponent(PilotageCentresComponent);
    fixture.detectChanges();
    const liste = { crise: 'c1', alertes: 1, centres: [centre()],
                    orientation: { cherchent_un_centre: { declarations: 2, personnes: 5 }, relogement: { en_recherche: 3, heberges: 1, reloges: 0 } } };
    http.expectOne(r => r.url === `${api}/pilotage/centres/`).flush(liste);
    fixture.detectChanges();
    const texte = fixture.nativeElement.textContent as string;
    expect(texte).toContain('cherchent un centre');
    expect(texte).toContain('Eau (pack)');
    expect(fixture.nativeElement.querySelector('.jauge').getAttribute('data-niveau')).toBe('presque');
    expect(pilotage.alertesCentres()).toBe(1);

    // « + Admission » ouvre le secrétariat du site, à l'identique (famille, adultes, enfants, référent…).
    fixture.componentInstance.ouvrirArrivee(centre());
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('app-point-secretariat-modal')).not.toBeNull();
    http.expectOne(r => r.url.includes('registre-presences')).flush([]);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Famille');
    expect(fixture.nativeElement.textContent).toContain('Groupe');
    // L'admission d'abord, les présents ensuite.
    const formulaire = fixture.nativeElement.querySelector('form.secretariat-form');
    const presents = fixture.nativeElement.querySelector('.headcount');
    expect(formulaire.compareDocumentPosition(presents) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(fixture.nativeElement.textContent).toContain('Régime alimentaire');
    // Sans contact : avertissement visible, rien n'est envoyé (24/11/2026).
    const modale = fixture.debugElement.query(d => d.name === 'app-point-secretariat-modal').componentInstance;
    modale.form.patchValue({ prenom_referent: 'Jean', nom_referent: 'Dupond', contact_referent: '' });
    formulaire.dispatchEvent(new Event('submit'));
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.erreur-text').textContent).toContain('un email ou un téléphone');
    expect(fixture.nativeElement.querySelectorAll('input.manquant').length).toBe(2);
    http.expectNone(r => r.method === 'POST');
    // La case « aucun email communiqué à l'entrée » débloque l'admission…
    modale.form.patchValue({ contact_non_communique: true });
    formulaire.dispatchEvent(new Event('submit'));
    fixture.detectChanges();
    const envoi = http.expectOne(r => r.method === 'POST' && r.url.includes('declarations-securite'));
    expect(envoi.request.body.contact_non_communique).toBeTrue();
    expect(envoi.request.body.contact_referent).toBe('');
    expect(envoi.request.body.telephone_referent).toBe('');
    envoi.flush({ id: 'd1' });
    http.expectOne(r => r.url.includes('registre-presences')).flush([
      { id: 'r1', point: 'p1', type_personne: 'EVACUE', type_personne_libelle: 'Personne évacuée', nom: 'Jean Dupond',
        nombre: 1, date_arrivee: '2026-11-24T08:00:00Z', date_depart: null, enregistre_par: null,
        declaration: 'd1', contact_a_completer: true, email_manquant: true, telephone_manquant: true },
    ]);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('contact à compléter');
    // … et l'email s'ajoute ensuite depuis la liste des présents.
    const ajouter = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find(b => b.textContent?.includes('Compléter le contact'))!;
    ajouter.click();
    fixture.detectChanges();
    // Les deux lignes sont toujours proposées ; ici, seul le téléphone de la famille est donné.
    expect(fixture.nativeElement.querySelector('.ligne-contact input[type="email"]')).not.toBeNull();
    expect(fixture.nativeElement.querySelector('.ligne-contact input[type="tel"]')).not.toBeNull();
    modale.telephoneSaisi = '06 12 34 56 78';
    modale.enregistrerContact(modale.presents[0]);
    const complement = http.expectOne(`${api}/declarations-securite/d1/contact/`);
    expect(complement.request.body).toEqual({ telephone_referent: '06 12 34 56 78' });
    complement.flush({ id: 'd1', contact_a_completer: false });
    // Email et téléphone renseignés : « Modifier le contact », les deux lignes restent là pour corriger.
    http.expectOne(r => r.url.includes('registre-presences')).flush([
      { id: 'r1', point: 'p1', type_personne: 'EVACUE', type_personne_libelle: 'Personne évacuée', nom: 'Jean Dupond',
        nombre: 1, date_arrivee: '2026-11-24T08:00:00Z', date_depart: null, enregistre_par: null,
        declaration: 'd1', contact_a_completer: false, email_manquant: false, telephone_manquant: false },
    ]);
    fixture.detectChanges();
    const modifier = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find(b => b.textContent?.includes('Modifier le contact'))!;
    expect(modifier).toBeTruthy();
    modifier.click();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.ligne-contact input[type="email"]').getAttribute('placeholder')).toContain('déjà renseigné');
    expect(fixture.nativeElement.querySelector('.ligne-contact input[type="tel"]').getAttribute('placeholder')).toContain('déjà renseigné');
    fixture.componentInstance.fermerSecretariat();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('app-point-secretariat-modal')).toBeNull();
    fixture.destroy();
  });

  it('un centre « prévu » qui accueille déjà propose son ouverture', () => {
    TestBed.inject(PilotageService).choisir('c1');
    const fixture = TestBed.createComponent(PilotageCentresComponent);
    fixture.detectChanges();
    http.expectOne(r => r.url === `${api}/pilotage/centres/`).flush({ crise: 'c1', alertes: 1,
      centres: [centre({ etat: 'PREVU', ouverture_a_proposer: true })],
      orientation: { cherchent_un_centre: { declarations: 0, personnes: 0 }, relogement: { en_recherche: 0, heberges: 0, reloges: 0 } } });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.a-ouvrir').textContent).toContain('sans être déclaré ouvert');
    expect(fixture.nativeElement.querySelector('.gestes button').textContent).toContain('Ouvrir');
    fixture.destroy();
  });

  it('le détail : registre, puis une sortie', async () => {
    const fixture = TestBed.createComponent(PilotageCentreComponent);
    fixture.detectChanges();
    const detail = { ...centre(), adresse: null, mouvements: [], stock: [], planning: [],
      registre: [{ id: 'r1', type: 'EVACUE', libelle: 'Personne évacuée', nombre: 4, arrivee: '2026-11-23T09:00:00Z', nom: 'Famille Durand', commentaire: null }],
      categories: [{ type: 'EVACUE', libelle: 'Personne évacuée' }] };
    http.expectOne(`${api}/pilotage/centres/p1/`).flush(detail);
    await attendre();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Famille Durand');
    const promesse = fixture.componentInstance.sortie('r1');
    http.expectOne(`${api}/registre-presences/r1/sortie/`).flush({});
    await attendre();
    http.expectOne(`${api}/pilotage/centres/p1/`).flush({ ...detail, registre: [] });
    await promesse;
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Personne n\'est enregistré');
    fixture.destroy();
  });
});
