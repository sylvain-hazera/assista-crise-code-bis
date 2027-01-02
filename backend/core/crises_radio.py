"""Les crises sur la radio (03/12/2026, décision de Sylvain : la tablette de pilotage doit, sans
data, « se renseigner : y a-t-il une crise à proximité, en créer une ou en rejoindre une, voire
en rejoindre une quand la data revient, et fusionner, compléter ses données »).

- **Code radio** : chaque crise a un code court stable, « C-7K3Q » (`code_radio`), tiré au hasard
  dans un alphabet sans caractères ambigus. Une tablette qui l'a entendu reconnaît la crise au
  retour du réseau.
- **Annonce** : sur le canal de convention `#ac-crises` (public, clé tirée du nom : toute radio
  peut l'écouter sans emplacement, en décodant le journal brut), une ligne par crise ouverte :

      🆘 C-7K3Q · Crue du Gier · Inondation · 45.50,4.60 · #crise-xxx

  Le dernier champ est le canal MeshCore de la crise : qui veut la rejoindre l'écoute et y écrit.
  Émise par les passerelles (commande `annoncer_crises_radio`, toutes les 30 minutes, en brut)
  et par la tablette pour une crise créée hors ligne. Rien de personnel : nom de crise, type et
  position arrondie au centième (≈ 1 km), comme sur la carte publique.
  Une crise départementale, régionale ou nationale n'a pas de lieu (02/01/2027) : son territoire
  prend la place de la position.

      🆘 C-FNXS · Tempête Éric · Tempête · France métropolitaine · #crise-xxx
"""
import re
import secrets

CANAL_ANNONCES = "#ac-crises"
#: Côté Meshtastic (04/12/2026, décision de Sylvain) : on réutilise **Fr_EMCOM**, le canal
#: d'urgence de la communauté Gaulix, que beaucoup de radios françaises ont déjà (2e canal du QR
#: officiel, clé par défaut « 01 », vérifié sur https://gaulix.fr). Pas de canal ni d'emplacement
#: de plus ; mais c'est un canal partagé : les rappels périodiques y sont espacés
#: (RAPPEL_FR_EMCOM_HEURES), les états et premières annonces partent tout de suite.
CANAL_ANNONCES_MESHTASTIC = "Fr_EMCOM"
PSK_FR_EMCOM = "01"
#: Le canal du 03/12 (APK 0.46.2), encore reconnu à l'écoute.
ANCIEN_CANAL_MESHTASTIC = "accrises"
RAPPEL_FR_EMCOM_HEURES = 3
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
FORMAT_ANNONCE = re.compile(
    r"🆘\s*(?P<code>C-[0-9A-Z]{4})\s*·\s*(?P<nom>[^·]{1,40}?)\s*·\s*(?P<type>[^·]{1,24}?)\s*·\s*"
    r"(?:(?P<lat>-?\d{1,2}\.\d{1,3}),(?P<lon>-?\d{1,3}\.\d{1,3})|(?P<territoire>[^·#\d\s][^·]{0,39}?|\d+ départements))\s*(?:·\s*(?P<canal>#[^\s·]{1,31}))?\s*$")


def nouveau_code():
    return "C-" + "".join(secrets.choice(ALPHABET) for _ in range(4))


def assurer_code(crise):
    """Le code radio de la crise, tiré au premier besoin (unique)."""
    from .models import Crisis

    if crise.code_radio:
        return crise.code_radio
    for _ in range(20):
        code = nouveau_code()
        if not Crisis.objects.filter(code_radio=code).exists():
            Crisis.objects.filter(pk=crise.pk, code_radio__isnull=True).update(code_radio=code)
            crise.refresh_from_db(fields=["code_radio"])
            return crise.code_radio
    raise RuntimeError("Plus de code radio libre.")


def canal_annonces(environnement):
    """Le canal `#ac-crises`, créé au premier besoin (sans institution : partagé par tous)."""
    from .models import CanalMeshCore

    canal = CanalMeshCore.objects.filter(nom=CANAL_ANNONCES, equipe__isnull=True, crise__isnull=True,
                                         environment=environnement).first()
    if canal is None:
        canal = CanalMeshCore.objects.create(nom=CANAL_ANNONCES, environment=environnement,
                                             cle_partagee_hex=CanalMeshCore.derive_cle_publique(CANAL_ANNONCES))
    return canal


