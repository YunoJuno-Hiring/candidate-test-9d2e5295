import pytest

from webhooks import services, worker
from webhooks.events import WEBHOOK_TEST
from webhooks.models import WebhookDelivery, WebhookEndpoint


@pytest.mark.django_db
def test_test_event_success(endpoint, now, receiver, jitter, assert_queue_invariant):
    delivery = services.send_test_event(endpoint, now=now)

    assert worker.process_due(now=now, transport=receiver.transport, rng=jitter(1.0)) == 1

    delivery.refresh_from_db()
    assert delivery.status == WebhookDelivery.STATUS_SUCCEEDED
    assert receiver.requests[0].headers['Webhook-Event'] == WEBHOOK_TEST
    assert_queue_invariant()


@pytest.mark.django_db
def test_failed_test_event_is_not_retried(endpoint, now, receiver, jitter, assert_queue_invariant):
    delivery = services.send_test_event(endpoint, now=now)
    receiver.respond(503)

    worker.process_due(now=now, transport=receiver.transport, rng=jitter(1.0))

    delivery.refresh_from_db()
    endpoint.refresh_from_db()
    assert delivery.status == WebhookDelivery.STATUS_FAILED
    assert delivery.attempt_count == 1
    assert delivery.completed_at == now
    # One attempt, and it never counts towards auto-disable (D3).
    assert endpoint.status == WebhookEndpoint.STATUS_ACTIVE
    assert_queue_invariant()


@pytest.mark.django_db
def test_test_event_sent_to_disabled_endpoint(disabled_endpoint, now, receiver, jitter, assert_queue_invariant):
    delivery = services.send_test_event(disabled_endpoint, now=now)

    worker.process_due(now=now, transport=receiver.transport, rng=jitter(1.0))

    delivery.refresh_from_db()
    disabled_endpoint.refresh_from_db()
    assert delivery.status == WebhookDelivery.STATUS_SUCCEEDED
    assert str(receiver.requests[0].url) == 'https://example.com/paused'
    assert disabled_endpoint.status == WebhookEndpoint.STATUS_DISABLED
    assert disabled_endpoint.disabled_reason == WebhookEndpoint.DISABLED_REASON_MANUAL
    assert disabled_endpoint.disabled_detail == 'Paused during migration'
    assert_queue_invariant()
