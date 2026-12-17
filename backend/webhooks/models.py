import base64
import secrets
import uuid

from django.contrib.auth.models import User
from django.core.validators import URLValidator
from django.db import models
from django.utils import timezone

from accounts.models import Company

from .events import ENDPOINT_EVENT_TYPE_CHOICES, EVENT_TYPE_CHOICES


# Only http and https: Django's URLValidator also allows ftp and ftps (D1).
http_url_validator = URLValidator(schemes=['http', 'https'])


def generate_secret():
    """A signing secret in the Standard Webhooks format: whsec_ + base64 of 32 random bytes."""
    return 'whsec_' + base64.b64encode(secrets.token_bytes(32)).decode()


class WebhookEndpointManager(models.Manager):
    """Hides soft-deleted endpoints."""

    def get_queryset(self):
        return super().get_queryset().filter(deleted_at__isnull=True)


class WebhookEndpoint(models.Model):
    STATUS_ACTIVE = 'active'
    STATUS_DISABLED = 'disabled'
    STATUS_CHOICES = [
        (STATUS_ACTIVE, 'Active'),
        (STATUS_DISABLED, 'Disabled'),
    ]

    DISABLED_REASON_MANUAL = 'manual'
    DISABLED_REASON_FAILING = 'failing'
    DISABLED_REASON_CHOICES = [
        (DISABLED_REASON_MANUAL, 'Manual'),
        (DISABLED_REASON_FAILING, 'Failing'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='webhook_endpoints')
    event_type = models.CharField(max_length=64, choices=ENDPOINT_EVENT_TYPE_CHOICES)
    created_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name='created_webhook_endpoints'
    )
    url = models.URLField(max_length=2048, validators=[http_url_validator])
    description = models.CharField(max_length=255, blank=True)
    secret = models.CharField(max_length=100, default=generate_secret, editable=False)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    status_changed_at = models.DateTimeField(default=timezone.now)
    disabled_reason = models.CharField(max_length=10, choices=DISABLED_REASON_CHOICES, null=True, blank=True)
    disabled_detail = models.CharField(max_length=255, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # The first manager is the default: deleted endpoints are hidden everywhere
    # unless all_objects is asked for (the admin, a future purge).
    objects = WebhookEndpointManager()
    all_objects = models.Manager()

    class Meta:
        indexes = [models.Index(fields=['company', 'event_type'])]

    def __str__(self):
        return f'{self.description or self.url} ({self.event_type}, {self.status})'


class WebhookDelivery(models.Model):
    """The permanent record of one event sent to one endpoint (D2).

    Holds the payload, status and outcome, never the scheduling: that lives in
    WebhookDeliveryQueue. Status changes go through webhooks.services.
    """

    STATUS_PENDING = 'pending'
    STATUS_SUCCEEDED = 'succeeded'
    STATUS_FAILED = 'failed'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_SUCCEEDED, 'Succeeded'),
        (STATUS_FAILED, 'Failed'),
        (STATUS_CANCELLED, 'Cancelled'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    endpoint = models.ForeignKey(WebhookEndpoint, on_delete=models.CASCADE, related_name='deliveries')
    # The receivers' dedupe key: the same on every retry and for every endpoint.
    event_id = models.UUIDField()
    event_type = models.CharField(max_length=64, choices=EVENT_TYPE_CHOICES)
    payload = models.JSONField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    attempt_count = models.PositiveIntegerField(default=0)
    # Not auto_now_add, so the service can record the event's own time.
    created_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['endpoint', 'event_id'], name='webhooks_delivery_unique_event_per_endpoint'
            ),
        ]
        indexes = [models.Index(fields=['endpoint', 'created_at'])]
        verbose_name_plural = 'webhook deliveries'

    def __str__(self):
        return f'{self.event_type} to {self.endpoint_id} ({self.status})'


class WebhookDeliveryQueue(models.Model):
    """The worker's to-do list (D2). A row exists exactly while its delivery is
    pending; only webhooks.services.deliveries writes to this table."""

    delivery = models.OneToOneField(
        WebhookDelivery, on_delete=models.CASCADE, primary_key=True, related_name='queue_entry'
    )
    # When the delivery is next due; also the worker's lease (D4).
    next_attempt_at = models.DateTimeField(db_index=True)

    class Meta:
        verbose_name = 'webhook delivery queue entry'
        verbose_name_plural = 'webhook delivery queue'

    def __str__(self):
        return f'{self.delivery_id} due {self.next_attempt_at:%Y-%m-%d %H:%M:%S}'


class WebhookDeliveryAttempt(models.Model):
    """One HTTP request made for a delivery, written once and never changed (D2)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    delivery = models.ForeignKey(WebhookDelivery, on_delete=models.CASCADE, related_name='attempts')
    attempt_number = models.PositiveIntegerField()
    # The endpoint's URL at the time of this attempt.
    url = models.TextField()
    sent_at = models.DateTimeField()
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    # Null when there was no HTTP response (timeout, refused connection, DNS failure).
    response_status = models.PositiveSmallIntegerField(null=True, blank=True)
    error = models.TextField(blank=True)
    # The first ~1 KB only.
    response_body = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['delivery', 'attempt_number'], name='webhooks_attempt_unique_number_per_delivery'
            ),
        ]

    def __str__(self):
        return f'{self.delivery_id} attempt {self.attempt_number}'
