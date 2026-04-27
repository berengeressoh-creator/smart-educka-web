from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ecoles", "0006_userecole_peut_gerer_classes"),
    ]

    operations = [
        migrations.AddField(
            model_name="userecole",
            name="peut_modifier_paiements",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="userecole",
            name="peut_supprimer_paiements",
            field=models.BooleanField(default=False),
        ),
    ]
