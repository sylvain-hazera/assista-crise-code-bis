import { Component, EventEmitter, Input, OnChanges, OnDestroy, Output } from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import { FormsModule } from '@angular/forms';

import {
  Anomalie, Bouteille, Carnet, CarteCarburant, Controle, DispositifService, EcartRenfort, Entretien, Hygiene, PretVehicule,
  Rearmement, Vehicule,
} from '../../../services/dispositif.service';
import { ControleVehiculeComponent } from './controle-vehicule.component';
import { SchemaVehiculeComponent } from './schema-vehicule.component';
import { ecrireEtiquetteNfc, nfcDisponible } from '../../../services/etiquette-nfc';

type Volet = 'controles' | 'anomalies' | 'rearmement' | 'renfort' | 'hygiene' | 'bouteilles' | 'carnet' | 'cartes'
  | 'entretien' | 'prets' | 'etiquette';

/**
 * Le suivi d'un véhicule (16/12/2026) : contrôles signés, anomalies jusqu'à leur résolution,
 * entretien par date ou kilométrage avec ses coûts, et l'étiquette QR à coller dans le véhicule.
 * Contrôler et signaler : tout membre ; suivre une anomalie et l'entretien : le bureau.
 */
@Component({
  selector: 'app-suivi-vehicule',
  standalone: true,
  imports: [FormsModule, DatePipe, DecimalPipe, ControleVehiculeComponent, SchemaVehiculeComponent],
  template: `
    <div class="suivi">
      <div class="volets" role="tablist">
        @for (v of volets; track v.cle) {
          <button type="button" role="tab" [class.actif]="volet === v.cle" [attr.aria-selected]="volet === v.cle"
                  (click)="ouvrir(v.cle)">{{ v.libelle }}</button>
        }
      </div>

      @if (erreur) { <p class="erreur" role="alert">{{ erreur }}</p> }
      <div class="pdf">
        <label>Dossier PDF du <input type="date" [(ngModel)]="pdfDu" name="pdfDu" aria-label="Du"></label>
        <label>au <input type="date" [(ngModel)]="pdfAu" name="pdfAu" aria-label="Au"></label>
        <button type="button" class="btn-link sm" (click)="dossierPdf()">Télécharger</button>
      </div>

      @if (volet === 'controles') {
        @if (enControle) {
          <app-controle-vehicule [vehiculeId]="vehicule.id" (termine)="controleFait($event)"></app-controle-vehicule>
          <button type="button" class="btn-link sm" (click)="enControle = false">Annuler</button>
        } @else {
          <button type="button" class="btn-primary sm" (click)="enControle = true">Faire un contrôle</button>
          <ul class="liste-suivi">
            @for (c of controles; track c.id) {
              <li>
                <button type="button" class="ligne" (click)="deplie = deplie === c.id ? null : c.id">
                  <span class="pastille" [class.ok]="c.conforme">{{ c.conforme ? 'Conforme' : 'Anomalies' }}</span>
                  {{ c.date | date:'dd/MM/yyyy HH:mm' }}@if (c.moment && c.moment !== 'COURANT') { · {{ c.moment === 'DEPART' ? 'départ en renfort' : 'retour de renfort' }} }
                  @if (c.section) { · {{ c.section }} } · {{ c.signe_nom }}
                  @if (c.kilometrage !== null) { · {{ c.kilometrage | number }} km } · liste v{{ c.version }}
                </button>
                @if (deplie === c.id) {
                  <ul class="reponses">
                    @for (r of c.reponses; track $index) {
                      <li [class.ko]="r.resultat !== 'OK'">{{ r.section ? r.section + ' · ' : '' }}{{ r.point }} :
                        {{ r.resultat_libelle }}@if (r.quantite !== null) { ({{ r.quantite }}) }
                        @if (r.commentaire) { — {{ r.commentaire }} }
                        @if (r.photo) { · <a [href]="r.photo" target="_blank" rel="noopener">photo</a> }</li>
                    }
                    @if (c.commentaire) { <li>Remarque : {{ c.commentaire }}</li> }
                  </ul>
                }
              </li>
            } @empty { <li class="vide">Aucun contrôle enregistré.</li> }
          </ul>
        }
      }

      @if (volet === 'anomalies') {
        <app-schema-vehicule [zone]="nouvelle.zone" (zoneChange)="nouvelle.zone = $event"></app-schema-vehicule>
        <div class="ajout">
          <input [(ngModel)]="nouvelle.libelle" name="anLib" placeholder="Décrire l'anomalie (rétroviseur cassé…)" aria-label="Anomalie">
          <select [(ngModel)]="nouvelle.gravite" name="anGrav" aria-label="Gravité">
            <option value="MINEURE">Mineure : peut partir</option>
            <option value="BLOQUANTE">Bloquante : départ interdit</option>
          </select>
          <label class="btn-link sm photo-lien"><input type="file" accept="image/*" capture="environment" hidden (change)="photoAnomalie($event)">
            {{ nouvelle.photo ? 'Photo jointe ✓' : 'Joindre une photo' }}</label>
          <button type="button" class="btn-primary sm" [disabled]="!nouvelle.libelle.trim()" (click)="signaler()">Signaler</button>
        </div>
        <ul class="liste-suivi">
          @for (a of anomalies; track a.id) {
            <li [class.resolue]="a.statut === 'RESOLUE'">
              <div><span class="pastille" [class.bloq]="a.gravite === 'BLOQUANTE'">{{ a.gravite === 'BLOQUANTE' ? 'Bloquante' : 'Mineure' }}</span>
                @if (a.zone_libelle) { <em>{{ a.zone_libelle }} ·</em> } <strong>{{ a.libelle }}</strong>
                @if (a.photo) { · <a [href]="a.photo" target="_blank" rel="noopener">photo</a> }</div>
              <small>{{ a.statut_libelle }} · signalée le {{ a.date | date:'dd/MM/yyyy' }}@if (a.signalee_par) { par {{ a.signalee_par }} }
                @if (a.garage) { · {{ a.garage }} } @if (a.rdv_garage) { · RDV le {{ a.rdv_garage | date:'dd/MM à HH:mm' }} } @if (a.cout) { · {{ a.cout }} € }
                @if (a.resolution) { · {{ a.resolution }} }</small>
              @if (peutGerer && a.statut !== 'RESOLUE') {
                @if (suiviDe === a.id) {
                  <div class="ajout">
                    <input [(ngModel)]="suivi.garage" name="sGar" placeholder="Garage" aria-label="Garage">
                    <input [(ngModel)]="suivi.cout" name="sCout" placeholder="Coût (€)" inputmode="decimal" aria-label="Coût">
                    <input [(ngModel)]="suivi.resolution" name="sRes" placeholder="Ce qui a été fait" aria-label="Résolution">
                    <label class="aide">RDV garage <input type="datetime-local" [(ngModel)]="suivi.rdv_garage" name="sRdv"></label>
                    @if (a.statut === 'SIGNALEE') {
                      <button type="button" class="btn-secondary sm" (click)="suivre(a, 'EN_REPARATION')">En réparation</button>
                    }
                    <button type="button" class="btn-primary sm" (click)="suivre(a, 'RESOLUE')">Résolue, remis en service</button>
                  </div>
                } @else {
                  <button type="button" class="btn-link sm" (click)="ouvrirSuivi(a)">Suivre</button>
                }
              }
            </li>
          } @empty { <li class="vide">Aucune anomalie.</li> }
        </ul>
      }

      @if (volet === 'rearmement' && rearmement) {
        <p class="aide">Après une sortie : ce qui manque à bord d'après la liste de vérification passe du local au véhicule.</p>
        <label class="aide">Prendre dans
          <select [(ngModel)]="depuis" name="rDepuis" (ngModelChange)="ouvrir('rearmement')">
            <option value="">{{ vehicule.base_nom || '— choisir un local —' }}</option>
            @for (l of locaux; track l.id) { @if (l.id !== vehicule.base) { <option [value]="l.id">{{ l.nom }}</option> } }
          </select>
        </label>
        <ul class="liste-suivi">
          @for (l of rearmement.lignes; track l.point) {
            <li><span><strong>{{ l.designation }}</strong> : {{ l.a_bord }} à bord sur {{ l.attendu }}, il manque {{ l.manque }} {{ l.unite }}</span>
              @if (l.disponible !== null) { <small [class.manque]="l.disponible < l.manque">{{ l.disponible }} au local</small> }</li>
          } @empty { <li class="vide">La dotation est complète.</li> }
        </ul>
        @if (rearmement.lignes.length) {
          <button type="button" class="btn-primary sm" [disabled]="!rearmement.depuis" (click)="rearmer()">Réarmer le véhicule</button>
        }
      }

      @if (volet === 'renfort') {
        <p class="aide">Faites un contrôle « Départ en renfort » avant de partir, et « Retour de renfort » en rentrant :
          l'écart dit ce qui a été consommé, perdu ou abîmé.</p>
        @if (ecart) {
          <p class="aide">Départ le {{ ecart.depart ? (ecart.depart | date:'dd/MM à HH:mm') : '—' }}, retour le {{ ecart.retour | date:'dd/MM à HH:mm' }}
            @if (ecart.crise) { ({{ ecart.crise }}) }</p>
          <ul class="liste-suivi">
            @for (e of ecart.ecarts; track e.point) { <li><span><strong>{{ e.point }}</strong> : {{ e.texte }} ({{ e.depart }} → {{ e.retour }})</span></li> }
            @empty { <li class="vide">Rien ne manque au retour.</li> }
          </ul>
          @if (ecart.ecarts.length) { <button type="button" class="btn-secondary sm" (click)="ouvrir('rearmement')">Réarmer</button> }
        } @else { <p class="vide">Aucun retour de renfort enregistré.</p> }
      }

      @if (volet === 'hygiene' && hygiene) {
        <ul class="liste-suivi">
          @for (p of hygiene.protocoles; track p.id) {
            <li>
              <div><span class="pastille" [attr.data-etat]="p.echeance.etat === 'a_la_demande' ? 'a_jour' : p.echeance.etat">
                {{ libelleEtat(p.echeance.etat) }}</span> <strong>{{ p.libelle }}</strong>
                <small>@if (p.tous_les_jours) { tous les {{ p.tous_les_jours }} jour(s) } @else { à la demande }
                  @if (p.echeance.dernier) { · dernière le {{ p.echeance.dernier | date:'dd/MM/yyyy' }} }
                  @if (p.consignes) { · {{ p.consignes }} }</small></div>
              <div class="actions-ligne">
                <input [(ngModel)]="produits" name="hProd" placeholder="Produits" aria-label="Produits utilisés" class="court">
                <button type="button" class="btn-primary sm" (click)="hygieneFaite(p.id)">Fait, signé</button>
                @if (peutGerer) { <button type="button" class="btn-link sm" (click)="retirerProtocole(p.id)">Retirer</button> }
              </div>
            </li>
          } @empty { <li class="vide">Aucun protocole d'hygiène.</li> }
        </ul>
        @if (peutGerer) {
          <div class="ajout">
            <input [(ngModel)]="protocole.libelle" name="pLibH" placeholder="Désinfection de la cellule…" aria-label="Protocole">
            <input type="number" min="1" [(ngModel)]="protocole.tous_les_jours" name="pJours" placeholder="tous les … jours" aria-label="Fréquence en jours">
            <input [(ngModel)]="protocole.consignes" name="pCons" placeholder="Consignes (produit, temps de contact…)" aria-label="Consignes">
            <button type="button" class="btn-secondary sm" [disabled]="!protocole.libelle.trim()" (click)="ajouterProtocole()">Ajouter</button>
          </div>
        }
        <h4>Derniers passages</h4>
        <ul class="liste-suivi">
          @for (x of hygiene.passages; track x.id) {
            <li><span>{{ x.fait_le | date:'dd/MM/yyyy HH:mm' }} · {{ x.protocole }} · {{ x.signe_nom }}@if (x.produits) { · {{ x.produits }} }</span></li>
          } @empty { <li class="vide">Aucun passage signé.</li> }
        </ul>
      }

      @if (volet === 'bouteilles' && bouteilles) {
        <p class="aide">Les bouteilles de gaz médical rangées à bord (appareils du stock avec un gaz). Sous la pression minimale, elles sont à échanger.</p>
        <ul class="liste-suivi">
          @for (b of bouteilles.a_bord; track b.id) {
            <li>
              <div><span class="pastille" [class.bloq]="b.basse" [class.ok]="!b.basse && b.pression_bar !== null">{{ b.gaz_libelle }}</span>
                <strong>{{ b.designation }} {{ b.numero }}</strong>
                <small>@if (b.pression_bar !== null) { {{ b.pression_bar }} bar le {{ b.pression_le | date:'dd/MM HH:mm' }} } @else { pression jamais relevée }
                  · minimum {{ b.pression_min }} bar</small></div>
              <div class="actions-ligne">
                <input type="number" min="0" max="400" [(ngModel)]="pressions[b.id]" [name]="'bar' + b.id" placeholder="bar" class="court" aria-label="Pression relevée">
                <button type="button" class="btn-secondary sm" (click)="releverPression(b)">Relever</button>
                @if (bouteilles.reserve.length) {
                  <select [(ngModel)]="echange[b.id]" [name]="'ech' + b.id" aria-label="Bouteille pleine">
                    <option value="">échanger contre…</option>
                    @for (r of reserveDe(b); track r.id) { <option [value]="r.id">{{ r.numero || r.designation }} ({{ r.depot }}@if (r.pression_bar !== null) {, {{ r.pression_bar }} bar })</option> }
                  </select>
                  <button type="button" class="btn-link sm" [disabled]="!echange[b.id]" (click)="echanger(b)">Échanger</button>
                }
              </div>
            </li>
          } @empty { <li class="vide">Aucune bouteille à bord. Rangez-en une dans le véhicule depuis la page Stocks (appareils).</li> }
        </ul>
      }

      @if (volet === 'cartes' && cartes) {
        <ul class="liste-suivi">
          @for (c of cartes; track c.id) {
            <li><span><strong>{{ c.fournisseur || 'Carte' }} …{{ c.fin_numero }}</strong>
              @if (c.expire_le) { · expire le {{ c.expire_le | date:'MM/yyyy' }} }
              @if (c.litres_mois) { · ce mois : {{ c.litres_mois }} L } @if (c.montant_mois) { , {{ c.montant_mois }} € }
              @if (codes[c.id]) { · code : <strong>{{ codes[c.id] }}</strong> }</span>
              @if (peutGerer) {
                <span class="actions-ligne">
                  @if (c.a_un_code && !codes[c.id]) { <button type="button" class="btn-link sm" (click)="montrerCode(c)">Voir le code</button> }
                  <button type="button" class="btn-link sm" (click)="retirerCarte(c)">Retirer</button>
                </span>
              }
            </li>
          } @empty { <li class="vide">Aucune carte carburant.</li> }
        </ul>
        @if (peutGerer) {
          <div class="ajout">
            <input [(ngModel)]="carte.fournisseur" name="cFour" placeholder="Fournisseur (Total…)" aria-label="Fournisseur">
            <input [(ngModel)]="carte.fin_numero" name="cFin" placeholder="4 derniers chiffres" maxlength="8" aria-label="Derniers chiffres">
            <input [(ngModel)]="carte.code" name="cCode" type="password" autocomplete="off" placeholder="Code (chiffré)" aria-label="Code confidentiel">
            <input type="month" [(ngModel)]="carte.expire" name="cExp" aria-label="Expiration">
            <button type="button" class="btn-secondary sm" (click)="ajouterCarte()">Ajouter</button>
          </div>
          <p class="aide">Le code est chiffré ; le voir est réservé au bureau et chaque lecture est tracée.</p>
        }
      }

      @if (volet === 'carnet' && carnet) {
        <div class="ajout">
          <input type="date" [(ngModel)]="trajet.date" name="cDate" aria-label="Date">
          <input [(ngModel)]="trajet.motif" name="cMotif" placeholder="Motif (DPS, transport…)" aria-label="Motif">
          <input type="number" min="0" [(ngModel)]="trajet.km_depart" name="cKmD" placeholder="km départ" aria-label="Kilométrage au départ">
          <input type="number" min="0" [(ngModel)]="trajet.km_arrivee" name="cKmA" placeholder="km arrivée" aria-label="Kilométrage à l'arrivée">
          <input [(ngModel)]="trajet.litres" name="cL" placeholder="Plein : litres" inputmode="decimal" aria-label="Litres">
          <input [(ngModel)]="trajet.montant" name="cM" placeholder="Montant (€)" inputmode="decimal" aria-label="Montant">
          @if (cartes?.length) {
            <select [(ngModel)]="trajet.carte" name="cCarte" aria-label="Carte carburant">
              <option value="">sans carte</option>
              @for (c of cartes ?? []; track c.id) { <option [value]="c.id">{{ c.fournisseur }} …{{ c.fin_numero }}</option> }
            </select>
          }
          <button type="button" class="btn-primary sm" (click)="ajouterAuCarnet()">Ajouter</button>
        </div>
        <ul class="liste-suivi">
          @for (l of carnet.lignes; track l.id) {
            <li><span>{{ l.date | date:'dd/MM/yyyy' }} · {{ l.conducteur }}@if (l.motif) { · {{ l.motif }} }
              @if (l.km_depart !== null || l.km_arrivee !== null) { · {{ l.km_depart ?? '?' }} → {{ l.km_arrivee ?? '?' }} km }
              @if (l.litres) { · plein {{ l.litres }} L } @if (l.montant) { · {{ l.montant }} € } @if (l.carte) { · {{ l.carte }} }</span></li>
          } @empty { <li class="vide">Carnet vide.</li> }
        </ul>
      }

      @if (volet === 'prets' && prets) {
        @if (peutGerer && !pretEnCours) {
          <div class="ajout">
            <select [(ngModel)]="pret.tiers" name="pTiers" aria-label="Structure qui emprunte">
              <option value="">— à qui —</option>
              @for (t of prets.tiers; track t.id) { <option [value]="t.id">{{ t.nom }}</option> }
            </select>
            <input type="date" [(ngModel)]="pret.retour_prevu" name="pRet" aria-label="Retour prévu">
            <input type="number" min="0" [(ngModel)]="pret.km_depart" name="pKm" [placeholder]="'km (' + (vehicule.kilometrage ?? '?') + ')'" aria-label="Kilométrage au départ">
            <input [(ngModel)]="pret.constat_depart" name="pConst" placeholder="État au départ (rayures…)" aria-label="Constat au départ">
            <input [(ngModel)]="pret.conditions" name="pCond" placeholder="Conditions (carburant, assurance…)" aria-label="Conditions">
            <button type="button" class="btn-primary sm" [disabled]="!pret.tiers" (click)="preter()">Prêter</button>
          </div>
          @if (!prets.tiers.length) { <p class="aide">Ajoutez d'abord la structure aux tiers du stock (page Stocks).</p> }
        }
        <ul class="liste-suivi">
          @for (p of prets.prets; track p.id) {
            <li><span><strong>{{ p.tiers }}</strong> · du {{ p.date_debut | date:'dd/MM/yyyy' }}
              @if (p.retour_prevu) { au {{ p.retour_prevu | date:'dd/MM/yyyy' }} } · {{ p.statut_libelle }}
              @if (p.km_depart !== null) { · {{ p.km_depart | number }} km } @if (p.km_retour !== null) { → {{ p.km_retour | number }} km }</span>
              <span class="actions-ligne">
                <button type="button" class="btn-link sm" (click)="fiche(p)">Fiche de prêt (PDF)</button>
                @if (peutGerer && p.statut === 'EN_COURS') {
                  <input type="number" min="0" [(ngModel)]="retour.km" name="rKm" placeholder="km au retour" aria-label="Kilométrage au retour" class="court">
                  <select [(ngModel)]="retour.etat" name="rEtat" aria-label="État au retour">
                    <option value="BON">Bon état</option><option value="USAGE">Usagé</option><option value="DEGRADE">Dégradé</option>
                    <option value="HORS_SERVICE">Hors service</option>
                  </select>
                  <button type="button" class="btn-secondary sm" (click)="rendre(p)">Rendu</button>
                }
              </span></li>
          } @empty { <li class="vide">Jamais prêté.</li> }
        </ul>
      }

      @if (volet === 'entretien' && entretien) {
        <p class="aide">Kilométrage connu : {{ entretien.kilometrage !== null ? (entretien.kilometrage | number) + ' km' : 'inconnu' }}
          @if (entretien.cout_total) { · entretiens : {{ entretien.cout_total }} € }
          @if (entretien.cout_reparations) { · réparations : {{ entretien.cout_reparations }} € }</p>
        <h4>Entretiens périodiques</h4>
        <ul class="liste-suivi">
          @for (p of entretien.plans; track p.id) {
            <li>
              <div><span class="pastille" [attr.data-etat]="p.echeance.etat">{{ libelleEtat(p.echeance.etat) }}</span>
                <strong>{{ p.libelle }}</strong>
                <small>tous les @if (p.tous_les_km) { {{ p.tous_les_km | number }} km } @if (p.tous_les_km && p.tous_les_mois) { ou }
                  @if (p.tous_les_mois) { {{ p.tous_les_mois }} mois }
                  · prochain : @if (p.echeance.date) { {{ p.echeance.date | date:'dd/MM/yyyy' }} }
                  @if (p.echeance.km !== null) { {{ p.echeance.km | number }} km }
                  @if (!p.echeance.date && p.echeance.km === null) { à dater (aucun fait connu) }</small></div>
              @if (peutGerer) {
                <div class="actions-ligne">
                  <button type="button" class="btn-link sm" (click)="preparerEntretien(p.id, p.libelle)">Fait</button>
                  <button type="button" class="btn-link sm" (click)="retirerPlan(p.id)">Retirer</button>
                </div>
              }
            </li>
          } @empty { <li class="vide">Aucun entretien périodique.</li> }
        </ul>
        @if (peutGerer) {
          <div class="ajout">
            <input [(ngModel)]="plan.libelle" name="pLib" placeholder="Vidange, révision, pneus…" aria-label="Entretien périodique">
            <input type="number" min="1" [(ngModel)]="plan.tous_les_km" name="pKm" placeholder="tous les … km" aria-label="Tous les kilomètres">
            <input type="number" min="1" [(ngModel)]="plan.tous_les_mois" name="pMois" placeholder="ou … mois" aria-label="Tous les mois">
            <input type="date" [(ngModel)]="plan.dernier_le" name="pDer" aria-label="Dernier fait le">
            <input type="number" min="0" [(ngModel)]="plan.dernier_km" name="pDerKm" placeholder="à … km" aria-label="Dernier fait à (km)">
            <button type="button" class="btn-secondary sm" [disabled]="!plan.libelle.trim() || !(plan.tous_les_km || plan.tous_les_mois)"
                    (click)="ajouterPlan()">Ajouter</button>
          </div>
          <h4>Saisir un entretien fait</h4>
          <div class="ajout">
            <select [(ngModel)]="fait.plan" name="fPlan" aria-label="Au titre de">
              <option value="">Hors plan</option>
              @for (p of entretien.plans; track p.id) { <option [value]="p.id">{{ p.libelle }}</option> }
            </select>
            <input [(ngModel)]="fait.libelle" name="fLib" placeholder="Ce qui a été fait" aria-label="Ce qui a été fait">
            <input type="date" [(ngModel)]="fait.date" name="fDate" aria-label="Date">
            <input type="number" min="0" [(ngModel)]="fait.kilometrage" name="fKm" placeholder="km" aria-label="Kilométrage">
            <input [(ngModel)]="fait.cout" name="fCout" placeholder="Coût (€)" inputmode="decimal" aria-label="Coût">
            <input [(ngModel)]="fait.garage" name="fGar" placeholder="Garage" aria-label="Garage">
            <button type="button" class="btn-primary sm" [disabled]="!fait.date || !(fait.libelle.trim() || fait.plan)"
                    (click)="ajouterEntretien()">Enregistrer</button>
          </div>
        }
        <h4>Historique</h4>
        <ul class="liste-suivi">
          @for (e of entretien.historique; track e.id) {
            <li><span>{{ e.date | date:'dd/MM/yyyy' }} · <strong>{{ e.libelle }}</strong>
              @if (e.kilometrage !== null) { · {{ e.kilometrage | number }} km } @if (e.cout) { · {{ e.cout }} € }
              @if (e.garage) { · {{ e.garage }} }</span></li>
          } @empty { <li class="vide">Aucun entretien saisi.</li> }
        </ul>
      }

      @if (volet === 'etiquette') {
        <div class="etiquette">
          @if (qr) {
            <figure>
              <img [src]="qr" [alt]="'QR code du véhicule ' + vehicule.indicatif" width="200" height="200">
              <figcaption><strong>{{ vehicule.indicatif }}@if (sectionQr) { — {{ sectionQr }} }</strong><br>Scannez pour le contrôle avant départ</figcaption>
            </figure>
            <button type="button" class="btn-secondary sm" (click)="imprimer()">Imprimer l'étiquette</button>
            @if (nfc) {
              <button type="button" class="btn-secondary sm" (click)="ecrireNfc()">{{ nfcEnAttente ? 'Approchez la puce…' : 'Écrire sur une puce NFC' }}</button>
            }
          } @else { <p class="aide">Préparation de l'étiquette…</p> }
          @if (sectionsQr.length) {
            <div class="ajout">
              <label class="aide">QR d'un sac seul
                <select [(ngModel)]="sectionQr" name="secQr" (ngModelChange)="chargerQr()">
                  <option value="">— tout le véhicule —</option>
                  @for (sec of sectionsQr; track sec) { <option [value]="sec">{{ sec }}</option> }
                </select></label>
            </div>
          }
          <p class="aide">Collez-la dans la cabine : l'appareil photo du téléphone ouvre directement le contrôle de ce
            véhicule (sur l'espace terrain ou dans l'application). Une puce NFC fait de même d'un simple contact
            (l'écrire demande Chrome sur Android).</p>
        </div>
      }
    </div>
  `,
  styles: [`
    .suivi { display: flex; flex-direction: column; gap: .55rem; margin-top: .6rem; padding: .7rem .8rem;
      border-radius: 8px; background: var(--ac-surface-2, #f6f7fa); }
    .volets { display: flex; gap: .25rem; flex-wrap: wrap;
      button { border: 1px solid var(--ac-border, #d6dae3); background: var(--ac-surface, #fff); border-radius: 999px;
        padding: .25rem .7rem; font: inherit; font-size: .85rem; cursor: pointer; color: inherit; }
      button.actif { border-color: var(--ac-primary, #1d4ed8); color: var(--ac-primary, #1d4ed8); font-weight: 700; } }
    h4 { margin: .3rem 0 0; font-size: .9rem; }
    .aide { margin: 0; font-size: .85rem; color: var(--ac-text-muted, #5b6275); }
    .vide { color: var(--ac-text-muted, #5b6275); font-style: italic; }
    .liste-suivi { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: .2rem;
      > li { display: flex; flex-wrap: wrap; justify-content: space-between; gap: .3rem .6rem; padding: .35rem 0;
        border-bottom: 1px solid var(--ac-border, #e2e6ee); font-size: .88rem;
        small { display: block; color: var(--ac-text-muted, #5b6275); } }
      > li.resolue { opacity: .65; } }
    .ligne { border: none; background: none; text-align: left; font: inherit; cursor: pointer; padding: 0; color: inherit; }
    .reponses { width: 100%; margin: .3rem 0 0 1rem; padding: 0; font-size: .85rem; li.ko { color: var(--ac-danger, #b42318); } }
    .pastille { display: inline-block; font-size: .72rem; font-weight: 700; padding: .05rem .45rem; border-radius: 999px;
      margin-right: .35rem; background: var(--ac-warning-soft, #fef3c7); color: var(--ac-warning-text, #92400e); }
    .pastille.ok, .pastille[data-etat="a_jour"] { background: var(--ac-success-soft, #dcfce7); color: var(--ac-success, #15803d); }
    .pastille.bloq, .pastille[data-etat="du"] { background: var(--ac-danger-soft, #fee4e2); color: var(--ac-danger, #b42318); }
    .ajout { display: flex; flex-wrap: wrap; gap: .4rem; align-items: center;
      input, select { font: inherit; padding: .35rem; min-width: 0; flex: 1 1 8rem; } }
    .actions-ligne { display: flex; gap: .3rem; flex-wrap: wrap; align-items: center; .court { width: 7rem; } }
    .photo-lien { cursor: pointer; }
    small.manque { color: var(--ac-danger, #b42318); }
    .etiquette { display: flex; flex-direction: column; gap: .5rem; align-items: flex-start;
      figure { margin: 0; text-align: center; padding: .6rem; background: #fff; color: #111; border: 1px solid #ccc; border-radius: 8px; } }
    .erreur { color: var(--ac-danger, #b42318); margin: 0; }
    .pdf { display: flex; flex-wrap: wrap; gap: .4rem; align-items: center; font-size: .85rem;
      color: var(--ac-text-muted, #5b6275); input { font: inherit; padding: .2rem; } }
  `],
})
export class SuiviVehiculeComponent implements OnChanges, OnDestroy {
  @Input({ required: true }) vehicule!: Vehicule;
  @Input() peutGerer = false;
  /** Quelque chose a changé l'état du véhicule (contrôle, anomalie) : la liste du parc se recharge. */
  @Output() change = new EventEmitter<string>();

