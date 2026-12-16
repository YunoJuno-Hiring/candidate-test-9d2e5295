import datetime

import pytest

from webhooks import services
from webhooks.models import WebhookDelivery, WebhookEndpoint


@pytest.mark.django_db
def test_disables_with_reason_detail_and_time(endpoint, now):
    services.disable_endpoint(
        endpoint, WebhookEndpoint.DISABLED_REASON_FAILING, detail='Gave up', now=now
    )
    endpoint.refresh_from_db()
    assert endpoint.status == WebhookEndpoint.STATUS_DISABLED
    assert endpoint.disabled_reason == WebhookEndpoint.DISABLED_REASON_FAILING
    assert endpoint.disabled_detail == 'Gave up'
    assert endpoint.status_changed_at == now


@pytest.mark.django_db
def test_already_disabled_is_unchanged(disabled_endpoint, now):
    services.disable_endpoint(
        disabled_endpoint, WebhookEndpoint.DISABLED_REASON_FAILING, detail='Gave up',
        now=now + datetime.timedelta(hours=1),
    )
    disabled_endpoint.refresh_from_db()
    assert disabled_endpoint.disabled_reason == WebhookEndpoint.DISABLED_REASON_MANUAL
    assert disabled_endpoint.disabled_detail == 'Paused during migration'
    assert disabled_endpoint.status_changed_at == now


@pytest.mark.django_db
def test_disabling_cancels_pending_deliveries(endpoint, pending_delivery, now, assert_queue_invariant):
    services.disable_endpoint(endpoint, WebhookEndpoint.DISABLED_REASON_MANUAL, now=now)
    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_CANCELLED
    assert_queue_invariant()


@pytest.mark.django_db
def test_already_disabled_keeps_a_pending_test_delivery(disabled_endpoint, now, assert_queue_invariant):
    test_delivery = services.send_test_event(disabled_endpoint, now=now)
    services.disable_endpoint(disabled_endpoint, WebhookEndpoint.DISABLED_REASON_FAILING, now=now)
    test_delivery.refresh_from_db()
    assert test_delivery.status == WebhookDelivery.STATUS_PENDING
    assert_queue_invariant()
