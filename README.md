# IntentLock — AI Coding Agent Requirement Verifier

IntentLock checks whether a code repository provides evidence that it satisfies a developer's original feature request.

## MVP capabilities
- Natural-language requirement input and deterministic requirement compiler.
- Optional OpenAI-compatible LLM compiler (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`).
- ZIP repository upload with path traversal protection and file-size limits.
- Python AST analysis: functions, classes, imports, routes and test functions.
- Requirement-to-code evidence matching and traceability graph data.
- Statuses: `satisfied`, `partial`, `missing`, `unverified`.
- Docker-isolated selected pytest execution (disabled unless Docker is available and explicitly enabled).
- Multi-page React workspace: dashboard, projects, requirements, repository analysis, traceability, tests and PDF/JSON reports.
- Session-based login/register when authentication is enabled; token-aware API client.
- SQLite by default; PostgreSQL supported via `DATABASE_URL`.

> Verification is evidence-based assistance, not a formal proof of correctness. A missing test is not automatically proof that an implementation is missing. IntentLock uses `unverified` when evidence is insufficient.

## Requirements
- Python 3.11+
- Node.js 20+
- Docker Desktop / Docker Engine (only for isolated test execution)
- Optional LLM API key for richer requirement decomposition

## Quick start

### 1. Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

SQLite is used by default. To use PostgreSQL, set `DATABASE_URL` in `backend/.env`.

### 2. Frontend
```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```
Open http://localhost:5173.

### 3. Benchmark repositories
Two ready-to-use benchmark repositories are included:
- `benchmarks/incomplete/` — intentionally incomplete password-reset implementation.
- `benchmarks/corrected/` — corrected reference implementation.

Build ZIP archives from the repository root:
```bash
python benchmarks/build_benchmark_zips.py
```
Upload the generated ZIPs through the Repository page. The generated archives are build artifacts; the benchmark source folders are committed to Git.

## Docker test runner
The runner executes only selected pytest files inside a Docker container with:
- network disabled
- read-only root filesystem
- memory / CPU / PID limits
- bounded execution time
- repository mounted read-only
- temporary writable `/tmp`

Enable it in `backend/.env`:
```env
ENABLE_DOCKER_TESTS=true
```
Docker must be installed and available to the backend process. Build the dedicated runner image once (while online): `docker build -t intentlock-test-runner:local -f backend/sandbox/Dockerfile backend/sandbox`. The actual test container then runs with networking disabled and does not install packages at runtime. The runner executes only selected pytest files. Treat uploaded repositories as untrusted. Do not expose Docker socket to untrusted multi-tenant deployments. For a public deployment, use a dedicated isolated worker/VM and stronger sandboxing.

## LLM mode (optional)
Set:
```env
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=your_key
LLM_MODEL=your_model_name
```
The backend calls an OpenAI-compatible `/chat/completions` endpoint. If these values are absent or the call fails, deterministic local compilation is used. Never commit secrets.

## Main API
- `POST /api/projects` — create project
- `POST /api/projects/{id}/requirements` — save natural-language request
- `POST /api/projects/{id}/compile` — compile into acceptance criteria
- `POST /api/projects/{id}/repository` — upload ZIP
- `POST /api/projects/{id}/analyze` — analyze extracted repository
- `POST /api/projects/{id}/verify` — verify criteria against code evidence
- `POST /api/projects/{id}/tests/run` — execute selected pytest node IDs in Docker
- `GET /api/projects/{id}/report` — full report
- `GET /api/projects/{id}/graph` — graph nodes and edges
- `GET /health` — health check

## Important limitations
- The initial analyzer deeply parses Python. Other languages are indexed as text and receive basic heuristic matching only.
- Static code presence is not proof of runtime correctness.
- Test execution is opt-in and Docker-only.
- LLM outputs are validated and never treated as verification evidence by themselves.
- This is a hackathon MVP, not a production security scanner.

## Suggested demo
1. Create a project and enter: "Implement password reset with email verification, expiring tokens, one-time use and hashed password storage."
2. Compile criteria.
3. Run `python benchmarks/build_benchmark_zips.py` from the repository root, then upload the generated ZIP from `benchmarks/` (start with the incomplete benchmark).
4. Analyze and verify.
5. Inspect evidence links and missing/unverified criteria.
6. Export the report as PDF or JSON.

## OxCode workflow
See `OXCODE_WORKFLOW.md` for suggested Plan/Agent prompts and a commit evidence checklist.

### Build the isolated test image
Run from the project root:
```bash
docker build -t intentlock-test-runner:local -f backend/sandbox/Dockerfile backend/sandbox
```
The image build downloads pytest once. Test execution itself is network-disabled.
