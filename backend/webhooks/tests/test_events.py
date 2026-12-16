from webhooks.events import ENDPOINT_EVENT_TYPES, EVENT_TYPES


def test_registry_has_timesheet_submitted_and_webhook_test():
    assert EVENT_TYPES == {'timesheet.submitted': 1, 'webhook.test': 1}


def test_endpoint_event_types_exclude_webhook_test():
    assert ENDPOINT_EVENT_TYPES == ['timesheet.submitted']
