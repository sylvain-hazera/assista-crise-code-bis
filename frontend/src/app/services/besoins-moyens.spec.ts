import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';

import { MoyensATrouverComponent } from '../admin/cellule-crise/moyens-a-trouver/moyens-a-trouver.component';
import { BesoinsDossierComponent } from '../shared/components/common/besoins-dossier/besoins-dossier.component';
import { Dossier } from '../shared/models/dossier.model';
import { BesoinATrouver, GroupeBesoin, LieuStock, trierTournee } from './besoins-moyens.service';

const ATELIER: LieuStock = { article: 'a1', designation: 'Sac de sable 20 kg', unite: 'pièce', depot: 'd1', depot_nom: 'Atelier', libre: 45 };

function besoin(id: string, champs: Partial<BesoinATrouver> = {}): BesoinATrouver {
  return { id, genre: 'MATERIEL', libelle: 'Sacs de sable', etiquette: '#sacs-de-sable', quantite: 20, urgent: false, precision: '', statut: 'DEMANDE',
           statut_libelle: 'À trouver', declare_le: '2027-01-01T20:00:00Z', dossier: 'x' + id, numero: 'D-' + id, titre: 'Cave', commune: 'Mios',
           priorite: 'NORMALE', equipe: null, equipe_nom: null, a_confirmer: false, proposition: null, ...champs };
}

describe('Les besoins de moyens (01/01/2027)', () => {
  let http: HttpTestingController;
  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [MoyensATrouverComponent, BesoinsDossierComponent],
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());

  it('mêle les missions dans une seule tournée, par priorité puis par ordre du chef', () => {
    const d = (numero: string, priorite: string, ordre: number) => ({ numero, priorite, ordre }) as Dossier;
    expect(trierTournee([d('a', 'BASSE', 0), d('b', 'NORMALE', 2), d('c', 'URGENTE', 9), d('e', 'NORMALE', 1)]).map(x => x.numero))
      .toEqual(['c', 'e', 'b', 'a']);
  });

  it('propose ce que le stock permet, et ne confie rien avant la validation', () => {
    const f = TestBed.createComponent(MoyensATrouverComponent);
    const groupe: GroupeBesoin = { cle: 'MATERIEL:sac sable', genre: 'MATERIEL', libelle: 'Sacs de sable', etiquette: '#sacs-de-sable', demande: 60,
      dossiers: 3, urgents: 0, libre: 45, servables: 2, lieux: [ATELIER],
      besoins: [besoin('1', { proposition: ATELIER }), besoin('2', { proposition: ATELIER }), besoin('3')] };
    f.componentRef.setInput('tableau', { groupes: [groupe], a_mettre_en_place: 0, missions: [] });
    f.componentRef.setInput('equipes', [{ id: 'e1', nom: 'Sable' }]);
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain('2 dossier(s) sur 3 peuvent être servis');
    f.nativeElement.querySelector('.tete').click();
    f.detectChanges();
    expect([...f.componentInstance.choix()]).toEqual(['1', '2']);
    expect(f.nativeElement.querySelector('.principal').disabled).toBeTrue();   // pas d'équipe choisie

    f.componentInstance.equipe = 'e1';
    f.componentInstance.servir(groupe);
    const appel = http.expectOne(r => r.url.endsWith('/besoins-moyens/servir/'));
    expect(appel.request.body).toEqual({
      lignes: [{ besoin: '1', article: 'a1', depot: 'd1', quantite: 20 }, { besoin: '2', article: 'a1', depot: 'd1', quantite: 20 }],
      equipe: 'e1', mission_titre: 'Mise en place : sacs de sable',
    });
    appel.flush({ servis: 2, dossiers: 2, equipe: 'Sable' });
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain("2 dossier(s) confié(s) à l'équipe Sable.");
  });

  it('garde la saisie et dit pourquoi quand le serveur refuse', async () => {
    const f = TestBed.createComponent(BesoinsDossierComponent);
    f.componentRef.setInput('dossier', { id: 'x1', numero: 'D-1', statut: 'EN_COURS', besoins_moyens: [] } as unknown as Dossier);
    f.componentRef.setInput('peutDeclarer', true);
    f.detectChanges();
    f.nativeElement.querySelector('.ouvrir').click();
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain('18 ou le 112');
    f.componentInstance.saisie.libelle = 'Sacs de sable';
    f.componentInstance.saisie.quantite = 20;
    const envoi = f.componentInstance.envoyerSaisie();
    const appel = http.expectOne(r => r.url.endsWith('/dossiers/x1/besoins/'));
    expect(appel.request.body.identifiant_client).toMatch(/^[0-9a-f-]{36}$/);
    appel.flush({ error: ['Ce dossier est clos.'] }, { status: 400, statusText: 'Bad Request' });
    await envoi;
    f.detectChanges();
    expect(f.nativeElement.textContent).toContain('Ce dossier est clos.');
    expect(f.componentInstance.ouvert()).toBeTrue();
  });
});
