import { Component, OnDestroy, OnInit } from '@angular/core';
import { Subscription } from 'rxjs';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { CompagnonMeshtasticService } from '../../services/compagnon-meshtastic.service';
import { MeshLocalDetecterService } from '../../services/mesh-local-detecter.service';
import { CanalMeshtasticService } from '../../services/canal-meshtastic.service';
import { ContactMeshtasticService } from '../../services/contact-meshtastic.service';
import { NoeudUtilisateurMeshtasticService } from '../../services/noeud-utilisateur-meshtastic.service';
import { UserService } from '../../services/user.service';
import { RattachementNoeudRadioService } from '../../services/rattachement-noeud-radio.service';
import { AuthService } from '../../auth/services/auth.service';
import { RelaisLocalService } from '../../services/relais-local.service';
import { ConnecterRadioComponent } from '../../shared/components/common/connecter-radio/connecter-radio.component';
import { RelaisLocauxComponent } from '../../shared/components/common/relais-locaux/relais-locaux.component';
import { CompagnonMeshtastic } from '../../shared/models/compagnon-meshtastic.model';
import { CanalMeshtastic } from '../../shared/models/canal-meshtastic.model';
import { ContactMeshtastic } from '../../shared/models/contact-meshtastic.model';
import { NoeudUtilisateurMeshtastic } from '../../shared/models/noeud-utilisateur-meshtastic.model';
import { User } from '../../shared/models/user.model';
import { RouteMeshtastic, RoutageMeshtastic } from '../../shared/models/routage-meshtastic.model';
import { RattachementNoeudRadio } from '../../shared/models/rattachement-noeud-radio.model';
import { TableTriFiltre } from '../../shared/utils/table-tri-filtre';
import { ThFiltreComponent, ThTriComponent } from '../../shared/components/common/table-tri/table-tri.components';
import { estMetropole, territoireActif } from '../../shared/utils/territoire';
import { messageErreurServeur } from '../../shared/utils/message-erreur';

/** Page de paramétrage Meshtastic : déclarer une identité de nœud logicielle (companion, sans
 * matériel — voir meshtastic-bridge/README.md), des canaux (PSK partagée), et associer les
 * nœuds détectés sur le mesh à des comptes utilisateurs. Le chiffrement (PSK canal, PKI) est
 * réimplémenté à la main et non fiable sur tous les brokers (ex: Gaulix, voir
 * CompagnonMeshtastic.chiffrement_supporte) : à manier avec précaution. */
@Component({
  selector: 'app-meshtastic-companions',
  standalone: true,
  imports: [CommonModule, FormsModule, ThTriComponent, ThFiltreComponent, ConnecterRadioComponent, RouterLink,
            RelaisLocauxComponent],
  templateUrl: './meshtastic-companions.component.html',
  styleUrl: './meshtastic-companions.component.scss',
})
export class MeshtasticCompanionsComponent implements OnInit, OnDestroy {
  /** Relais navigateur (14/11/2026) : les lignes relayées depuis CE poste. */
  relaisActifs = new Set<string>();
  relaisAvertissement = '';
  private abonnementRelais: Subscription | null = null;


  companions: CompagnonMeshtastic[] = [];
  loading = true;
  errorMessage = '';

  // Détection automatique (usage offline, sans internet) : on donne juste IP + port d'un vrai
  // appareil, le serveur essaie une vraie connexion Meshtastic puis MeshCore et crée le
  // companion correspondant tout seul — voir MeshLocalDetecterService.
  detectIp = '';
  detectPort = 4403;
  detectNom = '';
  detecting = false;
  detectError = '';
  detectResultat = '';

  nouveauNom = '';
  nouveauNodeNum: number | null = null;
  nouveauLongName = '';
  nouveauShortName = '';
  nouveauBrokerHost = 'mqtt.gaulix.fr';
  nouveauBrokerPort = 1883;
  // "Traitement/msh/EU_868" et pas "msh/EU_868" pour Gaulix — vérifié en sniffant leur broker
  // en direct, contrairement à leur documentation publique (voir CompagnonMeshtastic.topic_racine).
  // Hors métropole (19/12/2026) : la racine standard de la région du territoire.
  nouveauTopicRacine = estMetropole() ? 'Traitement/msh/EU_868' : `msh/${territoireActif().region_meshtastic}`;
  nouveauChiffrementSupporte = false;
  nouveauMqttUsername = '';
  nouveauMqttPassword = '';
  nouveauMqttUseTls = false;
  creating = false;

