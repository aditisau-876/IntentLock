# IntentLock – AI-Powered Requirement Verification Platform

## Google sign-in setup

Google OAuth is implemented through Supabase Auth. Follow [`GOOGLE_AUTH_SETUP.md`](GOOGLE_AUTH_SETUP.md) to configure Google Cloud credentials, Supabase provider settings, redirect URLs, and frontend environment variables.

## Overview

**IntentLock** is an AI-powered developer assurance platform designed to verify whether a software application actually fulfils the requirements originally specified by the developer.

In modern software development, AI coding assistants can generate code quickly, but the generated implementation does not always satisfy the complete user requirements. Some functionalities may be partially implemented, important conditions may be missing, or tests may fail to validate the intended behaviour.

IntentLock addresses this problem by analysing software requirements, examining the actual source code, identifying relevant tests, and generating evidence-based verification reports.

Instead of simply checking whether code exists, IntentLock focuses on a more important question:

**"Does the implemented software actually fulfil what was originally requested?"**

It establishes traceability between requirements, acceptance criteria, source code, test cases and verification results, helping developers understand what has been implemented correctly and what still needs attention.

---

## Problem Statement

AI-assisted software development has significantly increased the speed of code generation. However, faster code generation does not necessarily guarantee correctness or completeness.

Existing development workflows often rely on developers manually reviewing generated code and running tests. This can make it difficult to identify:

- Requirements that have been overlooked.
- Functionalities that are only partially implemented.
- Missing or insufficient test coverage.
- Tests that do not properly validate the requested behaviour.
- Code that exists but does not provide meaningful functionality.
- Gaps between the original requirements and the final implementation.

IntentLock aims to bridge this gap by providing an automated, evidence-driven requirement verification workflow.

---

## Key Features

### 1. Requirement Management

- Accepts software requirements written in natural language.
- Converts requirements into structured acceptance criteria.
- Supports deterministic requirement compilation.
- Provides optional LLM-assisted reasoning.
- Allows developers to review, edit and approve generated acceptance criteria.

### 2. Repository Upload and Management

- Supports uploading project repositories as ZIP archives.
- Maintains repository versions.
- Stores original repository archives in private Supabase Storage.
- Provides secure ZIP extraction.
- Protects against path traversal, symbolic links, duplicate paths and decompression bombs.
- Enforces configurable upload and extraction limits.

### 3. Intelligent Source Code Analysis

- Analyses uploaded source code.
- Extracts functions, classes, methods and other relevant code symbols.
- Performs Python AST-based analysis.
- Provides JavaScript and TypeScript source indexing.
- Identifies potential placeholder implementations and superficial code.
- Detects relevant tests and their associated source files.
- Generates structured code analysis results.

### 4. Requirement-to-Code Traceability

- Connects acceptance criteria with relevant source code.
- Identifies implementation evidence.
- Maps test cases to acceptance criteria.
- Displays relationships between requirements, code symbols and tests.
- Provides confidence-based evidence matching.
- Helps developers identify implementation gaps.

### 5. Automated Test Execution

- Supports selected pytest test execution.
- Provides Docker-based isolated test execution.
- Applies execution timeouts and resource limits.
- Captures test results, errors and execution information.
- Maintains test execution history.

### 6. Evidence-Based Verification

IntentLock evaluates each acceptance criterion using four verification statuses:

| Status | Meaning |
|---|---|
| Satisfied | Sufficient evidence indicates that the criterion is implemented. |
| Partial | Some aspects are implemented, but the available evidence is incomplete. |
| Missing | The required implementation could not be identified. |
| Unverified | Available evidence is insufficient to make a reliable determination. |

Verification considers implementation evidence, test evidence and execution results.

A missing test alone does not automatically mean that an implementation is missing.

### 7. Traceability Graph

- Visualises relationships between requirements, acceptance criteria, source code and tests.
- Helps developers navigate implementation dependencies.
- Provides a structured view of requirement coverage.
- Makes verification results easier to understand.

### 8. Verification Reports

- Generates structured verification reports.
- Provides requirement-wise verification results.
- Displays supporting evidence and identified gaps.
- Maintains historical verification runs.
- Supports PDF and JSON report exports.
- Provides project-level verification statistics.

### 9. Authentication and Security

- User registration and login through Supabase Authentication.
- Session management and token refresh.
- Password recovery and reset workflows.
- Database-backed authentication throttling.
- Secure password handling through Supabase Auth.
- User-specific project access and isolation.
- Protected repository storage.
- Security headers and application readiness checks.

---

## Technology Stack

### Frontend
- React.js
- Vite
- JavaScript
- CSS
- React Flow
- Lucide React

