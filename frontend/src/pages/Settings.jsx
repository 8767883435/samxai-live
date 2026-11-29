import { useEffect, useState } from "react";
import { api, download } from "../api.js";

function Account() {
  const [cur, setCur] = useState(""); const [next, setNext] = useState("");
  const [msg, setMsg] = useState(null);
  async function save(e) {
    e.preventDefault(); setMsg(null);
    try { await api("/auth/change-password", { method: "POST", body: { current_password: cur, new_password: next } });
      setMsg({ ok: true, text: "Password changed." }); setCur(""); setNext("");
    } catch (err) { setMsg({ ok: false, text: err.message }); }
  }
  return (
    <form className="sheet pad narrow" onSubmit={save}>
      <h2>Change password</h2>
      <label>Current password<input type="password" value={cur} onChange={(e) => setCur(e.target.value)} required /></label>
      <label>New password (8 characters or more)<input type="password" value={next} onChange={(e) => setNext(e.target.value)} minLength={8} required /></label>
      {msg && <p className={msg.ok ? "ok" : "error"} role="status">{msg.text}</p>}
      <button className="primary">Change password</button>
    </form>
  );
}

function Users({ me }) {
  const [users, setUsers] = useState([]); const [error, setError] = useState("");
  const [form, setForm] = useState({ username: "", full_name: "", password: "", role: "inspector" });
  const load = () => api("/users").then(setUsers).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);
  const run = async (fn) => { setError(""); try { await fn(); await load(); } catch (e) { setError(e.message); } };

  return (
    <>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="sheet pad">
        <h2>Users</h2>
        <table><thead><tr><th>Username</th><th>Name</th><th>Role</th><th>Status</th><th></th></tr></thead>
          <tbody>{users.map((u) => (
            <tr key={u.id}>
              <td>{u.username}</td><td>{u.full_name}</td>
              <td><select value={u.role} onChange={(e) => run(() => api(`/users/${u.id}`, { method: "PATCH", body: { role: e.target.value } }))}>
                <option value="admin">Admin</option><option value="inspector">Inspector</option></select></td>
              <td>{u.is_active ? "Active" : "Disabled"}</td>
              <td className="acts">
                <button className="link" disabled={u.id === me.id} onClick={() => run(() => api(`/users/${u.id}`, { method: "PATCH", body: { is_active: !u.is_active } }))}>{u.is_active ? "Disable" : "Enable"}</button>
                <button className="link" onClick={() => { const p = window.prompt(`New password for ${u.username} (8 characters or more)`); if (p) run(() => api(`/users/${u.id}`, { method: "PATCH", body: { new_password: p } })); }}>Reset password</button>
              </td>
            </tr>))}</tbody></table>
      </div>
      <form className="sheet pad narrow" onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/users", { method: "POST", body: form }); setForm({ username: "", full_name: "", password: "", role: "inspector" }); }); }}>
        <h2>Add user</h2>
        <label>Username<input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required minLength={3} /></label>
        <label>Full name<input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></label>
        <label>Temporary password<input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required minLength={8} /></label>
        <label>Role<select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}><option value="inspector">Inspector</option><option value="admin">Admin</option></select></label>
        <button className="primary">Add user</button>
      </form>
    </>
  );
}

function Backups() {
  const [list, setList] = useState([]); const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  const load = () => api("/admin/backups").then(setList).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);
  async function make() { setBusy(true); setError(""); try { await api("/admin/backups", { method: "POST" }); await load(); } catch (e) { setError(e.message); } setBusy(false); }
  return (
    <div className="sheet pad">
      <h2>Database backups</h2>
      <button className="primary" onClick={make} disabled={busy}>{busy ? "Backing up…" : "Back up now"}</button>
      {error && <p className="error" role="alert">{error}</p>}
      {list.length === 0 ? <p className="muted">No backups yet.</p> : (
        <table><thead><tr><th>File</th><th>Created</th><th className="num">Size</th><th></th></tr></thead>
          <tbody>{list.map((b) => (
            <tr key={b.name}><td>{b.name}</td><td>{new Date(b.created).toLocaleString()}</td><td className="num">{b.size_kb} KB</td>
              <td><button className="link" onClick={() => download(`/admin/backups/${b.name}`, b.name).catch((e) => setError(e.message))}>Download</button></td></tr>
          ))}</tbody></table>
      )}
    </div>
  );
}

export default function Settings({ user }) {
  const admin = user.role === "admin";
  const tabs = [["account", "Account"], ...(admin ? [["users", "Users"], ["backups", "Backups"]] : [])];
  const [tab, setTab] = useState("account");
  return (
    <section>
      <h1>Settings</h1>
      <div className="tabs" role="tablist">{tabs.map(([id, l]) => (
        <button key={id} role="tab" aria-selected={tab === id} className={tab === id ? "tab on" : "tab"} onClick={() => setTab(id)}>{l}</button>))}</div>
      {tab === "account" && <Account />}
      {tab === "users" && admin && <Users me={user} />}
      {tab === "backups" && admin && <Backups />}
    </section>
  );
}