  editingCompanionId: string | null = null;
  editNom = '';
  editBrokerHost = '';
  editBrokerPort = 1883;
  editTopicRacine = '';
  editTopicRacineEmission = '';
  editChiffrementSupporte = false;
  editActif = true;
  editRelaisReseau = false;
  editMqttUsername = '';
  editMqttPassword = '';
  editMqttUseTls = false;
  saving = false;

  canaux: CanalMeshtastic[] = [];
  nouveauCanalNom = '';
  nouveauCanalPsk = '';
  nouveauCanalPrincipal = false;
  nouveauCanalCompagnonId = '';
  creatingCanal = false;

  noeuds: NoeudUtilisateurMeshtastic[] = [];
  utilisateurs: User[] = [];
  nouveauNoeudUtilisateurId = '';
  nouveauNoeudNodeNum: number | null = null;
  nouveauNoeudNom = '';
  creatingNoeud = false;

  contacts: ContactMeshtastic[] = [];

  /** Routage : par quelle passerelle chaque nœud a été entendu, et par où l'atteindre. Chargé en
   * un appel pour tout le tableau (voir ContactMeshtasticService.routage). */
  routage: RoutageMeshtastic | null = null;
  routesParNoeud = new Map<number, RouteMeshtastic>();
  routageEnCours = false;
  routageErreur = '';

  /** Tri et filtrage des quatre tableaux de la page. Un objet par tableau, déclaré ici : les
   * accesseurs disent ce qu'une colonne vaut pour le tri (nombre, date, booléen) et ce qu'elle
   * vaut pour le filtre (le texte lu à l'écran) — voir shared/utils/table-tri-filtre.ts. */
  triCompagnons = new TableTriFiltre<CompagnonMeshtastic>({
    nom: { valeur: c => c.nom },
    node_num: { valeur: c => c.node_num, texte: c => this.nodeNumHex(c.node_num) },
    broker: { valeur: c => this.brokerTexte(c), texte: c => this.brokerTexte(c) },
    chiffrement: { valeur: c => c.chiffrement_supporte, texte: c => c.chiffrement_supporte ? 'Supporté' : 'Clair forcé' },
    cle: { valeur: c => c.x25519_public_key_hex || null, texte: c => c.x25519_public_key_hex || '' },
    statut: { valeur: c => c.dernier_etat || null, texte: c => c.dernier_etat || 'jamais connecté' },
    // Date de tri réelle, pas la chaîne affichée : « 09/11 » et « 10/01 » ne se trient pas
    // dans le bon ordre en texte.
    connexion: { valeur: c => this.date(c.derniere_connexion), texte: c => this.dateTexte(c.derniere_connexion) },
    id: { valeur: c => c.id },
  }, 'nom');

  triCanaux = new TableTriFiltre<CanalMeshtastic>({
    nom: { valeur: c => c.nom },
    broker: { valeur: c => c.compagnon_nom || 'Tous les brokers' },
    // La clé n'est jamais servie (`psk_hex` est en écriture seule) : on lit `cle_publique`, que le
    // serveur calcule. Lire `psk_hex` annonçait « Non » pour tous les canaux, chiffrés compris.
    chiffre: { valeur: c => c.cle_publique === false, texte: c => this.libelleChiffre(c) },
    principal: { valeur: c => !!c.principal, texte: c => c.principal ? 'Oui' : 'Non' },
    actif: { valeur: c => !!c.actif, texte: c => c.actif ? 'Oui' : 'Non' },
  }, 'nom');

