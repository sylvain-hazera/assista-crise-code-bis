import django.contrib.gis.db.models.fields
from django.db import migrations, models


class Migration(migrations.Migration):
    """Niveau des nappes (donnée publique : table non journalisée) et dernières mesures de chaque
    balise de radioactivité, pour n'alerter que sur trois mesures de suite."""

    dependencies = [
        ('core', '0467_pluie_par_heure'),
    ]

    operations = [
        migrations.AddField(
            model_name='mesureradioactivite',
            name='recentes',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.CreateModel(
            name='OuvrageNappe',
            fields=[
                ('code', models.CharField(max_length=30, primary_key=True, serialize=False)),
                ('nom', models.CharField(blank=True, default='', max_length=200)),
                ('commune', models.CharField(blank=True, default='', max_length=120)),
                ('departement', models.CharField(blank=True, db_index=True, default='', max_length=3)),
                ('location', django.contrib.gis.db.models.fields.PointField(srid=4326)),
                ('profondeur_ouvrage_m', models.FloatField(blank=True, null=True)),
                ('profondeur_m', models.FloatField()),
                ('niveau_ngf_m', models.FloatField(blank=True, null=True)),
                ('mesure_le', models.DateTimeField()),
                ('montee_24h_cm', models.FloatField(blank=True, null=True)),
                ('montee_7j_cm', models.FloatField(blank=True, null=True)),
                ('historique', models.JSONField(blank=True, default=list)),
            ],
        ),
        migrations.RunSQL('ALTER TABLE "core_ouvragenappe" SET UNLOGGED;',
                          reverse_sql='ALTER TABLE "core_ouvragenappe" SET LOGGED;'),
    ]