def cle_du_nom(nom):
    import hashlib

    return hashlib.sha256(("#" + nom.lstrip("#")).encode("utf-8")).hexdigest()[:32]


def canal_annonces_meshtastic(environnement):
    """Le canal Fr_EMCOM (communautaire, partagé par tous), créé au premier besoin. Sa clé est
    celle de la convention Gaulix (« 01 ») : posée si la ligne n'en avait pas, sinon la passerelle
    émettait en clair, avec une empreinte de canal que les vraies radios ignorent."""
    from .models import CanalMeshtastic

    canal = (CanalMeshtastic.objects.filter(nom__iexact=CANAL_ANNONCES_MESHTASTIC, equipe__isnull=True,
                                            crise__isnull=True, environment=environnement)
             .order_by("compagnon", "date_creation").first())
    if canal is None:
        canal = CanalMeshtastic.objects.create(nom=CANAL_ANNONCES_MESHTASTIC, environment=environnement,
                                               psk_hex=PSK_FR_EMCOM)
    elif not (canal.psk_hex or "").strip():
        canal.psk_hex = PSK_FR_EMCOM
        canal.save(update_fields=["psk_hex"])
    return canal


def est_canal_annonces(canal):
    """Le canal d'annonces des crises, de l'un ou l'autre protocole."""
    if canal is None or canal.crise_id or getattr(canal, "equipe_id", None):
        return False
    return (canal.nom or "").strip().lstrip("#").lower() in {
        CANAL_ANNONCES.lstrip("#"), CANAL_ANNONCES_MESHTASTIC.lower(), ANCIEN_CANAL_MESHTASTIC}


def _deja_rappele(canal, texte):
    """Vrai si la même crise a déjà été annoncée sur Fr_EMCOM depuis moins de
    RAPPEL_FR_EMCOM_HEURES (comparaison en Python : le contenu peut être chiffré en base)."""
    from django.utils import timezone

    from .models import DirectionMessageMesh, MessageCanalMeshtastic

    m = CODE_DANS_LE_TEXTE.search(texte or "")
    if not m:
        return False
    depuis = timezone.now() - timezone.timedelta(hours=RAPPEL_FR_EMCOM_HEURES)
    recents = MessageCanalMeshtastic.objects.filter(canal=canal, direction=DirectionMessageMesh.SORTANT,
                                                    date_creation__gte=depuis).order_by("-date_creation")[:200]
    return any(m.group(0) in (r.contenu or "") and "🆘" in (r.contenu or "") for r in recents)


def _deposer(environnement, texte, rappel=False):
    """Un message SORTANT sur le canal d'annonces des deux protocoles : les passerelles l'émettent.
    `rappel` : annonce périodique, espacée sur Fr_EMCOM (canal partagé)."""
    from .models import DirectionMessageMesh, MessageCanalMeshCore, MessageCanalMeshtastic

    MessageCanalMeshCore.objects.create(canal=canal_annonces(environnement), direction=DirectionMessageMesh.SORTANT,
                                        contenu=texte, environment=environnement)
    emcom = canal_annonces_meshtastic(environnement)
    if rappel and _deja_rappele(emcom, texte):
        return
    MessageCanalMeshtastic.objects.create(canal=emcom, direction=DirectionMessageMesh.SORTANT, contenu=texte,
                                          environment=environnement)


def texte_annonce(crise, environnement):
    from .canaux_locaux import canal_crise_meshcore

    code = assurer_code(crise)
    try:
        libelle_type = crise.get_type_display()
    except Exception:  # noqa: BLE001
        libelle_type = str(crise.type)
    nom = re.sub(r"[·\n]", " ", crise.name or "")[:40].strip() or "Crise"
    canal = canal_crise_meshcore(crise, environnement)[0]
    ou = territoire_annonce(crise) or f"{crise.location.y:.2f},{crise.location.x:.2f}"
    return f"🆘 {code} · {nom} · {libelle_type[:24]} · {ou} · {canal.nom}"


