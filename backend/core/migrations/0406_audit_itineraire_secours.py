from django.db import migrations

# Navigateur hors ligne (28/11/2026) : chaque trajet calculé en mode « véhicule de secours »
# (fermetures administratives, accès réservés, sens uniques ignorés) est tracé.
AUDIT_ACTIONS = [
    ("ITINERAIRE_SECOURS", "Trajet en mode véhicule de secours"),
]


def seed_audit_actions(apps, schema_editor):
    AuditAction = apps.get_model("core", "AuditAction")
    for code, libelle in AUDIT_ACTIONS:
        AuditAction.objects.update_or_create(code=code, defaults={"libelle": libelle, "actif": True})


def remove_audit_actions(apps, schema_editor):
    AuditAction = apps.get_model("core", "AuditAction")
    AuditAction.objects.filter(code__in=[code for code, _ in AUDIT_ACTIONS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0405_justificatif_autre"),
    ]

    operations = [
        migrations.RunPython(seed_audit_actions, remove_audit_actions),
    ]
