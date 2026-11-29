import { useEffect, useState } from "react";
import { api, getToken, setToken } from "./api.js";
import Login from "./pages/Login.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Settings from "./pages/Settings.jsx";
import NewDrawing from "./pages/NewDrawing.jsx";
import DrawingLibrary from "./pages/DrawingLibrary.jsx";
import DimensionExtraction from "./pages/DimensionExtraction.jsx";
import BalloonWorkspace from "./pages/BalloonWorkspace.jsx";
import ToleranceManagement from "./pages/ToleranceManagement.jsx";
import InspectionPlan from "./pages/InspectionPlan.jsx";
import InstrumentDatabase from "./pages/InstrumentDatabase.jsx";
import Reports from "./pages/Reports.jsx";
import RevisionComparison from "./pages/RevisionComparison.jsx";

export const MODULES = [
  { id: "dashboard", label: "Dashboard", live: true },
  { id: "new", label: "New Drawing", phase: 2, live: true },
  { id: "library", label: "Drawing Library", phase: 2, live: true },
  { id: "extraction", label: "AI Dimension Extraction", phase: 3, live: true },
  { id: "balloon", label: "Ballooning Workspace", phase: 4, live: true },
  { id: "tolerance", label: "Tolerance Management", phase: 5, live: true },
  { id: "plan", label: "Inspection Plan", phase: 6, live: true },
  { id: "instruments", label: "Instrument Database", phase: 6, live: true },
  { id: "revisions", label: "Revision Comparison", phase: 8, live: true },
  { id: "reports", label: "Reports", phase: 7, live: true },
  { id: "settings", label: "Settings", live: true },
];

