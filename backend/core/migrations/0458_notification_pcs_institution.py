"""Chaque ligne de la liste d'alerte PCS appartient a une collectivite (31/12/2026)."""

import django.db.models.deletion
from django.db import migrations, models


def rattacher(apps, schema_editor):
    """La collectivite dont le nom a ete fige sur la ligne, parmi celles qui portent le contact ;
    a defaut, la seule qui le porte. Sinon la ligne reste sans collectivite (administrateur seul)."""
    Notification = apps.get_model("core", "NotificationAlertePCS")
    for ligne in Notification.objects.filter(institution__isnull=True, interlocuteur__isnull=False):
        porteuses = list(ligne.interlocuteur.institutions.all())
        choisies = [i for i in porteuses if i.nom == ligne.institution_nom_snapshot]
        retenue = choisies[0] if len(choisies) == 1 else (porteuses[0] if len(porteuses) == 1 else None)
        if retenue is not None:
            ligne.institution = retenue
            ligne.save(update_fields=["institution"])


def dater_les_retrouvees(apps, schema_editor):
    """« Retrouvee » sans date restait comptee en cours : la derniere modification fait foi."""
    Recherche = apps.get_model("core", "RecherchePersonne")
    for fiche in Recherche.objects.filter(statut="RETROUVEE", date_retrouvee__isnull=True):
        fiche.date_retrouvee = getattr(fiche, "date_modification", None) or fiche.date_creation
        fiche.save(update_fields=["date_retrouvee"])


class Migration(migrations.Migration):

    # Les donnees et la structure ne se melangent pas dans une meme transaction PostgreSQL.
    atomic = False

    dependencies = [
        ('core', '0457_seisme_diffusion_nationale_unique'),
    ]

    operations = [
        migrations.AddField(
            model_name='notificationalertepcs', name='institution',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    related_name='notifications_alerte_pcs', to='core.institution'),
        ),
        migrations.RunPython(rattacher, migrations.RunPython.noop),
        migrations.RunPython(dater_les_retrouvees, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name='notificationalertepcs', name='uq_notification_pcs_crise_interlocuteur'),
        migrations.RemoveConstraint(model_name='notificationalertepcs', name='uq_notification_pcs_centre'),
        migrations.AddConstraint(
            model_name='notificationalertepcs',
            constraint=models.UniqueConstraint(condition=models.Q(('motif', 'CRISE')),
                                               fields=('crise', 'interlocuteur', 'institution'),
                                               name='uq_notification_pcs_crise_interlocuteur'),
        ),
        migrations.AddConstraint(
            model_name='notificationalertepcs',
            constraint=models.UniqueConstraint(condition=models.Q(('motif', 'CENTRE')),
                                               fields=('crise', 'interlocuteur', 'point', 'institution'),
                                               name='uq_notification_pcs_centre'),
        ),
    ]
