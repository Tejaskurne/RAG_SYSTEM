from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Chunk
from app.services.embed import embed_texts

CANDIDATES = 30
RRF_K = 60

SEARCH_SQL = text(
    """
    WITH vec AS (
        SELECT id,
               row_number() OVER (ORDER BY embedding <=> CAST(:qv AS vector)) AS rn
        FROM chunks
        WHERE user_id = :uid
        ORDER BY embedding <=> CAST(:qv AS vector)
        LIMIT :candidates
    ),
    kw AS (
        SELECT id,
               row_number() OVER (
                   ORDER BY ts_rank_cd(tsv, websearch_to_tsquery('english', :q)) DESC
               ) AS rn
        FROM chunks
        WHERE user_id = :uid
          AND tsv @@ websearch_to_tsquery('english', :q)
        ORDER BY ts_rank_cd(tsv, websearch_to_tsquery('english', :q)) DESC
        LIMIT :candidates
    ),
    fused AS (
        SELECT id, sum(1.0 / (:rrf_k + rn)) AS score
        FROM (SELECT id, rn FROM vec UNION ALL SELECT id, rn FROM kw) ranked
        GROUP BY id
    )
    SELECT c.id, c.content, c.page, c.document_id, d.filename, f.score
    FROM fused f
    JOIN chunks c ON c.id = f.id
    JOIN documents d ON d.id = c.document_id
    ORDER BY f.score DESC
    LIMIT :limit
    """
)


@dataclass(frozen=True)
class ChunkHit:
    id: int
    content: str
    page: int | None
    document_id: UUID
    filename: str
    score: float


def hybrid_search(
    db: Session, user_id: UUID, query: str, limit: int = 6
) -> list[ChunkHit]:
    # Skip the model load when the user has nothing to search.
    if db.scalar(select(Chunk.id).where(Chunk.user_id == user_id).limit(1)) is None:
        return []

    query_vector = embed_texts([query])[0]
    rows = db.execute(
        SEARCH_SQL,
        {
            "qv": str(query_vector),
            "q": query,
            "uid": user_id,
            "candidates": CANDIDATES,
            "rrf_k": RRF_K,
            "limit": limit,
        },
    ).all()
    return [
        ChunkHit(
            id=row.id,
            content=row.content,
            page=row.page,
            document_id=row.document_id,
            filename=row.filename,
            score=float(row.score),
        )
        for row in rows
    ]
