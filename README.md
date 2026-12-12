# IntentLock — AI Coding Agent Requirement Verifier

**IntentLock answers:** “Does this code satisfy what the developer originally requested, and where is the evidence?”

It converts a natural-language request into testable acceptance criteria, inspects an uploaded repository, links criteria to code and tests, runs selected tests in an isolated runner, and produces an evidence-based report.

## Product principles

- A criterion is `satisfied`, `partial`, `missing`, or `unverified`.
- A missing test is not automatically proof that an implementation is missing.
- AI may explain evidence, but it cannot invent evidence or override deterministic verification status.
- Every evidence row is linked to an analysis run and a verification run. A later run does not overwrite the previous run's evidence.
- Uploaded repositories are untrusted input. ZIP extraction is hardened and test execution is opt-in and isolated.

## Current implementation

### Core workflow
- Natural-language requirement intake.
- Deterministic acceptance-criteria compiler, with optional OpenAI-compatible LLM assistance.
- Review, edit and approve acceptance criteria.
- Secure ZIP upload with traversal, symlink, duplicate-path, size, expansion and compression-ratio checks.
- Python AST analysis and basic JavaScript/TypeScript indexing.
- Symbol, logic, test and execution evidence matching.
- Traceability graph and evidence explorer data.
- Selected pytest execution in a Docker runner (disabled by default).
- Verification report, dashboard statistics, PDF and JSON export.
- Per-user project isolation.

### Supabase integration
- **Supabase Auth** owns registration, password verification, sessions and token refresh. IntentLock does not store user passwords or issue its own login tokens.
- **Supabase PostgreSQL** stores user profiles and all application records: projects, repository metadata and versions, requirements, criteria, analysis runs, symbols, evidence, test cases, executions and verification reports.
- **Supabase Storage** stores original repository ZIP archives in a private bucket. The backend extracts a temporary working copy for analysis; it can restore that copy from Storage after a backend restart.
- The frontend only calls the FastAPI backend. Supabase service-role credentials and the database password are backend-only secrets.

## Architecture

```text
React + Vite frontend
        |
        | HTTPS + Supabase access token
        v
FastAPI backend ----------------------> Supabase Auth
        |                                  (signup/login/refresh/logout)
        |
        +---- SQLAlchemy + psycopg -----> Supabase PostgreSQL
        |                                  (profiles + IntentLock records)
        |
        +---- private Storage API ------> Supabase Storage
        |                                  (original repository ZIPs)
        |
        +---- isolated Docker runner --> selected pytest tests
        |
        +---- compiler / AST analyzer / traceability / verifier / reports
```

## 1. Create and configure Supabase

Create a Supabase project. In **Project Settings → API**, copy:
- Project URL.
- Publishable key (or legacy anon key).
- Secret/service-role key. This key is used only by the backend for private Storage operations. Never put it in the frontend or commit it.

In **Project Settings → Database**, copy a PostgreSQL connection string. Prefer the Session pooler for a long-running FastAPI service; use the exact host, port and username Supabase displays. Convert the URL to SQLAlchemy's psycopg form:

```text
postgresql+psycopg://USER:PASSWORD@HOST:PORT/postgres?sslmode=require
```

URL-encode special characters in the database password (`@`, `#`, `/`, `?`, `%`, etc.).

### Create the private repository bucket

Open **SQL Editor** in Supabase and run:

```sql
insert into storage.buckets (id, name, public)
values ('intentlock-repositories', 'intentlock-repositories', false)
on conflict (id) do update set public = false;
```

The backend accesses this bucket with the service-role key after it has checked the authenticated user's project ownership. Do not make this bucket public.

### Authentication settings

In **Authentication → URL Configuration**, set your deployed frontend URL as the Site URL and add local and deployed callback URLs to Redirect URLs if you later enable email links. Email confirmation can remain enabled. If enabled, the UI tells a new user to confirm their email before signing in. For a controlled hackathon demo, you may disable email confirmation in Supabase Auth settings, but do not disable password security.

## 2. Backend setup (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `backend/.env` and fill these values:

```env
SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
SUPABASE_ANON_KEY=YOUR_SUPABASE_PUBLISHABLE_OR_ANON_KEY
SUPABASE_SERVICE_ROLE_KEY=YOUR_SUPABASE_SERVICE_ROLE_KEY
SUPABASE_STORAGE_BUCKET=intentlock-repositories
SUPABASE_STORAGE_REQUIRED=true

DATABASE_URL=postgresql+psycopg://postgres.PROJECT_REF:URL_ENCODED_DB_PASSWORD@YOUR_POOLER_HOST:5432/postgres?sslmode=require
AUTO_CREATE_SCHEMA=true
AUTH_ENABLED=true
ENVIRONMENT=production
CORS_ORIGINS=http://localhost:5173,https://YOUR-FRONTEND.vercel.app
```

Keep the optional LLM values blank if you want the deterministic local compiler:

```env
LLM_BASE_URL=
LLM_API_KEY=
LLM_MODEL=
```

On first startup, SQLAlchemy creates the IntentLock application tables in the Supabase database when `AUTO_CREATE_SCHEMA=true`. This is a fresh-schema bootstrap, not a general-purpose schema migration system; back up the database before applying future model changes.

Run the backend:

```powershell
uvicorn app.main:app --reload --port 8000
```

Open `http://127.0.0.1:8000/docs` and check `/health`. `/api/meta` reports the configured auth, database and repository-storage providers.

> Production mode deliberately refuses to start if `DATABASE_URL` is SQLite, Supabase Auth is not configured, or required Supabase Storage is missing.

## 3. Frontend setup

```powershell
cd frontend
npm install
Copy-Item .env.example .env
```

Set `frontend/.env`:

```env
VITE_API_URL=http://localhost:8000
```

