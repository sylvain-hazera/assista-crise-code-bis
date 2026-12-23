import { Component, EventEmitter, Input, Output, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';

import { allegerPhoto } from '../../../utils/envoi-public';

interface PickedPhoto {
  file: File;
  url: string;
  principale: boolean;
}

/**
 * Sélecteur de galerie photo (jusqu'à `maxFiles`, 10 par défaut) mutualisé entre les
 * formulaires publics d'offre et de demande d'aide — remplace le simple `<input type=file>`
 * mono-photo dupliqué dans chacun. Une des photos sélectionnées est désignée "principale"
 * (la première ajoutée par défaut, mais l'utilisateur peut en choisir une autre) : elle est
 * toujours renvoyée en tête du tableau émis par `selectionChanged`, pour que l'appelant puisse
 * l'envoyer telle quelle dans le champ `photo` existant de l'offre/demande (inchangé), et
 * poster les suivantes séparément vers la galerie (OfferPhoto/RequestPhoto).
 */
@Component({
  selector: 'app-photo-gallery-picker',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './photo-gallery-picker.component.html',
  styleUrl: './photo-gallery-picker.component.scss',
})
export class PhotoGalleryPickerComponent implements OnDestroy {
  @Input() maxFiles = 10;
  @Output() selectionChanged = new EventEmitter<File[]>();

  photos: PickedPhoto[] = [];
  errorMessage = '';

  private static readonly VALID_TYPES = ['image/jpeg', 'image/jpg', 'image/png', 'image/gif'];
  private static readonly MAX_SIZE = 5 * 1024 * 1024;

  /** Remplaçable dans les essais : la vraie réduction décode l'image dans le navigateur. */
  alleger: (fichier: File) => Promise<File> = fichier => allegerPhoto(fichier);
  /** Vrai pendant qu'une photo lourde est réduite : le sélecteur le dit. */
  preparation = false;

  async onFilesSelected(event: Event): Promise<void> {
    const input = event.target as HTMLInputElement;
    const files = input.files ? Array.from(input.files) : [];
    input.value = ''; // permet de resélectionner le même fichier plus tard si retiré

    this.errorMessage = '';
    this.preparation = true;
    try {
      for (const choisi of files) {
        if (this.photos.length >= this.maxFiles) {
          this.errorMessage = `Maximum ${this.maxFiles} photos.`;
          break;
        }
        if (!PhotoGalleryPickerComponent.VALID_TYPES.includes(choisi.type)) {
          this.errorMessage = 'Veuillez sélectionner des images valides (JPEG, PNG, GIF).';
          continue;
        }
        // Une photo lourde est réduite au lieu d'être refusée : un téléphone récent dépasse
        // couramment 5 Mo, et la personne n'a aucun moyen de l'alléger elle-même.
        const file = await this.alleger(choisi);
        if (file.size > PhotoGalleryPickerComponent.MAX_SIZE) {
          this.errorMessage = "Cette image dépasse 5 Mo et n'a pas pu être réduite : choisissez-en une autre.";
          continue;
        }
        if (this.photos.length >= this.maxFiles) {
          this.errorMessage = `Maximum ${this.maxFiles} photos.`;
          break;
        }
        this.photos.push({
          file,
          url: URL.createObjectURL(file),
          principale: this.photos.length === 0, // la toute première ajoutée devient principale par défaut
        });
      }
    } finally {
      this.preparation = false;
    }
    this.emitSelection();
  }

  setPrincipale(index: number): void {
    this.photos.forEach((p, i) => p.principale = i === index);
    this.emitSelection();
  }

  remove(index: number): void {
    const wasPrincipale = this.photos[index].principale;
    URL.revokeObjectURL(this.photos[index].url);
    this.photos.splice(index, 1);
    if (wasPrincipale && this.photos.length > 0) {
      this.photos[0].principale = true;
    }
    this.emitSelection();
  }

  private emitSelection(): void {
    const principale = this.photos.find(p => p.principale);
    const autres = this.photos.filter(p => !p.principale);
    const ordered = principale ? [principale, ...autres] : autres;
    this.selectionChanged.emit(ordered.map(p => p.file));
  }

  ngOnDestroy(): void {
    this.photos.forEach(p => URL.revokeObjectURL(p.url));
  }
}
