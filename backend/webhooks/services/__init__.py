"""The webhooks service layer: every change to webhook state goes through here.

Split by the lifecycle each module owns:
- endpoints: creating, editing, enabling, disabling and deleting endpoints.
- deliveries (change 04): emitting events and every delivery transition; the
  only code that touches the queue table (D2).

Callers import the package and use `services.<function>`.
"""
from .endpoints import (
    create_endpoint,
    delete_endpoint,
    disable_endpoint,
    enable_endpoint,
    update_endpoint,
)

__all__ = [
    'create_endpoint',
    'delete_endpoint',
    'disable_endpoint',
    'enable_endpoint',
    'update_endpoint',
]
