from django.conf import settings
from django.db import models
from django.utils import timezone

from classes.models import AnneeScolaire
from ecoles.models import Ecole
from paiements.models import Paiement
from students.models import Eleve


class DeviceClient(models.Model):
    device_id = models.CharField(max_length=120, unique=True)
    nom_poste = models.CharField(max_length=120, blank=True)
    caisse = models.CharField(max_length=80, blank=True)
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="offline_devices")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="offline_devices")
    actif = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ecole", "nom_poste", "device_id"]

    def __str__(self):
        return self.nom_poste or self.device_id


class OfflinePaymentSyncLog(models.Model):
    STATUS_CHOICES = (
        ("RECEIVED", "Recu"),
        ("SYNCED", "Synchronise"),
        ("DUPLICATE", "Doublon"),
        ("CONFLICT", "Conflit"),
        ("REJECTED", "Rejete"),
        ("ERROR", "Erreur"),
    )

    provisional_receipt_number = models.CharField(max_length=160, unique=True)
    device_id = models.CharField(max_length=120)
    caisse = models.CharField(max_length=80, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="offline_payment_logs")
    annee_scolaire = models.ForeignKey(
        AnneeScolaire,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="offline_payment_logs",
    )
    eleve = models.ForeignKey(Eleve, on_delete=models.SET_NULL, null=True, blank=True, related_name="offline_payment_logs")
    montant = models.DecimalField(max_digits=12, decimal_places=0)
    payload_hash = models.CharField(max_length=128, unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="RECEIVED")
    server_payment = models.ForeignKey(
        Paiement,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="offline_sync_logs",
    )
    official_receipt_number = models.CharField(max_length=160, blank=True)
    error_message = models.TextField(blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    validated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self):
        return f"{self.provisional_receipt_number} - {self.status}"


class SyncOperationLog(models.Model):
    STATUS_CHOICES = (
        ("PENDING", "En attente"),
        ("PROCESSING", "En traitement"),
        ("SYNCED", "Synchronise"),
        ("DUPLICATE", "Doublon"),
        ("CONFLICT", "Conflit"),
        ("REJECTED", "Rejete"),
        ("ERROR", "Erreur"),
    )

    operation_id = models.CharField(max_length=160, db_index=True)
    entity_type = models.CharField(max_length=40)
    operation_type = models.CharField(max_length=20)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="sync_operation_logs")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="PENDING")
    message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "operation_id"], name="uniq_sync_operation_user_id")
        ]

    def __str__(self):
        return f"{self.entity_type}:{self.operation_id} - {self.status}"


class SyncConflict(models.Model):
    STATUS_CHOICES = (
        ("OPEN", "Ouvert"),
        ("RESOLVED", "Resolu"),
        ("IGNORED", "Ignore"),
    )

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="sync_conflicts")
    entity_type = models.CharField(max_length=40)
    local_id = models.CharField(max_length=160, blank=True)
    server_id = models.CharField(max_length=160, null=True, blank=True)
    payload_json = models.JSONField(default=dict, blank=True)
    reason = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="OPEN")
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def mark_resolved(self):
        self.status = "RESOLVED"
        self.resolved_at = timezone.now()
        self.save(update_fields=["status", "resolved_at"])

    def __str__(self):
        return f"{self.entity_type}:{self.local_id} - {self.status}"
