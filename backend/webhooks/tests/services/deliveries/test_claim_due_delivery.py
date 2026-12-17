import datetime

import pytest

from webhooks import services
from webhooks.events import TIMESHEET_SUBMITTED
from webhooks.models import WebhookDeliveryQueue, WebhookEndpoint


def _due_at(delivery):
    return WebhookDeliveryQueue.objects.get(delivery=delivery).next_attempt_at


@pytest.mark.django_db
def test_claims_due_entry_and_sets_lease(pending_delivery, now, assert_queue_invariant):
    claimed = services.claim_due_delivery(now)

    assert claimed == pending_delivery
    assert claimed.endpoint == pending_delivery.endpoint
    assert _due_at(pending_delivery) == now + datetime.timedelta(seconds=60)
    assert_queue_invariant()


@pytest.mark.django_db
def test_returns_none_when_nothing_due(endpoint, now):
    assert services.claim_due_delivery(now) is None

    services.emit_event(endpoint.company, TIMESHEET_SUBMITTED, {}, now=now + datetime.timedelta(minutes=1))

    assert services.claim_due_delivery(now) is None


@pytest.mark.django_db
def test_claims_earliest_due_first(endpoint, now):
    [later] = services.emit_event(endpoint.company, TIMESHEET_SUBMITTED, {}, now=now)
    [earlier] = services.emit_event(
        endpoint.company, TIMESHEET_SUBMITTED, {}, now=now - datetime.timedelta(minutes=5)
    )

    assert services.claim_due_delivery(now) == earlier
    assert services.claim_due_delivery(now) == later


@pytest.mark.django_db
def test_claimed_entry_not_claimed_again_until_lease_expires(pending_delivery, now):
    services.claim_due_delivery(now)

    assert services.claim_due_delivery(now) is None
    # A worker that crashed mid-send never records: the lease runs out and the
    # delivery is due again (D4).
    assert services.claim_due_delivery(now + datetime.timedelta(seconds=61)) == pending_delivery


@pytest.mark.django_db
def test_reloads_endpoint_url(pending_delivery, now):
    WebhookEndpoint.objects.filter(pk=pending_delivery.endpoint_id).update(url='https://fixed.example.com/hook')

    claimed = services.claim_due_delivery(now)

    assert claimed.endpoint.url == 'https://fixed.example.com/hook'
