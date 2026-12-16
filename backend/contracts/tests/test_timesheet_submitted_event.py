"""Submitting a timesheet entry emits timesheet.submitted (D5)."""
import datetime
from decimal import Decimal

import pytest

from contracts.models import TimesheetEntry
from webhooks import services
from webhooks.events import TIMESHEET_SUBMITTED
from webhooks.models import WebhookDelivery, WebhookDeliveryQueue, WebhookEndpoint


@pytest.fixture
def endpoint(northstar):
    return WebhookEndpoint.objects.create(
        company=northstar, event_type=TIMESHEET_SUBMITTED, url='https://northstar.test/hook'
    )


def make_entry(contract, status, rejection_reason=None):
    return TimesheetEntry.objects.create(
        contract=contract,
        date=datetime.date(2026, 5, 4),
        hours=Decimal('7.5'),
        status=status,
        rejection_reason=rejection_reason,
    )


def submit(client, contract):
    return client.post('/api/timesheets/', {
        'contract': contract.id,
        'date': '2026-05-01',
        'hours': '7.5',
    })


def assert_queue_invariant():
    """D2: a delivery has a queue entry exactly when it is pending."""
    pending = set(
        WebhookDelivery.objects.filter(status=WebhookDelivery.STATUS_PENDING).values_list('pk', flat=True)
    )
    assert set(WebhookDeliveryQueue.objects.values_list('delivery_id', flat=True)) == pending


def assert_nothing_emitted():
    assert not WebhookDelivery.objects.exists()
    assert not WebhookDeliveryQueue.objects.exists()


@pytest.mark.django_db
def test_creating_an_entry_queues_a_delivery_per_active_endpoint(
    freelancer_client, active_contract, endpoint, northstar
):
    second = WebhookEndpoint.objects.create(
        company=northstar, event_type=TIMESHEET_SUBMITTED, url='https://northstar.test/second'
    )

    resp = submit(freelancer_client, active_contract)

    assert resp.status_code == 201
    deliveries = WebhookDelivery.objects.all()
    assert {d.endpoint_id for d in deliveries} == {endpoint.pk, second.pk}
    assert len({d.event_id for d in deliveries}) == 1
    assert all(d.status == WebhookDelivery.STATUS_PENDING for d in deliveries)
    assert_queue_invariant()


@pytest.mark.django_db
def test_payload_data_is_a_snapshot_of_the_entry(
    freelancer_client, freelancer_user, active_contract, endpoint, northstar
):
    resp = submit(freelancer_client, active_contract)

    delivery = WebhookDelivery.objects.get()
    payload = delivery.payload
    assert payload['id'] == str(delivery.event_id)
    assert payload['type'] == 'timesheet.submitted'
    assert payload['version'] == 1
    assert payload['company_id'] == northstar.pk
    assert payload['data'] == {
        'timesheet_entry': {
            'id': resp.data['id'],
            'contract_id': active_contract.id,
            'freelancer': {'id': freelancer_user.freelancer.pk, 'name': 'Test Freelancer'},
            'date': '2026-05-01',
            'hours': '7.50',
            'status': 'submitted',
        }
    }


@pytest.mark.django_db
def test_only_the_companys_active_endpoints_receive_it(
    freelancer_client, active_contract, endpoint, northstar, meridian
):
    WebhookEndpoint.objects.create(
        company=northstar,
        event_type=TIMESHEET_SUBMITTED,
        url='https://northstar.test/disabled',
        status=WebhookEndpoint.STATUS_DISABLED,
    )
    deleted = WebhookEndpoint.objects.create(
        company=northstar, event_type=TIMESHEET_SUBMITTED, url='https://northstar.test/deleted'
    )
    services.delete_endpoint(deleted)
    WebhookEndpoint.objects.create(
        company=meridian, event_type=TIMESHEET_SUBMITTED, url='https://meridian.test/hook'
    )

    submit(freelancer_client, active_contract)

    assert [d.endpoint_id for d in WebhookDelivery.objects.all()] == [endpoint.pk]
    assert_queue_invariant()


@pytest.mark.django_db
def test_no_endpoints_writes_nothing(freelancer_client, active_contract):
    resp = submit(freelancer_client, active_contract)

    assert resp.status_code == 201
    assert_nothing_emitted()


