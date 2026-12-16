import pytest

from webhooks import sender
from webhooks.models import WebhookDelivery, WebhookEndpoint

TIMESTAMP = 1797413400


@pytest.mark.django_db
def test_build_request_posts_body_to_endpoint_url(pending_delivery):
    request = sender.build_request(pending_delivery, 1, TIMESTAMP)

    assert request.method == 'POST'
    assert str(request.url) == 'http://localhost:8027/hook'
    assert request.content == sender.serialize_payload(pending_delivery.payload)


@pytest.mark.django_db
def test_build_request_uses_current_endpoint_url(pending_delivery):
    # Retries go to the endpoint's current URL, so fixing a typo rescues
    # deliveries that are still pending (D2).
    WebhookEndpoint.objects.filter(pk=pending_delivery.endpoint_id).update(url='https://fixed.example.com/hook')
    delivery = WebhookDelivery.objects.get(pk=pending_delivery.pk)

    request = sender.build_request(delivery, 2, TIMESTAMP)

    assert str(request.url) == 'https://fixed.example.com/hook'


@pytest.mark.django_db
def test_build_request_headers(pending_delivery):
    request = sender.build_request(pending_delivery, 3, TIMESTAMP)

    headers = request.headers
    assert headers['Content-Type'] == 'application/json'
    assert headers['User-Agent'] == 'YunoJuno-Webhooks/1'
    assert headers['Webhook-Id'] == str(pending_delivery.event_id)
    assert headers['Webhook-Timestamp'] == '1797413400'
    assert headers['Webhook-Signature'].startswith('v1,')
    assert headers['Webhook-Event'] == 'timesheet.submitted'
    assert headers['Webhook-Delivery'] == str(pending_delivery.id)
    assert headers['Webhook-Attempt'] == '3'


@pytest.mark.django_db
def test_build_request_signature_verifies(pending_delivery, verify_signature):
    request = sender.build_request(pending_delivery, 1, TIMESTAMP)

    assert verify_signature(pending_delivery.endpoint.secret, request)
