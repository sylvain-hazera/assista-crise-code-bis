"""Catalogue commun : une entrée ajoutée pendant une crise attend l'administrateur (31/12/2026).

Les entrées existantes restent acquises à tous (a_valider=False)."""
import django.db.models.deletion
from django.db import migrations, models


def _champs(modele):
    return [
        migrations.AddField(model_name=modele, name='a_valider', field=models.BooleanField(db_index=True, default=False)),
        migrations.AddField(model_name=modele, name='institution_origine', field=models.ForeignKey(
            blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='core.institution')),
        migrations.AddField(model_name=modele, name='crise_origine', field=models.ForeignKey(
            blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='core.crisis')),
    ]


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0458_notification_pcs_institution'),
    ]

    operations = [*_champs('competence'), *_champs('materielcatalogue')]
