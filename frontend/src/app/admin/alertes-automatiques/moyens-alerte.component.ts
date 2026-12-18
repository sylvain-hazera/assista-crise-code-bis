import { Component, Input, OnChanges, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import {
  AlertesAutomatiquesService, DiffusionAlerteRadio, MoyensAlerte, ProtocoleRadio,
} from '../../services/alertes-automatiques.service';

/** « Moyens d'alerte » (18/12/2026) : la diffusion des alertes de la structure sur les canaux
 * MeshCore et Meshtastic de sa région et de son département, par les passerelles de la région ;
 * une structure peut y ajouter sa radio en secours. Un seul message par canal et par événement ;
 * non entendu en une minute, la passerelle suivante réémet (backend/core/alertes_radio.py). */
@Component({
  selector: 'app-moyens-alerte',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './moyens-alerte.component.html',
  styleUrls: ['./moyens-alerte.component.scss'],
})
export class MoyensAlerteComponent implements OnChanges {
  @Input() institution: string | null = null;

  private service = inject(AlertesAutomatiquesService);

  moyens: MoyensAlerte | null = null;
  /** Les canaux en cours d'édition, une ligne par canal. */
  canaux: Record<ProtocoleRadio, string> = { MESHCORE: '', MESHTASTIC: '' };
  enCours: string | null = null;
  erreur: string | null = null;
  message: string | null = null;
  ajout: Record<ProtocoleRadio, string> = { MESHCORE: '', MESHTASTIC: '' };

  readonly protocoles: { code: ProtocoleRadio; nom: string; champ: 'meshcore' | 'meshtastic'; aide: string }[] = [
    { code: 'MESHCORE', nom: 'MeshCore', champ: 'meshcore',
      aide: 'Canaux publics « #nom » : la région (#fr-naq) et le département (#gironde).' },
    { code: 'MESHTASTIC', nom: 'Meshtastic', champ: 'meshtastic',
      aide: 'Le canal départemental des nœuds (ex. « Gironde »), avec la clé déclarée dans les canaux Meshtastic, sinon la clé publique par défaut.' },
  ];

  ngOnChanges(): void {
    if (this.institution) { this.charger(); }
  }

  charger(): void {
    if (!this.institution) { return; }
    this.service.moyens(this.institution).subscribe({
      next: (m) => this.appliquer(m),
      error: () => this.erreur = 'Moyens d’alerte illisibles.',
    });
  }

  private appliquer(m: MoyensAlerte): void {
    this.moyens = m;
    this.canaux = { MESHCORE: m.canaux.MESHCORE.join(', '), MESHTASTIC: m.canaux.MESHTASTIC.join(', ') };
    this.enCours = null;
  }

  private regler(reglage: Parameters<AlertesAutomatiquesService['reglerMoyens']>[1], quoi: string): void {
    if (!this.institution) { return; }
    this.enCours = quoi;
    this.erreur = null;
    this.message = null;
    this.service.reglerMoyens(this.institution, reglage).subscribe({
      next: (m) => { this.appliquer(m); this.message = 'Enregistré.'; },
      error: (e) => { this.enCours = null; this.erreur = e?.error?.detail || 'Enregistrement impossible.'; },
    });
  }

  basculer(champ: 'meshcore' | 'meshtastic', actif: boolean): void {
    this.regler({ [champ]: actif }, champ);
  }

  changerNiveau(niveau: 'EXCEPTIONNEL' | 'TOUT'): void {
    this.regler({ niveau }, 'niveau');
  }

  enregistrerCanaux(protocole: ProtocoleRadio): void {
    const liste = this.canaux[protocole].split(',').map(c => c.trim()).filter(Boolean);
    this.regler(protocole === 'MESHCORE' ? { canaux_meshcore: liste } : { canaux_meshtastic: liste }, 'canaux-' + protocole);
  }

  remettreParDefaut(protocole: ProtocoleRadio): void {
    this.regler(protocole === 'MESHCORE' ? { canaux_meshcore: [] } : { canaux_meshtastic: [] }, 'canaux-' + protocole);
  }

  canauxModifies(protocole: ProtocoleRadio): boolean {
    return !!this.moyens && this.canaux[protocole] !== this.moyens.canaux[protocole].join(', ');
  }

  parDefaut(protocole: ProtocoleRadio): boolean {
    return !!this.moyens
      && this.moyens.canaux[protocole].join(',') === this.moyens.canaux_par_defaut[protocole].join(',');
  }

  essayer(protocole?: ProtocoleRadio): void {
    if (!this.institution) { return; }
    this.enCours = 'essai';
    this.erreur = null;
    this.message = null;
    this.service.essaiRadio(this.institution, protocole).subscribe({
      next: (r) => {
        this.appliquer(r);
        this.message = r.diffusions.length
          ? `Essai parti sur ${r.diffusions.length} ${r.diffusions.length > 1 ? 'canaux' : 'canal'} ; vérifié dans une minute.`
          : 'Aucun canal à essayer.';
      },
      error: (e) => { this.enCours = null; this.erreur = e?.error?.detail || 'Essai impossible.'; },
    });
  }

  ajouterPasserelle(protocole: ProtocoleRadio): void {
    if (!this.institution || !this.ajout[protocole]) { return; }
    this.enCours = 'ajout-' + protocole;
    this.service.ajouterPasserelle(this.institution, protocole, this.ajout[protocole]).subscribe({
      next: (m) => { this.ajout[protocole] = ''; this.appliquer(m); },
      error: (e) => { this.enCours = null; this.erreur = e?.error?.compagnon || 'Ajout impossible.'; },
    });
  }

  retirerPasserelle(id: string): void {
    if (!this.institution) { return; }
    this.enCours = 'retrait';
    this.service.retirerPasserelle(this.institution, id).subscribe({
      next: (m) => this.appliquer(m),
      error: () => { this.enCours = null; this.erreur = 'Retrait impossible.'; },
    });
  }

  libelleStatut(d: DiffusionAlerteRadio): string {
    return { EN_COURS: 'en attente d’écho', ENTENDUE: 'entendue', NON_CONFIRMEE: 'non confirmée' }[d.statut];
  }

  nomProtocole(code: ProtocoleRadio): string {
    return code === 'MESHCORE' ? 'MeshCore' : 'Meshtastic';
  }
}
