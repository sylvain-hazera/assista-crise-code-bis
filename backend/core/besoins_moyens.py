"""Un besoin relevé sur place, du terrain au PC et retour (01/01/2027, demande de Sylvain).

1. L'équipe déclare ce qui manque (`declarer`) : le dossier passe « En attente de moyens ».
2. Le PC voit les totaux par besoin et ce que ses dépôts ont de libre (`tableau`).
3. Du stock arrive (`mouvement_enregistre`, `reservation_enregistree`) : la régulation est prévenue.
4. Le PC valide (`BesoinMoyensViewSet.servir`) : stock réservé, dossier confié à une équipe, sous
   la mission choisie. **Rien n'est affecté sans lui.**
5. L'équipe termine (`apres_terrain`) : le stock sort. S'il manque encore quelque chose, le dossier
   se remet en attente au lieu d'être donné pour fini.
"""
import logging
import re
import unicodedata
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from . import stocks, stocks_logistique
from .models import BesoinDossier, Dossier, DossierHistorique, DossierParticipant, StatutReservationStock

logger = logging.getLogger(__name__)

S = BesoinDossier.Statut
#: Au-delà, le PC vérifie que le besoin tient toujours avant d'envoyer une équipe.
A_CONFIRMER_APRES = timedelta(hours=6)
CLOS = (Dossier.Statut.RESOLU, Dossier.Statut.CLOTURE)
RANG_PRIORITE = {"URGENTE": 0, "NORMALE": 1, "BASSE": 2}
MOTS_VIDES = {"de", "du", "des", "d", "a", "la", "le", "les", "l", "un", "une", "pour", "en"}


def _mots(libelle) -> list:
    sans_accent = unicodedata.normalize("NFKD", libelle or "").encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", sans_accent)


def cle_de(libelle) -> str:
    """« Sacs de sable » → « sac sable »."""
    return " ".join(m[:-1] if len(m) > 3 and m[-1] in "sx" else m for m in _mots(libelle) if m not in MOTS_VIDES)[:80]


def etiquette(libelle) -> str:
    return "#" + "-".join(_mots(libelle))


def resume(besoin) -> dict:
    """Ce que montre un dossier."""
    return {"id": str(besoin.pk), "genre": besoin.genre, "libelle": besoin.libelle, "etiquette": etiquette(besoin.libelle),
            "quantite": besoin.quantite, "urgent": besoin.urgent, "precision": besoin.precision, "statut": besoin.statut,
            "statut_libelle": besoin.get_statut_display(), "declare_le": besoin.date_creation.isoformat()}


def _en_clair(besoin) -> str:
    return besoin.libelle if besoin.genre == BesoinDossier.Genre.RENFORT else f"{besoin.libelle} × {besoin.quantite}"


def _historique(dossier, auteur, evenement, commentaire=None):
    DossierHistorique.objects.create(dossier=dossier, auteur=auteur, evenement=evenement[:255],
                                     commentaire=commentaire or None, environment=dossier.environment)


# ── Déclarer, confirmer, annuler ─────────────────────────────────────────────────────────────

@transaction.atomic
def declarer(dossier, auteur, *, libelle, genre, quantite, urgent, precision, identifiant=None):
    """(besoin, créé). Le même identifiant renvoyé rend le besoin déjà enregistré."""
    dossier = Dossier.objects.select_for_update(of=("self",)).get(pk=dossier.pk)
    if identifiant is not None:
        existant = BesoinDossier.objects.filter(pk=identifiant).first()
        if existant is not None:
            if existant.dossier_id != dossier.pk:
                raise ValueError("Cet identifiant désigne un autre besoin.")
            return existant, False
    if dossier.statut in CLOS:
        raise ValueError("Ce dossier est clos : demandez à la régulation de le rouvrir.")
    champs = {"pk": identifiant} if identifiant is not None else {}
    besoin = BesoinDossier.objects.create(
        **champs, dossier=dossier, genre=genre, libelle=libelle, cle=cle_de(libelle), quantite=quantite, urgent=urgent,
        precision=precision, declare_par=auteur, environment=dossier.environment)
    if dossier.statut != Dossier.Statut.EN_ATTENTE_MOYENS:
        dossier.statut = Dossier.Statut.EN_ATTENTE_MOYENS
        dossier.save(update_fields=["statut"])
    _historique(dossier, auteur, f"Il manque : {_en_clair(besoin)}", precision)
    transaction.on_commit(lambda: _prevenir_de_la_declaration(besoin.pk))
    return besoin, True


