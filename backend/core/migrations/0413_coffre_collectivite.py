import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """Coffre de la collectivité dans l'APK pilotage (04/12/2026) : tablette perdue, effacement
    confirmé, dernière synchro. Additive."""

    dependencies = [
        ("core", "0412_crise_declaree_par_radio"),
    ]

    operations = [
        migrations.AddField(model_name="appareilmobile", name="perdu_le",
                            field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="appareilmobile", name="perdu_par",
                            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                    related_name="+", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="appareilmobile", name="coffre_efface_le",
                            field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="appareilmobile", name="coffre_synchro_le",
                            field=models.DateTimeField(blank=True, null=True)),
    ]
