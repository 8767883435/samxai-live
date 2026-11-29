import { useEffect, useState } from "react";
import { api } from "../api.js";

const CELLS = [
  ["drawings", "Drawings processed"],
  ["pending_verification", "Pending verification"],
  ["ballooned", "Ballooned drawings"],
  ["inspection_plans", "Inspection plans"],
  ["revisions", "Drawing revisions"],
  ["extraction_accuracy", "AI extraction accuracy"],
];

function Bars({ data }) {
  const max = Math.max(1, ...data.map((d) => d.count));
  return (
    <svg viewBox="0 0 280 110" className="bars" role="img" aria-label="Activity over the last 7 days">
      {data.map((d, i) => {
        const h = (d.count / max) * 70;
        return (
          <g key={d.date} transform={`translate(${i * 40 + 6},0)`}>
            <rect x="0" y={80 - h} width="28" height={Math.max(h, 1)} className={d.count ? "bar" : "bar zero"} />
            <text x="14" y="76" dy={-h - 4} textAnchor="middle" className="bar-n">{d.count || ""}</text>
            <text x="14" y="98" textAnchor="middle" className="bar-d">{new Date(d.date + "T00:00").toLocaleDateString(undefined, { weekday: "short" })}</text>
          </g>
        );
      })}
    </svg>
  );
}

export default function Dashboard({ user, onNavigate }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => { api("/dashboard").then(setData).catch((e) => setError(e.message)); }, []);

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!data) return <p className="muted">Loading dashboard…</p>;
  const t = data.totals;

  return (
    <section>
      <div className="page-head">
        <h1>Dashboard</h1>
        {onNavigate && (
          <button className="primary" onClick={() => onNavigate("new")}>+ Upload Drawing</button>
        )}
      </div>
      <div className="titleblock" role="list">
        {CELLS.map(([k, label]) => (
          <div key={k} className="tb-cell" role="listitem">
            <span className="tb-label">{label}</span>
            <span className="tb-value">{t[k] === null ? "—" : k === "extraction_accuracy" ? `${t[k]}%` : t[k]}</span>
          </div>
        ))}
      </div>
      {t.drawings === 0 && (
        <p className="note">
          No drawings uploaded yet. Open <button className="link" onClick={() => onNavigate && onNavigate("new")}>New Drawing</button> to upload your first engineering drawing.
        </p>
      )}
      <div className="grid2">
        <div className="sheet pad"><h2>Activity, last 7 days</h2><Bars data={data.activity_by_day} /></div>
        <div className="sheet pad">
          <h2>User activity, last 30 days</h2>
          {data.activity_by_user.length === 0 ? <p className="muted">No activity yet.</p> : (
            <table><thead><tr><th>User</th><th>Role</th><th className="num">Actions</th></tr></thead>
              <tbody>{data.activity_by_user.map((u) => (
                <tr key={u.username}><td>{u.full_name || u.username}</td><td>{u.role}</td><td className="num">{u.count}</td></tr>
              ))}</tbody></table>
          )}
        </div>
      </div>
      <div className="sheet pad">
        <h2>Recent activity</h2>
        <table><thead><tr><th>When</th><th>User</th><th>Action</th><th>Detail</th></tr></thead>
          <tbody>{data.recent.map((r) => (
            <tr key={r.id}><td>{new Date(r.at).toLocaleString()}</td><td>{r.user}</td><td>{r.action.replace(/_/g, " ")}</td><td>{r.detail}</td></tr>
          ))}</tbody></table>
      </div>
    </section>
  );
}
