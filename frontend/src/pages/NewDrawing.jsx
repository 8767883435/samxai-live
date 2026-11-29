import { useEffect, useRef, useState } from "react";
import { api, download, fetchBlobUrl } from "../api.js";

const EMPTY_FORM = {
  drawing_no: "",
  part_no: "",
  part_name: "",
  revision: "0",
  customer: "",
  material: "",
  thickness: "",
  general_tolerance: "ISO 2768-mK",
  notes: "",
};

function guessFromName(filename) {
  const stem = filename.replace(/\.[^.]+$/, "").trim();
  const m = stem.match(/(?:[_\-\s](?:rev|r)[_\-\s.]*)([A-Za-z0-9]+)$/i);
  if (m) {
    return { drawing_no: stem.slice(0, m.index).trim(), revision: m[1].toUpperCase() };
  }
  return { drawing_no: stem, revision: "0" };
}

export default function NewDrawing({
  activeDrawing,
  revisionParent,
  onClearRevisionParent,
  onSaved,
  onOpenLibrary,
  onOpenExtraction,
  onOpenBalloonWindow,
}) {
  const fileInput = useRef(null);
  const [selectedFile, setSelectedFile] = useState(null);
  const [localPreviewUrl, setLocalPreviewUrl] = useState("");
  const [serverPreviewUrl, setServerPreviewUrl] = useState("");
  const [dragOver, setDragOver] = useState(false);

  const [form, setForm] = useState(EMPTY_FORM);
  const [status, setStatus] = useState("uploaded");
  const [page, setPage] = useState(1);

  const [zoom, setZoom] = useState(1);
  const [rotation, setRotation] = useState(0);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [dragging, setDragging] = useState(false);
  const dragOrigin = useRef({ x: 0, y: 0 });

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  const isEditingExisting = Boolean(activeDrawing && !selectedFile && !revisionParent);
  const isLocalPdf = Boolean(selectedFile && selectedFile.name.toLowerCase().endsWith(".pdf"));

  useEffect(() => {
    setError("");
    setMsg("");
    setPage(1);
    resetView();

    if (revisionParent) {
      setSelectedFile(null);
      setLocalPreviewUrl("");
      setForm({
        drawing_no: revisionParent.drawing_no || "",
        part_no: revisionParent.part_no || "",
        part_name: revisionParent.part_name || "",
        revision: "",
        customer: revisionParent.customer || "",
        material: revisionParent.material || "",
        thickness: revisionParent.thickness || "",
        general_tolerance: revisionParent.general_tolerance || "ISO 2768-mK",
        notes: "",
      });
      setStatus("uploaded");
      return;
    }

    if (activeDrawing) {
      setSelectedFile(null);
      setLocalPreviewUrl("");
      setForm({
        drawing_no: activeDrawing.drawing_no || "",
        part_no: activeDrawing.part_no || "",
        part_name: activeDrawing.part_name || "",
        revision: activeDrawing.revision || "0",
        customer: activeDrawing.customer || "",
        material: activeDrawing.material || "",
        thickness: activeDrawing.thickness || "",
        general_tolerance: activeDrawing.general_tolerance || "",
        notes: activeDrawing.notes || "",
      });
      setStatus(activeDrawing.status || "uploaded");
    } else {
      setForm(EMPTY_FORM);
      setStatus("uploaded");
    }
  }, [activeDrawing, revisionParent]);

  useEffect(() => {
    let revoked = false;
    let urlToClean = "";
    if (!activeDrawing || selectedFile || revisionParent) {
      setServerPreviewUrl("");
      return;
    }
    fetchBlobUrl(`/drawings/${activeDrawing.id}/preview?page=${page}`)
      .then((url) => {
        if (revoked) {
          URL.revokeObjectURL(url);
        } else {
          urlToClean = url;
          setServerPreviewUrl(url);
        }
      })
      .catch((e) => setError(e.message));

    return () => {
      revoked = true;
      if (urlToClean) URL.revokeObjectURL(urlToClean);
    };
  }, [activeDrawing, page, selectedFile, revisionParent]);

  useEffect(() => {
    return () => {
      if (localPreviewUrl) URL.revokeObjectURL(localPreviewUrl);
    };
  }, [localPreviewUrl]);

  function resetView() {
    setZoom(1);
    setRotation(0);
    setPan({ x: 0, y: 0 });
  }

  function pickFile(file) {
    if (!file) return;
    const ext = file.name.split(".").pop()?.toLowerCase() || "";
    if (!["pdf", "jpg", "jpeg", "png", "tif", "tiff"].includes(ext)) {
      setError("Unsupported file type. Choose PDF, JPG, PNG, or TIFF.");
      return;
    }
    setError("");
    setMsg("");
    if (localPreviewUrl) URL.revokeObjectURL(localPreviewUrl);
    setSelectedFile(file);

    if (["tif", "tiff"].includes(ext)) {
      setLocalPreviewUrl("");
    } else {
      setLocalPreviewUrl(URL.createObjectURL(file));
    }

    const guessed = guessFromName(file.name);
    setForm((prev) => ({
      ...prev,
      drawing_no: prev.drawing_no || guessed.drawing_no,
      revision: revisionParent ? prev.revision : (prev.revision === "0" ? guessed.revision : prev.revision),
    }));
    resetView();
  }

  function startNewBlank() {
    setSelectedFile(null);
    setLocalPreviewUrl("");
    onClearRevisionParent?.();
    onSaved(null);
    setForm(EMPTY_FORM);
    setStatus("uploaded");
    setMsg("");
    setError("");
    resetView();
  }

  async function handleSave(e, markVerified = false) {
    e?.preventDefault();
    setError("");
    setMsg("");
    setBusy(true);
    try {
      if (isEditingExisting) {
        const nextStatus = markVerified ? "verified" : status;
        const updated = await api(`/drawings/${activeDrawing.id}`, {
          method: "PATCH",
          body: { ...form, status: nextStatus },
        });
        setStatus(updated.status);
        onSaved(updated);
        setMsg(markVerified ? "Title-block metadata confirmed and marked Verified." : "Drawing details saved.");
      } else {
        if (!selectedFile) {
          throw new Error("Select a drawing file (PDF, JPG, PNG, or TIFF) first.");
        }
        const fd = new FormData();
        fd.append("file", selectedFile);
        Object.entries(form).forEach(([k, v]) => fd.append(k, v ?? ""));
        if (revisionParent) {
          fd.append("revision_of_id", String(revisionParent.id));
        }
        let created = await api("/drawings/upload", { method: "POST", formData: fd });
        if (markVerified) {
          created = await api(`/drawings/${created.id}`, {
            method: "PATCH",
            body: { status: "verified" },
          });
        }
        setSelectedFile(null);
        setLocalPreviewUrl("");
        onClearRevisionParent?.();
        onSaved(created);
        setStatus(created.status);
        setMsg("Drawing uploaded. Opening ballooning & export window…");
        onOpenBalloonWindow?.(created, { autoExtract: true });
        try {
          window.open(`${window.location.origin}/#balloon-studio/${created.id}`, "_blank");
        } catch (_e) {}
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function onWheel(e) {
    if (isLocalPdf || (!localPreviewUrl && !serverPreviewUrl)) return;
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.15 : -0.15;
    setZoom((z) => Math.min(5, Math.max(0.25, +(z + delta).toFixed(2))));
  }

  function onMouseDown(e) {
    if (isLocalPdf || (!localPreviewUrl && !serverPreviewUrl)) return;
    setDragging(true);
    dragOrigin.current = { x: e.clientX - pan.x, y: e.clientY - pan.y };
  }

  function onMouseMove(e) {
    if (!dragging) return;
    setPan({ x: e.clientX - dragOrigin.current.x, y: e.clientY - dragOrigin.current.y });
  }

  function onMouseUp() {
    setDragging(false);
  }

  const previewUrl = selectedFile ? localPreviewUrl : serverPreviewUrl;
  const totalPages = activeDrawing?.page_count || 1;

  return (
    <section>
      <div className="page-head">
        <h1>
          {revisionParent
            ? `Upload Revision of ${revisionParent.drawing_no || revisionParent.original_filename}`
            : isEditingExisting
            ? `Drawing: ${activeDrawing.drawing_no || activeDrawing.original_filename}`
            : "New Drawing"}
        </h1>
        <div className="btn-row" style={{ marginTop: 0 }}>
          {isEditingExisting && (
            <>
              <button type="button" className="primary" onClick={() => onOpenBalloonWindow?.(activeDrawing)}>
                Open Balloon & Export Window
              </button>
              <button type="button" className="secondary" onClick={() => onOpenExtraction(activeDrawing)}>
                Extract Dimensions Table
              </button>
            </>
          )}
          {(isEditingExisting || revisionParent || selectedFile) && (
            <button type="button" className="secondary" onClick={startNewBlank}>
              + Upload Another
            </button>
          )}
          <button type="button" className="secondary" onClick={onOpenLibrary}>
            Drawing Library
          </button>
        </div>
      </div>

      {revisionParent && (
        <div className="rev-banner">
          <span>
            Creating a new revision linked to <strong>{revisionParent.drawing_no}</strong> (current Rev{" "}
            <strong>{revisionParent.revision || "0"}</strong>). Enter the new revision code below.
          </span>
          <button type="button" className="link" onClick={onClearRevisionParent}>
            Cancel revision link
          </button>
        </div>
      )}

      <div className="workspace">
        <div className="sheet viewer-card">
          <div className="viewer-bar">
            <div className="viewer-group">
              {!isLocalPdf && (
                <>
                  <button type="button" className="tool-btn" onClick={() => setZoom((z) => Math.max(0.25, +(z - 0.25).toFixed(2)))} disabled={!previewUrl}>
                    −
                  </button>
                  <span className="zoom-readout">{Math.round(zoom * 100)}%</span>
                  <button type="button" className="tool-btn" onClick={() => setZoom((z) => Math.min(5, +(z + 0.25).toFixed(2)))} disabled={!previewUrl}>
                    +
                  </button>
                  <button type="button" className="tool-btn" onClick={() => setRotation((r) => (r + 90) % 360)} disabled={!previewUrl}>
                    Rotate 90°
                  </button>
                  <button type="button" className="tool-btn" onClick={resetView} disabled={!previewUrl}>
                    Fit / Reset
                  </button>
                </>
              )}
              {isLocalPdf && <span className="muted" style={{ fontSize: ".82rem" }}>PDF Document Preview</span>}
            </div>

            <div className="viewer-group">
              {isEditingExisting && totalPages > 1 && (
                <>
                  <button type="button" className="tool-btn" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                    Prev
                  </button>
                  <span className="zoom-readout">
                    {page}/{totalPages}
                  </span>
                  <button type="button" className="tool-btn" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>
                    Next
                  </button>
                </>
              )}
              {isEditingExisting && (
                <button
                  type="button"
                  className="tool-btn"
                  onClick={() => download(`/drawings/${activeDrawing.id}/file?download=true`, activeDrawing.original_filename || "drawing")}
                >
                  Download Original
                </button>
              )}
            </div>
          </div>

          <div
            className={`viewer-stage ${!isLocalPdf && previewUrl ? (dragging ? "panning" : "can-pan") : ""}`}
            onWheel={onWheel}
            onMouseDown={onMouseDown}
            onMouseMove={onMouseMove}
            onMouseUp={onMouseUp}
            onMouseLeave={onMouseUp}
          >
            {previewUrl ? (
              isLocalPdf ? (
                <iframe src={previewUrl} title="Engineering Drawing PDF" />
              ) : (
                <img
                  src={previewUrl}
                  alt="Engineering drawing"
                  style={{
                    maxWidth: zoom === 1 ? "96%" : "none",
                    maxHeight: zoom === 1 ? "96%" : "none",
                    transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom}) rotate(${rotation}deg)`,
                  }}
                />
              )
            ) : selectedFile ? (
              <div className="viewer-empty">
                <strong>{selectedFile.name}</strong>
                <p>Uploaded drawing opens automatically in a ballooning & export window.</p>
              </div>
            ) : (
              <div className="viewer-empty">
                <strong>No drawing loaded</strong>
                <p>Upload a PDF, JPG, PNG, or TIFF engineering drawing on the right—it will open in a dedicated ballooning & export window.</p>
              </div>
            )}
          </div>
        </div>

        <form className="sheet pad" onSubmit={(e) => handleSave(e, false)}>
          <h2>{isEditingExisting ? "Title-Block Metadata" : "1. Select Drawing File"}</h2>

          {!isEditingExisting && (
            <div
              className={`dropzone ${dragOver ? "drag" : ""}`}
              onClick={() => fileInput.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                pickFile(e.dataTransfer.files?.[0]);
              }}
            >
              <input
                ref={fileInput}
                type="file"
                accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff"
                style={{ display: "none" }}
                onChange={(e) => pickFile(e.target.files?.[0])}
              />
              <strong>{selectedFile ? selectedFile.name : "Click or drag & drop drawing file here"}</strong>
              <span className="muted" style={{ fontSize: ".82rem" }}>
                Supports PDF, JPG, PNG, TIFF (up to 50 MB)
              </span>
            </div>
          )}

          {isEditingExisting && (
            <p className="muted" style={{ fontSize: ".84rem", marginTop: 0 }}>
              File: <strong>{activeDrawing.original_filename}</strong> ({Math.max(1, Math.round(activeDrawing.file_size_bytes / 1024))} KB, {activeDrawing.page_count} page{activeDrawing.page_count > 1 ? "s" : ""}) · Status:{" "}
              <span className={`badge ${activeDrawing.status}`}>{activeDrawing.status.replace(/_/g, " ")}</span>
            </p>
          )}

          <h2 style={{ marginTop: "1rem" }}>{isEditingExisting ? "Confirm Title Block" : "2. Confirm Title-Block Details"}</h2>

          <div className="form-grid2">
            <label>
              Drawing Number *
              <input
                value={form.drawing_no}
                onChange={(e) => setForm({ ...form, drawing_no: e.target.value })}
                placeholder="e.g. D0145710"
                required
              />
            </label>
            <label>
              Revision *
              <input
                value={form.revision}
                onChange={(e) => setForm({ ...form, revision: e.target.value })}
                placeholder="e.g. 0, A, B"
                required
              />
            </label>
            <label>
              Part Number
              <input
                value={form.part_no}
                onChange={(e) => setForm({ ...form, part_no: e.target.value })}
                placeholder="e.g. PRT-402"
              />
            </label>
            <label>
              Part Name
              <input
                value={form.part_name}
                onChange={(e) => setForm({ ...form, part_name: e.target.value })}
                placeholder="e.g. Mounting Bracket"
              />
            </label>
            <label>
              Customer
              <input
                value={form.customer}
                onChange={(e) => setForm({ ...form, customer: e.target.value })}
                placeholder="e.g. GE Energy Power"
              />
            </label>
            <label>
              Material
              <input
                value={form.material}
                onChange={(e) => setForm({ ...form, material: e.target.value })}
                placeholder="e.g. SS 304 / EN8"
              />
            </label>
            <label>
              Thickness / Stock
              <input
                value={form.thickness}
                onChange={(e) => setForm({ ...form, thickness: e.target.value })}
                placeholder="e.g. 3.0 mm"
              />
            </label>
            <label>
              General Tolerance
              <input
                value={form.general_tolerance}
                onChange={(e) => setForm({ ...form, general_tolerance: e.target.value })}
                placeholder="e.g. ISO 2768-mK"
              />
            </label>
          </div>

          <label>
            Drawing Notes / Special Instructions
            <textarea
              value={form.notes}
              onChange={(e) => setForm({ ...form, notes: e.target.value })}
              placeholder="Title block notes, finish requirements, heat treatment, etc."
            />
          </label>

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

          <div className="btn-row">
            <button type="submit" className="secondary" disabled={busy}>
              {busy ? "Saving…" : isEditingExisting ? "Save Changes" : "Upload & Open Balloon Window"}
            </button>
            <button type="button" className="primary" disabled={busy} onClick={(e) => handleSave(e, true)}>
              {busy ? "Saving…" : isEditingExisting ? "Confirm & Mark Verified" : "Upload Verified & Open Balloon Window"}
            </button>
          </div>
        </form>
      </div>
    </section>
  );
}
