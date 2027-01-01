from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('core', '0463_alertes_par_coordination')]

    operations = [
        migrations.CreateModel(
            name='CumulPluiePrevu',
            fields=[
                ('heures', models.PositiveSmallIntegerField(primary_key=True, serialize=False)),
                ('debut', models.DateTimeField()),
                ('fin', models.DateTimeField()),
                ('calcul', models.DateTimeField()),
                ('grille', models.BinaryField()),
                ('releve_le', models.DateTimeField()),
            ],
        ),
        # Donnée publique, redemandée chaque heure : ni journal, ni sauvegarde (comme la 0392).
        migrations.RunSQL('ALTER TABLE "core_cumulpluieprevu" SET UNLOGGED;',
                          reverse_sql='ALTER TABLE "core_cumulpluieprevu" SET LOGGED;'),
    ]
