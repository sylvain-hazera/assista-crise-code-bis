"""Qui a valide l enrolement d un satellite (22/12/2026)."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def existants(apps, schema_editor):
    """Les satellites deja approuves l ont ete par l administrateur de la plateforme."""
    apps.get_model("core", "Satellite").objects.filter(statut_enrolement="APPROUVE").update(
        valide_par_administrateur=True)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0451_delegation_engagee_par_cote'),
    ]

    operations = [
        migrations.AddField(
            model_name='satellite',
            name='valide_par',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='satellite',
            name='valide_par_administrateur',
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(existants, migrations.RunPython.noop),
    ]
