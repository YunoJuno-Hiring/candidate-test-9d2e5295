import base64
import datetime
import hashlib
import hmac

import httpx
import pytest
from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from accounts.models import CompanyAdmin
from webhooks import services
from webhooks.events import TIMESHEET_SUBMITTED
from webhooks.models import WebhookDelivery, WebhookDeliveryQueue, WebhookEndpoint


@pytest.fixture
def now():
    return datetime.datetime(2026, 12, 16, 9, 30, tzinfo=datetime.timezone.utc)


@pytest.fixture
def endpoint(northstar, admin_user):
    return WebhookEndpoint.objects.create(
        company=northstar,
        event_type=TIMESHEET_SUBMITTED,
        url='http://localhost:8027/hook',
        description='Local receiver',
        created_by=admin_user,
    )


@pytest.fixture
def disabled_endpoint(northstar, now):
    return WebhookEndpoint.objects.create(
        company=northstar,
        event_type=TIMESHEET_SUBMITTED,
        url='https://example.com/paused',
        status=WebhookEndpoint.STATUS_DISABLED,
        status_changed_at=now,
        disabled_reason=WebhookEndpoint.DISABLED_REASON_MANUAL,
        disabled_detail='Paused during migration',
    )


@pytest.fixture
def failing_endpoint(northstar, now):
    return WebhookEndpoint.objects.create(
        company=northstar,
        event_type=TIMESHEET_SUBMITTED,
        url='https://example.com/broken',
        status=WebhookEndpoint.STATUS_DISABLED,
        status_changed_at=now,
        disabled_reason=WebhookEndpoint.DISABLED_REASON_FAILING,
        disabled_detail='Gave up after 8 attempts over 22h; last response: 503 Service Unavailable',
    )


@pytest.fixture
def meridian_endpoint(meridian):
    return WebhookEndpoint.objects.create(
        company=meridian, event_type=TIMESHEET_SUBMITTED, url='https://meridian.test/hook'
    )


@pytest.fixture
def pending_delivery(endpoint, now):
    """A pending timesheet.submitted delivery to `endpoint`, queued by emit_event."""
    [delivery] = services.emit_event(
        endpoint.company, TIMESHEET_SUBMITTED, {'timesheet_entry': {'id': 1}}, now=now
    )
    return delivery


@pytest.fixture
def assert_queue_invariant():
    """Assert D2's invariant over the whole database: a delivery has a queue
    entry exactly when its status is pending. Call it after every transition."""

    def check():
        pending = set(
            WebhookDelivery.objects.filter(status=WebhookDelivery.STATUS_PENDING).values_list('pk', flat=True)
        )
        queued = set(WebhookDeliveryQueue.objects.values_list('delivery_id', flat=True))
        assert queued == pending

    return check


@pytest.fixture
def meridian_admin_client(meridian):
    user = User.objects.create_user(
        username='admin@meridian.test', email='admin@meridian.test', password='testpass'
    )
    CompanyAdmin.objects.create(user=user, company=meridian)
    token, _ = Token.objects.get_or_create(user=user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')
    return client


class Receiver:
    """A stand-in for a receiver, behind httpx.MockTransport (no real network).

    Records every request in `requests`, and answers 200 unless told otherwise
    with `respond(...)`, or raises an httpx error set with `fail(...)`. Pass
    `receiver.transport` to the code under test.
    """

    def __init__(self):
        self.requests = []
        self.status = 200
        self.body = b''
        self.headers = {}
        self.error = None
        self.transport = httpx.MockTransport(self.handle)

    def respond(self, status, body=b'', headers=None):
        self.status, self.body, self.headers = status, body, headers or {}

    def fail(self, error_class, message):
        self.error = (error_class, message)

    def handle(self, request):
        request.read()
        self.requests.append(request)
        if self.error:
            error_class, message = self.error
            raise error_class(message, request=request)
        return httpx.Response(self.status, headers=self.headers, content=self.body)


@pytest.fixture
def receiver():
    return Receiver()


class FixedJitter:
    """Stands in for `random` in the retry schedule: always returns `factor`,
    after checking it was asked for the D3 window of ±20%."""

    def __init__(self, factor):
        self.factor = factor

    def uniform(self, a, b):
        assert (a, b) == pytest.approx((0.8, 1.2))
        return self.factor


@pytest.fixture
def jitter():
    """jitter(factor) gives an rng for process_due; jitter(1.0) means no jitter."""
    return FixedJitter


@pytest.fixture
def verify_signature():
    """Check a request's Webhook-Signature as a receiver would (D6),
    independently of sender.sign."""

    def check(secret, request):
        key = base64.b64decode(secret.removeprefix('whsec_'))
        signed = f"{request.headers['Webhook-Id']}.{request.headers['Webhook-Timestamp']}.".encode()
        expected = base64.b64encode(hmac.new(key, signed + request.content, hashlib.sha256).digest())
        return hmac.compare_digest('v1,' + expected.decode(), request.headers['Webhook-Signature'])

    return check
