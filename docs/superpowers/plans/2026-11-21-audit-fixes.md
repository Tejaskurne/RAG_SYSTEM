# Audit Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the audited abuse, storage, parsing, transport, pagination, UI-state and session gaps, and add hybrid document summarization that can answer whole-document questions.

**Architecture:** Limits and schema changes land first, then streaming ingest and a separate summarizer service, then auth/session hardening, then paginated APIs and the frontend work. Each task is test-first and leaves the suite green.

**Tech Stack:** FastAPI, SQLAlchemy, Postgres/pgvector, PyMuPDF, python-docx, React + TypeScript + Vite, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-11-21-audit-fixes-design.md`

## Global Constraints

- Per-file upload limit 500 MB; per-user storage 5 GB; 2,000 pages and 5,000,000 extracted characters per document; DOCX expansion 50 MB.
- Signup per-IP limit 5/hour; global daily question cap 1000; both configurable, `0` disables the global cap only.
- New columns migrate through idempotent `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` in `init_db`; no Alembic.
- No new frontend dependency; no async SQLAlchemy rewrite; no TLS inside the app.
- Markers in answers are 1-based `[n]`; overview sources use `page=None`.
- Keep all queries filtered by `user_id`; deletion must cascade and remove files.

## Review Focus

- A 500 MB upload with thousands of pages must fail cleanly at the caps without loading the document or exhausting the worker.
- Two simultaneous uploads for the same user must not both pass the 5 GB check.
- Overview summaries must appear only for whole-document questions and must not displace normal passage retrieval.
- Logout must reject a copied cookie immediately, including tokens issued before `token_version` existed.
- Deleting an account while its ingest job runs must not leave rows or files behind or crash the worker.

---

### Task 1: Config, schema, migration and storage quota

**Files:**
- Modify: `backend/app/config.py`, `backend/app/models.py`, `backend/app/db.py`, `backend/app/api/documents.py`
- Modify: `backend/tests/test_upload.py`
- Modify: `.env.example`, `README.md`

**Interfaces:**
- Produces: `settings.user_storage_bytes`, `max_doc_pages`, `max_doc_chars`, `docx_expanded_bytes`, `signup_ip_limit`, `global_daily_limit`; `User.token_version`; `Document.error/summary/ai_summary/summary_status`; `Job.kind`; `storage_used(db, user_id) -> int`.

- [ ] **Step 1: Write failing quota tests**

In `backend/tests/test_upload.py`:

```python
def test_user_storage_quota_rejects_and_removes_file(auth_client, monkeypatch):
    monkeypatch.setattr(settings, "user_storage_bytes", 10)
    assert upload(auth_client, data=b"123456").status_code == 202
    before = list((tmp_path / str(user.id)).iterdir())  # adapt to fixture storage dir
    r = upload(auth_client, data=b"123456")
    assert r.status_code == 413
    assert "storage" in r.json()["detail"].lower()
    assert list((tmp_path / str(user.id)).iterdir()) == before

def test_quota_is_per_user(auth_client, other_client, monkeypatch):
    monkeypatch.setattr(settings, "user_storage_bytes", 10)
    assert upload(auth_client, data=b"123456").status_code == 202
    assert upload(other_client, data=b"123456").status_code == 202
```

Use the storage dir from `settings.storage_dir` instead of `tmp_path` if the fixture already sets it.

- [ ] **Step 2: Run and verify failure**

Run: `docker compose run --rm -v "${PWD}/backend:/app" backend pytest tests/test_upload.py -q`
Expected: FAIL because the quota setting and check do not exist.

- [ ] **Step 3: Implement settings, columns and quota**

Add the six settings with the defaults from the spec. Add model fields and the idempotent `ALTER TABLE` statements to `init_db` before `create_all`, plus index `ix_jobs_kind_status_created`.

In `documents.py`, after `save_upload`, run:

```python
db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:uid))"), {"uid": str(user.id)})
used = db.scalar(
    select(func.coalesce(func.sum(Document.size_bytes), 0)).where(Document.user_id == user.id)
)
if used + stored.size > settings.user_storage_bytes:
    stored.path.unlink(missing_ok=True)
    raise HTTPException(status_code=413, detail="User storage limit reached")
