# IntentLock — Google sign-in setup

Google sign-in is implemented in the frontend with Supabase Auth. The returned Supabase access token is handed to the existing FastAPI authentication layer, so project ownership and API authorization continue to work exactly as they do for email/password accounts.

## 1. Install frontend dependencies

From the `frontend` directory:

```powershell
npm install
```

Copy `.env.example` to `.env` and fill in the values:

```env
VITE_API_URL=http://localhost:8000
VITE_SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
VITE_SUPABASE_ANON_KEY=YOUR_SUPABASE_PUBLISHABLE_OR_ANON_KEY
```

Use the Supabase **publishable/anon** key only. Never put the `service_role` key in the frontend.

## 2. Create Google OAuth credentials

1. Open Google Cloud Console: https://console.cloud.google.com/ .
2. Create or select a Google Cloud project.
3. Configure the OAuth consent screen / Google Auth Platform. Set the app name and support email. During development, add the Google accounts you will use under Test users if the app is in Testing mode.
4. Create an OAuth Client ID. Choose **Web application**.
5. Under **Authorized redirect URIs**, add the exact callback URL shown by your Supabase project under **Authentication → Providers → Google**. It normally looks like:

   `https://YOUR_PROJECT_REF.supabase.co/auth/v1/callback`

6. Copy the Google Client ID and Client Secret.

## 3. Connect Google to Supabase

1. Open Supabase Dashboard → Authentication → Providers → Google.
2. Enable Google provider.
3. Paste the Google Client ID and Client Secret.
4. Save.
5. Open Authentication → URL Configuration.
6. Set Site URL to your frontend origin, for example `http://localhost:5173`.
7. Add redirect URLs for local development and your deployed frontend origin, for example:
   - `http://localhost:5173`
   - `http://127.0.0.1:5173`
   - `https://YOUR-FRONTEND-DOMAIN`

The app redirects back to the frontend origin after Google authentication. Add the exact deployed origin you use; do not add wildcard URLs unnecessarily.

## 4. Keep email/password login simple

For the requested no-confirmation flow, open Supabase Dashboard → Authentication → Providers → Email and turn **Confirm email** off. This affects email/password sign-up. Google accounts return an authenticated provider session through Google OAuth; no Resend SMTP setup is needed for Google sign-in.

## 5. Run locally

Terminal 1 — backend:

```powershell
cd backend
.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

Terminal 2 — frontend:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Choose **Sign in → Continue with Google**.

## 6. Deployment checklist

- Set `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, and `VITE_API_URL` in the frontend hosting environment.
- Add the deployed frontend origin to Supabase Authentication → URL Configuration → Redirect URLs.
- Add the Supabase callback URL (not the frontend URL) to Google Cloud's Authorized redirect URIs.
- Set the backend `SUPABASE_URL` and `SUPABASE_ANON_KEY` to the same Supabase project.
- Keep `SUPABASE_SERVICE_ROLE_KEY` backend-only if other backend features require it. It is not needed by the Google sign-in button.
- Redeploy the frontend after changing Vite environment variables.

## Authentication flow

1. User selects Continue with Google.
2. Supabase redirects to Google and handles the OAuth callback.
3. Supabase returns a session to the frontend.
4. The frontend stores the Supabase access and refresh tokens using the existing session token helper.
5. FastAPI validates the access token with Supabase on protected API requests and synchronizes the user profile.
6. Existing project ownership checks continue to scope data to the authenticated Supabase user ID.

The Supabase JavaScript client is configured not to persist or auto-refresh a second session. The existing API helper remains the single owner of the app's session token refresh behavior.

## Troubleshooting

- **redirect_uri_mismatch:** Ensure Google's Authorized redirect URI is the Supabase callback URL shown in the Google provider settings, exactly.
- **Unsupported provider:** Enable Google in Supabase Authentication → Providers.
- **Redirect URL not allowed:** Add the frontend origin to Supabase Authentication → URL Configuration.
- **Google consent screen says access blocked:** Add your Google account as a test user while the OAuth app is in Testing mode, or publish/verify the OAuth app as appropriate.
- **Frontend says Google sign-in is not configured:** Check the two `VITE_SUPABASE_*` values in `frontend/.env`, then restart Vite.
- **Login succeeds but workspace does not open:** Confirm backend and frontend use the same Supabase project URL and anon/publishable key, and inspect the FastAPI logs for `/api/auth/me` errors.
