"""The webhook_worker command, with process_due replaced: no database, no HTTP."""
import io
import logging
import signal

import pytest
from django.core.management import call_command

from webhooks import worker
from webhooks.management.commands import webhook_worker


@pytest.fixture(autouse=True)
def no_database(monkeypatch):
    """The loop drops stale connections before each pass; these tests have none."""
    monkeypatch.setattr(webhook_worker, 'close_old_connections', lambda: None)


def _stop_as_sigterm_would():
    """Call the SIGTERM handler the command installed. If it installed none,
    this raises TypeError instead of killing the test run."""
    signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)


def test_once_runs_one_pass(monkeypatch):
    calls = []
    monkeypatch.setattr(worker, 'process_due', lambda **kwargs: calls.append(kwargs) or 2)
    out = io.StringIO()

    call_command('webhook_worker', '--once', stdout=out)

    assert len(calls) == 1
    assert 'Processed 2 deliveries.' in out.getvalue()


def test_loop_stops_on_sigterm(monkeypatch):
    original = signal.getsignal(signal.SIGTERM)
    seen = []

    def process_due(should_stop, **kwargs):
        if len(seen) > 3:
            pytest.fail('the loop did not stop')
        seen.append(should_stop())
        _stop_as_sigterm_would()
        # The delivery in hand is finished before the loop notices.
        seen.append(should_stop())
        return 0

    monkeypatch.setattr(worker, 'process_due', process_due)

    call_command('webhook_worker', stdout=io.StringIO())

    assert seen == [False, True]
    assert signal.getsignal(signal.SIGTERM) == original


def test_loop_continues_after_error(monkeypatch, caplog):
    monkeypatch.setattr(webhook_worker, 'POLL_INTERVAL', 0)
    passes = []
    reconnects = []
    monkeypatch.setattr(webhook_worker, 'close_old_connections', lambda: reconnects.append(len(passes)))

    def process_due(should_stop, **kwargs):
        passes.append(1)
        if len(passes) == 1:
            raise RuntimeError('boom')
        if len(passes) > 3:
            pytest.fail('the loop did not stop')
        _stop_as_sigterm_would()
        return 0

    monkeypatch.setattr(worker, 'process_due', process_due)

    with caplog.at_level(logging.ERROR, logger='webhooks.worker'):
        call_command('webhook_worker', stdout=io.StringIO())

    assert len(passes) == 2
    # Broken connections are dropped before every pass, including the one after the error.
    assert reconnects == [0, 1]
    [record] = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert 'boom' in record.exc_text or 'boom' in str(record.exc_info[1])
