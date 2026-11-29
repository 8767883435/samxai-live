import { useEffect, useState } from "react";
import { api } from "../api.js";

const QUALITY_STANDARDS = [
  ["ISO 2768-fH", "ISO 2768-1 & -2: fH (Fine Linear + Fine Geometric)"],
  ["ISO 2768-mK", "ISO 2768-1 & -2: mK (Medium Linear + Medium Geometric)"],
  ["ISO 2768-cL", "ISO 2768-1 & -2: cL (Coarse Linear + Coarse Geometric)"],
  ["ISO 2768-vL", "ISO 2768-1 & -2: vL (Very Coarse Linear + Coarse Geometric)"],
  ["ISO 286-IT6", "ISO 286-1 Precision Grade IT6"],
  ["ISO 286-IT7", "ISO 286-1 Standard Machining Grade IT7"],
  ["ISO 286-IT8", "ISO 286-1 General Machining Grade IT8"],
  ["ISO 286-IT9", "ISO 286-1 Wide Machining Grade IT9"],
];

const TOL_SOURCE_LABELS = {
  explicit: "Explicit",
  limit: "Limit",
  general: "Standard Tol.",
  none: "None",
};

export default function ToleranceManagement({ activeDrawing, onSelectDrawing, onOpenLibrary }) {
  const [drawings, setDrawings] = useState([]);
  const [dims, setDims] = useState([]);
  const [isoTables, setIsoTables] = useState(null);
  const [showRefTable, setShowRefTable] = useState(false);

  const [standard, setStandard] = useState("ISO 2768-mK");
  const [filterSource, setFilterSource] = useState("all");
  const [editingId, setEditingId] = useState(null);
  const [draft, setDraft] = useState(null);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  useEffect(() => {
    api("/drawings")
      .then((list) => {
        setDrawings(list);
        if (!activeDrawing && list.length > 0) {
          onSelectDrawing(list[0]);
        }
      })
      .catch((e) => setError(e.message));
    api("/drawings/tolerances/iso2768").then(setIsoTables).catch(() => {});
  }, []);

  useEffect(() => {
    setError("");
    setMsg("");
    setEditingId(null);
    if (!activeDrawing) {
      setDims([]);
      return;
    }
    setStandard(activeDrawing.general_tolerance || "ISO 2768-mK");
    api(`/drawings/${activeDrawing.id}/dimensions`)
      .then(setDims)
      .catch((e) => setError(e.message));
  }, [activeDrawing]);

  async function refreshAll() {
    if (!activeDrawing) return;
    const [d, list] = await Promise.all([
      api(`/drawings/${activeDrawing.id}`),
      api(`/drawings/${activeDrawing.id}/dimensions`),
    ]);
    onSelectDrawing(d);
    setDims(list);
  }

  async function applyQualityStandard(e) {
    e.preventDefault();
    if (!activeDrawing) return;
    setBusy(true);
    setError("");
    setMsg("");
    try {
      const updatedDims = await api(
        `/drawings/${activeDrawing.id}/tolerances/apply-iso2768?general_tolerance=${encodeURIComponent(standard)}`,
        { method: "POST" }
      );
      setDims(updatedDims);
      const d = await api(`/drawings/${activeDrawing.id}`);
      onSelectDrawing(d);
      const protectedCount = updatedDims.filter((x) => x.tol_type === "explicit" || x.tol_type === "limit").length;
      setMsg(
        `Applied ${standard} tolerances across general dimensions. ${protectedCount} explicit/limit tolerance${protectedCount === 1 ? "" : "s"} preserved untouched.`
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function startEdit(d) {
    setEditingId(d.id);
    setDraft({
      tol_type: d.tol_type || "general",
      upper_tol: d.upper_tol ?? "",
      lower_tol: d.lower_tol ?? "",
    });
  }

  async function saveRow(dimId) {
    setBusy(true);
    setError("");
    try {
      const payload = {
        tol_type: draft.tol_type,
        upper_tol: draft.tol_type === "general" || draft.tol_type === "none" || draft.upper_tol === "" ? null : Number(draft.upper_tol),
        lower_tol: draft.tol_type === "general" || draft.tol_type === "none" || draft.lower_tol === "" ? null : Number(draft.lower_tol),
      };
      await api(`/drawings/${activeDrawing.id}/dimensions/${dimId}`, {
        method: "PATCH",
        body: payload,
      });
      setEditingId(null);
      setDraft(null);
      await refreshAll();
      setMsg("Tolerance updated and limits recalculated.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const explicitCount = dims.filter((d) => d.tol_type === "explicit").length;
  const limitCount = dims.filter((d) => d.tol_type === "limit").length;
  const generalCount = dims.filter((d) => d.tol_type === "general").length;

  const visibleDims = dims.filter((d) => {
    if (filterSource === "all") return true;
    return d.tol_type === filterSource;
  });

  function fmtSigned(v) {
    if (v === null || v === undefined) return "—";
    return v > 0 ? `+${v}` : `${v}`;
  }

  return (
    <section>
      <div className="page-head">
        <h1>Tolerance Management</h1>
        <div className="btn-row" style={{ marginTop: 0 }}>
          <select
            aria-label="Select active drawing"
            style={{ width: "auto", minWidth: "230px" }}
            value={activeDrawing?.id || ""}
            onChange={(e) => {
              const found = drawings.find((d) => d.id === Number(e.target.value));
              if (found) onSelectDrawing(found);
            }}
          >
            {drawings.length === 0 && <option value="">No drawings uploaded</option>}
            {drawings.map((d) => (
              <option key={d.id} value={d.id}>
                {d.drawing_no || d.original_filename} (Rev {d.revision || "0"})
              </option>
            ))}
          </select>
          <button type="button" className="secondary" onClick={() => setShowRefTable((s) => !s)}>
            {showRefTable ? "Hide Standard Table" : "ISO 2768 Reference Table"}
          </button>
          <button type="button" className="secondary" onClick={onOpenLibrary}>
            Drawing Library
          </button>
        </div>
      </div>

      {showRefTable && isoTables && (
        <div className="sheet pad">
          <h2>ISO 2768-1 Linear Tolerance Chart (mm)</h2>
          <table>
            <thead>
              <tr>
                <th>Nominal Range (mm)</th>
                <th className="num">f (Fine)</th>
                <th className="num">m (Medium)</th>
                <th className="num">c (Coarse)</th>
                <th className="num">v (Very Coarse)</th>
              </tr>
            </thead>
            <tbody>
              {isoTables.linear.map((row, idx) => (
                <tr key={idx}>
                  <td>
                    Above {row.min} up to {row.max}
                  </td>
                  <td className="num">{row.values.f !== null ? `±${row.values.f}` : "—"}</td>
                  <td className="num">{row.values.m !== null ? `±${row.values.m}` : "—"}</td>
                  <td className="num">{row.values.c !== null ? `±${row.values.c}` : "—"}</td>
                  <td className="num">{row.values.v !== null ? `±${row.values.v}` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {!activeDrawing ? (
        <div className="sheet pad">
          <p className="muted">Select or upload a drawing to manage tolerances.</p>
        </div>
      ) : (
        <>
          <form className="sheet pad filter-bar" onSubmit={applyQualityStandard}>
            <label>
              Quality Standard (ISO 2768-1 / 2768-2 / ISO 286 IT Grades — Explicit & Limit tolerances preserved)
              <select value={standard} onChange={(e) => setStandard(e.target.value)}>
                {QUALITY_STANDARDS.map(([val, label]) => (
                  <option key={val} value={val}>
                    {label}
                  </option>
                ))}
                {!QUALITY_STANDARDS.some(([v]) => v === standard) && standard && (
                  <option value={standard}>{standard}</option>
                )}
              </select>
            </label>
            <div className="stat-strip" style={{ marginBottom: 0 }}>
              <span className="ok">
                Explicit: <strong>{explicitCount}</strong>
              </span>
              <span className="warn">
                Limit: <strong>{limitCount}</strong>
              </span>
              <span>
                Standard: <strong>{generalCount}</strong>
              </span>
            </div>
            <button type="submit" className="primary" disabled={busy}>
              {busy ? "Applying…" : "Import & Apply Standard"}
            </button>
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
            <div className="page-head" style={{ marginBottom: ".65rem" }}>
              <h2 style={{ margin: 0 }}>Tolerance Specification & Limits ({visibleDims.length})</h2>
              <div className="btn-row" style={{ marginTop: 0 }}>
                {[
                  ["all", `All (${dims.length})`],
                  ["explicit", `Explicit (${explicitCount})`],
                  ["limit", `Limit (${limitCount})`],
                  ["general", `Standard (${generalCount})`],
                ].map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    className={filterSource === id ? "tab on" : "tab"}
                    onClick={() => setFilterSource(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {visibleDims.length === 0 ? (
              <p className="muted">No dimensions found for this drawing/filter.</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Balloon</th>
                    <th>Callout</th>
                    <th className="num">Nominal</th>
                    <th>Tolerance Class</th>
                    <th>Source Rule</th>
                    <th className="num">Upper Tol</th>
                    <th className="num">Lower Tol</th>
                    <th className="num">Min Limit</th>
                    <th className="num">Max Limit</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {visibleDims.map((d) => {
                    const isEditing = editingId === d.id;
                    return (
                      <tr key={d.id}>
                        <td>
                          <span className={`balloon-sm ${d.verified ? "ok" : ""}`}>{d.item_no}</span>
                        </td>
                        <td>
                          <strong>{d.nominal_text || d.raw_text}</strong>
                          <div className="muted" style={{ fontSize: ".75rem" }}>
                            {d.dim_type} {(d.quantity || 1) > 1 ? `· ${d.quantity}x` : ""}
                          </div>
                        </td>
                        <td className="num">{d.nominal !== null ? `${d.nominal} ${d.unit}` : "—"}</td>
                        <td>
                          {isEditing ? (
                            <select
                              className="mini-input"
                              value={draft.tol_type}
                              onChange={(e) => setDraft({ ...draft, tol_type: e.target.value })}
                            >
                              <option value="explicit">Explicit</option>
                              <option value="limit">Limit</option>
                              <option value="general">Quality Standard (ISO 2768/286)</option>
                              <option value="none">None</option>
                            </select>
                          ) : (
                            <span className={`badge ${d.tol_type}`}>
                              {TOL_SOURCE_LABELS[d.tol_type] || d.tol_type}
                            </span>
                          )}
                        </td>
                        <td className="muted" style={{ fontSize: ".8rem" }}>
                          {d.tol_source || "—"}
                        </td>
                        <td className="num">
                          {isEditing && (draft.tol_type === "explicit" || draft.tol_type === "limit") ? (
                            <input
                              className="mini-input"
                              style={{ width: "80px" }}
                              type="number"
                              step="any"
                              value={draft.upper_tol}
                              onChange={(e) => setDraft({ ...draft, upper_tol: e.target.value })}
                            />
                          ) : (
                            fmtSigned(d.upper_tol)
                          )}
                        </td>
                        <td className="num">
                          {isEditing && (draft.tol_type === "explicit" || draft.tol_type === "limit") ? (
                            <input
                              className="mini-input"
                              style={{ width: "80px" }}
                              type="number"
                              step="any"
                              value={draft.lower_tol}
                              onChange={(e) => setDraft({ ...draft, lower_tol: e.target.value })}
                            />
                          ) : (
                            fmtSigned(d.lower_tol)
                          )}
                        </td>
                        <td className="num">
                          <strong>{d.min_limit !== null ? d.min_limit : "—"}</strong>
                        </td>
                        <td className="num">
                          <strong>{d.max_limit !== null ? d.max_limit : "—"}</strong>
                        </td>
                        <td className="acts">
                          {isEditing ? (
                            <>
                              <button className="link" disabled={busy} onClick={() => saveRow(d.id)}>
                                Save
                              </button>
                              <button className="link" onClick={() => setEditingId(null)}>
                                Cancel
                              </button>
                            </>
                          ) : (
                            <button className="link" onClick={() => startEdit(d)}>
                              Override
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
    </section>
  );
}
