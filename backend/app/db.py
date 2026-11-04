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
