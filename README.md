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
| `LLM_MODEL` | OpenRouter model id, default `google/gemma-4-26b-a4b-it` |
| `STORAGE_DIR` | uploads inside the container; `/data` is the mounted folder |

## Data

- `./data` — uploaded files, one folder per user id.
- `pgdata` Docker volume — users, chunks, embeddings, chats.

`docker compose down` keeps both. `docker compose down -v` deletes the database.

## Tests and development

```bash
docker compose run --rm backend pytest -q
cd frontend && npm install && npm run dev   # http://localhost:5173, proxies /api to :8000
```

## Limits

- A PDF must have a text layer. Scanned PDFs fail with "no extractable text".
- No OCR, images, website import, password reset, sharing or streaming.
- Ingestion runs in the worker service; jobs retry twice before failing.
