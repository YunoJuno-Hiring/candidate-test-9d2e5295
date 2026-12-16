import datetime

import pytest

from webhooks import services
from webhooks.events import TIMESHEET_SUBMITTED
from webhooks.models import WebhookDelivery, WebhookDeliveryQueue


@pytest.mark.django_db
def test_cancels_pending_deliveries_and_removes_queue_entries(
    endpoint, pending_delivery, now, assert_queue_invariant
):
    test_delivery = services.send_test_event(endpoint, now=now)
    later = now + datetime.timedelta(minutes=5)

    assert services.cancel_pending_deliveries(endpoint, now=later) == 2

    for delivery in (pending_delivery, test_delivery):
        delivery.refresh_from_db()
        assert delivery.status == WebhookDelivery.STATUS_CANCELLED
        assert delivery.completed_at == later
    assert not WebhookDeliveryQueue.objects.exists()
    assert_queue_invariant()


@pytest.mark.django_db
def test_leaves_finished_deliveries_and_other_endpoints_alone(
    endpoint, pending_delivery, meridian_endpoint, now, assert_queue_invariant
):
    [other] = services.emit_event(meridian_endpoint.company, TIMESHEET_SUBMITTED, {}, now=now)
    # Finished as the worker will finish it (change 07): status set, queue entry gone.
    pending_delivery.status = WebhookDelivery.STATUS_SUCCEEDED
    pending_delivery.completed_at = now
    pending_delivery.save()
    WebhookDeliveryQueue.objects.filter(delivery=pending_delivery).delete()

    assert services.cancel_pending_deliveries(endpoint, now=now) == 0

    pending_delivery.refresh_from_db()
    other.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_SUCCEEDED
    assert other.status == WebhookDelivery.STATUS_PENDING
    assert_queue_invariant()