@pytest.mark.django_db
def test_patching_draft_to_submitted_emits(freelancer_client, active_contract, endpoint):
    entry = make_entry(active_contract, TimesheetEntry.STATUS_DRAFT)

    resp = freelancer_client.patch(f'/api/timesheets/{entry.id}/', {'status': 'submitted'}, format='json')

    assert resp.status_code == 200
    delivery = WebhookDelivery.objects.get()
    assert delivery.endpoint_id == endpoint.pk
    assert delivery.payload['data']['timesheet_entry']['id'] == entry.id
    assert delivery.payload['data']['timesheet_entry']['status'] == 'submitted'
    assert_queue_invariant()


@pytest.mark.django_db
def test_resubmitting_a_rejected_entry_emits(freelancer_client, active_contract, endpoint):
    entry = make_entry(active_contract, TimesheetEntry.STATUS_REJECTED, rejection_reason='Wrong day')

    resp = freelancer_client.patch(f'/api/timesheets/{entry.id}/', {'status': 'submitted'}, format='json')

    assert resp.status_code == 200
    assert WebhookDelivery.objects.count() == 1
    assert_queue_invariant()


@pytest.mark.django_db
def test_patching_an_already_submitted_entry_does_not_emit(freelancer_client, active_contract, endpoint):
    entry = make_entry(active_contract, TimesheetEntry.STATUS_SUBMITTED)

    resubmit = freelancer_client.patch(f'/api/timesheets/{entry.id}/', {'status': 'submitted'}, format='json')
    edit = freelancer_client.patch(f'/api/timesheets/{entry.id}/', {'hours': '6.0'}, format='json')

    assert resubmit.status_code == 200
    assert edit.status_code == 200
    assert_nothing_emitted()


@pytest.mark.django_db
def test_other_status_changes_do_not_emit(admin_client, active_contract, endpoint):
    approved = make_entry(active_contract, TimesheetEntry.STATUS_SUBMITTED)
    rejected = TimesheetEntry.objects.create(
        contract=active_contract, date=datetime.date(2026, 5, 5), hours=Decimal('8'), status='submitted'
    )

    approve = admin_client.patch(f'/api/timesheets/{approved.id}/', {'status': 'approved'}, format='json')
    reject = admin_client.patch(
        f'/api/timesheets/{rejected.id}/',
        {'status': 'rejected', 'rejection_reason': 'Not worked'},
        format='json',
    )

    assert approve.status_code == 200
    assert reject.status_code == 200
    assert_nothing_emitted()


@pytest.mark.django_db
def test_rejected_patch_writes_nothing(admin_client, active_contract, endpoint):
    entry = make_entry(active_contract, TimesheetEntry.STATUS_DRAFT)

    resp = admin_client.patch(f'/api/timesheets/{entry.id}/', {'status': 'rejected'}, format='json')

    assert resp.status_code == 400
    assert_nothing_emitted()


@pytest.mark.django_db
def test_entry_is_not_saved_if_emit_fails(freelancer_client, active_contract, endpoint, monkeypatch):
    draft = make_entry(active_contract, TimesheetEntry.STATUS_DRAFT)

    def fail(*args, **kwargs):
        raise RuntimeError('emit failed')

    monkeypatch.setattr(services, 'emit_event', fail)

    with pytest.raises(RuntimeError):
        submit(freelancer_client, active_contract)
    with pytest.raises(RuntimeError):
        freelancer_client.patch(f'/api/timesheets/{draft.id}/', {'status': 'submitted'}, format='json')

    assert list(TimesheetEntry.objects.all()) == [draft]
    draft.refresh_from_db()
    assert draft.status == TimesheetEntry.STATUS_DRAFT


@pytest.mark.django_db
def test_moving_an_entry_to_another_companys_contract_emits_nothing(
    freelancer_client, active_contract, other_contract, meridian
):
    WebhookEndpoint.objects.create(
        company=meridian, event_type=TIMESHEET_SUBMITTED, url='https://meridian.test/hook'
    )
    entry = make_entry(active_contract, TimesheetEntry.STATUS_DRAFT)

    resp = freelancer_client.patch(
        f'/api/timesheets/{entry.id}/', {'contract': other_contract.id, 'status': 'submitted'}, format='json'
    )

    assert resp.status_code == 400
    assert_nothing_emitted()
    entry.refresh_from_db()
    assert (entry.contract_id, entry.status) == (active_contract.id, TimesheetEntry.STATUS_DRAFT)
