# ATS Score Checker Backend (`ats-backend`) — Complete Architecture & Flow Guide

An in-depth guide to understanding the design, end-to-end data flow, database architecture, configuration, and execution pipeline of the **Algoworks HR ATS Score Checker Backend**.

---

## 1. Project Overview & Objective

The **ATS Score Checker Backend** is a high-performance, asynchronous REST API built using **FastAPI** and **SQLAlchemy 2.0 (Async)**. It serves as the processing engine for Algoworks HR recruiters to automate candidate resume screening against Job Descriptions (JDs).

### Key Capabilities
- **Batch Evaluation**: Evaluates up to **20 candidate resumes** per job posting.
- **AI-Powered Evaluation**: Leverages Anthropic's Claude (`claude-sonnet-4-20250514`) to parse and evaluate resume suitability.
- **Weighted Section Scoring**: Computes objective scores across 4 key sections:
  - **Skills**: 35% default weight
  - **Experience**: 35% default weight
  - **Education**: 15% default weight
  - **Certifications**: 15% default weight
- **Categorical Verdicts**: Classifies candidates into **`strong`**, **`moderate`**, or **`weak`**.
- **Candidate Ranking / Leaderboard**: Fast sorting of candidates by score for recruiters.
- **Reporting**: Stores detailed feedback, keyword matches, gaps, and generated export reports.

---

## 2. Technology Stack & Architectural Decisions

| Layer / Component | Technology | Rationale |
| :--- | :--- | :--- |
| **Framework** | **FastAPI** (`0.165.0`) | Modern, high-performance async API framework with automatic OpenAPI/Swagger documentation. |
| **ORM & Database Client** | **SQLAlchemy 2.0** (`2.1.9`) + **asyncpg** (`0.32.0`) | Non-blocking, type-safe database queries with native PostgreSQL performance. |
| **Database** | **PostgreSQL 16** | Relational integrity with JSONB support for dynamic evaluation details and weighted parameters. |
| **Cloud DB Support** | **Neon Serverless Postgres** | Configured to support both pooled connections (for web workers) and direct connections (for migrations). |
| **Migrations** | **Alembic** (`1.20.1`) | Async DDL migration management integrated with SQLAlchemy metadata. |
| **Authentication** | **PyJWT** (`2.15.1`) + **bcrypt** (`5.0.0`) | Stateless JWT access tokens and secure password hashing. |
| **LLM Provider** | **Anthropic Claude Sonnet 4** | Advanced reasoning, structured JSON outputs, and large context windows for multi-page resumes. |
| **Deployment / Container** | **Docker** & **Docker Compose** | Multi-stage Dockerfile (`base`, `builder`, `dev`, `prod` using `gunicorn` + `uvicorn.workers.UvicornWorker`). |
| **Code Quality** | **Ruff** (`0.17.6`) + **Pytest** (`9.2.0`) | Lightning-fast linting/formatting and asynchronous testing framework. |

---

## 3. Current Implementation Status vs. Roadmap

```
ats-backend/
├── app/
│   ├── api/             # API Route Handlers
│   │   ├── health.py    # [IMPLEMENTED] GET /api/health endpoint
│   │   ├── auth.py      # [IMPLEMENTED] POST /api/auth/signup, login, /me, /users
│   │   ├── deps.py      # [IMPLEMENTED] Security dependencies (get_current_user, get_current_recruiter)
│   │   └── ...          # [ROADMAP] Jobs, Resumes, Scores, Reports routes
│   ├── core/            # App Core & Configuration
│   │   ├── config.py    # [IMPLEMENTED] Pydantic Settings (.env, JWT, DB, LLM config)
│   │   ├── security.py  # [IMPLEMENTED] Bcrypt hashing & PyJWT token generator
│   │   └── middleware.py# [IMPLEMENTED] Pure ASGI JWTAuthMiddleware (auth context + X-Process-Time)
│   ├── schemas/         # [IMPLEMENTED] Pydantic Request/Response validation schemas (UserSignupRequest, UserLoginRequest, UserResponse, TokenResponse)
│   ├── services/        # [ROADMAP] File parsing, Claude LLM integration, report generation
│   ├── workers/         # [ROADMAP] Async background batch processing
│   ├── scripts/         # Utility and operational scripts
│   │   └── seed.py      # [IMPLEMENTED] Pre-seeds 6 Algoworks HR recruiter accounts
│   ├── db.py            # [IMPLEMENTED] Async database engine & session generator (with Neon URL normalization)
│   ├── models.py        # [IMPLEMENTED] Complete SQLAlchemy 2.0 async ORM data models
│   └── main.py          # [IMPLEMENTED] FastAPI application entrypoint, CORS, JWTAuthMiddleware, lifespan handler
├── alembic/             # [IMPLEMENTED] Database migration environment
│   └── versions/        # Initial tables (a508f7d7a230) & team schema reconciliation (7377bdb4deba)
├── tests/               # Test suites
│   ├── conftest.py      # [IMPLEMENTED] Pytest async HTTP client fixture
│   └── test_health.py   # [IMPLEMENTED] Health check test
├── docker-compose.yml   # [IMPLEMENTED] Multi-container local dev environment (Postgres 16 + FastAPI)
├── Dockerfile           # [IMPLEMENTED] Multi-stage container build
├── Makefile             # [IMPLEMENTED] Developer productivity commands
└── requirements.txt     # [IMPLEMENTED] Pinned production dependencies
```

