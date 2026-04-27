from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ecoles", "0007_userecole_peut_modifier_paiements_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="ecole",
            name="nom_reduit",
            field=models.CharField(blank=True, default="", max_length=80),
        ),
    ]
