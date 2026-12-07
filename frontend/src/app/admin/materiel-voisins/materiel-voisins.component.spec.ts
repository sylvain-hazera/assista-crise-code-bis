import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { of } from 'rxjs';
import { CrisisService } from '../../services/crisis.service';
import { MaterielVoisinsComponent } from './materiel-voisins.component';

describe('MaterielVoisinsComponent', () => {
  it('demande à Platexco le matériel autour de la première crise en cours', () => {
    TestBed.configureTestingModule({
      imports: [MaterielVoisinsComponent],
      providers: [
        provideHttpClient(), provideHttpClientTesting(),
        { provide: CrisisService, useValue: { getAll: () => of([
          { id: 'close', name: 'Close', end_date: '2026-11-01' },
          { id: 'crue', name: 'Crue de la Dordogne', end_date: null },
        ]) } },
      ],
    });
    const f = TestBed.createComponent(MaterielVoisinsComponent);
    f.detectChanges();
    const http = TestBed.inject(HttpTestingController);
    const req = http.expectOne(r => r.url.endsWith('/platexco/entraide-crise/'));
    expect(req.request.params.get('crise')).toBe('crue');
    req.flush([{ id: 'a1', titre: 'Groupe électrogène', type: 'PRET', type_libelle: 'Prêt', categorie_libelle: 'Engins',
      nature_libelle: 'Objet', quantite: '', etoiles: 4, description: '', institution: { nom: 'Mairie de Bordeaux' },
      distance_km: 29.5, contact_nom: 'Services techniques', contact_fonction: '', contact_telephone: '05 57 00 00 00',
      contact_email: null }]);
    f.detectChanges();
    const texte = (f.nativeElement as HTMLElement).textContent ?? '';
    expect(texte).toContain('Groupe électrogène');
    expect(texte).toContain('29.5 km');
    expect(texte).not.toContain('Close');
    http.verify();
  });
});