> **Current State**: The foundation is established: the complete data model, database connection engine (supporting cloud Neon & local Postgres), migration history, Docker multi-stage environment, seeding script, and health check route are fully in place. The next layer to build out will be the Pydantic schemas, service layer (resume parser & Claude LLM client), worker queue, and API endpoints.

---

## 4. Database Architecture & Entity Relationships

The data model in `app/models.py` defines 5 primary entities with strict constraints, cascading deletions, and performance indexes.

```mermaid
erDiagram
    USERS ||--o{ ANALYSIS_JOBS : "creates (1:N)"
    ANALYSIS_JOBS ||--o{ RESUMES : "contains (1:N)"
    RESUMES ||--o| RESUME_SCORES : "evaluates to (1:1)"
    RESUMES ||--o{ REPORTS : "generates (1:N)"

    USERS {
        uuid id PK "gen_random_uuid()"
        string name "max 150 chars"
        string email UK "unique, max 255 chars"
        text password_hash "bcrypt hashed"
        string role "default: hr_recruiter"
        timestamp created_at "now()"
    }

    ANALYSIS_JOBS {
        uuid id PK "gen_random_uuid()"
        uuid user_id FK "users.id (CASCADE)"
        string jd_title "optional, max 255"
        text jd_text "raw job description"
        text jd_file_path "optional JD file path"
        jsonb section_weights "skills: 35, exp: 35, edu: 15, cert: 15"
        string status "queued | processing | done | failed"
        integer total_resumes "constraint: 0 to 20"
        timestamp created_at "now()"
        timestamp completed_at "optional"
    }

    RESUMES {
        uuid id PK "gen_random_uuid()"
        uuid job_id FK "analysis_jobs.id (CASCADE)"
        string original_filename "max 255 chars"
        text file_path "storage path on disk/S3"
        string file_type "pdf | docx | doc | txt | rtf"
        text extracted_text "parsed resume text"
        string status "pending | queued | processing | done | failed"
        text error_message "error trace if failed"
        timestamp created_at "now()"
    }

    RESUME_SCORES {
        uuid id PK "gen_random_uuid()"
        uuid resume_id FK, UK "resumes.id (CASCADE, unique 1:1)"
        string candidate_name "extracted name"
        numeric overall_score "0.00 to 100.00"
        string verdict "strong | moderate | weak"
        text summary "executive AI summary"
        numeric education_score "0.00 to 100.00"
        numeric experience_score "0.00 to 100.00"
        numeric skills_score "0.00 to 100.00"
        numeric certifications_score "0.00 to 100.00"
        jsonb details "breakdown, matching keywords, gaps"
        string model_used "e.g. claude-sonnet-4-20250514"
        timestamp created_at "now()"
    }

    REPORTS {
        uuid id PK "gen_random_uuid()"
        uuid resume_id FK, UK "resumes.id (CASCADE, unique)"
        text file_path "path to generated PDF/document"
        timestamp generated_at "now()"
    }
```

