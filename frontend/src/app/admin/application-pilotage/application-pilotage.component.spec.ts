import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { ApplicationPilotageComponent } from './application-pilotage.component';

describe('ApplicationPilotageComponent', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [ApplicationPilotageComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('affiche la version publiée et le bouton de téléchargement', () => {
    const f = TestBed.createComponent(ApplicationPilotageComponent);
    f.detectChanges();
    http.expectOne(r => r.url.endsWith('/applications/pilotage/')).flush(
      { version: '0.1.0', code: 1, date: '2026-12-01T20:00:00Z', taille: 52_428_800, sha256: 'aa', marque: 'assista-crise' });
    f.detectChanges();
    const texte = (f.nativeElement as HTMLElement).textContent ?? '';
    expect(texte).toContain('Version 0.1.0');
    expect(texte).toContain('50 Mo');
    expect((f.nativeElement as HTMLElement).querySelector('button')).toBeTruthy();
  });

  it('dit quand rien n\'est publié', () => {
    const f = TestBed.createComponent(ApplicationPilotageComponent);
    f.detectChanges();
    http.expectOne(r => r.url.endsWith('/applications/pilotage/')).flush({}, { status: 404, statusText: 'Not Found' });
    f.detectChanges();
    expect((f.nativeElement as HTMLElement).textContent).toContain('pas encore publiée');
  });
});