def territoire_annonce(crise):
    """Le territoire d'une crise départementale ou plus, en peu de caractères ; vide pour une crise
    locale."""
    from . import territoire_crise

    siens = sorted(territoire_crise.codes(crise))
    libelle = territoire_crise.libelle(crise)
    if len(libelle) <= 30 and not libelle.endswith(" départements"):
        return libelle
    return "dép. " + ", ".join(siens) if len(siens) <= 5 else f"{len(siens)} départements"


def lire_annonce(texte):
    """{code, nom, type, lat, lon, canal} si `texte` est une annonce (préfixe d'expéditeur
    toléré), sinon None."""
    if not texte:
        return None
    i = texte.find("🆘")
    if i < 0:
        return None
    m = FORMAT_ANNONCE.match(texte[i:].strip())
    if not m:
        return None
    return {"code": m.group("code"), "nom": m.group("nom").strip(), "type": m.group("type").strip(),
            "lat": float(m.group("lat")) if m.group("lat") else None,
            "lon": float(m.group("lon")) if m.group("lon") else None,
            "territoire": m.group("territoire") or "", "canal": m.group("canal")}


def crises_a_annoncer(environnement, avec_essai=False):
    from .models import Crisis

    qs = Crisis.objects.filter(end_date__isnull=True, environment=environnement)
    # Une déclaration radio pas encore confirmée n'est pas relayée par les passerelles.
    qs = qs.exclude(declaration_radio=Crisis.DeclarationRadio.A_CONFIRMER)
    if not avec_essai:
        qs = qs.filter(essai=False)
    return qs.order_by("start_date")


def annoncer(environnement, avec_essai=False):
    """Dépose une annonce par crise ouverte sur `#ac-crises` (et Fr_EMCOM, espacée) ; une
    passerelle l'émet. Rend le nombre d'annonces."""
    n = 0
    for crise in crises_a_annoncer(environnement, avec_essai):
        _deposer(environnement, texte_annonce(crise, environnement), rappel=True)
        n += 1
    return n


# ══ États d'une crise sur la radio (03/12/2026) ══════════════════════════════════════════════
#
# Le central dit au terrain, sur le canal d'annonces, ce que la cellule a décidé :
#
#     ✅ C-7K3Q confirmée
#     🔀 C-7K3Q → C-2B9F · #ac-33-crise-talence
#     ❌ C-7K3Q rejetée
#     🏁 C-7K3Q terminée
#
# Seul le central les émet ; une tablette les affiche, et propose de basculer sur la crise cible
# d'une fusion (jamais d'office : le canal est ouvert, n'importe qui pourrait l'écrire).

ETATS = {"CONFIRMEE": ("✅", "confirmée"), "FUSIONNEE": ("🔀", ""), "REJETEE": ("❌", "rejetée"),
         "TERMINEE": ("🏁", "terminée")}
FORMAT_ETAT = re.compile(
    r"(?P<emoji>✅|🔀|❌|🏁)\s*(?P<code>C-[0-9A-Z]{4})\s*(?:(?:→|->)\s*(?P<cible>C-[0-9A-Z]{4})"
    r"(?:\s*·\s*(?P<canal>#[^\s·]{1,31}))?|(?P<mot>confirmée|rejetée|terminée))\s*$")


def texte_etat(crise, etat, cible=None):
    emoji, mot = ETATS[etat]
    if etat == "FUSIONNEE":
        from .canaux_locaux import canal_crise_meshcore

        canal = canal_crise_meshcore(cible, cible.environment)[0]
        return f"{emoji} {crise.code_radio} → {assurer_code(cible)} · {canal.nom}"
    return f"{emoji} {crise.code_radio} {mot}"


def lire_etat(texte):
    """{etat, code, cible, canal} si `texte` est un état de crise (préfixe toléré), sinon None."""
    for i, c in enumerate(texte or ""):
        if c in "✅🔀❌🏁":
            m = FORMAT_ETAT.match(texte[i:].strip())
            if not m:
                return None
            etat = next(k for k, (e, _m) in ETATS.items() if e == m.group("emoji"))
            if (etat == "FUSIONNEE") != bool(m.group("cible")):
                return None
            return {"etat": etat, "code": m.group("code"), "cible": m.group("cible"), "canal": m.group("canal")}
    return None