  /** Les locaux de l'institution, pour réarmer depuis un autre que celui du véhicule. */
  @Input() locaux: { id: string; nom: string }[] = [];

  readonly volets: { cle: Volet; libelle: string }[] = [
    { cle: 'controles', libelle: 'Contrôles' }, { cle: 'anomalies', libelle: 'Anomalies' },
    { cle: 'rearmement', libelle: 'Réarmement' }, { cle: 'renfort', libelle: 'Départ / retour' },
    { cle: 'hygiene', libelle: 'Hygiène' }, { cle: 'bouteilles', libelle: 'Bouteilles' },
    { cle: 'carnet', libelle: 'Carnet de bord' }, { cle: 'cartes', libelle: 'Cartes carburant' },
    { cle: 'entretien', libelle: 'Entretien' }, { cle: 'prets', libelle: 'Prêts' }, { cle: 'etiquette', libelle: 'Étiquette QR' },
  ];
  readonly nfc = nfcDisponible();
  nfcEnAttente = false;
  rearmement: Rearmement | null = null;
  ecart: EcartRenfort | null = null;
  hygiene: Hygiene | null = null;
  produits = '';
  protocole = { libelle: '', tous_les_jours: null as number | null, consignes: '' };
  bouteilles: { a_bord: Bouteille[]; reserve: Bouteille[] } | null = null;
  pressions: Record<string, number | null> = {};
  echange: Record<string, string> = {};
  cartes: CarteCarburant[] | null = null;
  codes: Record<string, string> = {};
  carte = { fournisseur: '', fin_numero: '', code: '', expire: '' };
  sectionsQr: string[] = [];
  sectionQr = '';
  pdfDu = '';
  pdfAu = '';
  depuis = '';
  carnet: Carnet | null = null;
  trajet = this.trajetVide();
  prets: { prets: PretVehicule[]; tiers: { id: string; nom: string }[] } | null = null;
  pret = { tiers: '', retour_prevu: '', km_depart: null as number | null, constat_depart: '', conditions: '' };
  retour = { km: null as number | null, etat: 'BON' };
  volet: Volet = 'controles';
  controles: Controle[] = [];
  anomalies: Anomalie[] = [];
  entretien: Entretien | null = null;
  qr: string | null = null;
  enControle = false;
  deplie: string | null = null;
  erreur = '';
  nouvelle = { libelle: '', gravite: 'MINEURE', zone: '', photo: null as File | null };
  suiviDe: string | null = null;
  suivi = { garage: '', cout: '', resolution: '', rdv_garage: '' };
  plan = { libelle: '', tous_les_km: null as number | null, tous_les_mois: null as number | null, dernier_le: '', dernier_km: null as number | null };
  fait = { plan: '', libelle: '', date: '', kilometrage: null as number | null, cout: '', garage: '' };

