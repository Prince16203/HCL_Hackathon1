const BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";
const TOKEN_KEY = "ap_token";
const USER_KEY = "ap_user";

export const session = {
  token: () => localStorage.getItem(TOKEN_KEY),
  user: () => {
    try { return JSON.parse(localStorage.getItem(USER_KEY)); } catch { return null; }
  },
  save: ({ access_token, user }) => {
    localStorage.setItem(TOKEN_KEY, access_token);
    localStorage.setItem(USER_KEY, JSON.stringify(user));
  },
  clear: () => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  },
};

async function req(path, options = {}) {
  const token = session.token();
  const headers = { ...(options.headers || {}), ...(token ? { Authorization: `Bearer ${token}` } : {}) };
  const res = await fetch(BASE + path, { ...options, headers });
  if (res.status === 401 && path !== "/auth/login") {
    // token missing or expired: drop it and let App show the login page
    session.clear();
    window.dispatchEvent(new Event("logged-out"));
  }
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch {}
    throw new Error(`${res.status}: ${msg}`);
  }
  return res.json();
}

const json = (body) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const api = {
  login: async (email, password) => {
    const r = await req("/auth/login", json({ email, password }));
    session.save(r);
    return r.user;
  },
  stats: () => req("/stats"),
  list: () => req("/invoices"),
  get: (id) => req(`/invoices/${encodeURIComponent(id)}`),
  samples: () => req("/invoices/samples"),
  runAll: () => req("/invoices/run-all", { method: "POST" }),
  runFile: (filename) => req("/invoices/run", json({ filename })),
  upload: (file) => {
    const fd = new FormData();
    fd.append("file", file);
    return req("/invoices", { method: "POST", body: fd });
  },
  action: (id, action, comment) => req(`/invoices/${encodeURIComponent(id)}/action`, json({ action, comment })),
  fullCheck: (id) => req(`/invoices/${encodeURIComponent(id)}/full-check`, { method: "POST" }),
};

export const go = (path) => { window.location.hash = path; };

export const inr = (x) =>
  x == null ? "-" : "₹" + Number(x).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
