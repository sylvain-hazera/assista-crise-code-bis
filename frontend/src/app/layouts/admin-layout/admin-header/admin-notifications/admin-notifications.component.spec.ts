import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';

import { AdminNotificationsComponent } from './admin-notifications.component';

describe('AdminNotificationsComponent', () => {
  let component: AdminNotificationsComponent;
  let fixture: ComponentFixture<AdminNotificationsComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [AdminNotificationsComponent],
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    })
    .compileComponents();

    fixture = TestBed.createComponent(AdminNotificationsComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it('la cloche demande au layout d\'inverser l\'état', () => {
    const emis: boolean[] = [];
    component.ouvertChange.subscribe(v => emis.push(v));
    component.basculer();
    fixture.componentRef.setInput('ouvert', true);
    component.basculer();
    expect(emis).toEqual([true, false]);
  });

  it('« Tout marquer comme lu » acquitte toutes les notifications d’un coup', () => {
    const http = TestBed.inject(HttpTestingController);
    component.notifications = [
      { id: 'a', titre: 'SH3 hors ligne', message: '', lu: false, date_creation: '2026-12-18T21:00:00Z' },
      { id: 'b', titre: 'Erreur serveur', message: '', lu: false, date_creation: '2026-12-18T21:01:00Z' },
      { id: 'c', titre: 'Ancienne', message: '', lu: true, date_creation: '2026-12-18T20:00:00Z' },
    ] as any;
    fixture.componentRef.setInput('ouvert', true);
    fixture.detectChanges();
    const bouton = fixture.nativeElement.querySelector('.tout-lu') as HTMLButtonElement;
    expect(bouton.textContent).toContain('Tout marquer comme lu');
    bouton.click();
    const req = http.expectOne(r => r.url.endsWith('/notifications/tout-lire/') && r.method === 'POST');
    req.flush({ lues: 2 });
    fixture.detectChanges();
    expect(component.nonLues).toBe(0);
    expect(fixture.nativeElement.querySelector('.tout-lu')).toBeNull();
  });
});
