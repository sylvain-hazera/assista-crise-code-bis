import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import { environment } from '../../environments/environment';
import { AuthService } from '../auth/services/auth.service';
import { FormulaireTerrain, PhotoAEnvoyer, ReponseAEnvoyer, ReponseTerrain } from '../shared/models/formulaire-terrain.model';
import { deposer, relever, retirer } from './file-attente-chiffree';

/**
 * Ce qu'un échec d'envoi veut dire pour une réponse ou une photo saisie sur le terrain.
 *
 * - `refus` : le serveur a lu l'envoi et n'en veut pas (réponse incomplète, questionnaire fermé
 *   ou disparu, photo trop lourde). Le renvoyer n'y changerait rien.
 * - `reseau` : rien n'est arrivé, ou ce n'est pas le moment (pas de réseau, session à renouveler,
 *   limite de débit, serveur en cours de redémarrage). Tout reste en file, on reprendra.
 * - `a_garder` : le serveur a échoué sur CET envoi (erreur 500, refus d'accès). On le garde, sans
 *   retenir les autres.
 *
 * Seul un `refus` autorise à retirer une saisie de la file : une limite de débit ou une erreur
 * du serveur effaçaient jusque-là des réponses que personne n'avait reçues.
 */
export type SortEnvoiTerrain = 'refus' | 'reseau' | 'a_garder';

export function sortDeLEnvoi(statut: number | null | undefined): SortEnvoiTerrain {
  if (!statut || statut === 401 || statut === 408 || statut === 429 || (statut >= 502 && statut <= 504)) return 'reseau';
  if ([400, 404, 409, 410, 413, 422].includes(statut)) return 'refus';
  return 'a_garder';
}

/** À qui est une saisie en file : le compte et la zone (réel ou formation) où elle a été faite.
 * Rangé avec elle, jamais envoyé. */
interface Proprietaire { _auteur?: string; _zone?: string; }

/** Formulaires de terrain (voir core/formulaires_terrain.py côté serveur). */
@Injectable({ providedIn: 'root' })
export class FormulaireTerrainService {
  private readonly url = `${environment.apiUrl}/formulaires-terrain`;
  private auth = inject(AuthService);

  /** Ce que le dernier passage de la file a laissé : refusées pour de bon (retirées), et gardées
   * après une erreur du serveur. L'écran le dit à l'agent. */
  dernierPassage = { refusees: 0, gardees: 0 };

  constructor(private http: HttpClient) {}

  private proprietaire(): Required<Proprietaire> {
    return { _auteur: this.auth.getCurrentUser()?.id ?? '', _zone: this.auth.getEnvironment() };
  }

  /** Une saisie en file est à moi si elle porte mon compte et ma zone. Celles d'avant le
   * 22/12/2026 ne portent rien : elles partent comme elles partaient. */
  private estAMoi(valeur: Proprietaire): boolean {
    if (valeur._auteur === undefined && valeur._zone === undefined) return true;
    const moi = this.proprietaire();
    return valeur._auteur === moi._auteur && valeur._zone === moi._zone;
  }

  private garder(identifiant: string, valeur: ReponseAEnvoyer | PhotoAEnvoyer): Promise<void> {
    return deposer(identifiant, { ...valeur, ...this.proprietaire() });
  }

  private static sansProprietaire<T extends object>(valeur: T & Proprietaire): T {
    const { _auteur, _zone, ...reste } = valeur;
    return reste as T;
  }

  types(): Observable<{ types: { code: string; libelle: string }[]; peut_composer: boolean; peut_repondre: boolean }> {
    return this.http.get<{ types: { code: string; libelle: string }[]; peut_composer: boolean; peut_repondre: boolean }>(
      `${environment.apiUrl}/formulaires-terrain-types/`);
  }

  liste(): Observable<FormulaireTerrain[]> { return this.http.get<FormulaireTerrain[]>(`${this.url}/`); }

