from django.db import migrations

# Animaux d'élevage (12/12/2026) : un lieu préparé par la collectivité pour accueillir des
# animaux évacués (pré communal, foirail, centre équestre) — voir core/elevage.py.


def seed(apps, schema_editor):
    PointType = apps.get_model("core", "PointType")
    PointType.objects.update_or_create(
        code="ACCUEIL_ANIMAUX",
        defaults={"libelle": "Accueil d'animaux d'élevage", "actif": True,
                  "description": "Pré, box ou stabulation pour des animaux évacués."},
    )


def unseed(apps, schema_editor):
    apps.get_model("core", "PointType").objects.filter(code="ACCUEIL_ANIMAUX").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0418_animaux_elevage"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
