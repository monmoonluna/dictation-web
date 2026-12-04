"""In-memory audit log, for tests and for use cases run without a database."""

from dataclasses import replace

from app.domain.entities.audit_entry import AuditEntry
from app.domain.repositories.audit_log import AuditLog, AuditPage
from app.domain.value_objects.audit_action import AuditAction


class InMemoryAuditLog(AuditLog):
    def __init__(self, request_id: str | None = None) -> None:
        self.entries: list[AuditEntry] = []
        self._request_id = request_id

    async def record(self, entry: AuditEntry) -> None:
        if entry.request_id is None and self._request_id is not None:
            entry = replace(entry, request_id=self._request_id)
        self.entries.append(entry)

    async def list_page(
        self, limit: int, offset: int, action: AuditAction | None = None
    ) -> AuditPage:
        matching = [e for e in self.entries if action is None or e.action is action]
        newest_first = sorted(matching, key=lambda e: (e.occurred_at, e.id), reverse=True)
        return AuditPage(
            items=newest_first[offset : offset + limit],
            total=len(matching),
            limit=limit,
            offset=offset,
        )
