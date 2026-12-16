"""Every delivery transition goes through these functions (D2).

This is the only module that touches the queue table, so the D2 invariant
holds in one place: a WebhookDeliveryQueue row exists exactly when its
delivery is pending. Each transition writes the delivery and its queue entry
in the same transaction.

The worker's transitions (success, retry, give up) arrive with the worker in
change 07.
"""
import datetime
import uuid

from django.db import transaction
from django.utils import timezone

from ..events import ENDPOINT_EVENT_TYPES, EVENT_TYPES, WEBHOOK_TEST
from ..models import WebhookDelivery, WebhookDeliveryQueue, WebhookEndpoint

TEST_EVENT_DATA = {'message': 'Test event from YunoJuno'}


def _build_payload(event_id, event_type, company_id, data, now):
    """The versioned envelope every receiver gets (D5)."""
    return {
        'id': str(event_id),
        'type': event_type,
        'version': EVENT_TYPES[event_type],
        'created_at': now.astimezone(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'company_id': company_id,
        'data': data,
    }


def _queue_delivery(endpoint, event_id, event_type, payload, now):
    delivery = WebhookDelivery.objects.create(
        endpoint=endpoint,
        event_id=event_id,
        event_type=event_type,
        payload=payload,
        created_at=now,
    )
    WebhookDeliveryQueue.objects.create(delivery=delivery, next_attempt_at=now)
    return delivery


def emit_event(company, event_type, data, now=None):
    """Record an event for each of the company's active endpoints for its type.

    Call it inside the transaction that makes the change the event reports, so
    the event is recorded if and only if the change is (the outbox). Returns the
    deliveries created; with no matching endpoints it writes nothing.
    """
    if event_type not in ENDPOINT_EVENT_TYPES:
        raise ValueError(f'Not an event type endpoints receive: {event_type!r}')
    now = now or timezone.now()
    with transaction.atomic():
        # Locking the endpoints serialises this with a concurrent disable or
        # delete, so neither can leave a pending delivery behind for a
        # disabled endpoint (D3).
        endpoints = list(
            WebhookEndpoint.objects.select_for_update()
            .filter(company=company, event_type=event_type, status=WebhookEndpoint.STATUS_ACTIVE)
            .order_by('created_at')
        )
        if not endpoints:
            return []
        event_id = uuid.uuid4()
        payload = _build_payload(event_id, event_type, company.pk, data, now)
        return [_queue_delivery(endpoint, event_id, event_type, payload, now) for endpoint in endpoints]


def send_test_event(endpoint, now=None):
    """Queue a webhook.test delivery to one endpoint, even a disabled one (D3, D7)."""
    now = now or timezone.now()
    with transaction.atomic():
        endpoint = WebhookEndpoint.all_objects.select_for_update().get(pk=endpoint.pk)
        if endpoint.deleted_at is not None:
            raise ValueError('Cannot send a test event to a deleted endpoint.')
        event_id = uuid.uuid4()
        payload = _build_payload(event_id, WEBHOOK_TEST, endpoint.company_id, TEST_EVENT_DATA, now)
        return _queue_delivery(endpoint, event_id, WEBHOOK_TEST, payload, now)


def cancel_pending_deliveries(endpoint, now=None):
    """Cancel the endpoint's pending deliveries, when it is disabled or deleted (D3).

    Runs inside the caller's transaction, with the endpoint row locked. Returns
    how many were cancelled.
    """
    now = now or timezone.now()
    with transaction.atomic():
        pending = WebhookDelivery.objects.filter(endpoint=endpoint, status=WebhookDelivery.STATUS_PENDING)
        WebhookDeliveryQueue.objects.filter(delivery__in=pending).delete()
        return pending.update(status=WebhookDelivery.STATUS_CANCELLED, completed_at=now)
