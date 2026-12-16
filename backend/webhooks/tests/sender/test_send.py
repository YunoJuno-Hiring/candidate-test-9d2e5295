import httpx
import pytest

from webhooks import sender
from webhooks.models import WebhookDelivery, WebhookDeliveryAttempt


@pytest.mark.django_db
def test_send_success(pending_delivery, receiver, now):
    receiver.respond(200, b'thanks')

    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    assert result.succeeded
    assert not result.gone
    assert result.response_status == 200
    assert result.response_body == 'thanks'
    assert result.error == ''
    assert result.url == 'http://localhost:8027/hook'
    assert result.sent_at == now
    assert isinstance(result.duration_ms, int)
    assert result.duration_ms >= 0
    assert len(receiver.requests) == 1


@pytest.mark.django_db
def test_send_signs_with_send_time(pending_delivery, receiver, now, verify_signature):
    sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    [request] = receiver.requests
    assert request.headers['Webhook-Timestamp'] == str(int(now.timestamp()))
    assert verify_signature(pending_delivery.endpoint.secret, request)


@pytest.mark.django_db
def test_send_any_2xx_succeeds(pending_delivery, receiver, now):
    receiver.respond(204)

    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    assert result.succeeded
    assert result.error == ''


@pytest.mark.django_db
def test_send_server_error(pending_delivery, receiver, now):
    receiver.respond(503, b'down for maintenance')

    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    assert not result.succeeded
    assert not result.gone
    assert result.response_status == 503
    assert result.response_body == 'down for maintenance'
    assert result.error == '503 Service Unavailable'


@pytest.mark.django_db
def test_send_gone(pending_delivery, receiver, now):
    receiver.respond(410)

    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    assert result.gone
    assert not result.succeeded
    assert result.error == '410 Gone'


@pytest.mark.django_db
def test_send_does_not_follow_redirects(pending_delivery, receiver, now):
    # Following one would send the signed payload somewhere the admin didn't configure (D3).
    receiver.respond(302, headers={'Location': 'https://elsewhere.example.com/hook'})

    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    assert len(receiver.requests) == 1
    assert not result.succeeded
    assert result.response_status == 302
    assert result.error == '302 Found: redirect to https://elsewhere.example.com/hook not followed'


@pytest.mark.django_db
def test_send_truncates_response_body(pending_delivery, receiver, now):
    receiver.respond(400, b'x' * 5000)

    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    assert result.response_body == 'x' * 1024


@pytest.mark.django_db
def test_send_connect_timeout(pending_delivery, receiver, now):
    receiver.fail(httpx.ConnectTimeout, 'timed out')

    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    assert not result.succeeded
    assert result.response_status is None
    assert result.response_body == ''
    assert result.error == 'Timed out connecting after 3s'
    assert result.sent_at == now
    assert result.duration_ms >= 0


@pytest.mark.django_db
def test_send_read_timeout(pending_delivery, receiver, now):
    receiver.fail(httpx.ReadTimeout, 'timed out')

    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    assert result.response_status is None
    assert result.error == 'Timed out after 10s'


@pytest.mark.django_db
def test_send_connection_error(pending_delivery, receiver, now):
    receiver.fail(httpx.ConnectError, 'Connection refused')

    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    assert result.response_status is None
    assert result.error == 'Connection failed: Connection refused'


@pytest.mark.django_db
def test_send_uses_d3_timeouts(pending_delivery, receiver, now):
    sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    [request] = receiver.requests
    assert request.extensions['timeout'] == {'connect': 3.0, 'read': 10.0, 'write': 10.0, 'pool': 10.0}


@pytest.mark.django_db
def test_send_writes_nothing(pending_delivery, receiver, now, assert_queue_invariant):
    # Recording the attempt and moving the delivery on is the worker's job (07).
    due = pending_delivery.queue_entry.next_attempt_at

    sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    pending_delivery.refresh_from_db()
    assert pending_delivery.status == WebhookDelivery.STATUS_PENDING
    assert pending_delivery.attempt_count == 0
    assert pending_delivery.queue_entry.next_attempt_at == due
    assert not WebhookDeliveryAttempt.objects.exists()
    assert_queue_invariant()


@pytest.mark.django_db
def test_send_result_holds_no_secret(pending_delivery, receiver, now):
    # The secret and signature are never written to the attempt log (D6).
    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    signature = receiver.requests[0].headers['Webhook-Signature'].removeprefix('v1,')
    secret = pending_delivery.endpoint.secret.removeprefix('whsec_')
    assert signature not in repr(result)
    assert secret not in repr(result)


@pytest.mark.django_db
def test_send_other_transport_error(pending_delivery, receiver, now):
    receiver.fail(httpx.RemoteProtocolError, 'Server disconnected without sending a response.')

    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    assert result.response_status is None
    assert result.error == 'RemoteProtocolError: Server disconnected without sending a response.'


@pytest.mark.django_db
def test_send_invalid_url(pending_delivery, receiver, now):
    # The model's validator should stop this; the sender still mustn't raise.
    pending_delivery.endpoint.url = 'http://exa\x00mple.com/hook'

    result = sender.send(pending_delivery, 1, now=now, transport=receiver.transport)

    assert receiver.requests == []
    assert result.response_status is None
    assert result.error.startswith('InvalidURL: ')
