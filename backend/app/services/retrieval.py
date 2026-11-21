import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Chunk, Document
from app.services.embed import embed_texts

CANDIDATES = 30
RRF_K = 60
# HNSW scans only this many neighbours, so other users' chunks can crowd out
# the user's own. Raise it before the user_id filter is applied.
EF_SEARCH = 200
# Keep only word characters before stemming; the lexemes become to_tsquery syntax.
WORD = re.compile(r"[^\w\s]")
OVERVIEW = re.compile(
    r"\b(summar\w*|overview|main points|what is this|what's this|document)\b",
    re.IGNORECASE,
)

SEARCH_SQL = text(
    """
    WITH terms AS (
        SELECT word
        FROM unnest(tsvector_to_array(to_tsvector('english', :q))) AS word
    ),
    df AS (
        SELECT t.word, (
            SELECT count(*) FROM chunks c
            WHERE c.user_id = :uid
              AND c.tsv @@ to_tsquery('english', quote_literal(t.word))
        ) AS n
        FROM terms t
    ),
    -- OR-matching common words turns the keyword leg into noise, so keep the
    -- rarest few terms only. A short query keeps all of them.
    q AS (
        SELECT to_tsquery(
            'english',
            coalesce(string_agg(quote_literal(word), ' | '), 'zzzz')
        ) AS tsq
        FROM (SELECT word FROM df ORDER BY n, word LIMIT 6) rare
    ),
    vec AS (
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
                   ORDER BY ts_rank_cd(tsv, q.tsq) DESC
               ) AS rn
        FROM chunks, q
        WHERE user_id = :uid
          AND tsv @@ q.tsq
        ORDER BY ts_rank_cd(tsv, q.tsq) DESC
        LIMIT :candidates
    ),
    fused AS (
        SELECT id, sum(1.0 / (:rrf_k + rn)) AS score
        FROM (SELECT id, rn FROM vec UNION ALL SELECT id, rn FROM kw) ranked
        GROUP BY id
    )
    SELECT c.id, c.idx, c.content, c.page, c.document_id, d.filename, f.score
    FROM fused f
    JOIN chunks c ON c.id = f.id
    JOIN documents d ON d.id = c.document_id
    ORDER BY f.score DESC
    LIMIT :fetch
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


def _with_neighbours(db: Session, user_id: UUID, row) -> str:
    # One chunk on its own often cuts the sentence that answers the question.
    contents = db.scalars(
        select(Chunk.content)
        .where(
            Chunk.user_id == user_id,
            Chunk.document_id == row.document_id,
            Chunk.idx.between(row.idx - 1, row.idx + 1),
        )
        .order_by(Chunk.idx)
    ).all()
    return "\n".join(contents)


def wants_overview(query: str) -> bool:
    return OVERVIEW.search(query) is not None


def overview_hits(db: Session, user_id: UUID, limit: int = 5) -> list[ChunkHit]:
    documents = db.scalars(
        select(Document)
        .where(
            Document.user_id == user_id,
            Document.summary_status != "none",
        )
        .order_by(Document.created_at.desc())
        .limit(limit)
    ).all()
    hits: list[ChunkHit] = []
    for number, document in enumerate(documents, start=1):
        summary = document.ai_summary or document.summary
        if not summary:
            continue
        hits.append(
            ChunkHit(
                id=-number,
                content=summary,
                page=None,
                document_id=document.id,
                filename=document.filename,
                score=0.0,
            )
        )
    return hits


def hybrid_search(
    db: Session, user_id: UUID, query: str, limit: int = 6
) -> list[ChunkHit]:
    # Skip the model load when the user has nothing to search.
    if db.scalar(select(Chunk.id).where(Chunk.user_id == user_id).limit(1)) is None:
        return []

    query_vector = embed_texts([query])[0]
    # Session already has a transaction open, so SET LOCAL applies to this query.
    db.execute(text(f"SET LOCAL hnsw.ef_search = {EF_SEARCH}"))
    rows = db.execute(
        SEARCH_SQL,
        {
            "qv": str(query_vector),
            "q": WORD.sub(" ", query),
            "uid": user_id,
            "candidates": CANDIDATES,
            "rrf_k": RRF_K,
            # Over-fetch so dropping overlapping windows can still fill the limit.
            "fetch": limit * 2,
        },
    ).all()
    hits: list[ChunkHit] = []
    seen: list[tuple[UUID, int]] = []
    for row in rows:
        # Neighbour windows of adjacent hits are duplicates; keep the best one.
        if any(
            row.document_id == document_id and abs(row.idx - idx) <= 1
            for document_id, idx in seen
        ):
            continue
        seen.append((row.document_id, row.idx))
        hits.append(
            ChunkHit(
                id=row.id,
                content=_with_neighbours(db, user_id, row),
                page=row.page,
                document_id=row.document_id,
                filename=row.filename,
                score=float(row.score),
            )
        )
    return hits[:limit]
