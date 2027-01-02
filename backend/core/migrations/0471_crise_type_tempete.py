from django.db import migrations, models


class Migration(migrations.Migration):
    """Type de crise « Tempête » (02/01/2027). Liste de choix seulement : la base n'est pas modifiée."""

    dependencies = [("core", "0470_crise_terminee_chez_soi")]

    operations = [
        migrations.AlterField(
            model_name="crisis", name="type",
            field=models.CharField(
                choices=[("INCENDIE", "Incendie"), ("INONDATION", "Inondation"), ("TEMPETE", "Tempête"),
                         ("ACCIDENT", "Accident"), ("CATASTROPHE_NATURELLE", "Catastrophe naturelle"), ("AUTRE", "Autre")],
                default="AUTRE", max_length=50),
        ),
    ]
