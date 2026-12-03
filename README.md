# Private RAG

Private document chat. Sign up, upload PDF/DOCX/TXT files, ask questions. Each
account sees only its own documents, and answers cite the pages they used.
Whole-document questions use a summary built at ingest and refined by a separate
summarizer service.

## What it is

A self-contained, private RAG (Retrieval-Augmented Generation) system you run
yourself with Docker Compose. It is built for small teams or personal use, not
multi-tenant SaaS scale. Key design points:

- **Per-user data isolation.** Documents, chunks, chats, and summaries are
  scoped to the authenticated account. Users cannot read each other's files.
- **Cited answers.** Chat responses reference the document pages they drew from.
- **Hybrid summarization.** Every ingest builds an extractive summary from the
  document opening plus sampled passages. A separate `summarizer` service then
  sends up to 20 sampled passages (~16,000 characters) to the LLM and stores a
  150–250 word overview. If the model call fails, the extractive summary stays
  and chat keeps working.
- **No embedded docs.** The frontend is a React/Vite app baked into the backend
  image at build time, served from the same FastAPI process on `127.0.0.1:8000`.
- **Defensive by default.** Auth-gated uploads, request-body size caps, secure
  cookies, security headers, signup/IP rate limits, and a per-user storage
  quota.

## Tech stack

| Layer | Technology |
|-------|------------|
| Backend | FastAPI, Python 3.12 |
| Database | PostgreSQL 16 + pgvector |
| Embeddings | sentence-transformers `all-MiniLM-L6-v2` (baked into the image) |
| LLM | OpenRouter-compatible chat completions |
| Frontend | React 18 + TypeScript + Vite + react-router-dom |
| Password hashing | argon2-cffi |
| Sessions | JWT (HS256) in an `HttpOnly` `SameSite=Lax` cookie |
| Container | Docker Compose (db, backend, worker, summarizer) |

Backend dependencies are pinned in `backend/requirements.txt`; the frontend is
built with `npm ci && npm run build` inside the Dockerfile and served from
`/static`.

## Services

`docker compose` runs four services:

- **db** — `pgvector/pgvector:pg16`. Stores users, documents, chunks, embeddings,
  chats, messages, and summaries. Data persists in the `pgdata` volume.
- **backend** — FastAPI API + embedded frontend. Handles auth, upload, document
  parsing/chunking, retrieval, chat, and account management. Publishes
  `127.0.0.1:8000:8000`.
- **worker** — Same image as backend, runs `python -m app.worker`. Picks up
  ingest jobs from the queue so uploads don't block the API. Safe to scale
  horizontally (`docker compose up -d --scale worker=3`).
- **summarizer** — Same image, runs `python -m app.summarizer`. Claims a
  separate job kind for whole-document overviews. Scales independently
  (`docker compose up -d --scale summarizer=2`).

All app containers run `read_only`, drop all capabilities, and run as a
non-root `appuser` with a 1 GiB `/tmp` tmpfs.

## Quick start

```bash
# 1. Copy the example config and fill in real values
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"   # paste as JWT_SECRET
# set OPENROUTER_API_KEY and LLM_MODEL in .env

# 2. Start
docker compose up --build

# 3. Open http://localhost:8000, sign up, upload a document, then use Chat.
```

The app listens on `127.0.0.1` only. Do not forward port 8000 directly to the
internet — it speaks plain HTTP.

### Development without Docker

```bash
cd backend
python -m venv venv && source venv/bin/activate   # (venv is gitignored)
pip install -r requirements.txt
# set .env values, then:
uvicorn app.main:app --reload --port 8000

cd ../frontend
npm install && npm run dev   # http://localhost:5173, proxies /api to :8000
```

Run backend tests:

```bash
docker compose run --rm backend pytest -q
```

## Configuration

Create `.env` from `.env.example`. Variables:

