"""De quel cote une delegation de gestion a ete engagee (22/12/2026)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0450_environment_lecture_seule'),
    ]

    operations = [
        migrations.AddField(
            model_name='delegationgestion',
            name='engagee_par_cote',
            field=models.CharField(
                blank=True, default='', max_length=15,
                choices=[('ASSOCIATION', "L'association"), ('COLLECTIVITE', 'La collectivité'),
                         ('ADMINISTRATEUR', "L'administrateur de la plateforme")]),
        ),
    ]
