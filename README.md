# ATS Score Checker Backend (`ats-backend`)

FastAPI + async SQLAlchemy 2.0 backend for the internal **Algoworks HR ATS Score Checker**.  
Accepts a Job Description (pasted text or file) and up to 20 candidate resumes, extracts text asynchronously, scores each candidate using **Claude** or **Gemini** via `ats_ai`, recomputes weighted scores & verdicts on the server, persists everything in PostgreSQL, and serves ranked results and history to the React frontend.

---

## Tech Stack

- **Runtime & API:** Python 3.12, FastAPI, Pydantic v2, `pydantic-settings`, Gunicorn + UvicornWorker
- **Database & Migrations:** PostgreSQL 16 (Docker locally / Neon in prod), SQLAlchemy 2.0 Async + `asyncpg`, Alembic
- **Auth & Security:** PyJWT (access + refresh tokens), `bcrypt` password hashing, `JWTAuthMiddleware`, CORS
- **File Parsing & Storage:** `pypdf`, `python-docx`, `asyncio.to_thread`, DB-backed `stored_files` (`BYTEA`)
- **AI Providers:** `ats_ai` engine with Anthropic **Claude** (`anthropic`) and Google **Gemini** (`google-genai`)
- **Testing & Linting:** `pytest`, `pytest-asyncio`, `httpx`, `ruff`

---

## Project Structure

```text
ats-backend/
├── alembic/                 # Async Alembic config & versioned migrations
├── app/
│   ├── api/                 # Routers & auth dependencies (health, auth, analyses, deps)
│   ├── core/                # Settings (config.py), JWT/bcrypt (security.py), middleware.py
│   ├── schemas/             # Pydantic v2 request/response & ats_ai validation schemas
│   ├── scripts/seed.py      # Idempotent HR account seeder (bcrypt)
│   ├── services/            # parser.py, storage.py, llm_provider.py, scoring.py, startup.py
│   ├── workers/analyzer.py  # Background worker running ats_ai.analyze()
│   ├── db.py                # Async engine, session maker, to_asyncpg_url()
│   ├── main.py              # FastAPI app, lifespan sweep, OpenAPI binary patch, CORS
│   └── models.py            # SQLAlchemy 2.0 ORM models (6 tables)
├── ats_ai/                  # AI scoring package (prompts, providers, scorer, validation)
├── tests/                   # Automated pytest suite (23 tests)
├── Dockerfile               # Multi-stage build (builder, dev, prod non-root gunicorn)
├── docker-compose.yml       # Local Postgres 16 + FastAPI dev server
├── pyproject.toml           # Pytest & Ruff config
├── requirements.txt         # Pinned runtime dependencies (used by Render & Docker prod)
└── requirements-dev.txt     # Runtime + pinned test/lint dependencies
```

---

## API Endpoints Overview

| Method & Path | Auth | Purpose |
| :--- | :--- | :--- |
| `GET /api/health` | Public | Lightweight liveness check (`{"status": "ok"}`) |
| `GET /api/warm` | Public | Runs `SELECT 1` on Postgres to keep Render + Neon warm |
| `POST /api/auth/signup` | Public | Register user & return access + refresh JWTs |
| `POST /api/auth/login` | Public | Authenticate user & return access + refresh JWTs |
| `POST /api/auth/refresh` | Public | Exchange refresh token for new access + refresh tokens |
| `POST /api/auth/logout` | Public | Stateless logout confirmation |
| `GET /api/auth/me` | Bearer | Current authenticated user profile |
| `GET /api/auth/users` | Bearer | List registered/seeded HR users |
| `POST /api/analyses` | Bearer | Multipart upload (JD + 1–20 resumes); queues async AI scoring (`202`) |
| `GET /api/analyses` | Bearer | Paginated history, KPI stats, search, `days` & `model` filters |
| `GET /api/analyses/{job_id}` | Bearer | Live job progress + ranked candidate cards |
| `GET /api/analyses/{job_id}/resumes/{resume_id}` | Bearer | Detailed section scores, weighted points, `extracted_text`, recommendations |

*(Note: PDF assessment reports are generated client-side on the React frontend from the detail endpoint response.)*

---

## Prerequisites

- **Docker & Docker Compose (v2+)**
- **Git** *(Windows developers should use **PowerShell** or **Git Bash**)*
- No local Python, `pip`, or PostgreSQL installation is required.

---

## First Run (Local Development)

1. **Create `.env` from `.env.example`:**
   ```bash
   cp .env.example .env
   ```
   Inside `.env`, set:
   - `SEED_DEFAULT_PASSWORD=<your-local-dev-password>`
   - `ANTHROPIC_API_KEY=...` and/or `GEMINI_API_KEY=...`

2. **Build and start PostgreSQL + FastAPI:**
   ```bash
   docker compose up --build -d
   ```

3. **Apply Alembic migrations & seed the 6 HR accounts:**
   ```bash
   docker compose run --rm api alembic upgrade head
   docker compose run --rm api python -m app.scripts.seed
   ```

4. **Verify locally:**
   - Health check: `http://localhost:8000/api/health` → `{"status":"ok"}`
   - DB warm check: `http://localhost:8000/api/warm` → `{"status":"warm","db":"ok",...}`
   - Interactive Swagger Docs: `http://localhost:8000/docs`

