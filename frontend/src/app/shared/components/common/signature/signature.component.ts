import { AfterViewInit, Component, ElementRef, EventEmitter, Input, Output, ViewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';

/**
 * Une signature à l'écran (17/12/2026) : au stylet sur tablette, au doigt sur téléphone, à la
 * souris sur PC. Rend le nom et l'image (PNG en data-URL) ; « Plus tard » laisse le bon à signer.
 */
@Component({
  selector: 'app-signature',
  standalone: true,
  imports: [FormsModule],
  template: `
    <div class="signature">
      <p class="titre">{{ titre }}</p>
      <label>Nom <input type="text" name="nom-signature" [(ngModel)]="nom" autocomplete="off"></label>
      <canvas #toile width="600" height="200" aria-label="Zone de signature"
              (pointerdown)="commencer($event)" (pointermove)="tracer($event)" (pointerup)="finir()" (pointerleave)="finir()"></canvas>
      <div class="actions">
        <button type="button" class="btn-primary" [disabled]="!nom.trim() || !trace" (click)="valider()">Signer</button>
        <button type="button" class="btn-secondary" (click)="effacer()">Effacer</button>
        <button type="button" class="btn-secondary" (click)="plusTard.emit()">Plus tard</button>
      </div>
    </div>
  `,
  styles: [`
    .signature { display: grid; gap: .5rem; padding: .8rem; border: 1px solid var(--ac-border, #e5e7eb); border-radius: 8px;
      background: var(--ac-surface, #fff); }
    .titre { margin: 0; font-weight: 600; }
    label { display: grid; gap: .2rem; font-size: .9rem; }
    input { font: inherit; padding: .4rem .5rem; border: 1px solid var(--ac-border-strong, #d1d5db); border-radius: 6px; }
    canvas { width: 100%; max-width: 600px; aspect-ratio: 3 / 1; touch-action: none; background: #fff;
      border: 1px dashed #9ca3af; border-radius: 6px; cursor: crosshair; }
    .actions { display: flex; flex-wrap: wrap; gap: .5rem; }
    .btn-primary, .btn-secondary { font: inherit; padding: .45rem .9rem; border-radius: 6px; cursor: pointer; }
    .btn-primary { border: 1px solid #2563eb; background: #2563eb; color: #fff; }
    .btn-primary:disabled { opacity: .5; cursor: not-allowed; }
    .btn-secondary { border: 1px solid var(--ac-border-strong, #d1d5db); background: var(--ac-surface-2, #f9fafb); color: var(--ac-text, #374151); }
  `],
})
export class SignatureComponent implements AfterViewInit {
  @Input() titre = 'Signature';
  @Input() nom = '';
  @Output() signe = new EventEmitter<{ nom: string; image: string }>();
  @Output() plusTard = new EventEmitter<void>();
  @ViewChild('toile') toile!: ElementRef<HTMLCanvasElement>;

  trace = false;
  private enCours = false;
  private ctx: CanvasRenderingContext2D | null = null;

  ngAfterViewInit(): void {
    this.ctx = this.toile.nativeElement.getContext('2d');
    if (this.ctx) { this.ctx.lineWidth = 2.5; this.ctx.lineCap = 'round'; this.ctx.strokeStyle = '#111827'; }
  }

  private point(e: PointerEvent): [number, number] {
    const c = this.toile.nativeElement;
    const r = c.getBoundingClientRect();
    return [(e.clientX - r.left) * c.width / (r.width || 1), (e.clientY - r.top) * c.height / (r.height || 1)];
  }

  commencer(e: PointerEvent): void {
    if (!this.ctx) return;
    this.enCours = true;
    const [x, y] = this.point(e);
    this.ctx.beginPath();
    this.ctx.moveTo(x, y);
  }

  tracer(e: PointerEvent): void {
    if (!this.enCours || !this.ctx) return;
    const [x, y] = this.point(e);
    this.ctx.lineTo(x, y);
    this.ctx.stroke();
    this.trace = true;
  }

  finir(): void { this.enCours = false; }

  effacer(): void {
    const c = this.toile.nativeElement;
    this.ctx?.clearRect(0, 0, c.width, c.height);
    this.trace = false;
  }

  valider(): void {
    if (!this.trace || !this.nom.trim()) return;
    this.signe.emit({ nom: this.nom.trim(), image: this.toile.nativeElement.toDataURL('image/png') });
  }
}
