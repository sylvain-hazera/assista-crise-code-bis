import { ComponentFixture, TestBed } from '@angular/core/testing';

import { ProposeHelpFormComponent } from './propose-help-form.component';
import { fournisseursDeTest } from '../../../testing/test-providers';

describe('ProposeHelpFormComponent', () => {
  let component: ProposeHelpFormComponent;
  let fixture: ComponentFixture<ProposeHelpFormComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: fournisseursDeTest(),
      imports: [ProposeHelpFormComponent]
    })
    .compileComponents();

    fixture = TestBed.createComponent(ProposeHelpFormComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it("transport d'animaux d'élevage : têtes par voyage et attelage fourni (12/12/2026)", () => {
    if (!component.offerRows.length) component.addOffer();
    const ligne = component.rowGroup(component.offerRows.at(0));
    ligne.patchValue({ type: component.TYPE_TRANSPORT, transportType: 'ANIMAUX' });
    expect(ligne.get('capaciteTetes')?.value).toBeNull();
    expect(ligne.get('attelageFourni')?.value).toBeFalse();
  });
});
