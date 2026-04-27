from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("classes", "0007_salledecours_type_salle"),
        ("ecoles", "0011_demandedevis"),
        ("students", "0006_eleve_identifiant_unique_eleve_and_more"),
        ("paiements", "0002_messageaenvoyer"),
    ]

    operations = [
        migrations.CreateModel(
            name="DeviceClient",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("device_id", models.CharField(max_length=120, unique=True)),
                ("nom_poste", models.CharField(blank=True, max_length=120)),
                ("caisse", models.CharField(blank=True, max_length=80)),
                ("actif", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("ecole", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="offline_devices", to="ecoles.ecole")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="offline_devices", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["ecole", "nom_poste", "device_id"]},
        ),
        migrations.CreateModel(
            name="OfflinePaymentSyncLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("provisional_receipt_number", models.CharField(max_length=160, unique=True)),
                ("device_id", models.CharField(max_length=120)),
                ("caisse", models.CharField(blank=True, max_length=80)),
                ("montant", models.DecimalField(decimal_places=0, max_digits=12)),
                ("payload_hash", models.CharField(max_length=128, unique=True)),
                ("status", models.CharField(choices=[("RECEIVED", "Recu"), ("SYNCED", "Synchronise"), ("DUPLICATE", "Doublon"), ("CONFLICT", "Conflit"), ("REJECTED", "Rejete"), ("ERROR", "Erreur")], default="RECEIVED", max_length=20)),
                ("official_receipt_number", models.CharField(blank=True, max_length=160)),
                ("error_message", models.TextField(blank=True)),
                ("received_at", models.DateTimeField(auto_now_add=True)),
                ("validated_at", models.DateTimeField(blank=True, null=True)),
                ("annee_scolaire", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="offline_payment_logs", to="classes.anneescolaire")),
                ("ecole", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="offline_payment_logs", to="ecoles.ecole")),
                ("eleve", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="offline_payment_logs", to="students.eleve")),
                ("server_payment", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="offline_sync_logs", to="paiements.paiement")),
                ("user", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-received_at"]},
        ),
        migrations.CreateModel(
            name="SyncConflict",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("entity_type", models.CharField(max_length=40)),
                ("local_id", models.CharField(blank=True, max_length=160)),
                ("server_id", models.CharField(blank=True, max_length=160, null=True)),
                ("payload_json", models.JSONField(blank=True, default=dict)),
                ("reason", models.TextField()),
                ("status", models.CharField(choices=[("OPEN", "Ouvert"), ("RESOLVED", "Resolu"), ("IGNORED", "Ignore")], default="OPEN", max_length=20)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("ecole", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="sync_conflicts", to="ecoles.ecole")),
                ("user", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="SyncOperationLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("operation_id", models.CharField(db_index=True, max_length=160)),
                ("entity_type", models.CharField(max_length=40)),
                ("operation_type", models.CharField(max_length=20)),
                ("status", models.CharField(choices=[("PENDING", "En attente"), ("PROCESSING", "En traitement"), ("SYNCED", "Synchronise"), ("DUPLICATE", "Doublon"), ("CONFLICT", "Conflit"), ("REJECTED", "Rejete"), ("ERROR", "Erreur")], default="PENDING", max_length=20)),
                ("message", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("ecole", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="sync_operation_logs", to="ecoles.ecole")),
                ("user", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="syncoperationlog",
            constraint=models.UniqueConstraint(fields=("user", "operation_id"), name="uniq_sync_operation_user_id"),
        ),
    ]
