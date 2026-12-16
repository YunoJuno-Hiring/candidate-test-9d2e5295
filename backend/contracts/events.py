"""The webhook events contracts emits (D5).

Contracts describes its own objects; webhooks only queues and sends them, and
knows nothing about timesheets. The dependency runs one way: contracts ->
webhooks.
"""
from webhooks import services
from webhooks.events import TIMESHEET_SUBMITTED


def timesheet_entry_data(entry):
    """The event's `data`: a snapshot of the entry, without the contract's
    daily rate or any email addresses (D5)."""
    freelancer = entry.contract.freelancer
    return {
        'timesheet_entry': {
            'id': entry.pk,
            'contract_id': entry.contract_id,
            'freelancer': {'id': freelancer.pk, 'name': freelancer.name},
            'date': entry.date.isoformat(),
            # A decimal string, as the API returns it, to avoid float rounding.
            'hours': f'{entry.hours:.2f}',
            'status': entry.status,
        }
    }


def emit_timesheet_submitted(entry, now=None):
    """Emit timesheet.submitted for an entry that has just moved into
    `submitted`. Call it inside the transaction that saves the entry."""
    return services.emit_event(
        entry.contract.company, TIMESHEET_SUBMITTED, timesheet_entry_data(entry), now=now
    )