  triContacts = new TableTriFiltre<ContactMeshtastic>({
    nom: { valeur: c => c.long_name || c.short_name || null, texte: c => c.long_name || c.short_name || '' },
    node_num: { valeur: c => c.node_num, texte: c => this.nodeNumHex(c.node_num) },
    materiel: { valeur: c => c.hardware_model || null, texte: c => c.hardware_model || '' },
    cle: { valeur: c => !!c.public_key_hex, texte: c => c.public_key_hex ? 'Oui (PKI possible)' : 'Non (PSK canal seulement)' },
    passerelles: { valeur: c => this.passerellesTexte(c), texte: c => this.passerellesTexte(c) },
    // Les nœuds qu'aucune passerelle n'entend ont `sauts` à null : ils finissent en dernier dans
    // les deux sens de tri, parce que « inatteignable » n'est pas « à zéro saut ».
    sauts: { valeur: c => this.routesParNoeud.get(c.node_num)?.sauts ?? null,
             texte: c => this.sautsTexte(c) },
    joindre: { valeur: c => this.routesParNoeud.get(c.node_num)?.compagnon_nom || null,
               texte: c => this.routesParNoeud.get(c.node_num)?.raison || '' },
    contact: { valeur: c => this.date(c.dernier_advert), texte: c => this.dateTexte(c.dernier_advert) },
    attribue: { valeur: c => c.deja_associe, texte: c => c.deja_associe ? 'Oui' : 'Non' },
    responsable: { valeur: c => this.responsable(c.node_num) || null,
                   texte: c => this.responsable(c.node_num) || '' },
  }, 'contact', -1);

  triNoeuds = new TableTriFiltre<NoeudUtilisateurMeshtastic>({
    utilisateur: { valeur: n => n.utilisateur_nom || null, texte: n => n.utilisateur_nom || '' },
    nom_noeud: { valeur: n => n.nom_noeud || null, texte: n => n.nom_noeud || '' },
    node_num: { valeur: n => n.node_num, texte: n => this.nodeNumHex(n.node_num) },
    actif: { valeur: n => !!n.actif, texte: n => n.actif ? 'Oui' : 'Non' },
  }, 'utilisateur');

  /** « Chiffré » d'un canal, d'après ce que le serveur en dit (la clé elle-même n'est pas lue). */
  libelleChiffre(c: CanalMeshtastic): string {
    if (c.cle_publique === undefined) return '—';
    return c.cle_publique ? 'Non (clé connue de tous)' : 'Oui';
  }

  constructor(
    private service: CompagnonMeshtasticService,
    private detecterService: MeshLocalDetecterService,
    private canalService: CanalMeshtasticService,
    private contactService: ContactMeshtasticService,
    private noeudService: NoeudUtilisateurMeshtasticService,
    private userService: UserService,
    private rattachementService: RattachementNoeudRadioService,
    private auth: AuthService,
    private moteurRelais: RelaisLocalService,
  ) {}

  ngOnDestroy(): void {
    // On se désabonne, on n'arrête PAS les relais : ils vivent dans un service.
    this.abonnementRelais?.unsubscribe();
  }

  // ══ Relais navigateur ═══════════════════════════════════════════════════════
  //
  // USB, Bluetooth ou réseau local. Un companion MQTT n'est pas un appareil : rien à brancher.
  // Un companion TCP a déjà son adresse, reprise pour le réseau local.

  estAppareil(c: CompagnonMeshtastic): boolean {
    return c.connexion_type !== 'MQTT';
  }

  radioDeLigne(c: CompagnonMeshtastic): { genre: 'compagnon'; id: string; nom: string } {
    return { genre: 'compagnon', id: c.id, nom: c.nom };
  }

  debrancher(c: CompagnonMeshtastic): void {
    void this.moteurRelais.debrancher(c.id);
  }

  apresBranchement(): void {
    this.relaisAvertissement = this.moteurRelais.dernierAvertissement;
    this.load();
  }

  ngOnInit(): void {
    this.abonnementRelais = this.moteurRelais.liste().subscribe(
      liste => { this.relaisActifs = new Set(liste.map(r => r.compagnonId)); });
    this.load();
    this.loadCanaux();
    this.loadNoeuds();
    this.loadContacts();
    this.chargerRoutage();
    this.chargerRattachements();
    this.userService.getAll().subscribe(data => { this.utilisateurs = data; });
  }