def recu_d_un_satellite(identifiant) -> None:
    """Le besoin arrive d'un satellite ; le statut du dossier remonte, lui, avec le dossier."""
    transaction.on_commit(lambda: _prevenir_de_la_declaration(identifiant))


def _prevenir_de_la_declaration(identifiant) -> None:
    """La régulation, puis l'habitant, sans délai promis. Ne lève jamais."""
    from .notifications_application import prevenir
    from .suivi_demandeur import prevenir_la_regulation
    from .une_fois import premiere_fois

    try:
        besoin = BesoinDossier.objects.select_related("dossier", "dossier__equipe", "dossier__crise", "dossier__demande",
                                                      "dossier__information").get(pk=identifiant)
        dossier = besoin.dossier
        # Une inondation fait déclarer le même besoin vingt fois : une alerte par quart d'heure, le
        # tableau du PC tient le total. L'urgent, lui, sonne à chaque fois.
        if besoin.urgent or premiere_fois(f"besoin:{dossier.crise_id}:{besoin.cle}", 900):
            prevenir_la_regulation(
                dossier, ("Besoin urgent : " if besoin.urgent else "Besoin relevé : ") + _en_clair(besoin),
                f"Dossier {dossier.numero}, en attente de moyens. Le total et les stocks sont dans la cellule de crise, "
                "onglet Moyens à trouver.",
                sauf={besoin.declare_par_id}, urgent=besoin.urgent, lien=lien_du_tableau(dossier.crise_id))
        attente = "matériel" if besoin.genre == BesoinDossier.Genre.MATERIEL else "renfort"
        if not premiere_fois(f"besoin-habitant:{dossier.pk}:{attente}", 6 * 3600):
            return
        origine = dossier.demande or dossier.information
        habitants = {p.utilisateur_id: p.utilisateur for p in dossier.participants.filter(
            role=DossierParticipant.Role.DEMANDEUR).select_related("utilisateur")}
        if origine is not None and origine.author_id:
            habitants.setdefault(origine.author_id, origine.author)
        habitants.pop(besoin.declare_par_id, None)
        for habitant in habitants.values():
            if habitant.is_active:
                prevenir(habitant, "Votre besoin est noté", f"Dossier {dossier.numero} : en attente de {attente}.",
                         lien=f"/dossier-suivi/{dossier.pk}", crise=dossier.crise, dossier=dossier, environment=dossier.environment)
    except Exception:  # noqa: BLE001
        logger.exception("Besoin %s : personnes non prévenues", identifiant)


def lien_du_tableau(crise_id) -> str:
    return f"/admin/cellule-crise?crise={crise_id}&onglet=besoins"


def confirmer(besoin, auteur) -> None:
    if besoin.statut != S.DEMANDE:
        raise ValueError("Ce besoin n'est plus à trouver.")
    besoin.confirme_le = timezone.now()
    besoin.save(update_fields=["confirme_le"])
    _historique(besoin.dossier, auteur, f"Toujours nécessaire : {_en_clair(besoin)}")


