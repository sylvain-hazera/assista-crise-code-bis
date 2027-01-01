from django.db import migrations, models


class Migration(migrations.Migration):
    """Pluie tombée gardée par heure au-delà de 25 h (donnée publique : table non journalisée)."""

    dependencies = [
        ('core', '0466_destinataires_alertes'),
    ]

    operations = [
        migrations.CreateModel(
            name='PluieCommunesHeure',
            fields=[
                ('heure', models.DateTimeField(primary_key=True, serialize=False)),
                ('valeurs', models.JSONField(blank=True, default=dict, help_text="code INSEE -> mm dans l'heure")),
                ('images', models.PositiveSmallIntegerField(default=0)),
            ],
        ),
        migrations.RunSQL('ALTER TABLE "core_pluiecommunesheure" SET UNLOGGED;',
                          reverse_sql='ALTER TABLE "core_pluiecommunesheure" SET LOGGED;'),
    ]