  /** Qui répond de chaque nœud d'infrastructure (RattachementNoeudRadio). Indexé par node_num :
   * c'est la clé que porte le tableau, et le serveur garantit l'unicité. */
  rattachementsParNoeud = new Map<number, RattachementNoeudRadio>();
  rattachementErreur = '';
  /** Libellé saisi avant rattachement, par contact : « répéteur du château d'eau » en dit plus
   * que le nom annoncé par le firmware, qui ne dit pas où il est. */
  libellesParContact: Record<string, string> = {};

  chargerRattachements(): void {
    this.rattachementService.getAll().subscribe({
      next: (rattachements) => {
        // Indexé par node_num, donc MESHTASTIC seulement : depuis le 10/11/2026 la même table
        // porte aussi les répéteurs MeshCore, identifiés par clé publique et sans node_num.
        // Les laisser passer donnerait une clé `null` dans la Map, qui ne correspondrait à
        // aucune ligne de ce tableau.
        this.rattachementsParNoeud = new Map(
          rattachements
            .filter((r): r is RattachementNoeudRadio & { node_num: number } => r.node_num !== null)
            .map(r => [r.node_num, r]),
        );
      },
      // Silencieux : un compte sans accès radio n'a pas à voir une erreur pour une colonne.
      error: () => { this.rattachementsParNoeud = new Map(); },
    });
  }

  responsable(nodeNum: number): string | null {
    return this.rattachementsParNoeud.get(nodeNum)?.responsable ?? null;
  }

  /** Vrai quand le compte peut rattacher à une institution : sinon le rattachement se fait à
   * son propre compte (cas du radioamateur qui a posé un répéteur chez lui). */
  get monInstitutionId(): string | null {
    return this.auth.getCurrentUser()?.institution_id ?? null;
  }

  rattacher(contact: ContactMeshtastic): void {
    this.rattachementErreur = '';
    const institution = this.monInstitutionId;
    this.rattachementService.rattacher({
      node_num: contact.node_num,
      // Une seule cible : l'institution si le compte en a une, sinon le compte lui-même.
      institution: institution,
      utilisateur: institution ? null : (this.auth.getCurrentUser()?.id ?? null),
      libelle: (this.libellesParContact[contact.id] || '').trim(),
    }).subscribe({
      next: () => {
        this.libellesParContact[contact.id] = '';
        // On relit : le serveur seul sait ce qu'il a réellement enregistré (et si un conflit
        // d'unicité a été arbitré entre-temps).
        this.chargerRattachements();
      },
      error: (e) => {
        this.rattachementErreur = this.messageRattachement(e);
      },
    });
  }

  detacher(nodeNum: number): void {
    const rattachement = this.rattachementsParNoeud.get(nodeNum);
    if (!rattachement) return;
    this.rattachementErreur = '';
    this.rattachementService.detacher(rattachement.id).subscribe({
      next: () => this.chargerRattachements(),
      error: (e) => { this.rattachementErreur = this.messageRattachement(e); },
    });
  }

  /** Le message du serveur quand il y en a un : il dit la vraie raison (nœud déjà rattaché,
   * institution qui n'est pas la vôtre), qu'un texte générique effacerait. */
  private messageRattachement(e: any): string {
    const corps = e?.error;
    if (typeof corps === 'string') return corps;
    if (corps && typeof corps === 'object') {
      const premier = Object.values(corps)[0];
      if (Array.isArray(premier) && premier.length) return String(premier[0]);
      if (typeof premier === 'string') return premier;
    }
    return 'Le rattachement a échoué.';
  }

  loadContacts(): void {
    this.contactService.getAll().subscribe(data => { this.contacts = data; });
  }

  /** Relu à la demande : le calcul relit une semaine de liaisons, donc jamais en boucle. */
  chargerRoutage(): void {
    this.routageEnCours = true;
    this.routageErreur = '';
    this.contactService.routage().subscribe({
      next: resultat => {
        this.routage = resultat;
        this.routesParNoeud = new Map(resultat.routes.map(r => [r.node_num, r]));
        this.routageEnCours = false;
      },
      error: () => {
        this.routageEnCours = false;
        this.routageErreur = 'Impossible de calculer le routage des nœuds.';
      },
    });
  }

