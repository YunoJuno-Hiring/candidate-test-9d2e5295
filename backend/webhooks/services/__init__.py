"""The webhooks service layer: every change to webhook state goes through here.

Split by the lifecycle each module owns:
- endpoints: creating, editing, enabling, disabling and deleting endpoints.
- deliveries: emitting events and every delivery transition; the
  only code that touches the queue table (D2).

Callers import the package and use `services.<function>`.
"""
from .deliveries import (
    cancel_pending_deliveries,
    claim_due_delivery,
    emit_event,
    record_attempt,
    send_test_event,
)
from .endpoints import (
    create_endpoint,
    delete_endpoint,
    disable_endpoint,
    enable_endpoint,
    update_endpoint,
)

__all__ = [
    'cancel_pending_deliveries',
    'claim_due_delivery',
    'create_endpoint',
    'delete_endpoint',
    'disable_endpoint',
    'emit_event',
    'enable_endpoint',
    'record_attempt',
    'send_test_event',
    'update_endpoint',
]
