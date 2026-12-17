import pytest

from webhooks import services
from webhooks.events import WEBHOOK_TEST
from webhooks.models import WebhookDelivery, WebhookDeliveryQueue


@pytest.mark.django_db
def test_queues_a_test_delivery(endpoint, now, assert_queue_invariant):
    delivery = services.send_test_event(endpoint, now=now)

    delivery.refresh_from_db()
    assert delivery.endpoint_id == endpoint.pk
    assert delivery.event_type == WEBHOOK_TEST
    assert delivery.status == WebhookDelivery.STATUS_PENDING
    assert delivery.attempt_count == 0
    assert delivery.created_at == now
    assert delivery.payload == {
        'id': str(delivery.event_id),
        'type': 'webhook.test',
        'version': 1,
        'created_at': '2026-12-16T09:30:00Z',
        'company_id': endpoint.company_id,
        'data': {'message': 'Test event from YunoJuno'},
    }
    assert delivery.queue_entry.next_attempt_at == now
    assert_queue_invariant()


@pytest.mark.django_db
def test_allowed_on_a_disabled_endpoint(disabled_endpoint, now, assert_queue_invariant):
    # An admin can check a fix before re-enabling (D3).
    delivery = services.send_test_event(disabled_endpoint, now=now)

    assert delivery.status == WebhookDelivery.STATUS_PENDING
    assert_queue_invariant()


@pytest.mark.django_db
def test_rejects_a_deleted_endpoint(endpoint, now):
    services.delete_endpoint(endpoint, now=now)

    with pytest.raises(ValueError):
        services.send_test_event(endpoint, now=now)
    assert not WebhookDelivery.objects.exists()
    assert not WebhookDeliveryQueue.objects.exists()


@pytest.mark.django_db
def test_each_test_has_a_new_event_id(endpoint, now):
    first = services.send_test_event(endpoint, now=now)
    second = services.send_test_event(endpoint, now=now)

    assert first.event_id != second.event_id
