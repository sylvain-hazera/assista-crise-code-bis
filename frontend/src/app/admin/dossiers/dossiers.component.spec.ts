import { TestBed } from '@angular/core/testing';
import { Subject, of, throwError } from 'rxjs';

import { DossiersComponent } from './dossiers.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { AuthService } from '../../auth/services/auth.service';
import { DossierService } from '../../services/dossier.service';
import { DossierCommentaireService } from '../../services/dossier-commentaire.service';
import { DocumentService } from '../../services/document.service';

describe('DossiersComponent — publier une mise à jour (22/12/2026)', () => {
  let composant: DossiersComponent;
  let commentaires: DossierCommentaireService;
  let documents: DocumentService;

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [DossiersComponent], providers: fournisseursDeTest() });
    spyOn(TestBed.inject(AuthService), 'getCurrentUser').and.returnValue({ id: 'u1' } as any);
    commentaires = TestBed.inject(DossierCommentaireService);
    documents = TestBed.inject(DocumentService);
    composant = TestBed.createComponent(DossiersComponent).componentInstance;
    composant.selectedDossier = { id: 'd1' } as any;
    spyOn(composant, 'reloadDossier');
  });

  it('un refus du serveur s\'affiche et la saisie reste', () => {
    spyOn(commentaires, 'create').and.returnValue(
      throwError(() => ({ status: 403, error: { detail: "Vous n'êtes pas participant de ce dossier." } })));
    const piece = spyOn(documents, 'create');
    composant.nouveauCommentaire = 'Consigne : couper le gaz.';
    composant.selectedFile = new File(['x'], 'photo.jpg', { type: 'image/jpeg' });

    composant.publierMiseAJour();

    expect(composant.erreurPublication).toContain('participant');
    expect(composant.nouveauCommentaire).toBe('Consigne : couper le gaz.');
    expect(composant.selectedFile).not.toBeNull();
    expect(piece).not.toHaveBeenCalled();
    expect(composant.reloadDossier).not.toHaveBeenCalled();
    expect(composant.publicationEnCours).toBeFalse();
  });

  it('le commentaire puis la pièce : la saisie se vide et le dossier est relu une fois tout enregistré', () => {
    const envoiPiece = new Subject<any>();
    spyOn(commentaires, 'create').and.returnValue(of({} as any));
    spyOn(documents, 'create').and.returnValue(envoiPiece.asObservable());
    composant.nouveauCommentaire = 'Photo du compteur.';
    composant.selectedFile = new File(['x'], 'photo.jpg', { type: 'image/jpeg' });

    composant.publierMiseAJour();
    composant.publierMiseAJour();                    // second clic pendant l'envoi : ignoré

    expect(commentaires.create).toHaveBeenCalledTimes(1);
    expect(composant.reloadDossier).not.toHaveBeenCalled();
    envoiPiece.next({});
    expect(composant.nouveauCommentaire).toBe('');
    expect(composant.selectedFile).toBeNull();
    expect(composant.reloadDossier).toHaveBeenCalledTimes(1);
  });

  it('la liste d\'un onglet quitté n\'écrase pas celle de l\'onglet affiché', () => {
    const service = TestBed.inject(DossierService);
    const lente = new Subject<any[]>();
    spyOn(service, 'getMaFile').and.returnValue(lente.asObservable());
    spyOn(service, 'getAll').and.returnValue(of([{ id: 'tous-1' }] as any));
    composant.setViewMode('ma_file');
    composant.setViewMode('tous');
    lente.next([{ id: 'file-1' }]);
    expect(composant.dossiers.map(d => d.id)).toEqual(['tous-1']);
  });
});
