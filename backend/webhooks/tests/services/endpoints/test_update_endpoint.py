import datetime

import pytest

from webhooks import services
from webhooks.models import WebhookDelivery, WebhookEndpoint


@pytest.mark.django_db
def test_updates_url_and_description_without_touching_status(endpoint):
    changed_at = endpoint.status_changed_at
    services.update_endpoint(endpoint, url='https://example.com/new', description='New')
    endpoint.refresh_from_db()
    assert endpoint.url == 'https://example.com/new'
    assert endpoint.description == 'New'
    assert endpoint.status == WebhookEndpoint.STATUS_ACTIVE
    assert endpoint.status_changed_at == changed_at


@pytest.mark.django_db
def test_status_disabled_disables_manually_with_detail(endpoint, now):
    services.update_endpoint(
        endpoint, status=WebhookEndpoint.STATUS_DISABLED, disabled_detail='Receiver moving', now=now
    )
    endpoint.refresh_from_db()
    assert endpoint.status == WebhookEndpoint.STATUS_DISABLED
    assert endpoint.disabled_reason == WebhookEndpoint.DISABLED_REASON_MANUAL
    assert endpoint.disabled_detail == 'Receiver moving'
    assert endpoint.status_changed_at == now


@pytest.mark.django_db
def test_status_active_enables(failing_endpoint, now):
    later = now + datetime.timedelta(hours=1)
    services.update_endpoint(
        failing_endpoint, status=WebhookEndpoint.STATUS_ACTIVE,
        disabled_detail=failing_endpoint.disabled_detail, now=later,
    )
    failing_endpoint.refresh_from_db()
    assert failing_endpoint.status == WebhookEndpoint.STATUS_ACTIVE
    assert failing_endpoint.disabled_reason is None
    assert failing_endpoint.disabled_detail == ''
    assert failing_endpoint.status_changed_at == later


@pytest.mark.django_db
def test_updates_note_of_manually_disabled_endpoint(disabled_endpoint, now):
    services.update_endpoint(disabled_endpoint, disabled_detail='Back next week')
    disabled_endpoint.refresh_from_db()
    assert disabled_endpoint.disabled_detail == 'Back next week'
    assert disabled_endpoint.disabled_reason == WebhookEndpoint.DISABLED_REASON_MANUAL
    assert disabled_endpoint.status_changed_at == now


@pytest.mark.django_db
def test_stale_instance_does_not_overwrite_concurrent_status_change(endpoint, now):
    # Someone else disables the endpoint after this caller read it.
    WebhookEndpoint.objects.filter(pk=endpoint.pk).update(
        status=WebhookEndpoint.STATUS_DISABLED,
        disabled_reason=WebhookEndpoint.DISABLED_REASON_FAILING,
        disabled_detail='Gave up',
        status_changed_at=now,
    )

    result = services.update_endpoint(endpoint, description='Renamed')

    stored = WebhookEndpoint.objects.get(pk=endpoint.pk)
    assert stored.description == 'Renamed'
    assert stored.status == WebhookEndpoint.STATUS_DISABLED
    assert stored.disabled_reason == WebhookEndpoint.DISABLED_REASON_FAILING
    assert result.status == WebhookEndpoint.STATUS_DISABLED


@pytest.mark.django_db
def test_status_disabled_cancels_pending_deliveries(endpoint, pending_delivery, now, assert_queue_invariant):
    services.update_endpoint(endpoint, status=WebhookEndpoint.STATUS_DISABLED, now=now)
    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_CANCELLED
    assert_queue_invariant()
