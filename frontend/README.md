# IntentLock frontend

React + Vite frontend for the IntentLock FastAPI backend.

## Run locally
```bash
npm install
cp .env.example .env
npm run dev
```
Open http://localhost:5173. Set `VITE_API_URL` to the backend origin if it is not `http://localhost:8000`.

## Implemented screens
- Dashboard and project overview
- Project creation and selection
- Requirement creation, compilation, editing and criterion approval
- ZIP repository upload, analysis inventory and symbol browsing
- Evidence-based verification and traceability graph
- Pytest discovery, node selection and Docker execution history
- Report review and PDF/JSON export
- Login and registration when backend `AUTH_ENABLED=true`

## API integration notes
- Requests use `src/lib/api.js`; it attaches the bearer session token and handles JSON/multipart requests.
- The token is kept in `sessionStorage` (cleared when the browser session ends).
- Test execution uses the backend's `POST /api/projects/{project_id}/tests/run` contract with `node_ids`.
- Verification is a separate action from repository analysis.
- The graph view displays the backend's actual graph nodes; detailed criterion evidence is shown below it.

## Notes
The frontend intentionally uses the runtime dependencies already present in `package.json`; no charting or routing library is required. Navigation uses browser history so page URLs can be bookmarked and browser back/forward works.
