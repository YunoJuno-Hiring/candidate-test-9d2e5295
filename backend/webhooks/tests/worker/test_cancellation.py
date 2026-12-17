import httpx
import pytest

from webhooks import services, worker
from webhooks.models import WebhookDelivery, WebhookEndpoint


def _receiver_that(action):
    """A transport whose receiver runs `action` while the request is in flight,
    as an admin's disable or delete would land mid-send (D4)."""

    def handle(request):
        action()
        return httpx.Response(200)

    return httpx.MockTransport(handle)


@pytest.mark.django_db
def test_disabled_mid_send_records_attempt_only(pending_delivery, endpoint, now, jitter, assert_queue_invariant):
    transport = _receiver_that(
        lambda: services.disable_endpoint(endpoint, WebhookEndpoint.DISABLED_REASON_MANUAL, now=now)
    )

    assert worker.process_due(now=now, transport=transport, rng=jitter(1.0)) == 1

    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_CANCELLED
    assert pending_delivery.attempt_count == 1
    assert pending_delivery.attempts.get().response_status == 200
    assert_queue_invariant()


@pytest.mark.django_db
def test_deleted_mid_send_records_attempt_only(pending_delivery, endpoint, now, jitter, assert_queue_invariant):
    transport = _receiver_that(lambda: services.delete_endpoint(endpoint, now=now))

    assert worker.process_due(now=now, transport=transport, rng=jitter(1.0)) == 1

    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_CANCELLED
    assert pending_delivery.attempt_count == 1
    assert pending_delivery.attempts.count() == 1
    assert_queue_invariant()
