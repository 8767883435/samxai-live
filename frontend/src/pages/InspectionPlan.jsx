import { useEffect, useRef, useState } from "react";
import { api, download } from "../api.js";

export default function InspectionPlan({ activeDrawing, onSelectDrawing, onOpenLibrary, onOpenInstruments, onOpenReports }) {
  const [drawings, setDrawings] = useState([]);
  const [items, setItems] = useState([]);
  const [instruments, setInstruments] = useState([]);
  const [frequency, setFrequency] = useState("100% / First-Off");
  const [sampleSize, setSampleSize] = useState("5 pcs");
  const [filterResult, setFilterResult] = useState("all");

  const templateInput = useRef(null);
  const [busy, setBusy] = useState(false);
  const [savingId, setSavingId] = useState(null);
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

    api("/instruments?active_only=true")
      .then(setInstruments)
      .catch(() => {});
  }, []);

  useEffect(() => {
    setError("");
    setMsg("");
    if (!activeDrawing) {
      setItems([]);
      return;
    }
    api(`/drawings/${activeDrawing.id}/inspection-plan`)
      .then(setItems)
      .catch((e) => setError(e.message));
  }, [activeDrawing]);

  async function refreshPlan() {
    if (!activeDrawing) return;
    const [d, plan] = await Promise.all([
      api(`/drawings/${activeDrawing.id}`),
      api(`/drawings/${activeDrawing.id}/inspection-plan`),
    ]);
    onSelectDrawing(d);
    setItems(plan);
  }

  async function handleTemplateUpload(file) {
    if (!file || !activeDrawing) return;
    setBusy(true);
    setError("");
    setMsg("");
    try {
      const fd = new FormData();
      fd.append("file", file);
      await api(`/drawings/${activeDrawing.id}/inspection-template`, { method: "POST", formData: fd });
      await refreshPlan();
      setMsg(`Uploaded inspection template: ${file.name}. Export will scan headings and fill your template.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function exportPlanExcel() {
    if (!activeDrawing) return;
    setBusy(true);
    setError("");
    setMsg("");
    try {
      const slug = (activeDrawing.drawing_no || "drawing").replace(/[^A-Za-z0-9_.-]+/g, "_");
      const rev = (activeDrawing.revision || "0").replace(/[^A-Za-z0-9_.-]+/g, "_");
      const fname = activeDrawing.template_filename
        ? `${activeDrawing.template_filename.replace(/\.xlsx$/i, "")}_Filled.xlsx`
        : `${slug}_Rev${rev}_InspectionPlan.xlsx`;
      await download(`/drawings/${activeDrawing.id}/reports/inspection-plan-excel`, fname);
      setMsg(`Exported ${fname}.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function generatePlan(e) {
    e?.preventDefault();
    if (!activeDrawing) return;
    setBusy(true);
    setError("");
    setMsg("");
    try {
      const plan = await api(
        `/drawings/${activeDrawing.id}/inspection-plan/generate?frequency=${encodeURIComponent(frequency)}&sample_size=${encodeURIComponent(sampleSize)}`,
        { method: "POST" }
      );
      setItems(plan);
      const d = await api(`/drawings/${activeDrawing.id}`);
      onSelectDrawing(d);
      setMsg(
        `Generated inspection plan for ${plan.length} characteristics with suggested instruments. Review and approve each instrument assignment.`
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function patchRow(planItemId, payload) {
    setSavingId(planItemId);
    setError("");
    try {
      await api(`/drawings/${activeDrawing.id}/inspection-plan/${planItemId}`, {
        method: "PATCH",
        body: payload,
      });
      await refreshPlan();
    } catch (err) {
      setError(err.message);
    } finally {
      setSavingId(null);
    }
  }

  async function approveAllInstruments() {
    if (!activeDrawing) return;
    setBusy(true);
    setError("");
    setMsg("");
    try {
      const updated = await api(`/drawings/${activeDrawing.id}/inspection-plan/approve-instruments`, {
        method: "POST",
      });
      setItems(updated);
      setMsg("All suggested/assigned instruments approved by inspector.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const unapprovedCount = items.filter((i) => !i.instrument_approved).length;
  const okCount = items.filter((i) => i.result === "OK").length;
  const ngCount = items.filter((i) => i.result === "NG").length;
  const pendingCount = items.filter((i) => i.result === "PENDING").length;

  const visibleItems = items.filter((i) => {
    if (filterResult === "pending_approval") return !i.instrument_approved;
    if (filterResult === "PENDING") return i.result === "PENDING";
    if (filterResult === "OK") return i.result === "OK";
    if (filterResult === "NG") return i.result === "NG";
    return true;
  });

  return (
    <section>
      <div className="page-head">
        <h1>Inspection Plan</h1>
        <div className="btn-row" style={{ marginTop: 0 }}>
          <select
            aria-label="Select active drawing"
            style={{ width: "auto", minWidth: "220px" }}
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
          {activeDrawing && (
            <>
              <button type="button" className="secondary" disabled={busy} onClick={() => templateInput.current?.click()}>
                {activeDrawing.template_filename ? `My Format: ${activeDrawing.template_filename}` : "Upload My Excel Format"}
              </button>
              <input
                ref={templateInput}
                type="file"
                accept=".xlsx"
                style={{ display: "none" }}
                onChange={(e) => {
                  handleTemplateUpload(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
              {items.length > 0 && (
                <button type="button" className="primary" disabled={busy} onClick={exportPlanExcel}>
                  Export Inspection Excel
                </button>
              )}
            </>
          )}
          {activeDrawing && items.length > 0 && (
            <button type="button" className="secondary" onClick={onOpenReports}>
              All Reports →
            </button>
          )}
          <button type="button" className="secondary" onClick={onOpenInstruments}>
            Instrument Database
          </button>
          <button type="button" className="secondary" onClick={onOpenLibrary}>
            Drawing Library
          </button>
        </div>
      </div>

      {!activeDrawing ? (
        <div className="sheet pad">
          <p className="muted">Select or upload a drawing to generate its inspection plan.</p>
        </div>
      ) : (
        <>
          <form className="sheet pad filter-bar" onSubmit={generatePlan}>
            <div className="form-grid2" style={{ gap: "0 .75rem" }}>
              <label style={{ margin: 0 }}>
                Default Inspection Frequency
                <input
                  value={frequency}
                  onChange={(e) => setFrequency(e.target.value)}
                  placeholder="e.g. 100% / First-Off / 5 pcs per batch"
                />
              </label>
              <label style={{ margin: 0 }}>
                Sample Size
                <input
                  value={sampleSize}
                  onChange={(e) => setSampleSize(e.target.value)}
                  placeholder="e.g. 5 pcs / 100%"
                />
              </label>
            </div>
            <div className="stat-strip" style={{ marginBottom: 0 }}>
              <span>
                Total: <strong>{items.length}</strong>
              </span>
              <span className="ok">
                OK: <strong>{okCount}</strong>
              </span>
              <span className="error">
                NG: <strong>{ngCount}</strong>
              </span>
              <span className="warn">
                Pending: <strong>{pendingCount}</strong>
              </span>
            </div>
            <div className="btn-row" style={{ marginTop: 0 }}>
              <button type="submit" className="primary" disabled={busy}>
                {busy ? "Generating…" : items.length > 0 ? "Sync / Refresh Plan" : "Generate Inspection Plan"}
              </button>
              {unapprovedCount > 0 && (
                <button type="button" className="secondary" disabled={busy} onClick={approveAllInstruments}>
                  Approve All Instruments ({unapprovedCount})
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

          <div className="sheet pad" style={{ display: "flex", flexDirection: "column", maxHeight: "calc(100vh - 220px)" }}>
            <div className="page-head" style={{ marginBottom: ".65rem", flexShrink: 0 }}>
          <div className="sheet pad">
            <div className="page-head" style={{ marginBottom: ".65rem" }}>
              <h2 style={{ margin: 0 }}>First-Article / In-Process Inspection Sheet ({visibleItems.length})</h2>
              <div className="btn-row" style={{ marginTop: 0 }}>
                {[
                  ["all", `All (${items.length})`],
                  ["pending_approval", `Needs Inst. Approval (${unapprovedCount})`],
                  ["PENDING", `Pending Result (${pendingCount})`],
                  ["OK", `OK (${okCount})`],
                  ["NG", `NG (${ngCount})`],
                ].map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    className={filterResult === id ? "tab on" : "tab"}
                    onClick={() => setFilterResult(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            <p className="muted" style={{ fontSize: ".83rem", marginTop: 0 }}>
              Upload your own <code>.xlsx</code> format with <strong>Upload My Excel Format</strong>—when you export, Q-LENS AI scans column headings and writes your data directly into that uploaded sheet.
            </p>

            {visibleItems.length === 0 ? (
              <p className="muted">
                {items.length === 0
                  ? 'Click "Generate Inspection Plan" above to create inspection rows for all ballooned dimensions.'
                  : "No inspection rows match this filter."}
              </p>
            ) : (
              <div style={{ overflowY: "auto", overflowX: "auto", flex: 1, border: "1px solid #d5dddd", borderRadius: "8px" }}>
              <table>
                <thead>
                  <tr>
                    <th>Balloon</th>
                    <th>Qty</th>
                    <th>Characteristic</th>
                    <th>Limits (Min / Max)</th>
                    <th>Inspection Method</th>
                    <th>Measuring Instrument (Inspector Approval)</th>
                    <th>Frequency</th>
                    <th>Actual Reading</th>
                    <th>Result</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleItems.map((row) => (
                    <tr key={row.id} className={row.result === "NG" ? "row-on" : ""}>
                      <td>
                        <span className={`balloon-sm ${row.result === "OK" ? "ok" : ""}`}>{row.item_no}</span>
                      </td>
                      <td className="num">{row.quantity || 1}x</td>
                      <td>
                        <strong>{row.nominal_text}</strong>
                        <div className="muted" style={{ fontSize: ".75rem" }}>
                          {row.dim_type} · {row.tol_source || "—"}
                        </div>
                      </td>
                      <td style={{ whiteSpace: "nowrap" }}>
                        {row.min_limit !== null && row.max_limit !== null ? (
                          <span>
                            {row.min_limit} – {row.max_limit} {row.unit}
                          </span>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        <input
                          className="mini-input"
                          defaultValue={row.method}
                          onBlur={(e) => {
                            if (e.target.value !== row.method) {
                              patchRow(row.id, { method: e.target.value });
                            }
                          }}
                        />
                      </td>
                      <td>
                        <div style={{ display: "grid", gap: ".25rem" }}>
                          <select
                            className="mini-input"
                            value={row.instrument_id || ""}
                            onChange={(e) =>
                              patchRow(row.id, {
                                instrument_id: e.target.value ? Number(e.target.value) : null,
                                instrument_approved: false,
                              })
                            }
                          >
                            <option value="">— Select instrument —</option>
                            {instruments.map((ins) => (
                              <option key={ins.id} value={ins.id}>
                                [{ins.code}] {ins.name}
                              </option>
                            ))}
                          </select>
                          <div style={{ display: "flex", alignItems: "center", gap: ".4rem", fontSize: ".76rem" }}>
                            {row.instrument_approved ? (
                              <span className="ok">Approved</span>
                            ) : (
                              <button
                                type="button"
                                className="link"
                                style={{ padding: 0, fontSize: ".76rem" }}
                                disabled={!row.instrument_id || savingId === row.id}
                                onClick={() => patchRow(row.id, { instrument_approved: true })}
                              >
                                Approve Suggestion
                              </button>
                            )}
                          </div>
                        </div>
                      </td>
                      <td>
                        <input
                          className="mini-input"
                          style={{ width: "110px" }}
                          defaultValue={row.frequency}
                          onBlur={(e) => {
                            if (e.target.value !== row.frequency) {
                              patchRow(row.id, { frequency: e.target.value });
                            }
                          }}
                        />
                      </td>
                      <td>
                        <input
                          className="mini-input"
                          style={{ width: "92px" }}
                          type="number"
                          step="any"
                          defaultValue={row.measured_value ?? ""}
                          placeholder="Enter value"
                          onBlur={(e) => {
                            const raw = e.target.value.trim();
                            const val = raw === "" ? null : Number(raw);
                            if (val !== row.measured_value) {
                              patchRow(row.id, { measured_value: val });
                            }
                          }}
                        />
                      </td>
                      <td>
                        <select
                          className="mini-input"
                          style={{ width: "95px" }}
                          value={row.result}
                          onChange={(e) => patchRow(row.id, { result: e.target.value })}
                        >
                          <option value="PENDING">PENDING</option>
                          <option value="OK">OK</option>
                          <option value="NG">NG</option>
                        </select>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
