import { useEffect, useRef, useState } from "react";
import { api, download } from "../api.js";

export default function Reports({ activeDrawing, onSelectDrawing, onOpenLibrary }) {
  const [drawings, setDrawings] = useState([]);
  const templateInput = useRef(null);
  const [busyKey, setBusyKey] = useState("");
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

  async function handleTemplateUpload(file) {
    if (!file || !activeDrawing) return;
    setBusyKey("tpl");
    setError("");
    setMsg("");
    try {
      const fd = new FormData();
      fd.append("file", file);
      await api(`/drawings/${activeDrawing.id}/inspection-template`, { method: "POST", formData: fd });
      const updated = await api(`/drawings/${activeDrawing.id}`);
      onSelectDrawing(updated);
      setMsg(`Uploaded custom Excel format: ${file.name}.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyKey("");
    }
  }

  async function runDownload(key, endpoint, filename) {
    setBusyKey(key);
    setError("");
    setMsg("");
    try {
      await download(endpoint, filename);
      setMsg(`Downloaded ${filename}.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyKey("");
    }
  }

  const slug = (activeDrawing?.drawing_no || "drawing").replace(/[^A-Za-z0-9_.-]+/g, "_");
  const rev = (activeDrawing?.revision || "0").replace(/[^A-Za-z0-9_.-]+/g, "_");
  const planFilename = activeDrawing?.template_filename
    ? `${activeDrawing.template_filename.replace(/\.xlsx$/i, "")}_Filled.xlsx`
    : `${slug}_Rev${rev}_InspectionPlan.xlsx`;

  const exportsList = activeDrawing
    ? [
        {
          key: "ballooned-pdf",
          title: "1. Ballooned Drawing PDF",
          desc: "Exports every page of the engineering drawing with colored dimension boxes, leader lines, and hollow border-only numbered circles (1..N).",
          btn: "Download Ballooned PDF",
          endpoint: `/drawings/${activeDrawing.id}/reports/ballooned-pdf`,
          filename: `${slug}_Rev${rev}_Ballooned.pdf`,
        },
        {
          key: "dimensions-excel",
          title: "2. Dimension & Tolerance Excel (.xlsx)",
          desc: "Exports all ballooned dimensions, quantities, symbol-based dimension types, tolerance sources, and Min/Max limits.",
          btn: "Download Dimension Excel",
          endpoint: `/drawings/${activeDrawing.id}/reports/dimensions-excel`,
          filename: `${slug}_Rev${rev}_Dimensions.xlsx`,
        },
        {
          key: "plan-excel",
          title: "3. Inspection Plan Excel (.xlsx — Your Uploaded Format)",
          desc: activeDrawing.template_filename
            ? `Scans your uploaded template (${activeDrawing.template_filename}) and fills all matched headings & inspection plan rows directly into it.`
            : "Upload your own .xlsx template above to fill your exact format, or export the built-in formatted inspection plan workbook.",
          btn: activeDrawing.template_filename ? "Export Filled Template (.xlsx)" : "Download Inspection Plan Excel",
          endpoint: `/drawings/${activeDrawing.id}/reports/inspection-plan-excel`,
          filename: planFilename,
        },
        {
          key: "final-pdf",
          title: "4. Final Quality Inspection Report PDF",
          desc: "Generates a formal QA sign-off report with title-block header, overall OK/NG disposition summary, full measured table, and inspector/QA Lead signature block.",
          btn: "Download Final Report PDF",
          endpoint: `/drawings/${activeDrawing.id}/reports/final-report-pdf`,
          filename: `${slug}_Rev${rev}_FinalInspectionReport.pdf`,
        },
      ]
    : [];

  return (
    <section>
      <div className="page-head">
        <h1>Reports & Exports</h1>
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
              <button type="button" className="secondary" disabled={busyKey === "tpl"} onClick={() => templateInput.current?.click()}>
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
            </>
          )}
          <button type="button" className="secondary" onClick={onOpenLibrary}>
            Drawing Library
          </button>
        </div>
      </div>

      {!activeDrawing ? (
        <div className="sheet pad">
          <p className="muted">Select or upload a drawing to export PDF and Excel reports.</p>
        </div>
      ) : (
        <>
          <div className="stat-strip">
            <span>
              Drawing: <strong>{activeDrawing.drawing_no || activeDrawing.original_filename}</strong>
            </span>
            <span>
              Revision: <strong>{activeDrawing.revision || "0"}</strong>
            </span>
            <span>
              Custom Excel Template: <strong>{activeDrawing.template_filename || "None (Built-in format)"}</strong>
            </span>
            <span>
              Balloons: <strong>{activeDrawing.dimension_count}</strong>
            </span>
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

          <div className="report-cards">
            {exportsList.map((item) => (
              <div key={item.key} className="report-card">
                <div>
                  <h2>{item.title}</h2>
                  <p className="muted" style={{ margin: 0, fontSize: ".88rem" }}>
                    {item.desc}
                  </p>
                </div>
                <div>
                  <button
                    type="button"
                    className="primary"
                    disabled={busyKey === item.key}
                    onClick={() => runDownload(item.key, item.endpoint, item.filename)}
                  >
                    {busyKey === item.key ? "Generating…" : item.btn}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
