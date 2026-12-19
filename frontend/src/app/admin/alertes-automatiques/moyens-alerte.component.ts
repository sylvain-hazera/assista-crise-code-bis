import { Component, Input, OnChanges, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import {
  AlertesAutomatiquesService, CanalAlerte, DiffusionAlerteRadio, MoyensAlerte, ProtocoleRadio,
} from '../../services/alertes-automatiques.service';
import { AuthService } from '../../auth/services/auth.service';
import { ChainePasserellesComponent } from './chaine-passerelles.component';

/** « Moyens d'alerte » (18/12/2026) : la diffusion des alertes de la structure sur les canaux
 * MeshCore et Meshtastic. Les canaux proposés : ceux de la région et du département (catalogue
 * réglé par l'administrateur), ceux installés sur les radios de la structure, et ceux qu'elle
 * crée. Pour chaque canal, les passerelles qui l'émettent, dans l'ordre ; la structure peut les
 * remplacer pour ses alertes. Un seul message par canal et par événement ; non entendu en une
 * minute, la passerelle suivante réémet (backend/core/alertes_radio.py). */
@Component({
  selector: 'app-moyens-alerte',
  standalone: true,
  imports: [CommonModule, FormsModule, ChainePasserellesComponent],
  templateUrl: './moyens-alerte.component.html',
  styleUrls: ['./moyens-alerte.component.scss'],
})
export class MoyensAlerteComponent implements OnChanges {
  @Input() institution: string | null = null;

  private service = inject(AlertesAutomatiquesService);
  private auth = inject(AuthService);

  moyens: MoyensAlerte | null = null;
  /** Les canaux cochés, en cours d'édition. */
  coches = new Set<string>();
  enCours: string | null = null;
  erreur: string | null = null;
  message: string | null = null;
  ajout: Record<ProtocoleRadio, string> = { MESHCORE: '', MESHTASTIC: '' };
  /** Le canal dont on règle les passerelles. */
  passerellesOuvertes: string | null = null;
  /** Formulaire d'un canal propre : nouveau (par protocole) ou modifié. */
  saisie: { protocole: ProtocoleRadio; id?: string; nom: string; cle: string; description: string } | null = null;

  readonly protocoles: { code: ProtocoleRadio; nom: string; champ: 'meshcore' | 'meshtastic'; aide: string }[] = [
    { code: 'MESHCORE', nom: 'MeshCore', champ: 'meshcore',
      aide: 'Public « #nom » : la clé vient du nom. Privé : collez sa clé (16 octets, hexadécimal ou base64).' },
    { code: 'MESHTASTIC', nom: 'Meshtastic', champ: 'meshtastic',
      aide: 'Nom exact du canal des nœuds (11 caractères au plus). Sans clé : clé publique par défaut (AQ==).' },
  ];

  readonly origines: Record<CanalAlerte['origine'], string> = {
    REGION: 'région', STRUCTURE: 'votre canal', RADIO: 'sur vos radios',
  };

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
    this.coches = new Set(this.tousLesCanaux(m).filter(c => c.choisi).map(c => c.id));
    this.enCours = null;
  }

  private tousLesCanaux(m: MoyensAlerte | null = this.moyens): CanalAlerte[] {
    return m ? [...m.canaux.MESHCORE, ...m.canaux.MESHTASTIC] : [];
  }

  private envoyer(quoi: string, requete: () => ReturnType<AlertesAutomatiquesService['moyens']>, reussi = 'Enregistré.',
                  apres?: () => void): void {
    if (!this.institution) { return; }
    this.enCours = quoi;
    this.erreur = null;
    this.message = null;
    requete().subscribe({
      next: (m) => { this.appliquer(m); this.message = reussi; apres?.(); },
      error: (e) => { this.enCours = null; this.erreur = this.lireErreur(e, 'Enregistrement impossible.'); },
    });
  }

  private lireErreur(e: any, defaut: string): string {
    const err = e?.error;
    if (!err) { return defaut; }
    if (typeof err === 'string') { return err; }
    const v = err.detail ?? err.nom ?? err.cle ?? err.canal ?? err.passerelles ?? err.compagnon ?? err.id;
    return (Array.isArray(v) ? v[0] : v) || defaut;
  }

  basculer(champ: 'meshcore' | 'meshtastic', actif: boolean): void {
    this.envoyer(champ, () => this.service.reglerMoyens(this.institution!, { [champ]: actif }));
  }

  changerNiveau(niveau: 'EXCEPTIONNEL' | 'TOUT'): void {
    this.envoyer('niveau', () => this.service.reglerMoyens(this.institution!, { niveau }));
  }

  // ── Choix des canaux ────────────────────────────────────────────────────────

  cocher(canal: CanalAlerte, oui: boolean): void {
    const s = new Set(this.coches);
    if (oui) { s.add(canal.id); } else { s.delete(canal.id); }
    this.coches = s;
  }

  choixModifie(): boolean {
    const avant = this.tousLesCanaux().filter(c => c.choisi).map(c => c.id).sort().join(',');
    return avant !== [...this.coches].sort().join(',');
  }

  enregistrerChoix(): void {
    const ids = [...this.coches];
    this.envoyer('choix', () => this.service.reglerMoyens(this.institution!, { canaux: ids }), 'Canaux enregistrés.');
  }

  revenirAuxCanauxProposes(): void {
    this.envoyer('choix', () => this.service.reglerMoyens(this.institution!, { canaux: null }),
      'Retour aux canaux proposés par défaut.');
  }

  nbChoisis(protocole: ProtocoleRadio): number {
    return (this.moyens?.canaux[protocole] ?? []).filter(c => this.coches.has(c.id)).length;
  }

  // ── Canaux propres ──────────────────────────────────────────────────────────

  nouveauCanal(protocole: ProtocoleRadio): void {
    this.saisie = { protocole, nom: '', cle: '', description: '' };
  }

  modifierCanal(canal: CanalAlerte): void {
    this.saisie = { protocole: canal.protocole, id: canal.id, nom: canal.nom, cle: '', description: canal.description };
  }

  enregistrerSaisie(): void {
    const s = this.saisie;
    if (!s || !s.nom.trim()) { return; }
    const corps: Record<string, string> = { protocole: s.protocole, nom: s.nom.trim(), description: s.description };
    if (s.id) { corps['id'] = s.id; }
    // Nouvelle clé : seulement si saisie (vide à la modification = inchangée).
    if (s.cle.trim() || !s.id) { corps['cle'] = s.cle.trim(); }
    this.envoyer('saisie', () => this.service.enregistrerCanal(this.institution!, corps),
      s.id ? 'Canal modifié.' : 'Canal ajouté et choisi.', () => this.saisie = null);
  }

  /** La région radio d'un canal de la région ne se règle que par un administrateur. */
  peutReglerRegion(canal: CanalAlerte): boolean {
    return canal.protocole === 'MESHCORE' && (canal.origine !== 'REGION' || this.auth.isAdminPlateforme());
  }

  /** Région radio MeshCore du canal (« fr-33 », avec ou sans « # » ; vide = région par défaut). */
  reglerRegion(canal: CanalAlerte, valeur: string): void {
    const region = valeur.trim().replace(/^#/, '').toLowerCase();
    if (region === (canal.region_radio ?? '')) { return; }
    this.envoyer('region-' + canal.id, () => this.service.reglerRegionRadio(this.institution!, canal.id, region),
      region ? `${canal.nom} : émis dans la région ${region}.` : `${canal.nom} : région par défaut.`);
  }

  retirerCanal(canal: CanalAlerte): void {
    this.envoyer('retrait-' + canal.id, () => this.service.retirerCanal(this.institution!, canal.id),
      canal.origine === 'RADIO' ? 'Canal masqué : il ne sera plus proposé.' : 'Canal retiré.');
  }

  remettreCanal(canal: CanalAlerte): void {
    this.envoyer('retrait-' + canal.id, () => this.service.retirerCanal(this.institution!, canal.id, true), 'Canal remis.');
  }

  // ── Passerelles d'un canal ──────────────────────────────────────────────────

  ouvrirPasserelles(canal: CanalAlerte): void {
    this.passerellesOuvertes = this.passerellesOuvertes === canal.id ? null : canal.id;
  }

  enregistrerPasserelles(canal: CanalAlerte, ids: string[]): void {
    this.envoyer('passerelles', () => this.service.passerellesDuCanal(this.institution!, canal.id, ids),
      ids.length ? `Passerelles de ${canal.nom} enregistrées.` : `${canal.nom} suit à nouveau le réglage de la région.`);
  }

  resumeChaine(canal: CanalAlerte): string {
    return (canal.chaine ?? []).slice(0, 3).map(r => r.nom).join(' → ') || 'aucune passerelle';
  }

  // ── Essais ──────────────────────────────────────────────────────────────────

  essayer(essai: { protocole?: ProtocoleRadio; canal?: string; passerelle?: string } = {}): void {
    if (!this.institution) { return; }
    this.enCours = 'essai';
    this.erreur = null;
    this.message = null;
    this.service.essaiRadio(this.institution, essai).subscribe({
      next: (r) => {
        this.appliquer(r);
        const n = r.essai.length;
        const par = r.essai.map(d => d.passerelles[0]?.nom).filter(Boolean).join(', ');
        this.message = n
          ? `Essai parti sur ${n} ${n > 1 ? 'canaux' : 'canal'}${par ? ' (par ' + par + ')' : ''} ; écho vérifié dans une minute.`
          : 'Aucun canal à essayer.';
      },
      error: (e) => { this.enCours = null; this.erreur = this.lireErreur(e, 'Essai impossible.'); },
    });
  }

  // ── Secours dans la chaîne de la région ─────────────────────────────────────

  ajouterPasserelle(protocole: ProtocoleRadio): void {
    if (!this.ajout[protocole]) { return; }
    const id = this.ajout[protocole];
    this.envoyer('ajout-' + protocole, () => this.service.ajouterPasserelle(this.institution!, protocole, id),
      'Radio ajoutée en secours.', () => this.ajout[protocole] = '');
  }

  retirerPasserelle(id: string): void {
    this.envoyer('retrait', () => this.service.retirerPasserelle(this.institution!, id), 'Radio retirée.');
  }

  libelleStatut(d: DiffusionAlerteRadio): string {
    return { EN_COURS: 'en cours', ENTENDUE: 'entendue', NON_CONFIRMEE: 'non confirmée' }[d.statut];
  }

  /** « par Bureau, puis FR40SAUG-SH3 » ; « déjà reçue par … » pour celles qui ne l'ont pas réémise. */
  parcours(d: DiffusionAlerteRadio): string {
    const emises = d.passerelles.filter(p => !p.a_entendu).map(p => p.nom);
    const recues = d.passerelles.filter(p => p.a_entendu).map(p => p.nom);
    const morceaux = [emises.length ? `par ${emises.join(', puis ')}` : 'par —'];
    if (recues.length) {
      morceaux.push(`déjà reçue par ${recues.join(', ')}`);
    }
    return morceaux.join(' · ');
  }

  nomProtocole(code: ProtocoleRadio): string {
    return code === 'MESHCORE' ? 'MeshCore' : 'Meshtastic';
  }
}
