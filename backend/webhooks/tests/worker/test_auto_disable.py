import datetime

import httpx
import pytest

from webhooks import services, worker
from webhooks.events import TIMESHEET_SUBMITTED
from webhooks.models import WebhookDelivery, WebhookEndpoint


def _process(at, receiver, jitter):
    return worker.process_due(now=at, transport=receiver.transport, rng=jitter(1.0))


@pytest.mark.django_db
def test_final_failure_disables_endpoint(
    pending_delivery, endpoint, now, receiver, run_attempts, assert_queue_invariant
):
    receiver.respond(503)

    last = run_attempts(pending_delivery, 8, now)

    endpoint.refresh_from_db()
    assert endpoint.status == WebhookEndpoint.STATUS_DISABLED
    assert endpoint.disabled_reason == WebhookEndpoint.DISABLED_REASON_FAILING
    assert endpoint.status_changed_at == last
    assert endpoint.disabled_detail == (
        'Gave up after 8 attempts over 22h; last response: 503 Service Unavailable'
    )
    assert_queue_invariant()


@pytest.mark.django_db
def test_final_failure_with_no_response_detail(pending_delivery, endpoint, now, receiver, run_attempts):
    receiver.fail(httpx.ReadTimeout, 'timed out')

    run_attempts(pending_delivery, 8, now)

    endpoint.refresh_from_db()
    assert endpoint.disabled_detail == 'Gave up after 8 attempts over 22h; last error: Timed out after 10s'


@pytest.mark.django_db
def test_gone_disables_endpoint(pending_delivery, endpoint, now, receiver, jitter, assert_queue_invariant):
    receiver.respond(410)

    _process(now, receiver, jitter)

    endpoint.refresh_from_db()
    assert endpoint.status == WebhookEndpoint.STATUS_DISABLED
    assert endpoint.disabled_reason == WebhookEndpoint.DISABLED_REASON_FAILING
    assert endpoint.disabled_detail == 'Gave up after 1 attempt: the receiver responded 410 Gone'
    assert_queue_invariant()


@pytest.mark.django_db
def test_success_since_prevents_disable(
    pending_delivery, endpoint, now, receiver, jitter, run_attempts, assert_queue_invariant
):
    receiver.respond(503)
    seventh = run_attempts(pending_delivery, 7, now)
    # A newer event reaches the receiver while the old one is still retrying.
    newer_at = seventh + datetime.timedelta(hours=1)
    [newer] = services.emit_event(endpoint.company, TIMESHEET_SUBMITTED, {}, now=newer_at)
    receiver.respond(200)
    assert _process(newer_at, receiver, jitter) == 1
    receiver.respond(503)

    _process(seventh + datetime.timedelta(hours=12), receiver, jitter)

    pending_delivery.refresh_from_db()
    newer.refresh_from_db()
    endpoint.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_FAILED
    assert newer.status == WebhookDelivery.STATUS_SUCCEEDED
    assert endpoint.status == WebhookEndpoint.STATUS_ACTIVE
    assert endpoint.disabled_reason is None
    assert_queue_invariant()


@pytest.mark.django_db
def test_success_before_delivery_created_does_not_prevent_disable(
    pending_delivery, endpoint, now, receiver, jitter
):
    earlier_at = now - datetime.timedelta(hours=1)
    [earlier] = services.emit_event(endpoint.company, TIMESHEET_SUBMITTED, {}, now=earlier_at)
    receiver.respond(200)
    assert _process(earlier_at, receiver, jitter) == 1
    receiver.respond(410)

    _process(now, receiver, jitter)

    earlier.refresh_from_db()
    endpoint.refresh_from_db()
    assert earlier.status == WebhookDelivery.STATUS_SUCCEEDED
    assert endpoint.status == WebhookEndpoint.STATUS_DISABLED


@pytest.mark.django_db
def test_successful_test_event_does_not_prevent_disable(pending_delivery, endpoint, now, receiver, jitter):
    receiver.respond(503)
    _process(now, receiver, jitter)
    test_at = now + datetime.timedelta(seconds=10)
    test_delivery = services.send_test_event(endpoint, now=test_at)
    receiver.respond(200)
    assert _process(test_at, receiver, jitter) == 1
    receiver.respond(410)

    _process(now + datetime.timedelta(seconds=30), receiver, jitter)

    test_delivery.refresh_from_db()
    endpoint.refresh_from_db()
    assert test_delivery.status == WebhookDelivery.STATUS_SUCCEEDED
    assert endpoint.status == WebhookEndpoint.STATUS_DISABLED


@pytest.mark.django_db
def test_disable_cancels_other_pending_deliveries(
    pending_delivery, endpoint, now, receiver, jitter, assert_queue_invariant
):
    [other] = services.emit_event(
        endpoint.company, TIMESHEET_SUBMITTED, {}, now=now + datetime.timedelta(minutes=5)
    )
    receiver.respond(410)

    assert _process(now, receiver, jitter) == 1

    other.refresh_from_db()
    assert other.status == WebhookDelivery.STATUS_CANCELLED
    assert other.completed_at == now
    assert_queue_invariant()


@pytest.mark.django_db
def test_long_detail_truncated(pending_delivery, endpoint, now, receiver, run_attempts):
    location = 'https://elsewhere.example.com/' + 'x' * 370
    receiver.respond(302, headers={'Location': location})

    run_attempts(pending_delivery, 8, now)

    endpoint.refresh_from_db()
    assert endpoint.status == WebhookEndpoint.STATUS_DISABLED
    assert len(endpoint.disabled_detail) == 255
    assert endpoint.disabled_detail.startswith('Gave up after 8 attempts over 22h; last response: 302 Found')
    assert endpoint.disabled_detail.endswith('…')
    last_attempt = pending_delivery.attempts.get(attempt_number=8)
    assert last_attempt.error == f'302 Found: redirect to {location} not followed'
