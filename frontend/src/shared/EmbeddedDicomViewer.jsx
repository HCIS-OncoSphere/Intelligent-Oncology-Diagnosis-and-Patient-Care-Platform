// Reusable embedded Cornerstone3D DICOM viewer container.
// Fetches /imaging/studies/<id>/viewer-config/ and renders an interactive StackViewport
// with Window/Level, Zoom, Pan, Rotate (free + 90°), Stack Scroll, Length measurement, and Reset.
import { useEffect, useId, useRef, useState } from "react";
import { Enums, RenderingEngine } from "@cornerstonejs/core";
import {
  Enums as ToolsEnums,
  LengthTool,
  PanTool,
  PlanarRotateTool,
  StackScrollTool,
  ToolGroupManager,
  WindowLevelTool,
  ZoomTool,
} from "@cornerstonejs/tools";
import { api } from "../api.js";
import { ensureCornerstoneInit, fetchSeriesImageIds } from "./cornerstoneInit.js";
import { Icon } from "./Icon.jsx";
import { Msg, errorText } from "./ui.jsx";

const MODALITY = { CT: "CT", MR: "MRI", PT: "PET", CR: "X-ray", US: "Ultrasound", OT: "Other" };

const TOOLS = [
  { id: WindowLevelTool.toolName, label: "W/L", title: "Window / Level (brightness & contrast)" },
  { id: ZoomTool.toolName, label: "Zoom", title: "Zoom in / out" },
  { id: PanTool.toolName, label: "Pan", title: "Pan image" },
  { id: PlanarRotateTool.toolName, label: "Rotate", title: "Free rotate" },
  { id: StackScrollTool.toolName, label: "Scroll", title: "Scroll slices" },
  { id: LengthTool.toolName, label: "Length", title: "Measure distance", clinicianOnly: true },
];

