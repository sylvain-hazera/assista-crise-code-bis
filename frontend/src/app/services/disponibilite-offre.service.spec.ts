import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { DisponibiliteOffreService } from './disponibilite-offre.service';
import { fournisseursDeTest } from '../testing/test-providers';

describe('DisponibiliteOffreService', () => {
  let service: DisponibiliteOffreService;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    service = TestBed.inject(DisponibiliteOffreService);
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());

  it('demande les créneaux de nombreuses offres par lots, pour ne pas dépasser la longueur d\'adresse', () => {
    const ids = Array.from({ length: 130 }, (_, i) => `00000000-0000-0000-0000-${String(i).padStart(12, '0')}`);
    let recus: unknown[] = [];
    service.getByOffers(ids).subscribe(r => recus = r);
    const demandes = http.match(r => r.url.endsWith('/disponibilites-offres/'));
    expect(demandes.length).toBe(3);
    demandes.forEach(d => expect(d.request.urlWithParams.length).toBeLessThan(3000));
    expect(demandes.map(d => d.request.params.get('offer__in')!.split(',').length)).toEqual([60, 60, 10]);
    demandes.forEach((d, i) => d.flush([{ id: `c${i}` }]));
    expect(recus.length).toBe(3);
  });

  it('ne demande rien sans offre', () => {
    let recus: unknown[] = ['pas encore'];
    service.getByOffers([]).subscribe(r => recus = r);
    expect(recus).toEqual([]);
  });
});