  route(contact: ContactMeshtastic): RouteMeshtastic | undefined {
    return this.routesParNoeud.get(contact.node_num);
  }

  /** Tableaux affichés : filtrés et triés. */
  get compagnonsAffiches(): CompagnonMeshtastic[] {
    return this.triCompagnons.appliquer(this.companions);
  }

  get canauxAffiches(): CanalMeshtastic[] {
    return this.triCanaux.appliquer(this.canaux);
  }

  /** TOUS les nœuds détectés, attribués ou non — la colonne « Attribué » est filtrable. Avant,
   * la page ne montrait que les non attribués : les autres devenaient invisibles, routage
   * compris, alors que ce sont justement ceux qu'on cherche à joindre. */
  get contactsAffiches(): ContactMeshtastic[] {
    return this.triContacts.appliquer(this.contacts);
  }

  get noeudsAffiches(): NoeudUtilisateurMeshtastic[] {
    return this.triNoeuds.appliquer(this.noeuds);
  }

  brokerTexte(c: CompagnonMeshtastic): string {
    if (c.connexion_type === 'TCP') return `${c.tcp_host}:${c.tcp_port}`;
    return `${c.broker_host}:${c.broker_port}`;
  }

  passerellesTexte(c: ContactMeshtastic): string {
    const route = this.routesParNoeud.get(c.node_num);
    if (!route || !route.passerelles.length) return '';
    return route.passerelles.map(p => p.nom).join(', ');
  }

  sautsTexte(c: ContactMeshtastic): string {
    const sauts = this.routesParNoeud.get(c.node_num)?.sauts;
    if (sauts === null || sauts === undefined) return 'hors de portée';
    return sauts === 1 ? 'direct' : `${sauts} sauts`;
  }

  /** Date de tri ; null quand elle manque, pour que le vide reste en dernier. */
  date(valeur: string | null | undefined): Date | null {
    return valeur ? new Date(valeur) : null;
  }

  dateTexte(valeur: string | null | undefined): string {
    return valeur ? new Date(valeur).toLocaleString('fr-FR') : '';
  }

  load(): void {
    this.loading = true;
    this.errorMessage = '';
    this.service.getAll().subscribe({
      next: (data) => { this.companions = data; this.loading = false; },
      error: () => { this.errorMessage = 'Impossible de charger les companions.'; this.loading = false; },
    });
  }

  loadCanaux(): void {
    this.canalService.getAll().subscribe(data => { this.canaux = data; });
  }

  loadNoeuds(): void {
    this.noeudService.getAll().subscribe(data => { this.noeuds = data; });
  }

  /** Identifiant 32 bits aléatoire — cette identité n'a pas de matériel dont dériver un
   * node_num, contrairement à un vrai appareil (voir docstring du modèle CompagnonMeshtastic). */
  genererNodeNum(): void {
    this.nouveauNodeNum = Math.floor(Math.random() * 0xFFFFFFFF);
  }

  get formValide(): boolean {
    return !!this.nouveauNom.trim() && this.nouveauNodeNum != null && !!this.nouveauBrokerHost.trim();
  }

  get formDetectValide(): boolean {
    return !!this.detectIp.trim() && this.detectPort > 0;
  }

  detecterEtCreer(): void {
    if (!this.formDetectValide) return;
    this.detecting = true;
    this.detectError = '';
    this.detectResultat = '';
    this.detecterService.detecter(this.detectIp.trim(), this.detectPort, this.detectNom.trim()).subscribe({
      next: resultat => {
        this.detecting = false;
        if (resultat.type === 'meshtastic') {
          this.detectResultat = `Nœud Meshtastic détecté et ajouté : « ${resultat.nom} ».`;
          this.detectIp = '';
          this.detectNom = '';
          this.load();
        } else {
          this.detectResultat = `Nœud MeshCore détecté (pas Meshtastic) — ajouté dans « Companions MeshCore ».`;
        }
      },
      error: err => {
        this.detecting = false;
        this.detectError = err.error?.detail || "Aucun protocole n'a pu être identifié sur cette adresse.";
      },
    });
  }

