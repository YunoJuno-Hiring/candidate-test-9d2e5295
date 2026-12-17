import pytest

from webhooks import services
from webhooks.models import WebhookEndpoint


@pytest.mark.django_db
def test_creates_active_endpoint(northstar, admin_user, now):
    endpoint = services.create_endpoint(
        northstar, admin_user, url='https://example.com/hook', event_type='timesheet.submitted',
        description='Ops', now=now,
    )
    endpoint.refresh_from_db()
    assert endpoint.company == northstar
    assert endpoint.created_by == admin_user
    assert endpoint.url == 'https://example.com/hook'
    assert endpoint.event_type == 'timesheet.submitted'
    assert endpoint.description == 'Ops'
    assert endpoint.status == WebhookEndpoint.STATUS_ACTIVE
    assert endpoint.status_changed_at == now
    assert endpoint.disabled_reason is None


@pytest.mark.django_db
def test_creates_disabled_endpoint_with_manual_reason(northstar, admin_user, now):
    endpoint = services.create_endpoint(
        northstar, admin_user, url='https://example.com/hook', event_type='timesheet.submitted',
        status=WebhookEndpoint.STATUS_DISABLED, disabled_detail='Not ready yet', now=now,
    )
    endpoint.refresh_from_db()
    assert endpoint.status == WebhookEndpoint.STATUS_DISABLED
    assert endpoint.disabled_reason == WebhookEndpoint.DISABLED_REASON_MANUAL
    assert endpoint.disabled_detail == 'Not ready yet'
    assert endpoint.status_changed_at == now


@pytest.mark.django_db
def test_active_endpoint_ignores_disabled_detail(northstar, admin_user):
    endpoint = services.create_endpoint(
        northstar, admin_user, url='https://example.com/hook', event_type='timesheet.submitted',
        disabled_detail='Stray note',
    )
    endpoint.refresh_from_db()
    assert endpoint.disabled_detail == ''