### Backend
- Python
- FastAPI
- SQLAlchemy
- Pydantic
- Uvicorn

### Database and Authentication
- Supabase PostgreSQL
- Supabase Authentication
- Supabase Storage
- Psycopg
- Alembic

### Code Analysis and Verification
- Python AST
- JavaScript/TypeScript source analysis
- Custom requirement compiler
- Evidence-based matching engine
- Traceability engine
- Automated verification engine

### Testing and Execution
- Pytest
- Docker
- Isolated test execution environment

### Optional AI Integration
- OpenAI-compatible LLM API
- LLM-assisted requirement interpretation and reasoning

---

## System Architecture

IntentLock follows a modular frontend-backend architecture.

```text
                 DEVELOPER
                     |
                     |
                     v
             REACT FRONTEND
                (Vite)
                     |
                     |
              FASTAPI BACKEND
                     |
       +-------------+-------------+
       |             |             |
       v             v             v
  REQUIREMENT    CODE ANALYSIS   AUTHENTICATION
   COMPILER        ENGINE          SERVICE
       |             |             |
       v             v             v
  ACCEPTANCE     SOURCE CODE     SUPABASE
   CRITERIA       ANALYSIS         AUTH
       |             |
       +------+------+
              |
              v
       TRACEABILITY ENGINE
              |
              v
       EVIDENCE MATCHING
              |
              v
       TEST EXECUTION
          (DOCKER)
              |
              v
       VERIFICATION ENGINE
              |
              v
       REPORT GENERATION
              |
       +------+------+
       |             |
       v             v
   PDF REPORT    JSON REPORT
```

Supabase PostgreSQL stores application data, while Supabase Storage maintains original repository archives in a private storage bucket.

---

## How IntentLock Works

The platform follows a structured verification workflow.

**Step 1 – Create an Account**

The developer registers or signs in using the authentication system.

**Step 2 – Create a Project**

A new project is created with its name and description.

**Step 3 – Submit Requirements**

The developer provides the original software requirement in natural language.

**Step 4 – Generate Acceptance Criteria**

IntentLock analyses the requirement and converts it into smaller, structured and testable acceptance criteria.

**Step 5 – Review Acceptance Criteria**

The developer reviews, modifies and approves the generated criteria.

**Step 6 – Upload the Repository**

The developer uploads the application source code as a ZIP archive.

**Step 7 – Analyse Source Code**

IntentLock extracts and analyses the repository to identify relevant files, functions, classes, implementation logic and tests.

**Step 8 – Establish Traceability**

The system connects acceptance criteria with relevant implementation evidence and test cases.

**Step 9 – Execute Tests**

Selected tests can be executed in an isolated Docker environment.

**Step 10 – Verify Requirements**

IntentLock evaluates the collected evidence and assigns a verification status to each acceptance criterion.

**Step 11 – Generate Reports**

The developer can review the verification dashboard, traceability information, evidence and detailed reports, and export the results.

---

## Project Structure

```text
IntentLock/
│
├── backend/
│   ├── app/
│   │   ├── routers/
│   │   ├── security/
│   │   ├── services/
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── deps.py
│   │   ├── errors.py
│   │   ├── main.py
│   │   ├── models.py
│   │   └── schemas.py
│   │
│   ├── migrations/
│   ├── sandbox/
│   ├── tests/
│   ├── .env.example
│   ├── alembic.ini
│   ├── Dockerfile
│   └── requirements.txt
│
├── frontend/
│   ├── src/
│   │   ├── App.jsx
│   │   ├── main.jsx
│   │   ├── index.css
│   │   └── lib/
│   │       └── api.js
│   │
│   ├── .env.example
│   ├── package.json
│   └── vite.config.js
│
├── benchmarks/
│   ├── corrected/
│   ├── incomplete/
│   └── build_benchmark_zips.py
│
├── sample-project/
│
├── supabase/
│   └── setup.sql
│
├── docker-compose.yml
├── .github/
│   └── workflows/
│       └── ci.yml
│
└── README.md
```

---

## Installation and Setup

### Prerequisites

Install the following before running the application:

- Python 3.10 or later.
- Node.js and npm.
- Git.
- Docker Desktop (for isolated test execution).
- A Supabase account and project.

### 1. Clone the Repository

```bash
git clone YOUR_REPOSITORY_URL
cd IntentLock
```

### 2. Configure Supabase

Create a project in Supabase.

You will need:

- Supabase Project URL.
- Supabase Publishable Key or Anon Key.
- Supabase Service Role Key.
- PostgreSQL Database Connection String.