@transaction.atomic
def annuler(besoin, auteur, motif="") -> None:
    """Plus nécessaire : le stock mis de côté redevient libre, le dossier repart s'il n'attend rien d'autre."""
    dossier = Dossier.objects.select_for_update(of=("self",)).get(pk=besoin.dossier_id)
    besoin = BesoinDossier.objects.select_for_update(of=("self",)).get(pk=besoin.pk)
    if besoin.statut == S.ANNULE:
        return
    if besoin.statut == S.SERVI:
        raise ValueError("Ce besoin a déjà été satisfait.")
    _solder(besoin, servi=False, auteur=auteur)
    _historique(dossier, auteur, f"Plus nécessaire : {_en_clair(besoin)}", motif)
    if dossier.statut == Dossier.Statut.EN_ATTENTE_MOYENS and not dossier.besoins_moyens.filter(statut=S.DEMANDE).exists():
        dossier.statut = Dossier.Statut.AFFECTE if dossier.equipe_id else Dossier.Statut.EN_ATTENTE_AFFECTATION
        dossier.save(update_fields=["statut"])


def _solder(besoin, *, servi, auteur) -> None:
    """Ferme un besoin. `servi` : le stock réservé sort du dépôt ; sinon il redevient libre."""
    reservation = besoin.reservation
    if reservation is not None and reservation.statut == StatutReservationStock.ACTIVE:
        try:
            with transaction.atomic():
                if servi:
                    stocks_logistique.servir(reservation, auteur=auteur, crise=besoin.dossier.crise)
                else:
                    stocks_logistique.liberer(reservation)
        except stocks.ErreurStock:
            # Un inventaire a vidé le dépôt entre-temps : la fin de l'intervention ne doit pas tomber.
            logger.warning("Besoin %s : réservation %s non soldée", besoin.pk, reservation.pk)
    besoin.statut, besoin.date_fin = (S.SERVI if servi else S.ANNULE), timezone.now()
    besoin.save(update_fields=["statut", "date_fin"])


# ── La fin d'une intervention ────────────────────────────────────────────────────────────────

def apres_terrain(dossier, auteur) -> bool:
    """L'équipe a fini : ce qui lui avait été confié est en place. Vrai s'il manque encore quelque chose."""
    for besoin in dossier.besoins_moyens.filter(statut=S.RESERVE).select_related("reservation", "dossier__crise"):
        _solder(besoin, servi=True, auteur=auteur)
    # La réponse relit les besoins : l'état d'avant ne doit pas y rester.
    getattr(dossier, "_prefetched_objects_cache", {}).pop("besoins_moyens", None)
    return dossier.besoins_moyens.filter(statut=S.DEMANDE).exists()


def avant_cloture(dossier, auteur) -> None:
    """Clos par le PC sans « terminé » du terrain : le matériel a servi si l'équipe était à l'œuvre."""
    a_servi = dossier.statut == Dossier.Statut.EN_COURS
    for besoin in dossier.besoins_moyens.filter(statut__in=[S.DEMANDE, S.RESERVE]).select_related("reservation", "dossier__crise"):
        _solder(besoin, servi=a_servi and besoin.statut == S.RESERVE, auteur=auteur)


def dossier_enregistre(sender, instance, created=False, raw=False, update_fields=None, **kwargs):
    """post_save d'un dossier : clos par un autre chemin, il ne retient plus de stock."""
    if raw or created or instance.statut != Dossier.Statut.CLOTURE or (update_fields is not None and "statut" not in update_fields):
        return
    avant_cloture(instance, None)


# ── Le tableau du PC ─────────────────────────────────────────────────────────────────────────

def ordre(besoin):
    """Le plus pressé d'abord, puis le plus ancien."""
    return (not besoin.urgent, RANG_PRIORITE.get(besoin.dossier.priorite, 1), besoin.dossier.ordre, besoin.date_creation)


def lieux_du_stock(institutions, environment) -> list:
    """Tout ce qui est libre dans les dépôts de ces institutions, avec les clés qui le désignent."""
    from .models import ArticleStock
    noms = {str(pk): nom for pk, nom in ArticleStock.objects.filter(
        institution__in=institutions, environment=environment, catalogue__isnull=False).values_list("pk", "catalogue__nom")}
    lieux = []
    for institution in institutions:
        for article in stocks_logistique.ou_trouver(institution, environment):
            cles = {cle_de(article["designation"]), cle_de(noms.get(article["article"], ""))} - {""}
            for lieu in article["lieux"]:
                if lieu["libre"] > 0:
                    lieux.append({"article": article["article"], "designation": article["designation"], "unite": article["unite"],
                                  "depot": lieu["depot"], "depot_nom": lieu["depot_nom"], "libre": lieu["libre"], "cles": cles})
    return lieux


