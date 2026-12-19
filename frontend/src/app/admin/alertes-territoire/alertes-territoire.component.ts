import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import {
  AlerteTerritoire, AlertesTerritoire, AlertesTerritoireService, NatureAlerteTerritoire, NiveauAlerteTerritoire,
} from '../../services/alertes-territoire.service';
import { AuthService } from '../../auth/services/auth.service';
import {
  CommuneTerritoire, communesDuDepartement, estDepartementLocal, territoireActif,
} from '../../shared/utils/territoire';

/** Le territoire suivi : celui de la structure de l'utilisateur s'il est dans une collectivité
 * d'outre-mer, sinon celui affiché, sinon la Nouvelle-Calédonie (administrateur de la plateforme). */
export function territoireSuivi(departementInstitution: string | null | undefined): string {
  if (estDepartementLocal(departementInstitution)) { return departementInstitution as string; }
  const affiche = territoireActif().code;
  return estDepartementLocal(affiche) ? affiche : '988';
}

/** « Alertes du territoire » (19/12/2026, Nouvelle-Calédonie) : les phases cycloniques et les
 * alertes tsunami en cours, déclarées par la sécurité civile du territoire (DSCGR), avec leur
 * historique. Chaque déclaration ou changement de phase prévient les structures du territoire
 * (backend/core/alertes_territoire.py). */
@Component({
  selector: 'app-alertes-territoire',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './alertes-territoire.component.html',
  styleUrls: ['./alertes-territoire.component.scss'],
})
export class AlertesTerritoireComponent implements OnInit {
  private service = inject(AlertesTerritoireService);
  private auth = inject(AuthService);

  territoire = '988';
  donnees: AlertesTerritoire | null = null;
  communes: CommuneTerritoire[] = [];
  chargement = true;
  envoi = false;
  erreur: string | null = null;
  message: string | null = null;

  saisie = { nature: 'CYCLONE' as NatureAlerteTerritoire, niveau: '', nom: '', message: '' };
  communesCochees = new Set<string>();

  readonly natures: { code: NatureAlerteTerritoire; libelle: string }[] = [
    { code: 'CYCLONE', libelle: 'Cyclone' },
    { code: 'TSUNAMI', libelle: 'Tsunami' },
  ];

  ngOnInit(): void {
    this.territoire = territoireSuivi(this.auth.getCurrentUser()?.institution_departement_code);
    this.communes = communesDuDepartement(this.territoire);
    this.charger();
  }

  charger(): void {
    this.chargement = true;
    this.service.lister(this.territoire).subscribe({
      next: d => {
        this.donnees = d;
        this.chargement = false;
        if (!this.saisie.niveau) { this.saisie.niveau = this.niveaux(this.saisie.nature)[0]?.code ?? ''; }
      },
      error: e => { this.erreur = e?.error?.error ?? 'Alertes du territoire illisibles.'; this.chargement = false; },
    });
  }

  niveaux(nature: NatureAlerteTerritoire): NiveauAlerteTerritoire[] {
    return (this.donnees?.niveaux?.[nature] ?? []).filter(n => n.code !== 'LEVEE');
  }

  changerNature(): void {
    this.saisie.niveau = this.niveaux(this.saisie.nature)[0]?.code ?? '';
  }

  /** La phase suivante d'une alerte en cours (rang supérieur), ou null à la dernière. */
  phaseSuivante(a: AlerteTerritoire): NiveauAlerteTerritoire | null {
    return this.niveaux(a.nature).filter(n => n.rang > a.rang).sort((x, y) => x.rang - y.rang)[0] ?? null;
  }

  /** Classe de couleur : jaune, orange, rouge, violet selon le rang ; vert pour la sauvegarde. */
  classe(a: { niveau: string; rang: number }): string {
    if (a.niveau.includes('SAUVEGARDE')) { return 'niveau-sauvegarde'; }
    return `niveau-${Math.min(Math.max(a.rang, 1), 4)}`;
  }

  nomCommune(code: string): string {
    return this.communes.find(c => c.code === code)?.nom ?? code;
  }

  portee(a: AlerteTerritoire): string {
    return a.communes.length ? a.communes.map(c => this.nomCommune(c)).join(', ') : 'Tout le territoire';
  }

  basculerCommune(code: string): void {
    if (this.communesCochees.has(code)) { this.communesCochees.delete(code); } else { this.communesCochees.add(code); }
  }

  declarer(): void {
    if (!this.saisie.niveau || this.envoi) { return; }
    this.envoyer({
      territoire: this.territoire, nature: this.saisie.nature, niveau: this.saisie.niveau,
      nom: this.saisie.nom.trim() || undefined, communes: [...this.communesCochees],
      message: this.saisie.message.trim() || undefined,
    }, () => {
      this.saisie = { ...this.saisie, nom: '', message: '' };
      this.communesCochees.clear();
    });
  }

  passerA(a: AlerteTerritoire, niveau: string): void {
    if (this.envoi) { return; }
    if (niveau === 'LEVEE' && !confirm(`Lever l'alerte « ${a.libelle}${a.nom ? ' ' + a.nom : ''} » ?`)) { return; }
    this.envoyer({ territoire: this.territoire, nature: a.nature, niveau, alerte: a.id });
  }

  private envoyer(corps: Parameters<AlertesTerritoireService['declarer']>[0], apres?: () => void): void {
    this.envoi = true;
    this.erreur = null;
    this.message = null;
    this.service.declarer(corps).subscribe({
      next: a => {
        this.envoi = false;
        this.message = a.levee_le ? `${a.libelle} levée.` : `${a.libelle}${a.nom ? ' ' + a.nom : ''} : les structures du territoire sont prévenues.`;
        apres?.();
        this.charger();
      },
      error: e => { this.envoi = false; this.erreur = e?.error?.error ?? 'Déclaration refusée.'; },
    });
  }
}
