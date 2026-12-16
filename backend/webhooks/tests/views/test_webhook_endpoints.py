import datetime

import pytest
from django.utils import timezone

from webhooks.models import WebhookEndpoint

LIST_URL = '/api/webhook-endpoints/'


def detail_url(endpoint):
    return f'/api/webhook-endpoints/{endpoint.pk}/'


def create_body(**overrides):
    body = {
        'url': 'https://example.com/hook',
        'description': 'Ops',
        'event_type': 'timesheet.submitted',
    }
    body.update(overrides)
    return body


@pytest.mark.django_db
def test_requires_auth(api_client):
    assert api_client.get(LIST_URL).status_code == 401


@pytest.mark.django_db
def test_non_admins_get_404(freelancer_client, endpoint):
    assert freelancer_client.get(LIST_URL).status_code == 404
    assert freelancer_client.post(LIST_URL, create_body(), format='json').status_code == 404
    assert freelancer_client.get(detail_url(endpoint)).status_code == 404
    assert freelancer_client.patch(detail_url(endpoint), {'description': 'x'}, format='json').status_code == 404
    assert freelancer_client.delete(detail_url(endpoint)).status_code == 404
    assert not WebhookEndpoint.objects.exclude(pk=endpoint.pk).exists()
    endpoint.refresh_from_db()
    assert endpoint.description == 'Local receiver'
    assert endpoint.deleted_at is None


@pytest.mark.django_db
def test_list_returns_own_company_endpoints_newest_first(admin_client, endpoint, disabled_endpoint, meridian_endpoint):
    WebhookEndpoint.objects.filter(pk=endpoint.pk).update(created_at=timezone.now() - datetime.timedelta(days=1))
    deleted = WebhookEndpoint.objects.create(
        company=endpoint.company, event_type='timesheet.submitted', url='https://example.com/gone',
        deleted_at=timezone.now(),
    )

    resp = admin_client.get(LIST_URL)

    assert resp.status_code == 200
    ids = [e['id'] for e in resp.data]
    assert ids == [str(disabled_endpoint.pk), str(endpoint.pk)]
    assert str(deleted.pk) not in ids
    assert str(meridian_endpoint.pk) not in ids


@pytest.mark.django_db
def test_list_omits_secret(admin_client, endpoint):
    resp = admin_client.get(LIST_URL)
    assert 'secret' not in resp.data[0]
    assert resp.data[0]['event_type'] == 'timesheet.submitted'
    assert resp.data[0]['status'] == 'active'


@pytest.mark.django_db
def test_create_endpoint(admin_client, admin_user, meridian):
    resp = admin_client.post(
        LIST_URL, create_body(company=meridian.id, secret='whsec_mine'), format='json'
    )

    assert resp.status_code == 201
    endpoint = WebhookEndpoint.objects.get(pk=resp.data['id'])
    assert endpoint.company == admin_user.company_admin.company
    assert endpoint.created_by == admin_user
    assert endpoint.url == 'https://example.com/hook'
    assert endpoint.description == 'Ops'
    assert endpoint.status == WebhookEndpoint.STATUS_ACTIVE
    assert endpoint.secret != 'whsec_mine'
    assert resp.data['secret'] == endpoint.secret


@pytest.mark.django_db
def test_create_disabled_endpoint(admin_client):
    resp = admin_client.post(
        LIST_URL, create_body(status='disabled', disabled_detail='Not live yet'), format='json'
    )
    assert resp.status_code == 201
    assert resp.data['status'] == 'disabled'
    assert resp.data['disabled_reason'] == 'manual'
    assert resp.data['disabled_detail'] == 'Not live yet'


@pytest.mark.django_db
@pytest.mark.parametrize('url', ['ftp://example.com/hook', 'not a url'])
def test_create_rejects_invalid_url(admin_client, url):
    resp = admin_client.post(LIST_URL, create_body(url=url), format='json')
    assert resp.status_code == 400
    assert 'url' in resp.data
    assert not WebhookEndpoint.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize('event_type', [None, 'webhook.test', 'contract.created'])
def test_create_rejects_bad_event_type(admin_client, event_type):
    body = create_body(event_type=event_type)
    if event_type is None:
        del body['event_type']
    resp = admin_client.post(LIST_URL, body, format='json')
    assert resp.status_code == 400
    assert 'event_type' in resp.data


@pytest.mark.django_db
def test_detail_includes_secret(admin_client, endpoint):
    resp = admin_client.get(detail_url(endpoint))
    assert resp.status_code == 200
    assert resp.data['id'] == str(endpoint.pk)
    assert resp.data['secret'] == endpoint.secret