Then:

```powershell
npm run dev
```

Open `http://localhost:5173`. The frontend keeps the short-lived access token and rotating refresh token in `sessionStorage`; it refreshes the session through the backend when an API request receives an expired-token response. The backend validates every bearer token against Supabase Auth.

## 4. Database and data ownership

The database includes the full workflow rather than only a users table:

- `users` — minimal profile mirror keyed by the Supabase Auth UUID; no password hash.
- `projects` — owner, name and description.
- `repositories` / `repository_versions` — repository metadata and Storage object path.
- `requirements` / `criteria` — original request and acceptance criteria.
- `analysis_runs` / `code_symbols` / `test_cases` — parsed repository inventory.
- `evidence` — source path, line range, explanation, confidence, analysis run and verification run.
- `test_criterion_links` / `test_executions` / `test_results` — test mapping and execution history.
- `verification_runs` — immutable per-run summary snapshots.

The backend scopes project queries by the authenticated Supabase user ID. A user cannot read, update, upload to or delete another user's project by guessing its ID.

## 5. Repository upload and safe test execution

Repository ZIPs are stored in the private Supabase Storage bucket. A temporary extracted copy is used by the analyzer and runner. If the backend restarts and the extracted directory is gone, IntentLock downloads the original ZIP from Storage and re-runs safe extraction.

Docker test execution is disabled by default:

```env
ENABLE_DOCKER_TESTS=false
```

For local controlled testing only, build the runner image from the repository root:

```powershell
docker build -t intentlock-test-runner:local -f backend/sandbox/Dockerfile backend/sandbox
```

Then set `ENABLE_DOCKER_TESTS=true` in the backend environment and restart. The runner disables network access, uses a read-only root filesystem, mounts the source repository read-only, and applies CPU, memory, PID and time limits. Do not expose a Docker socket to an untrusted public multi-tenant deployment. For a public product, move execution to a dedicated isolated worker/VM.

## 6. Benchmarks and end-to-end demo

Build the benchmark ZIPs from the project root:

```powershell
python benchmarks/build_benchmark_zips.py
```

Use this requirement:

> Implement a password reset feature with email verification, token expiration, single-use reset tokens and secure password hashing.

Then:
1. Create a project.
2. Submit the requirement.
3. Compile acceptance criteria.
4. Review and approve the criteria.
5. Upload `benchmarks/dist/incomplete.zip`.
6. Analyze and verify; inspect missing/partial/unverified criteria and evidence.
7. Upload `benchmarks/dist/corrected.zip` as a new repository version.
8. Analyze and verify again.
9. Compare the reports and export PDF/JSON.

## 7. API overview

- `POST /api/auth/register`, `/login`, `/refresh`, `/logout`; `GET /api/auth/me`, `/session`.
- `POST /api/projects`; `GET/PATCH/DELETE /api/projects/{id}`.
- `POST /api/projects/{id}/requirements`; compile and manage criteria.
- `POST /api/projects/{id}/repository`; list repository versions.
- `POST /api/projects/{id}/analyze`; inspect symbols and tests.
- `POST /api/projects/{id}/verify`; `GET /api/projects/{id}/verification-runs`, `/traceability` and `/graph`.
- `GET /api/projects/{id}/report`; export JSON and PDF.
- `POST /api/projects/{id}/tests/run`; inspect selected test execution history.
- `GET /health`; `GET /api/meta`; `GET /api/dashboard`.

## 8. Deployment (Render + Vercel)

### Render backend
- Create a Python Web Service pointing to the repository.
- Root directory: `backend`.
- Build command: `pip install -r requirements.txt`.
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
- Add every Supabase and application variable from `backend/.env` to Render Environment. Do not upload `.env` to Git.
- Set `ENVIRONMENT=production`, `AUTH_ENABLED=true`, `AUTO_CREATE_SCHEMA=true`, and `SUPABASE_STORAGE_REQUIRED=true`. The local `.env.example` uses `ENVIRONMENT=development`; override it on Render.
- Set `CORS_ORIGINS` to the exact Vercel frontend origin (comma-separated if you also need localhost).
- Keep `ENABLE_DOCKER_TESTS=false` on the public web service unless you have deployed a dedicated isolated runner.

### Vercel frontend
- Import the repository and set Root Directory to `frontend`.
- Build command: `npm run build`.
- Output directory: `dist`.
- Add `VITE_API_URL=https://YOUR-RENDER-SERVICE.onrender.com`.
- Redeploy after changing environment variables.

### Secret handling
- Never add `.env`, database passwords, Supabase service-role keys or LLM API keys to Git.
- Only the public Supabase key may be used in browser code; this project does not need a Supabase browser client because all application data access goes through FastAPI.
- Rotate any secret that was accidentally committed or shared.

## 9. Existing local SQLite data

The application now requires `DATABASE_URL` and is configured to use Supabase PostgreSQL; SQLite is used only by the isolated automated test fixture. The new deployment is designed for a fresh Supabase database. Existing local SQLite test accounts are not copied into Supabase Auth because Supabase owns password credentials and the old password hashes are not portable as Supabase passwords. Create a new account in the upgraded application. Existing local projects and reports also remain in the old SQLite file unless you explicitly migrate them; do not delete that file until you have decided whether any local demo data needs to be retained.

## 10. Known limitations

- Python receives the deepest AST analysis. JavaScript/TypeScript receive basic indexing and heuristic matching.
- Static analysis is not formal proof of runtime correctness.
- A missing test is not proof of a missing implementation.
- LLM explanations are narrative only and cannot change deterministic status.
- Selected pytest execution is Docker-only and opt-in; the hosted API should not execute untrusted source directly.
- Supabase schema auto-creation is intended for a new project. Use controlled migrations and backups for future schema evolution.
