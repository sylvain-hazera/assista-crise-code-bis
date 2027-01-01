import { Routes } from '@angular/router';
import { HomeComponent } from './home/home.component';
import { GuideComponent } from './guide/guide.component';
import { AboutComponent } from './about/about.component';
import { GlobalMapComponent } from './global-map/global-map.component';
import { CrisisComponent } from './crisis/crisis.component';
import { authGuard } from '../core/guards/auth.guard';
import { adminGuard, benevolatGuard, institutionalEffectiveGuard, manifestationsGuard } from '../core/guards/admin.guard';
import { RecherchesPersonnesComponent } from '../pages/recherches-personnes/recherches-personnes.component';
import { RecherchePersonneCreateComponent } from '../pages/recherche-personne-create/recherche-personne-create.component';
import { RecherchePersonneDetailComponent } from '../pages/recherche-personne-detail/recherche-personne-detail.component';

export const PUBLIC_ROUTES: Routes = [
  { path: '', redirectTo: 'accueil', pathMatch: 'full' },
      { path: 'accueil', component: HomeComponent },
      {path: 'guide', component: GuideComponent},
      {path: 'carte', component: GlobalMapComponent},
      {path: 'crises', component: CrisisComponent},
      {path: 'info', component: AboutComponent},
      {
        path: 'login',
        loadComponent: () => import('../auth/component/login/login.component')
          .then(m => m.LoginComponent)
      },
      {
        path: 'register',
        loadComponent: () => import('../auth/component/register/register.component')
          .then(m => m.RegisterComponent)
      },
      {
        // Lien d'invitation d'une association (« Membres › Liens d'invitation ») : il pointait
        // vers une page inexistante jusqu'au 15/12/2026. Les paramètres (?invitation=) suivent.
        path: 'inscription',
        redirectTo: 'register',
      },
      {
        // Écran d'attente affiché juste après l'inscription (voir VerifierEmailComponent).
        path: 'verifier-email',
        loadComponent: () => import('../auth/component/verifier-email/verifier-email.component')
          .then(m => m.VerifierEmailComponent)
      },
      {
        path: 'activate-account/:uidb64/:token',
        loadComponent: () => import('../auth/component/activate-account/activate-account.component')
          .then(m => m.ActivateAccountComponent)
      },
      {
        path: 'completer-inscription',
        canActivate: [authGuard],
        loadComponent: () => import('../auth/component/completer-inscription/completer-inscription.component')
          .then(m => m.CompleterInscriptionComponent)
      },
      {
        // Page ouverte par le QR code d'une attestation de mobilisation. PAS de garde
        // d'authentification, et c'est voulu : un controleur exterieur (gendarmerie) doit
        // pouvoir verifier l'authenticite d'un document. C'est le SERVEUR qui decide du
        // niveau de detail -- complet pour un compte connecte, reduit sinon (voir
        // verdict_mobilisation) -- parce qu'une garde cote navigateur ne protege rien.
        path: 'verifier-mobilisation/:jeton',
        loadComponent: () => import('./verification-mobilisation/verification-mobilisation.component')
          .then(m => m.VerificationMobilisationComponent)
      },
      {
        path: 'connexion-magique/:uidb64/:token',
        loadComponent: () => import('../auth/component/magic-login/magic-login.component')
          .then(m => m.MagicLoginComponent)
      },
      {
        // Code de sécurité du compte. Sans garde : la page sert aussi à qui vient de
        // s'identifier mais ne peut pas ouvrir de session avant d'avoir activé son code
        // (délai passé) — elle renvoie elle-même vers la connexion dans les autres cas.
        path: 'securite-du-compte',
        loadComponent: () => import('../auth/component/securite-compte/securite-compte.component')
          .then(m => m.SecuriteCompteComponent)
      },
      {
        path: 'mot-de-passe-oublie',
        loadComponent: () => import('../auth/component/forgot-password/forgot-password.component')
          .then(m => m.ForgotPasswordComponent)
      },
      {
        path: 'reinitialiser-mot-de-passe/:uidb64/:token',
        loadComponent: () => import('../auth/component/reset-password/reset-password.component')
          .then(m => m.ResetPasswordComponent)
      },
      {
        path: 'dossier-suivi/:id',
        canActivate: [authGuard],
        loadComponent: () => import('./dossier-suivi/dossier-suivi.component')
          .then(m => m.DossierSuiviComponent)
      },
      {
        path: 'confirmation-ressource/:token',
        loadComponent: () => import('./engagement-ressource/engagement-ressource.component')
          .then(m => m.EngagementRessourceComponent)
      },
      {
        // Carte des points d'eau d'une crise feu pour le CODIS, sans compte (24/11/2026).
        path: 'codis/:jeton',
        loadComponent: () => import('./codis/carte-codis.component').then(m => m.CarteCodisComponent)
      },
      {
        // Lien des messages automatiques d'activation de PCS (05/12/2026, core/diffusion_pcs.py).
        path: 'suivi-pcs/:jeton',
        loadComponent: () => import('./suivi-pcs/suivi-pcs.component').then(m => m.SuiviPcsComponent)
      },
      {
        path: 'confirmation-pcs/:token',
        loadComponent: () => import('./confirmation-pcs/confirmation-pcs.component')
          .then(m => m.ConfirmationPcsComponent)
      },
      {
        path: 'repondre-offre/:token',
        loadComponent: () => import('./offer-reponse/offer-reponse.component')
          .then(m => m.OfferReponseComponent)
      },
      {
        path: 'modifier-demande/:token',
        loadComponent: () => import('./request-edition/request-edition.component')
          .then(m => m.RequestEditionComponent)
      },
      {
        path: 'modifier-signalement/:token',
        loadComponent: () => import('./information-edition/information-edition.component')
          .then(m => m.InformationEditionComponent)
      },
      {
        // Page d'arrivee du lien d'activation d'un benevole importe : il relit sa fiche,
        // depose ses justificatifs et peut choisir un mot de passe.
        path: 'ma-fiche-benevole',
        canActivate: [authGuard],
        loadComponent: () => import('../pages/ma-fiche-benevole/ma-fiche-benevole.component')
          .then(m => m.MaFicheBenevoleComponent)
      },
      {
        path: 'settings',
        canActivate: [authGuard],
        loadComponent: () => import('./settings/settings.component')
          .then(m => m.SettingsComponent)
      },
      {
        // Relais série depuis un navigateur, pour un poste où l'on ne peut rien installer
        // (voir backend/core/relais_navigateur.py). Authentifiée : le relais injecte des
        // trames dans le maillage.
        path: 'devenir-passerelle',
        canActivate: [authGuard],
        loadComponent: () => import('../pages/devenir-passerelle/devenir-passerelle.component')
          .then(m => m.DevenirPasserelleComponent)
      },
      {
        // La LISTE de ses équipes, groupées engagées / permanentes. Le menu ne menait
        // jusqu'ici qu'à `/mon-equipe/<première trouvée>`, alors qu'on appartient souvent à
        // plusieurs (sa section, sa commune, l'équipe constituée pour la crise en cours).
        path: 'mes-equipes',
        canActivate: [authGuard],
        loadComponent: () => import('../pages/mes-equipes/mes-equipes.component')
          .then(m => m.MesEquipesComponent)
      },
      {
        path: 'mon-equipe/:id',
        canActivate: [authGuard],
        loadComponent: () => import('../pages/mon-equipe/mon-equipe.component')
          .then(m => m.MonEquipeComponent)
      },
      {
        path: 'mon-equipe/:id/hebergement',
        canActivate: [authGuard],
        loadComponent: () => import('../pages/hebergement-matching/hebergement-matching.component')
          .then(m => m.HebergementMatchingComponent)
      },
      {
        // Même composant que /mon-equipe/<id>/hebergement, sans équipe dans l'URL : il
        // demande alors de quelle équipe il s'agit, ou explique pourquoi il n'y a rien.
        // Sans cette route, la page était introuvable depuis le menu (demande du 12/11/2026).
        path: 'hebergement',
        canActivate: [authGuard],
        loadComponent: () => import('../pages/hebergement-matching/hebergement-matching.component')
          .then(m => m.HebergementMatchingComponent)
      },
      {
        path: 'mon-releve',
        canActivate: [authGuard],
        loadComponent: () => import('../pages/mon-releve/mon-releve.component')
          .then(m => m.MonReleveComponent)
      },
      {
        // Manifestations d'association (26/11/2026) : un bénévole est un compte ordinaire.
        path: 'manifestations',
        canActivate: [authGuard, manifestationsGuard],
        loadComponent: () => import('../pages/manifestations/manifestations.component')
          .then(m => m.ManifestationsComponent)
      },
      {
        // Rejoindre une association déjà inscrite, avec son compte (15/12/2026) : annuaire ou
        // lien d'invitation, la candidature part au bureau. Publique : sans compte, la page
        // renvoie vers l'inscription avec l'association déjà choisie.
        path: 'candidater-association',
        loadComponent: () => import('../pages/candidater-association/candidater-association.component')
          .then(m => m.CandidaterAssociationComponent)
      },
      {
        // Une association existante demande à rejoindre le réseau (26/11/2026). Publique : la page
        // explique qu'il faut un compte, puis porte le formulaire.
        path: 'rejoindre-association',
        loadComponent: () => import('../pages/rejoindre-association/rejoindre-association.component')
          .then(m => m.RejoindreAssociationComponent)
      },
      {
        path: 'benevolat',
        canActivate: [authGuard, benevolatGuard],
        loadComponent: () => import('../pages/benevolat/benevolat.component')
          .then(m => m.BenevolatComponent)
      },
      {
        path: 'mes-interventions',
        canActivate: [authGuard],
        loadComponent: () => import('../pages/mes-interventions/mes-interventions.component')
          .then(m => m.MesInterventionsComponent)
      },
      {
        path: 'rejoindre-collectivite/:jeton',
        loadComponent: () => import('./rejoindre-collectivite/rejoindre-collectivite.component')
          .then(m => m.RejoindreCollectiviteComponent)
      },
      {
        path: 'depot-enregistre',
        loadComponent: () => import('./depot-enregistre/depot-enregistre.component')
          .then(m => m.DepotEnregistreComponent)
      },
      {
        path: 'help-proposal',
        loadComponent: () => import('./forms/propose-help-form/propose-help-form.component')
          .then(m => m.ProposeHelpFormComponent)
      },
      {
        path: 'help-request',
        loadComponent: () => import('./forms/request-help-form/request-help-form.component')
          .then(m => m.RequestHelpFormComponent)
      },
      {
        path: 'other-declaration',
        loadComponent: () => import('./forms/other-declaration-form/other-declaration-form.component')
          .then(m => m.OtherDeclarationFormComponent)
      },
      {
        path: 'crisis-declaration',
        canActivate: [adminGuard],
        loadComponent: () => import('./forms/declare-crisis-form/declare-crisis-form.component')
          .then(m => m.DeclareCrisisFormComponent)
      },
      {
        path: 'mentions-legales',
        loadComponent: () => import('./legal/mentions-legales/mentions-legales.component')
          .then(m => m.MentionsLegalesComponent)
      },
      {
        path: 'convention-sous-traitance',
        loadComponent: () => import('./legal/convention-sous-traitance/convention-sous-traitance.component')
          .then(m => m.ConventionSousTraitanceComponent)
      },
      {
        path: 'cgu',
        loadComponent: () => import('./legal/cgu/cgu.component')
          .then(m => m.CguComponent)
      },
      {
        path: 'rgpd',
        loadComponent: () => import('./legal/rgpd/rgpd.component')
          .then(m => m.RgpdComponent)
      },
      {
        path: 'credits',
        loadComponent: () => import('./legal/credits/credits.component')
          .then(m => m.CreditsComponent)
      },
      {
        // Institutionnels seulement : données d'une personne qui n'a pas pu consentir (voir /rgpd).
        path: 'recherches-personnes',
        canActivate: [institutionalEffectiveGuard],
        component: RecherchesPersonnesComponent
      },
      {
        // Dépôt ouvert à tout compte authentifié (un proche disparu), comme Request/Offer/Information ;
        // consultation et gestion du registre restent institutionnelles
        // (RecherchePersonneViewSet.get_permissions).
        path: 'recherches-personnes/new',
        canActivate: [authGuard],
        component: RecherchePersonneCreateComponent
      },
      {
        // Le proche relit la fiche qu'il a déposée ; le serveur refuse celles des autres (31/12/2026).
        path: 'recherches-personnes/:id',
        canActivate: [authGuard],
        component: RecherchePersonneDetailComponent
      },
      {
        // Avis d'appels aux dons, lisibles de tous : ce qu'il faut et ce qui reste à couvrir. S'engager
        // passe par une institution du réseau (voir backend/core/appels_dons.py, avis_publics).
        path: 'appels-aux-dons',
        loadComponent: () => import('../pages/avis-dons/avis-dons.component').then(m => m.AvisDonsComponent)
      },
      {
        // Lien personnel reçu par courriel quand la clôture d'une crise est proposée : sans
        // compte, le rapport part à l'adresse du lien (core/cloture_crise.py).
        path: 'rapport/:jeton',
        loadComponent: () => import('../pages/recevoir-rapport/recevoir-rapport.component')
          .then(m => m.RecevoirRapportComponent)
      },
      {
        // Public (carte + dépôt de rattachement) -- les actions de gestion sont conditionnées
        // côté backend (voir Habitation.peut_gerer), pas ici : un visiteur sans délégation voit
        // la page mais aucun bouton d'action ne fonctionne pour lui.
        path: 'referencement-degats',
        loadComponent: () => import('../pages/habitations/habitations-page/habitations-page.component')
          .then(m => m.HabitationsPageComponent)
      },
      {
        // Atteint uniquement via le magic-link envoyé après acceptation d'un rattachement
        // (voir RattachementHabitationViewSet._traiter) -- authGuard car l'utilisateur est déjà
        // authentifié à ce stade par MagicLoginComponent avant la redirection next_url.
        path: 'habitation-suivi/:id',
        canActivate: [authGuard],
        loadComponent: () => import('../pages/habitations/habitation-suivi-public/habitation-suivi-public.component')
          .then(m => m.HabitationSuiviPublicComponent)
      },
];
