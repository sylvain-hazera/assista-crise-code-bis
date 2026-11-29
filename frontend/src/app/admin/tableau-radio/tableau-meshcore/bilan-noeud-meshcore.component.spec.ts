import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { BilanNoeudMeshCoreComponent } from './bilan-noeud-meshcore.component';
import { BilanNoeudMeshCore } from './tableau-meshcore.service';

const CLE = '8e'.repeat(32);
const BILAN: BilanNoeudMeshCore = {
  fenetre: '24h', pas_s: 1800, debut: '2026-11-28T16:00:00Z', calcule_le: '2026-11-29T16:00:00Z',
  noeud: {
    pubkey: CLE, nom: 'FR40SAUG-SH3',
    passerelle: { id: 'f8ae810d-57b4-4946-9a1f-64e43be187a9', connexion: 'TCP', etat: 'CONNECTE', derniere_connexion: null, erreur: '' },
    observateur: { iata: 'BOD', nom: 'FR40SAUG-SH3', recu_le: '2026-11-29T15:58:00Z', silencieux: false },
    derniere_mesure: { horodatage: '2026-11-29T15:55:00Z', batterie_mv: 4157, bruit_de_fond: -116, en_marche_s: 90061, erreurs_reception: 0 },
  },
  nombre_mesures: 3,
  series: {
    batterie: [{ t: '2026-11-29T15:30:00Z', v: 4.16 }], bruit_de_fond: [{ t: '2026-11-29T15:30:00Z', v: -116 }],
    antenne_tx: [], antenne_rx: [], paquets_recus: [], paquets_emis: [], trames_par_heure: [],
  },
  types: [{ type: 'ADVERT', trames: 7 }],
  entendus: [
    { prefixe: 'cdcdcdcd', nom: 'Rep Landes', role: 'REPEATER', snr: -8.5, receptions: 3, dernier_entendu: '2026-11-29T15:00:00Z', sauts: null, tension: null },
    { prefixe: 'efefefef', nom: 'Relayé', role: 'COMPANION', snr: null, receptions: null, dernier_entendu: '2026-11-29T14:00:00Z', sauts: 2, tension: 3.9 },
  ],
  traceroutes: [{ date: '2026-11-29T15:10:00Z', statut: 'TERMINE', erreur: '', sauts: [{ hash: 'cd', snr: 5, nom: 'Rep Landes' }, { hash: '', snr: 6, nom: '' }] }],
};

describe('BilanNoeudMeshCoreComponent', () => {
  function monter() {
    TestBed.configureTestingModule({ imports: [BilanNoeudMeshCoreComponent], providers: [provideHttpClient(), provideHttpClientTesting()] });
    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(BilanNoeudMeshCoreComponent);
    fixture.componentRef.setInput('pubkey', CLE);
    fixture.detectChanges();
    http.expectOne(r => r.url.endsWith('/tableau-radio-meshcore/noeud/') && r.params.get('fenetre') === '24h').flush(BILAN);
    fixture.detectChanges();
    return { http, fixture, texte: (fixture.nativeElement as HTMLElement).textContent || '' };
  }

  it('montre rôles, santé, nœuds entendus et traceroutes', () => {
    const { texte, fixture } = monter();
    expect(texte).toContain('Passerelle TCP · connectée');
    expect(texte).toContain('Observateur MQTT BOD');
    expect(texte).toContain('4.16 V');
    expect(texte).toContain('-116 dBm');
    expect(texte).toContain('1 j 1 h');
    expect(texte).toContain('annonces de nœuds');
    expect(texte).toContain('répéteur');
    expect(texte).toContain('-8.5 dB');
    expect(texte).toContain('relayé');
    expect(fixture.componentInstance.classeSnr(-8.5)).toBe('faible');
    expect(fixture.componentInstance.directs).toBe(1);
    const chemin = (fixture.nativeElement as HTMLElement).querySelector('.chemin')?.textContent || '';
    expect(chemin).toContain('Rep Landes');
  });

  it('trie par SNR et lance un traceroute depuis la passerelle', () => {
    const { http, fixture } = monter();
    fixture.componentInstance.tri = 'snr';
    expect(fixture.componentInstance.entendusAffiches[0].nom).toBe('Rep Landes');
    fixture.componentInstance.lancerTraceroute();
    http.expectOne(r => r.method === 'POST' && r.url.endsWith('/compagnons-meshcore/f8ae810d-57b4-4946-9a1f-64e43be187a9/lancer-traceroute/')).flush({});
    expect(fixture.componentInstance.messageTraceroute).toContain('Traceroute en diffusion demandé');
    http.verify();
  });
});