@pytest.mark.django_db
def test_other_company_endpoint_is_404(meridian_admin_client, endpoint):
    assert meridian_admin_client.get(detail_url(endpoint)).status_code == 404
    resp = meridian_admin_client.patch(detail_url(endpoint), {'description': 'Hijacked'}, format='json')
    assert resp.status_code == 404
    assert resp.data == {'detail': 'Not found.'}
    assert meridian_admin_client.delete(detail_url(endpoint)).status_code == 404
    endpoint.refresh_from_db()
    assert endpoint.description == 'Local receiver'
    assert endpoint.deleted_at is None


@pytest.mark.django_db
def test_deleted_endpoint_is_404(admin_client, endpoint):
    endpoint.deleted_at = timezone.now()
    endpoint.save()
    assert admin_client.get(detail_url(endpoint)).status_code == 404
    assert admin_client.patch(detail_url(endpoint), {'description': 'x'}, format='json').status_code == 404


@pytest.mark.django_db
def test_patch_updates_url_and_description(admin_client, endpoint):
    resp = admin_client.patch(
        detail_url(endpoint), {'url': 'https://example.com/new', 'description': 'New'}, format='json'
    )
    assert resp.status_code == 200
    assert resp.data['url'] == 'https://example.com/new'
    assert resp.data['secret'] == endpoint.secret
    endpoint.refresh_from_db()
    assert endpoint.description == 'New'


@pytest.mark.django_db
def test_patch_disable_and_enable(admin_client, endpoint):
    created_changed_at = endpoint.status_changed_at

    resp = admin_client.patch(
        detail_url(endpoint), {'status': 'disabled', 'disabled_detail': 'Maintenance'}, format='json'
    )
    assert resp.status_code == 200
    assert resp.data['disabled_reason'] == 'manual'
    assert resp.data['disabled_detail'] == 'Maintenance'
    endpoint.refresh_from_db()
    disabled_changed_at = endpoint.status_changed_at
    assert disabled_changed_at > created_changed_at

    resp = admin_client.patch(detail_url(endpoint), {'status': 'active'}, format='json')
    assert resp.status_code == 200
    assert resp.data['status'] == 'active'
    assert resp.data['disabled_reason'] is None
    assert resp.data['disabled_detail'] == ''
    endpoint.refresh_from_db()
    assert endpoint.status_changed_at > disabled_changed_at


@pytest.mark.django_db
def test_patch_cannot_change_event_type(admin_client, endpoint):
    resp = admin_client.patch(detail_url(endpoint), {'event_type': 'webhook.test'}, format='json')
    assert resp.status_code == 400
    assert 'event_type' in resp.data

    resp = admin_client.patch(detail_url(endpoint), {'event_type': 'timesheet.submitted'}, format='json')
    assert resp.status_code == 200


@pytest.mark.django_db
def test_patch_cannot_edit_detail_of_failing_endpoint(admin_client, failing_endpoint):
    original = failing_endpoint.disabled_detail

    resp = admin_client.patch(detail_url(failing_endpoint), {'disabled_detail': 'Nothing to see'}, format='json')
    assert resp.status_code == 400
    assert 'disabled_detail' in resp.data

    resp = admin_client.patch(
        detail_url(failing_endpoint), {'description': 'Broken one', 'disabled_detail': original}, format='json'
    )
    assert resp.status_code == 200

    resp = admin_client.patch(
        detail_url(failing_endpoint), {'status': 'active', 'disabled_detail': original}, format='json'
    )
    assert resp.status_code == 200
    assert resp.data['status'] == 'active'
    assert resp.data['disabled_detail'] == ''


@pytest.mark.django_db
def test_patch_ignores_secret(admin_client, endpoint):
    secret = endpoint.secret
    resp = admin_client.patch(detail_url(endpoint), {'secret': 'whsec_mine'}, format='json')
    assert resp.status_code == 200
    endpoint.refresh_from_db()
    assert endpoint.secret == secret


@pytest.mark.django_db
def test_delete_soft_deletes(admin_client, endpoint):
    resp = admin_client.delete(detail_url(endpoint))
    assert resp.status_code == 204
    stored = WebhookEndpoint.all_objects.get(pk=endpoint.pk)
    assert stored.deleted_at is not None
    assert admin_client.get(detail_url(endpoint)).status_code == 404


@pytest.mark.django_db
def test_patch_rejects_invalid_url(admin_client, endpoint):
    resp = admin_client.patch(detail_url(endpoint), {'url': 'ftp://example.com/hook'}, format='json')
    assert resp.status_code == 400
    assert 'url' in resp.data
    endpoint.refresh_from_db()
    assert endpoint.url == 'http://localhost:8027/hook'


@pytest.mark.django_db
def test_non_uuid_id_is_json_404(admin_client):
    resp = admin_client.delete('/api/webhook-endpoints/stub/')
    assert resp.status_code == 404
    assert resp.data == {'detail': 'Not found.'}
