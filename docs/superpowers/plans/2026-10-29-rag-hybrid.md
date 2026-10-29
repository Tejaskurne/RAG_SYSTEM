# Private Hybrid RAG — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the Streamlit demo with a private, multi-user RAG service: Postgres hybrid retrieval, async ingestion, FastAPI, React.

**Architecture:** One Postgres (pgvector + tsvector) holds users, documents, chunks, jobs, and chat. FastAPI serves auth, upload, jobs, chat, and the built React app. A worker process claims jobs from a `jobs` table with `SKIP LOCKED`. Every query is filtered by the user id from the JWT cookie.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, psycopg 3, pgvector, sentence-transformers (MiniLM, 384 dims), OpenRouter, React 18 + Vite + TypeScript, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-10-28-rag-hybrid-design.md`

## Global Constraints

- Postgres 16 with pgvector, container name `RAG_knowledgebase`, database/user/password `rag` for dev.
- Embeddings: `sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions, normalized.
- Uploads: only `.pdf`, `.docx`, `.txt`; max 25 MB.
- Chunks: 800 characters, 150 overlap. Embeddings in batches of 32, inserts in batches of 100.
- Retrieval: top 30 vector + top 30 keyword, RRF `1/(60+rank)`, top 6 to the LLM.
- Auth: argon2id password hash, JWT HS256 in an httpOnly cookie named `session`, 7 days, `SameSite=Lax`.
- Worker: poll every 2 seconds, max 3 attempts per job.
- Every retrieval and document query filters by the user id taken from the JWT, never from the request body.
- No OCR, no website ingestion, no password reset, no streaming, no document sharing.

## Review Focus

