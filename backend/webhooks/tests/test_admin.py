import pytest
from django.contrib import admin
from django.contrib.auth.models import User
from django.utils import timezone

from webhooks.models import WebhookEndpoint


@pytest.mark.django_db
def test_admin_lists_soft_deleted_endpoints(client, endpoint):
    endpoint.deleted_at = timezone.now()
    endpoint.save()
    superuser = User.objects.create_superuser('root', 'root@test.test', 'testpass')
    client.force_login(superuser)

    resp = client.get('/admin/webhooks/webhookendpoint/')

    assert resp.status_code == 200
    assert str(endpoint.pk) in resp.content.decode()


def test_admin_does_not_allow_editing_status_or_secret():
    model_admin = admin.site._registry[WebhookEndpoint]
    assert {'status', 'secret', 'deleted_at'} <= set(model_admin.readonly_fields)


def test_admin_cannot_hard_delete_endpoints():
    model_admin = admin.site._registry[WebhookEndpoint]
    assert model_admin.has_delete_permission(None) is False


@pytest.mark.django_db
def test_admin_event_type_is_fixed_after_creation(endpoint):
    model_admin = admin.site._registry[WebhookEndpoint]
    assert 'event_type' not in model_admin.get_readonly_fields(None)
    assert 'event_type' in model_admin.get_readonly_fields(None, endpoint)