```

- [ ] **Step 4: Run the tests**

Run: same pytest command. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/config.py backend/app/models.py backend/app/db.py backend/app/api/documents.py backend/tests/test_upload.py .env.example README.md
git commit -m "feat: add storage quota and schema fields"
```

### Task 2: Streaming extraction and chunking

**Files:**
- Modify: `backend/app/services/extract.py`, `backend/app/services/chunk.py`, `backend/app/services/pipeline.py`
- Create: `backend/tests/test_extract.py`

**Interfaces:**
- Produces: `extract.iter_pages(path: Path) -> Iterator[Page]`; `extract.TooBigError`; `chunk.iter_chunks(pages: Iterable[Page]) -> Iterator[ChunkData]`. `chunk_pages` stays a list wrapper.

- [ ] **Step 1: Write failing tests**

`test_extract.py`:

```python
def test_txt_character_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "max_doc_chars", 100)
    path = tmp_path / "big.txt"
    path.write_text("word " * 500)
    with pytest.raises(TooBigError):
        list(iter_pages(path))

def test_pdf_page_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "max_doc_pages", 2)
    path = tmp_path / "three.pdf"
    doc = fitz.open()
    for _ in range(3):
        doc.new_page().insert_text((72, 72), "text")
    doc.save(path)
    with pytest.raises(TooBigError):
        list(iter_pages(path))

def test_iter_chunks_keeps_running_index():
    chunks = list(iter_chunks([Page(1, "one. two."), Page(2, "three. four.")]))
    assert [c.idx for c in chunks] == list(range(len(chunks)))
```

- [ ] **Step 2: Verify failure**

Run: `pytest tests/test_extract.py -q`. Expected: import error.

- [ ] **Step 3: Implement generators**

Replace `extract` with `iter_pages`, yielding pages and checking caps cumulatively. TXT reads 64 KB blocks; DOCX yields paragraph groups; PDF yields inside a `with fitz.open(path)`. Add `iter_chunks` by moving the loop body from `chunk_pages`; keep `chunk_pages` returning `list(iter_chunks(...))`. Change the pipeline to loop over `iter_chunks(iter_pages(path))`, count characters, and raise `NoTextError` when fewer than 50 characters produced.

- [ ] **Step 4: Run tests and full suite**

Run: `pytest tests/test_extract.py tests/test_chunk.py tests/test_pipeline.py -q`. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/extract.py backend/app/services/chunk.py backend/app/services/pipeline.py backend/tests/test_extract.py
git commit -m "feat: stream document parsing with size caps"
```

### Task 3: Hybrid summarization and overview retrieval

**Files:**
- Create: `backend/app/services/summarize.py`, `backend/app/summarizer.py`, `backend/tests/test_summarize.py`
- Modify: `backend/app/services/pipeline.py`, `backend/app/services/retrieval.py`, `backend/app/api/chat.py`, `docker-compose.yml`

**Interfaces:**
- Produces: `summarize.extractive_summary(db, document) -> str`; `summarize.process_summary_job(job_id)`; `retrieval.overview_hits(db, user_id, limit=5) -> list[ChunkHit]`; `retrieval.wants_overview(query) -> bool`; `claim_job(db, kind="ingest", max_attempts=MAX_ATTEMPTS)`.

- [ ] **Step 1: Write failing tests**

`test_summarize.py`:

```python
def test_ingest_stores_extractive_summary_and_queues_summary(db, document, monkeypatch):
    monkeypatch.setattr(pipeline, "embed_texts", lambda texts: [vec() for _ in texts])
    pipeline.process_job(job.id)
    db.refresh(document)
    assert document.summary
    assert document.summary_status == "queued"
    assert db.scalar(select(Job.kind).where(Job.kind == "summary")) == "summary"

