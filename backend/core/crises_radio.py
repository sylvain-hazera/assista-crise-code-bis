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
"""
import re
import secrets

CANAL_ANNONCES = "#ac-crises"
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
FORMAT_ANNONCE = re.compile(
    r"🆘\s*(?P<code>C-[0-9A-Z]{4})\s*·\s*(?P<nom>[^·]{1,40}?)\s*·\s*(?P<type>[^·]{1,24}?)\s*·\s*"
    r"(?P<lat>-?\d{1,2}\.\d{1,3}),(?P<lon>-?\d{1,3}\.\d{1,3})\s*(?:·\s*(?P<canal>#[^\s·]{1,31}))?\s*$")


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


def texte_annonce(crise, environnement):
    from .canaux_locaux import canal_crise_meshcore

    code = assurer_code(crise)
    try:
        libelle_type = crise.get_type_display()
    except Exception:  # noqa: BLE001
        libelle_type = str(crise.type)
    nom = re.sub(r"[·\n]", " ", crise.name or "")[:40].strip() or "Crise"
    canal = canal_crise_meshcore(crise, environnement)[0]
    lat, lon = crise.location.y, crise.location.x
    return f"🆘 {code} · {nom} · {libelle_type[:24]} · {lat:.2f},{lon:.2f} · {canal.nom}"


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
            "lat": float(m.group("lat")), "lon": float(m.group("lon")), "canal": m.group("canal")}


def crises_a_annoncer(environnement, avec_essai=False):
    from .models import Crisis

    qs = Crisis.objects.filter(end_date__isnull=True, environment=environnement)
    if not avec_essai:
        qs = qs.filter(essai=False)
    return qs.order_by("start_date")


def annoncer(environnement, avec_essai=False):
    """Dépose une annonce par crise ouverte sur `#ac-crises` ; une passerelle l'émet en brut.
    Rend le nombre d'annonces."""
    from .models import DirectionMessageMesh, MessageCanalMeshCore

    canal = canal_annonces(environnement)
    n = 0
    for crise in crises_a_annoncer(environnement, avec_essai):
        MessageCanalMeshCore.objects.create(canal=canal, direction=DirectionMessageMesh.SORTANT,
                                            contenu=texte_annonce(crise, environnement), environment=environnement)
        n += 1
    return n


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