def _correspond(lieu, cle) -> bool:
    """« sac sable » trouve « Sacs de sable 20 kg » : tous les mots du besoin sont dans l'article."""
    demandes = set(cle.split())
    return bool(demandes) and any(demandes <= set(c.split()) for c in lieu["cles"])


def repartir(besoins, lieux) -> dict:
    """{besoin: lieu} : ce que le stock libre permet de servir, le plus pressé d'abord."""
    restes = [Decimal(l["libre"]) for l in lieux]
    propositions = {}
    for besoin in besoins:
        for i, lieu in enumerate(lieux):
            if restes[i] >= besoin.quantite:
                restes[i] -= besoin.quantite
                propositions[besoin.pk] = lieu
                break
    return propositions


def _sans_cles(lieu) -> dict:
    return {c: (float(v) if c == "libre" else v) for c, v in lieu.items() if c != "cles"}


def tableau(besoins, lieux, commune) -> list:
    """Un groupe par besoin : total demandé, dossiers, stock libre, et ce qu'il permet de servir."""
    groupes = {}
    for besoin in sorted(besoins, key=ordre):
        groupes.setdefault((besoin.genre, besoin.cle), []).append(besoin)
    seuil = timezone.now() - A_CONFIRMER_APRES
    sortie = []
    for (genre, cle), siens in groupes.items():
        materiel = genre == BesoinDossier.Genre.MATERIEL
        ou = [l for l in lieux if _correspond(l, cle)] if materiel else []
        propositions = repartir(siens, ou)
        sortie.append({
            "cle": f"{genre}:{cle}", "genre": genre, "libelle": siens[0].libelle, "etiquette": etiquette(siens[0].libelle),
            "demande": sum(b.quantite for b in siens), "dossiers": len({b.dossier_id for b in siens}),
            "urgents": sum(1 for b in siens if b.urgent), "libre": float(sum((l["libre"] for l in ou), Decimal(0))),
            "servables": len({b.dossier_id for b in siens if b.pk in propositions}), "lieux": [_sans_cles(l) for l in ou],
            "besoins": [{
                **resume(b), "dossier": str(b.dossier_id), "numero": b.dossier.numero, "titre": b.dossier.titre,
                "commune": commune(b.dossier), "priorite": b.dossier.priorite,
                "equipe": str(b.dossier.equipe_id) if b.dossier.equipe_id else None,
                "equipe_nom": b.dossier.equipe.name if b.dossier.equipe_id else None,
                "a_confirmer": (b.confirme_le or b.date_creation) < seuil,
                "proposition": _sans_cles(propositions[b.pk]) if b.pk in propositions else None,
            } for b in siens],
        })
    return sorted(sortie, key=lambda g: (not g["servables"], not g["urgents"], -g["dossiers"]))


# ── Du stock arrive ──────────────────────────────────────────────────────────────────────────

def mouvement_enregistre(sender, instance, created=False, raw=False, **kwargs):
    # Un mouvement venu d'un satellite porte encore sa quantité en texte.
    if created and not raw and Decimal(str(instance.quantite)) > 0:
        _verifier_apres_ecriture(instance.article_id)


def reservation_enregistree(sender, instance, created=False, raw=False, **kwargs):
    if not created and not raw and instance.statut == StatutReservationStock.ANNULEE:
        # Annulée depuis la page des stocks : le matériel promis ne l'est plus, il est à retrouver.
        BesoinDossier.objects.filter(reservation=instance, statut=S.RESERVE).update(statut=S.DEMANDE, reservation=None)
        _verifier_apres_ecriture(instance.article_id)


def _verifier_apres_ecriture(article_id):
    # Rien en attente : une lecture, et c'est tout (un inventaire écrit des centaines de lignes).
    if BesoinDossier.objects.filter(statut=S.DEMANDE, genre=BesoinDossier.Genre.MATERIEL).exists():
        transaction.on_commit(lambda: stock_disponible(article_id))


