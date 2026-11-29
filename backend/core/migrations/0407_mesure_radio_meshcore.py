from django.db import migrations, models

# Bilan radio par noeud MeshCore (29/11/2026) : historique de sante des companions et des
# observateurs MQTT (core/tableau_meshcore.py).


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0406_audit_itineraire_secours"),
    ]

    operations = [
        migrations.CreateModel(
            name="MesureRadioMeshCore",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("environment", models.CharField(choices=[("PROD", "Production"), ("DEMO", "Démonstration")], default="PROD", max_length=4)),
                ("pubkey_hex", models.CharField(max_length=64)),
                ("source", models.CharField(choices=[("COMPAGNON", "Companion (pont)"), ("OBSERVATEUR", "Observateur MQTT")], max_length=12)),
                ("horodatage", models.DateTimeField()),
                ("batterie_mv", models.IntegerField(blank=True, null=True)),
                ("bruit_de_fond", models.IntegerField(blank=True, help_text="dBm", null=True)),
                ("en_marche_s", models.BigIntegerField(blank=True, null=True)),
                ("antenne_tx_s", models.BigIntegerField(blank=True, null=True)),
                ("antenne_rx_s", models.BigIntegerField(blank=True, null=True)),
                ("paquets_recus", models.BigIntegerField(blank=True, null=True)),
                ("paquets_emis", models.BigIntegerField(blank=True, null=True)),
                ("erreurs_reception", models.BigIntegerField(blank=True, null=True)),
                ("dernier_rssi", models.IntegerField(blank=True, null=True)),
                ("dernier_snr", models.FloatField(blank=True, null=True)),
            ],
            options={
                "indexes": [models.Index(fields=["environment", "pubkey_hex", "horodatage"], name="mesure_radio_mc_idx")],
            },
        ),
    ]
