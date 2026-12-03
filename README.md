# Private RAG

Private document chat. Sign up, upload PDF/DOCX/TXT files, ask questions. Each
account sees only its own documents, and answers cite the pages they used.
Whole-document questions use a summary built at ingest and refined by a separate
summarizer service.

## Run

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"   # paste as JWT_SECRET
# set OPENROUTER_API_KEY and LLM_MODEL in .env
docker compose up --build
```

The app listens on `127.0.0.1:8000` only. Open http://localhost:8000, sign up,
upload a document, then use Chat.

## Public hosting

Compose publishes the port on localhost on purpose. To serve it publicly, put a
TLS proxy in front and keep the app port private:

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

## Config

| `.env` variable | meaning |
|---|---|
| `DATABASE_URL` | Postgres connection; keep the password equal to `POSTGRES_PASSWORD` |
| `POSTGRES_PASSWORD` | database password; Compose refuses to start without it |
| `JWT_SECRET` | random 64 hex chars; changing it logs everyone out |
| `OPENROUTER_API_KEY` | your OpenRouter key; without it chat answers fail with 502 |
| `LLM_MODEL` | OpenRouter model id, default `nvidia/nemotron-3-ultra-550b-a55b:free` |
| `STORAGE_DIR` | uploads inside the container; `/data` is the mounted volume |
| `UPLOAD_MAX_BYTES` | largest single file, default 524288000 (500 MB) |
| `USER_STORAGE_BYTES` | total storage per user, default 5368709120 (5 GB) |
| `MAX_DOC_PAGES` | PDF page cap, default 2000 |
| `MAX_DOC_CHARS` | extracted character cap, default 5000000 |
| `DOCX_EXPANDED_BYTES` | DOCX zip-expansion cap, default 52428800 (50 MB) |
| `COOKIE_SECURE` | set `true` when serving over HTTPS |
| `CHAT_DAILY_LIMIT` | questions per user per day; `0` disables the cap |
| `GLOBAL_DAILY_LIMIT` | questions across all users per day; `0` disables the cap |
| `SIGNUP_IP_LIMIT` | signups per IP per hour, default 5 |
| `MAX_USERS` | total account cap, default 20 |
| `ALLOW_SIGNUP` | `true` allows signup; `false` closes signup once one account exists |
| `TRUSTED_PROXIES` | comma-separated proxy IPs/CIDRs allowed to set `X-Forwarded-For` |

## Data

- `uploads` Docker volume — uploaded files, one folder per user id.
- `pgdata` Docker volume — users, chunks, embeddings, chats, summaries.

`docker compose down` keeps both. `docker compose down -v` deletes everything.

Startup creates missing tables and adds new columns with idempotent
`ALTER TABLE ... IF NOT EXISTS` statements, so an existing `pgdata` volume keeps
working. There is still no general schema-migration tool; add Alembic before
changing a column type or dropping one.

## Summaries

Every successful ingest builds a short extractive summary from the opening and
sampled passages. A separate `summarizer` service then sends up to 20 sampled
passages (about 16,000 characters) to the configured model and stores a
150–250 word overview. If the model call fails, the extractive summary remains
and chat keeps working. Chat adds these overviews only for whole-document
questions ("summarize", "overview", "what is this about"), with normal citation
markers.

The summary text is sent to OpenRouter like any other chat excerpt. Use a paid
zero-retention model or a local model for confidential material.

## Tests and development

```bash
docker compose run --rm backend pytest -q
cd frontend && npm install && npm run dev   # http://localhost:5173, proxies /api to :8000
```

To ingest faster, run more workers (the queue is safe for it):

```bash
docker compose up -d --scale worker=3
```

The summarizer claims a separate job kind, so it can scale independently:

```bash
docker compose up -d --scale summarizer=2
```

## Limits

- A PDF must have a text layer. Scanned PDFs fail with "no extractable text".
- Files above 500 MB, documents above 2,000 pages or 5,000,000 characters, and
  users above 5 GB total storage are rejected with a 413.
- No OCR, images, website import, password reset, sharing or streaming.
- Logins lock for 15 minutes after 5 failures per email and client.
- Ingestion runs in the worker service; failed documents show the error and can
  be retried from the Documents page.
