import pytest

from webhooks.events import TIMESHEET_SUBMITTED
from webhooks.models import WebhookEndpoint


@pytest.fixture
def endpoint(northstar, admin_user):
    return WebhookEndpoint.objects.create(
        company=northstar,
        event_type=TIMESHEET_SUBMITTED,
        url='http://localhost:8027/hook',
        description='Local receiver',
        created_by=admin_user,
    )
