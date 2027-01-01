import { DatePipe } from '@angular/common';
import { AfterViewInit, Component, ElementRef, OnDestroy, computed, effect, inject, input, signal, untracked, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import type { Geometry } from 'geojson';
import maplibregl from 'maplibre-gl';
import { Subscription } from 'rxjs';
import { TerraDraw, TerraDrawLineStringMode, TerraDrawPointMode, TerraDrawPolygonMode, TerraDrawRenderMode } from 'terra-draw';
import { TerraDrawMapLibreGLAdapter } from 'terra-draw-maplibre-gl-adapter';

import {
  DemandeSitac, EtatSitac, FormeSitac, GenreSitac, MoyenEngage, ObjetSitac, PointSitac, SignalementSitac, SituationSitac, SitacService, VersionSitac,
} from '../../../../services/sitac.service';
import { COUCHES_CLIQUABLES, CalqueSitac, etendue, exporterGeojson, milieu, poserSurLaCarte, situationEnCarte } from '../../../utils/carte-sitac';
import { styleCarte } from '../../../utils/carte-style';
import { centreParDefaut } from '../../../utils/territoire';

const RELECTURE_MS = 20_000;
const MODE: Record<FormeSitac, string> = { ZONE: 'polygon', LIGNE: 'linestring', POINT: 'point' };
export const CONSIGNE: Record<FormeSitac, string> = {
  ZONE: 'Touchez la carte à chaque angle de la zone, puis retouchez le premier point pour fermer.',
  LIGNE: 'Touchez la carte le long de l’axe, puis retouchez le dernier point pour terminer.',
  POINT: 'Touchez la carte à l’endroit voulu.',
};
/** Le tracé proposé pour un signalement reçu du terrain. */
export const GENRE_DU_SIGNALEMENT: Record<string, string> = {
  ROUTE_COUPEE_2S: 'ROUTE_COUPEE', ROUTE_COUPEE: 'ROUTE_COUPEE', INONDATION: 'ZONE_INONDEE', FEU: 'ZONE_FEU', DANGER: 'ZONE_DANGER',
};

interface Brouillon {
  id: string | null; genre: GenreSitac; geometrie: Geometry | null; etat: EtatSitac; libelle: string; note: string;
  responsable: string; canal: string; publier: boolean; marqueur: string | null;
}
type Fiche = { sorte: 'dessin'; o: ObjetSitac } | { sorte: 'moyens'; m: MoyenEngage }
  | { sorte: 'points'; p: PointSitac } | { sorte: 'signalements'; s: SignalementSitac } | { sorte: 'demandes'; d: DemandeSitac };

/**
 * SITAC d'une collectivité (31/12/2026) : la situation d'une crise, dessinée et partagée. Les
 * mêmes écrans servent à l'administration, au pilotage et au terrain ; le serveur dit si l'on peut
 * écrire (`peut_ecrire`). Relue toutes les vingt secondes tant que l'écran est visible.
 */
@Component({
  selector: 'app-sitac',
  imports: [DatePipe, FormsModule],
  templateUrl: './sitac.component.html',
  styleUrl: './sitac.component.scss',
})
export class SitacComponent implements AfterViewInit, OnDestroy {
  private service = inject(SitacService);
  readonly crise = input<string | null>(null);
  readonly lectureSeule = input(false);
  private cadre = viewChild.required<ElementRef<HTMLDivElement>>('cadre');

  readonly direct = signal<SituationSitac | null>(null);
  readonly versions = signal<VersionSitac[]>([]);
  readonly version = signal<VersionSitac | null>(null);
  readonly situation = computed(() => this.version()?.situation ?? this.direct());
  readonly genres = signal<GenreSitac[]>([]);
  readonly visibles = signal<Record<CalqueSitac, boolean>>({ dessin: true, moyens: true, points: true, signalements: true, demandes: true });
  readonly ecrit = computed(() => !this.lectureSeule() && !this.version() && !!this.direct()?.peut_ecrire);
  readonly nonSitues = computed(() => (this.situation()?.moyens ?? []).filter(m => !m.position));
  readonly situes = computed(() => (this.situation()?.moyens ?? []).filter(m => m.position));
  readonly effectifTotal = computed(() => (this.situation()?.moyens ?? []).reduce((n, m) => n + m.effectif, 0));
  readonly legende = computed(() => {
    const vus = new Map<string, ObjetSitac>();
    for (const o of this.situation()?.objets ?? []) if (!vus.has(o.genre)) vus.set(o.genre, o);
    return [...vus.values()];
  });
  readonly familles: { forme: FormeSitac; titre: string }[] = [
    { forme: 'ZONE', titre: 'Zones' }, { forme: 'LIGNE', titre: 'Axes' }, { forme: 'POINT', titre: 'Points' }];
  readonly calques: { code: CalqueSitac; libelle: string }[] = [
    { code: 'dessin', libelle: 'Dessin' }, { code: 'moyens', libelle: 'Moyens' }, { code: 'points', libelle: 'Centres et points' },
    { code: 'signalements', libelle: 'Signalements' }, { code: 'demandes', libelle: 'Demandes d’aide' }];
  readonly demandesATraiter = computed(() => (this.situation()?.demandes ?? []).filter(d => !d.prise_en_charge).length);
  readonly consignes = CONSIGNE;

  readonly brouillon = signal<Brouillon | null>(null);
  readonly aPlacer = signal<MoyenEngage | null>(null);
  readonly fiche = signal<Fiche | null>(null);
  readonly paletteOuverte = signal(false);
  readonly figer = signal<{ titre: string; commentaire: string } | null>(null);
  readonly aRetirer = signal<string | null>(null);
  readonly occupe = signal(false);
  readonly erreur = signal('');
  readonly info = signal('');
  readonly carteIndisponible = signal(false);
  readonly imageCarte = signal('');
  readonly imprimeLe = signal<Date | null>(null);

  private carte: maplibregl.Map | null = null;
  private prete = signal(false);
  private crayon: TerraDraw | null = null;
  private cadree: string | null = null;
  private lecture: Subscription | null = null;
  private minuterie: ReturnType<typeof setInterval> | null = null;

  constructor() {
    effect(() => {
      const crise = this.crise();
      untracked(() => {
        this.lecture?.unsubscribe();
        this.annuler();
        this.direct.set(null); this.version.set(null); this.versions.set([]); this.fiche.set(null); this.erreur.set(''); this.info.set('');
        this.cadree = null;
        if (crise) { this.charger(); this.chargerVersions(); }
      });
    });
    effect(() => {
      const s = this.situation(), visibles = this.visibles();
      if (!this.prete() || !this.carte) return;
      poserSurLaCarte(this.carte, s ? situationEnCarte(s, visibles) : { type: 'FeatureCollection', features: [] });
      if (s && this.cadree !== s.crise.id) { this.cadree = s.crise.id; untracked(() => this.cadrer()); }
    });
  }

  ngAfterViewInit(): void {
    this.minuterie = setInterval(() => {
      if (this.crise() && !document.hidden && !this.version() && !this.occupe()) this.charger();
    }, RELECTURE_MS);
    try {
      this.carte = new maplibregl.Map({
        container: this.cadre().nativeElement, style: styleCarte(), center: centreParDefaut(), zoom: 9,
        canvasContextAttributes: { preserveDrawingBuffer: true },   // sans quoi l'impression est blanche
      });
    } catch (e) {
      console.warn('SITAC sans carte : contexte WebGL impossible.', e);
      Promise.resolve().then(() => this.carteIndisponible.set(true));
      return;
    }
    const carte = this.carte;
    carte.addControl(new maplibregl.NavigationControl(), 'top-right');
    carte.addControl(new maplibregl.ScaleControl(), 'bottom-right');
    carte.on('load', () => {
      this.prete.set(true);
      this.crayon = new TerraDraw({
        adapter: new TerraDrawMapLibreGLAdapter({ map: carte as any }),
        modes: [new TerraDrawPolygonMode(), new TerraDrawLineStringMode(), new TerraDrawPointMode(),
                new TerraDrawRenderMode({ modeName: 'repos', styles: {} })],
      });
      this.crayon.start();
      this.crayon.setMode('repos');
      this.crayon.on('finish', id => {
        const trace = this.crayon!.getSnapshot().find(f => f.id === id);
        if (trace) this.traceFini(trace.geometry as Geometry);
      });
    });
    carte.on('click', e => {
      if (this.brouillon() || this.aPlacer()) return;
      const couches = COUCHES_CLIQUABLES.filter(c => carte.getLayer(c));
      const vu = couches.length ? carte.queryRenderedFeatures(e.point, { layers: couches })[0] : undefined;
      if (vu) this.ouvrir(vu.properties['sorte'], vu.properties['id']); else this.fiche.set(null);
    });
  }

  ngOnDestroy(): void {
    if (this.minuterie) clearInterval(this.minuterie);
    this.lecture?.unsubscribe();
    if (this.crayon?.enabled) this.crayon.stop();
    this.carte?.remove();
  }

  // ── Lecture ──
  charger(): void {
    const crise = this.crise();
    if (!crise) return;
    this.lecture?.unsubscribe();
    this.lecture = this.service.situation(crise).subscribe({
      next: s => {
        this.direct.set(s);
        if (s.genres) this.genres.set(s.genres);
        this.erreur.set('');
        const f = this.fiche();
        if (f && !this.version()) this.ouvrir(f.sorte, f.sorte === 'dessin' ? f.o.id : f.sorte === 'moyens' ? f.m.id : f.sorte === 'points' ? f.p.id : f.sorte === 'demandes' ? f.d.id : f.s.id);
      },
      error: e => this.erreur.set(this.direct() ? 'La situation n’a pas pu être relue : la carte date de la dernière lecture.' : this.motif(e)),
    });
  }

  private chargerVersions(): void {
    const crise = this.crise()!;
    this.service.versions(crise).subscribe({ next: v => { if (this.crise() === crise) this.versions.set(v); }, error: () => {} });
  }

  genresDe(forme: FormeSitac): GenreSitac[] { return this.genres().filter(g => g.forme === forme && g.code !== 'MOYEN'); }

  basculer(calque: CalqueSitac): void { this.visibles.update(v => ({ ...v, [calque]: !v[calque] })); }

  ouvrir(sorte: CalqueSitac, id: string): void {
    const s = this.situation();
    if (!s) return;
    this.aRetirer.set(null);
    const o = s.objets.find(x => x.id === id), m = s.moyens.find(x => x.id === id);
    const p = s.points.find(x => x.id === id), g = s.signalements.find(x => x.id === id);
    const d = s.demandes?.find(x => x.id === id);
    this.fiche.set(sorte === 'dessin' && o ? { sorte, o } : sorte === 'moyens' && m ? { sorte, m }
      : sorte === 'points' && p ? { sorte, p } : sorte === 'signalements' && g ? { sorte, s: g }
      : sorte === 'demandes' && d ? { sorte, d } : null);
  }

  voir(position: [number, number] | null, sorte: CalqueSitac, id: string): void {
    this.ouvrir(sorte, id);
    if (position) this.carte?.flyTo({ center: position, zoom: Math.max(this.carte.getZoom(), 14) });
  }

  voirObjet(o: ObjetSitac): void { this.voir(milieu(o.geometrie), 'dessin', o.id); }

  cadrer(): void {
    const s = this.situation();
    if (!s || !this.carte) return;
    const e = etendue(s);
    if (e) this.carte.fitBounds(e, { padding: 60, maxZoom: 15, duration: 0 });
    else if (s.crise.position) this.carte.jumpTo({ center: s.crise.position, zoom: 12 });
  }

  // ── Dessin ──
  choisir(genre: GenreSitac, marqueur: SignalementSitac | null = null): void {
    this.fiche.set(null); this.aPlacer.set(null); this.info.set(''); this.erreur.set('');
    this.paletteOuverte.set(false);
    this.brouillon.set({ id: null, genre, geometrie: null, etat: 'EN_PLACE', libelle: marqueur?.note ?? '', note: '', responsable: '', canal: '',
                         publier: genre.publie_d_office, marqueur: marqueur?.id ?? null });
    this.tracer(genre.forme);
  }

  genreDuSignalement(s: SignalementSitac): GenreSitac | undefined {
    const code = GENRE_DU_SIGNALEMENT[s.genre] ?? (s.route ? 'ROUTE_1_SENS' : '');
    return this.genres().find(g => g.code === code);
  }

  modifier(o: ObjetSitac): void {
    const genre = this.genres().find(g => g.code === o.genre);
    if (!genre) return;
    this.fiche.set(null);
    this.brouillon.set({ id: o.id, genre, geometrie: o.geometrie, etat: o.etat, libelle: o.libelle, note: o.note,
                         responsable: o.responsable, canal: o.canal, publier: o.publie, marqueur: null });
  }

  retracer(): void {
    const b = this.brouillon();
    if (!b) return;
    this.brouillon.set({ ...b, geometrie: null });
    this.tracer(b.genre.forme);
  }

  changer(champs: Partial<Brouillon>): void { this.brouillon.update(b => b && { ...b, ...champs }); }

  placer(m: MoyenEngage): void {
    this.brouillon.set(null); this.fiche.set(null); this.info.set('');
    this.aPlacer.set(m);
    this.tracer('POINT');
  }

  private tracer(forme: FormeSitac): void {
    this.crayon?.clear();
    this.crayon?.setMode(MODE[forme]);
    this.cadre().nativeElement.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
  }

  traceFini(geometrie: Geometry): void {
    const moyen = this.aPlacer();
    // Au tour suivant : terra-draw n'a pas fini de traiter le geste en cours.
    setTimeout(() => this.crayon?.setMode('repos'));
    if (moyen) {
      this.envoyer(this.service.poser({ crise: this.crise()!, genre: 'MOYEN', geometrie, equipe: moyen.id }), `${moyen.nom} est placée sur la carte.`);
    } else if (this.brouillon()) {
      this.changer({ geometrie });
    }
  }

  annuler(): void {
    this.brouillon.set(null);
    this.aPlacer.set(null);
    if (this.crayon?.enabled) { this.crayon.clear(); this.crayon.setMode('repos'); }
  }

  enregistrer(): void {
    const b = this.brouillon();
    if (!b?.geometrie || this.occupe()) return;
    const champs = { etat: b.etat, libelle: b.libelle, note: b.note, responsable: b.responsable, canal: b.canal, geometrie: b.geometrie };
    const publier = b.publier && b.genre.publiable && b.etat === 'EN_PLACE';
    this.envoyer(b.id ? this.service.modifier(b.id, { ...champs, publier })
      : this.service.poser({ crise: this.crise()!, genre: b.genre.code, ...champs, publier, ...(b.marqueur ? { marqueur: b.marqueur } : {}) }),
      `${b.genre.libelle} : enregistré${publier && !b.id && !b.marqueur ? ' et signalé' : ''}.`);
  }

  retirer(o: ObjetSitac): void { this.envoyer(this.service.retirer(o.id), `${o.genre_libelle} : retiré de la carte.`); }
  retirerPose(m: MoyenEngage): void { if (m.pose) this.envoyer(this.service.retirer(m.pose), 'Position posée à la main retirée.'); }

  private envoyer(appel: { subscribe: (o: any) => unknown }, message: string): void {
    this.occupe.set(true);
    this.erreur.set('');
    appel.subscribe({
      next: () => { this.occupe.set(false); this.annuler(); this.fiche.set(null); this.info.set(message); this.charger(); },
      error: (e: any) => { this.occupe.set(false); if (this.aPlacer()) this.annuler(); this.erreur.set(this.motif(e)); },
    });
  }

  private motif(e: any): string {
    if (e?.status === 0) return 'Serveur injoignable : rien n’a été enregistré. Réessayez.';
    const d = e?.error?.detail;
    return (Array.isArray(d) ? d[0] : d) || 'Le serveur a refusé. Réessayez.';
  }

  // ── Versions figées ──
  enregistrerVersion(): void {
    const f = this.figer(), crise = this.crise();
    if (!f || !crise || this.occupe()) return;
    this.occupe.set(true);
    this.service.figer(crise, f.titre, f.commentaire).subscribe({
      next: v => { this.occupe.set(false); this.figer.set(null); this.info.set(`Version n° ${v.numero} enregistrée.`); this.chargerVersions(); },
      error: e => { this.occupe.set(false); this.erreur.set(this.motif(e)); },
    });
  }

  revoir(id: string): void {
    this.annuler();
    this.fiche.set(null);
    if (!id) { this.version.set(null); this.charger(); return; }
    this.service.version(id).subscribe({ next: v => this.version.set(v), error: e => this.erreur.set(this.motif(e)) });
  }

  // ── Sorties ──
  imprimer(): void {
    this.imprimeLe.set(new Date());
    try {
      this.imageCarte.set(this.carte?.getCanvas().toDataURL('image/png') ?? '');
    } catch {
      this.imageCarte.set('');   // fond de carte protégé par son serveur : la fiche part sans image
    }
    setTimeout(() => window.print(), 300);
  }

  exporter(): void {
    const s = this.situation();
    if (!s) return;
    const lien = document.createElement('a');
    lien.href = URL.createObjectURL(new Blob([JSON.stringify(exporterGeojson(s))], { type: 'application/geo+json' }));
    lien.download = `sitac-${s.etablie_le.slice(0, 16).replace(/[:T]/g, '-')}.geojson`;
    lien.click();
    setTimeout(() => URL.revokeObjectURL(lien.href), 1000);
  }
}
