# Audit fixes and document summarization — design

Date: 2026-11-21
Scope: findings 1, 3, 4, 5, 6, 9, 10, 11, 12, 13, 14, 15, 16, 17, plus a hybrid
summarization pipeline. Findings 2 (privacy copy) and 8 (keyboard upload) were
not requested and stay out of scope.

## Intent

Close the abuse, storage, parsing, transport, pagination, UI-state and session
gaps found in the audit, and let the app answer questions about a whole
document, not only passage lookups.

## Decisions already made with the user

- Keep signup open. Add a per-IP signup throttle and a global daily question cap.
- Per-file limit becomes 500 MB; per-user storage quota becomes 5 GB.
- Bind the published port to `127.0.0.1` by default; ship a Caddy TLS sample for
  public hosting instead of putting TLS in the app.
- Add security headers and `no-store` caching for API and HTML.
- Summarization is hybrid: an extractive summary is always produced at ingest;
  an LLM summary runs in a separate pipeline and replaces it when ready.
- All the standard fixes for 9–16, including “load more” for chats and
  messages, a dependency-free Markdown renderer, per-conversation busy state,
  a central 401 handler, visible job errors with retry, account deletion and
  token-version logout revocation.

## Limits and config

New settings, all environment-driven with these defaults:

| setting | default | purpose |
|---|---|---|
| `upload_max_bytes` | 500 MB | one file |
| `user_storage_bytes` | 5 GB | sum of a user's document sizes |
| `max_doc_pages` | 2000 | PDF page cap |
| `max_doc_chars` | 5,000,000 | extracted character cap |
| `docx_expanded_bytes` | 50 MB | zip-expansion guard |
| `signup_ip_limit` | 5 per hour | per-IP signup throttle |
| `global_daily_limit` | 1000 | questions across all users per day; 0 disables |

The document caps are hard failures with a clear message. They protect the
single ingestion worker and the database from one huge file.

## Upload and parsing (3, 4)

- `BodyLimit` keeps counting the stream at `upload_max_bytes + 1 MB`. Starlette
  already spools the multipart body to a temporary file, so memory stays flat.
- The endpoint stays a normal `def` route: FastAPI runs it in the threadpool, so
  the blocking file copy does not stall the event loop. Processing is already
  asynchronous through the worker. No async-framework rewrite.
- `save_upload` keeps 1 MB block copies. After saving, the endpoint takes a
  per-user Postgres advisory lock, sums `documents.size_bytes`, and rejects with
  413 if the new file exceeds the quota. A rejected file is unlinked.
- `extract` becomes `iter_pages(path)`, a generator. PDFs yield one page at a
  time and are closed when the generator ends. DOCX iterates paragraphs in
  bounded groups. TXT reads in bounded blocks. It enforces page and character
  caps as it goes.
- `chunk_pages` stays as the list API for tests. A new `iter_chunks(pages)`
  generator produces the same chunks with a running index; the pipeline embeds
  and inserts in batches without holding the whole document in memory.

## Summarization (7 via new pipeline)

Data on `documents`:

- `summary` — extractive, always set when ingest succeeds.
- `ai_summary` — LLM-written, nullable.
- `summary_status` — `none` / `queued` / `running` / `done` / `failed`.
- `error` — latest job error, surfaced in the documents list.

Ingest, after chunks are inserted:

1. Build an extractive summary from the first chunks plus evenly spaced chunks,
   capped at 2,000 characters. Store it and set `summary_status = queued`.
2. Insert a `Job(kind="summary")` row.

The summarizer is a separate compose service (`app.summarizer`) claiming only
`kind="summary"` jobs. It needs no uploads volume: it samples up to 20 chunks
(about 16k characters) and the extractive summary from the database, asks the
configured model for a 150–250 word plain-text overview, and stores it as
`ai_summary`. Two attempts; on failure `summary_status = failed`, and the
extractive summary remains usable. Ingestion is never blocked by the summary.

The existing worker keeps claiming only `kind="ingest"`. `jobs.kind` defaults
to `ingest`; the existing jobs table gains an index on `(kind, status,
created_at)`.

Chat overview behavior:

- Add a synthetic source per document (`page=None`) containing `ai_summary` or
  `summary`, capped at five recent documents.