  ajouter(): void {
    if (!this.formValide) return;
    this.creating = true;
    this.service.create({
      nom: this.nouveauNom.trim(),
      node_num: this.nouveauNodeNum!,
      long_name: this.nouveauLongName.trim(),
      short_name: this.nouveauShortName.trim(),
      broker_host: this.nouveauBrokerHost.trim(),
      broker_port: this.nouveauBrokerPort,
      topic_racine: this.nouveauTopicRacine.trim(),
      chiffrement_supporte: this.nouveauChiffrementSupporte,
      mqtt_username: this.nouveauMqttUsername.trim(),
      mqtt_password: this.nouveauMqttPassword,
      mqtt_use_tls: this.nouveauMqttUseTls,
    }).subscribe({
      next: (created) => {
        this.companions = [created, ...this.companions];
        this.nouveauNom = '';
        this.nouveauNodeNum = null;
        this.nouveauLongName = '';
        this.nouveauShortName = '';
        this.nouveauChiffrementSupporte = false;
        this.nouveauMqttUsername = '';
        this.nouveauMqttPassword = '';
        this.nouveauMqttUseTls = false;
        this.creating = false;
      },
      error: () => { this.errorMessage = 'Impossible de créer ce companion (node_num déjà utilisé ?).'; this.creating = false; },
    });
  }

  supprimer(companion: CompagnonMeshtastic): void {
    if (!confirm(`Supprimer le companion « ${companion.nom} » ?`)) return;
    this.service.delete(companion.id).subscribe({
      next: () => { this.companions = this.companions.filter(c => c.id !== companion.id); },
      error: (e) => { this.errorMessage = messageErreurServeur(e, 'Ce companion n’a pas pu être supprimé.'); },
    });
  }

  commencerEdition(c: CompagnonMeshtastic): void {
    this.editingCompanionId = c.id;
    this.editNom = c.nom;
    this.editBrokerHost = c.broker_host;
    this.editBrokerPort = c.broker_port;
    this.editTopicRacine = c.topic_racine;
    this.editTopicRacineEmission = c.topic_racine_emission ?? '';
    this.editChiffrementSupporte = c.chiffrement_supporte;
    this.editActif = c.actif;
    this.editRelaisReseau = !!c.relais_reseau;
    this.editMqttUsername = c.mqtt_username || '';
    // Le mot de passe n'est jamais renvoyé par l'API (write_only) — laissé vide, non modifié
    // à l'enregistrement sauf saisie explicite (voir enregistrerEdition).
    this.editMqttPassword = '';
    this.editMqttUseTls = c.mqtt_use_tls;
  }

  annulerEdition(): void {
    this.editingCompanionId = null;
  }

  enregistrerEdition(companion: CompagnonMeshtastic): void {
    this.saving = true;
    const payload: Partial<CompagnonMeshtastic> = {
      nom: this.editNom.trim(),
      broker_host: this.editBrokerHost.trim(),
      broker_port: this.editBrokerPort,
      topic_racine: this.editTopicRacine.trim(),
      topic_racine_emission: this.editTopicRacineEmission.trim(),
      chiffrement_supporte: this.editChiffrementSupporte,
      actif: this.editActif,
      relais_reseau: this.editRelaisReseau,
      mqtt_username: this.editMqttUsername.trim(),
      mqtt_use_tls: this.editMqttUseTls,
    };
    // Omis si non ressaisi : un PATCH sans la clé laisse le mot de passe enregistré inchangé
    // côté serveur, plutôt que de l'écraser par une chaîne vide à chaque édition.
    if (this.editMqttPassword) payload.mqtt_password = this.editMqttPassword;
    this.service.update(companion.id, payload).subscribe({
      next: (updated) => {
        this.companions = this.companions.map(c => c.id === updated.id ? updated : c);
        this.editingCompanionId = null;
        this.saving = false;
      },
      error: () => { this.errorMessage = 'Impossible de modifier ce companion.'; this.saving = false; },
    });
  }

  get formCanalValide(): boolean {
    return !!this.nouveauCanalNom.trim();
  }