export default function App() {
  const [user, setUser] = useState(null);
  const [booting, setBooting] = useState(!!getToken());
  const [page, setPage] = useState("dashboard");
  const [menu, setMenu] = useState(false);

  const [activeDrawing, setActiveDrawing] = useState(null);
  const [revisionParent, setRevisionParent] = useState(null);

  const [balloonWindowOpen, setBalloonWindowOpen] = useState(false);
  const [autoExtractOnWindow, setAutoExtractOnWindow] = useState(false);


  useEffect(() => {
    const m = window.location.hash.match(/^#balloon-studio\/(\d+)$/);
    if (m && user && !booting) {
      const targetId = Number(m[1]);
      if (window.history && window.history.replaceState) {
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      } else {
        window.location.hash = "";
      }
      api(`/drawings/${targetId}`)
        .then((d) => {
          if (d && d.id) {
            setActiveDrawing(d);
            setAutoExtractOnWindow(false);
            setBalloonWindowOpen(true);
          }
        })
        .catch(() => {
          setBalloonWindowOpen(false);
        });
    }
  }, [user, booting]);

  useEffect(() => {
    if (getToken()) {
      api("/auth/me").then(setUser).catch(() => setToken(null)).finally(() => setBooting(false));
    }
    const out = () => setUser(null);
    window.addEventListener("qlens-signout", out);
    return () => window.removeEventListener("qlens-signout", out);
  }, []);

  if (booting) return <div className="boot">Loading…</div>;
  if (!user) return <Login onSignedIn={setUser} />;

  const signOut = () => {
    setToken(null);
    setUser(null);
    setPage("dashboard");
    setActiveDrawing(null);
    setRevisionParent(null);
    setBalloonWindowOpen(false);
  };

  function openDrawingInWorkspace(drawing) {
    setRevisionParent(null);
    setActiveDrawing(drawing);
    setPage("new");
  }

  function openDrawingInExtraction(drawing) {
    setRevisionParent(null);
    setActiveDrawing(drawing);
    setPage("extraction");
  }

  function openBalloonWindowForDrawing(drawing, opts = {}) {
    setRevisionParent(null);
    setActiveDrawing(drawing);
    setAutoExtractOnWindow(Boolean(opts.autoExtract));
    setBalloonWindowOpen(true);
  }

  function startNewRevision(parentDrawing) {
    setActiveDrawing(null);
    setRevisionParent(parentDrawing);
    setPage("new");
  }

  return (
    <div className="shell">
      <button className="menu-btn" onClick={() => setMenu(!menu)} aria-label="Toggle navigation">Menu</button>
      <nav className={`side ${menu ? "open" : ""}`} aria-label="Modules">
        <div className="brand"><span className="samx-nav-brand"><img src="/logo.png" alt="SAMX QA LENSE" className="samx-nav-logo" /></span></div>
        <ul>
          {MODULES.map((m, i) => (
            <li key={m.id}>
              <button className={page === m.id ? "nav on" : "nav"} onClick={() => { setPage(m.id); setMenu(false); }}>
                <span className="balloon">{i + 1}</span>
                <span className="nav-label">{m.label}</span>
              </button>
            </li>
          ))}
        </ul>
        <div className="who">
          <div><strong>{user.full_name || user.username}</strong><span>{user.role === "admin" ? "Admin" : "Inspector"}</span></div>
          <button className="link" onClick={signOut}>Sign out</button>
        </div>
      </nav>
      <main className="main">
        {page === "dashboard" && <Dashboard user={user} onNavigate={setPage} />}
        {page === "new" && (
          <NewDrawing
            activeDrawing={activeDrawing}
            revisionParent={revisionParent}
            onClearRevisionParent={() => setRevisionParent(null)}
            onSaved={(d) => setActiveDrawing(d)}
            onOpenLibrary={() => setPage("library")}
            onOpenExtraction={openDrawingInExtraction}
            onOpenBalloonWindow={openBalloonWindowForDrawing}
          />
        )}
        {page === "library" && (
          <DrawingLibrary
            user={user}
            activeDrawing={activeDrawing}
            onOpenDrawing={openDrawingInWorkspace}
            onExtractDrawing={openDrawingInExtraction}
            onBalloonDrawing={(d) => openBalloonWindowForDrawing(d, { autoExtract: false })}
            onCompareDrawing={(d) => {
              setActiveDrawing(d);
              setPage("revisions");
            }}
            onNewRevision={startNewRevision}
            onNewDrawing={() => {
              setActiveDrawing(null);
              setRevisionParent(null);
              setPage("new");
            }}
          />
        )}
        {page === "extraction" && (
          <DimensionExtraction
            activeDrawing={activeDrawing}
            onSelectDrawing={(d) => setActiveDrawing(d)}
            onOpenLibrary={() => setPage("library")}
            onOpenBalloons={(d) => openBalloonWindowForDrawing(d, { autoExtract: false })}
          />
        )}
        {page === "balloon" && (
          <BalloonWorkspace
            activeDrawing={activeDrawing}
            onSelectDrawing={(d) => setActiveDrawing(d)}
            onOpenLibrary={() => setPage("library")}
          />
        )}
        {page === "tolerance" && (
          <ToleranceManagement
            activeDrawing={activeDrawing}
            onSelectDrawing={(d) => setActiveDrawing(d)}
            onOpenLibrary={() => setPage("library")}
          />
        )}
        {page === "plan" && (
          <InspectionPlan
            activeDrawing={activeDrawing}
            onSelectDrawing={(d) => setActiveDrawing(d)}
            onOpenLibrary={() => setPage("library")}
            onOpenInstruments={() => setPage("instruments")}
            onOpenReports={() => setPage("reports")}
          />
        )}
        {page === "instruments" && <InstrumentDatabase />}
        {page === "revisions" && (
          <RevisionComparison
            activeDrawing={activeDrawing}
            onSelectDrawing={(d) => setActiveDrawing(d)}
            onOpenLibrary={() => setPage("library")}
          />
        )}
        {page === "reports" && (
          <Reports
            activeDrawing={activeDrawing}
            onSelectDrawing={(d) => setActiveDrawing(d)}
            onOpenLibrary={() => setPage("library")}
          />
        )}
        {page === "settings" && <Settings user={user} onUser={setUser} />}

        {balloonWindowOpen && activeDrawing && (
          <div
            className="balloon-window-backdrop"
            role="dialog"
            aria-modal="true"
            aria-label="Ballooning and Export Window"
          >
            <div className="balloon-window-shell">
              <BalloonWorkspace
                activeDrawing={activeDrawing}
                onSelectDrawing={(d) => setActiveDrawing(d)}
                onOpenLibrary={() => {
                  setBalloonWindowOpen(false);
                  setPage("library");
                }}
                isPopupWindow={true}
                autoExtractOnOpen={autoExtractOnWindow}
                onClosePopup={() => setBalloonWindowOpen(false)}
              />
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