  constructor(private service: DispositifService) {}

  ngOnChanges(): void { this.ouvrir(this.volet); }

  ngOnDestroy(): void { if (this.qr) { URL.revokeObjectURL(this.qr); } }

  ouvrir(volet: Volet): void {
    this.volet = volet;
    this.erreur = '';
    const id = this.vehicule.id;
    const echec = (err: { error?: { error?: string } }) => this.erreur = err?.error?.error || 'Chargement impossible.';
    if (volet === 'controles') { this.service.controles(id).subscribe({ next: c => this.controles = c, error: echec }); }
    if (volet === 'anomalies') { this.service.anomalies(id).subscribe({ next: a => this.anomalies = a, error: echec }); }
    if (volet === 'entretien') { this.service.entretien(id).subscribe({ next: e => this.entretien = e, error: echec }); }
    if (volet === 'rearmement') { this.service.rearmement(id, this.depuis).subscribe({ next: r => this.rearmement = r, error: echec }); }
    if (volet === 'carnet') { this.service.carnet(id).subscribe({ next: c => this.carnet = c, error: echec }); }
    if (volet === 'prets') { this.service.prets(id).subscribe({ next: p => this.prets = p, error: echec }); }
    if (volet === 'etiquette') {
      if (!this.qr) { this.chargerQr(); }
      this.service.formulaireControle(id).subscribe({ next: f => this.sectionsQr = f.sections ?? [], error: () => this.sectionsQr = [] });
    }
    if (volet === 'renfort') { this.service.ecartRenfort(id).subscribe({ next: e => this.ecart = e, error: echec }); }
    if (volet === 'hygiene') { this.service.hygiene(id).subscribe({ next: h => this.hygiene = h, error: echec }); }
    if (volet === 'bouteilles') { this.service.bouteilles(id).subscribe({ next: b => this.bouteilles = b, error: echec }); }
    if (volet === 'cartes' || volet === 'carnet') { this.service.cartes(id).subscribe({ next: c => this.cartes = c, error: () => this.cartes = [] }); }
  }

