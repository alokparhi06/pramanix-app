"""control_outbox writer: events for the Product Admin, delivered by control_link.flush_outbox."""
from __future__ import annotations

from .models import ControlOutbox, OutboxType


def enqueue(type: str, payload: dict) -> ControlOutbox:  # noqa: A002 - name fixed by the module contract
    if type not in OutboxType.values:
        raise ValueError(f"Unknown control outbox type {type!r}")
    return ControlOutbox.objects.create(type=type, payload=payload or {})
