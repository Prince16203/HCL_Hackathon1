import { useState } from "react";
import { api } from "../api/client.js";

const DEMO = [
  { label: "Approver", email: "approver@demo.in", password: "approver123" },
  { label: "Clerk", email: "clerk@demo.in", password: "clerk123" },
];

export default function LoginPage({ onLogin }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setErr("");
    try { onLogin(await api.login(email, password)); } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  };

  return (
    <div className="login card">
      <h2 style={{ marginTop: 0 }}>Invoice Intelligence</h2>
      <p className="muted">Sign in to review invoices.</p>
      <form onSubmit={submit}>
        <label>Email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
        <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
        <button type="submit" disabled={busy}>{busy ? "Signing in..." : "Sign in"}</button>
      </form>
      <div className="row" style={{ marginTop: 12 }}>
        <span className="muted">Demo:</span>
        {DEMO.map((d) => (
          <button key={d.email} className="secondary" type="button" onClick={() => { setEmail(d.email); setPassword(d.password); }}>
            {d.label}
          </button>
        ))}
      </div>
      {err && <p className="err">{err}</p>}
    </div>
  );
}
