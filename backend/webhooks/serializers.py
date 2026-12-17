from rest_framework import serializers

from .models import WebhookDelivery, WebhookDeliveryAttempt, WebhookEndpoint, http_url_validator

# DRF drops a model URLField's URLValidator in favour of its own, which allows
# ftp, so the http/https check is restated for the write serializers.
URL_KWARGS = {'url': {'validators': [http_url_validator]}}


class WebhookEndpointSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebhookEndpoint
        fields = [
            'id', 'url', 'description', 'event_type', 'status', 'status_changed_at',
            'disabled_reason', 'disabled_detail', 'created_at', 'updated_at',
        ]
        read_only_fields = fields


class WebhookEndpointDetailSerializer(WebhookEndpointSerializer):
    """Adds the secret. Only for a single endpoint, never for the list."""

    class Meta(WebhookEndpointSerializer.Meta):
        fields = WebhookEndpointSerializer.Meta.fields + ['secret']
        read_only_fields = fields


class WebhookEndpointCreateSerializer(serializers.ModelSerializer):
    """Write-only. The company, creator and secret come from the server."""

    class Meta:
        model = WebhookEndpoint
        fields = ['url', 'description', 'event_type', 'status', 'disabled_detail']
        extra_kwargs = URL_KWARGS


class WebhookEndpointUpdateSerializer(serializers.ModelSerializer):
    """Write-only, used with partial=True on an existing endpoint."""

    class Meta:
        model = WebhookEndpoint
        fields = ['url', 'description', 'event_type', 'status', 'disabled_detail']
        extra_kwargs = URL_KWARGS

    def validate_event_type(self, value):
        if value != self.instance.event_type:
            raise serializers.ValidationError("The event type can't be changed after creation.")
        return value

    def validate(self, attrs):
        endpoint = self.instance
        stays_disabled = attrs.get('status', endpoint.status) == WebhookEndpoint.STATUS_DISABLED
        if (
            stays_disabled
            and endpoint.disabled_reason == WebhookEndpoint.DISABLED_REASON_FAILING
            and attrs.get('disabled_detail', endpoint.disabled_detail) != endpoint.disabled_detail
        ):
            raise serializers.ValidationError({
                'disabled_detail': "The detail of an endpoint disabled after repeated failures can't be edited.",
            })
        return attrs


class WebhookDeliveryAttemptSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebhookDeliveryAttempt
        fields = [
            'id', 'attempt_number', 'url', 'sent_at', 'duration_ms', 'response_status', 'error', 'response_body',
        ]
        read_only_fields = fields


class WebhookDeliveryEndpointSerializer(serializers.ModelSerializer):
    """The endpoint as the delivery log names it, even after it was deleted."""

    deleted = serializers.SerializerMethodField()

    class Meta:
        model = WebhookEndpoint
        fields = ['id', 'description', 'url', 'deleted']
        read_only_fields = fields

    def get_deleted(self, endpoint):
        return endpoint.deleted_at is not None


class WebhookDeliverySerializer(serializers.ModelSerializer):
    """A delivery in the log, with its attempts. The payload is left out (D7)."""

    endpoint = WebhookDeliveryEndpointSerializer(read_only=True)
    attempts = WebhookDeliveryAttemptSerializer(many=True, read_only=True)

    class Meta:
        model = WebhookDelivery
        fields = [
            'id', 'endpoint', 'event_id', 'event_type', 'status', 'attempt_count', 'created_at', 'completed_at',
            'attempts',
        ]
        read_only_fields = fields
