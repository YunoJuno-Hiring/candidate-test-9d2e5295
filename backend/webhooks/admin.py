from django.contrib import admin

from .models import WebhookEndpoint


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
