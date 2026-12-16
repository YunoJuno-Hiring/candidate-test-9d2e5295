import pytest

from webhooks import services
from webhooks.models import WebhookEndpoint


@pytest.mark.django_db
def test_sets_deleted_at_and_hides_endpoint(endpoint, now):
    services.delete_endpoint(endpoint, now=now)
    assert not WebhookEndpoint.objects.filter(pk=endpoint.pk).exists()
    stored = WebhookEndpoint.all_objects.get(pk=endpoint.pk)
    assert stored.deleted_at == now
    assert stored.status == WebhookEndpoint.STATUS_ACTIVE
