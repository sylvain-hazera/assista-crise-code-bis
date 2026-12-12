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
      { code: 'DECIDER', titre: 'Qui décide', pourquoi: '', minutes: 10, route: '/admin/pcs-organisation', fait: true, reste: '' },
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
    http.expectOne(r => r.url.endsWith('/demarrage-pcs/')).flush(etat);
    fixture.detectChanges();
    expect(fixture.componentInstance.prochaine?.code).toBe('ASTREINTE');
    const prochaine = fixture.nativeElement.querySelector('li.prochaine');
    expect(prochaine.textContent).toContain('Faire maintenant');
    expect(fixture.nativeElement.querySelectorAll('li.fait').length).toBe(1);
  });
});
