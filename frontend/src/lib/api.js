const API_BASE = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/$/, "");
const TOKEN_KEY = "intentlock_session_token";
const REFRESH_KEY = "intentlock_refresh_token";

export const getToken = () => sessionStorage.getItem(TOKEN_KEY);
export const getRefreshToken = () => sessionStorage.getItem(REFRESH_KEY);
export const setToken = (token) => {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else { sessionStorage.removeItem(TOKEN_KEY); sessionStorage.removeItem(REFRESH_KEY); }
};
export const setRefreshToken = (token) => token ? sessionStorage.setItem(REFRESH_KEY, token) : sessionStorage.removeItem(REFRESH_KEY);

async function perform(path, options = {}, allowRefresh = true) {
  const headers = new Headers(options.headers || {});
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`${API_BASE}${path}`, { ...options, headers });

  if (response.status === 401 && allowRefresh && getRefreshToken() && !path.includes("/api/auth/refresh") && !path.includes("/api/auth/login") && !path.includes("/api/auth/register")) {
    try {
      const refreshed = await fetch(`${API_BASE}/api/auth/refresh`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: getRefreshToken() })
      });
      if (refreshed.ok) {
        const data = await refreshed.json();
        setToken(data.token); setRefreshToken(data.refresh_token);
        return perform(path, options, false);
      }
    } catch { /* handled as an expired session below */ }
    setToken(null);
  }
  return response;
}

function messageFrom(payload, response) {
  const detail = payload && typeof payload === "object" ? (payload.detail || payload.message || payload.error) : payload;
  const message = typeof detail === "string" ? detail : Array.isArray(detail) ? detail.map(x => x.msg || JSON.stringify(x)).join(", ") : `Request failed (${response.status})`;
  const error = new Error(message); error.status = response.status; return error;
}

export async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  let body = options.body;
  const isForm = body instanceof FormData;
  if (body && !isForm && typeof body !== "string") {
    headers.set("Content-Type", "application/json"); body = JSON.stringify(body);
  }
  const response = await perform(path, { ...options, headers, body });
  if (response.status === 204) return null;
  const type = response.headers.get("content-type") || "";
  const payload = type.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    if (response.status === 401 && !getToken()) setToken(null);
    throw messageFrom(payload, response);
  }
  return payload;
}

export async function download(path, filename) {
  const response = await perform(path, {});
  if (!response.ok) {
    let payload = null; try { payload = await response.json(); } catch {}
    throw messageFrom(payload, response);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a"); anchor.href = url; anchor.download = filename;
  document.body.appendChild(anchor); anchor.click(); anchor.remove(); URL.revokeObjectURL(url);
}