---

## Daily & Verification Commands

```bash
# Start containers (no rebuild needed unless Dockerfile/requirements changed)
docker compose up -d

# Run full test suite (23 tests)
docker compose run --rm api pytest -q

# Run Ruff linter
docker compose run --rm api ruff check .

# Watch live API logs / stop containers
docker compose logs -f api
docker compose down

# Inspect database tables in local Postgres
docker compose exec db psql -U postgres -d ats_db -c "\dt"
```

### Generating New Migrations
Always edit `app/models.py` first — never apply manual SQL in production:
```bash
docker compose run --rm api alembic revision --autogenerate -m "describe_change"
docker compose run --rm api alembic upgrade head
```

### Adding a Dependency
1. Append the package to `requirements.txt` (runtime) or `requirements-dev.txt` (dev-only).
2. Pin exact versions inside a disposable Python 3.12 container and rebuild:
   ```bash
   docker run --rm -v "${PWD}:/app" -w /app python:3.12-slim sh -c "pip install --no-cache-dir -r requirements.txt && pip freeze | sort > /tmp/runtime.txt && cp /tmp/runtime.txt requirements.txt && pip install --no-cache-dir -r requirements-dev.txt && pip freeze | sort > /tmp/all.txt && { echo '-r requirements.txt'; comm -13 /tmp/runtime.txt /tmp/all.txt; } > requirements-dev.txt"
   docker compose up --build -d
   ```

---

## Key Design Rules & Behavior

- **Server-Side Scoring:** `overall_score` and `verdict` (`75–100`: `strong`, `50–74.99`: `moderate`, `<50`: `weak`) are always recomputed on the server from `section_scores` and `section_weights` (default `skills 35%`, `experience 35%`, `education 15%`, `certifications 15%`).
- **File Parsing (`app/services/parser.py`):** Runs via `asyncio.to_thread` for `.pdf` (`pypdf`), `.docx` (`python-docx`, paragraphs + tables), `.txt`, and `.rtf`. Scanned image PDFs and true binary `.doc` files fail gracefully per-resume without blocking the batch.
- **Ephemeral Disk Safety:** Uploaded files are stored in Postgres (`stored_files`) behind a `Storage` interface (`app/services/storage.py`), and `run_startup_sweep()` marks orphaned `"processing"` rows as `"failed"` on server restart.
- **Tenant Isolation:** Every `/api/analyses*` query filters by `AnalysisJob.user_id == current_user.id` and returns `404` for other users' jobs.

---

## Neon & Render Production Deployment

### Environment Variables Mapping

| Variable | Local Docker | Render / Neon Production |
| :--- | :--- | :--- |
| `PYTHON_VERSION` | *(Docker 3.12)* | `3.12.8` |
| `DATABASE_URL` | `postgresql://postgres:postgres@db:5432/ats_db` | Neon **Pooled** URL (`-pooler` hostname) |
| `MIGRATION_DATABASE_URL` | Same as `DATABASE_URL` | Neon **Direct** URL (no `-pooler`, CLI migrations only) |
| `DB_SSL` | `false` | `true` (`to_asyncpg_url()` converts to `?ssl=require`) |
| `JWT_SECRET` | Local placeholder | Strong 32+ char random secret |
| `JWT_ALGORITHM` | `HS256` | `HS256` |
| `ACCESS_TOKEN_MINUTES` | `60` | `60` |
| `REFRESH_TOKEN_DAYS` | `7` | `7` |
| `LLM_PROVIDER` | `claude` | `claude` or `gemini` |
| `CLAUDE_MODEL` / `GEMINI_MODEL` | `claude-haiku-5-5` / `gemini-3.5-flash-lite` | Active model IDs |
| `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` | Local test key | Production API key(s) |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173` | Local origins + deployed React URL(s) |

### Render Settings
- **Runtime:** Python 3
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `gunicorn app.main:app -k uvicorn.workers.UvicornWorker -w 2 -b 0.0.0.0:$PORT`
- **Health Check Path:** `/api/health`
- **Keep-Warm:** Point UptimeRobot or cron-job.org to `GET /api/warm` every 10–14 minutes during demo/office hours.
- **Neon Pooler Note:** If `DuplicatePreparedStatementError` appears via Neon's `-pooler`, add `connect_args={"statement_cache_size": 0}` in `app/db.py` (and `prepared_statement_cache_size=0` on the URL).

### Running Migrations & Seed on Neon
Never run migrations inside the Render start command. Run them manually against Neon's **Direct** URL:
```powershell
docker compose run --rm `
  -e "MIGRATION_DATABASE_URL=<NEON_DIRECT_URL>" `
  -e "DATABASE_URL=<NEON_DIRECT_URL>" `
  -e "DB_SSL=true" `
  api alembic upgrade head

docker compose run --rm `
  -e "DATABASE_URL=<NEON_DIRECT_URL>" `
  -e "DB_SSL=true" `
  -e "SEED_DEFAULT_PASSWORD=<STRONG_PASSWORD>" `
  api python -m app.scripts.seed
```
