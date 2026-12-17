import datetime

import pytest

from webhooks import services
from webhooks.models import WebhookEndpoint


@pytest.mark.django_db
def test_enables_and_clears_reason_and_detail(disabled_endpoint, now):
    later = now + datetime.timedelta(hours=1)
    services.enable_endpoint(disabled_endpoint, now=later)
    disabled_endpoint.refresh_from_db()
    assert disabled_endpoint.status == WebhookEndpoint.STATUS_ACTIVE
    assert disabled_endpoint.disabled_reason is None
    assert disabled_endpoint.disabled_detail == ''
    assert disabled_endpoint.status_changed_at == later


@pytest.mark.django_db
def test_already_active_is_unchanged(endpoint, now):
    changed_at = endpoint.status_changed_at
    services.enable_endpoint(endpoint, now=now + datetime.timedelta(days=1))
    endpoint.refresh_from_db()
    assert endpoint.status_changed_at == changed_at
