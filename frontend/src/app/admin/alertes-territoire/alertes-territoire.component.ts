import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import {
  AlerteTerritoire, AlertesTerritoire, AlertesTerritoireService, NatureAlerteTerritoire, NiveauAlerteTerritoire,
} from '../../services/alertes-territoire.service';
import { AuthService } from '../../auth/services/auth.service';
import { estOutreMer, territoireActif } from '../../shared/utils/territoire';

/** Le territoire suivi : celui de la structure de l'utilisateur s'il est outre-mer, sinon celui
 * affiché, sinon la Nouvelle-Calédonie (administrateur de la plateforme, qui peut en changer). */
export function territoireSuivi(departementInstitution: string | null | undefined): string {
  if (estOutreMer(departementInstitution)) { return departementInstitution as string; }
  const affiche = territoireActif().code;
  return estOutreMer(affiche) ? affiche : '988';
}

/** « Alertes du territoire » (19/12/2026, Nouvelle-Calédonie ; 21/12 tout l'outre-mer) : les
 * phases cycloniques et les alertes tsunami en cours, déclarées par l'autorité du territoire
 * (sécurité civile, haut-commissariat, préfecture), avec leur historique. Les phases sont
 * celles du bassin : pré-alerte et alertes 1 et 2 en Nouvelle-Calédonie, couleurs aux Antilles
 * et dans l'océan Indien. Chaque déclaration ou changement de phase prévient les structures du
 * territoire (backend/core/alertes_territoire.py). */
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
  communes: { code: string; nom: string }[] = [];
  /** Vrai si l'utilisateur n'appartient à aucun territoire d'outre-mer (administrateur de la
   * plateforme) : il choisit le territoire suivi. */
  choixTerritoire = false;
  chargement = true;
  envoi = false;
  erreur: string | null = null;
  message: string | null = null;

  saisie = { nature: 'CYCLONE' as NatureAlerteTerritoire, niveau: '', nom: '', message: '' };
  communesCochees = new Set<string>();

  private readonly toutesNatures: { code: NatureAlerteTerritoire; libelle: string }[] = [
    { code: 'CYCLONE', libelle: 'Cyclone' },
    { code: 'TSUNAMI', libelle: 'Tsunami' },
  ];

  /** Les natures proposées sur ce territoire (pas de cyclone en Guyane). */
  get natures(): { code: NatureAlerteTerritoire; libelle: string }[] {
    return this.toutesNatures.filter(n => this.niveaux(n.code).length);
  }

  get nomTerritoire(): string {
    return this.donnees?.territoires?.find(t => t.code === this.territoire)?.nom ?? '';
  }

  ngOnInit(): void {
    const dep = this.auth.getCurrentUser()?.institution_departement_code;
    this.choixTerritoire = !estOutreMer(dep);
    this.territoire = territoireSuivi(dep);
    this.charger();
  }

  changerTerritoire(): void {
    this.donnees = null;
    this.communesCochees.clear();
    this.saisie = { nature: 'CYCLONE', niveau: '', nom: '', message: '' };
    this.charger();
  }

  charger(): void {
    this.chargement = true;
    this.service.lister(this.territoire).subscribe({
      next: d => {
        this.donnees = d;
        this.communes = d.communes ?? [];
        this.chargement = false;
        if (!this.niveaux(this.saisie.nature).length) { this.saisie.nature = this.natures[0]?.code ?? 'TSUNAMI'; }
        if (!this.niveaux(this.saisie.nature).some(n => n.code === this.saisie.niveau)) {
          this.saisie.niveau = this.niveaux(this.saisie.nature)[0]?.code ?? '';
        }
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

  /** La phase suivante d'une alerte en cours, dans l'ordre du territoire, ou null à la dernière. */
  phaseSuivante(a: AlerteTerritoire): NiveauAlerteTerritoire | null {
    const phases = this.niveaux(a.nature);
    const i = phases.findIndex(n => n.code === a.niveau);
    return i >= 0 ? phases[i + 1] ?? null : null;
  }

  /** Classe de couleur : jaune, orange, rouge, violet selon le rang ; vert pour la sauvegarde
   * (vigilance grise aux Antilles). */
  classe(a: { niveau: string; rang: number }): string {
    if (a.niveau.includes('SAUVEGARDE') || a.niveau === 'GRIS') { return 'niveau-sauvegarde'; }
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
