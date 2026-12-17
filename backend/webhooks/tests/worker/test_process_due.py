import datetime

import pytest

from webhooks import services, worker
from webhooks.events import TIMESHEET_SUBMITTED
from webhooks.models import WebhookDelivery, WebhookDeliveryQueue, WebhookEndpoint


@pytest.mark.django_db
def test_success_finishes_delivery(pending_delivery, now, receiver, jitter, assert_queue_invariant):
    receiver.respond(200, b'ok')

    assert worker.process_due(now=now, transport=receiver.transport, rng=jitter(1.0)) == 1

    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_SUCCEEDED
    assert pending_delivery.completed_at == now
    assert pending_delivery.attempt_count == 1
    [attempt] = pending_delivery.attempts.all()
    assert attempt.attempt_number == 1
    assert attempt.response_status == 200
    assert attempt.response_body == 'ok'
    assert attempt.error == ''
    assert attempt.sent_at == now
    assert len(receiver.requests) == 1
    assert_queue_invariant()


@pytest.mark.django_db
def test_returns_count_and_respects_limit(endpoint, now, receiver, assert_queue_invariant):
    for _ in range(3):
        services.emit_event(endpoint.company, TIMESHEET_SUBMITTED, {}, now=now)

    assert worker.process_due(now=now, limit=2, transport=receiver.transport) == 2

    assert WebhookDelivery.objects.filter(status=WebhookDelivery.STATUS_SUCCEEDED).count() == 2
    assert WebhookDeliveryQueue.objects.filter(next_attempt_at__lte=now).count() == 1
    assert_queue_invariant()


@pytest.mark.django_db
def test_returns_zero_when_nothing_due(endpoint, now, receiver):
    assert worker.process_due(now=now, transport=receiver.transport) == 0
    assert receiver.requests == []


@pytest.mark.django_db
def test_skips_entries_not_yet_due(endpoint, now, receiver, assert_queue_invariant):
    [later] = services.emit_event(
        endpoint.company, TIMESHEET_SUBMITTED, {}, now=now + datetime.timedelta(seconds=1)
    )

    assert worker.process_due(now=now, transport=receiver.transport) == 0

    later.refresh_from_db()
    assert later.status == WebhookDelivery.STATUS_PENDING
    assert receiver.requests == []
    assert_queue_invariant()


@pytest.mark.django_db
def test_sends_signed_request_with_attempt_number(
    pending_delivery, endpoint, now, receiver, jitter, verify_signature
):
    receiver.respond(503)
    worker.process_due(now=now, transport=receiver.transport, rng=jitter(1.0))
    receiver.respond(200)

    worker.process_due(now=now + datetime.timedelta(seconds=30), transport=receiver.transport, rng=jitter(1.0))

    first, second = receiver.requests
    assert first.headers['Webhook-Attempt'] == '1'
    assert second.headers['Webhook-Attempt'] == '2'
    assert second.headers['Webhook-Id'] == str(pending_delivery.event_id)
    assert verify_signature(endpoint.secret, second)
    assert [a.attempt_number for a in pending_delivery.attempts.order_by('attempt_number')] == [1, 2]


@pytest.mark.django_db
def test_sends_to_current_endpoint_url(pending_delivery, now, receiver):
    WebhookEndpoint.objects.filter(pk=pending_delivery.endpoint_id).update(url='https://fixed.example.com/hook')

    worker.process_due(now=now, transport=receiver.transport)

    assert str(receiver.requests[0].url) == 'https://fixed.example.com/hook'
    assert pending_delivery.attempts.get().url == 'https://fixed.example.com/hook'


@pytest.mark.django_db
def test_should_stop_ends_pass_early(endpoint, now, receiver, assert_queue_invariant):
    for _ in range(3):
        services.emit_event(endpoint.company, TIMESHEET_SUBMITTED, {}, now=now)

    def stop_after_first():
        return len(receiver.requests) >= 1

    assert worker.process_due(now=now, transport=receiver.transport, should_stop=stop_after_first) == 1
    assert len(receiver.requests) == 1
    assert_queue_invariant()