def stock_disponible(article_id) -> int:
    """Prévient la régulation qu'un besoin peut être servi. Rend le nombre de personnes prévenues."""
    from .affectation_dossiers import _regulateurs_pour_dossier
    from .models import ArticleStock
    from .notifications_application import prevenir
    from .role_crise import institution_regule
    from .une_fois import premiere_fois

    prevenues = 0
    try:
        article = ArticleStock.objects.select_related("institution__type", "catalogue").get(pk=article_id)
        cles = [set(c.split()) for c in (cle_de(article.designation), cle_de(article.catalogue.nom if article.catalogue_id else "")) if c]
        groupes, memo = {}, {}
        for besoin in BesoinDossier.objects.filter(
                statut=S.DEMANDE, genre=BesoinDossier.Genre.MATERIEL, environment=article.environment,
                dossier__crise__end_date__isnull=True).select_related(
                "dossier__crise", "dossier__equipe", "dossier__demande", "dossier__information"):
            if not besoin.cle or not any(set(besoin.cle.split()) <= c for c in cles):
                continue
            if besoin.dossier_id not in memo:
                memo[besoin.dossier_id] = institution_regule(article.institution, besoin.dossier)
            if memo[besoin.dossier_id]:
                groupes.setdefault((besoin.dossier.crise_id, besoin.cle), []).append(besoin)
        if not groupes:
            return 0
        lieux = lieux_du_stock([article.institution], article.environment)
        for (crise_id, cle), siens in groupes.items():
            siens.sort(key=ordre)
            ou = [l for l in lieux if _correspond(l, cle)]
            servis = {b.dossier_id for b in siens if b.pk in repartir(siens, ou)}
            if not servis or not premiere_fois(f"besoin-stock:{crise_id}:{cle}:{article.institution_id}:{len(servis)}", 600):
                continue
            libre = stocks._nombre(sum((l["libre"] for l in ou), Decimal(0)))
            attente = len({b.dossier_id for b in siens})
            personnes = {}
            for besoin in siens:
                for u in _regulateurs_pour_dossier(besoin.dossier, besoin.dossier.equipe):
                    personnes[u.pk] = u
            for personne in personnes.values():
                if personne.is_active:
                    prevenues += 1
                    prevenir(personne, f"Stock disponible : {siens[0].libelle}",
                             f"{libre} en stock. {len(servis)} dossier(s) sur {attente} peuvent être servis, le plus urgent d'abord.",
                             lien=lien_du_tableau(crise_id), crise=siens[0].dossier.crise, institution=article.institution,
                             environment=article.environment)
    except Exception:  # noqa: BLE001
        logger.exception("Stock arrivé (article %s) : régulation non prévenue", article_id)
    return prevenues


# ── Confier la suite ─────────────────────────────────────────────────────────────────────────

def mettre_de_cote(besoin, *, article, depot, quantite, equipe, auteur) -> None:
    """Réserve pour ce besoin. Servi en partie : le reste demeure à trouver, dans un besoin à part."""
    quantite = min(quantite, besoin.quantite)
    besoin.reservation = stocks_logistique.reserver(
        article=article, depot=depot, quantite=quantite, auteur=auteur, demande=besoin.dossier.demande, equipe=equipe,
        pour=f"Dossier {besoin.dossier.numero}")
    if quantite < besoin.quantite:
        reste = BesoinDossier.objects.create(
            dossier=besoin.dossier, genre=besoin.genre, libelle=besoin.libelle, cle=besoin.cle, quantite=besoin.quantite - quantite,
            urgent=besoin.urgent, precision=besoin.precision, declare_par=besoin.declare_par, environment=besoin.environment)
        # Il attend depuis la première déclaration, pas depuis maintenant.
        BesoinDossier.objects.filter(pk=reste.pk).update(date_creation=besoin.date_creation, confirme_le=besoin.confirme_le)
        besoin.quantite = quantite
