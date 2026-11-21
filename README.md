# Private RAG

Private document chat. Sign up, upload PDF/DOCX/TXT files, ask questions. Each
account sees only its own documents, and answers cite the pages they used.

## Run

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"   # paste as JWT_SECRET
# set OPENROUTER_API_KEY and LLM_MODEL in .env
docker compose up --build
```

Open http://localhost:8000, sign up, upload a document, then use Chat.

## Config

| `.env` variable | meaning |
|---|---|
| `DATABASE_URL` | Postgres connection; leave as-is for Compose |
| `JWT_SECRET` | random 64 hex chars; changing it logs everyone out |
| `OPENROUTER_API_KEY` | your OpenRouter key; without it chat answers fail with 502 |
| `LLM_MODEL` | OpenRouter model id, default `nvidia/nemotron-3-ultra-550b-a55b:free` |
| `STORAGE_DIR` | uploads inside the container; `/data` is the mounted volume |
| `COOKIE_SECURE` | set `true` when serving over HTTPS |
| `CHAT_DAILY_LIMIT` | questions per user per day; `0` disables the cap |
| `ALLOW_SIGNUP` | `true` allows signup, capped at 20 total users; `false` closes signup once one account exists |
| `TRUSTED_PROXIES` | comma-separated proxy IPs/CIDRs allowed to set `X-Forwarded-For` |

## Data

- `uploads` Docker volume — uploaded files, one folder per user id.
- `pgdata` Docker volume — users, chunks, embeddings, chats.

`docker compose down` keeps both. `docker compose down -v` deletes everything.

There are no migrations. Startup only creates missing tables and indexes, so
before changing an existing table add Alembic or recreate the `pgdata` volume.

## Tests and development

```bash
docker compose run --rm backend pytest -q
cd frontend && npm install && npm run dev   # http://localhost:5173, proxies /api to :8000
```

To ingest faster, run more workers (the queue is safe for it):

```bash
docker compose up -d --scale worker=3
```

## Limits

- A PDF must have a text layer. Scanned PDFs fail with "no extractable text".
- No OCR, images, website import, password reset, sharing or streaming.
- Logins lock for 15 minutes after 5 failures per email and client.
- Ingestion runs in the worker service; jobs retry twice before failing.