def annoncer_etat(crise, etat, cible=None):
    """Dépose l'état d'une crise sur le canal d'annonces (deux protocoles). Seulement pour une
    crise qui a un code radio (déclarée par radio, ou déjà annoncée). Ne lève jamais."""
    import logging

    try:
        if not crise.code_radio:
            return None
        texte = texte_etat(crise, etat, cible)
        _deposer(crise.environment, texte)
        return texte
    except Exception:
        logging.getLogger(__name__).exception("État %s de la crise %s non annoncé.", etat, getattr(crise, "pk", None))
        return None


def annonces_entendues(environnement, heures=6):
    """Les annonces entendues sur la radio ces dernières heures (codes inconnus compris : crise
    créée hors ligne par une tablette), la plus récente par code."""
    from django.utils import timezone

    from .models import DirectionMessageMesh, MessageCanalMeshCore

    depuis = timezone.now() - timezone.timedelta(hours=heures)
    vues = {}
    for m in MessageCanalMeshCore.objects.filter(
            canal__nom=CANAL_ANNONCES, direction=DirectionMessageMesh.ENTRANT,
            date_creation__gte=depuis, environment=environnement).order_by("date_creation"):
        a = lire_annonce(m.contenu)
        if a:
            a["entendue_le"] = m.date_creation
            vues[a["code"]] = a
    return list(vues.values())


# ══ Crise déclarée par radio (03/12/2026, décision de Sylvain : « 2 + 1 ») ══════════════════
#
# Une passerelle entend sur #ac-crises l'annonce d'une crise inconnue (déclarée par une tablette
# sans data) : la crise est **créée d'office** — carte, canal écouté, marqueurs rattachés — et
# **la cellule est alertée et doit la confirmer** (confirmer, fondre dans une crise existante,
# ou rejeter). #ac-crises est un canal ouvert : tant qu'elle n'est pas confirmée, la crise est
# cachée du public et n'est pas relayée ; au plus DECLARATIONS_PAR_HEURE par heure.

#: Par département (22/12/2026). Le plafond était commun à toute la plateforme : cinq fausses
#: annonces quelque part faisaient ignorer les vraies déclarations partout ailleurs.
DECLARATIONS_PAR_HEURE = 5
#: Garde-fou d'ensemble, tous départements confondus.
DECLARATIONS_PAR_HEURE_EN_TOUT = 40
#: Rayon de recherche de la commune de la déclaration (centre de commune le plus proche).
RAYON_COMMUNE_KM = 15
#: Libellé annoncé → code de type de crise (core.models.TypeCrise).
TYPES_ANNONCES = {"inondation": "INONDATION", "incendie": "INCENDIE", "feu": "INCENDIE", "accident": "ACCIDENT",
                  "tempête": "TEMPETE", "tempete": "TEMPETE",
                  "catastrophe naturelle": "CATASTROPHE_NATURELLE", "autre": "AUTRE"}
CODE_DANS_LE_TEXTE = re.compile(r"\bC-[0-9A-Z]{4}\b")


def commune_proche(lat, lon):
    """La commune dont le centre est le plus proche (moins de RAYON_COMMUNE_KM), ou None."""
    import math

    from .models import Commune

    d = RAYON_COMMUNE_KM / 111.0
    meilleure, dist = None, None
    for c in Commune.objects.filter(centre_latitude__range=(lat - d, lat + d),
                                    centre_longitude__range=(lon - 1.5 * d, lon + 1.5 * d)):
        dx = (c.centre_longitude - lon) * math.cos(math.radians(lat))
        dy = c.centre_latitude - lat
        km = 111.0 * math.hypot(dx, dy)
        if km <= RAYON_COMMUNE_KM and (dist is None or km < dist):
            meilleure, dist = c, km
    return meilleure


