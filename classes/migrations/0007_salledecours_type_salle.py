from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("classes", "0006_alter_classe_prof_principal_delete_scolarite"),
    ]

    operations = [
        migrations.AddField(
            model_name="salledecours",
            name="type_salle",
            field=models.CharField(
                choices=[
                    ("Cours", "Cours"),
                    ("Labo", "Labo"),
                    ("Informatique", "Informatique"),
                    ("Sport", "Sport"),
                    ("Autre", "Autre"),
                ],
                default="Cours",
                max_length=20,
            ),
        ),
    ]