| Variable | Meaning | Default |
|----------|---------|---------|
| `DATABASE_URL` | Postgres connection; password must match `POSTGRES_PASSWORD` | `postgresql+psycopg://rag:...@db:5432/rag` |
| `POSTGRES_PASSWORD` | Database password; Compose refuses to start without it | *(required)* |
| `JWT_SECRET` | Random 64+ hex chars; changing it logs everyone out | *(required)* |
| `OPENROUTER_API_KEY` | Your OpenRouter key; chat answers fail with 502 without it | *(required for chat)* |
| `LLM_MODEL` | OpenRouter model id | `nvidia/nemotron-3-ultra-550b-a55b:free` |
| `STORAGE_DIR` | Uploads directory inside the container | `/data` |
| `UPLOAD_MAX_BYTES` | Largest single file | `524288000` (500 MB) |
| `USER_STORAGE_BYTES` | Total storage per user | `5368709120` (5 GB) |
| `MAX_DOC_PAGES` | PDF page cap | `2000` |
| `MAX_DOC_CHARS` | Extracted character cap | `5000000` |
| `DOCX_EXPANDED_BYTES` | DOCX zip-expansion cap | `52428800` (50 MB) |
| `COOKIE_SECURE` | Set `true` when serving over HTTPS | `false` |
| `CHAT_DAILY_LIMIT` | Questions per user per day; `0` disables | `200` |
| `GLOBAL_DAILY_LIMIT` | Questions across all users per day; `0` disables | `1000` |
| `SIGNUP_IP_LIMIT` | Signups per IP per hour | `5` |
| `MAX_USERS` | Total account cap | `20` |
| `ALLOW_SIGNUP` | `true` allows signup; `false` closes signup after one account | `true` |
| `TRUSTED_PROXIES` | Comma-separated proxy IPs/CIDRs allowed to set `X-Forwarded-For` | *(empty)* |

Startup creates missing tables and adds new columns with idempotent
`ALTER TABLE ... IF NOT EXISTS` statements, so an existing `pgdata` volume keeps
working. There is no general migration tool yet — add Alembic before changing a
column type or dropping one.

## Public hosting

Compose publishes the port on localhost on purpose. To serve publicly, put a TLS
proxy in front and keep the app port private:

1. Point a DNS name at the host and edit `deploy/Caddyfile` if needed.
2. Run Caddy in the same Docker network as `backend`, for example:

   ```bash
   docker run -d --name caddy --network <compose-network> \
     -p 80:80 -p 443:443 \
     -e DOMAIN=rag.example.com \
     -v "$PWD/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" \
     -v caddy_data:/data -v caddy_config:/config \
     caddy:2
   ```

3. Set `COOKIE_SECURE=true`, `TRUSTED_PROXIES=172.16.0.0/12` (or your proxy's
   real CIDR), and a random `POSTGRES_PASSWORD` in `.env`. Keep the password in
   `DATABASE_URL` the same, then restart. HSTS is sent only when
   `COOKIE_SECURE=true`. Set `ALLOW_SIGNUP=false` if this is a private instance.

Without that proxy, do not forward the port: the app speaks plain HTTP.

## Data

- `uploads` Docker volume — uploaded files, one folder per user id.
- `pgdata` Docker volume — users, chunks, embeddings, chats, summaries.

`docker compose down` keeps both. `docker compose down -v` deletes everything.

## Limits

- A PDF must have a text layer. Scanned PDFs fail with "no extractable text".
- Files above 500 MB, documents above 2,000 pages or 5,000,000 characters, and
  users above 5 GB total storage are rejected with a 413.
- No OCR, images, website import, password reset, sharing, or streaming.
- Logins lock for 15 minutes after 5 failures per email and client.
- Ingestion runs in the worker service; failed documents show the error and can
  be retried from the Documents page.

## Security notes

Secrets live in `.env`, which is gitignored and must never be committed:

- `.env` contains real database passwords, a JWT secret, and an OpenRouter API
  key. Rotate the OpenRouter key before publishing this repo, in case the file
  is ever accidentally exposed.
- Never run `git add -f .env` or drag-and-drop the whole folder (outside of git)
  to a public host — that would include `.env`.
- Session cookies are `HttpOnly`, `SameSite=Lax`, and `Secure` only when
  `COOKIE_SECURE=true` (use a TLS proxy in production).
- The API binds to `127.0.0.1` by default and sends security headers
  (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`, CSP, `Cache-Control: no-store` on API/HTML).

## Roadmap / what's not included

Password reset, document sharing, streaming chat, OCR, image support, and
website import are intentionally out of scope. Contributions welcome — open an
issue to discuss first.

## License

[Add your license here — e.g. MIT]