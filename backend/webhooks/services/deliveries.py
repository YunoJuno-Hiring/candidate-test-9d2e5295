"""Every delivery transition goes through these functions (D2).

This is the only module that touches the queue table, so the D2 invariant
holds in one place: a WebhookDeliveryQueue row exists exactly when its
delivery is pending. Each transition writes the delivery and its queue entry
in the same transaction.

The worker's transitions are here too: claiming a due delivery, and recording
an attempt with its outcome (success, retry, give up) (D3, D4).
"""
import datetime
import random
import uuid

from django.db import transaction
from django.utils import timezone

from ..events import ENDPOINT_EVENT_TYPES, EVENT_TYPES, WEBHOOK_TEST
from ..models import WebhookDelivery, WebhookDeliveryAttempt, WebhookDeliveryQueue, WebhookEndpoint

TEST_EVENT_DATA = {'message': 'Test event from YunoJuno'}

# How long a claimed delivery is the worker's before it is due again, in case
# the worker died mid-send. Comfortably more than the sender's timeouts (D4).
CLAIM_LEASE = datetime.timedelta(seconds=60)

# D3: at most 8 attempts, each after a fixed delay (attempt 1 is due at once),
# with ±20% jitter so retries from one outage don't arrive together.
MAX_ATTEMPTS = 8
RETRY_DELAYS = {
    2: datetime.timedelta(seconds=30),
    3: datetime.timedelta(minutes=2),
    4: datetime.timedelta(minutes=10),
    5: datetime.timedelta(hours=1),
    6: datetime.timedelta(hours=3),
    7: datetime.timedelta(hours=6),
    8: datetime.timedelta(hours=12),
}
RETRY_JITTER = 0.2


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


def claim_due_delivery(now=None):
    """Claim the earliest due delivery for one attempt, or return None (D4).

    The queue entry is locked with SKIP LOCKED, so workers running at once never
    claim the same delivery, and leased by moving `next_attempt_at` forward: if
    the worker dies before recording, the delivery falls due again. The
    transaction commits before anything is sent. The delivery comes back with
    its endpoint freshly loaded, so the request uses the current URL (D2).
    """
    now = now or timezone.now()
    with transaction.atomic():
        entry = (
            WebhookDeliveryQueue.objects.select_for_update(skip_locked=True)
            .filter(next_attempt_at__lte=now)
            .order_by('next_attempt_at')
            .first()
        )
        if entry is None:
            return None
        entry.next_attempt_at = now + CLAIM_LEASE
        entry.save(update_fields=['next_attempt_at'])
    return WebhookDelivery.objects.select_related('endpoint').get(pk=entry.delivery_id)


def record_attempt(delivery, attempt_number, result, now=None, rng=None):
    """Record one attempt (a sender.SendResult) and apply its outcome (D3).

    The attempt row is always written: the request happened. Then, if the
    delivery is still pending: success finishes it; a test event gets no
    retry; 410 Gone or the last attempt fails it and applies the auto-disable
    rule; anything else schedules the next attempt, with jitter from `rng`
    (anything with `uniform(a, b)`; the `random` module by default).
    """
    now = now or timezone.now()
    with transaction.atomic():
        # The endpoint first, then the delivery: the order emit_event and
        # disable_endpoint lock in, so the worker and an admin can't deadlock.
        endpoint = WebhookEndpoint.all_objects.select_for_update().get(pk=delivery.endpoint_id)
        delivery = WebhookDelivery.objects.select_for_update().get(pk=delivery.pk)
        delivery.endpoint = endpoint
        if delivery.attempt_count != attempt_number - 1:
            # Stale: this worker's lease ran out mid-send, and another worker
            # has already recorded this attempt.
            return delivery

        WebhookDeliveryAttempt.objects.create(
            delivery=delivery,
            attempt_number=attempt_number,
            url=result.url,
            sent_at=result.sent_at,
            duration_ms=result.duration_ms,
            response_status=result.response_status,
            error=result.error,
            response_body=result.response_body,
        )
        delivery.attempt_count = attempt_number
        delivery.save(update_fields=['attempt_count'])

        if delivery.status != WebhookDelivery.STATUS_PENDING:
            # Cancelled mid-send: the endpoint was disabled or deleted (D3).
            return delivery
        if result.succeeded:
            _finish(delivery, WebhookDelivery.STATUS_SUCCEEDED, now)
        elif delivery.event_type == WEBHOOK_TEST:
            # A test event gets one attempt and never counts towards auto-disable.
            _finish(delivery, WebhookDelivery.STATUS_FAILED, now)
        elif result.gone or attempt_number >= MAX_ATTEMPTS:
            _finish(delivery, WebhookDelivery.STATUS_FAILED, now)
            _apply_auto_disable(endpoint, delivery, attempt_number, result, now)
        else:
            factor = (rng or random).uniform(1 - RETRY_JITTER, 1 + RETRY_JITTER)
            next_attempt_at = now + RETRY_DELAYS[attempt_number + 1] * factor
            WebhookDeliveryQueue.objects.filter(delivery=delivery).update(next_attempt_at=next_attempt_at)
    return delivery


def _finish(delivery, status, now):
    delivery.status = status
    delivery.completed_at = now
    delivery.save(update_fields=['status', 'completed_at'])
    WebhookDeliveryQueue.objects.filter(delivery=delivery).delete()


def _apply_auto_disable(endpoint, delivery, attempt_number, result, now):
    """Disable the endpoint if nothing has reached it since this delivery was
    created (D3). Test deliveries don't count either way."""
    succeeded_since = (
        WebhookDelivery.objects.filter(
            endpoint=endpoint,
            status=WebhookDelivery.STATUS_SUCCEEDED,
            completed_at__gte=delivery.created_at,
        )
        .exclude(event_type=WEBHOOK_TEST)
        .exists()
    )
    if succeeded_since:
        return
    # endpoints.py imports this module, so import it here.
    from .endpoints import disable_endpoint

    disable_endpoint(
        endpoint,
        WebhookEndpoint.DISABLED_REASON_FAILING,
        detail=_disabled_detail(delivery, attempt_number, result, now),
        now=now,
    )


def _disabled_detail(delivery, attempt_number, result, now):
    """The sentence an admin sees on an auto-disabled endpoint (D1, D3), cut to
    fit the field: a redirect's Location or an exception's text can be long."""
    attempts = f"{attempt_number} attempt{'' if attempt_number == 1 else 's'}"
    if result.gone:
        detail = f'Gave up after {attempts}: the receiver responded {result.error}'
    else:
        last = 'last response' if result.response_status is not None else 'last error'
        detail = f'Gave up after {attempts} over {_describe_duration(now - delivery.created_at)}; {last}: {result.error}'
    limit = WebhookEndpoint._meta.get_field('disabled_detail').max_length
    if len(detail) > limit:
        detail = detail[:limit - 1] + '…'
    return detail


def _describe_duration(duration):
    """Whole hours, else minutes, else seconds: "22h", "12m", "45s"."""
    seconds = int(duration.total_seconds())
    if seconds >= 3600:
        return f'{seconds // 3600}h'
    if seconds >= 60:
        return f'{seconds // 60}m'
    return f'{seconds}s'
