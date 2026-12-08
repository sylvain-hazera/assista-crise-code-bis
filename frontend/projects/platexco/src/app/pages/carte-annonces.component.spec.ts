import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { Annonce } from '../platexco.service';
import { CarteAnnoncesComponent, grouperParCollectivite } from './carte-annonces.component';

function annonce(id: string, collectivite: string, position: [number, number] | null, chezNous = false): Annonce {
  return {
    id, institution: { id: collectivite, nom: `Mairie ${collectivite}`, commune_nom: null, departement_code: '33' },
    type: 'PRET', type_libelle: 'Prêt', nature: 'OBJET', nature_libelle: 'Objet',
    categorie: 'ENGINS', categorie_libelle: 'Engins', titre: `Annonce ${id}`, description: '', quantite: '',
    etoiles: 3, contrepartie_souhaitee: '', disponibilite: 'IMMEDIATE', delai_jours: null,
    contact_nom: '', contact_fonction: '', contact_telephone: '', contact_email: null,
    etat: 'PUBLIEE', cree_le: '', publiee_le: null, photos: [], creneaux: [],
    distance_km: null, position, est_a_nous: chezNous,
    mobilisable_crise: false, lieu_stockage: null, lieu_stockage_nom: null, lieu_stockage_adresse: null, contact: null,
  } as Annonce;
}

describe('Carte des annonces', () => {
  it('regroupe les annonces par collectivité, au centre de sa commune', () => {
    const groupes = grouperParCollectivite([
      annonce('1', 'bordeaux', [-0.579, 44.837]),
      annonce('2', 'bordeaux', [-0.579, 44.837]),
      annonce('3', 'libourne', [-0.243, 44.915], true),
    ]);
    expect(groupes.length).toBe(2);
    expect(groupes[0].annonces.map(a => a.id)).toEqual(['1', '2']);
    expect(groupes[1].chezNous).toBeTrue();
  });

  it('laisse de côté les annonces sans commune connue, et le dit', () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
    const f = TestBed.createComponent(CarteAnnoncesComponent);
    f.componentRef.setInput('annonces', [annonce('1', 'bordeaux', [-0.579, 44.837]), annonce('2', 'lille', null)]);
    f.detectChanges();
    expect(f.componentInstance.groupes().length).toBe(1);
    expect((f.nativeElement as HTMLElement).textContent).toContain('1 annonce sans commune connue');
  });
});
