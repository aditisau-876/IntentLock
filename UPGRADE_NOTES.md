# IntentLock Supabase Upgrade Notes

## What changed

- Replaced local PBKDF2/password-table/session-table authentication with Supabase Auth REST integration.
- Added signup, password sign-in, logout, refresh-token rotation and `/api/auth/me` token validation.
- Added frontend refresh-token handling so expired access tokens can refresh without forcing a sign-in.
- Removed the local `password_hash` column and `user_sessions` model. The `users` table is now only a minimal Supabase-user profile mirror.
- Made `DATABASE_URL` mandatory; the application no longer silently defaults to SQLite.
- Added PostgreSQL/psycopg support and startup RLS enablement for all IntentLock application tables.
- Added private Supabase Storage persistence for original repository ZIPs, including restore-on-restart behavior and cleanup when projects/old versions are deleted.
- Added per-verification-run evidence IDs and SHA-256 source-file hashes. Old verification evidence is retained rather than overwritten.
- Added `GET /api/projects/{project_id}/verification-runs` history endpoint.
- Updated deployment and Supabase setup instructions.

## Required configuration

Set the following in `backend/.env` locally and in the Render service environment:

- `SUPABASE_URL`
- `SUPABASE_ANON_KEY`
- `SUPABASE_SERVICE_ROLE_KEY` (backend only)
- `SUPABASE_STORAGE_BUCKET=intentlock-repositories`
- `SUPABASE_STORAGE_REQUIRED=true`
- `DATABASE_URL=postgresql+psycopg://...`
- `AUTH_ENABLED=true`
- `AUTO_CREATE_SCHEMA=true`

Run `supabase/setup.sql` once in the Supabase SQL Editor to create the private Storage bucket. On first backend startup, the application creates its Postgres tables and enables RLS on those application tables.

## Validation performed

- Backend automated tests: **102 passed**.
- Python compile check: passed.
- Frontend `src/lib/api.js` JavaScript syntax check: passed.
- Frontend JSX parse/type-syntax check with TypeScript: passed.
- A full Vite production build could not be run in the packaging environment because `npm install` timed out while attempting to fetch dependencies. Run `npm install` and `npm run build` on the development machine after extracting this ZIP.

## Important migration note

This is a fresh Supabase schema. Local SQLite test accounts cannot be imported as Supabase Auth users by copying password hashes. Register a new account in the upgraded application. Keep your old SQLite file until you are sure no local demo projects or reports need to be retained.
