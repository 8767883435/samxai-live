import { useEffect, useRef, useState } from "react";
import { api, download, fetchBlobUrl } from "../api.js";

const DIM_TYPE_LABELS = {
  linear: "Linear",
  diameter: "Diameter (Ã˜)",
  radius: "Radius (R)",
  angle: "Angle (Â°)",
  thread: "Thread",
  chamfer: "Chamfer",
  gdt: "GD&T",
  surface_finish: "Surface Finish",
  note: "Note",
};

const PREFS_KEY = "qlens_studio_prefs_v7";

function loadLocalPrefs() {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (raw) return JSON.parse(raw);
  } catch {}
  return {
    theme: "dark_navy",
    balloonFillMode: "border_only", // "border_only" | "filled"
    borderColor: "#dc2626",
    verifiedColor: "#10b981",
    borderIntensity: 1.0, // 0.3 to 1.0
    borderWidth: 2,
    balloonSize: 22,
    showDimBorder: true,
    connectorType: "line", // "line" | "arrow"
    lineThickness: 1.4,
    lineOpacity: 0.85,
    zoomStep: 0.08,
    tabScale: 1.0, // 0.85 (Compact) | 1.0 (Standard) | 1.15 (Large)
  };
}

function formatTolText(d) {
  if (d.upper_tol !== null && d.upper_tol !== undefined && d.lower_tol !== null && d.lower_tol !== undefined) {
    return `+${d.upper_tol} / ${d.lower_tol}`;
  }
  return d.tol_source || "â€”";
}

// Compute exact connector endpoints touching the dimension box border and the outer edge of the balloon circle (never overlapping!)
function computeBoundaryConnector(d, balloonSizePx, canvasWidthPx, canvasHeightPx) {
  if (d.bbox_x === null || d.bbox_y === null || d.balloon_x === null || d.balloon_y === null) {
    return null;
  }
  const bx = d.balloon_x * 100;
  const by = d.balloon_y * 100;

  const rx0 = d.bbox_x * 100;
  const ry0 = d.bbox_y * 100;
  const rw = (d.bbox_w || 0.03) * 100;
  const rh = (d.bbox_h || 0.02) * 100;
  const rx1 = rx0 + rw;
  const ry1 = ry0 + rh;

  // Closest point on the dimension bounding box border to the balloon center
  const touchX = Math.max(rx0, Math.min(rx1, bx));
  const touchY = Math.max(ry0, Math.min(ry1, by));

  // Vector from balloon center to dimension border touch point in pixel space
  const cw = Math.max(1, canvasWidthPx || 1000);
  const ch = Math.max(1, canvasHeightPx || 700);
  const dxPx = ((touchX - bx) / 100) * cw;
  const dyPx = ((touchY - by) / 100) * ch;
  const distPx = Math.hypot(dxPx, dyPx);
  const radiusPx = (balloonSizePx || 28) / 2 + 1.5;

  if (distPx <= radiusPx + 1) {
    return { x1: bx, y1: by, x2: touchX, y2: touchY };
  }

  // Start line right at the outer border of the balloon circle so it never overlaps the number
  const startX = bx + ((dxPx / distPx) * radiusPx * 100) / cw;
  const startY = by + ((dyPx / distPx) * radiusPx * 100) / ch;

  return { x1: startX, y1: startY, x2: touchX, y2: touchY };
}