### Key Database Design Highlights:
1. **UUID Primary Keys**: Every table uses PostgreSQL `gen_random_uuid()` for distributed, collision-free identification.
2. **Check Constraints**:
   - `ck_analysis_jobs_status`: Enforces `queued`, `processing`, `done`, `failed`.
   - `ck_analysis_jobs_total_resumes`: Enforces batch limits between `0` and `20`.
   - `ck_resumes_file_type`: Only allows `pdf`, `docx`, `doc`, `txt`, `rtf`.
   - `ck_resume_scores_overall`, `education`, `experience`, `skills`, `certifications`: Enforces bounds `0.00` to `100.00`.
   - `ck_resume_scores_verdict`: Enforces standard categorization: `strong`, `moderate`, `weak`.
3. **Optimized Indexes**:
   - `idx_analysis_jobs_user_id`: Compound index on `(user_id, created_at DESC)` for instantaneous dashboard loading of a recruiter's previous jobs.
   - `idx_resume_scores_overall_desc`: Dedicated index on `overall_score DESC` to sort and produce candidate leaderboards instantly.
   - `idx_resumes_job_id` and `idx_resume_scores_resume_id`: Fast join indexes.

---

## 5. End-to-End System Flow

The complete operational lifecycle is organized into 5 sequential phases:

```mermaid
flowchart TD
    subgraph Phase1["Phase 1: Authentication & Authorization"]
        A[HR Recruiter] -->|POST /api/auth/login email, password| B[Auth Service]
        B -->|Verify bcrypt hash against users table| C{Valid?}
        C -->|Yes| D[Issue JWT Bearer Token]
        C -->|No| E[401 Unauthorized]
    end

    subgraph Phase2["Phase 2: Job Creation & JD Ingestion"]
        D -->|POST /api/jobs with JD text + custom weights| F[Jobs Service]
        F -->|Insert record with status: queued| G[(analysis_jobs)]
    end

    subgraph Phase3["Phase 3: Resume Upload & Text Extraction"]
        D -->|POST /api/jobs/{id}/resumes multipart/form-data| H[Resume Ingestion]
        H -->|Check total <= 20 & size <= 5MB| I[Validate Files]
        I -->|Save files & extract text from PDF/DOCX| J[(resumes table)]
    end

    subgraph Phase4["Phase 4: Concurrency & LLM Evaluation"]
        J --> K[Async Worker Queue]
        K -->|Fetch Job JD + Resumes| L[Concurrency Semaphore limit: 4]
        L -->|Prompt Claude Sonnet 4 with JD + Weights + Resume| M[Anthropic Claude API]
        M -->|Return structured JSON evaluation| N[Parse Scores & Verdict]
        N -->|Calculate weighted overall score| O[(resume_scores table)]
    end

    subgraph Phase5["Phase 5: Leaderboard & Reporting"]
        O --> P[Update Job Status -> done]
        P -->|GET /api/jobs/{id}/results| Q[Recruiter Leaderboard ranked by overall_score]
        P -->|POST /api/resumes/{id}/report| R[Generate PDF Report]
        R --> S[(reports table)]
    end
```

### Detailed Phase Breakdown

#### Phase 1: Authentication
- HR recruiters log in with company credentials (`email` and `password`).
- The system checks the `users` table, which can be initialized via `app/scripts/seed.py`.
- On success, the API issues a signed JWT token (`HS256`, 60 minutes expiry by default) included in subsequent requests via the `Authorization: Bearer <token>` header.

#### Phase 2: Job Creation & Section Weighting
- Recruiter submits a job opening with either raw JD text or uploaded JD document.
- Section weights can be customized or default to:
  ```json
  {
    "skills": 35,
    "experience": 35,
    "education": 15,
    "certifications": 15
  }
  ```
- The `analysis_jobs` record is created in `queued` status.

#### Phase 3: Resume Ingestion & Validation
- Up to 20 candidate resumes are uploaded via multipart form data.
- System validates:
  - File count $\le 20$ (`settings.max_resumes`)
  - File size $\le 5$ MB (`settings.max_file_mb`)
  - Supported format: `.pdf`, `.docx`, `.doc`, `.txt`, `.rtf`
- Files are saved, and background text extraction populates `Resume.extracted_text`.

#### Phase 4: AI Analysis Pipeline (Claude Sonnet 4)
- An asynchronous worker processes resumes using an `asyncio.Semaphore(settings.llm_concurrency)` (default: 4 concurrent calls) to respect rate limits.
- The prompt provides:
  1. Complete Job Description text.
  2. The configured section weights.
  3. Extracted resume text.
