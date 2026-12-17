import pytest
from django.utils import timezone

from webhooks.events import WEBHOOK_TEST
from webhooks.models import WebhookDelivery, WebhookDeliveryQueue, WebhookEndpoint


def send_test_url(endpoint):
    return f'/api/webhook-endpoints/{endpoint.pk}/test/'


@pytest.mark.django_db
def test_requires_auth(api_client, endpoint):
    assert api_client.post(send_test_url(endpoint)).status_code == 401
    assert not WebhookDelivery.objects.exists()


@pytest.mark.django_db
def test_non_admins_get_404(freelancer_client, endpoint):
    resp = freelancer_client.post(send_test_url(endpoint))

    assert resp.status_code == 404
    assert resp.data == {'detail': 'Not found.'}
    assert not WebhookDelivery.objects.exists()


@pytest.mark.django_db
def test_queues_test_delivery(admin_client, endpoint, assert_queue_invariant):
    resp = admin_client.post(send_test_url(endpoint))

    assert resp.status_code == 202
    delivery = WebhookDelivery.objects.get()
    assert resp.data['id'] == str(delivery.pk)
    assert resp.data['event_type'] == WEBHOOK_TEST
    assert resp.data['status'] == WebhookDelivery.STATUS_PENDING
    assert resp.data['attempt_count'] == 0
    assert resp.data['attempts'] == []
    assert resp.data['endpoint']['id'] == str(endpoint.pk)
    assert delivery.endpoint == endpoint
    assert delivery.event_type == WEBHOOK_TEST
    assert WebhookDeliveryQueue.objects.filter(delivery=delivery).exists()
    assert_queue_invariant()


@pytest.mark.django_db
def test_disabled_endpoint_can_be_tested(admin_client, disabled_endpoint):
    resp = admin_client.post(send_test_url(disabled_endpoint))

    assert resp.status_code == 202
    assert WebhookDelivery.objects.get().endpoint == disabled_endpoint
    disabled_endpoint.refresh_from_db()
    assert disabled_endpoint.status == WebhookEndpoint.STATUS_DISABLED


@pytest.mark.django_db
def test_other_company_endpoint_is_404(meridian_admin_client, endpoint):
    resp = meridian_admin_client.post(send_test_url(endpoint))

    assert resp.status_code == 404
    assert resp.data == {'detail': 'Not found.'}
    assert not WebhookDelivery.objects.exists()


@pytest.mark.django_db
def test_deleted_endpoint_is_404(admin_client, endpoint):
    WebhookEndpoint.objects.filter(pk=endpoint.pk).update(deleted_at=timezone.now())

    resp = admin_client.post(send_test_url(endpoint))

    assert resp.status_code == 404
    assert not WebhookDelivery.objects.exists()


@pytest.mark.django_db
def test_non_uuid_id_is_json_404(admin_client):
    resp = admin_client.post('/api/webhook-endpoints/stub/test/')

    assert resp.status_code == 404
    assert resp.data == {'detail': 'Not found.'}


@pytest.mark.django_db
def test_get_not_allowed(admin_client, endpoint):
    assert admin_client.get(send_test_url(endpoint)).status_code == 405