export default function BalloonWorkspace({
  activeDrawing,
  onSelectDrawing,
  onOpenLibrary,
  isPopupWindow = false,
  autoExtractOnOpen = false,
  onClosePopup,
}) {
  const [drawings, setDrawings] = useState([]);
  const [dims, setDims] = useState([]);
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewReloadKey, setPreviewReloadKey] = useState(0);
  const [page, setPage] = useState(1);

  const [selectedId, setSelectedId] = useState(null);
  // Modes: "pan" | "place_balloon" | "crop_ocr" | "magic_view" | "title_block" | "rearrange"
  const [interactionMode, setInteractionMode] = useState("pan");
  const [ocrPaused, setOcrPaused] = useState(false);

  const [activeDrawer, setActiveDrawer] = useState(null); // null | "tolerance" | "settings"
  const [watchListOpen, setWatchListOpen] = useState(false);
  const [watchListLocked, setWatchListLocked] = useState(false);

  const [chatOpen, setChatOpen] = useState(false);
  const [chatInput, setChatInput] = useState("");
  const [chatMessages, setChatMessages] = useState([
    {
      role: "bot",
      text: "Hi! Use 'âœ‹ Drag PDF' with left-click to move the sheet around, 'Select OCR' or 'âœ¨ Magic View OCR' to capture single or multiple dimensions, click any dimension/balloon to open its draggable editor tab, or click 'ðŸ· Title Block' to auto-capture Part Name, Part No, Revision & Material.",
    },
  ]);

  const [prefs, setPrefs] = useState(loadLocalPrefs);
  const [rearrangeOrder, setRearrangeOrder] = useState([]);

  const [zoom, setZoom] = useState(1.0);
  const wheelLockRef = useRef(false);

  // Left-mouse PDF Panning state
  const stageRef = useRef(null);
  const [panOffset, setPanOffset] = useState({ x: 0, y: 0 });
  const panDragRef = useRef(null);

  // Draggable floating taskbar state
  const [barPos, setBarPos] = useState({ x: 14, y: 14 });
  const barDragRef = useRef(null);

  // Draggable Selected Dimension OCR Editor Tab state
  const [inspPos, setInspPos] = useState({ x: 16, y: window.innerHeight ? Math.max(90, window.innerHeight - 310) : 420 });
  const inspDragRef = useRef(null);

  // Draggable OCR Watch List Tab state
  const [watchPos, setWatchPos] = useState({ x: window.innerWidth ? Math.max(20, window.innerWidth - 360) : 820, y: 74 });
  const watchDragRef = useRef(null);

  const canvasRef = useRef(null);
  const [canvasDimsPx, setCanvasDimsPx] = useState({ w: 1000, h: 700 });
  const [draggingBalloonId, setDraggingBalloonId] = useState(null);
  const [resizingBoxId, setResizingBoxId] = useState(null);

  // Drag-to-crop OCR / Magic View / Title Block selection box state
  const [cropStart, setCropStart] = useState(null);
  const [cropCurrent, setCropCurrent] = useState(null);

  // Click-to-place manual balloon state
  const [pendingPoint, setPendingPoint] = useState(null);
  const [newValue, setNewValue] = useState("");
  const [newTolerance, setNewTolerance] = useState("");
  const [newNote, setNewNote] = useState("");
  const [newType, setNewType] = useState("linear");

  // Selected dimension live editor draft
  const [editDraft, setEditDraft] = useState(null);

  // Custom tolerance JPG state
  const [tolFile, setTolFile] = useState(null);
  const [tolRules, setTolRules] = useState([]);
  const [tolOcrPreview, setTolOcrPreview] = useState("");


  // Modes: "drag_balloon" | "crop_ocr" | "place_balloon"
  const [showBoxes, setShowBoxes] = useState(true);
  const [balloonSize, setBalloonSize] = useState(26);

  const templateInputRef = useRef(null);

  // Drag-to-crop OCR selection box state

  // Click-to-place balloon modal state
  const [newCallout, setNewCallout] = useState("");
  const [newQty, setNewQty] = useState(1);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  useEffect(() => {
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
    } catch {}
  }, [prefs]);

  useEffect(() => {
    api("/drawings")
      .then((list) => {
        setDrawings(list);
        if (!activeDrawing && list.length > 0) {
          onSelectDrawing?.(list[0]);
        }
      })
      .catch((e) => {
        if (!activeDrawing) setError(e.message);
      });
          onSelectDrawing(list[0]);
        }
      })
      .catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    setError("");
    setMsg("");
    setSelectedId(null);
    setEditDraft(null);
    setPendingPoint(null);
    setCropStart(null);
    setCropCurrent(null);
    setRearrangeOrder([]);
    setPanOffset({ x: 0, y: 0 });
    setPage(1);
    setZoom(1.0);
    setPendingPoint(null);
    setCropStart(null);
    setCropCurrent(null);
    setPage(1);
    setZoom(1);
    if (!activeDrawing) {
      setDims([]);
      setPreviewUrl("");
      return;
    }
    setBalloonSize(activeDrawing.balloon_size || 26);
    api(`/drawings/${activeDrawing.id}/dimensions`)
      .then((existingDims) => {
        setDims(existingDims);
        if (autoExtractOnOpen && existingDims.length === 0) {
          runExtractionInternal(activeDrawing, true);
        }
      })
      .catch((e) => setError(e.message));
  }, [activeDrawing?.id, autoExtractOnOpen]);
  }, [activeDrawing, autoExtractOnOpen]);

  useEffect(() => {
    let revoked = false;
    let cleanUrl = "";
    if (!activeDrawing) {
      setPreviewUrl("");
      return;
    }
    setPreviewUrl("");
    setError("");
    fetchBlobUrl(`/drawings/${activeDrawing.id}/preview?page=${page}&v=${previewReloadKey}`)
    fetchBlobUrl(`/drawings/${activeDrawing.id}/preview?page=${page}`)
      .then((url) => {
        if (revoked) {
          URL.revokeObjectURL(url);
        } else {
          cleanUrl = url;
          setPreviewUrl(url);
        }
      })
      .catch((e) => {
        if (!revoked) setError(e.message || "Could not load drawing sheet.");
      });
      .catch((e) => setError(e.message));
    return () => {
      revoked = true;
      if (cleanUrl) URL.revokeObjectURL(cleanUrl);
    };
  }, [activeDrawing?.id, page, previewReloadKey]);

  useEffect(() => {
    const found = dims.find((d) => d.id === selectedId);
    if (!found) {
      setEditDraft(null);
      return;
    }
    setEditDraft({
      id: found.id,
      item_no: found.item_no,
      dim_type: found.dim_type || "linear",
      nominal_text: found.nominal_text || found.raw_text || "",
      upper_tol: found.upper_tol ?? "",
      lower_tol: found.lower_tol ?? "",
      zone_or_note: found.zone_or_note || "",
      verified: Boolean(found.verified),
    });
  }, [selectedId, dims]);
  }, [activeDrawing, page]);

  async function refreshAll(targetDrawing = activeDrawing) {
    if (!targetDrawing) return;
    const [d, list] = await Promise.all([
      api(`/drawings/${targetDrawing.id}`),
      api(`/drawings/${targetDrawing.id}/dimensions`),
    ]);
    onSelectDrawing(d);
    setDims(list);
  }

  async function runExtractionInternal(targetDrawing, silentIfNoDims = false) {
    setBusy(true);
    setError("");
    try {
      const extracted = await api(`/drawings/${targetDrawing.id}/extract?replace_existing=true`, {
        method: "POST",
      });
      setDims(extracted);
      const d = await api(`/drawings/${targetDrawing.id}`);
      onSelectDrawing(d);
      if (!silentIfNoDims || extracted.length > 0) {
        setMsg(`Captured ${extracted.length} dimensions & notes with sequential balloons.`);
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleSizeChange(nextSize) {
    const sz = Number(nextSize);
    setBalloonSize(sz);
    if (!activeDrawing) return;
    try {
      const updated = await api(`/drawings/${activeDrawing.id}`, {
        method: "PATCH",
        body: { balloon_size: sz },
      });
      onSelectDrawing(updated);
    } catch (e) {
      setError(e.message);
    }
  }

  function clientToNormalized(e) {
    const el = canvasRef.current;
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    const nx = Math.min(0.99, Math.max(0.01, (e.clientX - rect.left) / rect.width));
    const ny = Math.min(0.99, Math.max(0.01, (e.clientY - rect.top) / rect.height));
    return { x: +nx.toFixed(4), y: +ny.toFixed(4) };
  }

  function onGlobalMouseMove(e) {
    if (barDragRef.current) {
      setBarPos({
        x: Math.max(8, Math.min(window.innerWidth - 220, e.clientX - barDragRef.current.x)),
        y: Math.max(8, Math.min(window.innerHeight - 60, e.clientY - barDragRef.current.y)),
      });
      return;
    }
    if (inspDragRef.current) {
      setInspPos({
        x: Math.max(8, Math.min(window.innerWidth - 260, e.clientX - inspDragRef.current.x)),
        y: Math.max(8, Math.min(window.innerHeight - 120, e.clientY - inspDragRef.current.y)),
      });
      return;
    }
    if (watchDragRef.current && !watchListLocked) {
      setWatchPos({
        x: Math.max(8, Math.min(window.innerWidth - 260, e.clientX - watchDragRef.current.x)),
        y: Math.max(8, Math.min(window.innerHeight - 120, e.clientY - watchDragRef.current.y)),
      });
      return;
    }
    if (panDragRef.current) {
      setPanOffset({
        x: e.clientX - panDragRef.current.x,
        y: e.clientY - panDragRef.current.y,
      });
      return;
    }
    if (resizingBoxId) {
      const pt = clientToNormalized(e);
      if (!pt) return;
      setDims((prev) =>
        prev.map((d) => {
          if (d.id !== resizingBoxId) return d;
          const x0 = d.bbox_x ?? pt.x;
          const y0 = d.bbox_y ?? pt.y;
          return {
            ...d,
            bbox_x: Math.min(x0, pt.x),
            bbox_y: Math.min(y0, pt.y),
            bbox_w: Math.max(0.015, Math.abs(pt.x - x0)),
            bbox_h: Math.max(0.012, Math.abs(pt.y - y0)),
          };
        })
      );
      return;
    }
  function onBalloonMouseDown(e, dim) {
    if (interactionMode === "crop_ocr") return;
    e.stopPropagation();
    e.preventDefault();
    setSelectedId(dim.id);
    setDraggingBalloonId(dim.id);
  }

  function onCanvasMouseDown(e) {
    if (!activeDrawing) return;
    const pt = clientToNormalized(e);
    if (!pt) return;

    if (interactionMode === "crop_ocr") {
      e.preventDefault();
      setCropStart(pt);
      setCropCurrent(pt);
      return;
    }

    if (interactionMode === "place_balloon") {
      setPendingPoint(pt);
      setNewCallout("");
      setNewQty(1);
    }
  }

  function onStageMouseMove(e) {
    if (draggingBalloonId) {
      const pt = clientToNormalized(e);
      if (!pt) return;
      setDims((prev) =>
        prev.map((d) => (d.id === draggingBalloonId ? { ...d, balloon_x: pt.x, balloon_y: pt.y } : d))
      );
      return;
    }

    if (cropStart) {
      const pt = clientToNormalized(e);
      if (pt) setCropCurrent(pt);
    }
  }

  async function onGlobalMouseUp() {
    barDragRef.current = null;
    inspDragRef.current = null;
    watchDragRef.current = null;
    panDragRef.current = null;

    if (resizingBoxId && activeDrawing) {
      const boxItem = dims.find((d) => d.id === resizingBoxId);
      setResizingBoxId(null);
      if (boxItem && boxItem.bbox_x !== null && boxItem.bbox_y !== null) {
        setBusy(true);
        try {
          await api(`/drawings/${activeDrawing.id}/dimensions/${boxItem.id}/reocr-box`, {
            method: "POST",
            body: {
              page_no: page,
              bbox_x: boxItem.bbox_x,
              bbox_y: boxItem.bbox_y,
              bbox_w: boxItem.bbox_w || 0.03,
              bbox_h: boxItem.bbox_h || 0.02,
              rotation: 0,
            },
          });
          await refreshAll();
          setMsg(`Re-captured OCR for Balloon #${boxItem.item_no} after border adjustment.`);
        } catch (err) {
          setError(err.message);
        } finally {
          setBusy(false);
        }
      }
      return;
    }

  async function onStageMouseUp() {
    if (draggingBalloonId && activeDrawing) {
      const moved = dims.find((d) => d.id === draggingBalloonId);
      setDraggingBalloonId(null);
      if (moved) {
        try {
          await api(`/drawings/${activeDrawing.id}/dimensions/${moved.id}`, {
            method: "PATCH",
            body: { balloon_x: moved.balloon_x, balloon_y: moved.balloon_y },
          });
        } catch (e) {
          setError(e.message);
        }
      }
      return;
    }

    if (cropStart && cropCurrent && activeDrawing) {
      const x0 = Math.min(cropStart.x, cropCurrent.x);
      const y0 = Math.min(cropStart.y, cropCurrent.y);
      const w = Math.abs(cropCurrent.x - cropStart.x);
      const h = Math.abs(cropCurrent.y - cropStart.y);
      const modeUsed = interactionMode;
      setCropStart(null);
      setCropCurrent(null);

      if (ocrPaused) {
        setMsg("OCR is paused. Click Resume OCR or switch tools.");
        return;
      }
      if (w < 0.006 && h < 0.006) return;

      setCropStart(null);
      setCropCurrent(null);

      if (w < 0.008 && h < 0.008) return;
      setBusy(true);
      setError("");
      setMsg("");
      try {
        if (modeUsed === "title_block") {
          const tbRes = await api(`/drawings/${activeDrawing.id}/title-block-ocr`, {
            method: "POST",
            body: { page_no: page, x: x0, y: y0, w: Math.max(0.02, w), h: Math.max(0.02, h) },
          });
          await refreshAll();
          const p = tbRes.parsed || {};
          setMsg(
            `Title Block Captured: DWG=${p.drawing_no || "â€”"}, Rev=${p.revision || "â€”"}, Part=${p.part_no || ""} ${p.part_name || ""}, Mat=${p.material || "â€”"}`
          );
          setInteractionMode("pan");
        } else {
          const addedList = await api(`/drawings/${activeDrawing.id}/dimensions/magic-view-ocr`, {
            method: "POST",
            body: {
              page_no: page,
              x: x0,
              y: y0,
              w: Math.max(0.012, w),
              h: Math.max(0.012, h),
              rotation: 0,
              is_magic_view: modeUsed === "magic_view",
            },
          });
          await refreshAll();
          if (addedList && addedList.length > 0) {
            setSelectedId(addedList[addedList.length - 1].id);
            setMsg(`Captured ${addedList.length} dimension(s) sequentially!`);
          } else {
            setMsg("No text detected in selected areaâ€”try Magic View OCR or add manually.");
          }
        }
        const added = await api(`/drawings/${activeDrawing.id}/dimensions/crop-ocr`, {
          method: "POST",
          body: {
            page_no: page,
            x: x0,
            y: y0,
            w: Math.max(0.015, w),
            h: Math.max(0.015, h),
          },
        });
        await refreshAll();
        setSelectedId(added.id);
        setMsg(`Auto-OCR captured "${added.nominal_text || added.raw_text}" and added Balloon #${added.item_no}.`);
      } catch (err) {
        setError(err.message);
      } finally {
        setBusy(false);
      }
    }
  }

  async function refreshAll(targetDrawing = activeDrawing) {
    if (!targetDrawing) return;
    const [d, list] = await Promise.all([
      api(`/drawings/${targetDrawing.id}`),
      api(`/drawings/${targetDrawing.id}/dimensions`),
    ]);
    onSelectDrawing?.(d);
    setDims(list);
  }

  async function runExtractionInternal(targetDrawing, silentIfNoDims = false) {
    setBusy(true);
    setError("");
    try {
      const extracted = await api(`/drawings/${targetDrawing.id}/extract?replace_existing=true`, {
        method: "POST",
      });
      setDims(extracted);
      const d = await api(`/drawings/${targetDrawing.id}`);
      onSelectDrawing?.(d);
      if (!silentIfNoDims || extracted.length > 0) {
        setMsg(`Captured ${extracted.length} dimensions & notes.`);
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function autoCaptureBottomRightTitleBlock() {
    if (!activeDrawing) return;
    setBusy(true);
    setError("");
    try {
      const tbRes = await api(`/drawings/${activeDrawing.id}/title-block-ocr`, {
        method: "POST",
        body: { page_no: page, x: 0.48, y: 0.65, w: 0.52, h: 0.35 },
      });
      await refreshAll();
      const p = tbRes.parsed || {};
      setMsg(
        `Auto Title-Block: DWG=${p.drawing_no || activeDrawing.drawing_no || "â€”"} | Rev=${p.revision || activeDrawing.revision || "â€”"} | Part=${p.part_no || ""} ${p.part_name || ""} | Mat=${p.material || "â€”"}`
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function rotateDrawingPermanently(stepDeg = 90) {
    if (!activeDrawing) return;
    setBusy(true);
    setError("");
    try {
      const updated = await api(`/drawings/${activeDrawing.id}/rotate?angle=${stepDeg}`, {
        method: "POST",
      });
      onSelectDrawing?.(updated);
      setPreviewReloadKey((k) => k + 1);
      await refreshAll(updated);
      setMsg(`Rotated & fixed drawing by ${stepDeg}Â°. OCR ready in this orientation.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function stepZoomControlled(dir) {
    const step = Number(prefs.zoomStep) || 0.08;
    setZoom((z) => Math.max(0.4, Math.min(3.5, +(z + dir * step).toFixed(2))));
  }

  function handleWheelZoom(e) {
    e.preventDefault();
    if (wheelLockRef.current) return;
    wheelLockRef.current = true;
    setTimeout(() => {
      wheelLockRef.current = false;
    }, 55);
    const dir = e.deltaY < 0 ? 1 : -1;
    stepZoomControlled(dir);
  }

  function onBalloonMouseDown(e, dim) {
    if (interactionMode === "rearrange") {
      e.stopPropagation();
      e.preventDefault();
      if (!rearrangeOrder.includes(dim.id)) {
        const nextQueue = [...rearrangeOrder, dim.id];
        setRearrangeOrder(nextQueue);
        const remaining = dims.filter((x) => !nextQueue.includes(x.id));
        const ordered = [
          ...nextQueue.map((id) => dims.find((x) => x.id === id)).filter(Boolean),
          ...remaining,
        ].map((item, idx) => ({ ...item, item_no: idx + 1 }));
        setDims(ordered);
        if (activeDrawing) {
          api(`/drawings/${activeDrawing.id}/dimensions/reorder`, {
            method: "POST",
            body: { ordered_ids: ordered.map((x) => x.id) },
          }).catch(() => {});
        }
      }
      return;
    }
    if (interactionMode === "crop_ocr" || interactionMode === "magic_view" || interactionMode === "title_block") return;
    e.stopPropagation();
    e.preventDefault();
    setSelectedId(dim.id);
    setDraggingBalloonId(dim.id);
  }

  function onCanvasMouseDown(e) {
    if (!activeDrawing || e.button !== 0) return;

    // Left-click drag on PDF to move sheet smoothly
    if (interactionMode === "pan") {
      e.preventDefault();
      panDragRef.current = { x: e.clientX - panOffset.x, y: e.clientY - panOffset.y };
      return;
    }

    const pt = clientToNormalized(e);
    if (!pt) return;

    if (interactionMode === "crop_ocr" || interactionMode === "magic_view" || interactionMode === "title_block") {
      if (ocrPaused) {
        setMsg("OCR is paused. Click Resume OCR or switch to Hand Drag.");
        return;
      }
      e.preventDefault();
      setCropStart(pt);
      setCropCurrent(pt);
      return;
    }

    if (interactionMode === "place_balloon") {
      setPendingPoint(pt);
      setNewValue("");
      setNewTolerance("");
      setNewNote("");
    }
  }

  function cutOrPauseActiveAction() {
    setCropStart(null);
    setCropCurrent(null);
    setPendingPoint(null);
    panDragRef.current = null;
    draggingBalloonId && setDraggingBalloonId(null);
    setOcrPaused((p) => !p);
    setInteractionMode("pan");
    setMsg(!ocrPaused ? "OCR paused & switched to Hand Drag mode." : "OCR resumed.");
  }

  async function createPlacedBalloon(e) {
    e.preventDefault();
    if (!pendingPoint || !activeDrawing) return;
    setBusy(true);
    setError("");
    try {
      const numVal = parseFloat(newValue.replace(/[^0-9.\-]/g, ""));
      let upperTol = null;
      let lowerTol = null;
      const pmMatch = newTolerance.match(/Â±\s*([0-9]+(?:\.[0-9]+)?)/);
      if (pmMatch) {
        const v = parseFloat(pmMatch[1]);
        upperTol = v;
        lowerTol = -v;
      }

      const created = await api(`/drawings/${activeDrawing.id}/dimensions`, {
        method: "POST",
        body: {
          page_no: page,
          quantity: 1,
          dim_type: newType,
          nominal_text: newValue.trim(),
          nominal: Number.isFinite(numVal) ? numVal : null,
          tol_type: upperTol !== null ? "explicit" : "general",
          upper_tol: upperTol,
          lower_tol: lowerTol,
          zone_or_note: newNote.trim(),
          verified: false,
          bbox_x: Math.max(0.01, +(pendingPoint.x - 0.02).toFixed(4)),
          bbox_y: Math.max(0.01, +(pendingPoint.y - 0.015).toFixed(4)),
          bbox_w: 0.04,
          bbox_h: 0.03,
          balloon_x: Math.min(0.97, +(pendingPoint.x + 0.035).toFixed(4)),
          balloon_y: Math.max(0.03, +(pendingPoint.y - 0.025).toFixed(4)),
        },
      });
      setPendingPoint(null);
      setNewValue("");
      setNewTolerance("");
      setNewNote("");
      await refreshAll();
      if (created?.id) setSelectedId(created.id);
      setMsg("Added new balloon connected to dimension border.");
      const numVal = parseFloat(newCallout.replace(/[^0-9.\-]/g, ""));
      await api(`/drawings/${activeDrawing.id}/dimensions`, {
        method: "POST",
        body: {
          page_no: page,
          quantity: Math.max(1, Number(newQty) || 1),
          dim_type: newType,
          nominal_text: newCallout.trim(),
          nominal: Number.isFinite(numVal) ? numVal : null,
          tol_type: "general",
          verified: true,
          balloon_x: pendingPoint.x,
          balloon_y: pendingPoint.y,
        },
      });
      setPendingPoint(null);
      setNewCallout("");
      setNewQty(1);
      setInteractionMode("drag_balloon");
      await refreshAll();
      setMsg("New numbered border-only balloon added.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function saveSelectedDimension(markVerified = null) {
    if (!activeDrawing || !editDraft) return;
    setBusy(true);
    setError("");
    try {
      const numVal = parseFloat(String(editDraft.nominal_text).replace(/[^0-9.\-]/g, ""));
      const body = {
        dim_type: editDraft.dim_type,
        nominal_text: editDraft.nominal_text,
        nominal: Number.isFinite(numVal) ? numVal : null,
        upper_tol: editDraft.upper_tol === "" ? null : parseFloat(editDraft.upper_tol),
        lower_tol: editDraft.lower_tol === "" ? null : parseFloat(editDraft.lower_tol),
        zone_or_note: editDraft.zone_or_note,
      };
      if (markVerified !== null) {
        body.verified = markVerified;
      }
      await api(`/drawings/${activeDrawing.id}/dimensions/${editDraft.id}`, {
        method: "PATCH",
        body,
      });
      await refreshAll();
      setMsg(markVerified === true ? `Balloon #${editDraft.item_no} verified âœ“` : `Updated Balloon #${editDraft.item_no}`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function deleteDimensionById(dimId) {
    if (!activeDrawing || !dimId) return;
    setBusy(true);
    try {
      await api(`/drawings/${activeDrawing.id}/dimensions/${dimId}`, { method: "DELETE" });
      if (selectedId === dimId) setSelectedId(null);
      await refreshAll();
      setMsg("Deleted extra balloon & re-numbered remaining.");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function moveRow(index, delta) {
    const target = index + delta;
    if (target < 0 || target >= dims.length || !activeDrawing) return;
    const copy = [...dims];
    [copy[index], copy[target]] = [copy[target], copy[index]];
    const reindexed = copy.map((item, i) => ({ ...item, item_no: i + 1 }));
    setDims(reindexed);
    try {
      await api(`/drawings/${activeDrawing.id}/dimensions/reorder`, {
        method: "POST",
        body: { ordered_ids: reindexed.map((x) => x.id) },
      });
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleUploadToleranceJpg() {
    if (!tolFile) {
      setError("Select a tolerance chart JPG/PNG image first.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const fd = new FormData();
      fd.append("file", tolFile);
      const res = await api("/drawings/tolerances/upload-jpg", { method: "POST", formData: fd });
      setTolRules(res.rules || []);
      setTolOcrPreview(res.ocr_text || "");
      setMsg(`Extracted ${(res.rules || []).length} tolerance rules from ${tolFile.name}.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleApplyCustomTolerance() {
    if (!activeDrawing) return;
    setBusy(true);
    setError("");
    try {
      const updated = await api(`/drawings/${activeDrawing.id}/tolerances/apply-custom`, { method: "POST" });
      setDims(updated);
      setMsg("Applied custom tolerance chart rules to all balloons.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleConvertUnits(targetUnit) {
    if (!activeDrawing) return;
    setBusy(true);
    setError("");
    try {
      const updated = await api(`/drawings/${activeDrawing.id}/dimensions/convert-unit`, {
        method: "POST",
        body: { to_unit: targetUnit },
      });
      setDims(updated);
      setMsg(`Converted dimensions & tolerances to ${targetUnit.toUpperCase()}.`);
  async function renumberSequential() {
    if (!activeDrawing) return;
    setBusy(true);
    setError("");
    setMsg("");
    try {
      const updated = await api(`/drawings/${activeDrawing.id}/dimensions/renumber?mode=spatial`, {
        method: "POST",
      });
      setDims(updated);
      const d = await api(`/drawings/${activeDrawing.id}`);
      onSelectDrawing(d);
      setMsg("All balloons renumbered sequentially (1 to " + updated.length + ") and drawing marked Ballooned.");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function reExtractAndBalloon() {
    if (!activeDrawing) return;
    if (dims.length > 0 && !window.confirm("Re-run AI extraction and reset balloon positions on this drawing?")) {
      return;
    }
    await runExtractionInternal(activeDrawing, false);
  }

  async function deleteItem(dim) {
    if (!activeDrawing) return;
    setError("");
    try {
      await api(`/drawings/${activeDrawing.id}/dimensions/${dim.id}`, { method: "DELETE" });
      await refreshAll();
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleUploadTemplate(file) {
    if (!file || !activeDrawing) return;
    setBusy(true);
    setError("");
    setMsg("");
    try {
      const fd = new FormData();
      fd.append("file", file);
      await api(`/drawings/${activeDrawing.id}/inspection-template`, { method: "POST", formData: fd });
      await refreshAll();
      setMsg(`Uploaded inspection template: ${file.name}. Export will scan headings and fill your template.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function exportBalloonedPdf() {
    if (!activeDrawing) return;
    setBusy(true);
    try {
      const slug = (activeDrawing.drawing_no || "drawing").replace(/[^A-Za-z0-9_.-]+/g, "_");
      const rev = (activeDrawing.revision || "0").replace(/[^A-Za-z0-9_.-]+/g, "_");
      await download(`/drawings/${activeDrawing.id}/reports/ballooned-pdf`, `${slug}_Rev${rev}_Ballooned.pdf`);
      setMsg("Exported Ballooned PDF.");
    setError("");
    setMsg("");
    try {
      const slug = (activeDrawing.drawing_no || "drawing").replace(/[^A-Za-z0-9_.-]+/g, "_");
      const rev = (activeDrawing.revision || "0").replace(/[^A-Za-z0-9_.-]+/g, "_");
      const fname = `${slug}_Rev${rev}_Ballooned.pdf`;
      await download(`/drawings/${activeDrawing.id}/reports/ballooned-pdf`, fname);
      setMsg(`Exported ${fname}.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function exportSahneyExcel() {
    if (!activeDrawing) return;
    setBusy(true);
  async function exportInspectionPlanFromWindow() {
    if (!activeDrawing) return;
    setBusy(true);
    setError("");
    setMsg("");
    try {
      let plan = await api(`/drawings/${activeDrawing.id}/inspection-plan`);
      if (plan.length === 0 && dims.length > 0) {
        plan = await api(`/drawings/${activeDrawing.id}/inspection-plan/generate`, { method: "POST" });
      }
      const slug = (activeDrawing.drawing_no || "drawing").replace(/[^A-Za-z0-9_.-]+/g, "_");
      const rev = (activeDrawing.revision || "0").replace(/[^A-Za-z0-9_.-]+/g, "_");
      await download(`/drawings/${activeDrawing.id}/reports/inspection-plan-excel`, `${slug}_Rev${rev}_Dimensional_Report.xlsx`);
      setMsg("Exported Sahney Kirkwood Dimensional Report Excel.");
      const fname = activeDrawing.template_filename
        ? `${activeDrawing.template_filename.replace(/\.xlsx$/i, "")}_Filled.xlsx`
        : `${slug}_Rev${rev}_InspectionPlan.xlsx`;
      await download(`/drawings/${activeDrawing.id}/reports/inspection-plan-excel`, fname);
      await refreshAll();
      setMsg(`Exported inspection plan Excel: ${fname}`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function handleChatSubmit(e) {
    e.preventDefault();
    const q = chatInput.trim();
    if (!q) return;
    setChatInput("");
    const low = q.toLowerCase();
    let reply =
      "I can help with: (1) Left-click Hand Drag PDF, (2) Multi-dimension Select/Magic View OCR, (3) Border-only vs filled balloons & line/arrow settings, (4) Auto Title-Block capture, or (5) Lockable OCR Watch List & Tab Size settings.";
    if (low.includes("drag") || low.includes("pan") || low.includes("move")) {
      reply =
        "Select 'âœ‹ Drag PDF' on the floating bar and hold left-click anywhere on the drawing to drag it around smoothly before making manual OCR selections.";
    } else if (low.includes("border") || low.includes("arrow") || low.includes("line") || low.includes("fill")) {
      reply =
        "Open 'âš™ Settings' to switch between Border-Only (transparent circle) or Solid Fill, adjust Border Color & Intensity, or choose between a crisp Line or Arrowhead with custom thickness & opacity.";
    } else if (low.includes("title") || low.includes("part") || low.includes("material") || low.includes("revision")) {
      reply =
        "Click 'ðŸ· Title Block' on the floating bar (or drag a box over the bottom-right title block) to auto-capture Part Name, Part No, Revision, Drawing No, and Material into the report.";
    }
    setChatMessages((prev) => [...prev, { role: "user", text: q }, { role: "bot", text: reply }]);
  }

  const pageDims = dims.filter((d) => d.page_no === page);
  const activeCropRect =
    cropStart && cropCurrent
      ? {
          left: Math.min(cropStart.x, cropCurrent.x) * 100,
          top: Math.min(cropStart.y, cropCurrent.y) * 100,
          width: Math.abs(cropCurrent.x - cropStart.x) * 100,
          height: Math.abs(cropCurrent.y - cropStart.y) * 100,
        }
      : null;

  const themeStyles =
    prefs.theme === "light"
      ? { bg: "#e2e8f0", panel: "rgba(255,255,255,0.97)", text: "#0f172a", border: "#cbd5e1" }
      : prefs.theme === "graphite"
      ? { bg: "#18181b", panel: "rgba(39,39,42,0.97)", text: "#fafafa", border: "#52525b" }
      : { bg: "#070b14", panel: "rgba(15,23,42,0.97)", text: "#f8fafc", border: "#334155" };

  const tabScale = Number(prefs.tabScale) || 1.0;

  return (
    <section
      onMouseMove={onGlobalMouseMove}
      onMouseUp={onGlobalMouseUp}
      style={
        isPopupWindow
          ? { position: "fixed", inset: 0, zIndex: 9999, background: themeStyles.bg, color: themeStyles.text, overflow: "hidden" }
          : { position: "relative", minHeight: "86vh", background: themeStyles.bg, color: themeStyles.text, borderRadius: "12px", overflow: "hidden" }
      }
    >
      {/* Draggable Floating Taskbar (Never scales with drawing zoom) */}
      <div
        style={{
          position: "fixed",
          left: `${barPos.x}px`,
          top: `${barPos.y}px`,
          zIndex: 100,
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          gap: "5px",
          background: themeStyles.panel,
          color: themeStyles.text,
          border: `1px solid ${themeStyles.border}`,
          borderRadius: "12px",
          padding: "6px 9px",
          boxShadow: "0 12px 32px rgba(0,0,0,0.45)",
          maxWidth: "calc(100vw - 28px)",
          transform: `scale(${tabScale})`,
          transformOrigin: "top left",
        }}
      >
        <span
          onMouseDown={(e) => {
            barDragRef.current = { x: e.clientX - barPos.x, y: e.clientY - barPos.y };
          }}
          title="Drag taskbar anywhere"
          style={{ cursor: "grab", padding: "2px 6px", opacity: 0.7, fontWeight: 800 }}
        >
          â‹®â‹®
        </span>

        <button
          type="button"
          className={`tool-btn ${interactionMode === "pan" ? "active" : ""}`}
          onClick={() => setInteractionMode("pan")}
          title="Left-click and drag the PDF anywhere"
        >
          âœ‹ Drag PDF
        </button>

        <button
          type="button"
          className={`tool-btn ${interactionMode === "place_balloon" ? "active" : ""}`}
          onClick={() => {
            setOcrPaused(false);
            setInteractionMode("place_balloon");
            setRearrangeOrder([]);
          }}
        >
          + Add Balloon
        </button>

        <button
          type="button"
          className={`tool-btn ${interactionMode === "crop_ocr" && !ocrPaused ? "active" : ""}`}
          onClick={() => {
            setOcrPaused(false);
            setInteractionMode("crop_ocr");
            setPendingPoint(null);
            setRearrangeOrder([]);
          }}
        >
          Select OCR
        </button>

        <button
          type="button"
          className={`tool-btn ${interactionMode === "magic_view" && !ocrPaused ? "active" : ""}`}
          onClick={() => {
            setOcrPaused(false);
            setInteractionMode("magic_view");
            setPendingPoint(null);
            setRearrangeOrder([]);
          }}
        >
          âœ¨ Magic View OCR
        </button>

        <button
          type="button"
          className={`tool-btn ${ocrPaused ? "active" : ""}`}
          onClick={cutOrPauseActiveAction}
          title="Cut / Pause active OCR selection"
        >
          {ocrPaused ? "â–¶ Resume OCR" : "â¸ Cut / Pause"}
        </button>

        <button
          type="button"
          className={`tool-btn ${interactionMode === "rearrange" ? "active" : ""}`}
          onClick={() => {
            setRearrangeOrder([]);
            setInteractionMode((m) => (m === "rearrange" ? "pan" : "rearrange"));
          }}
        >
          â‡… Re-number
        </button>

        {selectedId && (
          <button
            type="button"
            className="tool-btn"
            style={{ color: "#f87171" }}
            onClick={() => deleteDimensionById(selectedId)}
          >
            ðŸ—‘ Delete
          </button>
        )}

        <button type="button" className="tool-btn" onClick={() => stepZoomControlled(-1)}>
          âˆ’
        </button>
        <span className="zoom-readout" style={{ color: themeStyles.text, minWidth: "42px", textAlign: "center" }}>
          {Math.round(zoom * 100)}%
        </span>
        <button type="button" className="tool-btn" onClick={() => stepZoomControlled(1)}>
          +
        </button>
        <button type="button" className="tool-btn" onClick={() => setPanOffset({ x: 0, y: 0 })} title="Center drawing">
          âŒ– Center
        </button>

        <button type="button" className="tool-btn" disabled={busy} onClick={() => rotateDrawingPermanently(90)}>
          â†» 90Â°
        </button>

        <button
          type="button"
          className={`tool-btn ${interactionMode === "title_block" ? "active" : ""}`}
          disabled={busy}
          onClick={autoCaptureBottomRightTitleBlock}
          onContextMenu={(e) => {
            e.preventDefault();
            setInteractionMode("title_block");
            setMsg("Drag a rectangle around the bottom-right title block.");
          }}
          title="Click to auto-capture bottom-right Title Block (Part Name, Part No, Rev, Material)"
        >
          ðŸ· Title Block
        </button>

        <button
          type="button"
          className={`tool-btn ${watchListOpen ? "active" : ""}`}
          onClick={() => setWatchListOpen((w) => !w)}
        >
          ðŸ“Œ OCR List ({dims.length})
        </button>

        <button
          type="button"
          className={`tool-btn ${activeDrawer === "tolerance" ? "active" : ""}`}
          onClick={() => setActiveDrawer((d) => (d === "tolerance" ? null : "tolerance"))}
        >
          Tolerance JPG
        </button>

        <button
          type="button"
          className={`tool-btn ${activeDrawer === "settings" ? "active" : ""}`}
          onClick={() => setActiveDrawer((d) => (d === "settings" ? null : "settings"))}
        >
          âš™ Settings
        </button>

        <button
          type="button"
          className={`tool-btn ${chatOpen ? "active" : ""}`}
          onClick={() => setChatOpen((c) => !c)}
        >
          ðŸ’¬ Help
        </button>

        {activeDrawing && (
          <>
            <button
              type="button"
              className="tool-btn"
              disabled={busy}
              onClick={() => {
                const nextU = (dims[0]?.unit || "mm").toLowerCase() === "in" ? "mm" : "in";
                handleConvertUnits(nextU);
              }}
              title="Convert dimension values & tolerances between Inch and mm"
            >
              â‡„ {(dims[0]?.unit || "mm").toLowerCase() === "in" ? "To mm" : "To Inch"}
            </button>
            <button type="button" className="tool-btn" disabled={busy} onClick={exportSahneyExcel}>
              ðŸ“Š Excel
            </button>
            <button type="button" className="tool-btn" disabled={busy} onClick={exportBalloonedPdf}>
              ðŸ“„ PDF
            </button>
          </>
        )}

        {isPopupWindow && (
          <button
            type="button"
            className="tool-btn"
            onClick={() => {
              onClosePopup?.();
              if (window.opener) window.close();
            }}
          >
            âœ• Close
          </button>
        )}
      </div>

      {/* Add Manual Balloon Floating Bar */}
      {pendingPoint && (
        <form
          onSubmit={createPlacedBalloon}
          style={{
            position: "fixed",
            bottom: "18px",
            left: "50%",
            transform: `translateX(-50%) scale(${tabScale})`,
            zIndex: 115,
            display: "flex",
            flexWrap: "wrap",
            gap: "6px",
            alignItems: "center",
            background: themeStyles.panel,
            color: themeStyles.text,
            border: `1px solid ${themeStyles.border}`,
            borderRadius: "12px",
            padding: "8px 12px",
            boxShadow: "0 14px 34px rgba(0,0,0,0.5)",
          }}
        >
          <strong>Balloon #{dims.length + 1}:</strong>
          <select className="mini-input" style={{ width: "auto" }} value={newType} onChange={(e) => setNewType(e.target.value)}>
            {Object.entries(DIM_TYPE_LABELS).map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
          <input
            className="mini-input"
            style={{ width: "110px" }}
            value={newValue}
            onChange={(e) => setNewValue(e.target.value)}
            placeholder="Value (Ã˜20)"
            autoFocus
            required
          />
          <input
            className="mini-input"
            style={{ width: "115px" }}
            value={newTolerance}
            onChange={(e) => setNewTolerance(e.target.value)}
            placeholder="Tol (Â±0.05)"
          />
          <input
            className="mini-input"
            style={{ width: "145px" }}
            value={newNote}
            onChange={(e) => setNewNote(e.target.value)}
            placeholder="Note / THRU string"
          />
          <button type="submit" className="primary" style={{ padding: "5px 12px" }} disabled={busy}>
            Add
          </button>
          <button type="button" className="link" onClick={() => setPendingPoint(null)}>
            Cancel
          </button>
        </form>
      )}

      {/* Draggable Selected Dimension OCR & Balloon Details Tab (Opens when clicking any dimension box or balloon) */}
      {editDraft && !pendingPoint && (
        <div
          style={{
            position: "fixed",
            left: `${inspPos.x}px`,
            top: `${inspPos.y}px`,
            width: "355px",
            maxWidth: "calc(100vw - 32px)",
            zIndex: 114,
            background: themeStyles.panel,
            color: themeStyles.text,
            border: `1px solid ${themeStyles.border}`,
            borderRadius: "14px",
            padding: "12px",
            boxShadow: "0 14px 36px rgba(0,0,0,0.55)",
            display: "flex",
            flexDirection: "column",
            gap: "8px",
            fontSize: "12px",
            transform: `scale(${tabScale})`,
            transformOrigin: "top left",
          }}
        >
          <div
            onMouseDown={(e) => {
              inspDragRef.current = { x: e.clientX - inspPos.x, y: e.clientY - inspPos.y };
            }}
            style={{ display: "flex", justifyContent: "space-between", alignItems: "center", cursor: "grab", borderBottom: `1px solid ${themeStyles.border}`, paddingBottom: "6px" }}
            title="Drag this dimension OCR tab anywhere"
          >
            <strong>
              â‹®â‹® Balloon #{editDraft.item_no} {editDraft.verified ? "(Verified âœ“)" : "(Unverified)"}
            </strong>
            <div style={{ display: "flex", gap: "4px" }} onMouseDown={(e) => e.stopPropagation()}>
              <button
                type="button"
                className={`tool-btn ${editDraft.verified ? "active" : ""}`}
                onClick={() => saveSelectedDimension(!editDraft.verified)}
              >
                {editDraft.verified ? "âœ“ Verified" : "Verify"}
              </button>
              <button
                type="button"
                className="tool-btn"
                style={{ color: "#f87171" }}
                onClick={() => deleteDimensionById(editDraft.id)}
              >
                Delete
              </button>
              <button type="button" className="tool-btn" onClick={() => setSelectedId(null)}>
                âœ•
              </button>
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "6px" }}>
            <label style={{ fontSize: "11px" }}>
              Type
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
            </label>
            <label style={{ fontSize: "11px" }}>
              Captured OCR Value
              <input
                className="mini-input"
                value={editDraft.nominal_text}
                onChange={(e) => setEditDraft({ ...editDraft, nominal_text: e.target.value })}
              />
            </label>
            <label style={{ fontSize: "11px" }}>
              Upr Tol (+)
              <input
                className="mini-input"
                type="number"
                step="any"
                value={editDraft.upper_tol}
                onChange={(e) => setEditDraft({ ...editDraft, upper_tol: e.target.value })}
              />
            </label>
            <label style={{ fontSize: "11px" }}>
              Lwr Tol (-)
              <input
                className="mini-input"
                type="number"
                step="any"
                value={editDraft.lower_tol}
                onChange={(e) => setEditDraft({ ...editDraft, lower_tol: e.target.value })}
              />
            </label>
          </div>

          <label style={{ fontSize: "11px" }}>
            Note / String
            <input
              className="mini-input"
              value={editDraft.zone_or_note}
              onChange={(e) => setEditDraft({ ...editDraft, zone_or_note: e.target.value })}
            />
          </label>

          <button type="button" className="primary" style={{ padding: "5px 10px" }} onClick={() => saveSelectedDimension(null)}>
            Save Changes
          </button>
        </div>
      )}

      {/* Lockable Small Floating OCR Watch List Tab */}
      {watchListOpen && (
        <div
          style={{
            position: "fixed",
            left: `${watchPos.x}px`,
            top: `${watchPos.y}px`,
            width: "330px",
            maxWidth: "calc(100vw - 24px)",
            maxHeight: "68vh",
            zIndex: 113,
            background: themeStyles.panel,
            color: themeStyles.text,
            border: `1px solid ${themeStyles.border}`,
            borderRadius: "14px",
            boxShadow: "0 14px 36px rgba(0,0,0,0.55)",
            display: "flex",
            flexDirection: "column",
            overflow: "hidden",
            fontSize: "12px",
            transform: `scale(${tabScale})`,
            transformOrigin: "top left",
          }}
        >
          <div
            onMouseDown={(e) => {
              if (!watchListLocked) {
                watchDragRef.current = { x: e.clientX - watchPos.x, y: e.clientY - watchPos.y };
              }
            }}
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              padding: "8px 10px",
              borderBottom: `1px solid ${themeStyles.border}`,
              cursor: watchListLocked ? "default" : "grab",
            }}
          >
            <strong>{watchListLocked ? "ðŸ”’" : "â‹®â‹®"} All OCR List ({dims.length})</strong>
            <div style={{ display: "flex", gap: "4px" }} onMouseDown={(e) => e.stopPropagation()}>
              <button
                type="button"
                className={`tool-btn ${watchListLocked ? "active" : ""}`}
                onClick={() => setWatchListLocked((l) => !l)}
                title="Lock or unlock position of OCR Watch List"
              >
                {watchListLocked ? "Locked" : "Lock"}
              </button>
              <button type="button" className="tool-btn" onClick={() => setWatchListOpen(false)}>
                âœ•
              </button>
            </div>
          </div>

          <div style={{ overflowY: "auto", padding: "8px", display: "flex", flexDirection: "column", gap: "6px" }}>
            {dims.length === 0 ? (
              <div style={{ opacity: 0.7, padding: "8px" }}>No OCR dimensions captured yet.</div>
            ) : (
              dims.map((d, idx) => (
                <div
                  key={d.id}
                  onClick={() => setSelectedId(d.id)}
                  style={{
                    border: `1px solid ${selectedId === d.id ? "#facc15" : themeStyles.border}`,
                    borderRadius: "8px",
                    padding: "6px 8px",
                    cursor: "pointer",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <strong>
                      #{d.item_no} â€¢ {d.nominal_text || d.raw_text || "â€”"} {d.verified ? "âœ“" : ""}
                    </strong>
                    <div style={{ display: "flex", gap: "3px" }} onClick={(e) => e.stopPropagation()}>
                      <button type="button" className="tool-btn" onClick={() => moveRow(idx, -1)}>
                        â†‘
                      </button>
                      <button type="button" className="tool-btn" onClick={() => moveRow(idx, 1)}>
                        â†“
                      </button>
                      <button
                        type="button"
                        className="tool-btn"
                        style={{ color: "#f87171" }}
                        onClick={() => deleteDimensionById(d.id)}
                      >
                        âœ•
                      </button>
                    </div>
                  </div>
                  <div style={{ opacity: 0.85, fontSize: "11px" }}>
                    Type: {DIM_TYPE_LABELS[d.dim_type] || d.dim_type} | Tol: {formatTolText(d)}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {(error || msg) && (
        <div
          style={{
            position: "fixed",
            top: "64px",
            left: "16px",
            zIndex: 95,
            background: themeStyles.panel,
            border: `1px solid ${themeStyles.border}`,
            borderRadius: "8px",
            padding: "6px 12px",
            fontSize: "12px",
          }}
        >
          {error && <span className="error">{error}</span>}
          {msg && <span className="ok">{msg}</span>}
        </div>
      )}

      {/* Drawing-Only Pan & Zoom Viewport (Left-click drag moves PDF smoothly; toolbar never zooms) */}
      <div
        ref={stageRef}
        onWheel={handleWheelZoom}
        style={{
          position: isPopupWindow ? "fixed" : "relative",
          inset: isPopupWindow ? 0 : undefined,
          width: "100%",
          height: isPopupWindow ? "100vh" : "84vh",
          overflow: "hidden",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          cursor: interactionMode === "pan" ? (panDragRef.current ? "grabbing" : "grab") : "crosshair",
        }}
      >
        {previewUrl ? (
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              transform: `translate(${panOffset.x}px, ${panOffset.y}px) scale(${zoom})`,
              transformOrigin: "center center",
              transition: panDragRef.current ? "none" : "transform 85ms ease-out",
            }}
          >
            <div
              ref={canvasRef}
              className="sheet-canvas"
              onMouseDown={onCanvasMouseDown}
              style={{
                position: "relative",
                display: "inline-block",
              }}
            >
              <img
                src={previewUrl}
                alt="Ballooned engineering drawing"
                draggable={false}
                onLoad={(e) => {
                  setCanvasDimsPx({ w: e.currentTarget.clientWidth || 1000, h: e.currentTarget.clientHeight || 700 });
                }}
                style={{ maxHeight: "84vh", width: "auto", display: "block", pointerEvents: "none" }}
              />

              {/* Dimension Borders & Non-Overlapping Line / Arrow Connectors */}
              <svg
                viewBox="0 0 100 100"
                preserveAspectRatio="none"
                style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none" }}
              >
                <defs>
                  <marker id="arrUnver" markerWidth="4.5" markerHeight="4.5" refX="4.2" refY="2.25" orient="auto">
                    <path d="M0,0 L4.5,2.25 L0,4.5 Z" fill={prefs.borderColor || "#dc2626"} />
                  </marker>
                  <marker id="arrVer" markerWidth="4.5" markerHeight="4.5" refX="4.2" refY="2.25" orient="auto">
                    <path d="M0,0 L4.5,2.25 L0,4.5 Z" fill={prefs.verifiedColor || "#10b981"} />
                  </marker>
                </defs>
                {pageDims.map((d) => {
                  const conn = computeBoundaryConnector(
                    d,
                    prefs.balloonSize || 28,
                    canvasDimsPx.w,
                    canvasDimsPx.h
                  );
                  if (!conn) return null;
                  const col = d.verified ? prefs.verifiedColor || "#10b981" : prefs.borderColor || "#dc2626";
                  const mk = d.verified ? "arrVer" : "arrUnver";
                  const rx = d.bbox_x * 100;
                  const ry = d.bbox_y * 100;
                  const rw = (d.bbox_w || 0.03) * 100;
                  const rh = (d.bbox_h || 0.02) * 100;
                  const sw = ((Number(prefs.lineThickness) || 1.4) * 0.18).toFixed(3);
                  const op = Number(prefs.lineOpacity) || 0.85;

                  return (
                    <g key={`conn-${d.id}`} opacity={op}>
                      {prefs.showDimBorder !== false && (
                        <>
                          <rect
                            x={rx}
                            y={ry}
                            width={rw}
                            height={rh}
                            fill="transparent"
                            stroke={col}
                            strokeWidth={sw}
                            style={{ pointerEvents: "auto", cursor: "pointer" }}
                            onClick={(ev) => {
                              ev.stopPropagation();
                              setSelectedId(d.id);
                            }}
                          />
                          <circle
                            cx={rx + rw}
                            cy={ry + rh}
                            r="0.45"
                            fill={col}
                            style={{ pointerEvents: "auto", cursor: "nwse-resize" }}
                            onMouseDown={(ev) => {
                              ev.stopPropagation();
                              ev.preventDefault();
                              setSelectedId(d.id);
                              setResizingBoxId(d.id);
                            }}
                          />
                        </>
                      )}
                      <line
                        x1={conn.x1}
                        y1={conn.y1}
                        x2={conn.x2}
                        y2={conn.y2}
                        stroke={col}
                        strokeWidth={sw}
                        markerEnd={prefs.connectorType === "arrow" ? `url(#${mk})` : undefined}
                      />
                    </g>
                  );
                })}
              </svg>

              {/* Balloon Circles (Border-Only or Solid Fill according to Settings) */}
              {pageDims.map((d) => {
                if (d.balloon_x === null || d.balloon_y === null) return null;
                const activeCol = rearrangeOrder.includes(d.id)
                  ? "#0ea5e9"
                  : d.verified
                  ? prefs.verifiedColor || "#10b981"
                  : prefs.borderColor || "#dc2626";
                const isFilled = prefs.balloonFillMode === "filled";
                const bWidth = Number(prefs.borderWidth) || 2;
                const bIntensity = Number(prefs.borderIntensity) ?? 1.0;

                return (
                  <div
                    key={d.id}
                    className={`draw-balloon ${selectedId === d.id ? "on" : ""}`}
                    onMouseDown={(e) => onBalloonMouseDown(e, d)}
                    title={`#${d.item_no}: ${d.nominal_text || d.raw_text} (${formatTolText(d)})`}
                    style={{
                      left: `${d.balloon_x * 100}%`,
                      top: `${d.balloon_y * 100}%`,
                      width: `${prefs.balloonSize || 28}px`,
                      height: `${prefs.balloonSize || 28}px`,
                      fontSize: `${Math.max(10, Math.round((prefs.balloonSize || 28) * 0.46))}px`,
                      background: isFilled ? activeCol : "rgba(255,255,255,0.92)",
                      color: isFilled ? "#ffffff" : activeCol,
                      border: `${bWidth}px solid ${activeCol}`,
                      opacity: bIntensity,
                      boxShadow: selectedId === d.id ? "0 0 0 3px #facc15" : "0 2px 6px rgba(0,0,0,0.35)",
                    }}
                  >
                    {d.item_no}
                  </div>
                );
              })}

              {activeCropRect && (
                <div
                  className="crop-box-live"
                  style={{
                    left: `${activeCropRect.left}%`,
                    top: `${activeCropRect.top}%`,
                    width: `${activeCropRect.width}%`,
                    height: `${activeCropRect.height}%`,
                  }}
                />
              )}
            </div>
          </div>
        ) : (
          <div className="viewer-empty" style={{ textAlign: "center" }}>
            <p>{error ? error : "Loading drawing sheetâ€¦"}</p>
            <button type="button" className="tool-btn" onClick={() => setPreviewReloadKey((k) => k + 1)}>
              Retry Loading Sheet
            </button>
          </div>
        )}
      </div>

      {/* Custom Tolerance JPG Upload Drawer */}
      {activeDrawer === "tolerance" && (
        <aside
          style={{
            position: "fixed",
            top: 0,
            right: 0,
            width: "350px",
            maxWidth: "92vw",
            height: "100vh",
            zIndex: 120,
            background: themeStyles.panel,
            color: themeStyles.text,
            borderLeft: `1px solid ${themeStyles.border}`,
            padding: "12px",
            overflowY: "auto",
            transform: `scale(${tabScale})`,
            transformOrigin: "top right",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
            <strong>Custom Tolerance Chart (JPG)</strong>
            <button type="button" className="tool-btn" onClick={() => setActiveDrawer(null)}>
              âœ• Close
            </button>
          </div>
          <p style={{ fontSize: "12px", opacity: 0.8 }}>
            Upload a JPG/PNG of your tolerance chart to extract min/max range tolerances and apply them to all balloons.
          </p>
          <input
            type="file"
            accept=".jpg,.jpeg,.png,.webp"
            onChange={(e) => setTolFile(e.target.files?.[0] || null)}
            style={{ marginBottom: "8px", width: "100%" }}
          />
          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", marginBottom: "10px" }}>
            <button type="button" className="primary" disabled={busy} onClick={handleUploadToleranceJpg}>
              Extract From JPG
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={handleApplyCustomTolerance}>
              Apply to All Balloons
            </button>
          </div>
          {tolRules.length > 0 && (
            <div style={{ fontSize: "12px" }}>
              <strong>Extracted Rules ({tolRules.length}):</strong>
              <ul>
                {tolRules.map((r, i) => (
                  <li key={i}>
                    {r.min_val} â€“ {r.max_val} mm: +{r.upr_tol} / -{r.lwr_tol}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {tolOcrPreview && (
            <div style={{ fontSize: "11px", opacity: 0.75, marginTop: "8px" }}>
              <strong>Raw OCR:</strong> {tolOcrPreview}
            </div>
          )}
        </aside>
      )}

      {/* Full Appearance, Border, Connector Line & Tab Size Settings Drawer */}
      {activeDrawer === "settings" && (
        <aside
          style={{
            position: "fixed",
            top: 0,
            right: 0,
            width: "365px",
            maxWidth: "94vw",
            height: "100vh",
            zIndex: 120,
            background: themeStyles.panel,
            color: themeStyles.text,
            borderLeft: `1px solid ${themeStyles.border}`,
            padding: "12px",
            overflowY: "auto",
            fontSize: "12px",
            transform: `scale(${tabScale})`,
            transformOrigin: "top right",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
            <strong>Studio Settings & Customization</strong>
            <button type="button" className="tool-btn" onClick={() => setActiveDrawer(null)}>
              âœ• Close
            </button>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
            <label>
              Studio Color Theme
              <select
                className="mini-input"
                value={prefs.theme}
                onChange={(e) => setPrefs({ ...prefs, theme: e.target.value })}
              >
                <option value="dark_navy">Dark Navy</option>
                <option value="graphite">Industrial Graphite</option>
                <option value="light">Clean Daylight</option>
              </select>
            </label>

            <label>
              Balloon Style (Border Only vs. Solid Fill)
              <select
                className="mini-input"
                value={prefs.balloonFillMode}
                onChange={(e) => setPrefs({ ...prefs, balloonFillMode: e.target.value })}
              >
                <option value="border_only">Border Only (No Color Fill)</option>
                <option value="filled">Solid Color Fill</option>
              </select>
            </label>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px" }}>
              <label>
                Border / Balloon Color
                <input
                  type="color"
                  value={prefs.borderColor}
                  onChange={(e) => setPrefs({ ...prefs, borderColor: e.target.value })}
                  style={{ width: "100%", height: "34px" }}
                />
              </label>
              <label>
                Verified Color
                <input
                  type="color"
                  value={prefs.verifiedColor}
                  onChange={(e) => setPrefs({ ...prefs, verifiedColor: e.target.value })}
                  style={{ width: "100%", height: "34px" }}
                />
              </label>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px" }}>
              <label>
                Border Thickness ({prefs.borderWidth}px)
                <input
                  type="range"
                  min="1"
                  max="5"
                  step="0.5"
                  value={prefs.borderWidth}
                  onChange={(e) => setPrefs({ ...prefs, borderWidth: Number(e.target.value) })}
                />
              </label>
              <label>
                Border Intensity ({Math.round((prefs.borderIntensity ?? 1) * 100)}%)
                <input
                  type="range"
                  min="0.3"
                  max="1.0"
                  step="0.05"
                  value={prefs.borderIntensity ?? 1}
                  onChange={(e) => setPrefs({ ...prefs, borderIntensity: Number(e.target.value) })}
                />
              </label>
            </div>

            <label>
              Connector Style (Line vs. Small Arrow)
              <select
                className="mini-input"
                value={prefs.connectorType}
                onChange={(e) => setPrefs({ ...prefs, connectorType: e.target.value })}
              >
                <option value="line">Clean Line (Touches Border & Circle)</option>
                <option value="arrow">Small Arrowhead + Line</option>
              </select>
            </label>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px" }}>
              <label>
                Line Thickness ({prefs.lineThickness}px)
                <input
                  type="range"
                  min="0.6"
                  max="4.0"
                  step="0.2"
                  value={prefs.lineThickness}
                  onChange={(e) => setPrefs({ ...prefs, lineThickness: Number(e.target.value) })}
                />
              </label>
              <label>
                Line Opacity ({Math.round((prefs.lineOpacity ?? 0.85) * 100)}%)
                <input
                  type="range"
                  min="0.2"
                  max="1.0"
                  step="0.05"
                  value={prefs.lineOpacity ?? 0.85}
                  onChange={(e) => setPrefs({ ...prefs, lineOpacity: Number(e.target.value) })}
                />
              </label>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px" }}>
              <label>
                Balloon Circle Size (px)
                <input
                  className="mini-input"
                  type="number"
                  min="1"
                  max="30"
                  value={prefs.balloonSize}
                  onChange={(e) => {
                    const v = Math.max(1, Math.min(30, Number(e.target.value) || 1));
                    setPrefs({ ...prefs, balloonSize: v });
                  }}
                />
              </label>
              <label>
                Adjust Floating Tab Size
                <select
                  className="mini-input"
                  value={String(prefs.tabScale)}
                  onChange={(e) => setPrefs({ ...prefs, tabScale: Number(e.target.value) || 1.0 })}
                >
                  <option value="0.85">Compact (85%)</option>
                  <option value="1">Standard (100%)</option>
                  <option value="1.15">Large (115%)</option>
                </select>
              </label>
            </div>

            <label>
              Zoom Speed Step
              <select
                className="mini-input"
                value={String(prefs.zoomStep)}
                onChange={(e) => setPrefs({ ...prefs, zoomStep: Number(e.target.value) || 0.08 })}
              >
                <option value="0.05">Ultra Smooth (5%)</option>
                <option value="0.08">Controlled (8%)</option>
                <option value="0.15">Fast (15%)</option>
              </select>
            </label>

            <label style={{ display: "flex", alignItems: "center", gap: "6px" }}>
              <input
                type="checkbox"
                checked={prefs.showDimBorder !== false}
                onChange={(e) => setPrefs({ ...prefs, showDimBorder: e.target.checked })}
              />
              Show Dimension Square Border (Tick for Border & Click, Untick for None)
            </label>
          </div>
        </aside>
      )}

      {/* Built-in AI Help Chatbot */}
      {chatOpen && (
        <div
          style={{
            position: "fixed",
            bottom: "16px",
            right: "16px",
            width: "330px",
            maxWidth: "calc(100vw - 32px)",
            zIndex: 125,
            background: themeStyles.panel,
            color: themeStyles.text,
            border: `1px solid ${themeStyles.border}`,
            borderRadius: "14px",
            boxShadow: "0 14px 36px rgba(0,0,0,0.55)",
            overflow: "hidden",
            fontSize: "12px",
            transform: `scale(${tabScale})`,
            transformOrigin: "bottom right",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "8px 12px", borderBottom: `1px solid ${themeStyles.border}` }}>
            <strong>Q-LENS AI Help Assistant</strong>
            <button type="button" className="tool-btn" onClick={() => setChatOpen(false)}>
              âœ•
            </button>
          </div>
          <div style={{ maxHeight: "210px", overflowY: "auto", padding: "10px", display: "flex", flexDirection: "column", gap: "6px" }}>
            {chatMessages.map((m, i) => (
              <div
                key={i}
                style={{
                  padding: "7px 10px",
                  borderRadius: "10px",
                  background: m.role === "bot" ? "rgba(37, 99, 235, 0.2)" : "rgba(148, 163, 184, 0.2)",
                  alignSelf: m.role === "user" ? "flex-end" : "stretch",
                }}
              >
                {m.text}
              </div>
            ))}
          </div>
          <form onSubmit={handleChatSubmit} style={{ display: "flex", gap: "6px", padding: "8px", borderTop: `1px solid ${themeStyles.border}` }}>
            <input
              className="mini-input"
              value={chatInput}
              onChange={(e) => setChatInput(e.target.value)}
              placeholder="Ask how to use any feature..."
            />
            <button type="submit" className="primary" style={{ padding: "4px 10px" }}>
              Send
            </button>
          </form>
  return (
    <section>
      <div className="page-head">
        <h1>{isPopupWindow ? "Drawing Ballooning & Export Window" : "Ballooning Workspace"}</h1>
        <div className="btn-row" style={{ marginTop: 0 }}>
          {activeDrawing && (
            <>
              <button type="button" className="primary" disabled={busy} onClick={exportBalloonedPdf}>
                Export Ballooned PDF
              </button>
              <button type="button" className="primary" disabled={busy} onClick={exportInspectionPlanFromWindow}>
                Export Inspection Plan
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => templateInputRef.current?.click()}
              >
                {activeDrawing.template_filename ? `Template: ${activeDrawing.template_filename}` : "Upload Excel Template"}
              </button>
              <input
                ref={templateInputRef}
                type="file"
                accept=".xlsx"
                style={{ display: "none" }}
                onChange={(e) => {
                  handleUploadTemplate(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
            </>
          )}
          {!isPopupWindow && (
            <>
              <select
                aria-label="Select active drawing"
                style={{ width: "auto", minWidth: "210px" }}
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
              <button type="button" className="secondary" onClick={onOpenLibrary}>
                Drawing Library
              </button>
            </>
          )}
          {isPopupWindow && onClosePopup && (
            <button type="button" className="secondary" onClick={onClosePopup}>
              Close Window
            </button>
          )}
        </div>
      </div>

      {!activeDrawing ? (
        <div className="sheet pad">
          <p className="muted">Select or upload a drawing to begin ballooning.</p>
        </div>
      ) : (
        <div className="workspace-extract">
          <div className="sheet viewer-card">
            <div className="viewer-bar">
              <div className="viewer-group">
                <button
                  type="button"
                  className={`tool-btn ${interactionMode === "drag_balloon" ? "active" : ""}`}
                  onClick={() => setInteractionMode("drag_balloon")}
                >
                  Move Balloons
                </button>
                <button
                  type="button"
                  className={`tool-btn ${interactionMode === "crop_ocr" ? "active" : ""}`}
                  onClick={() => {
                    setInteractionMode("crop_ocr");
                    setPendingPoint(null);
                  }}
                >
                  Drag-Select Auto-OCR
                </button>
                <button
                  type="button"
                  className={`tool-btn ${interactionMode === "place_balloon" ? "active" : ""}`}
                  onClick={() => {
                    setInteractionMode("place_balloon");
                    setPendingPoint(null);
                  }}
                >
                  + Manual Balloon
                </button>
                <button type="button" className="tool-btn" disabled={busy} onClick={renumberSequential}>
                  Renumber 1â€¦N
                </button>
                <button type="button" className="tool-btn" disabled={busy} onClick={reExtractAndBalloon}>
                  Auto-Extract All
                </button>
              </div>

              <div className="viewer-group">
                <label style={{ flexDirection: "row", alignItems: "center", gap: ".35rem", margin: 0, fontSize: ".8rem" }}>
                  Size
                  <input
                    type="range"
                    min="18"
                    max="42"
                    value={balloonSize}
                    onChange={(e) => handleSizeChange(e.target.value)}
                    style={{ width: "64px", padding: 0 }}
                  />
                </label>
                <button type="button" className="tool-btn" onClick={() => setShowBoxes((b) => !b)}>
                  {showBoxes ? "Hide Boxes" : "Show Boxes"}
                </button>
                <button type="button" className="tool-btn" onClick={() => setZoom((z) => Math.max(0.5, +(z - 0.25).toFixed(2)))}>
                  âˆ’
                </button>
                <span className="zoom-readout">{Math.round(zoom * 100)}%</span>
                <button type="button" className="tool-btn" onClick={() => setZoom((z) => Math.min(3, +(z + 0.25).toFixed(2)))}>
                  +
                </button>
              </div>
            </div>

            {pendingPoint && (
              <form
                onSubmit={createPlacedBalloon}
                style={{
                  display: "flex",
                  gap: ".5rem",
                  flexWrap: "wrap",
                  alignItems: "center",
                  padding: ".55rem .75rem",
                  background: "#FBF3F1",
                  borderBottom: "1px solid #E5B8B2",
                }}
              >
                <strong style={{ fontSize: ".85rem" }}>Balloon #{dims.length + 1}:</strong>
                <input
                  className="mini-input"
                  style={{ width: "62px" }}
                  type="number"
                  min="1"
                  value={newQty}
                  onChange={(e) => setNewQty(e.target.value)}
                  title="Quantity (e.g. 2 for 2X)"
                />
                <select
                  className="mini-input"
                  style={{ width: "auto" }}
                  value={newType}
                  onChange={(e) => setNewType(e.target.value)}
                >
                  {Object.entries(DIM_TYPE_LABELS).map(([k, l]) => (
                    <option key={k} value={k}>
                      {l}
                    </option>
                  ))}
                </select>
                <input
                  className="mini-input"
                  style={{ width: "160px" }}
                  value={newCallout}
                  onChange={(e) => setNewCallout(e.target.value)}
                  placeholder="Dimension e.g. Ã˜20 or 20"
                  autoFocus
                  required
                />
                <button type="submit" className="primary" style={{ padding: ".3rem .7rem" }} disabled={busy}>
                  Add
                </button>
                <button type="button" className="link" onClick={() => setPendingPoint(null)}>
                  Cancel
                </button>
              </form>
            )}

            <div
              className={`viewer-stage ${interactionMode === "crop_ocr" || interactionMode === "place_balloon" ? "placing" : ""}`}
              style={{ overflow: "auto", padding: ".75rem" }}
              onMouseMove={onStageMouseMove}
              onMouseUp={onStageMouseUp}
              onMouseLeave={onStageMouseUp}
            >
              {previewUrl ? (
                <div
                  ref={canvasRef}
                  className="sheet-canvas"
                  onMouseDown={onCanvasMouseDown}
                  style={{
                    width: `${zoom * 100}%`,
                    maxWidth: zoom === 1 ? "100%" : "none",
                  }}
                >
                  <img
                    src={previewUrl}
                    alt="Ballooned engineering drawing"
                    style={{ width: "100%", height: "auto" }}
                  />

                  {/* Leader lines connecting dimension boxes to balloon circles */}
                  <svg
                    viewBox="0 0 100 100"
                    preserveAspectRatio="none"
                    style={{
                      position: "absolute",
                      inset: 0,
                      width: "100%",
                      height: "100%",
                      pointerEvents: "none",
                    }}
                  >
                    {pageDims.map((d) => {
                      if (
                        d.bbox_x === null ||
                        d.bbox_y === null ||
                        d.balloon_x === null ||
                        d.balloon_y === null
                      ) {
                        return null;
                      }
                      const bx1 = (d.bbox_x + (d.bbox_w || 0.03)) * 100;
                      const byMid = (d.bbox_y + (d.bbox_h || 0.02) / 2) * 100;
                      const cx = d.balloon_x * 100;
                      const cy = d.balloon_y * 100;
                      const strokeCol = d.verified ? "#2F7D5B" : "#C93A28";
                      return (
                        <line
                          key={`ln-${d.id}`}
                          x1={bx1}
                          y1={byMid}
                          x2={cx}
                          y2={cy}
                          stroke={strokeCol}
                          strokeWidth="0.22"
                        />
                      );
                    })}
                  </svg>

                  {pageDims.map((d) => (
                    <div key={d.id}>
                      {showBoxes && d.bbox_x !== null && d.bbox_y !== null && (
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
                          onMouseDown={(e) => onBalloonMouseDown(e, d)}
                          title={`#${d.item_no}: ${(d.quantity || 1) > 1 ? `${d.quantity}x ` : ""}${d.nominal_text || d.raw_text}`}
                          style={{
                            left: `${d.balloon_x * 100}%`,
                            top: `${d.balloon_y * 100}%`,
                            width: `${balloonSize}px`,
                            height: `${balloonSize}px`,
                            fontSize: `${Math.max(10, Math.round(balloonSize * 0.46))}px`,
                          }}
                        >
                          {d.item_no}
                        </div>
                      )}
                    </div>
                  ))}

                  {activeCropRect && (
                    <div
                      className="crop-box-live"
                      style={{
                        left: `${activeCropRect.left}%`,
                        top: `${activeCropRect.top}%`,
                        width: `${activeCropRect.width}%`,
                        height: `${activeCropRect.height}%`,
                      }}
                    />
                  )}
                </div>
              ) : (
                <div className="viewer-empty">Loading drawing sheetâ€¦</div>
              )}
            </div>
          </div>

          <div className="sheet pad">
            <div className="page-head" style={{ marginBottom: ".5rem" }}>
              <h2 style={{ margin: 0 }}>Ballooned Dimension & Note Table ({dims.length})</h2>
              {(activeDrawing.page_count || 1) > 1 && (
                <div className="viewer-group">
                  <button type="button" className="tool-btn" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                    Prev Page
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
                    Next Page
                  </button>
                </div>
              )}
            </div>

            <p className="muted" style={{ fontSize: ".83rem", marginTop: 0 }}>
              Use <strong>Drag-Select Auto-OCR</strong> to drag a box over any uncaptured dimension or noteâ€”OCR runs automatically and adds it with a sequential balloon.
            </p>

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

            {dims.length === 0 ? (
              <p className="muted">
                No balloons yet. Click <strong>Auto-Extract All</strong> above the drawing to capture all dimensions and notes automatically.
              </p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Balloon</th>
                    <th>Qty</th>
                    <th>Type</th>
                    <th>Dimension / Note</th>
                    <th>Tolerance</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {dims.map((d) => (
                    <tr
                      key={d.id}
                      onClick={() => {
                        setSelectedId(d.id);
                        if (d.page_no !== page) setPage(d.page_no);
                      }}
                      className={selectedId === d.id ? "row-on" : ""}
                    >
                      <td>
                        <span className={`balloon-sm ${d.verified ? "ok" : ""}`}>{d.item_no}</span>
                      </td>
                      <td className="num">{d.quantity || 1}x</td>
                      <td>
                        <span className="badge">{DIM_TYPE_LABELS[d.dim_type] || d.dim_type}</span>
                      </td>
                      <td>
                        <strong>{d.nominal_text || d.raw_text}</strong>
                        {d.unit && d.dim_type !== "note" && d.dim_type !== "angle" ? ` ${d.unit}` : ""}
                        {d.zone_or_note && (
                          <div className="muted" style={{ fontSize: ".75rem" }}>
                            {d.zone_or_note}
                          </div>
                        )}
                      </td>
                      <td>
                        {d.upper_tol !== null && d.lower_tol !== null
                          ? `+${d.upper_tol} / ${d.lower_tol}`
                          : d.tol_source || "â€”"}
                      </td>
                      <td className="acts" onClick={(e) => e.stopPropagation()}>
                        <button className="link danger" onClick={() => deleteItem(d)}>
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
