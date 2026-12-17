from django.contrib import admin

from .models import WebhookDelivery, WebhookDeliveryAttempt, WebhookDeliveryQueue, WebhookEndpoint


@admin.register(WebhookEndpoint)
class WebhookEndpointAdmin(admin.ModelAdmin):
    list_display = ('description', 'url', 'company', 'event_type', 'status', 'deleted_at', 'created_at')
    list_filter = ('status', 'event_type')
    ordering = ('-created_at',)
    # Status changes and deletes go through webhooks.services, which keeps
    # pending deliveries consistent, so the admin only shows them.
    readonly_fields = (
        'id', 'secret', 'status', 'status_changed_at', 'disabled_reason', 'disabled_detail',
        'deleted_at', 'created_at', 'updated_at',
    )

    def get_queryset(self, request):
        # Include soft-deleted endpoints; ordering is applied by the changelist.
        return WebhookEndpoint.all_objects.all()

    def get_readonly_fields(self, request, obj=None):
        # The event type is fixed after creation (D8).
        if obj is not None:
            return self.readonly_fields + ('event_type',)
        return self.readonly_fields

    def has_delete_permission(self, request, obj=None):
        # A hard delete would take the delivery history with it (D1).
        return False


class ViewOnlyAdminMixin:
    """Delivery state changes only through webhooks.services, which keeps the
    delivery and its queue entry consistent (D2), so the admin only shows it."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class WebhookDeliveryAttemptInline(ViewOnlyAdminMixin, admin.TabularInline):
    model = WebhookDeliveryAttempt
    fields = ('attempt_number', 'sent_at', 'url', 'response_status', 'error', 'response_body', 'duration_ms')
    ordering = ('attempt_number',)


@admin.register(WebhookDelivery)
class WebhookDeliveryAdmin(ViewOnlyAdminMixin, admin.ModelAdmin):
    list_display = ('created_at', 'event_type', 'endpoint', 'status', 'attempt_count', 'completed_at')
    list_filter = ('status', 'event_type')
    list_select_related = ('endpoint',)
    ordering = ('-created_at',)
    inlines = [WebhookDeliveryAttemptInline]


@admin.register(WebhookDeliveryQueue)
class WebhookDeliveryQueueAdmin(ViewOnlyAdminMixin, admin.ModelAdmin):
    list_display = ('delivery', 'next_attempt_at')
    list_select_related = ('delivery',)
    ordering = ('next_attempt_at',)
