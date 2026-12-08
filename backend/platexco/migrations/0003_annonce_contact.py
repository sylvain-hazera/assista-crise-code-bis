import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """Additive : le contact de l'annonce, choisi dans l'annuaire de la collectivite."""

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("platexco", "0002_mobilisable_lieu_stockage"),
    ]

    operations = [
        migrations.AddField(
            model_name="annonce",
            name="contact",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="platexco_annonces_contact", to=settings.AUTH_USER_MODEL),
        ),
    ]
