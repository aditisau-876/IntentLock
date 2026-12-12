# IntentLock Frontend

React 18 + Vite frontend for IntentLock.

Configure `VITE_API_URL` in `.env` to point to the FastAPI backend. Authentication is handled by the backend through Supabase Auth; Supabase service-role and database secrets must never be added to frontend environment variables.

```bash
npm install
npm run dev
npm run build
```