  controleFait(r: { anomalies: number; bloquantes: number; recales?: string[] }): void {
    this.enControle = false;
    this.ouvrir('controles');
    this.change.emit(r.anomalies
      ? `Contrôle signé : ${r.anomalies} anomalie(s)${r.bloquantes ? ', départ interdit' : ''}.`
      : 'Contrôle signé : conforme.') + (r.recales?.length ? ` Stock de bord remis à votre comptage : ${r.recales.join(', ')}.` : '');
  }

  photoAnomalie(evenement: Event): void {
    this.nouvelle.photo = (evenement.target as HTMLInputElement).files?.[0] ?? null;
  }

  signaler(): void {
    const n = this.nouvelle;
    this.service.signalerAnomalie(this.vehicule.id, n.libelle.trim(), n.gravite, n.zone, n.photo).subscribe({
      next: a => { this.anomalies = a; this.nouvelle = { libelle: '', gravite: 'MINEURE', zone: '', photo: null }; this.change.emit('Anomalie signalée.'); },
      error: err => this.erreur = err?.error?.error || 'Signalement impossible.',
    });
  }

  ouvrirSuivi(a: Anomalie): void {
    this.suiviDe = a.id;
    this.suivi = { garage: a.garage, cout: a.cout ?? '', resolution: a.resolution, rdv_garage: (a.rdv_garage ?? '').slice(0, 16) };
  }

