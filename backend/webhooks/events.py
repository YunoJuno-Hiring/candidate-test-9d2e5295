# The event registry: every event type the system can send, with the current
# version of its payload schema (D5). Adding an event type starts here.

TIMESHEET_SUBMITTED = 'timesheet.submitted'
WEBHOOK_TEST = 'webhook.test'

EVENT_TYPES = {
    TIMESHEET_SUBMITTED: 1,
    WEBHOOK_TEST: 1,
}

# The event types an endpoint can be created for (D8). Test events can be sent
# to any endpoint, so they aren't one of them.
ENDPOINT_EVENT_TYPES = [t for t in EVENT_TYPES if t != WEBHOOK_TEST]
ENDPOINT_EVENT_TYPE_CHOICES = [(t, t) for t in ENDPOINT_EVENT_TYPES]

# Every event type, for the event type recorded on a delivery.
EVENT_TYPE_CHOICES = [(t, t) for t in EVENT_TYPES]
