import { TestBed, fakeAsync, tick } from '@angular/core/testing';
import { of, throwError } from 'rxjs';

import { SupervisionPcCriseComponent } from './supervision-pc-crise.component';
import { fournisseursDeTest } from '../../testing/test-providers';
import { SatelliteService } from '../../services/satellite.service';

/**
 * La page sert à voir un satellite qui décroche : une relève ratée ne doit ni arrêter les
 * suivantes, ni laisser croire que l'état affiché est encore celui du moment.
 */
describe('SupervisionPcCriseComponent', () => {
  it('une relève ratée se dit, et la suivante repart d’elle-même', fakeAsync(() => {
    TestBed.configureTestingModule({ imports: [SupervisionPcCriseComponent], providers: fournisseursDeTest() });
    const lecture = spyOn(TestBed.inject(SatelliteService), 'supervision').and.returnValue(of([]));
    const fixture = TestBed.createComponent(SupervisionPcCriseComponent);
    const composant = fixture.componentInstance;
    fixture.detectChanges();
    tick(0);
    expect(composant.loading).toBeFalse();
    expect(composant.errorMessage).toBe('');

    lecture.and.returnValue(throwError(() => ({ status: 502 })));
    tick(30_000);
    expect(composant.errorMessage).toContain('Relève impossible');

    lecture.and.returnValue(of([]));
    tick(30_000);
    expect(composant.errorMessage).toBe('');
    expect(lecture).toHaveBeenCalledTimes(3);
    fixture.destroy();
  }));
});