  suivre(a: Anomalie, statut: string): void {
    this.service.suivreAnomalie(this.vehicule.id, a.id, { statut, ...this.suivi }).subscribe({
      next: liste => { this.anomalies = liste; this.suiviDe = null; this.change.emit(statut === 'RESOLUE' ? 'Anomalie résolue.' : 'Anomalie en réparation.'); },
      error: err => this.erreur = err?.error?.error || 'Mise à jour impossible.',
    });
  }

  libelleEtat(etat: string): string {
    return ({ du: 'Dû', proche: 'Bientôt', a_jour: 'À jour', inconnu: 'À dater', a_la_demande: 'À la demande' } as Record<string, string>)[etat] ?? etat;
  }

  ajouterPlan(): void {
    const p = this.plan;
    this.service.ajouterPlan(this.vehicule.id, { ...p, dernier_le: p.dernier_le || null }).subscribe({
      next: e => { this.entretien = e; this.plan = { libelle: '', tous_les_km: null, tous_les_mois: null, dernier_le: '', dernier_km: null }; this.change.emit(''); },
      error: err => this.erreur = err?.error?.error || 'Ajout impossible.',
    });
  }

  retirerPlan(id: string): void {
    this.service.retirerPlan(this.vehicule.id, id).subscribe({ next: e => { this.entretien = e; this.change.emit(''); } });
  }