- The LLM returns a structured assessment containing:
  - Candidate identified name.
  - Section scores (0-100) for Education, Experience, Skills, Certifications.
  - Overall calculated score (0-100).
  - Verdict categorization:
    - **`strong`**: Candidate exceeds or strictly matches essential requirements.
    - **`moderate`**: Candidate meets core requirements but has minor skill/experience gaps.
    - **`weak`**: Significant mismatch with requirements.
  - Executive summary and detailed analysis (matching keywords, missing requirements, strengths, red flags).
- The output is recorded into `resume_scores`.

#### Phase 5: Ranking, Completion, and PDF Generation
- When all resumes in a job are processed, `analysis_jobs.status` is updated to `done` and `completed_at` is timestamped.
- Recruiters retrieve candidate rankings sorted automatically using `idx_resume_scores_overall_desc`.
- Recruiters can generate/download a standalone PDF report stored and tracked in `reports`.

---

## 6. Configuration & Cloud Database Dynamics

Configuration is centrally managed via Pydantic Settings in `app/core/config.py`:

```python
class Settings(BaseSettings):
    database_url: str
    migration_database_url: str | None = None
    db_ssl: bool = False

    jwt_secret: str
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60

    llm_provider: str = "anthropic"
    llm_model: str = "claude-sonnet-4-20250514"
    anthropic_api_key: str = ""

    cors_origins: list[str] = ["http://localhost:3000"]
    max_resumes: int = 20
    max_file_mb: int = 5
    llm_concurrency: int = 4
```

### Neon Serverless vs. Local PostgreSQL Support
In cloud deployments like **Neon** (or Render):
- **Web Workers / FastAPI**: Connect via `DATABASE_URL`, which targets the Neon **pooled connection** (`-pooler` hostname) to handle many stateless async connections via PgBouncer.
- **Alembic Migrations**: Connect via `MIGRATION_DATABASE_URL`, which targets the Neon **direct unpooled connection** because Alembic DDL commands and transactional locks are incompatible with transaction-mode poolers.
- **`to_asyncpg_url` Helper (`app/db.py`)**:
  - Automatically transforms standard `postgres://` or `postgresql://` connection strings into `postgresql+asyncpg://`.
  - Automatically removes query parameters that conflict with asyncpg (e.g., `sslmode`, `channel_binding`).
  - Appends `ssl=require` when `DB_SSL=true`.

---

## 7. Developer & Operational Workflow

### Local Development with Docker Compose
```bash
# 1. Initialize environment configuration
cp .env.example .env

# 2. Build and start PostgreSQL and FastAPI containers
docker compose up --build -d
# or: make up

# 3. Run database migrations to head
docker compose run --rm api alembic upgrade head
# or: make migrate

# 4. Seed Algoworks HR users (requires SEED_DEFAULT_PASSWORD in .env)
docker compose run --rm api python -m app.scripts.seed

# 5. Access interactive Swagger API documentation
# http://localhost:8000/docs
```

### Pre-Seeded Algoworks HR Accounts
The `app/scripts/seed.py` script populates the initial HR recruiter roster:
- `vanshika.batra@algoworks.com`
- `harshit.arora@algoworks.com`
- `ashish.dwivedi@algoworks.com`
- `kali.agarwal@algoworks.com`
- `devesh.kumar@algoworks.com`
- `vaibhav.shukla@algoworks.com`

---

## 8. Summary of Components

| Component | File Path | Current Status |
| :--- | :--- | :--- |
| **App Entrypoint** | `app/main.py` | FastAPI app, CORS middleware, async lifespan context. |
| **Config Engine** | `app/core/config.py` | Pydantic Settings with env parsing and CORS normalization. |
| **Database Connector** | `app/db.py` | Async engine, sessionmaker, dependency `get_db()`, URL adapter. |
| **Data Models** | `app/models.py` | 5 complete ORM tables with UUIDs, cascade rules, check constraints. |
| **Alembic Migrations** | `alembic/` | Configured for async migrations with `env.py` and 2 revision files. |
| **Seed Script** | `app/scripts/seed.py` | Async bcrypt seeder for Algoworks HR accounts. |
| **Health API** | `app/api/health.py` | Standard `GET /api/health` monitoring endpoint. |
| **Tests** | `tests/test_health.py` | Pytest-asyncio test runner with ASGI client fixture. |
| **Containerization** | `Dockerfile`, `docker-compose.yml` | Multi-stage build with development hot-reloading & production gunicorn. |
