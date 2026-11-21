from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def init_db() -> None:
    from app import models  # noqa: F401  (registers the tables)

    with engine.begin() as conn:
        # Serialise startup between the API and the worker processes.
        conn.execute(text("SELECT pg_advisory_xact_lock(7024671)"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.create_all(conn)
        # create_all skips indexes on tables that already exist.
        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_chunks_document_idx "
                "ON chunks (document_id, idx)"
            )
        )
        # create_all does not add columns to tables that already exist.
        for statement in (
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
            "token_version INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE documents ADD COLUMN IF NOT EXISTS error TEXT",
            "ALTER TABLE documents ADD COLUMN IF NOT EXISTS summary TEXT",
            "ALTER TABLE documents ADD COLUMN IF NOT EXISTS ai_summary TEXT",
            "ALTER TABLE documents ADD COLUMN IF NOT EXISTS summary_status "
            "VARCHAR(16) NOT NULL DEFAULT 'none'",
            "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS kind "
            "VARCHAR(16) NOT NULL DEFAULT 'ingest'",
            "CREATE INDEX IF NOT EXISTS ix_jobs_kind_status_created "
            "ON jobs (kind, status, created_at)",
        ):
            conn.execute(text(statement))
