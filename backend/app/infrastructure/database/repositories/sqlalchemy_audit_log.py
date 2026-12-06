"""SQLAlchemy implementation of the audit log.

It shares the request's session with the repositories, so an entry commits or
rolls back together with the change it describes.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.audit_entry import AuditEntry
from app.domain.repositories.audit_log import AuditLog, AuditPage
from app.domain.value_objects.audit_action import AuditAction
from app.infrastructure.database.models.audit_log_model import AuditLogModel

REQUEST_ID_MAX_LENGTH = 64
LOGIN_FAILURE_RETENTION = timedelta(days=90)


class SqlAlchemyAuditLog(AuditLog):
    def __init__(self, session: AsyncSession, request_id: str | None = None) -> None:
        self._session = session
        # The client may send its own X-Request-ID, of any length.
        self._request_id = request_id[:REQUEST_ID_MAX_LENGTH] if request_id else None

    async def record(self, entry: AuditEntry) -> None:
        if entry.action is AuditAction.AUTH_LOGIN_FAILED:
            cutoff = datetime.now(UTC) - LOGIN_FAILURE_RETENTION
            await self._session.execute(
                delete(AuditLogModel).where(
                    AuditLogModel.action == AuditAction.AUTH_LOGIN_FAILED.value,
                    AuditLogModel.occurred_at < cutoff,
                )
            )

        self._session.add(
            AuditLogModel(
                id=entry.id,
                occurred_at=entry.occurred_at,
                action=entry.action.value,
                actor_id=entry.actor_id,
                actor_email=entry.actor_email,
                target_type=entry.target_type,
                target_id=entry.target_id,
                target_label=entry.target_label,
                details=entry.details,
                request_id=entry.request_id or self._request_id,
            )
        )
        # Flushed now, so a row the database refuses fails this request here
        # rather than at commit, after the response has been built.
        await self._session.flush()

    async def list_page(
        self, limit: int, offset: int, action: AuditAction | None = None
    ) -> AuditPage:
        rows = select(AuditLogModel)
        count = select(func.count()).select_from(AuditLogModel)
        if action is not None:
            rows = rows.where(AuditLogModel.action == action.value)
            count = count.where(AuditLogModel.action == action.value)

        total = await self._session.scalar(count)
        result = await self._session.execute(
            # The id breaks ties between entries of the same instant, so a
            # page does not reshuffle between two requests.
            rows.order_by(AuditLogModel.occurred_at.desc(), AuditLogModel.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return AuditPage(
            items=[self._to_entity(model) for model in result.scalars()],
            total=total or 0,
            limit=limit,
            offset=offset,
        )

    @staticmethod
    def _to_entity(model: AuditLogModel) -> AuditEntry:
        return AuditEntry(
            id=model.id,
            occurred_at=model.occurred_at,
            action=AuditAction(model.action),
            actor_id=model.actor_id,
            actor_email=model.actor_email,
            target_type=model.target_type,
            target_id=model.target_id,
            target_label=model.target_label,
            details=dict(model.details or {}),
            request_id=model.request_id,
        )
