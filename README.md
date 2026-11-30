# ATS Score Checker Backend (`ats-backend`)

FastAPI + async SQLAlchemy 2.0 backend for the internal Algoworks HR ATS Score Checker.

## Prerequisites
- Docker & Docker Compose (v2+)
- No local Python or virtualenv installation required.

## First Run
1. `cp .env.example .env`
2. `docker compose up --build -d`
3. `docker compose run --rm api alembic revision --autogenerate -m "initial tables"`
4. `docker compose run --rm api alembic upgrade head`

## Common Commands
- Start containers: `docker compose up --build -d` (`make up`)
- Health check: `curl http://localhost:8000/api/health`
- Swagger docs: `http://localhost:8000/docs`
- Apply migrations: `docker compose run --rm api alembic upgrade head` (`make migrate`)
- Check DB tables: `docker compose exec db psql -U postgres -d ats_db -c "\dt"`
- Run tests: `docker compose run --rm api pytest -q` (`make test`)
- Run linter: `docker compose run --rm api ruff check .` (`make lint`)

## Warm Cron
- `.github/workflows/warm-api.yml` pings `/api/warm` every 15 minutes to keep the Render service warm.
- The workflow file must be committed to the default branch (`main`) for GitHub Actions to schedule it.
- Override the fallback URL with the `RENDER_WARM_URL` repository secret or variable; manual runs are available via `workflow_dispatch`.
- The in-app keep-alive loop is a fallback: set `KEEP_ALIVE_ENABLED=true` and `KEEP_ALIVE_URL` (or rely on Render's `RENDER_EXTERNAL_URL`), with `KEEP_ALIVE_IDLE_SECONDS` below Render's idle timeout.

## Adding a Dependency
1. Add the package to `requirements.txt` (runtime) or `requirements-dev.txt` (dev-only).
2. Re-pin inside Docker if needed and rebuild: `docker compose build --no-cache api && docker compose up -d`.

## Neon & Render Environment Mapping
- `DATABASE_URL`: Neon **pooled** URL (`-pooler` hostname) in prod; `postgresql://postgres:postgres@db:5432/ats_db` locally.
- `MIGRATION_DATABASE_URL`: Neon **direct** URL (no `-pooler`) for `alembic upgrade head`; same as `DATABASE_URL` locally.
- `DB_SSL`: `true` on Render/Neon (converts to `?ssl=require` and strips `sslmode`/`channel_binding`); `false` locally.
- `CORS_ORIGINS`: Comma-separated allowed frontend origins.
- Render build: `pip install -r requirements.txt`
- Render start: `gunicorn app.main:app -k uvicorn.workers.UvicornWorker -w 2 -b 0.0.0.0:$PORT`
- Render health check: `/api/health` (run migrations manually with `MIGRATION_DATABASE_URL`, never in start command).
