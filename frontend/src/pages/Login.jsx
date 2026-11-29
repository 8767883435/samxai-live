import { useState } from "react";
import { api, setToken } from "../api.js";

export default function Login({ onSignedIn }) {
  const [username, setU] = useState("");
  const [password, setP] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const r = await api("/auth/login", { method: "POST", body: { username, password } });
      setToken(r.token);
      onSignedIn(r.user);
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  }

  return (
    <div className="login">
      <form onSubmit={submit} className="sheet">
        <div className="brand big"><span className="brand-mark">Q</span><span className="samx-nav-brand"><img src="/logo.png" alt="SAMX QA LENSE" className="samx-nav-logo" /><span>SAMX QA LENSE</span></span></div>
        <p className="muted">Drawing intelligence and quality inspection.</p>
        <label>Username<input value={username} onChange={(e) => setU(e.target.value)} autoFocus autoComplete="username" required /></label>
        <label>Password<input type="password" value={password} onChange={(e) => setP(e.target.value)} autoComplete="current-password" required /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </div>
  );
}
