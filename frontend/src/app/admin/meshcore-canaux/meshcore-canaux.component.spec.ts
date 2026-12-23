import { TestBed } from '@angular/core/testing';
import { Subject, throwError } from 'rxjs';

import { MeshcoreCanauxComponent } from './meshcore-canaux.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { CanalMeshCoreService } from '../../services/canal-meshcore.service';
import { CanalMeshCore, MessageCanalMeshCore } from '../../shared/models/canal-meshcore.model';

/**
 * La messagerie radio : le fil affiché doit toujours être celui du canal dont le titre est à
 * l'écran (on répond dans le champ du canal sélectionné), et un message ne part qu'une fois.
 */
describe('MeshcoreCanauxComponent', () => {
  let composant: MeshcoreCanauxComponent;
  let canaux: CanalMeshCoreService;

  const canal = (id: string) => ({ id, nom: id } as unknown as CanalMeshCore);
  const message = (id: string) => ({ id, contenu: id, direction: 'ENTRANT' } as unknown as MessageCanalMeshCore);

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [MeshcoreCanauxComponent], providers: fournisseursDeTest() });
    // Pas de detectChanges : ni chargement initial, ni minuterie de relève.
    composant = TestBed.createComponent(MeshcoreCanauxComponent).componentInstance;
    canaux = TestBed.inject(CanalMeshCoreService);
  });

  it('ignore la réponse d’un canal quitté entre-temps', () => {
    const reponses: Record<string, Subject<MessageCanalMeshCore[]>> = { equipe: new Subject(), alerte: new Subject() };
    spyOn(canaux, 'getMessages').and.callFake((id: string) => reponses[id]);

    composant.selectionnerCanal(canal('equipe'));
    composant.selectionnerCanal(canal('alerte'));
    reponses['alerte'].next([message('du canal alerte')]);
    reponses['equipe'].next([message('du canal equipe')]);      // la réponse lente arrive après

    expect(composant.messagesCanal.map(m => m.id)).toEqual(['du canal alerte']);
  });

  it('vide le fil dès le changement de canal', () => {
    spyOn(canaux, 'getMessages').and.returnValue(new Subject<MessageCanalMeshCore[]>());
    composant.messagesCanal = [message('ancien')];

    composant.selectionnerCanal(canal('alerte'));

    expect(composant.messagesCanal).toEqual([]);
  });

  it('deux appuis sur Entrée n’émettent le message qu’une fois', () => {
    spyOn(canaux, 'getMessages').and.returnValue(new Subject<MessageCanalMeshCore[]>());
    const reponse = new Subject<MessageCanalMeshCore>();
    const envoi = spyOn(canaux, 'envoyerMessage').and.returnValue(reponse);
    composant.selectionnerCanal(canal('equipe'));
    composant.nouveauMessage = 'Bien reçu';

    composant.envoyer();
    composant.envoyer();

    expect(envoi).toHaveBeenCalledTimes(1);
    reponse.next(message('envoye'));
    expect(composant.envoiEnCours).toBeFalse();
    expect(composant.nouveauMessage).toBe('');
    expect(composant.messagesCanal.map(m => m.id)).toEqual(['envoye']);
  });

  it('signale la relève en panne après deux échecs de suite, et s’efface à la première réussite', () => {
    const lecture = spyOn(canaux, 'getMessages').and.returnValue(throwError(() => ({ status: 502 })));
    const conversation = { type: 'canal' as const, canal: canal('equipe') };
    composant.conversationSelectionnee = conversation;

    composant.chargerMessages(conversation, false);
    expect(composant.alerteReleve).toBe('');
    composant.chargerMessages(conversation, false);
    expect(composant.alerteReleve).toContain('Relève des messages impossible depuis');

    const reprise = new Subject<MessageCanalMeshCore[]>();
    lecture.and.returnValue(reprise);
    composant.chargerMessages(conversation, false);
    reprise.next([]);
    expect(composant.alerteReleve).toBe('');
  });
});