  enregistrer(formulaire: Partial<FormulaireTerrain>): Observable<FormulaireTerrain> {
    return formulaire.id
      ? this.http.patch<FormulaireTerrain>(`${this.url}/${formulaire.id}/`, formulaire)
      : this.http.post<FormulaireTerrain>(`${this.url}/`, formulaire);
  }

  supprimer(id: string): Observable<void> { return this.http.delete<void>(`${this.url}/${id}/`); }

  reponses(id: string): Observable<ReponseTerrain[]> { return this.http.get<ReponseTerrain[]>(`${this.url}/${id}/reponses/`); }

  exporter(id: string, type: 'csv' | 'geojson'): Observable<Blob> {
    return this.http.get(`${this.url}/${id}/export/`, { params: { type }, responseType: 'blob' });
  }

  private envoyer(reponse: ReponseAEnvoyer): Observable<{ id: string; deja_recue: boolean }> {
    return this.http.post<{ id: string; deja_recue: boolean }>(`${this.url}/${reponse.formulaire}/repondre/`, reponse);
  }

  /** L'image d'une photo jointe (déchiffrée par le serveur, selon les droits de l'appelant). */
  photo(formulaire: string, photo: string): Observable<Blob> {
    return this.http.get(`${this.url}/${formulaire}/photos/${photo}/`, { responseType: 'blob' });
  }

  private envoyerPhoto(photo: PhotoAEnvoyer): Observable<unknown> {
    const octets = Uint8Array.from(atob(photo.image), c => c.charCodeAt(0));
    const corps = new FormData();
    corps.append('identifiant_client', photo.identifiant_client);
    corps.append('identifiant_photo', photo.identifiant_photo);
    corps.append('cle', photo.cle);
    corps.append('fichier', new Blob([octets], { type: 'image/jpeg' }), 'photo.jpg');
    return this.http.post(`${this.url}/${photo.formulaire}/photo/`, corps);
  }

  /** Envoie une photo ; si elle ne peut pas partir maintenant — ou si sa réponse attend encore —
   * la garde pour plus tard. Une photo refusée pour de bon est abandonnée : la réponse, elle,
   * est déjà sauvée. */
  joindrePhoto(photo: PhotoAEnvoyer, reponseEnAttente: boolean): Promise<'envoyee' | 'en_attente' | 'refusee'> {
    const garder = () => this.garder('photo:' + photo.identifiant_photo, photo).then(() => 'en_attente' as const);
    if (reponseEnAttente) return garder();
    return new Promise((resolve, reject) => {
      this.envoyerPhoto(photo).subscribe({
        next: () => resolve('envoyee'),
        error: (err) => (sortDeLEnvoi(err?.status) === 'refus' ? resolve('refusee') : garder().then(resolve, reject)),
      });
    });
  }

  /**
   * Envoie une réponse ; si elle ne peut pas partir maintenant (pas de réseau, serveur en
   * erreur, limite de débit, session à renouveler), la garde (chiffrée) pour plus tard.
   *
   * Rend « envoyee » ou « en_attente ». Un REFUS du serveur (réponse incomplète, questionnaire
   * fermé) est levé tel quel : le garder en file ne servirait à rien, il serait refusé encore.
   * L'identifiant tiré ici accompagne la réponse jusqu'au bout : la renvoyer ne la double pas.
   */
  repondre(reponse: ReponseAEnvoyer): Promise<'envoyee' | 'en_attente'> {
    return new Promise((resolve, reject) => {
      this.envoyer(reponse).subscribe({
        next: () => resolve('envoyee'),
        error: (err) => {
          if (sortDeLEnvoi(err?.status) === 'refus') {
            reject(err);
          } else {
            this.garder(reponse.identifiant_client, reponse).then(() => resolve('en_attente'), reject);
          }
        },
      });
    });
  }

  /** Ce qui attend pour le compte connecté, dans sa zone. */
  async enAttente(): Promise<number> {
    try { return (await relever<Proprietaire>()).filter(e => this.estAMoi(e.valeur)).length; } catch { return 0; }
  }