def test_summary_job_stores_ai_summary(db, document, monkeypatch):
    monkeypatch.setattr(summarize, "generate", lambda text: "A short overview.")
    summarize.process_summary_job(summary_job.id)
    db.refresh(document)
    assert document.ai_summary == "A short overview."
    assert document.summary_status == "done"

def test_overview_question_includes_summary_source(auth_client, ...):
    # seed a done document with summary, ask "Summarize the document"
    # assert response sources include filename with page None
```

Use existing pipeline fixtures; add minimal ones where missing.

- [ ] **Step 2: Verify failure**

Run: `pytest tests/test_summarize.py -q`. Expected: import error.

- [ ] **Step 3: Implement summary pipeline**

- Ingest builds extractive summary (first three chunks plus evenly spaced chunks, cap 2,000 chars), sets `summary_status="queued"` and inserts a `kind="summary"` job.
- `summarize.py` samples up to 20 chunks (16k chars) plus the extractive summary, calls `llm.generate`, stores `ai_summary`, sets `done`; two attempts, otherwise `failed`. Ingestion never fails because of the summary.
- `summarizer.py` mirrors `worker.py`, claiming `kind="summary"`.
- Add the `summarizer` compose service with the same image and no uploads volume.
- `chat.py` appends `overview_hits` when `wants_overview(body.message)`; add the overview instruction to `SYSTEM_PROMPT`.
- `claim_job` filters by `kind` and accepts `max_attempts`.

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_summarize.py tests/test_chat.py tests/test_pipeline.py -q`. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/summarize.py backend/app/summarizer.py backend/app/services/pipeline.py backend/app/services/retrieval.py backend/app/api/chat.py backend/tests/test_summarize.py docker-compose.yml
git commit -m "feat: add hybrid document summarization"
```

### Task 4: Signup throttle, global cap, token revocation, account deletion

**Files:**
- Modify: `backend/app/auth.py`, `backend/app/api/auth.py`, `backend/app/api/chat.py`, `backend/app/schemas.py`, `backend/tests/test_auth.py`

**Interfaces:**
- Produces: `create_token(user_id, token_version=0)`; `DeleteAccountIn(password: str)`; `DELETE /api/auth/me`; `logout` bumps `token_version`.

- [ ] **Step 1: Write failing auth tests**

```python
def test_signup_is_throttled_per_ip(client, monkeypatch):
    monkeypatch.setattr(settings, "signup_ip_limit", 1)
    assert client.post("/api/auth/signup", json={"email": "a@x.com", "password": "password1"}).status_code == 201
    assert client.post("/api/auth/signup", json={"email": "b@x.com", "password": "password1"}).status_code == 429

def test_logout_revokes_old_token(auth_client):
    token = auth_client.cookies.get("session")
    auth_client.post("/api/auth/logout")
    auth_client.cookies.set("session", token)
    assert auth_client.get("/api/auth/me").status_code == 401

def test_delete_account_removes_user_and_files(auth_client, db):
    upload(auth_client)
    r = auth_client.request("DELETE", "/api/auth/me", json={"password": "password123"})
    assert r.status_code == 204
    assert db.scalar(select(func.count(User.id))) == 0

def test_global_daily_limit(auth_client, monkeypatch):
    monkeypatch.setattr(settings, "global_daily_limit", 1)
    assert ask(auth_client, "first").status_code == 200
    assert ask(auth_client, "second").status_code == 429
