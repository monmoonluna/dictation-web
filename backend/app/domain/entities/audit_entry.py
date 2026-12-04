"""One line of the audit log (task 7.4): who did what to what, and when.

An entry is a record of something that already happened, so it is frozen and
has no behaviour: there is nothing to change about the past.

It copies what it needs from the actor and the target (`actor_email`,
`target_label`) rather than pointing at them. The log has to stay readable
after a lesson is deleted or an account is renamed, which is also why the
table has no foreign key to `users` or `lessons`.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.domain.value_objects.audit_action import AuditAction

LABEL_MAX_LENGTH = 255


def _label(value: str | None) -> str | None:
    return value[:LABEL_MAX_LENGTH] if value else None


@dataclass(frozen=True)
class AuditEntry:
    id: UUID
    occurred_at: datetime
    action: AuditAction
    actor_id: UUID | None
    actor_email: str | None
    target_type: str
    target_id: UUID | None
    target_label: str | None
    details: dict[str, Any] = field(default_factory=dict)
    request_id: str | None = None

    @classmethod
    def of(
        cls,
        action: AuditAction,
        *,
        actor_id: UUID | None,
        actor_email: str | None,
        target_id: UUID | None,
        target_label: str | None,
        details: dict[str, Any] | None = None,
    ) -> "AuditEntry":
        """A new entry, stamped now. The target's type is the action's prefix."""
        return cls(
            id=uuid.uuid4(),
            occurred_at=datetime.now(UTC),
            action=action,
            actor_id=actor_id,
            actor_email=_label(actor_email),
            target_type=action.value.split(".", 1)[0],
            target_id=target_id,
            target_label=_label(target_label),
            details=details or {},
        )