- Include those sources when the question looks like a whole-document question
  (“summary”, “summarize”, “overview”, “what is this … about”, “main points”,
  “document”). Normal questions keep passage-only retrieval.
- Extend the system prompt: use overview excerpts for whole-document questions
  and cite them like any other source.
- If no summary exists yet, behave as today.

## Security (1, 5, 6, 15, 17)

- Signup: per-IP sliding window (5/hour, pruned in-process like the login
  throttle). Global question cap counts `question_usage` rows in the last 24h
  before the per-user check; 429 with a clear message.
- Compose publishes `127.0.0.1:8000:8000`. Add `deploy/Caddyfile` and README
  instructions for public hosting with automatic TLS, `COOKIE_SECURE=true` and
  `TRUSTED_PROXIES`.
- Middleware adds on every response: `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and a CSP with
  `default-src 'self'`, `frame-ancestors 'none'`, `base-uri 'self'`,
  `form-action 'self'`. `Cache-Control: no-store` for `/api/*`, `/` and SPA
  HTML; hashed assets keep normal caching. HSTS only when `COOKIE_SECURE=true`.
- `users.token_version` (int, default 0) goes into every JWT as `ver`.
  `current_user` rejects a mismatch. Logout bumps the version, so a copied
  cookie dies immediately. Signup and login read the current version.
- Finding 17 is already implemented: the prompt wraps excerpts in `<documents>`
  and says the text is data, never instructions. No change.

## Lists and UI (9–14)

- Conversations: `limit` (default 50, max 100) and `offset`. Sidebar shows the
  first page and a “Show more” button.
- Messages: `limit` (default 200, max 500) and `before_id`; response stays
  ascending. Chat shows “Load older” when a full page comes back.
- Documents: same `limit`/`offset` pattern, 200 per page.
- Markdown: `components/Markdown.tsx` renders paragraphs, bullet and numbered
  lists, fenced code, `**bold**`, `*italic*` and inline code as React nodes. No
  HTML injection and no new dependency. The message bubble uses it.
- Busy state is a per-conversation map keyed by conversation id (`"new"` before
  the first turn). The composer and typing bubble only react to the active key,
  so switching chats never locks the new chat.
- `api.ts` exposes `setUnauthorizedHandler`. `App` registers a handler that
  clears the user and navigates to `/login`; login/signup 401s are excluded.
- Ingest sets `document.status = "running"` when claimed and clears it on
  finish. `DocumentOut` includes `error`. `POST /api/documents/{id}/retry`
  requeues a failed document, and the Documents page shows the error and a
  Retry button.
- `DELETE /api/auth/me` takes the password, deletes the user (database cascades
  cover chats, messages, documents, chunks, jobs and usage), removes the user's
  storage directory, clears the cookie, and returns 204. The sidebar offers it
  with a confirm and password prompt.

## Frontend dependency (16)

Bump `react-router-dom` to the latest patched 6.x, refresh the lockfile, and
rebuild. Verify with `npm audit --omit=dev` and `npm run build`.

## Compatibility and migration

There is no migration tool. `init_db` runs idempotent `ALTER TABLE ... ADD
COLUMN IF NOT EXISTS` statements for the new columns and `CREATE INDEX IF NOT
EXISTS` for the new job index before `create_all`. Existing rows get safe
defaults (`kind='ingest'`, `token_version=0`, summary fields null).

Existing APIs keep their paths. List endpoints gain optional parameters, so old
clients still work. The frontend is updated in the same change.

## Tests

Backend pytest:

- quota rejection and file cleanup; page/character caps; streaming upload over
  the old limit; DOCX expansion cap.
- signup IP throttle and global daily cap.
- message/conversation/document pagination bounds.
- running status, error in the document response, retry.
- account deletion removes rows and the storage directory.
- logout revocation (old token rejected) and a token with a stale version.
- overview sources included for overview questions and absent for fact lookups.
- extractive summary built at ingest; summary job success and failure fallback.

Frontend has no test runner; verification is `tsc` plus a production build. If
the user wants UI tests, that is a separate change (Vitest).

## Non-goals

- No async SQLAlchemy or event-loop rewrite.
- No email verification, invite codes or admin panel.
- No TLS termination inside the app; Caddy sample only.
- No changes to findings 2 and 8.
- No new frontend dependency for Markdown.