```

- [ ] **Step 2: Verify failure**

Run: `pytest tests/test_auth.py -q`. Expected: new tests fail.

- [ ] **Step 3: Implement**

- `create_token` includes `"ver"`; `current_user` compares it with `user.token_version`; logout bumps and commits.
- Add the in-process signup window keyed by client host, using `settings.signup_ip_limit` per hour.
- Count `QuestionUsage` in the last 24h globally before the per-user check.
- Delete account verifies the password, deletes the user, removes `storage_dir/<user_id>`, clears the cookie, returns 204.

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_auth.py tests/test_chat.py -q`. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/auth.py backend/app/api/auth.py backend/app/api/chat.py backend/app/schemas.py backend/tests/test_auth.py
git commit -m "feat: harden signup, sessions and account deletion"
```

### Task 5: Security headers, local bind and Caddy sample

**Files:**
- Modify: `backend/app/main.py`, `docker-compose.yml`, `README.md`
- Create: `backend/tests/test_headers.py`, `deploy/Caddyfile`

**Interfaces:**
- Produces: response headers on every route; `127.0.0.1:8000:8000` binding; `deploy/Caddyfile`.

- [ ] **Step 1: Write failing header test**

```python
def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"
```

- [ ] **Step 2: Verify failure**

Run: `pytest tests/test_headers.py -q`. Expected: KeyError.

- [ ] **Step 3: Implement**

Add a pure ASGI middleware that sets the headers on the response start message, HSTS only when `cookie_secure`, and `no-store` for `/api/*` and `text/html`. Change compose to `127.0.0.1:8000:8000`. Add `deploy/Caddyfile`:

```
{$DOMAIN} {
    reverse_proxy backend:8000
}
```

Document the public-hosting steps (`COOKIE_SECURE=true`, `TRUSTED_PROXIES=172.16.0.0/12`) in the README.

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_headers.py -q`. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/main.py backend/tests/test_headers.py docker-compose.yml deploy/Caddyfile README.md
git commit -m "feat: add security headers and local-only binding"
```

### Task 6: Pagination APIs

**Files:**
- Modify: `backend/app/api/chat.py`, `backend/app/api/documents.py`
- Modify: `backend/tests/test_chat.py`, `backend/tests/test_documents.py`

**Interfaces:**
- Produces: `GET /api/conversations?limit=&offset=`; `GET /api/conversations/{id}/messages?limit=&before_id=`; `GET /api/documents?limit=&offset=`. Defaults 50/200/200, max 100/500/500.

- [ ] **Step 1: Write failing pagination tests**

```python
def test_conversations_are_paginated(auth_client, ...):
    # create 3 chats, GET ?limit=2, assert 2 newest; GET ?offset=2 assert 1

def test_messages_return_last_page_ascending(auth_client, ...):
    # 5 messages, GET ?limit=2, assert the last two ids, ascending
    # GET ?limit=2&before_id=<first id>, assert the previous two

def test_documents_are_paginated(auth_client, ...):
    # 3 uploads, GET ?limit=2, assert 2 newest
```

- [ ] **Step 2: Verify failure**

Run: `pytest tests/test_chat.py tests/test_documents.py -q`. Expected: new tests fail.

- [ ] **Step 3: Implement with `Query(..., ge=1, le=...)`**

Messages: filter `Message.id < before_id`, order descending, limit, then reverse. No response-shape change.

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_chat.py tests/test_documents.py -q`. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/api/chat.py backend/app/api/documents.py backend/tests/test_chat.py backend/tests/test_documents.py
git commit -m "feat: paginate chats, messages and documents"
```

### Task 7: Ingest status, error and retry

**Files:**
- Modify: `backend/app/services/pipeline.py`, `backend/app/api/documents.py`, `backend/app/schemas.py`, `backend/tests/test_documents.py`

**Interfaces:**
- Produces: `DocumentOut.error`; `POST /api/documents/{id}/retry` (202, 409 unless failed); document status `running` while claimed.

- [ ] **Step 1: Write failing tests**

```python
def test_failed_document_can_be_retried(auth_client, db):
    body = upload(auth_client)
    doc = db.get(Document, uuid.UUID(body["document_id"]))
    doc.status = "failed"
    db.commit()
    r = auth_client.post(f"/api/documents/{doc.id}/retry")
    assert r.status_code == 202
    db.refresh(doc)
    assert doc.status == "queued"

def test_retry_rejects_a_done_document(auth_client, db):
    # same setup with status "done"
    assert auth_client.post(...).status_code == 409
```

Also assert `GET /api/documents` includes `error` (null when clean).

- [ ] **Step 2: Verify failure**

Run: `pytest tests/test_documents.py -q`. Expected: 404 on retry.

- [ ] **Step 3: Implement**

Set `document.status = "running"` and clear `document.error` after claim, commit. `_finish` writes `document.error`. Add the retry endpoint and schema field.

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_documents.py tests/test_pipeline.py -q`. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/pipeline.py backend/app/api/documents.py backend/app/schemas.py backend/tests/test_documents.py
git commit -m "feat: show ingest errors and allow retry"
```

### Task 8: Frontend pagination, errors, retry and account deletion

**Files:**
- Modify: `frontend/src/App.tsx`, `frontend/src/pages/Chat.tsx`, `frontend/src/pages/Documents.tsx`, `frontend/src/api.ts`, `frontend/src/styles.css`

**Interfaces:**
- Consumes: paginated endpoints and retry/delete endpoints from Tasks 4, 6, 7.

- [ ] **Step 1: Implement list paging and actions**

- `api.del<T>(path, body?)` sends a JSON body when given.
- Shell: conversation page size 50, “Show more” refetches with a larger limit; “Delete account” prompts for the password, calls `DELETE /api/auth/me`, clears the user.
- Chat: latest 200 messages, “Load older” prepends before the first id; disable while loading.
- Documents: page size 200 with “Show more”; show `doc.error` and a Retry button for failed rows.

- [ ] **Step 2: Verify build**

Run: `npm --prefix frontend run build`. Expected: `tsc` and Vite succeed.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/App.tsx frontend/src/pages/Chat.tsx frontend/src/pages/Documents.tsx frontend/src/api.ts frontend/src/styles.css
git commit -m "feat: paginate lists and surface ingest errors"
```

### Task 9: Markdown, per-chat busy state and central 401 handling

**Files:**
- Create: `frontend/src/components/Markdown.tsx`
- Modify: `frontend/src/components/Message.tsx`, `frontend/src/pages/Chat.tsx`, `frontend/src/api.ts`, `frontend/src/App.tsx`, `frontend/src/styles.css`

**Interfaces:**
- Produces: `<Markdown text={...} />`; `setUnauthorizedHandler(handler: (() => void) | null)`.

- [ ] **Step 1: Implement**

- Markdown renders paragraphs, bullet/numbered lists, fenced code, `**bold**`, `*italic*`, inline code as React nodes; no HTML injection.
- Chat replaces the single `busy` flag with `Record<string, boolean>` keyed by `activeId ?? "new"`; composer, edit guard and typing bubble use the active key.
- `api.ts` calls the unauthorized handler on non-auth 401s; `App` clears `me` and navigates to `/login`.

- [ ] **Step 2: Verify build**

Run: `npm --prefix frontend run build`. Expected: success.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/components/Markdown.tsx frontend/src/components/Message.tsx frontend/src/pages/Chat.tsx frontend/src/api.ts frontend/src/App.tsx frontend/src/styles.css
git commit -m "feat: render markdown and isolate chat state"
```

### Task 10: Router upgrade and full verification

**Files:**
- Modify: `frontend/package.json`, `frontend/package-lock.json`, `README.md`

- [ ] **Step 1: Upgrade and audit**

Run: `npm --prefix frontend install react-router-dom@^6.30.1`
Run: `npm --prefix frontend audit --omit=dev`
Expected: no high-severity router advisory.

- [ ] **Step 2: Full verification**

Run:
```
docker compose run --rm -v "${PWD}/backend:/app" backend pytest -q
npm --prefix frontend run build
docker compose config
```
Expected: all backend tests pass, build succeeds, config resolves with `127.0.0.1:8000`.

- [ ] **Step 3: Update README config table** with all new settings, Caddy hosting, summary behavior, and the 500 MB/5 GB limits.

- [ ] **Step 4: Commit**

```bash
git add frontend/package.json frontend/package-lock.json README.md
git commit -m "chore: upgrade router and document new limits"
```
