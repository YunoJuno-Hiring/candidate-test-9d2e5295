"""One pass of the delivery worker (D4): claim each due delivery, send it with
no transaction open, then record the attempt and its outcome.

The webhook_worker management command runs passes in a loop. Tests call
process_due directly, with a fixed `now` and a mock transport.
"""
import logging

from django.utils import timezone

from . import sender, services

logger = logging.getLogger(__name__)

# Deliveries per pass; when a pass is full, the command starts the next at once.
BATCH_SIZE = 50


def process_due(now=None, limit=BATCH_SIZE, *, transport=None, rng=None, should_stop=None):
    """Make one attempt at each due delivery, up to `limit`. Returns how many.

    Leave `now` out outside tests: the clock is then read for each delivery, so
    its lease, its retry time and its signed timestamp are all current however
    long the pass has taken. A test's fixed `now` is used for all three.
    `transport` and `rng` replace the network and the retry jitter, for tests.
    `should_stop` is checked before each claim, so the command can stop
    between deliveries.
    """
    processed = 0
    while processed < limit and not (should_stop and should_stop()):
        delivery = services.claim_due_delivery(now or timezone.now())
        if delivery is None:
            break
        attempt_number = delivery.attempt_count + 1
        # No transaction is open here: nothing is locked while we wait on the network.
        result = sender.send(delivery, attempt_number, now=now, transport=transport)
        delivery = services.record_attempt(delivery, attempt_number, result, now=now or timezone.now(), rng=rng)
        logger.info(
            'Delivery %s (%s) attempt %d: %s -> %s',
            delivery.id, delivery.event_type, attempt_number,
            result.error or result.response_status, delivery.status,
        )
        processed += 1
    return processed