  /**
   * Tente d'envoyer ce qui attend pour le compte connecté. Rend le nombre de réponses parties ;
   * `dernierPassage` dit ce qui a été refusé pour de bon et ce qui est gardé après une erreur.
   *
   * Ce qu'un autre compte a saisi sur le même appareil, ou ce qui a été saisi dans l'autre zone
   * (réel / formation), n'est pas envoyé d'ici : il attend son auteur.
   */
  async viderLaFile(): Promise<number> {
    let parties = 0;
    this.dernierPassage = { refusees: 0, gardees: 0 };
    let attente: { identifiant: string; valeur: (ReponseAEnvoyer | PhotoAEnvoyer) & Proprietaire }[] = [];
    try { attente = await relever<(ReponseAEnvoyer | PhotoAEnvoyer) & Proprietaire>(); } catch { return 0; }
    attente = attente.filter(e => this.estAMoi(e.valeur));
    // Les réponses d'abord : une photo ne se range que sur une réponse déjà arrivée.
    const estPhoto = (i: string) => i.startsWith('photo:');
    attente.sort((a, b) => Number(estPhoto(a.identifiant)) - Number(estPhoto(b.identifiant)));
    const reponsesGardees = new Set<string>();
    for (const { identifiant, valeur } of attente) {
      // La photo d'une réponse restée en file attend avec elle.
      if (estPhoto(identifiant) && reponsesGardees.has(valeur.identifiant_client)) continue;
      const nue = FormulaireTerrainService.sansProprietaire(valeur);
      const envoi: Observable<unknown> = estPhoto(identifiant)
        ? this.envoyerPhoto(nue as PhotoAEnvoyer) : this.envoyer(nue as ReponseAEnvoyer);
      const issue = await new Promise<'ok' | SortEnvoiTerrain>(resolve => {
        envoi.subscribe({
          next: () => resolve('ok'),
          error: (err) => resolve(sortDeLEnvoi(err?.status)),
        });
      });
      if (issue === 'reseau') {               // rien ne passe pour l'instant : inutile d'insister
        attente.filter(e => !estPhoto(e.identifiant)).forEach(e => reponsesGardees.add(e.valeur.identifiant_client));
        break;
      }
      if (issue === 'a_garder') {             // le serveur a échoué sur celle-ci : elle reste
        this.dernierPassage.gardees++;
        if (!estPhoto(identifiant)) reponsesGardees.add(valeur.identifiant_client);
        continue;
      }
      // Partie, ou refusée pour de bon (questionnaire fermé entre-temps) : dans les deux cas
      // elle n'a plus rien à faire dans la file.
      await retirer(identifiant);
      if (issue === 'refus') this.dernierPassage.refusees++;
      if (issue === 'ok' && !estPhoto(identifiant)) parties++;
    }
    return parties;
  }
}

/**
 * Réduit une photo avant l'envoi : 1 600 px de grand côté, JPEG.
 *
 * Un téléphone sort des images de 4 à 12 Mo ; sur le réseau d'une zone sinistrée, c'est une
 * réponse qui ne part pas. 1 600 px suffisent à lire une fissure ou une laisse de crue, pour
 * 200 à 400 ko. Le passage par le canevas retire aussi les métadonnées de l'appareil — dont la
 * position, qui ne doit partir que si l'agent choisit de la joindre.
 */
export async function reduirePhoto(fichier: Blob, grandCote = 1600, qualite = 0.8): Promise<string> {
  const image = await createImageBitmap(fichier);
  const echelle = Math.min(1, grandCote / Math.max(image.width, image.height));
  const canevas = document.createElement('canvas');
  canevas.width = Math.round(image.width * echelle);
  canevas.height = Math.round(image.height * echelle);
  canevas.getContext('2d')!.drawImage(image, 0, 0, canevas.width, canevas.height);
  image.close();
  return canevas.toDataURL('image/jpeg', qualite).split(',')[1];
}
