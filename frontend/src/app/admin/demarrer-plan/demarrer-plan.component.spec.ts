import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';

import { Demarrage, DemarrerPlanComponent } from './demarrer-plan.component';

describe('DemarrerPlanComponent', () => {
  let fixture: ComponentFixture<DemarrerPlanComponent>;
  let http: HttpTestingController;

  const etat: Demarrage = {
    collectivite: 'Mairie de Pleyben', faites: 1, minutes_restantes: 60, manques_plan_complet: 12,
    etapes: [
      { code: 'DECIDER', titre: 'Qui décide', pourquoi: '', minutes: 10, route: '/admin/pcs-organisation', fait: true, reste: '',
        etat: '3 alerte(s) active(s) sur 21.' },
      { code: 'ASTREINTE', titre: 'Qui répond la nuit', pourquoi: '', minutes: 10, route: '/admin/pcs-astreinte', fait: false,
        reste: "Aucune astreinte n'est organisée" },
      { code: 'ANNUAIRE', titre: 'Qui appeler', pourquoi: '', minutes: 10, route: '/admin/pcs-annuaire', fait: false, reste: 'x' },
    ],
  };

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [DemarrerPlanComponent],
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    }).compileComponents();
    fixture = TestBed.createComponent(DemarrerPlanComponent);
    http = TestBed.inject(HttpTestingController);
    fixture.detectChanges();
  });

  it("propose la première étape qui reste", () => {
    http.expectOne(r => r.url.endsWith('/demarrage-pcs/amorcage/')).flush({ amorcage: null });
    http.expectOne(r => r.url.endsWith('/demarrage-pcs/')).flush(etat);
    fixture.detectChanges();
    expect(fixture.componentInstance.prochaine?.code).toBe('ASTREINTE');
    const prochaine = fixture.nativeElement.querySelector('li.prochaine');
    expect(prochaine.textContent).toContain('Faire maintenant');
    expect(fixture.nativeElement.querySelectorAll('li.fait').length).toBe(1);
    expect(fixture.nativeElement.querySelector('li.fait').textContent).toContain('3 alerte(s) active(s) sur 21.');
  });

  it("propose de préparer la commune puis montre l'avancement", () => {
    http.expectOne(r => r.url.endsWith('/demarrage-pcs/amorcage/')).flush({ amorcage: null });
    http.expectOne(r => r.url.endsWith('/demarrage-pcs/')).flush(etat);
    fixture.detectChanges();
    const bouton: HTMLButtonElement = fixture.nativeElement.querySelector('.amorcage button');
    expect(bouton.textContent).toContain('Préparer ma commune');
    bouton.click();
    const post = http.expectOne(r => r.method === 'POST' && r.url.endsWith('/demarrage-pcs/amorcage/'));
    post.flush({ amorcage: { id: 'a1', debut: '2026-12-15', fin: null, interrompu: false, etapes: [
      { code: 'annuaire', libelle: 'Annuaire de crise', statut: 'TERMINEE' },
      { code: 'risques', libelle: 'Risques connus', statut: 'EN_COURS' },
    ] } });
    fixture.detectChanges();
    expect(fixture.componentInstance.enCours).toBeTrue();
    expect(fixture.nativeElement.querySelectorAll('.sources li').length).toBe(2);
    expect(fixture.nativeElement.querySelector('.amorcage button')).toBeNull();
    fixture.destroy();
  });

  it("n'affiche rien pour une collectivité qui n'est pas une mairie", () => {
    http.expectOne(r => r.url.endsWith('/demarrage-pcs/amorcage/')).flush({}, { status: 403, statusText: 'Forbidden' });
    http.expectOne(r => r.url.endsWith('/demarrage-pcs/')).flush(etat);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.amorcage')).toBeNull();
  });
});
