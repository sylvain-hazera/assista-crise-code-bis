import core.crypto_fields
import django.contrib.gis.db.models.fields
import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0461_suivi_animaux'),
    ]

    operations = [
        migrations.AddField(
            model_name='lotanimaux',
            name='adresse',
            field=core.crypto_fields.EncryptedTextField(blank=True, default=''),
        ),
        migrations.AddField(
            model_name='lotanimaux',
            name='au_domicile',
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.AddField(
            model_name='lotanimaux',
            name='consignes_acces',
            field=core.crypto_fields.EncryptedTextField(blank=True, default='', help_text='Clé, digicode, alarme, étage.'),
        ),
        migrations.AddField(
            model_name='lotanimaux',
            name='seul_depuis',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='request',
            name='consignes_acces',
            field=core.crypto_fields.EncryptedTextField(blank=True, default=''),
        ),
        migrations.AlterField(
            model_name='lotanimaux',
            name='espece',
            field=models.CharField(choices=[('EQUIDES', 'Équidés (chevaux, poneys, ânes)'), ('BOVINS', 'Bovins'), ('OVINS', 'Ovins'), ('CAPRINS', 'Caprins'), ('PORCINS', 'Porcins'), ('VOLAILLES', 'Volailles'), ('LAPINS', 'Lapins'), ('CAMELIDES', 'Camélidés (lamas, alpagas)'), ('APICULTURE', 'Ruches'), ('COMPAGNIE', 'Chien, chat, petit animal'), ('AUTRES', 'Autres animaux')], db_index=True, max_length=12),
        ),
        migrations.AlterField(
            model_name='signalementanimaux',
            name='espece',
            field=models.CharField(choices=[('EQUIDES', 'Équidés (chevaux, poneys, ânes)'), ('BOVINS', 'Bovins'), ('OVINS', 'Ovins'), ('CAPRINS', 'Caprins'), ('PORCINS', 'Porcins'), ('VOLAILLES', 'Volailles'), ('LAPINS', 'Lapins'), ('CAMELIDES', 'Camélidés (lamas, alpagas)'), ('APICULTURE', 'Ruches'), ('COMPAGNIE', 'Chien, chat, petit animal'), ('AUTRES', 'Autres animaux')], max_length=12),
        ),
        migrations.CreateModel(
            name='ObjetSitac',
            fields=[
                ('environment', models.CharField(choices=[('PROD', 'Production'), ('DEMO', 'Démonstration')], default='PROD', editable=False, max_length=4)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('genre', models.CharField(max_length=24)),
                ('geometrie', django.contrib.gis.db.models.fields.GeometryField(srid=4326)),
                ('libelle', core.crypto_fields.EncryptedTextField(blank=True, default='')),
                ('note', core.crypto_fields.EncryptedTextField(blank=True, default='')),
                ('responsable', core.crypto_fields.EncryptedTextField(blank=True, default='')),
                ('canal', core.crypto_fields.EncryptedTextField(blank=True, default='', help_text='Canal radio ou téléphone du secteur.')),
                ('etat', models.CharField(choices=[('PREVU', 'Prévu'), ('EN_PLACE', 'En place')], default='EN_PLACE', max_length=10)),
                ('cree_le', models.DateTimeField(auto_now_add=True)),
                ('modifie_le', models.DateTimeField(auto_now=True)),
                ('retire_le', models.DateTimeField(blank=True, null=True)),
                ('crise', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='objets_sitac', to='core.crisis')),
                ('equipe', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='objets_sitac', to='core.team')),
                ('institution', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='objets_sitac', to='core.institution')),
                ('marqueur', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='objets_sitac', to='core.marqueurterrain')),
                ('pose_par', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('retire_par', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['cree_le'],
                'indexes': [models.Index(fields=['crise', 'retire_le'], name='core_objets_crise_i_d7b88b_idx')],
            },
        ),
        migrations.CreateModel(
            name='SitacFigee',
            fields=[
                ('environment', models.CharField(choices=[('PROD', 'Production'), ('DEMO', 'Démonstration')], default='PROD', editable=False, max_length=4)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('numero', models.PositiveIntegerField()),
                ('titre', core.crypto_fields.EncryptedTextField(blank=True, default='')),
                ('commentaire', core.crypto_fields.EncryptedTextField(blank=True, default='')),
                ('instantane', core.crypto_fields.EncryptedJSONField(default=dict)),
                ('figee_le', models.DateTimeField(auto_now_add=True)),
                ('crise', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='sitacs_figees', to='core.crisis')),
                ('figee_par', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('institution', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='sitacs_figees', to='core.institution')),
            ],
            options={
                'ordering': ['-numero'],
                'constraints': [models.UniqueConstraint(fields=('crise', 'numero'), name='uq_sitac_figee_numero')],
            },
        ),
    ]
