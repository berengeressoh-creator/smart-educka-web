from django.contrib import admin

from .models import DeviceClient, OfflinePaymentSyncLog, SyncConflict, SyncOperationLog


@admin.register(DeviceClient)
class DeviceClientAdmin(admin.ModelAdmin):
    list_display = ("device_id", "nom_poste", "caisse", "ecole", "user", "actif", "created_at")
    list_filter = ("actif", "ecole")
    search_fields = ("device_id", "nom_poste", "caisse", "user__username")


@admin.register(OfflinePaymentSyncLog)
class OfflinePaymentSyncLogAdmin(admin.ModelAdmin):
    list_display = (
        "provisional_receipt_number",
        "official_receipt_number",
        "eleve",
        "montant",
        "status",
        "device_id",
        "user",
        "received_at",
        "validated_at",
    )
    list_filter = ("status", "ecole", "received_at")
    search_fields = ("provisional_receipt_number", "official_receipt_number", "payload_hash", "device_id")


@admin.register(SyncOperationLog)
class SyncOperationLogAdmin(admin.ModelAdmin):
    list_display = ("operation_id", "entity_type", "operation_type", "status", "user", "ecole", "created_at")
    list_filter = ("status", "entity_type", "operation_type", "ecole")
    search_fields = ("operation_id", "message", "user__username")


@admin.register(SyncConflict)
class SyncConflictAdmin(admin.ModelAdmin):
    list_display = ("entity_type", "local_id", "server_id", "status", "user", "ecole", "created_at", "resolved_at")
    list_filter = ("status", "entity_type", "ecole")
    search_fields = ("local_id", "server_id", "reason", "user__username")