  ajouterCanal(): void {
    if (!this.formCanalValide) return;
    this.creatingCanal = true;
    this.canalService.create({
      nom: this.nouveauCanalNom.trim(),
      psk_hex: this.nouveauCanalPsk.trim() || undefined,
      principal: this.nouveauCanalPrincipal,
      compagnon: this.nouveauCanalCompagnonId || null,
    }).subscribe({
      next: (created) => {
        this.canaux = [created, ...this.canaux];
        this.nouveauCanalNom = '';
        this.nouveauCanalPsk = '';
        this.nouveauCanalPrincipal = false;
        this.nouveauCanalCompagnonId = '';
        this.creatingCanal = false;
      },
      error: () => { this.errorMessage = 'Impossible de créer ce canal.'; this.creatingCanal = false; },
    });
  }

  supprimerCanal(canal: CanalMeshtastic): void {
    if (!confirm(`Supprimer le canal « ${canal.nom} » ?`)) return;
    this.canalService.delete(canal.id).subscribe({
      next: () => { this.canaux = this.canaux.filter(c => c.id !== canal.id); },
      error: () => { this.errorMessage = 'Impossible de supprimer ce canal.'; },
    });
  }

  get formNoeudValide(): boolean {
    return !!this.nouveauNoeudUtilisateurId && this.nouveauNoeudNodeNum != null;
  }

  attributionsParContact: Record<string, string> = {};
  attribuingContactId: string | null = null;

  attribuerContact(contact: ContactMeshtastic): void {
    const utilisateurId = this.attributionsParContact[contact.id];
    if (!utilisateurId) return;
    this.attribuingContactId = contact.id;
    this.noeudService.create({
      utilisateur: utilisateurId, node_num: contact.node_num, nom_noeud: contact.long_name,
    }).subscribe({
      next: (created) => {
        this.noeuds = [created, ...this.noeuds];
        delete this.attributionsParContact[contact.id];
        this.attribuingContactId = null;
        this.loadContacts();
      },
      error: () => {
        this.errorMessage = "Impossible d'attribuer ce nœud (déjà associé ?).";
        this.attribuingContactId = null;
      },
    });
  }

  ajouterNoeud(): void {
    if (!this.formNoeudValide) return;
    this.creatingNoeud = true;
    this.noeudService.create({
      utilisateur: this.nouveauNoeudUtilisateurId, node_num: this.nouveauNoeudNodeNum!, nom_noeud: this.nouveauNoeudNom.trim(),
    }).subscribe({
      next: (created) => {
        this.noeuds = [created, ...this.noeuds];
        this.nouveauNoeudUtilisateurId = '';
        this.nouveauNoeudNodeNum = null;
        this.nouveauNoeudNom = '';
        this.creatingNoeud = false;
        this.loadContacts();
      },
      error: () => { this.errorMessage = "Impossible d'associer ce nœud (déjà associé ?)."; this.creatingNoeud = false; },
    });
  }

  supprimerNoeud(noeud: NoeudUtilisateurMeshtastic): void {
    if (!confirm(`Retirer le nœud de « ${noeud.utilisateur_nom} » ?`)) return;
    this.noeudService.delete(noeud.id).subscribe({
      next: () => { this.noeuds = this.noeuds.filter(n => n.id !== noeud.id); },
      error: (e) => { this.errorMessage = messageErreurServeur(e, 'Ce nœud n’a pas pu être retiré.'); },
    });
  }

  statutClass(c: CompagnonMeshtastic): string {
    if (c.dernier_etat === 'CONNECTE') return 'statut-ok';
    if (c.dernier_etat === 'ERREUR') return 'statut-erreur';
    return 'statut-inconnu';
  }

  copierId(c: CompagnonMeshtastic): void {
    navigator.clipboard?.writeText(c.id).catch(() => {});
  }

  copierClePublique(c: CompagnonMeshtastic): void {
    if (c.x25519_public_key_hex) navigator.clipboard?.writeText(c.x25519_public_key_hex).catch(() => {});
  }

  nodeNumHex(n: number): string {
    return '!' + n.toString(16).padStart(8, '0');
  }
}
