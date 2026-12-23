"""Un seisme n est diffuse qu une fois sur les canaux nationaux (23/12/2026)."""

from django.db import migrations, models


def dedoublonner(apps, schema_editor):
    """Garde la plus ancienne marque de chaque seisme diffuse sans institution."""
    SeismeDiffuse = apps.get_model("core", "SeismeDiffuse")
    vus = set()
    for marque in SeismeDiffuse.objects.filter(institution__isnull=True).order_by("date_diffusion", "id"):
        if marque.event_id in vus:
            marque.delete()
        else:
            vus.add(marque.event_id)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0456_preuve_noeud'),
    ]

    operations = [
        migrations.RunPython(dedoublonner, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='seismediffuse',
            constraint=models.UniqueConstraint(condition=models.Q(('institution__isnull', True)), fields=('event_id',),
                                               name='uq_seisme_diffuse_national_event'),
        ),
    ]
