-- Run once in Supabase SQL Editor to create the private repository archive bucket.
-- The FastAPI backend accesses it with SUPABASE_SERVICE_ROLE_KEY after checking project ownership.
insert into storage.buckets (id, name, public)
values ('intentlock-repositories', 'intentlock-repositories', false)
on conflict (id) do update set public = false;

-- The backend's first startup creates the IntentLock public-schema tables and
-- enables RLS on every application table. No anon/authenticated table policies
-- are added because browser clients must access application data only through
-- the authenticated FastAPI API. The backend uses the database owner role.
