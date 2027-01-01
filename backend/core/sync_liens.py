"""Les liens d'un dossier, d'une mission ou d'un bien entre le central et un satellite (01/01/2027).

Un objet reçu qui citait quelque chose d'absent du satellite était refusé en entier : sur une
crise partagée, il manquait au satellite les missions d'une autre structure, les dossiers confiés
à une équipe d'une autre structure, et tout dossier portant une compétence (ce catalogue a des
identifiants différents d'une base à l'autre).

- **Compétence** : voyage par son nom, dans les deux sens.
- **Équipe et institution d'une autre structure** : le central envoie leur nom, et le satellite en
  inscrit une fiche réduite. Le lien reste vrai, et l'équipe est nommée à l'écran.
- **Autres liens** (`GARDES`) : vides sur le satellite s'il ne connaît pas l'objet. Au retour, un
  lien vide n'efface jamais celui du central : ces liens ne se retirent pas à la main.
- L'équipe, la mission, la crise d'un dossier se changent, elles, sur place : jamais vidées en
  silence. Si l'une manque malgré tout, l'objet est refusé et retenté au passage suivant."""

#: modèle → {lien: (catalogue, champ du nom)}
NOMMES = {"Dossier": {"competence": ("Competence", "nom")}}
GARDES = {
    "Dossier": ("demande_id", "information_id"),
    "Mission": ("modele_origine_id", "institution_id"),
    "Habitation": ("zone_id", "evalue_par_id", "type_bien_id"),
}


def _modele(nom):
    from django.apps import apps
    return apps.get_model("core", nom)


def _connu(nom_modele, attname, valeur) -> bool:
    cible = _modele(nom_modele)._meta.get_field(attname[:-3]).related_model
    return cible.objects.filter(pk=valeur).exists()


def noms(objet, nom_modele) -> dict:
    """Ce que le satellite joint à un dossier qu'il remonte."""
    return {f"{lien}_nom": getattr(getattr(objet, lien), champ, None)
            for lien, (_catalogue, champ) in NOMMES.get(nom_modele, {}).items()}


def champs_en_plus(nom_modele) -> set:
    return {f"{lien}_nom" for lien in NOMMES.get(nom_modele, {})}


# ── Central : ce qu'il envoie, ce qu'il reçoit ──

def structures_citees(dossiers, missions) -> dict:
    """Le nom des équipes et institutions citées : rien d'autre (ni membres, ni coordonnées)."""
    Team, Institution = _modele("Team"), _modele("Institution")
    equipes = list(Team.objects.filter(pk__in={d.equipe_id for d in dossiers if d.equipe_id}))
    cites = {m.institution_id for m in missions if m.institution_id} | {e.institution_id for e in equipes if e.institution_id}
    # À part, jamais dans le dossier lui-même : un satellite pas encore à jour refuserait le
    # dossier pour un champ qu'il ne connaît pas.
    return {
        "competences": {str(d.competence_id): d.competence.nom for d in dossiers if d.competence_id},
        "institutions": [{"id": str(i.pk), "nom": i.nom, "environment": i.environment,
                          "type_code": i.type.code, "type_libelle": i.type.libelle, "commune_code": i.commune_code}
                         for i in Institution.objects.filter(pk__in=cites).select_related("type")],
        "equipes": [{"id": str(e.pk), "name": e.name, "color": e.color, "environment": e.environment,
                     "institution_id": str(e.institution_id) if e.institution_id else None} for e in equipes],
    }


def recevoir_au_central(nom_modele, payload, existant) -> dict:
    """Le message d'un satellite, ses liens remis aux identifiants du central."""
    payload = dict(payload)
    for lien, (catalogue, champ) in NOMMES.get(nom_modele, {}).items():
        attname, actuel = f"{lien}_id", getattr(existant, f"{lien}_id", None)
        if f"{lien}_nom" in payload:
            nom = payload.pop(f"{lien}_nom")
            trouve = _modele(catalogue).objects.filter(**{champ: nom}).values_list("pk", flat=True).first() if nom else None
            # Un nom inconnu ici ne crée rien au central et n'efface rien.
            payload[attname] = trouve or (actuel if nom else None)
        elif payload.get(attname) and not _connu(nom_modele, attname, payload[attname]):
            payload[attname] = actuel     # satellite pas encore à jour : son identifiant ne dit rien ici
        if payload.get(attname):
            payload[attname] = str(payload[attname])
    for attname in GARDES.get(nom_modele, ()):
        if attname in payload and payload[attname] is None and getattr(existant, attname, None):
            payload[attname] = str(getattr(existant, attname))
    return payload


# ── Satellite ──

def inscrire_structures(donnees) -> dict:
    """Les fiches réduites, sans signal ni compte ; rend {compétence au central: compétence ici}. Ce qui est déjà là n'est pas touché, sauf le
    nom d'une équipe : ses autres champs viennent du référentiel quand elle est d'ici."""
    Institution, Type, Team = _modele("Institution"), _modele("InstitutionType"), _modele("Team")
    donnees = donnees or {}
    for i in donnees.get("institutions") or []:
        if Institution.objects.filter(pk=i["id"]).exists() or Institution.objects.filter(nom=i["nom"]).exists():
            continue
        type_, _ = Type.objects.get_or_create(code=i["type_code"], defaults={"libelle": i["type_libelle"]})
        Institution.objects.bulk_create([Institution(id=i["id"], nom=i["nom"], type=type_, commune_code=i.get("commune_code"),
                                                     environment=i["environment"])])
    for e in donnees.get("equipes") or []:
        if Team.objects.filter(pk=e["id"]).update(name=e["name"]):
            continue
        institution = e["institution_id"] if Institution.objects.filter(pk=e["institution_id"]).exists() else None
        Team.objects.bulk_create([Team(id=e["id"], name=e["name"], color=e["color"], institution_id=institution,
                                       environment=e["environment"])])
    return {ident: str(_modele("Competence").objects.get_or_create(nom=nom)[0].pk)
            for ident, nom in (donnees.get("competences") or {}).items()}


def recevoir_sur_le_satellite(nom_modele, champs, competences=None) -> dict:
    champs = dict(champs)
    if (competences or {}).get(champs.get("competence_id")):
        champs["competence_id"] = competences[champs["competence_id"]]
    for attname in GARDES.get(nom_modele, ()) + tuple(f"{lien}_id" for lien in NOMMES.get(nom_modele, {})):
        if champs.get(attname) and not _connu(nom_modele, attname, champs[attname]):
            champs[attname] = None
    return champs
