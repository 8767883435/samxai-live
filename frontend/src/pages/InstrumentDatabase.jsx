import { useEffect, useState } from "react";
import { api } from "../api.js";

const CATEGORIES = [
  ["caliper", "Vernier / Digital Caliper"],
  ["micrometer", "Micrometer"],
  ["bore_gauge", "Bore Gauge"],
  ["height_gauge", "Height Gauge"],
  ["cmm", "CMM"],
  ["thread_gauge", "Thread Plug / Ring Gauge"],
  ["radius_gauge", "Radius / Fillet Gauge"],
  ["protractor", "Bevel Protractor / Angle"],
  ["surface_tester", "Surface Roughness Tester"],
  ["visual", "Visual / Attribute Check"],
];

const EMPTY_FORM = {
  code: "",
  name: "",
  category: "caliper",
  supported_types: "linear,diameter",
  range_min: 0,
  range_max: 150,
  unit: "mm",
  resolution: 0.01,
  min_tolerance_band: 0.05,
  calibration_due: "",
  notes: "",
};

export default function InstrumentDatabase() {
  const [rows, setRows] = useState([]);
  const [q, setQ] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  async function load() {
    setLoading(true);
    setError("");
    try {
      const data = await api(`/instruments${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`);
      setRows(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function handleAdd(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    setMsg("");
    try {
      await api("/instruments", {
        method: "POST",
        body: {
          ...form,
          range_min: Number(form.range_min),
          range_max: Number(form.range_max),
          resolution: Number(form.resolution),
          min_tolerance_band: Number(form.min_tolerance_band),
        },
      });
      setForm(EMPTY_FORM);
      setShowAdd(false);
      await load();
      setMsg("Instrument added to master database.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function toggleActive(ins) {
    setError("");
    try {
      await api(`/instruments/${ins.id}`, {
        method: "PATCH",
        body: { is_active: !ins.is_active },
      });
      await load();
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <section>
      <div className="page-head">
        <h1>Instrument Database</h1>
        <button type="button" className="primary" onClick={() => setShowAdd((s) => !s)}>
          {showAdd ? "Cancel" : "+ Add Instrument"}
        </button>
      </div>

      {showAdd && (
        <form className="sheet pad" onSubmit={handleAdd}>
          <h2>Register Measuring Instrument</h2>
          <div className="form-grid3">
            <label>
              Asset / Gauge Code *
              <input
                value={form.code}
                onChange={(e) => setForm({ ...form, code: e.target.value })}
                placeholder="e.g. INS-MIC-75"
                required
              />
            </label>
            <label>
              Instrument Name *
              <input
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="e.g. Outside Micrometer (50–75 mm)"
                required
              />
            </label>
            <label>
              Category
              <select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
                {CATEGORIES.map(([val, label]) => (
                  <option key={val} value={val}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Supported Dimension Types
              <input
                value={form.supported_types}
                onChange={(e) => setForm({ ...form, supported_types: e.target.value })}
                placeholder="linear,diameter,radius,angle,thread,gdt"
                required
              />
            </label>
            <label>
              Range Min
              <input
                type="number"
                step="any"
                value={form.range_min}
                onChange={(e) => setForm({ ...form, range_min: e.target.value })}
              />
            </label>
            <label>
              Range Max
              <input
                type="number"
                step="any"
                value={form.range_max}
                onChange={(e) => setForm({ ...form, range_max: e.target.value })}
              />
            </label>
            <label>
              Unit
              <input value={form.unit} onChange={(e) => setForm({ ...form, unit: e.target.value })} />
            </label>
            <label>
              Least Count / Resolution
              <input
                type="number"
                step="any"
                value={form.resolution}
                onChange={(e) => setForm({ ...form, resolution: e.target.value })}
              />
            </label>
            <label>
              Min Tolerance Band Supported
              <input
                type="number"
                step="any"
                value={form.min_tolerance_band}
                onChange={(e) => setForm({ ...form, min_tolerance_band: e.target.value })}
              />
            </label>
          </div>
          <div className="form-grid2">
            <label>
              Calibration Due Date
              <input
                type="date"
                value={form.calibration_due}
                onChange={(e) => setForm({ ...form, calibration_due: e.target.value })}
              />
            </label>
            <label>
              Application Notes
              <input
                value={form.notes}
                onChange={(e) => setForm({ ...form, notes: e.target.value })}
                placeholder="Notes on accuracy, anvil style, or calibration lab"
              />
            </label>
          </div>
          <button type="submit" className="primary" disabled={busy}>
            {busy ? "Saving…" : "Save Instrument"}
          </button>
        </form>
      )}

      <form
        className="sheet pad filter-bar"
        onSubmit={(e) => {
          e.preventDefault();
          load();
        }}
      >
        <label>
          Search instruments
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Gauge code, name, category, supported dimension type…"
          />
        </label>
        <div className="muted" style={{ fontSize: ".85rem" }}>
          Active instruments are automatically matched to Inspection Plan items by dimension type, tolerance, and range.
        </div>
        <div className="btn-row" style={{ marginTop: 0 }}>
          <button type="submit" className="secondary">
            Search
          </button>
          {q && (
            <button
              type="button"
              className="link"
              onClick={() => {
                setQ("");
                setTimeout(load, 0);
              }}
            >
              Reset
            </button>
          )}
        </div>
      </form>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {msg && (
        <p className="ok" role="status">
          {msg}
        </p>
      )}

      <div className="sheet pad">
        {loading ? (
          <p className="muted">Loading instruments…</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Code</th>
                <th>Instrument Name</th>
                <th>Supported Types</th>
                <th>Range</th>
                <th className="num">Resolution</th>
                <th className="num">Min Tol Band</th>
                <th>Cal. Due</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((ins) => (
                <tr key={ins.id}>
                  <td>
                    <strong>{ins.code}</strong>
                  </td>
                  <td>
                    {ins.name}
                    {ins.notes && <div className="muted" style={{ fontSize: ".76rem" }}>{ins.notes}</div>}
                  </td>
                  <td className="muted" style={{ fontSize: ".8rem" }}>
                    {ins.supported_types}
                  </td>
                  <td style={{ whiteSpace: "nowrap" }}>
                    {ins.range_min} – {ins.range_max} {ins.unit}
                  </td>
                  <td className="num">{ins.resolution}</td>
                  <td className="num">{ins.min_tolerance_band}</td>
                  <td>{ins.calibration_due || "—"}</td>
                  <td>
                    <span className={`badge ${ins.is_active ? "verified" : "flagged"}`}>
                      {ins.is_active ? "Active" : "Out of Service"}
                    </span>
                  </td>
                  <td className="acts">
                    <button type="button" className="link" onClick={() => toggleActive(ins)}>
                      {ins.is_active ? "Deactivate" : "Activate"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
