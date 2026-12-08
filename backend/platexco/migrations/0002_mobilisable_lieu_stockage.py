import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Additive : une case et un lien facultatif vers un lieu de stockage d'Assista-Crise."""

    dependencies = [
        ("core", "0416_coffre_registre_pieces"),
        ("platexco", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="annonce",
            name="mobilisable_crise",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="annonce",
            name="lieu_stockage",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="platexco_annonces", to="core.depotstock"),
        ),
    ]