def institutions_alertees(commune, institution_passerelle=None):
    """La commune de la déclaration, son intercommunalité, son département ; et la structure de
    la passerelle qui l'a entendue."""
    from django.db.models import Q

    from .models import Institution

    filtre = Q(pk__in=[])
    if commune is not None:
        # Le niveau de secteur de chaque structure (commune, intercommunalité, département).
        filtre |= Q(commune_code=commune.code) & (Q(secteur_niveau_effectif__isnull=True) | Q(secteur_niveau_effectif="commune"))
        if commune.epci_code:
            filtre |= Q(epci_code=commune.epci_code, secteur_niveau_effectif="epci")
        if commune.departement_code:
            filtre |= Q(departement_code=commune.departement_code, secteur_niveau_effectif="departement")
    if institution_passerelle is not None:
        filtre |= Q(pk=institution_passerelle.pk)
    return list(Institution.objects.filter(filtre).distinct())


def _personnes(institutions):
    from .models import ContactInstitution, User
    from .permissions import INSTITUTIONAL_TYPES

    personnes = {}
    for inst in institutions:
        contacts = ContactInstitution.objects.filter(institution=inst, actif=True, utilisateur__is_active=True)
        trouves = [c.utilisateur for c in contacts.select_related("utilisateur")]
        if not trouves:
            trouves = list(User.objects.filter(institution=inst, is_active=True, type__in=INSTITUTIONAL_TYPES))
        for u in trouves:
            personnes[u.pk] = (u, inst)
    return list(personnes.values())


def declaration_entendue(message, institution_passerelle=None):
    """Un message ENTRANT : si c'est l'annonce, sur #ac-crises, d'une crise inconnue, la crée
    (à confirmer) et alerte la cellule. Rend la crise créée, ou None. Ne lève jamais."""
    import logging

    logger = logging.getLogger(__name__)
    try:
        return _declaration_entendue(message, institution_passerelle)
    except Exception:
        logger.exception("Déclaration de crise par radio non traitée (message %s).", getattr(message, "id", None))
        return None


def _departement_de_la_zone(zone_communes):
    """Le département d'une crise déclarée par radio, par sa commune ; None si elle n'en a pas."""
    from .habitations import _departement_code

    codes = [c for c in (zone_communes or []) if c]
    return _departement_code(codes[0]) if codes else None


def _declaration_entendue(message, institution_passerelle):
    import json
    import logging

    from django.contrib.gis.geos import Point
    from django.db import transaction
    from django.utils import timezone

    from .models import CanalMeshCore, Crisis

    if not est_canal_annonces(getattr(message, "canal", None)):
        return None
    a = lire_annonce(message.contenu or "")
    if a is None or Crisis.objects.filter(code_radio=a["code"]).exists():
        return None
    if a["lat"] is None:
        # Un territoire entier se déclare sur le site, par une autorité : jamais d'après un canal ouvert.
        return None
    env = message.environment
    depuis = timezone.now() - timezone.timedelta(hours=1)
    commune = commune_proche(a["lat"], a["lon"])
    recentes = list(Crisis.objects.filter(environment=env, start_date__gte=depuis).exclude(declaration_radio="")
                    .values_list("zone_communes", flat=True))
    departement = commune.departement_code if commune is not None else None
    du_departement = [z for z in recentes if _departement_de_la_zone(z) == departement]
    if len(du_departement) >= DECLARATIONS_PAR_HEURE or len(recentes) >= DECLARATIONS_PAR_HEURE_EN_TOUT:
        logging.getLogger(__name__).warning(
            "Déclaration radio %s ignorée : plus de %s en une heure dans le département %s (ou %s en tout).",
            a["code"], DECLARATIONS_PAR_HEURE, departement or "inconnu", DECLARATIONS_PAR_HEURE_EN_TOUT)
        return None
    with transaction.atomic():
        crise = Crisis.objects.create(
            name=a["nom"][:100], type=TYPES_ANNONCES.get(a["type"].strip().lower(), "AUTRE"),
            location=Point(a["lon"], a["lat"], srid=4326), environment=env, code_radio=a["code"],
            declaration_radio=Crisis.DeclarationRadio.A_CONFIRMER,
            zone_communes=[commune.code] if commune else [],
            description=f"Déclarée par radio sur {CANAL_ANNONCES} ({a['code']}) : {message.contenu}"[:2000],
        )
        nom_canal = a.get("canal")
        if nom_canal and not CanalMeshCore.objects.filter(nom=nom_canal, actif=True, environment=env).exists():
            CanalMeshCore.objects.create(crise=crise, nom=nom_canal, cle_partagee_hex=CanalMeshCore.derive_cle_publique(nom_canal),
                                         environment=env)
    alerter_la_cellule(crise, commune, institution_passerelle)
    return crise