  preparerEntretien(plan: string, libelle: string): void {
    this.fait = { ...this.fait, plan, libelle, date: new Date().toISOString().slice(0, 10) };
  }

  ajouterEntretien(): void {
    this.service.ajouterEntretien(this.vehicule.id, { ...this.fait, plan: this.fait.plan || null }).subscribe({
      next: e => { this.entretien = e; this.fait = { plan: '', libelle: '', date: '', kilometrage: null, cout: '', garage: '' }; this.change.emit('Entretien enregistré.'); },
      error: err => this.erreur = err?.error?.error || 'Enregistrement impossible.',
    });
  }

  chargerQr(): void {
    if (this.qr) { URL.revokeObjectURL(this.qr); this.qr = null; }
    this.service.etiquette(this.vehicule.id, this.sectionQr).subscribe({
      next: b => this.qr = URL.createObjectURL(b), error: () => this.erreur = 'Étiquette indisponible.' });
  }

  private ouvrirBlob(b: Blob): void {
    const url = URL.createObjectURL(b);
    window.open(url, '_blank');
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }

  dossierPdf(): void {
    this.service.rapport(this.vehicule.id, this.pdfDu, this.pdfAu).subscribe({
      next: b => this.ouvrirBlob(b), error: () => this.erreur = 'Dossier PDF indisponible.' });
  }

