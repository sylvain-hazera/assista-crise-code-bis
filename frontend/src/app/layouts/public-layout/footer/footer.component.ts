import { Component } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterModule } from '@angular/router';
import { Observable } from 'rxjs';
import { BrandingService, Branding } from '../../../services/branding.service';
import {
  Territoire, choisirTerritoire, estMetropole, territoireActif, territoiresAffichables,
} from '../../../shared/utils/territoire';

@Component({
  selector: 'app-footer',
  templateUrl: './footer.component.html',
  styleUrls: ['./footer.component.scss'],
  standalone: true,
  imports: [CommonModule, RouterModule],
})
export class FooterComponent {
  currentYear = new Date().getFullYear();
  branding$: Observable<Branding>;

  constructor(private brandingService: BrandingService) {
    this.branding$ = this.brandingService.branding$;
  }

  emergencyLinks = [
    { label: 'SAMU',             number: '15',  url: 'tel:15'  },
    { label: 'Pompiers',         number: '18',  url: 'tel:18'  },
    { label: 'Police',           number: '17',  url: 'tel:17'  },
    ...(estMetropole() ? [{ label: 'Urgence européen', number: '112', url: 'tel:112' }] : []),
  ];

  // Hors métropole (19/12/2026, Nouvelle-Calédonie) : les liens du territoire.
  usefulLinks = estMetropole() ? [
    { label: 'Géorisques',     url: 'https://www.georisques.gouv.fr'  },
    { label: 'Météo France',   url: 'https://vigilance.meteofrance.fr' },
    { label: 'Vigicrues',      url: 'https://www.vigicrues.gouv.fr'   },
    { label: 'Sécurité civile',url: 'https://www.interieur.gouv.fr/Le-ministere/Securite-civile' },
  ] : [
    ...(territoireActif().liens['meteo'] ? [{ label: 'Météo', url: territoireActif().liens['meteo'] }] : []),
    ...(territoireActif().liens['securite_civile']
      ? [{ label: 'Sécurité civile', url: territoireActif().liens['securite_civile'] }] : []),
  ];

  legalLinks = [
    { label: 'Mentions légales', route: '/mentions-legales' },
    { label: 'CGU',              route: '/cgu'              },
    { label: 'RGPD',             route: '/rgpd'             },
    { label: 'Crédits',          route: '/credits'          },
  ];

  contact = {
    email: 'contact@assista-crise.fr',
  };

  /** Territoire affiché, changeable ici (19/12/2026) : le choix reste sur l'appareil. */
  readonly territoires: Territoire[] = territoiresAffichables();
  readonly territoireAffiche = territoireActif().code;

  libelleTerritoire(t: Territoire): string {
    return t.code === 'FR' ? 'France métropolitaine' : t.nom;
  }

  changerTerritoire(code: string): void {
    if (code === this.territoireAffiche) { return; }
    choisirTerritoire(code);
    window.location.reload();
  }

  openEmail(address: string): void {
    window.location.href = `mailto:${address}`;
  }

  openUrl(url: string): void {
    window.open(url, '_blank', 'noopener noreferrer');
  }
}