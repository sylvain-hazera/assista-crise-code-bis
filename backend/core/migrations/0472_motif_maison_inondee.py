from django.db import migrations

NOM = "Maison inondée"
DESCRIPTION = "Eau dans le logement, la cave ou le garage."


def poser(apps, schema_editor):
    """Motif de demande d'aide « Maison inondée » (02/01/2027), au premier niveau de la liste. Il est
    rangé dans la famille « Pompage & citernes » et suivi par les équipes de pompage. Une structure
    déjà à l'écoute de « Pompage » l'est aussi de ce motif : sans cela, ses habitants ne le verraient
    pas dans le formulaire."""
    M = lambda nom: apps.get_model("core", nom)  # noqa: E731
    Besoin = M("Besoin")
    motif, _ = M("RequestType").objects.update_or_create(
        type=NOM, defaults={"description": DESCRIPTION, "code": "INOND", "actif": True, "parent": None})
    besoin, _ = Besoin.objects.update_or_create(nom=NOM, defaults={
        "description": DESCRIPTION, "actif": True, "nature": "MIXTE", "parent": Besoin.objects.filter(nom="Pompage & citernes").first()})
    M("RequestTypeBesoin").objects.get_or_create(request_type=motif, besoin=besoin)
    competence = M("Competence").objects.filter(nom="Pompage").first()
    if competence:
        M("BesoinCompetence").objects.get_or_create(besoin=besoin, competence=competence)
    for implication in M("ImplicationInstitution").objects.filter(themes__nom="Pompage").distinct():
        implication.themes.add(besoin)


def retirer(apps, schema_editor):
    """Le motif peut porter des demandes : il est masqué, jamais supprimé."""
    apps.get_model("core", "RequestType").objects.filter(type=NOM).update(actif=False)


class Migration(migrations.Migration):
    dependencies = [("core", "0471_crise_type_tempete")]
    operations = [migrations.RunPython(poser, retirer)]