  hygieneFaite(protocole: string): void {
    this.service.hygieneFaite(this.vehicule.id, protocole, { signe_nom: this.hygiene?.signe_nom || 'Signé', produits: this.produits }).subscribe({
      next: h => { this.hygiene = h; this.produits = ''; this.change.emit('Passage d\'hygiène signé.'); },
      error: err => this.erreur = err?.error?.error || 'Signature impossible.',
    });
  }

  ajouterProtocole(): void {
    this.service.ajouterProtocole(this.vehicule.id, this.protocole).subscribe({
      next: h => { this.hygiene = h; this.protocole = { libelle: '', tous_les_jours: null, consignes: '' }; },
      error: err => this.erreur = err?.error?.error || 'Ajout impossible.',
    });
  }

  retirerProtocole(protocole: string): void {
    this.service.retirerProtocole(this.vehicule.id, protocole).subscribe({ next: h => this.hygiene = h });
  }

  reserveDe(b: Bouteille): Bouteille[] {
    return (this.bouteilles?.reserve ?? []).filter(r => r.gaz === b.gaz);
  }

  releverPression(b: Bouteille): void {
    const bar = this.pressions[b.id];
    if (bar === null || bar === undefined) { return; }
    this.service.releverPression(this.vehicule.id, b.id, bar).subscribe({
      next: r => { this.bouteilles = r; this.pressions[b.id] = null; this.change.emit(''); },
      error: err => this.erreur = err?.error?.error || 'Relevé impossible.',
    });
  }

