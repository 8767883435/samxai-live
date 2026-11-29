import { useEffect, useState } from "react";
import { api, download } from "../api.js";

const STATUS_OPTIONS = [
  ["", "All statuses"],
  ["uploaded", "Uploaded"],
  ["pending_verification", "Pending verification"],
  ["verified", "Verified"],
  ["ballooned", "Ballooned"],
  ["completed", "Completed"],
];

export default function DrawingLibrary({
  user,
  activeDrawing,
  onOpenDrawing,
  onExtractDrawing,
  onBalloonDrawing,
  onCompareDrawing,
  onNewRevision,
  onNewDrawing,
}) {
  const [rows, setRows] = useState([]);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [historyFor, setHistoryFor] = useState(null);
  const [revisions, setRevisions] = useState([]);
  const [revLoading, setRevLoading] = useState(false);

  async function load() {
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams();
      if (q.trim()) params.set("q", q.trim());
      if (status) params.set("status", status);
      const query = params.toString();
      const data = await api(`/drawings${query ? `?${query}` : ""}`);
      setRows(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, [status]);

  async function openHistory(d) {
    setHistoryFor(d);
    setRevLoading(true);
    setError("");
    try {
      const chain = await api(`/drawings/${d.id}/revisions`);
      setRevisions(chain);
    } catch (e) {
      setError(e.message);
    } finally {
      setRevLoading(false);
    }
  }

  async function handleDelete(d) {
    if (!window.confirm(`Delete drawing "${d.drawing_no || d.original_filename}" (Rev ${d.revision})? This cannot be undone.`)) {
      return;
    }
    setError("");
    try {
      await api(`/drawings/${d.id}`, { method: "DELETE" });
      if (historyFor?.id === d.id) setHistoryFor(null);
      await load();
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <section>
      <div className="page-head">
        <h1>Drawing Library</h1>
        <button className="primary" onClick={onNewDrawing}>
          + New Drawing
        </button>
      </div>

      <form
        className="sheet pad filter-bar"
        onSubmit={(e) => {
          e.preventDefault();
          load();
        }}
      >
        <label>
          Search drawings
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Drawing no., part no., part name, customer, material, filename…"
          />
        </label>
        <label>
          Status
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            {STATUS_OPTIONS.map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <div className="btn-row" style={{ marginTop: 0 }}>
          <button type="submit" className="secondary">
            Search
          </button>
          {(q || status) && (
            <button
              type="button"
              className="link"
              onClick={() => {
                setQ("");
                setStatus("");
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

      <div className="sheet pad">
        {loading ? (
          <p className="muted">Loading drawings…</p>
        ) : rows.length === 0 ? (
          <p className="muted">
            No drawings found.{" "}
            <button className="link" onClick={onNewDrawing}>
              Upload a drawing
            </button>{" "}
            to get started.
          </p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Drawing No.</th>
                <th>Rev</th>
                <th>Part No. / Name</th>
                <th>Customer</th>
                <th>Dims</th>
                <th>Status</th>
                <th>Uploaded</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <tr key={d.id} className={activeDrawing?.id === d.id ? "row-on" : ""}>
                  <td>
                    <strong>{d.drawing_no || "—"}</strong>
                    <div className="muted" style={{ fontSize: ".78rem" }}>
                      {d.original_filename}
                    </div>
                  </td>
                  <td>
                    {d.revision || "0"}
                    {d.revision_approved && (
                      <div className="ok" style={{ fontSize: ".72rem" }}>
                        Rev Approved
                      </div>
                    )}
                  </td>
                  <td>
                    {d.part_no || "—"}
                    {d.part_name && <div className="muted" style={{ fontSize: ".78rem" }}>{d.part_name}</div>}
                  </td>
                  <td>{d.customer || "—"}</td>
                  <td className="num">
                    {d.dimension_count > 0 ? (
                      <span>
                        {d.dimension_count}
                        {d.unverified_count > 0 && (
                          <div className="warn" style={{ fontSize: ".74rem" }}>
                            {d.unverified_count} unverified
                          </div>
                        )}
                      </span>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td>
                    <span className={`badge ${d.status}`}>{d.status.replace(/_/g, " ")}</span>
                  </td>
                  <td>
                    {new Date(d.created_at + "Z").toLocaleDateString()}
                    <div className="muted" style={{ fontSize: ".78rem" }}>
                      {d.created_by_name}
                    </div>
                  </td>
                  <td className="acts">
                    <button className="link" onClick={() => onOpenDrawing(d)}>
                      Open
                    </button>
                    <button className="link" onClick={() => onExtractDrawing(d)}>
                      Extract AI
                    </button>
                    <button className="link" onClick={() => onBalloonDrawing(d)}>
                      Balloon Window
                    </button>
                    <button className="link" onClick={() => openHistory(d)}>
                      Revisions
                    </button>
                    <button className="link" onClick={() => onNewRevision(d)}>
                      + Rev
                    </button>
                    <button
                      className="link"
                      onClick={() => download(`/drawings/${d.id}/file?download=true`, d.original_filename || "drawing")}
                    >
                      Download
                    </button>
                    {user.role === "admin" && (
                      <button className="link danger" onClick={() => handleDelete(d)}>
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {historyFor && (
        <div className="sheet pad">
          <div className="page-head" style={{ marginBottom: ".5rem" }}>
            <h2 style={{ margin: 0 }}>
              Revision History: {historyFor.drawing_no || historyFor.original_filename}
            </h2>
            <div className="btn-row" style={{ marginTop: 0 }}>
              {revisions.length >= 2 && (
                <button className="primary" onClick={() => onCompareDrawing(historyFor)}>
                  Compare Revisions
                </button>
              )}
              <button className="secondary" onClick={() => onNewRevision(historyFor)}>
                + Upload New Revision
              </button>
              <button className="link" onClick={() => setHistoryFor(null)}>
                Close
              </button>
            </div>
          </div>

          {revLoading ? (
            <p className="muted">Loading revision chain…</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Revision</th>
                  <th>File</th>
                  <th>Material / Tolerance</th>
                  <th>Status</th>
                  <th>Approval</th>
                  <th>Date</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {revisions.map((r) => (
                  <tr key={r.id} className={r.id === historyFor.id ? "row-on" : ""}>
                    <td>
                      <strong>Rev {r.revision || "0"}</strong>
                    </td>
                    <td>{r.original_filename}</td>
                    <td>
                      {r.material || "—"} · {r.general_tolerance || "—"}
                    </td>
                    <td>
                      <span className={`badge ${r.status}`}>{r.status.replace(/_/g, " ")}</span>
                    </td>
                    <td>
                      {r.revision_approved ? (
                        <span className="ok">Approved ({r.revision_approved_by_name})</span>
                      ) : (
                        <span className="muted">Not approved</span>
                      )}
                    </td>
                    <td>{new Date(r.created_at + "Z").toLocaleString()}</td>
                    <td className="acts">
                      <button className="link" onClick={() => onOpenDrawing(r)}>
                        Open in Viewer
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </section>
  );
}
