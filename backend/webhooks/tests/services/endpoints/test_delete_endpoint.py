import pytest

from webhooks import services
from webhooks.models import WebhookDelivery, WebhookEndpoint


@pytest.mark.django_db
def test_sets_deleted_at_and_hides_endpoint(endpoint, now):
    services.delete_endpoint(endpoint, now=now)
    assert not WebhookEndpoint.objects.filter(pk=endpoint.pk).exists()
    stored = WebhookEndpoint.all_objects.get(pk=endpoint.pk)
    assert stored.deleted_at == now
    assert stored.status == WebhookEndpoint.STATUS_ACTIVE


@pytest.mark.django_db
def test_deleting_cancels_pending_deliveries(
    endpoint, pending_delivery, disabled_endpoint, now, assert_queue_invariant
):
    # A test queued on a disabled endpoint is pending too, until the endpoint is deleted.
    test_delivery = services.send_test_event(disabled_endpoint, now=now)
    services.delete_endpoint(endpoint, now=now)
    services.delete_endpoint(disabled_endpoint, now=now)
    for delivery in (pending_delivery, test_delivery):
        delivery.refresh_from_db()
        assert delivery.status == WebhookDelivery.STATUS_CANCELLED
        assert delivery.completed_at == now
    assert_queue_invariant()