  echanger(b: Bouteille): void {
    this.service.echangerBouteille(this.vehicule.id, b.id, this.echange[b.id]).subscribe({
      next: r => { this.bouteilles = r; this.change.emit('Bouteille échangée.'); },
      error: err => this.erreur = err?.error?.error || 'Échange impossible.',
    });
  }

  ajouterCarte(): void {
    const c = this.carte;
    this.service.ajouterCarte(this.vehicule.id, { fournisseur: c.fournisseur, fin_numero: c.fin_numero, code: c.code,
      expire_le: c.expire ? `${c.expire}-28` : null }).subscribe({
      next: l => { this.cartes = l; this.carte = { fournisseur: '', fin_numero: '', code: '', expire: '' }; },
      error: err => this.erreur = err?.error?.error || 'Ajout impossible.',
    });
  }

  montrerCode(c: CarteCarburant): void {
    this.service.codeCarte(this.vehicule.id, c.id).subscribe({
      next: r => { this.codes[c.id] = r.code; setTimeout(() => delete this.codes[c.id], 30_000); },
      error: () => this.erreur = 'Code réservé au bureau.',
    });
  }

  retirerCarte(c: CarteCarburant): void {
    this.service.retirerCarte(this.vehicule.id, c.id).subscribe({ next: () => this.ouvrir('cartes') });
  }

  get pretEnCours(): boolean { return !!this.prets?.prets.some(p => p.statut === 'EN_COURS'); }

  private trajetVide() {
    return { date: new Date().toISOString().slice(0, 10), motif: '', km_depart: null as number | null,
             km_arrivee: null as number | null, litres: '', montant: '', carte: '' };
  }

  rearmer(): void {
    this.service.rearmer(this.vehicule.id, this.depuis).subscribe({
      next: r => {
        const restant = r.restant.length ? ` Il manque encore : ${r.restant.map(l => `${l.quantite} ${l.designation}`).join(', ')}.` : '';
        this.change.emit(`Réarmé depuis ${r.depuis_nom} : ${r.transfere.length} article(s), le lot qui périme le plus tôt d'abord.${restant}`
          + (r.retire?.length ? ` Retiré car périmé : ${r.retire.map(l => `${l.quantite} ${l.designation}`).join(', ')}.` : ''));
        this.ouvrir('rearmement');
      },
      error: err => this.erreur = err?.error?.error || 'Réarmement impossible.',
    });
  }

  ajouterAuCarnet(): void {
    this.service.ajouterAuCarnet(this.vehicule.id, this.trajet).subscribe({
      next: c => { this.carnet = c; this.trajet = this.trajetVide(); this.change.emit(''); },
      error: err => this.erreur = err?.error?.error || 'Saisie impossible.',
    });
  }

  preter(): void {
    this.service.preter(this.vehicule.id, { ...this.pret, retour_prevu: this.pret.retour_prevu || null }).subscribe({
      next: p => { this.prets = p; this.pret = { tiers: '', retour_prevu: '', km_depart: null, constat_depart: '', conditions: '' };
                   this.change.emit('Véhicule prêté : il est indisponible jusqu\'à son retour.'); },
      error: err => this.erreur = err?.error?.error || 'Prêt impossible.',
    });
  }

  rendre(p: PretVehicule): void {
    this.service.rendrePret(this.vehicule.id, p.id, { etat_retour: this.retour.etat, km_retour: this.retour.km }).subscribe({
      next: r => { this.prets = r; this.retour = { km: null, etat: 'BON' }; this.change.emit('Véhicule rendu.'); },
      error: err => this.erreur = err?.error?.detail || err?.error?.error || 'Retour impossible.',
    });
  }

  fiche(p: PretVehicule): void {
    this.service.fichePret(this.vehicule.id, p.id).subscribe({
      next: b => { const url = URL.createObjectURL(b); window.open(url, '_blank'); setTimeout(() => URL.revokeObjectURL(url), 60_000); },
      error: () => this.erreur = 'Fiche indisponible.',
    });
  }

  async ecrireNfc(): Promise<void> {
    this.nfcEnAttente = true;
    try {
      await ecrireEtiquetteNfc(`${window.location.origin}/terrain/vehicule/${this.vehicule.id}`);
      this.change.emit('Puce NFC écrite.');
    } catch (e) {
      this.erreur = (e as Error)?.message || 'Écriture NFC impossible.';
    } finally {
      this.nfcEnAttente = false;
    }
  }

  imprimer(): void {
    if (!this.qr) { return; }
    const fenetre = window.open('', '_blank', 'width=420,height=520');
    if (!fenetre) { return; }
    const doc = fenetre.document;
    doc.title = `Étiquette ${this.vehicule.indicatif}`;
    const figure = doc.createElement('figure');
    figure.style.cssText = 'font-family:sans-serif;text-align:center;margin:1cm';
    const img = doc.createElement('img');
    img.src = this.qr;
    img.style.width = '6cm';
    const legende = doc.createElement('figcaption');
    legende.textContent = `${this.vehicule.indicatif} — contrôle avant départ`;
    figure.append(img, legende);
    doc.body.append(figure);
    img.onload = () => fenetre.print();
  }
}
