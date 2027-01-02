import { ComponentFixture, TestBed } from '@angular/core/testing';

import { ReportingComponent } from './reporting.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { of, Subject } from 'rxjs';
import { RequestService } from '../../services/request.service';
import { ExportSignalementsService } from '../../services/export-signalements.service';
import { TeamService } from '../../services/team.service';

describe('ReportingComponent', () => {
  let component: ReportingComponent;
  let fixture: ComponentFixture<ReportingComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: fournisseursDeTest(),
      imports: [ReportingComponent]
    })
    .compileComponents();

    fixture = TestBed.createComponent(ReportingComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it('élargit par défaut les offres à 15 km autour de ma zone, pas les demandes', () => {
    expect(component.echelle).toBe('rayon');
    expect(component.rayonKm).toBe(15);
    const offres = (component as any).buildEchelleParams(true);
    const demandes = (component as any).buildEchelleParams(false);
    expect(offres).toEqual({ scope: 'zone', rayon_km: '15' });
    expect(demandes).toEqual({ scope: 'zone' });
  });

  it("affecte une offre par l'action dédiée, jamais par un PATCH de l'équipe", () => {
    const equipes = TestBed.inject(TeamService);
    const equipe = { id: 'eq-1', name: 'Services techniques', assigned_offer_ids: [], member_ids: [] } as any;
    const assigner = spyOn(equipes, 'assignerRessource').and.returnValue(of(equipe));
    const patch = spyOn(equipes, 'patch');
    component.teams = [equipe];
    component.selectedRow = { id: 'offre-1', kind: 'Offer' } as any;
    component.assignTeamId = 'eq-1';
    component.submitAssignTeam();
    expect(assigner).toHaveBeenCalledWith('eq-1', 'offre-1');
    expect(patch).not.toHaveBeenCalled();
  });

  it('un second clic pendant l\'envoi ne crée pas une seconde mission', () => {
    const demandes = TestBed.inject(RequestService);
    const reponse = new Subject<{ mission: string; dossiers_created: string[]; already_assigned: string[] }>();
    const affecter = spyOn(demandes, 'bulkAssignMission').and.returnValue(reponse);
    component.toggleRowSelection({ id: 'd1', kind: 'Request', crisis: 'c1' } as any);
    component.bulkTeamIdForRequests = 'eq-1';
    component.bulkMissionMode = 'new';
    component.bulkNewMissionTitre = 'Pompage rue du Port';

    component.submitBulkRequestMission();
    component.submitBulkRequestMission();      // double clic sur liaison lente

    expect(affecter).toHaveBeenCalledTimes(1);
    expect(component.gesteEnCours).toBeTrue();
    reponse.next({ mission: 'm1', dossiers_created: ['x'], already_assigned: [] });
    reponse.complete();
    expect(component.gesteEnCours).toBeFalse();
  });

  it('l\'export d\'une ligne neutralise une formule déposée par le public', async () => {
    let fichier: Blob | null = null;
    spyOn(URL, 'createObjectURL').and.callFake((b: Blob | MediaSource) => { fichier = b as Blob; return 'blob:essai'; });
    spyOn(URL, 'revokeObjectURL');
    spyOn(HTMLAnchorElement.prototype, 'click');

    (component as any).ecrireLigneCSV({
      id: 'abcdefgh-1', kind: 'Request', title: '=HYPERLINK("http://exemple.invalid";"Voir")',
      contact: 'Jean "le Grand"', email: 'j@exemple.invalid', telephone: '+33600000000',
      status: 'Nouveau', date: '2026-12-22T10:00:00Z', latitude: -0.57, longitude: 44.8,
    });

    const texte = await (fichier as unknown as Blob).text();
    const ligne = texte.split('\n')[1];
    expect(ligne).toContain(`"'=HYPERLINK(""http://exemple.invalid"";""Voir"")"`);
    expect(ligne).toContain(`"Jean ""le Grand"""`);
    expect(ligne).toContain(`"'+33600000000"`);
    expect(ligne).toContain('"-0.57"');          // un nombre n'est pas un texte saisi
  });

  it('choisir un motif mène aux demandes, et le filtre ne touche pas les autres onglets', () => {
    component.choisirMotif('t-inond');
    expect(component.filterKind).toBe('Request');
    expect((component as any).buildParams('Request')['motif_demande']).toBe('t-inond');
    expect((component as any).buildParams('Information')['motif_demande']).toBeUndefined();
    component.changeKind('Offer');
    expect(component.filterMotif).toBe('ALL');
  });

  it('exporte le tableau complet du serveur, avec les filtres affichés', () => {
    const exporter = spyOn(TestBed.inject(ExportSignalementsService), 'exporter').and.returnValue(new Subject<Blob>());
    expect(component.exportComplet).toBeFalse();
    component.choisirMotif('t-inond');
    component.filterCommune = 'Mios';
    component.sortField = 'contact';
    component.sortAsc = true;
    component.exporterTableau('pdf');
    component.exporterTableau('pdf');   // second clic pendant la préparation : rien de plus
    expect(exporter).toHaveBeenCalledOnceWith(jasmine.objectContaining({
      genres: 'Request', sortie: 'pdf', motif_demande: 't-inond', commune: 'Mios', tri: 'nom', sens: 'asc', scope: 'zone',
    }));
  });

  it('corrige le motif de la sélection, puis la vide', () => {
    const corriger = spyOn(TestBed.inject(RequestService), 'changerMotif').and.returnValue(of({ modifiees: 1 }));
    component.motifs = [{ id: 't-inond', type: 'Maison inondée' } as any];
    component.toggleRowSelection({ id: 'd1', kind: 'Request', crisis: 'c1' } as any);
    component.changerMotif(['d1']);
    expect(corriger).not.toHaveBeenCalled();   // aucun motif choisi
    component.motifAChoisir = 't-inond';
    component.changerMotif(['d1']);
    expect(corriger).toHaveBeenCalledOnceWith(['d1'], 't-inond');
    expect(component.selectedRequestIds.size).toBe(0);
  });
});
