from rest_framework import serializers


class SyncOperationSerializer(serializers.Serializer):
    id = serializers.CharField(required=False, allow_blank=True)
    operation_id = serializers.CharField(required=False, allow_blank=True)
    operation_type = serializers.ChoiceField(choices=["CREATE", "UPDATE", "DELETE"], default="CREATE")
    entity_type = serializers.ChoiceField(choices=["GRADE", "ABSENCE", "EVALUATION", "PAYMENT"])
    local_entity_id = serializers.CharField(required=False, allow_blank=True)
    payload_json = serializers.JSONField(required=False)
    payload = serializers.JSONField(required=False)
    created_at = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        payload = attrs.get("payload_json", attrs.get("payload"))
        if payload is None:
            raise serializers.ValidationError("payload_json est obligatoire.")
        attrs["payload_json"] = payload
        attrs["operation_id"] = attrs.get("operation_id") or attrs.get("id") or attrs.get("local_entity_id")
        if not attrs["operation_id"]:
            raise serializers.ValidationError("operation_id est obligatoire.")
        return attrs


class SyncPushSerializer(serializers.Serializer):
    operations = SyncOperationSerializer(many=True)


class OfflinePaymentSyncSerializer(serializers.Serializer):
    provisional_receipt_number = serializers.CharField()
    payload_hash = serializers.CharField(required=False, allow_blank=True)
    id_eleve = serializers.IntegerField(required=False)
    eleve_id = serializers.IntegerField(required=False)
    montant = serializers.DecimalField(max_digits=12, decimal_places=0)
    mode_paiement = serializers.CharField(required=False, allow_blank=True)
    mode = serializers.CharField(required=False, allow_blank=True)
    type_paiement = serializers.CharField(required=False, allow_blank=True)
    modalite_paiement = serializers.IntegerField(required=False)
    modalite_paiement_id = serializers.IntegerField(required=False)
    annee_scolaire_id = serializers.IntegerField(required=False)
    caisse_id = serializers.CharField()
    device_id = serializers.CharField()
    nom_poste = serializers.CharField(required=False, allow_blank=True)
    date_paiement_local = serializers.CharField(required=False, allow_blank=True)
