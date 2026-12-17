import datetime
import uuid

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from webhooks.events import TIMESHEET_SUBMITTED
from webhooks.models import WebhookDelivery, WebhookDeliveryAttempt, WebhookEndpoint

LIST_URL = '/api/webhook-deliveries/'


def make_delivery(endpoint, created_at, status=WebhookDelivery.STATUS_SUCCEEDED):
    """A finished delivery written directly (no queue entry, so D2's invariant holds)."""
    return WebhookDelivery.objects.create(
        endpoint=endpoint,
        event_id=uuid.uuid4(),
        event_type=TIMESHEET_SUBMITTED,
        payload={'id': 'x'},
        status=status,
        created_at=created_at,
        completed_at=created_at,
    )


def make_attempt(delivery, number, sent_at, **fields):
    return WebhookDeliveryAttempt.objects.create(
        delivery=delivery, attempt_number=number, url=delivery.endpoint.url, sent_at=sent_at, **fields
    )


def ids(resp):
    return [d['id'] for d in resp.data]


@pytest.mark.django_db
def test_requires_auth(api_client):
    assert api_client.get(LIST_URL).status_code == 401


@pytest.mark.django_db
def test_non_admins_get_404(freelancer_client, endpoint, now):
    make_delivery(endpoint, now)

    resp = freelancer_client.get(LIST_URL)

    assert resp.status_code == 404
    assert resp.data == {'detail': 'Not found.'}


@pytest.mark.django_db
def test_lists_company_deliveries_newest_first(admin_client, endpoint, disabled_endpoint, meridian_endpoint, now):
    oldest = make_delivery(endpoint, now - datetime.timedelta(hours=2))
    newest = make_delivery(disabled_endpoint, now)
    middle = make_delivery(endpoint, now - datetime.timedelta(hours=1))
    make_delivery(meridian_endpoint, now)

    resp = admin_client.get(LIST_URL)

    assert resp.status_code == 200
    assert ids(resp) == [str(newest.pk), str(middle.pk), str(oldest.pk)]


@pytest.mark.django_db
def test_delivery_shape(admin_client, endpoint, now):
    delivery = make_delivery(endpoint, now)

    [row] = admin_client.get(LIST_URL).data

    assert row == {
        'id': str(delivery.pk),
        'endpoint': {
            'id': str(endpoint.pk),
            'description': 'Local receiver',
            'url': 'http://localhost:8027/hook',
            'deleted': False,
        },
        'event_id': str(delivery.event_id),
        'event_type': TIMESHEET_SUBMITTED,
        'status': WebhookDelivery.STATUS_SUCCEEDED,
        'attempt_count': 0,
        'created_at': '2026-12-16T09:30:00Z',
        'completed_at': '2026-12-16T09:30:00Z',
        'attempts': [],
    }


@pytest.mark.django_db
def test_attempts_nested_in_order(admin_client, endpoint, now):
    delivery = make_delivery(endpoint, now)
    second = make_attempt(delivery, 2, now + datetime.timedelta(seconds=30), duration_ms=42, response_status=200)
    first = make_attempt(
        delivery, 1, now, duration_ms=3001, error='ConnectError: connection refused',
    )

    [row] = admin_client.get(LIST_URL).data

    assert [a['attempt_number'] for a in row['attempts']] == [1, 2]
    assert row['attempts'][0] == {
        'id': str(first.pk),
        'attempt_number': 1,
        'url': 'http://localhost:8027/hook',
        'sent_at': '2026-12-16T09:30:00Z',
        'duration_ms': 3001,
        'response_status': None,
        'error': 'ConnectError: connection refused',
        'response_body': '',
    }
    assert row['attempts'][1]['id'] == str(second.pk)
    assert row['attempts'][1]['response_status'] == 200


@pytest.mark.django_db
def test_includes_deliveries_to_deleted_endpoints(admin_client, endpoint, now):
    delivery = make_delivery(endpoint, now, status=WebhookDelivery.STATUS_CANCELLED)
    WebhookEndpoint.objects.filter(pk=endpoint.pk).update(deleted_at=now)

    [row] = admin_client.get(LIST_URL).data

    assert row['id'] == str(delivery.pk)
    assert row['endpoint']['deleted'] is True


@pytest.mark.django_db
def test_limited_to_50_most_recent(admin_client, endpoint, now):
    deliveries = [make_delivery(endpoint, now - datetime.timedelta(minutes=i)) for i in range(52)]

    resp = admin_client.get(LIST_URL)

    assert ids(resp) == [str(d.pk) for d in deliveries[:50]]


@pytest.mark.django_db
def test_filters_by_endpoint(admin_client, endpoint, disabled_endpoint, now):
    wanted = make_delivery(endpoint, now)
    make_delivery(disabled_endpoint, now)

    resp = admin_client.get(LIST_URL, {'endpoint': str(endpoint.pk)})

    assert resp.status_code == 200
    assert ids(resp) == [str(wanted.pk)]


@pytest.mark.django_db
def test_filter_by_deleted_endpoint(admin_client, endpoint, disabled_endpoint, now):
    wanted = make_delivery(endpoint, now)
    make_delivery(disabled_endpoint, now)
    WebhookEndpoint.objects.filter(pk=endpoint.pk).update(deleted_at=now)

    resp = admin_client.get(LIST_URL, {'endpoint': str(endpoint.pk)})

    assert ids(resp) == [str(wanted.pk)]


@pytest.mark.django_db
def test_filter_by_other_company_endpoint_is_empty(admin_client, endpoint, meridian_endpoint, now):
    make_delivery(endpoint, now)
    make_delivery(meridian_endpoint, now)

    resp = admin_client.get(LIST_URL, {'endpoint': str(meridian_endpoint.pk)})

    assert resp.status_code == 200
    assert resp.data == []


@pytest.mark.django_db
def test_filter_by_invalid_id_is_400(admin_client):
    resp = admin_client.get(LIST_URL, {'endpoint': 'stub'})

    assert resp.status_code == 400
    assert resp.data == {'endpoint': ['Must be a valid UUID.']}


@pytest.mark.django_db
def test_query_count_does_not_grow_with_rows(admin_client, endpoint, disabled_endpoint, now):
    first = make_delivery(endpoint, now)
    make_attempt(first, 1, now)
    with CaptureQueriesContext(connection) as one_row:
        assert len(admin_client.get(LIST_URL).data) == 1

    for i in range(1, 5):
        delivery = make_delivery(disabled_endpoint if i % 2 else endpoint, now - datetime.timedelta(minutes=i))
        for n in range(1, 4):
            make_attempt(delivery, n, now)
    with CaptureQueriesContext(connection) as many_rows:
        assert len(admin_client.get(LIST_URL).data) == 5

    assert len(many_rows) == len(one_row)


@pytest.mark.django_db
def test_empty_filter_lists_all(admin_client, endpoint, disabled_endpoint, now):
    make_delivery(endpoint, now)
    make_delivery(disabled_endpoint, now)

    resp = admin_client.get(LIST_URL, {'endpoint': ''})

    assert resp.status_code == 200
    assert len(resp.data) == 2
