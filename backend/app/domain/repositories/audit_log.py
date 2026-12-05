"""Audit log contract (task 7.4).

Deliberately **not** a `BaseRepository`: that port promises `update` and
`delete`, and a log that can be edited proves nothing. This one can be written
to and read from, and that is all an adapter is allowed to offer.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.domain.entities.audit_entry import AuditEntry
from app.domain.value_objects.audit_action import AuditAction


@dataclass(frozen=True)
class AuditPage:
    items: list[AuditEntry]
    total: int
    limit: int
    offset: int


class AuditLog(ABC):
    """Append and read audit entries, with adapter-owned login-failure retention.

    Adapters may prune expired `auth.login_failed` entries according to the
    configured retention policy; other actions remain append-only.
    """

    @abstractmethod
    async def record(self, entry: AuditEntry) -> None:
        """Append the entry.

        An adapter writes it in the same transaction as the change it
        describes: if the change is rolled back the entry goes with it, and if
        the entry cannot be written the change does not happen either.
        """

    @abstractmethod
    async def list_page(
        self, limit: int, offset: int, action: AuditAction | None = None
    ) -> AuditPage:
        """One page, newest first, optionally only one action.

        `total` ignores limit/offset and respects `action`.
        """