export function EmbeddedDicomViewer({
  study,
  readOnly = false,
  overlays = [],
  activeSlice = null,
  onClose = null,
  onSliceChange = null,
  fullScreen = false,
}) {
  const uid = useId().replace(/:/g, "");
  const engineId = `onco-engine-${uid}`;
  const viewportId = `onco-vp-${uid}`;
  const toolGroupId = `onco-tg-${uid}`;

  const viewportRef = useRef(null);
  const engineRef = useRef(null);

  const [cfg, setCfg] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState(null);
  const [selectedSeries, setSelectedSeries] = useState(0);
  const [showOverlays, setShowOverlays] = useState(true);
  const [showMeta, setShowMeta] = useState(false);

  const [activeTool, setActiveTool] = useState(WindowLevelTool.toolName);
  const [stackState, setStackState] = useState({ loading: false, total: 0, index: 0, error: null });

  // 1. Load viewer-config from Django backend
  useEffect(() => {
    if (!study?.id) {
      setCfg(null);
      setErr(null);
      return;
    }
    let active = true;
    setLoading(true);
    setErr(null);
    setSelectedSeries(0);
    api(`/imaging/studies/${study.id}/viewer-config/`)
      .then((res) => { if (active) setCfg(res); })
      .catch((e) => { if (active) { setCfg(null); setErr({ ok: false, text: errorText(e) }); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [study?.id]);

  const effectiveReadOnly = readOnly || cfg?.read_only;
  const seriesList = study?.series || [];
  const activeSeriesUid = cfg?.series_uids?.[selectedSeries] || seriesList[selectedSeries]?.orthanc_series_uid || null;
  const activeStudyUid = cfg?.study_uid || study?.orthanc_study_uid || null;
  const dicomwebRoot = cfg?.dicomweb_root || null;

  // 2. Initialize Cornerstone3D & load stack when study/series/config changes
  useEffect(() => {
    const element = viewportRef.current;
    if (!element || !dicomwebRoot || !activeStudyUid || loading || err) return;

    let cancelled = false;
    const onNewImage = (evt) => {
      const idx = evt.detail?.imageIdIndex ?? 0;
      setStackState((prev) => ({ ...prev, index: idx }));
      onSliceChange?.(idx);
    };

    (async () => {
      setStackState({ loading: true, total: 0, index: 0, error: null });
      try {
        await ensureCornerstoneInit();
        if (cancelled) return;

        let engine = engineRef.current;
        if (!engine) {
          engine = new RenderingEngine(engineId);
          engineRef.current = engine;
        }
        engine.enableElement({
          viewportId,
          type: Enums.ViewportType.STACK,
          element,
        });

        let tg = ToolGroupManager.getToolGroup(toolGroupId);
        if (!tg) {
          tg = ToolGroupManager.createToolGroup(toolGroupId);
          for (const t of TOOLS) tg.addTool(t.id);
          tg.addViewport(viewportId, engineId);
          tg.setToolActive(WindowLevelTool.toolName, {
            bindings: [{ mouseButton: ToolsEnums.MouseBindings.Primary }],
          });
          tg.setToolActive(PanTool.toolName, {
            bindings: [{ mouseButton: ToolsEnums.MouseBindings.Auxiliary }],
          });
          tg.setToolActive(ZoomTool.toolName, {
            bindings: [{ mouseButton: ToolsEnums.MouseBindings.Secondary }],
          });
          tg.setToolActive(StackScrollTool.toolName, {
            bindings: [{ mouseButton: ToolsEnums.MouseBindings.Wheel }],
          });
        }

        element.addEventListener(Enums.Events.STACK_NEW_IMAGE, onNewImage);

        const imageIds = await fetchSeriesImageIds({
          dicomwebRoot,
          studyUid: activeStudyUid,
          seriesUid: activeSeriesUid,
        });
        if (cancelled) return;

        if (imageIds.length === 0) {
          setStackState({
            loading: false,
            total: 0,
            index: 0,
            error: "No DICOM instances found in Orthanc for this study/series yet.",
          });
          return;
        }

        const initialIdx =
          activeSlice != null && activeSlice >= 0 && activeSlice < imageIds.length ? activeSlice : 0;
        const viewport = engine.getViewport(viewportId);
        await viewport.setStack(imageIds, initialIdx);
        viewport.render();
        setStackState({ loading: false, total: imageIds.length, index: initialIdx, error: null });
      } catch (e) {
        if (!cancelled) {
          setStackState({
            loading: false,
            total: 0,
            index: 0,
            error: e?.message || "Failed to load DICOM images from Orthanc.",
          });
        }
      }
    })();

    return () => {
      cancelled = true;
      element.removeEventListener(Enums.Events.STACK_NEW_IMAGE, onNewImage);
    };
  }, [dicomwebRoot, activeStudyUid, activeSeriesUid, loading, err, engineId, viewportId, toolGroupId]);

  // 3. Cleanup RenderingEngine and ToolGroup on unmount
  useEffect(() => {
    return () => {
      try { ToolGroupManager.destroyToolGroup(toolGroupId); } catch {}
      try { engineRef.current?.destroy(); } catch {}
      engineRef.current = null;
    };
  }, [toolGroupId]);

  // 4. Sync external activeSlice prop (e.g. clicking an AI finding)
  useEffect(() => {
    if (activeSlice == null || stackState.total === 0) return;
    const viewport = engineRef.current?.getViewport(viewportId);
    if (!viewport) return;
    const clamped = Math.max(0, Math.min(stackState.total - 1, activeSlice));
    if (viewport.getCurrentImageIdIndex() !== clamped) {
      viewport.setImageIdIndex(clamped);
    }
  }, [activeSlice, stackState.total, viewportId]);

  // 5. Switch primary mouse tool
  const selectTool = (toolName) => {
    const tg = ToolGroupManager.getToolGroup(toolGroupId);
    if (tg) {
      for (const t of TOOLS) {
        if (t.id !== StackScrollTool.toolName) {
          tg.setToolPassive(t.id);
        }
      }
      tg.setToolActive(toolName, {
        bindings: [{ mouseButton: ToolsEnums.MouseBindings.Primary }],
      });
      if (toolName !== PanTool.toolName) {
        tg.setToolActive(PanTool.toolName, {
          bindings: [{ mouseButton: ToolsEnums.MouseBindings.Auxiliary }],
        });
      }
      if (toolName !== ZoomTool.toolName) {
        tg.setToolActive(ZoomTool.toolName, {
          bindings: [{ mouseButton: ToolsEnums.MouseBindings.Secondary }],
        });
      }
    }
    setActiveTool(toolName);
  };

  const rotate90 = () => {
    const viewport = engineRef.current?.getViewport(viewportId);
    if (!viewport) return;
    const { rotation = 0 } = viewport.getProperties();
    viewport.setProperties({ rotation: (rotation + 90) % 360 });
    viewport.render();
  };

  const resetView = () => {
    const viewport = engineRef.current?.getViewport(viewportId);
    if (!viewport) return;
    viewport.resetCamera();
    viewport.resetProperties();
    viewport.render();
  };

  const goToSlice = (idx) => {
    const viewport = engineRef.current?.getViewport(viewportId);
    if (!viewport || stackState.total === 0) return;
    const clamped = Math.max(0, Math.min(stackState.total - 1, Number(idx)));
    viewport.setImageIdIndex(clamped);
  };

  if (!study) {
    return (
      <div className="dv-shell dv-empty">
        <Icon name="image" size={32} />
        <strong>No study selected</strong>
        <p className="hint">Select an imaging study above to load it in the embedded DICOM viewer.</p>
      </div>
    );
  }

  return (
    <section className={`dv-shell${fullScreen ? " dv-fullscreen" : ""}`} aria-label="Embedded DICOM viewer">
      <header className="dv-bar">
        <div className="dv-title">
          <Icon name="image" size={18} />
          <strong>{MODALITY[study.modality] || study.modality} · {study.body_part || "Imaging study"}</strong>
          <small>{study.study_date}{study.description ? ` · ${study.description}` : ""}</small>
          {effectiveReadOnly && <span className="dv-ro-pill">Read-only</span>}
        </div>
        <div className="dv-tools">
          {!effectiveReadOnly && !fullScreen && study?.id && (
            <button
              type="button"
              className="sm"
              onClick={() => window.open(`/dicom-viewer?study=${study.id}`, "_blank", "noopener")}
              title="Open in full browser tab"
            >
              Full tab
            </button>
          )}
          {overlays.length > 0 && (
            <button
              type="button"
              className={`sm ${showOverlays ? "primary" : ""}`}
              onClick={() => setShowOverlays((v) => !v)}
            >
              {showOverlays ? "Hide AI boxes" : "Show AI boxes"} ({overlays.length})
            </button>
          )}
           {!effectiveReadOnly && (
            <button
              type="button"
              className="sm"
              onClick={() => setShowMeta((v) => !v)}
              aria-expanded={showMeta}
            >
              {showMeta ? "Hide DICOM config" : "DICOM config"}
            </button>
          )}
          {onClose && (
            <button type="button" className="sm ghost" onClick={onClose} aria-label="Close viewer">
              <Icon name="x" size={16} />
            </button>
          )}
        </div>
      </header>

      <div className="dv-toolbar" role="toolbar" aria-label="Viewer tools">
        <div className="dv-tool-group">
          {TOOLS.filter((t) => !(effectiveReadOnly && t.clinicianOnly)).map((t) => (
            <button
              key={t.id}
              type="button"
              title={t.title}
              className={`sm${activeTool === t.id ? " active" : ""}`}
              onClick={() => selectTool(t.id)}
            >
              {t.label}
            </button>
          ))}
          <button type="button" className="sm" title="Rotate 90° clockwise" onClick={rotate90}>
            90°
          </button>
          <button type="button" className="sm" title="Reset zoom, pan, rotation & W/L" onClick={resetView}>
            Reset
          </button>
        </div>

        {stackState.total > 1 && (
          <label className="dv-slice-ctrl">
            <span>Slice {stackState.index + 1} / {stackState.total}</span>
            <input
              type="range"
              min={0}
              max={stackState.total - 1}
              value={stackState.index}
              onChange={(e) => goToSlice(e.target.value)}
            />
          </label>
        )}
      </div>

      {seriesList.length > 0 && (
        <div className="dv-series" role="tablist" aria-label="Series">
          {seriesList.map((s, idx) => (
            <button
              key={s.id || s.orthanc_series_uid}
              type="button"
              role="tab"
              aria-selected={selectedSeries === idx}
              className={`sm${selectedSeries === idx ? " active" : ""}`}
              onClick={() => setSelectedSeries(idx)}
            >
              Series {idx + 1} · {s.modality} ({s.num_instances} slices)
            </button>
          ))}
        </div>
      )}

      <div className="dv-stage">
        {loading ? (
          <div className="dv-status">Loading viewer configuration…</div>
        ) : err ? (
          <div className="dv-status"><Msg m={err} /></div>
        ) : (
          <div className="dv-viewport-wrap">
            <div
              ref={viewportRef}
              className="dv-viewport"
              onContextMenu={(e) => e.preventDefault()}
            />

            {(stackState.loading || stackState.error) && (
              <div className="dv-center-note dv-center-overlay">
                <Icon name="layers" size={30} />
                <strong>{stackState.loading ? "Loading DICOM series…" : "DICOMweb status"}</strong>
                <p>{stackState.loading ? `Fetching from ${dicomwebRoot}` : stackState.error}</p>
              </div>
            )}

            <div className="dv-corner dv-tl">
              <span>{study.patient_name || "Patient"}</span>
              <span>{study.patient_mrn || ""}</span>
            </div>
            <div className="dv-corner dv-tr">
              <span>{MODALITY[study.modality] || study.modality} · {study.body_part || "—"}</span>
              <span>{study.study_date}</span>
            </div>

            {showOverlays && overlays.length > 0 && (
              <svg className="dv-overlay-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="AI finding overlays">
                {overlays.map((box, i) => (
                  <g key={box.id || i}>
                    <rect
                      x={box.x}
                      y={box.y}
                      width={box.w}
                      height={box.h}
                      className="dv-overlay-rect"
                    />
                    <text x={box.x + 1} y={Math.max(4, box.y - 1.2)} className="dv-overlay-label">
                      {box.label}{box.confidence != null ? ` ${Math.round(box.confidence * 100)}%` : ""}
                    </text>
                  </g>
                ))}
              </svg>
            )}

            <div className="dv-corner dv-bl">
              <span>
                {stackState.total > 0
                  ? `Slice ${stackState.index + 1}/${stackState.total}`
                  : `Series: ${seriesList.length || cfg?.series_uids?.length || 0}`}
              </span>
            </div>
            <div className="dv-corner dv-br">
              <span>{effectiveReadOnly ? "READ-ONLY" : "CLINICIAN VIEW"}</span>
            </div>
          </div>
        )}
      </div>

      {!effectiveReadOnly && showMeta && cfg && (
        <pre className="dv-meta">{JSON.stringify(cfg, null, 2)}</pre>
      )}
    </section>
  );
}
