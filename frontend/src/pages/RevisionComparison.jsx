import { useEffect, useState } from "react";
import { api } from "../api.js";

export default function RevisionComparison({ activeDrawing, onSelectDrawing, onOpenLibrary }) {
  const [drawings, setDrawings] = useState([]);
  const [baseId, setBaseId] = useState("");
  const [newId, setNewId] = useState("");
  const [filterDiff, setFilterDiff] = useState("all");

  const [diff, setDiff] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  useEffect(() => {
    api("/drawings")
      .then((list) => {
        setDrawings(list);
        if (activeDrawing) {
          setNewId(String(activeDrawing.id));
          if (activeDrawing.revision_of_id) {
            setBaseId(String(activeDrawing.revision_of_id));
          } else {
            const older = list.find(
              (d) =>
                d.id !== activeDrawing.id &&
                d.drawing_no &&
                d.drawing_no.toLowerCase() === (activeDrawing.drawing_no || "").toLowerCase()
            );
            if (older) setBaseId(String(older.id));
          }
        } else if (list.length >= 2) {
          setNewId(String(list[0].id));
          setBaseId(String(list[1].id));
        }
      })
      .catch((e) => setError(e.message));
  }, [activeDrawing]);

  useEffect(() => {
    if (baseId && newId && baseId !== newId) {
      runCompare();
    } else {
      setDiff(null);
    }
  }, [baseId, newId]);

  async function runCompare(e) {
    e?.preventDefault();
    if (!baseId || !newId) return;
    if (baseId === newId) {
      setError("Select two different revisions to compare.");
      return;
    }
    setBusy(true);
    setError("");
    setMsg("");
    try {
      const res = await api(`/revisions/compare?base_id=${baseId}&new_id=${newId}`);
      setDiff(res);
    } catch (err) {
      setError(err.message);
      setDiff(null);
    } finally {
      setBusy(false);
    }
  }

  async function approveNewRevision() {
    if (!diff?.new_drawing?.id) return;
    setBusy(true);
    setError("");
    setMsg("");
    try {
      await api(`/drawings/${diff.new_drawing.id}/approve-revision`, { method: "POST" });
      await runCompare();
      if (activeDrawing?.id === diff.new_drawing.id) {
        const updated = await api(`/drawings/${diff.new_drawing.id}`);
        onSelectDrawing(updated);
      }
      setMsg("New revision explicitly approved by inspector.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const visibleItems = (diff?.items || []).filter((it) => {
    if (filterDiff === "changes_only") return it.status !== "unchanged";
    if (filterDiff === "all") return true;
    return it.status === filterDiff;
  });

  return (
    <section>
      <div className="page-head">
        <h1>Revision Comparison</h1>
        <button type="button" className="secondary" onClick={onOpenLibrary}>
          Drawing Library
        </button>
      </div>

      <form className="sheet pad filter-bar" onSubmit={runCompare}>
        <label>
          Previous / Baseline Revision
          <select value={baseId} onChange={(e) => setBaseId(e.target.value)} required>
            <option value="">— Select baseline revision —</option>
            {drawings.map((d) => (
              <option key={d.id} value={d.id}>
                {d.drawing_no || d.original_filename} — Rev {d.revision || "0"} ({d.dimension_count} dims)
              </option>
            ))}
          </select>
        </label>
        <label>
          New Revision to Review
          <select value={newId} onChange={(e) => setNewId(e.target.value)} required>
            <option value="">— Select new revision —</option>
            {drawings.map((d) => (
              <option key={d.id} value={d.id}>
                {d.drawing_no || d.original_filename} — Rev {d.revision || "0"} ({d.dimension_count} dims)
              </option>
            ))}
          </select>
        </label>
        <button type="submit" className="primary" disabled={busy || !baseId || !newId}>
          {busy ? "Comparing…" : "Compare Revisions"}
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

      {!diff ? (
        <div className="sheet pad">
          <p className="muted">
            Select a baseline revision and a new revision above to compare added, deleted, and changed dimensions, tolerances, and drawing notes. Revisions are never auto-approved.
          </p>
        </div>
      ) : (
        <>
          <div className="rev-banner">
            <div>
              Comparing <strong>{diff.base_drawing.drawing_no} Rev {diff.base_drawing.revision}</strong> →{" "}
              <strong>Rev {diff.new_drawing.revision}</strong> · Approval status:{" "}
              {diff.new_drawing.revision_approved ? (
                <span className="ok">
                  <strong>Approved</strong> by {diff.new_drawing.revision_approved_by_name}
                </span>
              ) : (
                <span className="warn">
                  <strong>Pending Explicit Inspector Approval</strong> (revisions are never auto-approved)
                </span>
              )}
            </div>
            {!diff.new_drawing.revision_approved && (
              <button type="button" className="primary" disabled={busy} onClick={approveNewRevision}>
                Approve New Revision
              </button>
            )}
          </div>

          <div className="stat-strip">
            <span className="ok">
              Added: <strong>{diff.summary.added}</strong>
            </span>
            <span className="error">
              Deleted: <strong>{diff.summary.deleted}</strong>
            </span>
            <span className="warn">
              Changed: <strong>{diff.summary.changed}</strong>
            </span>
            <span>
              Unchanged: <strong>{diff.summary.unchanged}</strong>
            </span>
          </div>

          {diff.meta_changes.length > 0 && (
            <div className="sheet pad">
              <h2>Title-Block & Drawing Notes Changes</h2>
              <table>
                <thead>
                  <tr>
                    <th>Field</th>
                    <th>Rev {diff.base_drawing.revision} (Previous)</th>
                    <th>Rev {diff.new_drawing.revision} (New)</th>
                  </tr>
                </thead>
                <tbody>
                  {diff.meta_changes.map((mc, idx) => (
                    <tr key={idx} className="row-flagged">
                      <td>
                        <strong>{mc.field}</strong>
                      </td>
                      <td className="muted">{mc.previous}</td>
                      <td>
                        <strong>{mc.current}</strong>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="sheet pad">
            <div className="page-head" style={{ marginBottom: ".65rem" }}>
              <h2 style={{ margin: 0 }}>Dimension & Note Comparison ({visibleItems.length})</h2>
              <div className="btn-row" style={{ marginTop: 0 }}>
                {[
                  ["all", `All (${diff.items.length})`],
                  ["changes_only", `All Changes (${diff.summary.added + diff.summary.deleted + diff.summary.changed})`],
                  ["added", `Added (${diff.summary.added})`],
                  ["deleted", `Deleted (${diff.summary.deleted})`],
                  ["changed", `Changed (${diff.summary.changed})`],
                  ["unchanged", `Unchanged (${diff.summary.unchanged})`],
                ].map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    className={filterDiff === id ? "tab on" : "tab"}
                    onClick={() => setFilterDiff(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {visibleItems.length === 0 ? (
              <p className="muted">No items match this filter.</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Change</th>
                    <th>Type</th>
                    <th>Previous (Rev {diff.base_drawing.revision})</th>
                    <th>New (Rev {diff.new_drawing.revision})</th>
                    <th>Change Detail</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleItems.map((it, idx) => (
                    <tr key={idx} className={it.status !== "unchanged" ? "row-flagged" : ""}>
                      <td>
                        <span className={`badge ${it.status}`}>{it.status}</span>
                      </td>
                      <td>{(it.current || it.previous)?.dim_type || "—"}</td>
                      <td>
                        {it.previous ? (
                          <div>
                            <strong>#{it.previous.item_no}: {it.previous.nominal_text}</strong>
                            <div className="muted" style={{ fontSize: ".76rem" }}>
                              {it.previous.min_limit !== null && it.previous.max_limit !== null
                                ? `Limits: ${it.previous.min_limit} – ${it.previous.max_limit} ${it.previous.unit}`
                                : it.previous.tol_source}
                            </div>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        {it.current ? (
                          <div>
                            <strong>#{it.current.item_no}: {it.current.nominal_text}</strong>
                            <div className="muted" style={{ fontSize: ".76rem" }}>
                              {it.current.min_limit !== null && it.current.max_limit !== null
                                ? `Limits: ${it.current.min_limit} – ${it.current.max_limit} ${it.current.unit}`
                                : it.current.tol_source}
                            </div>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="muted" style={{ fontSize: ".82rem" }}>
                        {it.reasons.length > 0 ? it.reasons.join("; ") : "No change"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
    </section>
  );
}
