import base64
import uuid

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from webhooks.models import WebhookEndpoint


@pytest.mark.django_db
def test_secret_uses_standard_webhooks_format(endpoint):
    assert endpoint.secret.startswith('whsec_')
    key = base64.b64decode(endpoint.secret.removeprefix('whsec_'), validate=True)
    assert len(key) == 32


@pytest.mark.django_db
def test_each_endpoint_gets_its_own_secret(endpoint, northstar):
    other = WebhookEndpoint.objects.create(
        company=northstar, event_type='timesheet.submitted', url='https://example.com/hook'
    )
    assert other.secret != endpoint.secret


@pytest.mark.django_db
def test_new_endpoint_defaults(endpoint):
    endpoint.refresh_from_db()
    assert isinstance(endpoint.id, uuid.UUID)
    assert endpoint.status == WebhookEndpoint.STATUS_ACTIVE
    assert endpoint.status_changed_at is not None
    assert endpoint.disabled_reason is None
    assert endpoint.disabled_detail == ''
    assert endpoint.deleted_at is None


@pytest.mark.django_db
def test_default_manager_excludes_soft_deleted(endpoint, northstar):
    endpoint.deleted_at = timezone.now()
    endpoint.save()

    assert not WebhookEndpoint.objects.filter(pk=endpoint.pk).exists()
    assert not northstar.webhook_endpoints.filter(pk=endpoint.pk).exists()
    assert WebhookEndpoint.all_objects.filter(pk=endpoint.pk).exists()


@pytest.mark.django_db
@pytest.mark.parametrize('url', ['http://localhost:8027/hook', 'https://example.com/hook'])
def test_url_accepts_http_and_https(endpoint, url):
    endpoint.url = url
    endpoint.full_clean()


@pytest.mark.django_db
def test_url_rejects_other_schemes(endpoint):
    endpoint.url = 'ftp://example.com/hook'
    with pytest.raises(ValidationError) as exc:
        endpoint.full_clean()
    assert 'url' in exc.value.error_dict


@pytest.mark.django_db
@pytest.mark.parametrize('event_type', ['contract.created', 'webhook.test'])
def test_event_type_rejects_unregistered_and_test_types(endpoint, event_type):
    endpoint.event_type = event_type
    with pytest.raises(ValidationError) as exc:
        endpoint.full_clean()
    assert 'event_type' in exc.value.error_dict


@pytest.mark.django_db
def test_created_by_survives_user_deletion(endpoint, admin_user):
    admin_user.delete()
    endpoint.refresh_from_db()
    assert endpoint.created_by is None


@pytest.mark.django_db
def test_str(endpoint):
    assert str(endpoint) == 'Local receiver (timesheet.submitted, active)'
    endpoint.description = ''
    assert str(endpoint) == 'http://localhost:8027/hook (timesheet.submitted, active)'
