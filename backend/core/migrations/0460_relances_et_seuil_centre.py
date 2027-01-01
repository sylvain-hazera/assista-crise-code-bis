"""Relances d'un partenaire de la liste d'alerte, et seuil d'occupation déjà annoncé d'un centre."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0459_catalogue_a_valider'),
    ]

    operations = [
        migrations.AddField(model_name='notificationalertepcs', name='dates_envois',
                            field=models.JSONField(blank=True, default=list)),
        migrations.AddField(model_name='pointoperationnel', name='seuil_annonce',
                            field=models.CharField(blank=True, default='', editable=False, max_length=8)),
    ]
