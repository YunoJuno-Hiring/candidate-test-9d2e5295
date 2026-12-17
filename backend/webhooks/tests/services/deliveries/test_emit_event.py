import pytest
from django.db import transaction

from webhooks import services
from webhooks.events import TIMESHEET_SUBMITTED, WEBHOOK_TEST
from webhooks.models import WebhookDelivery, WebhookDeliveryQueue, WebhookEndpoint

DATA = {'timesheet_entry': {'id': 412, 'hours': '7.50', 'status': 'submitted'}}


def assert_nothing_written():
    assert not WebhookDelivery.objects.exists()
    assert not WebhookDeliveryQueue.objects.exists()


@pytest.mark.django_db
def test_creates_a_pending_delivery_and_queue_entry_per_active_endpoint(
    endpoint, northstar, now, assert_queue_invariant
):
    second = WebhookEndpoint.objects.create(
        company=northstar, event_type=TIMESHEET_SUBMITTED, url='https://example.com/second'
    )

    deliveries = services.emit_event(northstar, TIMESHEET_SUBMITTED, DATA, now=now)

    assert {d.endpoint_id for d in deliveries} == {endpoint.pk, second.pk}
    assert len({d.event_id for d in deliveries}) == 1
    for delivery in WebhookDelivery.objects.all():
        assert delivery.status == WebhookDelivery.STATUS_PENDING
        assert delivery.event_type == TIMESHEET_SUBMITTED
        assert delivery.attempt_count == 0
        assert delivery.created_at == now
        assert delivery.completed_at is None
        assert delivery.queue_entry.next_attempt_at == now
    assert_queue_invariant()


@pytest.mark.django_db
def test_payload_is_the_versioned_envelope(endpoint, northstar, now):
    [delivery] = services.emit_event(northstar, TIMESHEET_SUBMITTED, DATA, now=now)

    delivery.refresh_from_db()
    assert delivery.payload == {
        'id': str(delivery.event_id),
        'type': 'timesheet.submitted',
        'version': 1,
        'created_at': '2026-12-16T09:30:00Z',
        'company_id': northstar.pk,
        'data': DATA,
    }


@pytest.mark.django_db
def test_skips_disabled_deleted_other_company_and_other_event_type_endpoints(
    endpoint, disabled_endpoint, meridian_endpoint, northstar, now, assert_queue_invariant
):
    deleted = WebhookEndpoint.objects.create(
        company=northstar, event_type=TIMESHEET_SUBMITTED, url='https://example.com/deleted'
    )
    services.delete_endpoint(deleted, now=now)
    # Saved without validation: today the registry has only one endpoint event type.
    WebhookEndpoint.objects.create(
        company=northstar, event_type='contract.created', url='https://example.com/contracts'
    )

    deliveries = services.emit_event(northstar, TIMESHEET_SUBMITTED, DATA, now=now)

    assert [d.endpoint_id for d in deliveries] == [endpoint.pk]
    assert WebhookDelivery.objects.count() == 1
    assert_queue_invariant()


@pytest.mark.django_db
def test_no_endpoints_writes_nothing(northstar, now):
    assert services.emit_event(northstar, TIMESHEET_SUBMITTED, DATA, now=now) == []
    assert_nothing_written()


@pytest.mark.django_db
def test_rejects_unknown_event_type(endpoint, northstar, now):
    with pytest.raises(ValueError):
        services.emit_event(northstar, 'timesheet.exploded', DATA, now=now)
    assert_nothing_written()


@pytest.mark.django_db
def test_rejects_webhook_test(endpoint, northstar, now):
    # Test events go to one endpoint, through send_test_event.
    with pytest.raises(ValueError):
        services.emit_event(northstar, WEBHOOK_TEST, DATA, now=now)
    assert_nothing_written()


@pytest.mark.django_db
def test_rolls_back_with_the_callers_transaction(endpoint, northstar, now):
    # The outbox promise: the event is recorded if and only if the change that caused it is.
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            services.emit_event(northstar, TIMESHEET_SUBMITTED, DATA, now=now)
            raise RuntimeError('the timesheet save failed')
    assert_nothing_written()
