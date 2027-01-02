from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0469_besoins_moyens'),
    ]

    operations = [
        migrations.AddField(
            model_name='implicationinstitution',
            name='terminee_le',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
