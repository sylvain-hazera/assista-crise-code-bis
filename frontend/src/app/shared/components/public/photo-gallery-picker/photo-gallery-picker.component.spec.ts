import { TestBed } from '@angular/core/testing';

import { PhotoGalleryPickerComponent } from './photo-gallery-picker.component';

function choix(...fichiers: File[]): Event {
  return { target: { files: fichiers, value: 'x' } } as unknown as Event;
}

function fichier(taille: number, nom = 'photo.jpg', type = 'image/jpeg'): File {
  return new File([new Uint8Array(taille)], nom, { type });
}

describe('PhotoGalleryPickerComponent', () => {
  let composant: PhotoGalleryPickerComponent;
  let emis: File[][];

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [PhotoGalleryPickerComponent] });
    composant = TestBed.createComponent(PhotoGalleryPickerComponent).componentInstance;
    emis = [];
    composant.selectionChanged.subscribe(f => emis.push(f));
  });

  afterEach(() => composant.ngOnDestroy());

  it('réduit une photo lourde au lieu de la refuser', async () => {
    const reduite = fichier(1000, 'cave.jpg');
    composant.alleger = jasmine.createSpy('alleger').and.resolveTo(reduite);
    await composant.onFilesSelected(choix(fichier(6 * 1024 * 1024)));
    expect(composant.errorMessage).toBe('');
    expect(emis.at(-1)).toEqual([reduite]);
    expect(composant.preparation).toBeFalse();
  });

  it('refuse, en le disant, une photo restée trop lourde', async () => {
    const lourde = fichier(6 * 1024 * 1024);
    composant.alleger = () => Promise.resolve(lourde);
    await composant.onFilesSelected(choix(lourde));
    expect(composant.photos.length).toBe(0);
    expect(composant.errorMessage).toContain('5 Mo');
  });

  it('garde la première photo comme principale et la rend en tête', async () => {
    const a = fichier(10, 'a.jpg');
    const b = fichier(10, 'b.jpg');
    composant.alleger = f => Promise.resolve(f);
    await composant.onFilesSelected(choix(a, b));
    expect(emis.at(-1)).toEqual([a, b]);
    composant.setPrincipale(1);
    expect(emis.at(-1)).toEqual([b, a]);
  });

  it('refuse un fichier qui n\'est pas une image', async () => {
    composant.alleger = f => Promise.resolve(f);
    await composant.onFilesSelected(choix(fichier(10, 'note.pdf', 'application/pdf')));
    expect(composant.photos.length).toBe(0);
    expect(composant.errorMessage).toContain('images valides');
  });
});
