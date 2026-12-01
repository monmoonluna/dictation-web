import uuid

from sqlalchemy import Float, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.value_objects.difficulty import Difficulty
from app.infrastructure.database.base import Base


class UserSettingsModel(Base):
    __tablename__ = "user_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )

    playback_speed: Mapped[float] = mapped_column(
        Float,
        default=1.0,
        server_default="1.0",
        nullable=False,
    )

    difficulty: Mapped[str] = mapped_column(
        String(20),
        default=Difficulty.NORMAL.value,
        server_default=Difficulty.NORMAL.value,
        nullable=False,
    )