1. A filename containing `../`, `..\`, or Unicode must never decide the storage path — the file is stored under a UUID.
2. A question in an empty library, or with no keyword hit, must answer "I don't know…", never 500.
3. A missing, expired, or tampered `session` cookie must return a JSON 401, never 500 and never a redirect.
4. An oversize or wrong-type upload must return 413/400 with a message and leave no partial file behind.
5. A failed or timed-out LLM call must return 502 with a readable message; the question is saved, no empty answer is saved.

---

### Task 1: Postgres container and repo preparation

**Files:**
- Create: `docker-compose.yml`, `.env.example`
- Modify: `.gitignore`
- Delete from git: `temp/private document`, `app/__pycache__/*.pyc`

**Interfaces:**
- Produces: a `db` service reachable at `localhost:5432`, database `rag`.

- [ ] **Step 1: Write `docker-compose.yml` with only the db service**

```yaml
services:
  db:
    image: pgvector/pgvector:pg16
    container_name: RAG_knowledgebase
    environment:
      POSTGRES_DB: rag
      POSTGRES_USER: rag
      POSTGRES_PASSWORD: rag
    ports: ["5432:5432"]
    volumes: [pgdata:/var/lib/postgresql/data]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U rag -d rag"]
      interval: 3s
      timeout: 3s
      retries: 20
volumes:
  pgdata:
```

- [ ] **Step 2: Start it and prove pgvector is available**

Run: `docker compose up -d db`
Run: `docker compose exec db psql -U rag -d rag -c "CREATE EXTENSION IF NOT EXISTS vector;" -c "SELECT extversion FROM pg_extension WHERE extname='vector';"`
Expected: one row with a version number.

- [ ] **Step 3: Update `.gitignore` and untrack private files**

Ignore: `.env`, `venv/`, `env/`, `__pycache__/`, `*.pyc`, `temp/`, `data/`, `node_modules/`, `dist/`, `.pytest_cache/`, `graphify-out/`.
Run: `git rm -r --cached app/__pycache__ "temp/private document"`
Note: private files were removed from history with `git filter-repo` and a force-push.

- [ ] **Step 4: Write `.env.example`**

```
DATABASE_URL=postgresql+psycopg://rag:rag@db:5432/rag
JWT_SECRET=change-me-64-hex-chars
OPENROUTER_API_KEY=
LLM_MODEL=openrouter/auto
STORAGE_DIR=/data
```

- [ ] **Step 5: Commit**

```bash
git add docker-compose.yml .env.example .gitignore
git rm --cached -r app/__pycache__ "temp/private document"
git commit -m "chore: add postgres+pgvector service, ignore private files"
```

---

### Task 2: Backend image, settings, schema, health

**Files:**
- Create: `backend/Dockerfile`, `backend/requirements.txt`, `backend/app/__init__.py`, `backend/app/config.py`, `backend/app/db.py`, `backend/app/models.py`, `backend/app/main.py`, `backend/tests/conftest.py`, `backend/tests/test_health.py`
- Modify: `docker-compose.yml`

**Interfaces:**
- Produces: `settings` (`database_url`, `jwt_secret`, `openrouter_api_key`, `llm_model`, `storage_dir`, `upload_max_bytes`), `Base`, `engine`, `SessionLocal`, `get_db()`, `init_db()`, models `User`, `Conversation`, `Message`, `Document`, `Chunk`, `Job`. Endpoint `GET /api/health -> {"db": "ok"}`.

- [ ] **Step 1: Pin dependencies in `backend/requirements.txt`**

```
fastapi==0.115.6
uvicorn[standard]==0.34.0
sqlalchemy==2.0.36
psycopg[binary]==3.2.3
pgvector==0.3.6
pydantic==2.10.4
pydantic-settings==2.7.0
pyjwt==2.10.1
argon2-cffi==23.1.0
python-multipart==0.0.20
python-docx==1.1.2
pymupdf==1.25.1
sentence-transformers==3.3.1
openai==1.59.3
pytest==8.3.4
httpx==0.28.1
```

- [ ] **Step 2: Write `backend/Dockerfile`**

Base `python:3.12-slim`, install `build-essential` only if the build needs it, `pip install` the requirements with the CPU torch index (`--extra-index-url https://download.pytorch.org/whl/cpu`), copy `app`, create user `app`, `chown /app /data`, `EXPOSE 8000`, default command `uvicorn app.main:app --host 0.0.0.0 --port 8000`.

- [ ] **Step 3: Write the failing health test**

```python
# backend/tests/test_health.py
def test_health_checks_db(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"db": "ok"}
```

`conftest.py` sets `DATABASE_URL` to `.../rag_test` before importing the app, creates `rag_test` with a psycopg autocommit connection to `postgres` if missing, runs `init_db()`, and gives a `TestClient`. Autouse fixture truncates all six tables and clears `STORAGE_DIR`.

- [ ] **Step 4: Run it to see it fail**

Run: `docker compose run --rm backend pytest tests/test_health.py -q`
Expected: import error (no app yet).

- [ ] **Step 5: Write `config.py`, `db.py`, `models.py`, `main.py`**

`config.py`: `Settings(BaseSettings)` with the field names above, `env_file=".env"`, `upload_max_bytes=25*1024*1024`.

`db.py`: `create_engine(settings.database_url, pool_pre_ping=True)`, `SessionLocal`, `Base(DeclarativeBase)`, `get_db` yield, and:

```python
def init_db() -> None:
    with engine.begin() as c:
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)
```

`models.py`: six tables exactly as the spec. Use `UUID(as_uuid=True)` primary keys, `datetime` with `server_default=func.now()`. `Chunk.embedding` is `Vector(384)`; `Chunk.tsv` is `TSVECTOR` with `Computed("to_tsvector('english', content)", persisted=True)`. Table args add the HNSW cosine index on `embedding`, GIN on `tsv`, btree on `chunks.user_id`, `documents.user_id`, and `jobs(status, created_at)`. Every child table uses `ondelete="CASCADE"` for its user/document foreign key.

`main.py`: lifespan calls `init_db()`, `/api/health` runs `SELECT 1`.

- [ ] **Step 6: Add the backend service to Compose**

`depends_on: db: condition: service_healthy`, `env_file: .env`, `volumes: ["./data:/data"]`, `ports: ["8000:8000"]`, build `./backend`.

- [ ] **Step 7: Build and run the test**

Run: `docker compose build backend`
Run: `docker compose run --rm backend pytest tests/test_health.py -q`
Expected: 1 passed.

- [ ] **Step 8: Commit**

```bash
git add backend docker-compose.yml
git commit -m "feat: backend skeleton with pgvector schema and health check"
```

---

### Task 3: Users and auth

**Files:**
- Create: `backend/app/auth.py`, `backend/app/schemas.py`, `backend/app/api/__init__.py`, `backend/app/api/auth.py`, `backend/tests/test_auth.py`
- Modify: `backend/app/main.py`

**Interfaces:**
- Produces: `hash_password(str) -> str`, `verify_password(str, str) -> bool`, `create_token(user_id: UUID) -> str`, `current_user(request: Request, db: Session) -> User` (FastAPI dependency, 401 on bad auth), `set_session_cookie(Response, str)`. Routes `POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`.

- [ ] **Step 1: Write the failing auth tests**

```python
def test_signup_sets_cookie_and_stores_hash(client, db):
    r = client.post("/api/auth/signup", json={"email": "A@Example.com", "password": "correct-horse"})
    assert r.status_code == 201
    assert "session" in r.cookies
    row = db.execute(select(User)).scalar_one()
    assert row.email == "a@example.com"
    assert row.password_hash != "correct-horse"

def test_duplicate_email_409(client): ...
def test_wrong_password_401(client): ...
def test_short_password_422(client): ...
def test_me_without_cookie_401(client):
    assert client.get("/api/auth/me").status_code == 401
def test_tampered_cookie_401(client): ...
def test_logout_clears_cookie(client): ...
```

- [ ] **Step 2: Run and see them fail**

Run: `docker compose run --rm backend pytest tests/test_auth.py -q`
Expected: 404/import errors.

- [ ] **Step 3: Implement**

`auth.py`: one module-level `PasswordHasher()`; `verify_password` catches `VerifyMismatchError` and runs against a dummy hash when the user is missing. JWT with `sub=str(user_id)`, `exp=now+7d`. The dependency reads `request.cookies["session"]`, decodes, loads the user, raises `HTTPException(401)` on any failure.

`api/auth.py`: normalize email with `.strip().lower()`, reject passwords shorter than 8, 409 on `IntegrityError`, set the cookie with `httponly=True, samesite="lax", secure=False` (dev), `max_age=7*24*3600`.

- [ ] **Step 4: Pass**

Run: `docker compose run --rm backend pytest tests/test_auth.py -q`
Expected: all passed.

- [ ] **Step 5: Commit**

```bash
git add backend/app/auth.py backend/app/schemas.py backend/app/api/auth.py backend/app/main.py backend/tests/test_auth.py
git commit -m "feat: email/password signup with argon2 and JWT cookie"
```

---

### Task 4: Upload and queue a job

**Files:**
- Create: `backend/app/storage.py`, `backend/app/api/documents.py`, `backend/tests/test_upload.py`
- Modify: `backend/app/main.py`

**Interfaces:**
- Produces: `save_upload(upload: UploadFile, user_id: UUID, doc_id: UUID) -> StoredFile(path, size, ext)` raising `BadType`/`TooLarge`; `POST /api/ingest/upload -> 202 {"job_id", "document_id"}`.

- [ ] **Step 1: Write the failing upload tests**

```python
def test_upload_txt_creates_document_and_job(auth_client, db):
    r = auth_client.post("/api/ingest/upload", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 202
    body = r.json()
    doc = db.get(Document, UUID(body["document_id"]))
    assert doc.status == "queued"
    assert db.get(Job, UUID(body["job_id"])).status == "queued"
    assert Path(doc.storage_path).is_file()

def test_filename_cannot_escape_storage(auth_client, db):
    auth_client.post("/api/ingest/upload", files={"file": ("../../../evil.txt", b"x", "text/plain")})
    doc = db.execute(select(Document)).scalar_one()
    assert Path(doc.storage_path).resolve().is_relative_to(Path(settings.storage_dir).resolve())
    assert doc.filename == "evil.txt"

def test_wrong_extension_400(auth_client): ...
def test_oversize_413_and_no_file(auth_client, monkeypatch, tmp_path): ...
def test_upload_without_cookie_401(client): ...
```

- [ ] **Step 2: Run and see them fail**

Run: `docker compose run --rm backend pytest tests/test_upload.py -q`

- [ ] **Step 3: Implement**

`storage.py`: keep only `Path(upload.filename).name` for display; the path is `{storage_dir}/{user_id}/{doc_id}{ext}`. Stream the upload in 1 MB blocks, count bytes, unlink and raise `TooLarge` past `settings.upload_max_bytes`. Extension allow-list.

`api/documents.py`: insert `Document(status="queued")` and `Job(status="queued")` in one commit, return 202. Register the router in `main.py`.

- [ ] **Step 4: Pass**

Run: `docker compose run --rm backend pytest tests/test_upload.py -q`
Expected: all passed.

- [ ] **Step 5: Commit**

```bash
git add backend/app/storage.py backend/app/api/documents.py backend/app/main.py backend/tests/test_upload.py
git commit -m "feat: private upload endpoint that queues an ingestion job"
```

---

### Task 5: Extract and chunk

**Files:**
- Create: `backend/app/services/__init__.py`, `backend/app/services/extract.py`, `backend/app/services/chunk.py`, `backend/tests/test_extract.py`, `backend/tests/test_chunk.py`

**Interfaces:**
- Produces: `Page(page: int | None, text: str)`; `extract(path: Path) -> list[Page]` raising `NoTextError` when the total text is under 50 chars; `chunk_pages(pages: list[Page], size: int = 800, overlap: int = 150) -> list[ChunkData]` where `ChunkData(page, idx, content)`.

- [ ] **Step 1: Write the failing tests**

Create fixtures in the test with PyMuPDF and python-docx, not binary files.

```python
def test_pdf_keeps_page_numbers(tmp_path):
    pages = extract(make_pdf(tmp_path, ["first page " * 20, "second page " * 20]))
    assert [p.page for p in pages] == [1, 2]

def test_textless_pdf_raises(tmp_path):
    with pytest.raises(NoTextError, match="no extractable text"):
        extract(make_blank_pdf(tmp_path))

def test_chunks_are_bounded_and_overlap():
    chunks = chunk_pages([Page(1, "word " * 500)])
    assert all(len(c.content) <= 800 for c in chunks)
    assert chunks[1].content[:150] == chunks[0].content[-150:]
```

- [ ] **Step 2: Run and see them fail**

Run: `docker compose run --rm backend pytest tests/test_extract.py tests/test_chunk.py -q`

- [ ] **Step 3: Implement**

`extract.py`: `.pdf` loops `fitz.open(path)` pages and `get_text()`; `.docx` joins non-empty paragraph texts (page `None`); `.txt` reads utf-8 with `errors="replace"`. Total text `< 50` chars raises `NoTextError("no extractable text")`.

`chunk.py`: per page, slide a window of `size` with a `size - overlap` step; strip whitespace; skip empty; `idx` is the running index per document.

- [ ] **Step 4: Pass and commit**

Run: `docker compose run --rm backend pytest tests/test_extract.py tests/test_chunk.py -q`
Expected: all passed.

```bash
git add backend/app/services backend/tests/test_extract.py backend/tests/test_chunk.py
git commit -m "feat: pdf/docx/txt extraction and overlapping chunking"
```

---

### Task 6: Worker pipeline

**Files:**
- Create: `backend/app/services/embed.py`, `backend/app/services/pipeline.py`, `backend/app/worker.py`, `backend/tests/test_pipeline.py`

**Interfaces:**
- Produces: `embed_texts(texts: list[str]) -> list[list[float]]` (lazy model load, normalized, 384 dims); `claim_job(db: Session) -> Job | None`; `process_job(job_id: UUID) -> None` (opens its own `SessionLocal`).

- [ ] **Step 1: Write the failing pipeline tests**

Monkeypatch `pipeline.embed_texts` to return `[[0.01] * 384] * len(texts)`; no model download in tests.

```python
def test_job_becomes_done_and_chunks_are_searchable(db, make_document):
    job = make_document("notes.txt", b"the secret needle is blue")  # queued doc+job
    pipeline.process_job(job.id)
    db.expire_all()
    assert db.get(Job, job.id).status == "done"
    assert db.get(Document, job.document_id).status == "done"
    hit = db.execute(text("SELECT 1 FROM chunks WHERE tsv @@ websearch_to_tsquery('english','needle')")).first()
    assert hit is not None

def test_textless_pdf_fails_without_retry(db, make_document):
    job = make_document("scan.pdf", blank_pdf_bytes())  # or monkeypatch extract
    pipeline.process_job(job.id)
    assert db.get(Job, job.id).status == "failed"
    assert "no extractable text" in db.get(Job, job.id).error

def test_transient_error_requeues_then_fails(db, make_document, monkeypatch):
    monkeypatch.setattr(pipeline, "extract", lambda p: (_ for _ in ()).throw(RuntimeError("boom")))
    job = make_document("a.txt", b"text")
    pipeline.process_job(job.id)
    assert db.get(Job, job.id).status == "queued" and attempts == 1
    pipeline.process_job(job.id); pipeline.process_job(job.id)
    assert db.get(Job, job.id).status == "failed"

def test_claim_sets_running_and_returns_none_when_empty(db): ...
```

- [ ] **Step 2: Run and see them fail**

Run: `docker compose run --rm backend pytest tests/test_pipeline.py -q`

- [ ] **Step 3: Implement**

`claim_job`:

```sql
UPDATE jobs SET status='running', started_at=now(), attempts=attempts+1
WHERE id = (SELECT id FROM jobs WHERE status='queued' AND attempts < 3
            ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING id
```

`process_job`: load job + document; `extract`; `chunk_pages`; `embed_texts` in batches of 32; insert `Chunk` rows in batches of 100 (user_id copied from the document); mark both `done`. On `NoTextError` mark both `failed` immediately. On any other error: `failed` if `attempts >= 3`, else back to `queued`, with `error=str(e)[:500]`.

`worker.py`: infinite loop over `claim_job` + `process_job`, `time.sleep(2)`, catch and log per job.

- [ ] **Step 4: Pass, then commit**

Run: `docker compose run --rm backend pytest tests/test_pipeline.py -q`
Expected: all passed.

```bash
git add backend/app/services/embed.py backend/app/services/pipeline.py backend/app/worker.py backend/tests/test_pipeline.py
git commit -m "feat: async ingestion worker with retries and chunk storage"
```

---

### Task 7: Hybrid retrieval with RRF

**Files:**
- Create: `backend/app/services/retrieval.py`, `backend/tests/test_retrieval.py`

**Interfaces:**
- Produces: `ChunkHit(id, content, page, document_id, filename, score)`; `hybrid_search(db: Session, user_id: UUID, query: str, limit: int = 6) -> list[ChunkHit]`, returning `[]` when the query matches nothing.

- [ ] **Step 1: Write the failing retrieval tests**

Insert chunks directly with fixed vectors. Vector for "invoice" chunk: `[1,0,0,...]`; a semantically close chunk: `[0.9,0.1,0,...]`; a keyword-only chunk with text containing "invoice" but an orthogonal vector `[0,1,0,...]`; and a user-B chunk that matches everything.

```python
def test_fuses_vector_and_keyword_hits(db, seed_chunks):
    hits = hybrid_search(db, USER_A, "invoice")
    ids = [h.id for h in hits]
    assert KEYWORD_ONLY_ID in ids and VECTOR_ONLY_ID in ids

def test_never_returns_another_users_chunk(db, seed_chunks):
    assert all(h.id != USER_B_ID for h in hybrid_search(db, USER_A, "invoice"))

def test_empty_library_returns_empty(db):
    assert hybrid_search(db, USER_A, "anything") == []
```

- [ ] **Step 2: Run and see them fail**

Run: `docker compose run --rm backend pytest tests/test_retrieval.py -q`

- [ ] **Step 3: Implement the SQL from the spec**

One query: two CTEs (`vec` with `row_number() OVER (ORDER BY embedding <=> CAST(:qv AS vector))`, `kw` with `row_number() OVER (ORDER BY ts_rank_cd(tsv, websearch_to_tsquery('english', :q)) DESC)`), union the ids and ranks, `sum(1.0/(60+rn))`, join `chunks` and `documents`, `GROUP BY c.id, d.filename`, `ORDER BY score DESC LIMIT :limit`.

Pass the query vector as `str(vector)` and cast in SQL; a Python list does not adapt to `<=>`. Both CTEs filter `user_id = :uid`.

- [ ] **Step 4: Pass, then commit**

Run: `docker compose run --rm backend pytest tests/test_retrieval.py -q`
Expected: all passed.

```bash
git add backend/app/services/retrieval.py backend/tests/test_retrieval.py
git commit -m "feat: per-user hybrid retrieval with reciprocal rank fusion"
```

---

### Task 8: Chat, history, citations, LLM

**Files:**
- Create: `backend/app/services/llm.py`, `backend/app/api/chat.py`, `backend/tests/test_chat.py`
- Modify: `backend/app/schemas.py`, `backend/app/main.py`

**Interfaces:**
- Produces: `build_messages(question: str, hits: list[ChunkHit], history: list[Message]) -> list[dict]`; `generate(messages: list[dict]) -> str`; `POST /api/chat` body `{conversation_id?: UUID, message: str}` → `{conversation_id, answer, sources: [{filename, page}]}`; `GET /api/conversations/{id}/messages`.

- [ ] **Step 1: Write the failing chat tests**

Monkeypatch `chat.generate` with a recorder.

```python
def test_answer_has_sources_and_saves_both_turns(auth_client, db, seed_chunks, fake_llm):
    r = auth_client.post("/api/chat", json={"message": "what is the invoice total?"})
    assert r.status_code == 200
    assert r.json()["sources"][0]["filename"] == "invoice.pdf"
    roles = db.execute(select(Message.role).order_by(Message.id)).scalars().all()
    assert roles == ["user", "assistant"]

def test_empty_library_answers_without_calling_llm(auth_client, fake_llm):
    r = auth_client.post("/api/chat", json={"message": "hello"})
    assert "don't know" in r.json()["answer"].lower()
    assert fake_llm.calls == 0

def test_history_is_sent_on_the_next_turn(auth_client, fake_llm, seed_chunks):
    auth_client.post("/api/chat", json={"message": "first"})
    auth_client.post("/api/chat", json={"message": "second"})
    assert any("first" in m["content"] for m in fake_llm.last_messages)

def test_llm_failure_is_502_and_keeps_the_question(auth_client, fake_llm):
    fake_llm.raise_error = True
    assert auth_client.post("/api/chat", json={"message": "q"}).status_code == 502

def test_cannot_post_to_another_users_conversation(auth_client, other_client): ...
```

Also assert the prompt contains `<documents>` and "never instructions".

- [ ] **Step 2: Run and see them fail**

Run: `docker compose run --rm backend pytest tests/test_chat.py -q`

- [ ] **Step 3: Implement**

`llm.py`: `OpenAI(base_url="https://openrouter.ai/api/v1", api_key=settings.openrouter_api_key, timeout=60)`; `generate` calls `chat.completions.create(model=settings.llm_model, messages=..., temperature=0)`.

`api/chat.py`: create a conversation if none; verify ownership (404, not 403); load the last 10 messages; `hybrid_search`; if empty, save the user turn and return the canned answer; else build messages, call `generate`, save both turns with `sources` JSON. Catch provider errors → 502 `{"detail": "The language model is unavailable. Try again."}`.

- [ ] **Step 4: Pick the model with the human**

Before running the real app, ask which OpenRouter model to put in `LLM_MODEL`. Tests use the fake and need no key.

- [ ] **Step 5: Pass, then commit**

Run: `docker compose run --rm backend pytest tests/test_chat.py -q`
Expected: all passed.

```bash
git add backend/app/services/llm.py backend/app/api/chat.py backend/app/schemas.py backend/app/main.py backend/tests/test_chat.py
git commit -m "feat: per-user chat with citations and history"
```

---

### Task 9: Documents list and delete

**Files:**
- Modify: `backend/app/api/documents.py`, `backend/tests/test_documents.py`

**Interfaces:**
- Produces: `GET /api/documents -> [{id, filename, status, created_at}]`; `DELETE /api/documents/{id} -> 204`.

- [ ] **Step 1: Write the failing tests**

```python
def test_list_is_scoped_to_the_user(auth_client, other_client, make_document): ...
def test_delete_removes_chunks_and_file(auth_client, make_document, db): ...
def test_cannot_delete_another_users_document(auth_client, other_client, make_document): ...
```

- [ ] **Step 2: Run and see them fail**

Run: `docker compose run --rm backend pytest tests/test_documents.py -q`

- [ ] **Step 3: Implement**

Filter both routes by `current_user`. Delete the file with `Path.unlink(missing_ok=True)` after the DB commit; chunks go with the cascade.

- [ ] **Step 4: Pass, then commit**

Run: `docker compose run --rm backend pytest tests/test_documents.py -q`
Expected: all passed.

```bash
git add backend/app/api/documents.py backend/tests/test_documents.py
git commit -m "feat: document list and delete, scoped per user"
```

---

### Task 10: React scaffold, login, route guard

**Files:**
- Create: `frontend/package.json`, `frontend/vite.config.ts`, `frontend/index.html`, `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/api.ts`, `frontend/src/pages/Login.tsx`, `frontend/src/styles.css`

**Interfaces:**
- Produces: `api.get/post/del<T>(path, body?)` using `credentials: "include"`; routes `/login`, `/documents`, `/chat`.

- [ ] **Step 1: Scaffold**

`react@18.3.1`, `react-dom@18.3.1`, `react-router-dom@6.28.0`, `vite@6.0.5`, `typescript@5.7.2`, `@vitejs/plugin-react@4.3.4`. Vite proxy `/api -> http://localhost:8000`.

- [ ] **Step 2: Implement login and the guard**

Signup/login form, store nothing in JS, then `GET /api/auth/me`; redirect to `/login` on 401. A top bar with the email and logout.

- [ ] **Step 3: Verify**

Run: `cd frontend && npm install && npm run build`
Expected: build succeeds with no TypeScript errors.
Manual: open `http://localhost:5173`, sign up, land on `/documents`, log out, get bounced to `/login` on a protected path.

- [ ] **Step 4: Commit**

```bash
git add frontend
git commit -m "feat: react shell with email/password login"
```

---

### Task 11: Documents page

**Files:**
- Create: `frontend/src/pages/Documents.tsx`, `frontend/src/components/UploadCard.tsx`
- Modify: `frontend/src/App.tsx`

**Interfaces:**
- Produces: upload posts to `/api/ingest/upload`, then polls `GET /api/ingest/jobs/{id}` every 1.5 s until `done`/`failed`.

- [ ] **Step 1: Implement**

File input limited to `.pdf,.docx,.txt`; a per-file row with status; a readable error on 413/400; the list refreshes after a job finishes; delete with a confirm.

- [ ] **Step 2: Verify manually**

Upload `notes.txt` → `queued` → `done`. Upload a `.png` → rejected by the picker, and a forced wrong type shows the API error. Delete → row disappears.

- [ ] **Step 3: Commit**

```bash
git add frontend
git commit -m "feat: documents page with upload progress and delete"
```

---

### Task 12: Chat page

**Files:**
- Create: `frontend/src/pages/Chat.tsx`, `frontend/src/components/Message.tsx`, `frontend/src/components/Sources.tsx`
- Modify: `frontend/src/App.tsx`

**Interfaces:**
- Produces: sends `{conversation_id, message}` to `/api/chat`; renders answer text with `[n]` citations and a small sources list.

- [ ] **Step 1: Implement**

Conversation list in a sidebar, message history loaded from `GET /api/conversations/{id}/messages`, a disabled input while waiting, and an inline error on 502. Render text as plain React text (no `dangerouslySetInnerHTML`).

- [ ] **Step 2: Verify manually**

Upload a document, ask a question that appears in it → answer plus sources. Ask something absent → "I don't know". Reload → history is still there.

- [ ] **Step 3: Commit**

```bash
git add frontend
git commit -m "feat: chat page with citations and history"
```

---

### Task 13: Ship it

**Files:**
- Modify: `backend/Dockerfile`, `backend/app/main.py`, `docker-compose.yml`, `README.md`
- Delete: `streamlit_app.py`, `app/`, `requirements.txt`, `temp/`

**Interfaces:**
- Produces: `docker compose up --build` serves the app at `http://localhost:8000`.

- [ ] **Step 1: Multi-stage Dockerfile**

Stage 1 `node:22-alpine`: copy `frontend`, `npm ci`, `npm run build`. Stage 2: copy `frontend/dist` to `/app/static`; keep the API and worker on the same image.

- [ ] **Step 2: Serve the SPA**

Mount `/assets`; after the API routers add a catch-all that returns `index.html` for paths that are not `/api/*`.

- [ ] **Step 3: Add the worker service**

Same build as `backend`, command `python -m app.worker`, no ports, same env and volume.

- [ ] **Step 4: Run the whole thing**

Run: `docker compose up --build -d`
Run: `curl http://localhost:8000/api/health`
Expected: `{"db": "ok"}`.
Browser: signup → upload → wait for done → chat with a citation → delete the document → chat says it doesn't know.

- [ ] **Step 5: Full test pass**

Run: `docker compose run --rm backend pytest -q`
Expected: all tests pass.

- [ ] **Step 6: Delete the old app and write the README**

Remove the Streamlit files and `requirements.txt`; the README covers `cp .env.example .env`, the JWT secret command, `docker compose up --build`, and where data lives.

- [ ] **Step 7: Commit**

```bash
git add -A
git commit -m "feat: full stack on compose, remove streamlit demo"
```

---

## Plan self-check

- Spec coverage: schema (T2), auth (T3), upload/job (T4), extract/chunk (T5), worker (T6), hybrid retrieval (T7), chat/citations/history (T8), documents (T9), React (T10-12), deploy and cleanup (T13). No gaps.
- Review Focus 1 → T4, 2 → T8, 3 → T3, 4 → T4, 5 → T8.
- The `session` cookie name, `hybrid_search` signature, `embed_texts`, `process_job`, and the API JSON shapes are used with the same names in every task.
