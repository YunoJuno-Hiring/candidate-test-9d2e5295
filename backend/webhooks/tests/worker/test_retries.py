import datetime

import httpx
import pytest

from webhooks import worker
from webhooks.models import WebhookDelivery, WebhookDeliveryQueue

# D3: the delay before attempts 2 to 8.
SCHEDULE = [
    datetime.timedelta(seconds=30),
    datetime.timedelta(minutes=2),
    datetime.timedelta(minutes=10),
    datetime.timedelta(hours=1),
    datetime.timedelta(hours=3),
    datetime.timedelta(hours=6),
    datetime.timedelta(hours=12),
]


def _next_attempt_at(delivery):
    return WebhookDeliveryQueue.objects.get(delivery=delivery).next_attempt_at


@pytest.mark.django_db
def test_server_error_schedules_retry(pending_delivery, now, receiver, jitter, assert_queue_invariant):
    receiver.respond(503)

    worker.process_due(now=now, transport=receiver.transport, rng=jitter(1.0))

    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_PENDING
    assert pending_delivery.attempt_count == 1
    assert pending_delivery.completed_at is None
    assert _next_attempt_at(pending_delivery) == now + datetime.timedelta(seconds=30)
    attempt = pending_delivery.attempts.get()
    assert attempt.response_status == 503
    assert attempt.error == '503 Service Unavailable'
    assert_queue_invariant()


@pytest.mark.django_db
def test_retry_delays_follow_schedule(pending_delivery, now, receiver, jitter, assert_queue_invariant):
    receiver.respond(500)
    at = now
    for attempt_number, delay in enumerate(SCHEDULE, start=1):
        assert worker.process_due(now=at, transport=receiver.transport, rng=jitter(1.0)) == 1
        assert _next_attempt_at(pending_delivery) == at + delay, f'after attempt {attempt_number}'
        assert_queue_invariant()
        at += delay
    pending_delivery.refresh_from_db()
    assert pending_delivery.attempt_count == 7


@pytest.mark.django_db
@pytest.mark.parametrize('factor, delay', [(0.8, 24), (1.2, 36)])
def test_retry_delay_jitter_bounds(pending_delivery, now, receiver, jitter, factor, delay):
    receiver.respond(503)

    worker.process_due(now=now, transport=receiver.transport, rng=jitter(factor))

    assert _next_attempt_at(pending_delivery) == now + datetime.timedelta(seconds=delay)


@pytest.mark.django_db
def test_default_jitter_stays_within_20_percent(pending_delivery, now, receiver):
    receiver.respond(503)

    worker.process_due(now=now, transport=receiver.transport)

    delay = _next_attempt_at(pending_delivery) - now
    assert datetime.timedelta(seconds=24) <= delay <= datetime.timedelta(seconds=36)


@pytest.mark.django_db
@pytest.mark.parametrize('error_class, message, expected', [
    (httpx.ReadTimeout, 'timed out', 'Timed out after 10s'),
    (httpx.ConnectError, 'Connection refused', 'Connection failed: Connection refused'),
])
def test_timeout_and_connection_error_are_retried(
    pending_delivery, now, receiver, jitter, assert_queue_invariant, error_class, message, expected
):
    receiver.fail(error_class, message)

    worker.process_due(now=now, transport=receiver.transport, rng=jitter(1.0))

    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_PENDING
    attempt = pending_delivery.attempts.get()
    assert attempt.response_status is None
    assert attempt.error == expected
    assert _next_attempt_at(pending_delivery) == now + datetime.timedelta(seconds=30)
    assert_queue_invariant()


@pytest.mark.django_db
def test_redirect_is_retried(pending_delivery, now, receiver, jitter, assert_queue_invariant):
    receiver.respond(302, headers={'Location': 'https://elsewhere.example.com/'})

    worker.process_due(now=now, transport=receiver.transport, rng=jitter(1.0))

    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_PENDING
    assert pending_delivery.attempts.get().response_status == 302
    assert len(receiver.requests) == 1
    assert_queue_invariant()


@pytest.mark.django_db
def test_gives_up_after_eighth_attempt(pending_delivery, now, receiver, run_attempts, assert_queue_invariant):
    receiver.respond(503)

    last = run_attempts(pending_delivery, 9, now)

    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_FAILED
    assert pending_delivery.attempt_count == 8
    assert pending_delivery.attempts.count() == 8
    assert pending_delivery.completed_at == last
    assert last == now + sum(SCHEDULE, datetime.timedelta())
    assert len(receiver.requests) == 8
    assert_queue_invariant()


@pytest.mark.django_db
def test_gone_fails_at_once(pending_delivery, now, receiver, jitter, assert_queue_invariant):
    receiver.respond(410)

    worker.process_due(now=now, transport=receiver.transport, rng=jitter(1.0))

    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_FAILED
    assert pending_delivery.attempt_count == 1
    assert pending_delivery.completed_at == now
    assert_queue_invariant()
