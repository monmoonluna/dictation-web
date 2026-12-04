"""Seed a development user in the database for manual API and smoke testing."""

import argparse
import asyncio
import sys
import uuid

from sqlalchemy import select

from app.infrastructure.config.settings import get_settings
from app.infrastructure.database.models.user_model import UserModel
from app.infrastructure.database.session import get_session_factory


async def _seed_user(email: str, full_name: str) -> uuid.UUID:
    settings = get_settings()
    if settings.app_env not in {"development", "test"}:
        raise RuntimeError(
            f"Refusing to seed dev user when APP_ENV={settings.app_env!r} "
            "(allowed: development, test)."
        )

    session_factory = get_session_factory()
    async with session_factory() as session:
        existing = await session.scalar(select(UserModel).where(UserModel.email == email))
        if existing is not None:
            return existing.id

        user = UserModel(
            id=uuid.uuid4(),
            email=email,
            hashed_password="dev-placeholder-not-for-login",
            full_name=full_name,
            is_active=True,
        )
        session.add(user)
        await session.commit()
        return user.id


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or fetch a dev user UUID.")
    parser.add_argument("--email", default="dev@example.com")
    parser.add_argument("--name", default="Dev Learner")
    args = parser.parse_args()

    try:
        user_id = asyncio.run(_seed_user(args.email, args.name))
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    print(str(user_id))


if __name__ == "__main__":
    main()
