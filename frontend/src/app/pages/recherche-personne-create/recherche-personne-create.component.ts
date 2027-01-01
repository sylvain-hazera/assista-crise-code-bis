import { RETOUR_STANDARD, SaisieStandard, lireSaisieStandard, marquerSaisieStandard, nouvelleSaisiePourAutrui } from '../../shared/utils/saisie-standard';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Component } from '@angular/core';
import { CrisisService } from '../../services/crisis.service';
import { RecherchePersonneService } from '../../services/recherche-personne.service';
import { AuthService } from '../../auth/services/auth.service';
import { Router, RouterLink } from '@angular/router';
import { allegerPhoto, identifiantClient, messageEchecEnvoi } from '../../shared/utils/envoi-public';

@Component({
  selector: 'app-recherche-personne-create',
  standalone: true,
  imports: [
    CommonModule,
    RouterLink,
    FormsModule
  ],
  templateUrl: './recherche-personne-create.component.html',
  styleUrls: ['./recherche-personne-create.component.scss']
})
export class RecherchePersonneCreateComponent {

  crises: any[] = [];

  /** Les fiches déjà déposées par ce proche, qu'il peut relire. */
  mesFiches: { id: string; prenom: string; nom: string; statut: string }[] = [];

  modele: any = {
    source: 'EHPAD'
  };

  fichier?: File;
  previewUrl: string | null = null;

  /** Vrai dès l'appui sur « Créer la recherche » et jusqu'à l'issue : l'envoi d'une photo peut
   * durer, et chaque appui de plus créait une fiche de plus. */
  envoiEnCours = false;
  /** Ce qui s'est passé quand l'envoi a échoué ; la saisie reste à l'écran. */
  erreurEnvoi = '';
  /** Tiré à l'ouverture, renvoyé à chaque essai : le serveur peut y reconnaître une fiche déjà reçue. */
  private readonly identifiantDepot = identifiantClient();
  /** Remplaçable dans les essais : la vraie réduction décode l'image dans le navigateur. */
  alleger: (fichier: File) => Promise<File> = fichier => allegerPhoto(fichier);

  constructor(
    private service: RecherchePersonneService,
    private crisisService: CrisisService,
    private authService: AuthService,
    private router: Router
  ) {}

  async onFileSelected(event: any): Promise<void> {

    if (
      event.target.files &&
      event.target.files.length > 0
    ) {

      // Une photo de téléphone pèse couramment 5 à 12 Mo : réduite ici, elle part en quelques
      // secondes au lieu de plusieurs minutes sur un réseau faible.
      const file = await this.alleger(event.target.files[0]);

      this.fichier = file;

      this.previewUrl =
        URL.createObjectURL(file);

    }

  }

  /** Non nul quand le standard de crise remplit ce formulaire pour quelqu'un qui téléphone. */
  saisieStandard: SaisieStandard | null = null;

  get peutSaisirPourAutrui(): boolean { return !!this.authService.isInstitutionalEffective?.(); }

  /** Coche ou décoche « enregistré par la collectivité à la demande de la personne ». */
  definirPourAutrui(coche: boolean): void {
    this.saisieStandard = coche ? nouvelleSaisiePourAutrui() : null;
    const moi = this.authService.getCurrentUser();
    this.modele.contact_nom = coche ? '' : `${moi?.first_name ?? ''} ${moi?.last_name ?? ''}`.trim();
    this.modele.contact_email = coche ? '' : (moi?.email ?? '');
    this.modele.contact_telephone = coche ? '' : (moi?.phone_number || '');
  }

  ngOnInit(): void {

    this.crisisService
      .getAll()
      .subscribe(data => {

        this.crises = data;

      });

    this.saisieStandard = lireSaisieStandard(this.authService);

    if (!this.peutSaisirPourAutrui) {
      this.service.mesRecherches().subscribe({ next: fiches => { this.mesFiches = fiches; }, error: () => {} });
    }

    const currentUser =
      this.authService.getCurrentUser();

    // Au standard, le contact est l'appelant : rien n'est repris du compte de l'agent.
    if (currentUser && !this.saisieStandard) {

      this.modele.contact_nom =
        `${currentUser.first_name ?? ''} ${currentUser.last_name ?? ''}`.trim();

      this.modele.contact_email =
        currentUser.email ?? '';

      this.modele.contact_telephone =
        currentUser.phone_number || '';
    }
  }

  /** Le motif donné par le serveur (premier champ refusé), sinon une phrase générale. */
  private motifDuRefus(err: any): string {
    const corps = err?.error;
    if (corps && typeof corps === 'object') {
      if (typeof corps.detail === 'string') return corps.detail;
      if (typeof corps.error === 'string') return corps.error;
      const champ = Object.keys(corps)[0];
      const valeur = champ ? (Array.isArray(corps[champ]) ? corps[champ][0] : corps[champ]) : null;
      if (typeof valeur === 'string') return `La fiche n'a pas été créée (${champ}) : ${valeur}`;
    }
    return 'La fiche n\'a pas été créée. Votre saisie est conservée : vérifiez-la, puis réessayez.';
  }

  enregistrer(): void {

    if (this.envoiEnCours) return;
    this.erreurEnvoi = '';

    if (!this.modele.crise) {

      alert(
        'Veuillez sélectionner une crise'
      );

      return;

    }

    const formData = new FormData();

    Object.keys(this.modele).forEach(key => {

      if (
        this.modele[key] !== null &&
        this.modele[key] !== undefined
      ) {

        formData.append(
          key,
          this.modele[key]
        );

      }

    });

    if (this.fichier) {

      formData.append(
        'photo',
        this.fichier
      );

    }

    marquerSaisieStandard(formData, this.saisieStandard);
    formData.append('identifiant_client', this.identifiantDepot);

    this.envoiEnCours = true;

    this.service
      .create(formData)
      .subscribe({ next: (fiche) => {
        if (this.saisieStandard) { this.router.navigate([RETOUR_STANDARD]); return; }

        // Le dépôt est ouvert à tout compte authentifié (voir public.routes.ts), mais la liste
        // /recherches-personnes reste réservée aux acteurs institutionnels (institutional
        // EffectiveGuard) -- y rediriger un simple citoyen qui vient de déposer sa fiche le
        // renvoyait tout droit sur /admin/acces-refuse, juste après un dépôt réussi. Seul un
        // acteur institutionnel est renvoyé vers le registre ; les autres vers leur propre fiche,
        // qu'ils peuvent relire (31/12/2026).
        if (this.authService.isInstitutionalEffective()) this.router.navigate(['/recherches-personnes']);
        else this.router.navigate(fiche?.id ? ['/recherches-personnes', fiche.id] : ['/accueil']);

      }, error: (err) => {
        this.envoiEnCours = false;
        this.erreurEnvoi = messageEchecEnvoi(err) ?? this.motifDuRefus(err);
      } });

  }

}