Create a private storage bucket named:

```text
intentlock-repositories
```

The bucket must remain private.

You can create it through the Supabase Storage dashboard or execute the following SQL in the Supabase SQL Editor:

```sql
INSERT INTO storage.buckets (id, name, public)
VALUES (
    'intentlock-repositories',
    'intentlock-repositories',
    false
)
ON CONFLICT (id)
DO UPDATE SET public = false;
```

### 3. Backend Setup

Open a terminal and navigate to the backend directory.

```bash
cd backend
```

Create a Python virtual environment:

```bash
python -m venv .venv
```

Activate the environment.

**Windows PowerShell:**

```powershell
.venv\Scripts\Activate.ps1
```

**Linux / macOS:**

```bash
source .venv/bin/activate
```

Install the dependencies:

```bash
pip install -r requirements.txt
```

Create the environment configuration file.

**Windows:**

```powershell
Copy-Item .env.example .env
```

**Linux / macOS:**

```bash
cp .env.example .env
```

Open `backend/.env` and configure the following:

```env
SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
SUPABASE_ANON_KEY=YOUR_SUPABASE_ANON_KEY
SUPABASE_SERVICE_ROLE_KEY=YOUR_SUPABASE_SERVICE_ROLE_KEY

SUPABASE_STORAGE_BUCKET=intentlock-repositories
SUPABASE_STORAGE_REQUIRED=true

DATABASE_URL=postgresql+psycopg://YOUR_DATABASE_USER:YOUR_PASSWORD@YOUR_DATABASE_HOST:5432/postgres?sslmode=require

AUTH_ENABLED=true
AUTO_CREATE_SCHEMA=false
ENVIRONMENT=development

CORS_ORIGINS=http://localhost:5173
```

Keep all credentials private. Never commit your `.env` file or expose the Supabase Service Role Key in frontend code.

### 4. Database Migration

From the backend directory, execute:

```bash
alembic upgrade head
```

This applies the database schema migrations.

### 5. Start the Backend

Run:

```bash
uvicorn app.main:app --reload --port 8000
```

The backend will be available at:

```text
http://127.0.0.1:8000
```

FastAPI API documentation:

```text
http://127.0.0.1:8000/docs
```

Health check:

```text
http://127.0.0.1:8000/health
```

---

## Frontend Setup

Open a separate terminal.

Navigate to the frontend directory:

```bash
cd frontend
```

Install dependencies:

```bash
npm install
```

Create the frontend environment file.

**Windows:**

```powershell
Copy-Item .env.example .env
```

**Linux / macOS:**

```bash
cp .env.example .env
```

Configure `frontend/.env`:

```env
VITE_API_URL=http://localhost:8000
```

Start the frontend:

```bash
npm run dev
```

Open the application in your browser:

```text
http://localhost:5173
```

The frontend communicates with the FastAPI backend for application operations and authentication.

---

## Running Automated Tests

Navigate to the backend directory and activate the virtual environment.

Run the complete backend test suite:

```bash
pytest -v
```

To execute a specific test file:

```bash
pytest tests/test_api_flow.py -v
```

To run tests with coverage, install pytest-cov and execute:

```bash
pip install pytest-cov
pytest --cov=app --cov-report=term-missing
```

The automated tests cover authentication, requirement compilation, repository uploads, archive security, analysis, verification, reporting and test execution.

---

## Docker Test Execution

IntentLock supports isolated test execution using Docker.

Build the test-runner image from the project root:

```bash
docker build -t intentlock-test-runner:local -f backend/sandbox/Dockerfile backend/sandbox
```

Configure the backend environment:

```env
ENABLE_DOCKER_TESTS=true
DOCKER_IMAGE=intentlock-test-runner:local
TEST_TIMEOUT_SECONDS=120
TEST_MEMORY_LIMIT=512m
TEST_CPU_LIMIT=1
```

Restart the backend after changing the configuration.

The execution environment applies restrictions such as disabled network access, read-only filesystem settings, resource limits and execution timeouts.

---

## Sample Demonstration

IntentLock includes sample projects and benchmark repositories that demonstrate requirement verification.

A sample requirement is:

> Implement a password reset feature with email verification, token expiration, single-use reset tokens and secure password hashing.

To demonstrate the platform:

1. Create a new project.
2. Submit the password reset requirement.
3. Generate acceptance criteria.
4. Review and approve the criteria.
5. Upload the incomplete benchmark repository.
6. Run source code analysis.
7. Execute selected tests.
8. Generate a verification report.
9. Upload the corrected benchmark repository as a new version.
10. Analyse and verify again.
11. Compare the verification results.

