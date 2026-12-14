from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0423_plan_phonie"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="pending_institution_id",
            field=models.UUIDField(blank=True, null=True),
        ),
    ]
