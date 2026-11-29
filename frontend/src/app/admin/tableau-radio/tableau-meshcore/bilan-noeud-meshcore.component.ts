import { Component, Input, OnChanges } from '@angular/core';
import { DatePipe, NgClass } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { SerieCompacteComponent } from '../../../shared/components/common/serie-compacte/serie-compacte.component';
import { BilanNoeudMeshCore, FenetreMeshCore, TableauMeshCoreService } from './tableau-meshcore.service';

const DUREES: Record<FenetreMeshCore, number> = { '6h': 6 * 3600, '24h': 86400, '7j': 7 * 86400 };

const ROLES: Record<string, string> = {
  REPEATER: 'répéteur', ROOM: 'room server', COMPANION: 'companion', SENSOR: 'capteur',
  PASSERELLE: 'passerelle', OBSERVATEUR: 'observateur', INCONNU: '',
};

const TYPES: Record<string, string> = {
  REQ: 'requêtes', RESPONSE: 'réponses', TXT_MSG: 'messages directs', ACK: 'accusés de réception',
  ADVERT: 'annonces de nœuds', GRP_TXT: 'messages de canal', GRP_DATA: 'données de canal',
  ANON_REQ: 'requêtes anonymes', PATH: 'chemins', TRACE: 'traces', MULTIPART: 'trames en plusieurs parties',
};

/**
 * Bilan d'UN nœud MeshCore (29/11/2026) : passerelle (nos companions) ou observateur MQTT.
 * Pendant du tableau d'une passerelle Meshtastic : santé dans le temps, nature du trafic, nœuds
 * entendus, traceroutes (backend/core/tableau_meshcore.bilan_noeud).
 */
@Component({
  selector: 'app-bilan-noeud-meshcore',
  standalone: true,
  imports: [DatePipe, NgClass, FormsModule, SerieCompacteComponent],
  templateUrl: './bilan-noeud-meshcore.component.html',
  styleUrl: './bilan-noeud-meshcore.component.scss',
})
export class BilanNoeudMeshCoreComponent implements OnChanges {
  @Input({ required: true }) pubkey = '';
  @Input() fenetre: FenetreMeshCore = '24h';

  bilan: BilanNoeudMeshCore | null = null;
  chargement = false;
  erreur: string | null = null;
  filtre = '';
  tri: 'dernier_entendu' | 'nom' | 'snr' | 'sauts' = 'dernier_entendu';
  messageTraceroute: string | null = null;
  tracerouteDemande = false;

  constructor(private service: TableauMeshCoreService) {}

  ngOnChanges(): void { this.charger(); }

  get dureeS(): number { return DUREES[this.fenetre] ?? 86400; }

  charger(): void {
    if (!this.pubkey) { return; }
    this.chargement = true;
    this.erreur = null;
    this.service.bilan(this.pubkey, this.fenetre).subscribe({
      next: b => { this.bilan = b; this.chargement = false; },
      error: e => {
        this.bilan = null;
        this.chargement = false;
        this.erreur = e?.status === 404 ? "Ce nœud n'est plus suivi." : 'Impossible de charger le bilan de ce nœud.';
      },
    });
  }

  get entendusAffiches(): BilanNoeudMeshCore['entendus'] {
    const f = this.filtre.trim().toLowerCase();
    const liste = (this.bilan?.entendus ?? []).filter(n => !f || n.nom.toLowerCase().includes(f) || n.prefixe.includes(f));
    const cle = this.tri;
    return [...liste].sort((a, b) => {
      if (cle === 'nom') { return (a.nom || '~').localeCompare(b.nom || '~', 'fr'); }
      if (cle === 'snr') { return (b.snr ?? -99) - (a.snr ?? -99); }
      if (cle === 'sauts') { return (a.sauts ?? 99) - (b.sauts ?? 99); }
      return b.dernier_entendu.localeCompare(a.dernier_entendu);
    });
  }

  get directs(): number { return (this.bilan?.entendus ?? []).filter(n => n.snr !== null).length; }

  get totalTrames(): number { return (this.bilan?.types ?? []).reduce((s, t) => s + t.trames, 0); }

  role(r: string): string { return ROLES[r] ?? r.toLowerCase(); }
  libelleType(t: string): string { return TYPES[t] ?? t.toLowerCase(); }
  part(n: number): number { return Math.round((n / (this.totalTrames || 1)) * 1000) / 10; }

  /** Seuils pour SF8 (démodulation jusqu'à -10 dB environ) : vert dès 0 dB, rouge sous -7 dB. */
  classeSnr(snr: number | null | undefined): string {
    if (snr === null || snr === undefined) { return ''; }
    return snr >= 0 ? 'bon' : snr >= -7 ? 'moyen' : 'faible';
  }

  snrLisible(v: number | null | undefined): string {
    return v === null || v === undefined ? '?' : `${v > 0 ? '+' : ''}${v.toFixed(1)} dB`;
  }

  tension(mv: number | null | undefined): string { return mv === null || mv === undefined ? '—' : `${(mv / 1000).toFixed(2)} V`; }

  duree(s: number | null | undefined): string {
    if (s === null || s === undefined) { return '—'; }
    const j = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600);
    return j ? `${j} j ${h} h` : `${h} h ${Math.floor((s % 3600) / 60)} min`;
  }

  depuis(iso: string | null | undefined): string {
    if (!iso) { return 'jamais'; }
    const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000);
    if (s < 90) { return "à l'instant"; }
    if (s < 3600) { return `il y a ${Math.round(s / 60)} min`; }
    if (s < 86400 * 2) { return `il y a ${Math.round(s / 3600)} h`; }
    return `il y a ${Math.round(s / 86400)} j`;
  }

  lancerTraceroute(): void {
    const id = this.bilan?.noeud.passerelle?.id;
    if (!id) { return; }
    this.tracerouteDemande = true;
    this.messageTraceroute = null;
    this.service.lancerTraceroute(id).subscribe({
      next: () => {
        this.messageTraceroute = 'Traceroute en diffusion demandé : les répéteurs traversés apparaissent ici '
          + "d'ici une minute (rechargez), et chaque saut s'ajoute à la carte radio.";
      },
      error: e => {
        this.tracerouteDemande = false;
        this.messageTraceroute = e?.status === 403
          ? "Vous n'avez pas le droit de lancer un traceroute depuis cette passerelle."
          : 'Traceroute refusé par le serveur.';
      },
    });
  }
}