def alerter_la_cellule(crise, commune=None, institution_passerelle=None):
    from .notifications_application import prevenir

    ou = f"{commune.nom} ({commune.code})" if commune is not None else f"{crise.location.y:.3f}, {crise.location.x:.3f}"
    titre = f"🚨 Crise déclarée par radio : {crise.name} — {ou}"
    corps = (f"Une tablette de pilotage a déclaré « {crise.name} » ({crise.code_radio}) sur la radio, sans data. "
             "La crise est créée et cachée du public tant que vous ne l'avez pas confirmée : "
             "confirmez-la, fondez-la dans une crise existante, ou rejetez-la si c'est une erreur.")
    n = 0
    for personne, inst in _personnes(institutions_alertees(commune, institution_passerelle)):
        prevenir(personne, titre, corps, urgent=True, lien=f"/admin/crises?id={crise.id}", institution=inst, crise=crise,
                 environment=crise.environment)
        n += 1
    if n == 0:
        from .notifications_application import prevenir_administrateurs
        prevenir_administrateurs(titre, corps, urgent=True, lien=f"/admin/crises?id={crise.id}")
    return n


def crise_du_code(texte, environnement):
    """La crise dont le code radio figure dans le texte (note d'un marqueur « … · C-7K3Q »), en
    suivant une fusion ; None si rejetée ou inconnue."""
    from .models import Crisis

    m = CODE_DANS_LE_TEXTE.search(texte or "")
    if not m:
        return None
    crise = Crisis.objects.filter(code_radio=m.group(0), environment=environnement).first()
    if crise is not None and crise.fusionnee_dans_id:
        crise = crise.fusionnee_dans
    if crise is None or crise.declaration_radio == Crisis.DeclarationRadio.REJETEE:
        return None
    return crise


def decider(crise, decision, utilisateur, cible=None):
    """La cellule tranche une déclaration radio : CONFIRMER, FUSIONNER (avec `cible`) ou REJETER.
    Une crise rejetée ou fondue est close sans aucune notification (pas de clôture en deux temps :
    elle n'a jamais été publique)."""
    from django.db import transaction
    from django.utils import timezone

    from .models import CanalMeshCore, Crisis, MarqueurTerrain

    if crise.declaration_radio != Crisis.DeclarationRadio.A_CONFIRMER:
        raise ValueError("Cette crise n'attend pas de décision.")
    with transaction.atomic():
        if decision == "CONFIRMER":
            crise.declaration_radio = Crisis.DeclarationRadio.CONFIRMEE
            crise.validator = utilisateur
            crise.save(update_fields=["declaration_radio", "validator"])
            transaction.on_commit(lambda: annoncer_etat(crise, "CONFIRMEE"))
            return crise
        if decision == "FUSIONNER":
            if cible is None or cible.pk == crise.pk or cible.end_date is not None:
                raise ValueError("Crise cible introuvable ou close.")
            MarqueurTerrain.objects.filter(crise=crise).update(crise=cible)
            CanalMeshCore.objects.filter(crise=crise, equipe__isnull=True).update(crise=cible)
            crise.declaration_radio = Crisis.DeclarationRadio.FUSIONNEE
            crise.fusionnee_dans = cible
        elif decision == "REJETER":
            MarqueurTerrain.objects.filter(crise=crise).update(crise=None)
            CanalMeshCore.objects.filter(crise=crise).update(actif=False)
            crise.declaration_radio = Crisis.DeclarationRadio.REJETEE
        else:
            raise ValueError("Décision inconnue.")
        # Jamais publique : close sans clôture en deux temps ; essai pour taire la surveillance.
        crise.end_date = timezone.now()
        crise.essai = True
        crise.validator = utilisateur
        crise.save(update_fields=["declaration_radio", "fusionnee_dans", "end_date", "essai", "validator"])
        etat = "FUSIONNEE" if decision == "FUSIONNER" else "REJETEE"
        transaction.on_commit(lambda: annoncer_etat(crise, etat, cible))
    return cible if decision == "FUSIONNER" else crise
