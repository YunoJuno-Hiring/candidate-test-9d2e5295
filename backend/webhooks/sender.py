"""Builds, signs and sends one webhook request (D4, D6). The only module that does HTTP.

It writes nothing to the database and never raises for a network failure: what
happened comes back as a SendResult, and the worker decides what it means (D3).
"""
import base64
import dataclasses
import datetime
import hashlib
import hmac
import json
import time

import httpx
from django.utils import timezone

USER_AGENT = 'YunoJuno-Webhooks/1'

# D3: about 3 seconds to connect and 10 in total. httpx times each phase rather
# than the whole request: 3s to connect, then 10s for each read or write.
TIMEOUT = httpx.Timeout(10.0, connect=3.0)

# Only the start of a response is kept: receivers often explain a 4xx there (D2).
RESPONSE_BODY_LIMIT = 1024


@dataclasses.dataclass(frozen=True)
class SendResult:
    """What happened to one request, ready to be recorded as an attempt (D2).

    Holds nothing secret: neither the endpoint's secret nor the signature.
    """

    url: str
    sent_at: datetime.datetime
    duration_ms: int
    # None when there was no HTTP response (timeout, refused connection, DNS failure).
    response_status: int | None = None
    response_body: str = ''
    # Blank on success; otherwise what went wrong, in a sentence an admin can read.
    error: str = ''

    @property
    def succeeded(self):
        return self.response_status is not None and 200 <= self.response_status < 300

    @property
    def gone(self):
        """410 Gone: the receiver says the endpoint no longer exists (D3)."""
        return self.response_status == 410


def serialize_payload(payload):
    """The exact body bytes. jsonb doesn't keep key order, so keys are sorted:
    every attempt sends identical bytes (D6)."""
    return json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()


def sign(secret, webhook_id, timestamp, body):
    """The Standard Webhooks signature: HMAC-SHA256 over "{id}.{timestamp}.{body}",
    keyed by the secret's base64 part, sent as "v1,<base64>" (D6)."""
    key = base64.b64decode(secret.removeprefix('whsec_'))
    signed_content = f'{webhook_id}.{timestamp}.'.encode() + body
    digest = hmac.new(key, signed_content, hashlib.sha256).digest()
    return 'v1,' + base64.b64encode(digest).decode()


def build_request(delivery, attempt_number, timestamp):
    """The signed request for one attempt at a delivery, to the endpoint's
    current URL (D2). `timestamp` is Unix seconds."""
    body = serialize_payload(delivery.payload)
    webhook_id = str(delivery.event_id)
    headers = {
        'Content-Type': 'application/json',
        'User-Agent': USER_AGENT,
        'Webhook-Id': webhook_id,
        'Webhook-Timestamp': str(timestamp),
        'Webhook-Signature': sign(delivery.endpoint.secret, webhook_id, timestamp, body),
        'Webhook-Event': delivery.event_type,
        'Webhook-Delivery': str(delivery.id),
        'Webhook-Attempt': str(attempt_number),
    }
    # The timeout travels with the request: Client.send() doesn't add the
    # client's own to a request built outside it.
    return httpx.Request(
        'POST', delivery.endpoint.url, content=body, headers=headers,
        extensions={'timeout': TIMEOUT.as_dict()},
    )


def send(delivery, attempt_number, *, now=None, transport=None):
    """Make one attempt at a delivery and return a SendResult.

    `now` is the send time: it is signed as the timestamp and recorded as
    `sent_at`. Leave it out outside tests, so the timestamp is taken just before
    sending: receivers reject timestamps more than 5 minutes old (D6), and a
    worker pass can last longer than that. `transport` replaces the network,
    for tests.
    """
    if now is None:
        now = timezone.now()
    response = None
    body = b''
    error = ''
    started = time.monotonic()
    try:
        request = build_request(delivery, attempt_number, int(now.timestamp()))
        # follow_redirects=False: a redirect would send the signed payload
        # somewhere the admin didn't configure (D3). trust_env=False: no proxy
        # from the environment; requests go straight to the endpoint's URL.
        with httpx.Client(
            transport=transport, timeout=TIMEOUT, follow_redirects=False, trust_env=False
        ) as client:
            response = client.send(request, stream=True)
            try:
                body = _read_start(response)
            except httpx.HTTPError:
                # The status has arrived and decides the outcome; keep what was read.
                pass
            finally:
                response.close()
    except httpx.ConnectTimeout:
        error = f'Timed out connecting after {TIMEOUT.connect:g}s'
    except httpx.TimeoutException:
        error = f'Timed out after {TIMEOUT.read:g}s'
    except httpx.ConnectError as exc:
        error = f'Connection failed: {exc}'
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        error = f'{type(exc).__name__}: {exc}'
    duration_ms = round((time.monotonic() - started) * 1000)

    if response is None:
        return SendResult(url=delivery.endpoint.url, sent_at=now, duration_ms=duration_ms, error=error)
    return SendResult(
        url=delivery.endpoint.url,
        sent_at=now,
        duration_ms=duration_ms,
        response_status=response.status_code,
        response_body=body[:RESPONSE_BODY_LIMIT].decode(errors='replace'),
        error=_describe_response(response),
    )


def _read_start(response):
    """Read at most RESPONSE_BODY_LIMIT bytes, so a large or endless body can't
    hold the worker up."""
    body = b''
    for chunk in response.iter_bytes():
        body += chunk
        if len(body) >= RESPONSE_BODY_LIMIT:
            break
    return body


def _describe_response(response):
    """Blank for a 2xx; otherwise the status and reason, e.g. "503 Service Unavailable"."""
    if response.is_success:
        return ''
    summary = f'{response.status_code} {response.reason_phrase}'.strip()
    if response.is_redirect:
        return f"{summary}: redirect to {response.headers['Location']} not followed"
    return summary
