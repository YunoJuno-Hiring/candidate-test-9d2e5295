"""Every change to a webhook endpoint's state goes through these functions.

Views and the worker call them; they don't change model state themselves.
Each function that changes an existing endpoint locks its row and works on a
fresh copy, so concurrent changes (an admin's edit, the worker's auto-disable)
can't overwrite each other. Callers use the returned instance.
"""
from django.db import transaction
from django.utils import timezone

from ..models import WebhookEndpoint
from .deliveries import cancel_pending_deliveries


def _lock(endpoint):
    """Re-read the endpoint with a row lock. Call inside transaction.atomic()."""
    return WebhookEndpoint.all_objects.select_for_update().get(pk=endpoint.pk)


def create_endpoint(company, created_by, url, event_type, description='',
                    status=WebhookEndpoint.STATUS_ACTIVE, disabled_detail='', now=None):
    now = now or timezone.now()
    endpoint = WebhookEndpoint(
        company=company,
        created_by=created_by,
        url=url,
        event_type=event_type,
        description=description,
        status=status,
        status_changed_at=now,
    )
    if status == WebhookEndpoint.STATUS_DISABLED:
        endpoint.disabled_reason = WebhookEndpoint.DISABLED_REASON_MANUAL
        endpoint.disabled_detail = disabled_detail
    endpoint.save()
    return endpoint


def update_endpoint(endpoint, now=None, **changes):
    """Apply an admin's edit. `changes` may hold url, description, status and disabled_detail."""
    with transaction.atomic():
        endpoint = _lock(endpoint)
        for field in ('url', 'description'):
            if field in changes:
                setattr(endpoint, field, changes[field])
        endpoint.save()

        new_status = changes.get('status', endpoint.status)
        if new_status == WebhookEndpoint.STATUS_DISABLED and endpoint.status == WebhookEndpoint.STATUS_ACTIVE:
            endpoint = disable_endpoint(
                endpoint, WebhookEndpoint.DISABLED_REASON_MANUAL,
                detail=changes.get('disabled_detail', ''), now=now,
            )
        elif new_status == WebhookEndpoint.STATUS_ACTIVE and endpoint.status == WebhookEndpoint.STATUS_DISABLED:
            endpoint = enable_endpoint(endpoint, now=now)
        elif (
            endpoint.disabled_reason == WebhookEndpoint.DISABLED_REASON_MANUAL
            and 'disabled_detail' in changes
        ):
            endpoint.disabled_detail = changes['disabled_detail']
            endpoint.save()
    return endpoint


def disable_endpoint(endpoint, reason, detail='', now=None):
    """Stop the endpoint receiving events and cancel its pending deliveries (D3).

    Does nothing if it is already disabled, so a test event queued on a
    disabled endpoint survives a repeated disable.
    """
    now = now or timezone.now()
    with transaction.atomic():
        endpoint = _lock(endpoint)
        if endpoint.status == WebhookEndpoint.STATUS_DISABLED:
            return endpoint
        endpoint.status = WebhookEndpoint.STATUS_DISABLED
        endpoint.status_changed_at = now
        endpoint.disabled_reason = reason
        endpoint.disabled_detail = detail
        endpoint.save()
        cancel_pending_deliveries(endpoint, now=now)
    return endpoint


def enable_endpoint(endpoint, now=None):
    """Make the endpoint active again. Does nothing if it is already active."""
    with transaction.atomic():
        endpoint = _lock(endpoint)
        if endpoint.status == WebhookEndpoint.STATUS_ACTIVE:
            return endpoint
        endpoint.status = WebhookEndpoint.STATUS_ACTIVE
        endpoint.status_changed_at = now or timezone.now()
        endpoint.disabled_reason = None
        endpoint.disabled_detail = ''
        endpoint.save()
    return endpoint


def delete_endpoint(endpoint, now=None):
    """Soft delete: hide the endpoint and cancel its pending deliveries, keeping its history."""
    now = now or timezone.now()
    with transaction.atomic():
        endpoint = _lock(endpoint)
        endpoint.deleted_at = now
        endpoint.save()
        cancel_pending_deliveries(endpoint, now=now)
    return endpoint
