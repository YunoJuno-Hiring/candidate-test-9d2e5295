import pytest
from django.db import IntegrityError

from webhooks.models import WebhookDeliveryAttempt


@pytest.mark.django_db
def test_attempt_numbers_are_unique_per_delivery(pending_delivery, now):
    WebhookDeliveryAttempt.objects.create(
        delivery=pending_delivery, attempt_number=1, url='http://localhost:8027/hook', sent_at=now
    )
    with pytest.raises(IntegrityError):
        WebhookDeliveryAttempt.objects.create(
            delivery=pending_delivery, attempt_number=1, url='http://localhost:8027/hook', sent_at=now
        )
