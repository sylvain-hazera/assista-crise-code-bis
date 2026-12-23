import { Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import {
  AlertesAutomatiquesService, CanalAlerte, CanalAlerteSaisi, CatalogueCanauxAlerte, ProtocoleRadio,
} from '../../services/alertes-automatiques.service';
import { ChainePasserellesComponent } from '../alertes-automatiques/chaine-passerelles.component';

/** « Canaux d'alerte radio » (administrateur, 18/12/2026) : le catalogue des canaux d'une région
 * où partent les alertes automatiques (régionaux, départementaux, privés), et pour chacun ses
 * passerelles dans l'ordre ; plus la chaîne de passerelles de la région. Les structures y
 * choisissent leurs canaux (section « Moyens d'alerte ») et peuvent remplacer les passerelles
 * pour leurs alertes. */
@Component({
  selector: 'app-canaux-alerte-radio',
  standalone: true,
  imports: [CommonModule, FormsModule, ChainePasserellesComponent],
  templateUrl: './canaux-alerte-radio.component.html',
  styleUrls: ['./canaux-alerte-radio.component.scss'],
})
export class CanauxAlerteRadioComponent implements OnInit {
  private service = inject(AlertesAutomatiquesService);

  region = '75';
  catalogue: CatalogueCanauxAlerte | null = null;
  enCours: string | null = null;
  erreur: string | null = null;
  message: string | null = null;
  /** Le canal (ou « chaine-MESHCORE ») dont on règle les passerelles. */
  ouvert: string | null = null;
  saisie: (CanalAlerteSaisi & { protocole: ProtocoleRadio; cle: string }) | null = null;

  readonly protocoles: { code: ProtocoleRadio; nom: string; aide: string }[] = [
    { code: 'MESHCORE', nom: 'MeshCore',
      aide: 'Public « #nom » (clé dérivée du nom) ; privé : clé de 16 octets, hexadécimal ou base64.' },
    { code: 'MESHTASTIC', nom: 'Meshtastic',
      aide: 'Nom exact du canal des nœuds (11 caractères) ; sans clé : clé publique par défaut (AQ==).' },
  ];

  ngOnInit(): void {
    this.charger();
  }

  charger(): void {
    this.enCours = 'charger';
    const region = this.region;
    this.service.catalogue(region).subscribe({
      // Le catalogue d'une région quittée entre-temps ne s'affiche pas sous la région choisie.
      next: (c) => { if (region === this.region) { this.appliquer(c); } },
      error: () => { if (region === this.region) { this.enCours = null; this.erreur = 'Catalogue illisible.'; } },
    });
  }

  changerRegion(code: string): void {
    this.region = code;
    this.ouvert = null;
    this.saisie = null;
    this.message = null;
    this.charger();
  }

  private appliquer(c: CatalogueCanauxAlerte): void {
    this.catalogue = c;
    this.enCours = null;
  }

  private envoyer(quoi: string, requete: () => ReturnType<AlertesAutomatiquesService['catalogue']>, reussi: string,
                  apres?: () => void): void {
    this.enCours = quoi;
    this.erreur = null;
    this.message = null;
    const region = this.region;
    requete().subscribe({
      next: (c) => {
        if (region !== this.region) { this.enCours = null; return; }
        this.appliquer(c); this.message = reussi; apres?.();
      },
      error: (e) => {
        this.enCours = null;
        const err = e?.error ?? {};
        const v = err.detail ?? err.nom ?? err.cle ?? err.departement ?? err.passerelles ?? err.region ?? err.id;
        this.erreur = (Array.isArray(v) ? v[0] : v) || 'Enregistrement impossible.';
      },
    });
  }

  nomDepartement(code: string): string {
    return this.catalogue?.departements.find(d => d.code === code)?.nom ?? code;
  }

  // ── Canaux ──────────────────────────────────────────────────────────────────

  nouveau(protocole: ProtocoleRadio): void {
    this.saisie = { protocole, nom: '', cle: '', departement: '', description: '', par_defaut: false, repli: true, actif: true,
                    region_radio: '' };
  }

  modifier(c: CanalAlerte): void {
    this.saisie = { id: c.id, protocole: c.protocole, nom: c.nom, cle: '', departement: c.departement,
                    description: c.description, par_defaut: c.par_defaut, repli: c.repli, actif: c.actif,
                    region_radio: c.region_radio ?? '' };
  }

  enregistrer(): void {
    const s = this.saisie;
    if (!s || !s.nom?.trim()) { return; }
    const corps: CanalAlerteSaisi = { ...s, nom: s.nom.trim(), region: this.region };
    if (s.id) { delete corps.protocole; delete corps.region; }
    if (!s.cle.trim()) { if (s.id) { delete corps.cle; } else { corps.cle = ''; } }
    // Nouveau canal sans région saisie : le serveur prend celle de son département.
    if (s.protocole !== 'MESHCORE' || (!s.id && !s.region_radio?.trim())) { delete corps.region_radio; }
    this.envoyer('saisie', () => this.service.enregistrerCanalCatalogue(corps),
      s.id ? 'Canal modifié.' : 'Canal ajouté.', () => this.saisie = null);
  }

  basculer(c: CanalAlerte, champ: 'par_defaut' | 'repli' | 'actif', valeur: boolean): void {
    this.envoyer('ligne-' + c.id, () => this.service.enregistrerCanalCatalogue({ id: c.id, [champ]: valeur }), 'Enregistré.');
  }

  /** Région radio MeshCore du canal (« fr-33 », avec ou sans « # » ; vide = région par défaut). */
  regionRadio(c: CanalAlerte, valeur: string): void {
    const region = valeur.trim().replace(/^#/, '').toLowerCase();
    if (region === (c.region_radio ?? '')) { return; }
    this.envoyer('ligne-' + c.id, () => this.service.enregistrerCanalCatalogue({ id: c.id, region_radio: region }),
      region ? `${c.nom} : émis dans la région ${region}.` : `${c.nom} : région par défaut.`);
  }

  supprimer(c: CanalAlerte): void {
    const avertir = c.structures ? ` ${c.structures} structure(s) l'ont choisi.` : '';
    if (!confirm(`Supprimer le canal ${c.nom} du catalogue ?${avertir}`)) { return; }
    this.envoyer('ligne-' + c.id, () => this.service.supprimerCanalCatalogue(c.id), `Canal ${c.nom} supprimé.`);
  }

  // ── Passerelles ─────────────────────────────────────────────────────────────

  basculerOuvert(cle: string): void {
    this.ouvert = this.ouvert === cle ? null : cle;
  }

  idsPasserelles(c: CanalAlerte): string[] {
    return (c.passerelles ?? []).map(r => r.id);
  }

  idsChaine(protocole: ProtocoleRadio): string[] {
    return (this.catalogue?.chaine[protocole] ?? []).map(p => p.compagnon).filter((x): x is string => !!x);
  }

  passerellesDuCanal(c: CanalAlerte, ids: string[]): void {
    this.envoyer('passerelles', () => this.service.passerellesCatalogue({ canal: c.id, passerelles: ids }),
      ids.length ? `Passerelles de ${c.nom} enregistrées.` : `${c.nom} part par la chaîne de la région.`);
  }

  chaineRegion(protocole: ProtocoleRadio, ids: string[]): void {
    this.envoyer('passerelles', () => this.service.passerellesCatalogue({ region: this.region, protocole, passerelles: ids }),
      'Chaîne de la région enregistrée.');
  }

  resume(c: CanalAlerte): string {
    return (c.passerelles ?? []).map(r => r.nom).join(' → ');
  }
}
