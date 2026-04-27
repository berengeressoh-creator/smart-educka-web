from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ("ecoles", "0010_fonctionadmin_userecole_fonction_admin"),
    ]

    operations = [
        migrations.CreateModel(
            name="DemandeDevis",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nom_complet", models.CharField(max_length=150)),
                ("structure", models.CharField(max_length=180)),
                ("email", models.EmailField(max_length=254)),
                ("besoin_principal", models.CharField(max_length=120)),
                ("message", models.TextField()),
                ("statut", models.CharField(choices=[("NOUVELLE", "Nouvelle"), ("TRAITEE", "Trait?e"), ("ARCHIVEE", "Archiv?e")], default="NOUVELLE", max_length=20)),
                ("source", models.CharField(choices=[("SITE_SATECH", "Site Satech")], default="SITE_SATECH", max_length=30)),
                ("origine_ip", models.GenericIPAddressField(blank=True, null=True)),
                ("user_agent", models.TextField(blank=True, default="")),
                ("notification_envoyee", models.BooleanField(default=False)),
                ("accuse_reception_envoye", models.BooleanField(default=False)),
                ("date_notification", models.DateTimeField(blank=True, null=True)),
                ("erreur_email", models.TextField(blank=True, default="")),
                ("date_creation", models.DateTimeField(default=django.utils.timezone.now)),
                ("date_modification", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["-date_creation"]},
        ),
    ]
