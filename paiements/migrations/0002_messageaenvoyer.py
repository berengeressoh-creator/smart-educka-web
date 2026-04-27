from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("ecoles", "0007_userecole_peut_modifier_paiements_and_more"),
        ("paiements", "0001_initial"),
        ("students", "0005_listenoire"),
    ]

    operations = [
        migrations.CreateModel(
            name="MessageAEnvoyer",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date_message", models.DateField(default=django.utils.timezone.localdate)),
                (
                    "statut_envoi_serveur",
                    models.CharField(
                        choices=[("EN_ATTENTE", "En attente"), ("ENVOYE", "Envoye"), ("ECHEC", "Echec")],
                        default="EN_ATTENTE",
                        max_length=20,
                    ),
                ),
                ("message_parent", models.TextField()),
                ("nom_et_prenom", models.CharField(blank=True, max_length=220)),
                ("telephone", models.CharField(blank=True, max_length=30)),
                (
                    "ecole",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="messages_a_envoyer", to="ecoles.ecole"),
                ),
                (
                    "eleve",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="messages_parents", to="students.eleve"),
                ),
            ],
            options={"ordering": ["-date_message", "-id"]},
        ),
    ]
