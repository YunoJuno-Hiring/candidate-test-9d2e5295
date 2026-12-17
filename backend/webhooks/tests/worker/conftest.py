import pytest

from webhooks import worker
from webhooks.models import WebhookDeliveryQueue


@pytest.fixture
def run_attempts(receiver, jitter):
    """run_attempts(delivery, count, start): make up to `count` attempts at the
    delivery, each at the moment it falls due (no jitter), with the receiver
    answering however it was set up. Returns the time of the last attempt."""

    def run(delivery, count, start):
        at = last = start
        for _ in range(count):
            assert worker.process_due(now=at, transport=receiver.transport, rng=jitter(1.0)) == 1
            last = at
            entry = WebhookDeliveryQueue.objects.filter(delivery=delivery).first()
            if entry is None:
                break
            at = entry.next_attempt_at
        return last

    return run
