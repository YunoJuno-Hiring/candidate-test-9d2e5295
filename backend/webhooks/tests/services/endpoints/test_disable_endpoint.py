import datetime

import pytest

from webhooks import services
from webhooks.models import WebhookEndpoint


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
