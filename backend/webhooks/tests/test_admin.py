import pytest
from django.contrib import admin
from django.contrib.auth.models import User
from django.utils import timezone

from webhooks.models import WebhookDelivery, WebhookDeliveryAttempt, WebhookDeliveryQueue, WebhookEndpoint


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


def test_delivery_and_queue_admin_are_view_only():
    for model in (WebhookDelivery, WebhookDeliveryQueue):
        model_admin = admin.site._registry[model]
        assert model_admin.has_add_permission(None) is False
        assert model_admin.has_change_permission(None) is False
        assert model_admin.has_delete_permission(None) is False


@pytest.mark.django_db
def test_delivery_admin_pages_render(client, pending_delivery, now):
    WebhookDeliveryAttempt.objects.create(
        delivery=pending_delivery, attempt_number=1, url='http://localhost:8027/hook', sent_at=now,
        response_status=503, error='503 Service Unavailable',
    )
    superuser = User.objects.create_superuser('root', 'root@test.test', 'testpass')
    client.force_login(superuser)

    changelist = client.get('/admin/webhooks/webhookdelivery/')
    change = client.get(f'/admin/webhooks/webhookdelivery/{pending_delivery.pk}/change/')
    queue = client.get('/admin/webhooks/webhookdeliveryqueue/')

    assert changelist.status_code == 200
    assert change.status_code == 200
    assert '503 Service Unavailable' in change.content.decode()
    assert queue.status_code == 200
    assert str(pending_delivery.pk) in queue.content.decode()
