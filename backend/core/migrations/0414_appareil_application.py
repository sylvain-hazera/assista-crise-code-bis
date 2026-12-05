from django.db import migrations, models


class Migration(migrations.Migration):
    """Quelle application s'est présentée (05/12/2026), pour la page des tablettes. Additive."""

    dependencies = [
        ("core", "0413_coffre_collectivite"),
    ]

    operations = [
        migrations.AddField(model_name="appareilmobile", name="application",
                            field=models.CharField(blank=True, default="", max_length=40)),
    ]
