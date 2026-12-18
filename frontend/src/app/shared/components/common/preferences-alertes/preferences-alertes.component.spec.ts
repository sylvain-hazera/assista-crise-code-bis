import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../../../environments/environment';
import { fournisseursDeTest } from '../../../../testing/test-providers';
import { PreferencesAlertesComponent } from './preferences-alertes.component';

describe('Ce que je reçois des alertes automatiques (18/12/2026)', () => {
  const url = `${environment.apiUrl}/mes-preferences-alertes/`;

  it('montre mes choix par canal et enregistre un changement', () => {
    TestBed.configureTestingModule({ providers: [...fournisseursDeTest()] });
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(PreferencesAlertesComponent);
    fixture.detectChanges();
    http.expectOne(url).flush({ application: 'TOUT', courriel: 'EXCEPTIONNEL', radio: 'RIEN' });
    fixture.detectChanges();
    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelectorAll('fieldset').length).toBe(3);
    expect(page.querySelector('[data-canal="courriel"] label.choisi')?.textContent).toContain('Exceptionnelles seulement');
    expect(page.querySelector('[data-canal="radio"] label.choisi')?.textContent).toContain('Aucune');

    (page.querySelector('[data-canal="application"] input[value="EXCEPTIONNEL"]') as HTMLInputElement).click();
    const req = http.expectOne(url);
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({ application: 'EXCEPTIONNEL' });
    req.flush({ application: 'EXCEPTIONNEL', courriel: 'EXCEPTIONNEL', radio: 'RIEN' });
    fixture.detectChanges();
    expect(page.querySelector('[data-canal="application"] label.choisi')?.textContent).toContain('Exceptionnelles seulement');
    expect(page.querySelector('.ok')?.textContent).toContain('Enregistré');
  });
});
