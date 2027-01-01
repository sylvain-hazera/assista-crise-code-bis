import core.crypto_fields
import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0460_relances_et_seuil_centre'),
    ]

    operations = [
        migrations.CreateModel(
            name='SuiviAnimaux',
            fields=[
                ('environment', models.CharField(choices=[('PROD', 'Production'), ('DEMO', 'Démonstration')], default='PROD', editable=False, max_length=4)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('conduite', models.CharField(choices=[('A_DECIDER', 'À décider'), ('NOURRIR', 'Nourrir sur place'), ('EVACUER', 'Évacuer'), ('SURVEILLER', 'Laisser sur place, à surveiller')], db_index=True, default='A_DECIDER', max_length=12)),
                ('famille', models.CharField(blank=True, default='', max_length=10)),
                ('note', core.crypto_fields.EncryptedTextField(blank=True, default='')),
                ('decide_le', models.DateTimeField(blank=True, null=True)),
                ('dernier_ravitaillement_le', models.DateTimeField(blank=True, null=True)),
                ('dernier_rappel_le', models.DateTimeField(blank=True, null=True)),
                ('clos_le', models.DateTimeField(blank=True, null=True)),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('crise', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='suivis_animaux', to='core.crisis')),
                ('decide_par', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('dossier', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='suivi_animaux', to='core.dossier')),
                ('lot', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='suivis', to='core.lotanimaux')),
            ],
            options={
                'ordering': ['date_creation'],
                'constraints': [models.UniqueConstraint(fields=('lot', 'crise'), name='uq_suivi_lot_crise')],
            },
        ),
    ]
