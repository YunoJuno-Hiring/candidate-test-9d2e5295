import pytest
from django.db import IntegrityError

from webhooks.models import WebhookDelivery, WebhookDeliveryAttempt, WebhookDeliveryQueue


@pytest.mark.django_db
def test_one_delivery_per_event_per_endpoint(pending_delivery):
    with pytest.raises(IntegrityError):
        WebhookDelivery.objects.create(
            endpoint=pending_delivery.endpoint,
            event_id=pending_delivery.event_id,
            event_type=pending_delivery.event_type,
            payload={},
        )


@pytest.mark.django_db
def test_deleting_delivery_removes_queue_entry_and_attempts(pending_delivery, now):
    WebhookDeliveryAttempt.objects.create(
        delivery=pending_delivery, attempt_number=1, url='http://localhost:8027/hook', sent_at=now
    )

    pending_delivery.delete()

    assert not WebhookDeliveryQueue.objects.exists()
    assert not WebhookDeliveryAttempt.objects.exists()


@pytest.mark.django_db
def test_str(pending_delivery):
    assert str(pending_delivery) == f'timesheet.submitted to {pending_delivery.endpoint_id} (pending)'
