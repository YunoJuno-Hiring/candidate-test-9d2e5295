import datetime

import pytest

from webhooks import services
from webhooks.models import WebhookDelivery, WebhookDeliveryAttempt, WebhookDeliveryQueue
from webhooks.sender import SendResult


@pytest.mark.django_db
def test_writes_attempt_from_result(pending_delivery, now, jitter, assert_queue_invariant):
    result = SendResult(
        url='http://localhost:8027/hook',
        sent_at=now,
        duration_ms=42,
        response_status=500,
        response_body='{"error": "boom"}',
        error='500 Internal Server Error',
    )

    services.record_attempt(pending_delivery, 1, result, now=now, rng=jitter(1.0))

    attempt = WebhookDeliveryAttempt.objects.get(delivery=pending_delivery)
    assert attempt.attempt_number == 1
    assert attempt.url == 'http://localhost:8027/hook'
    assert attempt.sent_at == now
    assert attempt.duration_ms == 42
    assert attempt.response_status == 500
    assert attempt.response_body == '{"error": "boom"}'
    assert attempt.error == '500 Internal Server Error'
    pending_delivery.refresh_from_db()
    assert pending_delivery.attempt_count == 1
    assert_queue_invariant()


@pytest.mark.django_db
def test_stale_record_writes_nothing(pending_delivery, now, jitter, assert_queue_invariant):
    # Another worker claimed the delivery after this one's lease ran out, and
    # recorded attempt 1 first.
    WebhookDelivery.objects.filter(pk=pending_delivery.pk).update(attempt_count=1)
    due = now + datetime.timedelta(seconds=30)
    WebhookDeliveryQueue.objects.filter(delivery=pending_delivery).update(next_attempt_at=due)
    result = SendResult(url='http://localhost:8027/hook', sent_at=now, duration_ms=5, response_status=200)

    services.record_attempt(pending_delivery, 1, result, now=now, rng=jitter(1.0))

    assert not WebhookDeliveryAttempt.objects.exists()
    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_PENDING
    assert pending_delivery.attempt_count == 1
    assert WebhookDeliveryQueue.objects.get(delivery=pending_delivery).next_attempt_at == due
    assert_queue_invariant()