This demonstrates how IntentLock identifies gaps between requested functionality and implemented functionality.

---

## API Overview

The backend exposes REST APIs through FastAPI.

| Module | Endpoint | Description |
|---|---|---|
| Authentication | `/api/auth/register` | Register a user |
| Authentication | `/api/auth/login` | User login |
| Authentication | `/api/auth/refresh` | Refresh authentication session |
| Authentication | `/api/auth/logout` | User logout |
| Projects | `/api/projects` | Create and manage projects |
| Requirements | `/api/projects/{id}/requirements` | Manage requirements |
| Repository | `/api/projects/{id}/repository` | Upload and retrieve repositories |
| Analysis | `/api/projects/{id}/analyze` | Analyse source code |
| Verification | `/api/projects/{id}/verify` | Verify acceptance criteria |
| Traceability | `/api/projects/{id}/traceability` | Retrieve traceability information |
| Graph | `/api/projects/{id}/graph` | Retrieve traceability graph |
| Tests | `/api/projects/{id}/tests/run` | Execute selected tests |
| Reports | `/api/projects/{id}/report` | Retrieve verification report |
| Dashboard | `/api/dashboard` | Retrieve dashboard statistics |

Additional API documentation is available through Swagger UI at `/docs`.

---

## Deployment

IntentLock can be deployed using separate frontend and backend hosting services.

### Backend Deployment – Render

1. Create a new Web Service on Render.
2. Connect your GitHub repository.
3. Set the root directory to `backend`.
4. Configure the build command:

```bash
pip install -r requirements.txt && alembic upgrade head
```

5. Configure the start command:

```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

6. Add the required Supabase and application environment variables in Render.
7. Configure the production CORS origin to match the frontend URL.

### Frontend Deployment – Vercel

1. Import the GitHub repository into Vercel.
2. Set the root directory to `frontend`.
3. Set the build command:

```bash
npm run build
```

4. Set the output directory:

```text
dist
```

5. Configure the environment variable:

```env
VITE_API_URL=https://YOUR-BACKEND-URL
```

6. Deploy the application.

Ensure that the backend CORS configuration allows requests from the deployed frontend domain.

---

## Simple Supabase Login (No Email Confirmation)

IntentLock uses Supabase Auth for email-and-password registration and login. The frontend does not require Resend, SMTP, or an email-confirmation link. To make new accounts sign in immediately, disable email confirmation in the Supabase project:

1. Open **Supabase Dashboard → Authentication → Providers → Email** (the exact menu label may vary).
2. Turn **Confirm email** OFF and save the change.
3. Keep the project URL and publishable/anon key in `backend/.env` as `SUPABASE_URL` and `SUPABASE_ANON_KEY`.
4. Restart the FastAPI backend and register a new account in IntentLock. A successful signup should return an access token and refresh token, then open the workspace automatically.

**Important security trade-off:** with confirmation disabled, Supabase does not verify that a person owns the email address they enter. Anyone can register using an address they do not control. This is suitable for local development or a controlled demo, but email verification is recommended before opening a public production signup. Existing accounts created while confirmation was enabled may need to be confirmed or handled separately in Supabase before they can sign in.

No Resend API key, SMTP sender address, or custom domain is needed for this login flow. Passwords remain managed by Supabase Auth; do not store plaintext passwords or expose the service-role key in the frontend.

---

## Security Considerations

IntentLock is designed with security in mind.

- Supabase manages user authentication and password credentials.
- Application data is isolated by authenticated user ownership.
- Repository archives are stored in private storage.
- ZIP uploads are validated before extraction.
- File traversal and symbolic link attacks are rejected.
- Upload size and extraction limits prevent resource exhaustion.
- Authentication requests are protected by throttling.
- Database credentials and service-role keys remain on the backend.
- Docker execution applies isolation and resource restrictions.
- Database schema changes are managed through Alembic migrations.

---

## Future Scope

IntentLock provides a foundation for more advanced software verification capabilities, including:

- Deeper multi-language static analysis.
- More advanced semantic code understanding.
- Expanded automated test framework support.
- Improved AI-assisted requirement reasoning.
- Enhanced visual traceability and dependency analysis.
- Integration with AI coding assistants and development environments.
- Continuous verification within CI/CD pipelines.

---

## Project Objective

The primary objective of IntentLock is to make AI-assisted software development more reliable, transparent and accountable.

By connecting natural-language requirements with actual implementation evidence and test results, IntentLock helps developers move beyond simply generating code towards verifying whether the generated software genuinely fulfils its intended purpose.

**IntentLock – Verify the Intent, Not Just the Code.**