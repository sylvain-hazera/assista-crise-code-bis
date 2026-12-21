"""Les phases cycloniques de l'océan Indien et de la Polynésie (« VIGILANCE_CYCLONIQUE »)
dépassaient les douze caractères de la colonne : la déclaration échouait (21/12/2026)."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("core", "0448_satellite_eteint")]

    operations = [
        migrations.AlterField(model_name="alerteterritoriale", name="niveau",
                              field=models.CharField(max_length=30)),
    ]
