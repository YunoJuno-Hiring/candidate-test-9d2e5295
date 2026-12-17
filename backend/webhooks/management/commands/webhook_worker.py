"""The webhook delivery worker (D4): `manage.py webhook_worker`, or `task worker`.

Loops over worker.process_due, sleeping between passes when there is nothing
more to do. SIGINT or SIGTERM lets the delivery in hand finish, then exits.
"""
import logging
import signal
import threading

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from webhooks import worker

logger = logging.getLogger('webhooks.worker')

# Seconds to wait after a pass that wasn't full (D4).
POLL_INTERVAL = 2


class Command(BaseCommand):
    help = 'Send due webhook deliveries, in a loop or (with --once) in one pass.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='Run one pass, then exit.')

    def handle(self, *args, once=False, **options):
        restore_logging = self._log_to_stdout()
        try:
            if once:
                count = worker.process_due()
                self.stdout.write(f"Processed {count} {'delivery' if count == 1 else 'deliveries'}.")
            else:
                self._loop()
        finally:
            restore_logging()

    def _loop(self):
        stop = threading.Event()

        def request_stop(signum, frame):
            stop.set()

        previous = {sig: signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM)}
        self.stdout.write(f'Webhook worker running; polling every {POLL_INTERVAL}s. Ctrl-C to stop.')
        try:
            while not stop.is_set():
                # Django recycles broken or stale connections only between web
                # requests; do it between passes, so the worker reconnects
                # after the database restarts.
                close_old_connections()
                try:
                    count = worker.process_due(should_stop=stop.is_set)
                except Exception:
                    # A bug or a database outage, not a receiver failure (the
                    # sender never raises for those). The claimed delivery
                    # falls due again when its lease runs out; keep going.
                    logger.exception('Worker pass failed; trying again shortly.')
                    count = 0
                if count < worker.BATCH_SIZE:
                    stop.wait(POLL_INTERVAL)
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
        self.stdout.write('Webhook worker stopped.')

    def _log_to_stdout(self):
        """Show the worker's log lines (the project has no LOGGING setting).
        Returns a function that undoes it."""
        if logger.handlers:
            return lambda: None
        handler = logging.StreamHandler(self.stdout)
        handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
        previous_level = logger.level
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)

        def restore():
            logger.removeHandler(handler)
            logger.setLevel(previous_level)

        return restore
