import { ComponentFixture, TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';

import { CriseDemarrageComponent } from './crise-demarrage.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { PointOperationnelService } from '../../services/point-operationnel.service';
import { TeamService } from '../../services/team.service';
import { NotificationAlertePCSService } from '../../services/notification-alerte-pcs.service';
import { NotificationAlertePCS } from '../../shared/models/notification-alerte-pcs.model';

describe('CriseDemarrageComponent — reprise après un échec (22/12/2026)', () => {
  let composant: CriseDemarrageComponent;
  let fixture: ComponentFixture<CriseDemarrageComponent>;
  let points: PointOperationnelService;

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [CriseDemarrageComponent], providers: fournisseursDeTest() });
    points = TestBed.inject(PointOperationnelService);
    // Pas de detectChanges : ngOnInit (lectures de la crise) n'est pas l'objet de ces essais.
    fixture = TestBed.createComponent(CriseDemarrageComponent);
    composant = fixture.componentInstance;
    composant.criseId = 'c1';
    composant.pointTypes = [
      { id: 't-cellule', code: 'CELLULE_CRISE', libelle: 'Cellule de crise' },
      { id: 't-accueil', code: 'CENTRE_ACCUEIL', libelle: "Centre d'accueil" },
    ] as any;
    const [cellule, accueil] = composant.etapes;
    Object.assign(cellule, { pointTypeCode: 'CELLULE_CRISE', nom: 'Mairie', latitude: 45, longitude: 4, adresse: '1 place' });
    Object.assign(accueil, { pointTypeCode: 'CENTRE_ACCUEIL', nom: 'Salle des fêtes', latitude: 45, longitude: 4, adresse: '2 rue' });
    composant.etapes = [cellule, accueil];
  });

  it('un second essai ne recrée que le point qui a échoué', () => {
    const creer = spyOn(points, 'create').and.callFake((corps: any) =>
      corps.nom === 'Mairie' ? of({ id: 'p1', nom: 'Mairie' } as any) : throwError(() => ({ status: 502 })));

    composant.terminerEtapePoints();

    expect(composant.step).toBe(1);
    expect(composant.errorMessage).toContain('Salle des fêtes');
    expect(composant.errorMessage).not.toContain('« Mairie »');
    expect(composant.etapes[0].dejaEnPlace).toBeTrue();

    creer.calls.reset();
    creer.and.returnValue(of({ id: 'p2', nom: 'Salle des fêtes' } as any));
    composant.terminerEtapePoints();

    expect(creer).toHaveBeenCalledTimes(1);
    expect(creer.calls.mostRecent().args[0]).toEqual(jasmine.objectContaining({ nom: 'Salle des fêtes' }));
    expect(composant.step).toBe(2);
  });

  it('une équipe qui n\'a pas pu être affectée garde l\'assistant à l\'étape 2 et nomme le point', () => {
    const [cellule, accueil] = composant.etapes;
    Object.assign(cellule, { cree: true, point: { id: 'p1' }, equipeId: 'eq-1' });
    Object.assign(accueil, { cree: true, point: { id: 'p2' }, equipeId: 'eq-2' });
    composant.step = 2;
    spyOn(composant as any, 'chargerContexteEquipe');
    spyOn(points, 'update').and.callFake((id: string) =>
      id === 'p1' ? of({ id: 'p1', equipe: 'eq-1' } as any) : throwError(() => ({ status: 502 })));
    const lier = spyOn(TestBed.inject(TeamService), 'assignerCrise').and.returnValue(of({} as any));

    composant.terminerEtapeEquipes();

    expect(lier).toHaveBeenCalledWith('eq-1', 'c1');
    expect(composant.step).toBe(2);
    expect(composant.errorMessage).toContain('Salle des fêtes');
    expect(composant.saving).toBeFalse();
  });

  it('un interlocuteur muet se relance ; celui qui a répondu montre sa réponse, sans relance', () => {
    const service = TestBed.inject(NotificationAlertePCSService);
    const ligne = (champs: Partial<NotificationAlertePCS>) => ({ id: 'n1', nom_snapshot: 'SDIS 42', organisme_snapshot: '',
      canal_tente: 'EMAIL', statut: 'ENVOYE_AUTO', nombre_envois: 1, date_envoi_auto: '2026-12-31T10:00:00Z',
      peut_relancer: true, ...champs }) as NotificationAlertePCS;
    composant.messagePCS = 'Plan activé.';
    composant.notificationsPCS = [ligne({}), ligne({ id: 'n2', nom_snapshot: 'Préfecture', statut: 'CONFIRME_PAR_CONTACT',
      peut_relancer: false, reponse_contact: 'MERCI_RAPPELER', commentaire_contact: 'Avant midi' })];
    const envoyer = spyOn(service, 'envoyerLot').and.returnValue(of({ traitees: 1, ignorees: 0, notifications: [ligne({ nombre_envois: 2 })] }));
    fixture.detectChanges();
    composant.criseId = 'c1';   // ngOnInit l'a relu dans la route, vide ici
    const lignes = fixture.nativeElement.querySelectorAll('.pcs-liste li');
    expect(lignes[0].textContent).toContain('1 envoi, dernier le');
    expect(lignes[0].textContent).toContain('Marquer prévenu');
    expect(lignes[1].textContent).toContain('Merci de rappeler');
    expect(lignes[1].textContent).toContain('Avant midi');
    expect(lignes[1].querySelector('button')).toBeNull();

    lignes[0].querySelector('button').click();
    expect(envoyer).toHaveBeenCalledWith('c1', ['n1'], 'Plan activé.', true);
    expect(composant.notificationsPCS[0].nombre_envois).toBe(2);

    envoyer.and.returnValue(of({ traitees: 0, ignorees: 1, notifications: [ligne({ nombre_envois: 2 })] }));
    composant.relancerPCS(composant.notificationsPCS[0]);
    expect(composant.erreurEnvoiPCS).toContain('moins de cinq minutes');
  });
});
