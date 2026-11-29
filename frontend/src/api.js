const KEY = "qlens_token";
export const getToken = () => localStorage.getItem(KEY);
export const setToken = (t) => (t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY));

const API_BASE = (
  import.meta.env.VITE_API_URL ||
  import.meta.env.VITE_API_BASE_URL ||
  ""
).replace(/\/$/, "");

function buildApiUrl(path) {
  const cleanPath = path.startsWith("/") ? path : `/${path}`;
  return API_BASE ? `${API_BASE}${cleanPath}` : `/api${cleanPath}`;
}

export async function api(path, { method = "GET", body, formData } = {}) {
  const headers = {};
  if (body && !formData) headers["Content-Type"] = "application/json";
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let res;
  try {
    res = await fetch(buildApiUrl(path), {
      method,
      headers,
      body: formData ? formData : body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error("Cannot reach the server. Check that the backend is running on port 8000.");
  }
  if (res.status === 401 && token) {
    setToken(null);
    window.dispatchEvent(new Event("qlens-signout"));
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const d = await res.json();
      msg = typeof d.detail === "string" ? d.detail : Array.isArray(d.detail) ? d.detail.map((e) => e.msg).join(". ") : msg;
    } catch { /* keep default */ }
    throw new Error(msg);
  }
  return res.json();
}

export async function fetchBlobUrl(path) {
  const token = getToken();
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  let res;
  try {
    res = await fetch(buildApiUrl(path), { headers });
  } catch {
    throw new Error("Cannot reach the server to load drawing preview. Ensure backend is running.");
  }
  if (!res.ok) {
    let msg = `Failed to load file (${res.status}).`;
    try {
      const d = await res.json();
      if (typeof d.detail === "string") msg = d.detail;
    } catch { /* ignore */ }
    throw new Error(msg);
  }
  return URL.createObjectURL(await res.blob());
}

export async function download(path, filename) {
  const url = await fetchBlobUrl(path);
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  a.click();
  URL.revokeObjectURL(url);
}
