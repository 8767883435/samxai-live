import { useEffect, useState } from "react";
import { api, fetchBlobUrl } from "../api.js";

const DIM_TYPE_LABELS = {
  linear: "Linear",
  diameter: "Diameter (Ø)",
  radius: "Radius (R)",
  angle: "Angle (°)",
  thread: "Thread",
  chamfer: "Chamfer",
  gdt: "GD&T",
  surface_finish: "Surface Finish",
  note: "Note",
};

const TOL_TYPE_LABELS = {
  explicit: "Explicit",
  limit: "Limit",
  general: "General (ISO 2768 / 286)",
  none: "None",
};

const EMPTY_ADD = {
  page_no: 1,
  quantity: 1,
  dim_type: "linear",
  nominal: "",
  nominal_text: "",
  unit: "mm",
  tol_type: "explicit",
  upper_tol: "",
  lower_tol: "",
  gdt_symbol: "",
  gdt_datum: "",
  zone_or_note: "",
};

export default function DimensionExtraction({ activeDrawing, onSelectDrawing, onOpenLibrary, onOpenBalloons }) {
  const [drawings, setDrawings] = useState([]);
  const [dims, setDims] = useState([]);
  const [filterMode, setFilterMode] = useState("all");
  const [previewUrl, setPreviewUrl] = useState("");
  const [page, setPage] = useState(1);
  const [selectedId, setSelectedId] = useState(null);

  const [editingId, setEditingId] = useState(null);
  const [editDraft, setEditDraft] = useState(null);
  const [showAdd, setShowAdd] = useState(false);
  const [addForm, setAddForm] = useState(EMPTY_ADD);

  const [extracting, setExtracting] = useState(false);
  const [busyId, setBusyId] = useState(null);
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
  }, []);

  useEffect(() => {
    setError("");
    setMsg("");
    setEditingId(null);
    setSelectedId(null);
    setPage(1);
    if (!activeDrawing) {
      setDims([]);
      setPreviewUrl("");
      return;
    }
    api(`/drawings/${activeDrawing.id}/dimensions`)
      .then(setDims)
      .catch((e) => setError(e.message));
  }, [activeDrawing]);

  useEffect(() => {
    let revoked = false;
    let cleanUrl = "";
    if (!activeDrawing) {
      setPreviewUrl("");
      return;
    }
    fetchBlobUrl(`/drawings/${activeDrawing.id}/preview?page=${page}`)
      .then((url) => {
        if (revoked) {
          URL.revokeObjectURL(url);
        } else {
          cleanUrl = url;
          setPreviewUrl(url);
        }
      })
      .catch((e) => setError(e.message));
    return () => {
      revoked = true;
      if (cleanUrl) URL.revokeObjectURL(cleanUrl);
    };
  }, [activeDrawing, page]);

  async function refreshDrawingAndDims() {
    if (!activeDrawing) return;
    const [updatedDrawing, updatedDims] = await Promise.all([
      api(`/drawings/${activeDrawing.id}`),
      api(`/drawings/${activeDrawing.id}/dimensions`),
    ]);
    onSelectDrawing(updatedDrawing);
    setDims(updatedDims);
  }

  async function runExtraction(replaceExisting = true) {
    if (!activeDrawing) return;
    if (
      replaceExisting &&
      dims.length > 0 &&
      !window.confirm("Re-running AI extraction will replace existing extracted items on this drawing. Continue?")
    ) {
      return;
    }
    setExtracting(true);
    setError("");
    setMsg("");
    try {
      const extracted = await api(
        `/drawings/${activeDrawing.id}/extract?replace_existing=${replaceExisting}`,
        { method: "POST" }
      );
      setDims(extracted);
      const updated = await api(`/drawings/${activeDrawing.id}`);
      onSelectDrawing(updated);
      const flagged = extracted.filter((d) => d.needs_verification).length;
      setMsg(
        `Captured ${extracted.length} dimensions & notes with symbol-based types & sequential balloons (${flagged} flagged).`
      );
    } catch (e) {
      setError(e.message);
    } finally {
      setExtracting(false);
    }
  }

  async function toggleVerify(dim, nextVerified) {
    setBusyId(dim.id);
    setError("");
    try {
      await api(`/drawings/${activeDrawing.id}/dimensions/${dim.id}`, {
        method: "PATCH",
        body: { verified: nextVerified },
      });
      await refreshDrawingAndDims();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusyId(null);
    }
  }

  async function verifyCleanBatch() {
    if (!activeDrawing) return;
    setExtracting(true);
    setError("");
    setMsg("");
    try {
      await api(`/drawings/${activeDrawing.id}/dimensions/verify-all?include_flagged=false`, {
        method: "POST",
      });
      await refreshDrawingAndDims();
      setMsg("Verified all high-confidence readings.");
    } catch (e) {
      setError(e.message);
    } finally {
      setExtracting(false);
    }
  }

  function startEdit(dim) {
    setEditingId(dim.id);
    setEditDraft({
      quantity: dim.quantity || 1,
      dim_type: dim.dim_type,
      nominal: dim.nominal ?? "",
      nominal_text: dim.nominal_text || "",
      unit: dim.unit || "mm",
      tol_type: dim.tol_type || "general",
      upper_tol: dim.upper_tol ?? "",
      lower_tol: dim.lower_tol ?? "",
      gdt_symbol: dim.gdt_symbol || "",
      gdt_datum: dim.gdt_datum || "",
      zone_or_note: dim.zone_or_note || "",
    });
  }

  async function saveEdit(dimId) {
    setBusyId(dimId);
    setError("");
    try {
      const payload = {
        ...editDraft,
        quantity: Math.max(1, Number(editDraft.quantity) || 1),
        nominal: editDraft.nominal === "" ? null : Number(editDraft.nominal),
        upper_tol: editDraft.upper_tol === "" ? null : Number(editDraft.upper_tol),
        lower_tol: editDraft.lower_tol === "" ? null : Number(editDraft.lower_tol),
        verified: true,
      };
      await api(`/drawings/${activeDrawing.id}/dimensions/${dimId}`, {
        method: "PATCH",
        body: payload,
      });
      setEditingId(null);
      setEditDraft(null);
      await refreshDrawingAndDims();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusyId(null);
    }
  }

  async function handleAddManual(e) {
    e.preventDefault();
    setError("");
    try {
      const payload = {
        ...addForm,
        page_no: Number(addForm.page_no) || 1,
        quantity: Math.max(1, Number(addForm.quantity) || 1),
        nominal: addForm.nominal === "" ? null : Number(addForm.nominal),
        upper_tol: addForm.upper_tol === "" ? null : Number(addForm.upper_tol),
        lower_tol: addForm.lower_tol === "" ? null : Number(addForm.lower_tol),
        verified: true,
      };
      await api(`/drawings/${activeDrawing.id}/dimensions`, {
        method: "POST",
        body: payload,
      });
      setAddForm(EMPTY_ADD);
      setShowAdd(false);
      await refreshDrawingAndDims();
      setMsg("Manual dimension added with sequential balloon.");
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDelete(dim) {
    setBusyId(dim.id);
    setError("");
    try {
      await api(`/drawings/${activeDrawing.id}/dimensions/${dim.id}`, { method: "DELETE" });
      await refreshDrawingAndDims();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusyId(null);
    }
  }

  const flaggedCount = dims.filter((d) => d.needs_verification && !d.verified).length;
  const unverifiedCount = dims.filter((d) => !d.verified).length;
  const verifiedCount = dims.filter((d) => d.verified).length;
  const pageDims = dims.filter((d) => d.page_no === page);

  const visibleDims = dims.filter((d) => {
    if (filterMode === "flagged") return d.needs_verification && !d.verified;
    if (filterMode === "unverified") return !d.verified;
    if (filterMode === "verified") return d.verified;
    return true;
  });

  function formatTolerance(d) {
    if (d.tol_type === "none") return "—";
    if (d.upper_tol !== null && d.lower_tol !== null) {
      if (Math.abs(d.upper_tol) === Math.abs(d.lower_tol) && d.upper_tol > 0 && d.lower_tol < 0) {
        return `±${d.upper_tol}`;
      }
      const up = d.upper_tol >= 0 ? `+${d.upper_tol}` : `${d.upper_tol}`;
      const lo = d.lower_tol >= 0 ? `+${d.lower_tol}` : `${d.lower_tol}`;
      return `${up} / ${lo}`;
    }
    return d.tol_source || d.tol_type;
  }

  return (
    <section>
      <div className="page-head">
        <h1>AI Dimension Extraction</h1>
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
          {activeDrawing && dims.length > 0 && (
            <button type="button" className="primary" onClick={() => onOpenBalloons(activeDrawing)}>
              Open Balloon & Export Window →
            </button>
          )}
          <button type="button" className="secondary" onClick={onOpenLibrary}>
            Drawing Library
          </button>
        </div>
      </div>

      {!activeDrawing ? (
        <div className="sheet pad">
          <p className="muted">No drawing selected. Upload a drawing first or pick one from the Drawing Library.</p>
        </div>
      ) : (
        <div className="workspace-extract">
          <div className="sheet viewer-card">
            <div className="viewer-bar">
              <div className="viewer-group">
                <strong>{activeDrawing.drawing_no || activeDrawing.original_filename}</strong>
                <span className="muted" style={{ fontSize: ".82rem" }}>
                  Rev {activeDrawing.revision || "0"} · {pageDims.length} balloons on page {page}
                </span>
              </div>
              {(activeDrawing.page_count || 1) > 1 && (
                <div className="viewer-group">
                  <button type="button" className="tool-btn" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                    Prev
                  </button>
                  <span className="zoom-readout">
                    {page}/{activeDrawing.page_count}
                  </span>
                  <button
                    type="button"
                    className="tool-btn"
                    disabled={page >= activeDrawing.page_count}
                    onClick={() => setPage((p) => p + 1)}
                  >
                    Next
                  </button>
                </div>
              )}
            </div>
            <div className="viewer-stage" style={{ padding: ".75rem" }}>
              {previewUrl ? (
                <div className="sheet-canvas" style={{ maxWidth: "100%", maxHeight: "100%" }}>
                  <img
                    src={previewUrl}
                    alt="Drawing with captured balloons"
                    style={{ maxWidth: "100%", maxHeight: "610px", width: "auto", height: "auto" }}
                  />
                  {pageDims.map((d) => (
                    <div key={d.id}>
                      {d.bbox_x !== null && d.bbox_y !== null && (
                        <div
                          className={`dim-highlight ${d.verified ? "ok" : ""} ${selectedId === d.id ? "on" : ""}`}
                          style={{
                            left: `${d.bbox_x * 100}%`,
                            top: `${d.bbox_y * 100}%`,
                            width: `${(d.bbox_w || 0.03) * 100}%`,
                            height: `${(d.bbox_h || 0.02) * 100}%`,
                          }}
                        />
                      )}
                      {d.balloon_x !== null && d.balloon_y !== null && (
                        <div
                          className={`draw-balloon ${d.verified ? "ok" : ""} ${selectedId === d.id ? "on" : ""}`}
                          title={`#${d.item_no}: ${(d.quantity || 1) > 1 ? `${d.quantity}x ` : ""}${d.nominal_text || d.raw_text}`}
                          onClick={() => setSelectedId(d.id)}
                          style={{
                            left: `${d.balloon_x * 100}%`,
                            top: `${d.balloon_y * 100}%`,
                            width: `${activeDrawing.balloon_size || 24}px`,
                            height: `${activeDrawing.balloon_size || 24}px`,
                            fontSize: `${Math.max(10, Math.round((activeDrawing.balloon_size || 24) * 0.45))}px`,
                          }}
                        >
                          {d.item_no}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="viewer-empty">Loading drawing preview…</div>
              )}
            </div>
          </div>

          <div className="sheet pad">
            <div className="page-head" style={{ marginBottom: ".65rem" }}>
              <h2 style={{ margin: 0 }}>Extracted Characteristics</h2>
              <div className="btn-row" style={{ marginTop: 0 }}>
                <button type="button" className="primary" disabled={extracting} onClick={() => runExtraction(true)}>
                  {extracting ? "Extracting…" : dims.length > 0 ? "Re-run AI Extraction" : "Run AI Extraction"}
                </button>
                <button type="button" className="secondary" onClick={() => setShowAdd((s) => !s)}>
                  {showAdd ? "Cancel" : "+ Add Manually"}
                </button>
              </div>
            </div>

            <div className="stat-strip">
              <span>
                Total: <strong>{dims.length}</strong>
              </span>
              <span className="ok">
                Verified: <strong>{verifiedCount}</strong>
              </span>
              <span className="warn">
                Flagged: <strong>{flaggedCount}</strong>
              </span>
              <span>
                Unverified: <strong>{unverifiedCount}</strong>
              </span>
              {activeDrawing.extraction_accuracy !== null && (
                <span>
                  Accuracy: <strong>{activeDrawing.extraction_accuracy}%</strong>
                </span>
              )}
            </div>

            {showAdd && (
              <form className="sheet pad" style={{ background: "var(--paper)" }} onSubmit={handleAddManual}>
                <h2>Add Manual Dimension / Note</h2>
                <div className="form-grid3">
                  <label>
                    Type (Symbol-Based)
                    <select value={addForm.dim_type} onChange={(e) => setAddForm({ ...addForm, dim_type: e.target.value })}>
                      {Object.entries(DIM_TYPE_LABELS).map(([k, l]) => (
                        <option key={k} value={k}>
                          {l}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Callout / Nominal Text *
                    <input
                      value={addForm.nominal_text}
                      onChange={(e) => setAddForm({ ...addForm, nominal_text: e.target.value })}
                      placeholder="e.g. Ø20 or R5 or 20"
                      required
                    />
                  </label>
                  <label>
                    Quantity (e.g. 2 for 2X)
                    <input
                      type="number"
                      min="1"
                      value={addForm.quantity}
                      onChange={(e) => setAddForm({ ...addForm, quantity: e.target.value })}
                    />
                  </label>
                  <label>
                    Nominal Value
                    <input
                      type="number"
                      step="any"
                      value={addForm.nominal}
                      onChange={(e) => setAddForm({ ...addForm, nominal: e.target.value })}
                      placeholder="20"
                    />
                  </label>
                  <label>
                    Tolerance Source
                    <select value={addForm.tol_type} onChange={(e) => setAddForm({ ...addForm, tol_type: e.target.value })}>
                      {Object.entries(TOL_TYPE_LABELS).map(([k, l]) => (
                        <option key={k} value={k}>
                          {l}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Upper Tol (+)
                    <input
                      type="number"
                      step="any"
                      value={addForm.upper_tol}
                      onChange={(e) => setAddForm({ ...addForm, upper_tol: e.target.value })}
                      placeholder="0.05"
                    />
                  </label>
                  <label>
                    Lower Tol (−)
                    <input
                      type="number"
                      step="any"
                      value={addForm.lower_tol}
                      onChange={(e) => setAddForm({ ...addForm, lower_tol: e.target.value })}
                      placeholder="-0.05"
                    />
                  </label>
                </div>
                <label>
                  Notes / GD&T Datum
                  <input
                    value={addForm.zone_or_note}
                    onChange={(e) => setAddForm({ ...addForm, zone_or_note: e.target.value })}
                    placeholder="Optional datum reference, quantity, or note"
                  />
                </label>
                <button type="submit" className="primary">
                  Save & Verify Item
                </button>
              </form>
            )}

            <div className="page-head" style={{ marginBottom: ".5rem" }}>
              <div className="btn-row" style={{ marginTop: 0 }}>
                {[
                  ["all", `All (${dims.length})`],
                  ["flagged", `Flagged (${flaggedCount})`],
                  ["unverified", `Unverified (${unverifiedCount})`],
                  ["verified", `Verified (${verifiedCount})`],
                ].map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    className={filterMode === id ? "tab on" : "tab"}
                    onClick={() => setFilterMode(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {unverifiedCount > flaggedCount && (
                <button type="button" className="secondary" disabled={extracting} onClick={verifyCleanBatch}>
                  Approve High-Confidence ({unverifiedCount - flaggedCount})
                </button>
              )}
            </div>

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

            {visibleDims.length === 0 ? (
              <p className="muted">
                {dims.length === 0
                  ? 'Click "Run AI Extraction" to capture all dimensions and place sequential border-only balloons.'
                  : "No dimensions match this filter."}
              </p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Balloon</th>
                    <th>Qty</th>
                    <th>Type (Symbol)</th>
                    <th>Dimension / Callout</th>
                    <th>Tolerance</th>
                    <th>Status</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {visibleDims.map((d) => {
                    const isEditing = editingId === d.id;
                    return (
                      <tr
                        key={d.id}
                        onClick={() => {
                          setSelectedId(d.id);
                          if (d.page_no !== page) setPage(d.page_no);
                        }}
                        className={
                          selectedId === d.id
                            ? "row-on"
                            : d.needs_verification && !d.verified
                            ? "row-flagged"
                            : ""
                        }
                      >
                        <td>
                          <span className={`balloon-sm ${d.verified ? "ok" : ""}`}>{d.item_no}</span>
                        </td>
                        <td className="num">
                          {isEditing ? (
                            <input
                              className="mini-input"
                              style={{ width: "56px" }}
                              type="number"
                              min="1"
                              value={editDraft.quantity}
                              onChange={(e) => setEditDraft({ ...editDraft, quantity: e.target.value })}
                            />
                          ) : (
                            `${d.quantity || 1}x`
                          )}
                        </td>
                        <td>
                          {isEditing ? (
                            <select
                              className="mini-input"
                              value={editDraft.dim_type}
                              onChange={(e) => setEditDraft({ ...editDraft, dim_type: e.target.value })}
                            >
                              {Object.entries(DIM_TYPE_LABELS).map(([k, l]) => (
                                <option key={k} value={k}>
                                  {l}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <span className="badge">{DIM_TYPE_LABELS[d.dim_type] || d.dim_type}</span>
                          )}
                        </td>
                        <td>
                          {isEditing ? (
                            <div style={{ display: "grid", gap: ".25rem" }}>
                              <input
                                className="mini-input"
                                value={editDraft.nominal_text}
                                onChange={(e) => setEditDraft({ ...editDraft, nominal_text: e.target.value })}
                                placeholder="Callout text"
                              />
                              <input
                                className="mini-input"
                                type="number"
                                step="any"
                                value={editDraft.nominal}
                                onChange={(e) => setEditDraft({ ...editDraft, nominal: e.target.value })}
                                placeholder="Numeric nominal"
                              />
                            </div>
                          ) : (
                            <>
                              <strong>{d.nominal_text || d.raw_text}</strong>
                              {d.zone_or_note && (
                                <div className="muted" style={{ fontSize: ".76rem" }}>
                                  {d.zone_or_note}
                                </div>
                              )}
                            </>
                          )}
                        </td>
                        <td>
                          {isEditing ? (
                            <div style={{ display: "grid", gap: ".25rem" }}>
                              <select
                                className="mini-input"
                                value={editDraft.tol_type}
                                onChange={(e) => setEditDraft({ ...editDraft, tol_type: e.target.value })}
                              >
                                {Object.entries(TOL_TYPE_LABELS).map(([k, l]) => (
                                  <option key={k} value={k}>
                                    {l}
                                  </option>
                                ))}
                              </select>
                              <div style={{ display: "flex", gap: ".25rem" }}>
                                <input
                                  className="mini-input"
                                  type="number"
                                  step="any"
                                  value={editDraft.upper_tol}
                                  onChange={(e) => setEditDraft({ ...editDraft, upper_tol: e.target.value })}
                                  placeholder="+Tol"
                                />
                                <input
                                  className="mini-input"
                                  type="number"
                                  step="any"
                                  value={editDraft.lower_tol}
                                  onChange={(e) => setEditDraft({ ...editDraft, lower_tol: e.target.value })}
                                  placeholder="-Tol"
                                />
                              </div>
                            </div>
                          ) : (
                            formatTolerance(d)
                          )}
                        </td>
                        <td>
                          {d.verified ? (
                            <span className="badge verified">Verified</span>
                          ) : d.needs_verification ? (
                            <span className="badge flagged">Verify reading</span>
                          ) : (
                            <span className="badge uploaded">Captured</span>
                          )}
                        </td>
                        <td className="acts" onClick={(e) => e.stopPropagation()}>
                          {isEditing ? (
                            <>
                              <button className="link" disabled={busyId === d.id} onClick={() => saveEdit(d.id)}>
                                Save & Verify
                              </button>
                              <button className="link" onClick={() => setEditingId(null)}>
                                Cancel
                              </button>
                            </>
                          ) : (
                            <>
                              {!d.verified ? (
                                <button
                                  className="link"
                                  disabled={busyId === d.id}
                                  onClick={() => toggleVerify(d, true)}
                                >
                                  Verify
                                </button>
                              ) : (
                                <button
                                  className="link"
                                  disabled={busyId === d.id}
                                  onClick={() => toggleVerify(d, false)}
                                >
                                  Unverify
                                </button>
                              )}
                              <button className="link" onClick={() => startEdit(d)}>
                                Edit
                              </button>
                              <button
                                className="link danger"
                                disabled={busyId === d.id}
                                onClick={() => handleDelete(d)}
                              >
                                Delete
                              </button>
                            </>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
