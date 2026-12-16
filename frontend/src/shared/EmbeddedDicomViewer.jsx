// Reusable embedded Cornerstone3D DICOM viewer container.
// Fetches /imaging/studies/<id>/viewer-config/ and supports:
// - 2D StackViewport (Window/Level, Zoom, Pan, Rotate, Stack Scroll, Length, AI Overlays)
// - 3-Plane MPR (Axial, Coronal, Sagittal ORTHOGRAPHIC viewports with synchronized Crosshairs)
// - 3D Volume Rendering (VOLUME_3D viewport with TrackballRotate & modality presets)
// - MPR + 3D Quad View (2x2 layout combining all 3 MPR planes and 3D Volume)
import { useEffect, useId, useRef, useState } from "react";
import {
  CONSTANTS,
  Enums,
  RenderingEngine,
  cache,
  getRenderingEngine,
  imageLoader,
  setVolumesForViewports,
  utilities,
  volumeLoader,
} from "@cornerstonejs/core";
import {
  AngleTool,
  ArrowAnnotateTool,
  BidirectionalTool,
  CrosshairsTool,
  EllipticalROITool,
  Enums as ToolsEnums,
  EraserTool,
  LengthTool,
  OrientationMarkerTool,
  PanTool,
  PlanarRotateTool,
  ProbeTool,
  RectangleROITool,
  StackScrollTool,
  SynchronizerManager,
  ToolGroupManager,
  TrackballRotateTool,
  WindowLevelTool,
  ZoomTool,
  annotation,
} from "@cornerstonejs/tools";
import { api } from "../api.js";
import { ensureCornerstoneInit, fetchSeriesImageIds } from "./cornerstoneInit.js";
import { Icon } from "./Icon.jsx";
import { Msg, errorText } from "./ui.jsx";

const MODALITY = { CT: "CT", MR: "MRI", PT: "PET", CR: "X-ray", US: "Ultrasound", OT: "Other" };

const VIEW_MODES = [
  { id: "stack", icon: "square", title: "2D Stack — Single slice view" },
  { id: "mpr", icon: "columns", title: "MPR (3-Plane) — Axial, Coronal & Sagittal" },
  { id: "mpr3d", icon: "grid", title: "MPR + 3D — 3-Plane MPR with 3D Volume" },
  { id: "3d", icon: "box", title: "3D Volume — Interactive 3D rendering" },
];

const STACK_TOOLS = [
  { id: WindowLevelTool.toolName, icon: "contrast", title: "Window / Level (brightness & contrast)" },
  { id: ZoomTool.toolName, icon: "zoomIn", title: "Zoom in / out" },
  { id: PanTool.toolName, icon: "move", title: "Pan image" },
  { id: PlanarRotateTool.toolName, icon: "rotateCw", title: "Free rotate" },
  { id: StackScrollTool.toolName, icon: "layers", title: "Scroll slices" },
  { id: LengthTool.toolName, icon: "ruler", title: "Measure length", clinicianOnly: true },
  { id: BidirectionalTool.toolName, icon: "bidirectional", title: "Bidirectional RECIST measurement", clinicianOnly: true },
  { id: AngleTool.toolName, icon: "angle", title: "Measure angle", clinicianOnly: true },
  { id: EllipticalROITool.toolName, icon: "circle", title: "Elliptical ROI", clinicianOnly: true },
  { id: RectangleROITool.toolName, icon: "rectRoi", title: "Rectangle ROI", clinicianOnly: true },
  { id: ArrowAnnotateTool.toolName, icon: "arrowNote", title: "Arrow text annotation", clinicianOnly: true },
  { id: ProbeTool.toolName, icon: "probe", title: "Pixel probe (HU / intensity)", clinicianOnly: true },
  { id: EraserTool.toolName, icon: "eraser", title: "Erase annotation", clinicianOnly: true },
];

const MPR_TOOLS = [
  { id: CrosshairsTool.toolName, icon: "crosshair", title: "Synchronized 3-plane crosshairs" },
  { id: WindowLevelTool.toolName, icon: "contrast", title: "Window / Level (brightness & contrast)" },
  { id: ZoomTool.toolName, icon: "zoomIn", title: "Zoom in / out" },
  { id: PanTool.toolName, icon: "move", title: "Pan image" },
  { id: StackScrollTool.toolName, icon: "layers", title: "Scroll slices" },
  { id: LengthTool.toolName, icon: "ruler", title: "Measure length", clinicianOnly: true },
  { id: BidirectionalTool.toolName, icon: "bidirectional", title: "Bidirectional RECIST measurement", clinicianOnly: true },
  { id: AngleTool.toolName, icon: "angle", title: "Measure angle", clinicianOnly: true },
  { id: EllipticalROITool.toolName, icon: "circle", title: "Elliptical ROI", clinicianOnly: true },
  { id: RectangleROITool.toolName, icon: "rectRoi", title: "Rectangle ROI", clinicianOnly: true },
  { id: ArrowAnnotateTool.toolName, icon: "arrowNote", title: "Arrow text annotation", clinicianOnly: true },
  { id: ProbeTool.toolName, icon: "probe", title: "Pixel probe (HU / intensity)", clinicianOnly: true },
  { id: EraserTool.toolName, icon: "eraser", title: "Erase annotation", clinicianOnly: true },
];

// Only clinician measurement/annotation tools are persisted. Tools like Crosshairs keep
// live DOM elements in their annotation state, which cannot (and should not) be saved.
const SAVABLE_TOOL_NAMES = new Set(
  STACK_TOOLS.filter((t) => t.clinicianOnly && t.id !== EraserTool.toolName).map((t) => t.id)
);

function isSavableAnnotation(ann) {
  return Boolean(ann?.annotationUID && SAVABLE_TOOL_NAMES.has(ann?.metadata?.toolName));
}

// JSON-safe deep copy that drops DOM nodes, functions and circular references
// (shared, non-circular references are kept).
function toPlainJson(value, ancestors = new Set()) {
  if (value === null || typeof value !== "object") {
    if (typeof value === "function" || typeof value === "symbol" || typeof value === "undefined") return undefined;
    if (typeof value === "number" && !Number.isFinite(value)) return null;
    return value;
  }
  if (typeof Node !== "undefined" && value instanceof Node) return undefined;
  if (ancestors.has(value)) return undefined;
  if (ArrayBuffer.isView(value)) return Array.from(value);
  if (typeof value.toJSON === "function") return toPlainJson(value.toJSON(), ancestors);
  ancestors.add(value);
  let out;
  if (Array.isArray(value)) {
    out = value.map((v) => {
      const c = toPlainJson(v, ancestors);
      return c === undefined ? null : c;
    });
  } else {
    out = {};
    for (const [k, v] of Object.entries(value)) {
      const c = toPlainJson(v, ancestors);
      if (c !== undefined) out[k] = c;
    }
  }
  ancestors.delete(value);
  return out;
}

const VOLUME_PRESETS =(CONSTANTS?.VIEWPORT_PRESETS || []).map((p) => p.name);
const DEFAULT_PRESET_LIST = VOLUME_PRESETS.length
  ? VOLUME_PRESETS
  : ["CT-Bone", "CT-Soft-Tissue", "CT-Lung", "CT-Chest-Contrast-Enhanced", "CT-MIP", "CT-AAA", "MR-Default", "MR-Angio", "MR-MIP"];

const PLANE_COLORS = {
  axial: "#38bdf8",
  coronal: "#4ade80",
  sagittal: "#fb923c",
};

// Camera directions in DICOM patient space (LPS). viewPlaneNormal points from the
// focal point toward the camera, so "anterior" puts the camera in front of the patient.
const VIEWS_3D = [
  { id: "anterior", label: "A", title: "Anterior view (front)", viewPlaneNormal: [0, -1, 0], viewUp: [0, 0, 1] },
  { id: "posterior", label: "P", title: "Posterior view (back)", viewPlaneNormal: [0, 1, 0], viewUp: [0, 0, 1] },
  { id: "left", label: "L", title: "Left lateral view", viewPlaneNormal: [1, 0, 0], viewUp: [0, 0, 1] },
  { id: "right", label: "R", title: "Right lateral view", viewPlaneNormal: [-1, 0, 0], viewUp: [0, 0, 1] },
  { id: "superior", label: "S", title: "Superior view (from head)", viewPlaneNormal: [0, 0, 1], viewUp: [0, -1, 0] },
  { id: "inferior", label: "I", title: "Inferior view (from feet)", viewPlaneNormal: [0, 0, -1], viewUp: [0, -1, 0] },
];

function apply3dView(vp, viewId = "anterior") {
  const view = VIEWS_3D.find((v) => v.id === viewId) || VIEWS_3D[0];
  vp.setCamera({ viewPlaneNormal: view.viewPlaneNormal, viewUp: view.viewUp });
  vp.resetCamera();
  // resetCamera fits the volume edge-to-edge; leave a margin so the whole body is visible.
  try { vp.setZoom(0.85); } catch {}
}

// Display-only image enhancement (spec 1(g)): applied as an SVG filter on the rendered
// canvas, so pixel values, HU probes and measurements are unchanged. Levels 0 (off) – 3.
const ENHANCE_FILTERS = [
  { id: "denoise", label: "Noise reduction" },
  { id: "smooth", label: "Smoothing" },
  { id: "sharpen", label: "Sharpening" },
];
const NO_ENHANCE = { denoise: 0, smooth: 0, sharpen: 0 };

function sharpenKernel(k) {
  return `0 ${-k} 0 ${-k} ${1 + 4 * k} ${-k} 0 ${-k} 0`;
}

function EnhanceFilterDefs({ id, enhance }) {
  const steps = [];
  if (enhance.denoise > 0) {
    // Light Gaussian to suppress speckle, then a mild edge restore so boundaries stay crisp.
    steps.push(<feGaussianBlur key="dn-blur" stdDeviation={0.45 * enhance.denoise} />);
    steps.push(
      <feConvolveMatrix key="dn-edge" order="3" preserveAlpha="true" kernelMatrix={sharpenKernel(0.12 * enhance.denoise)} />
    );
  }
  if (enhance.smooth > 0) {
    steps.push(<feGaussianBlur key="sm" stdDeviation={0.7 * enhance.smooth} />);
  }
  if (enhance.sharpen > 0) {
    steps.push(
      <feConvolveMatrix key="sh" order="3" preserveAlpha="true" kernelMatrix={sharpenKernel(0.3 * enhance.sharpen)} />
    );
  }
  return (
    <svg width="0" height="0" style={{ position: "absolute" }} aria-hidden="true">
      <filter id={id} colorInterpolationFilters="sRGB" x="0" y="0" width="100%" height="100%">
        {steps.length ? steps : <feOffset dx="0" dy="0" />}
      </filter>
    </svg>
  );
}

function defaultPresetForModality(modality) {
  if (modality === "MR") {
    return DEFAULT_PRESET_LIST.includes("MR-Default") ? "MR-Default" : DEFAULT_PRESET_LIST[0];
  }
  return DEFAULT_PRESET_LIST.includes("CT-Bone") ? "CT-Bone" : DEFAULT_PRESET_LIST[0];
}

export function EmbeddedDicomViewer({
  study,
  readOnly = false,
  overlays = [],
  activeSlice = null,
  onClose = null,
  onSliceChange = null,
  fullScreen = false,
  isCompareChild = false,
  syncGroupId = null,
  syncedViewMode = null,
}) {
  const uid = useId().replace(/:/g, "");
  const engineId = `onco-engine-${uid}`;
  const ownSyncId = `onco-sync-${uid}`;
  const stackVpId = `onco-vp-stack-${uid}`;
  const axialVpId = `onco-vp-axial-${uid}`;
  const coronalVpId = `onco-vp-coronal-${uid}`;
  const sagittalVpId = `onco-vp-sagittal-${uid}`;
  const vol3dVpId = `onco-vp-3d-${uid}`;

  const stackTgId = `onco-tg-stack-${uid}`;
  const mprTgId = `onco-tg-mpr-${uid}`;
  const vol3dTgId = `onco-tg-3d-${uid}`;

  const stageRef = useRef(null);
  const stackRef = useRef(null);
  const axialRef = useRef(null);
  const coronalRef = useRef(null);
  const sagittalRef = useRef(null);
  const vol3dRef = useRef(null);
  const engineRef = useRef(null);
  const imageIdsCacheRef = useRef(new Map());
  const loadedVolumesRef = useRef(new Set());
  const frameOfRefRef = useRef(null);

  const [cfg, setCfg] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState(null);
  const [selectedSeries, setSelectedSeries] = useState(0);
  const [showOverlays, setShowOverlays] = useState(true);
  const [showMeta, setShowMeta] = useState(false);

  const [viewMode, setViewMode] = useState("stack");
  const [activeTool, setActiveTool] = useState(WindowLevelTool.toolName);
  const [mprTool, setMprTool] = useState(CrosshairsTool.toolName);
  const [volumePreset, setVolumePreset] = useState(() => defaultPresetForModality(study?.modality));
  const [stackState, setStackState] = useState({ loading: false, total: 0, index: 0, error: null });
  const [saveStatus, setSaveStatus] = useState("idle");
  const [saveError, setSaveError] = useState(null);
  const [enhance, setEnhance] = useState(NO_ENHANCE);
  const [showEnhance, setShowEnhance] = useState(false);
  const [enhanceAlignLeft, setEnhanceAlignLeft] = useState(false);
  const enhanceFilterId = `onco-enh-${uid}`;
  const enhanceOn = enhance.denoise + enhance.smooth + enhance.sharpen > 0;

  const [compareOpen, setCompareOpen] = useState(false);
  const [compareStudies, setCompareStudies] = useState([]);
  const [compareStudyId, setCompareStudyId] = useState("");
  const [syncCompare, setSyncCompare] = useState(true);

  const [showNotes, setShowNotes] = useState(false);
  const [studyNotes, setStudyNotes] = useState("");
  const [linkedRecordId, setLinkedRecordId] = useState("");
  const [patientRecords, setPatientRecords] = useState([]);
  const [includeSnapshot, setIncludeSnapshot] = useState(true);
  const [savedSnapshotUrl, setSavedSnapshotUrl] = useState(null);

  const hasMpr = viewMode === "mpr" || viewMode === "mpr3d";
  const has3d = viewMode === "3d" || viewMode === "mpr3d";
  const activeSyncId = isCompareChild ? syncGroupId : compareOpen && syncCompare ? ownSyncId : null;
  const visibleOverlays = overlays.filter(
    (box) => box.slice_index == null || (stackState.total > 0 && box.slice_index === stackState.index)
  );

  useEffect(() => {
    if (syncedViewMode && syncedViewMode !== viewMode) {
      setViewMode(syncedViewMode);
    }
  }, [syncedViewMode, viewMode]);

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
    setVolumePreset(defaultPresetForModality(study?.modality));
    api(`/imaging/studies/${study.id}/viewer-config/`)
      .then((res) => { if (active) setCfg(res); })
      .catch((e) => { if (active) { setCfg(null); setErr({ ok: false, text: errorText(e) }); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [study?.id, study?.modality]);

  const effectiveReadOnly = readOnly || cfg?.read_only;
  const seriesList = study?.series || [];
  const activeSeriesUid = cfg?.series_uids?.[selectedSeries] || seriesList[selectedSeries]?.orthanc_series_uid || null;
  const activeStudyUid = cfg?.study_uid || study?.orthanc_study_uid || null;
  const dicomwebRoot = cfg?.dicomweb_root || null;

  // Load saved clinical notes & MedicalRecord link for this study/series
  useEffect(() => {
    if (!study?.id || isCompareChild) return;
    let active = true;
    api(`/imaging/studies/${study.id}/annotations/?series_uid=${encodeURIComponent(activeSeriesUid || "")}`)
      .then((res) => {
        if (!active) return;
        setStudyNotes(res?.notes || "");
        setLinkedRecordId(res?.record ? String(res.record) : "");
        setSavedSnapshotUrl(res?.snapshot_url || null);
      })
      .catch(() => {});
    return () => { active = false; };
  }, [study?.id, activeSeriesUid, isCompareChild]);

  // Load patient's medical records when clinician opens the Notes & Record panel
  useEffect(() => {
    if (!showNotes || effectiveReadOnly || isCompareChild || !study?.patient) return;
    let active = true;
    api(`/records/?patient=${study.patient}`)
      .then((rows) => { if (active) setPatientRecords(Array.isArray(rows) ? rows : []); })
      .catch(() => {});
    return () => { active = false; };
  }, [showNotes, effectiveReadOnly, isCompareChild, study?.patient]);

  // 2. Initialize Cornerstone3D & load Stack / MPR / 3D Volume when study/series/viewMode changes
  useEffect(() => {
    if (!dicomwebRoot || !activeStudyUid || loading || err) return;
    if (viewMode === "stack" && !stackRef.current) return;
    if (hasMpr && (!axialRef.current || !coronalRef.current || !sagittalRef.current)) return;
    if (has3d && !vol3dRef.current) return;

    let cancelled = false;
    let rafSliceId = 0;
    let pendingSliceIdx = null;
    const stackEl = stackRef.current;
    const axialEl = axialRef.current;

    const flushSliceIdx = (notify) => {
      rafSliceId = 0;
      if (cancelled || pendingSliceIdx == null) return;
      const idx = pendingSliceIdx;
      setStackState((prev) => (prev.index === idx ? prev : { ...prev, index: idx }));
      if (notify) onSliceChange?.(idx);
    };

    const onNewImage = (evt) => {
      pendingSliceIdx = evt.detail?.imageIdIndex ?? 0;
      if (!rafSliceId) {
        rafSliceId = requestAnimationFrame(() => flushSliceIdx(true));
      }
    };

    const onVolumeNewImage = () => {
      const vp = engineRef.current?.getViewport(axialVpId);
      const idx = vp?.getCurrentImageIdIndex?.();
      if (idx != null) {
        pendingSliceIdx = idx;
        if (!rafSliceId) {
          rafSliceId = requestAnimationFrame(() => flushSliceIdx(false));
        }
      }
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

        // Disable previously enabled viewports cleanly when switching layouts
        for (const id of [stackVpId, axialVpId, coronalVpId, sagittalVpId, vol3dVpId]) {
          try {
            if (engine.getViewport(id)) engine.disableElement(id);
          } catch {}
        }

        // Fetch or reuse cached imageIds
        const cacheKey = `${activeStudyUid}::${activeSeriesUid || "default"}`;
        let imageIds = imageIdsCacheRef.current.get(cacheKey);
        if (!imageIds) {
          imageIds = await fetchSeriesImageIds({
            dicomwebRoot,
            studyUid: activeStudyUid,
            seriesUid: activeSeriesUid,
          });
          if (imageIds.length > 0) {
            imageIdsCacheRef.current.set(cacheKey, imageIds);
          }
        }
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

        if (viewMode === "stack") {
          engine.enableElement({
            viewportId: stackVpId,
            type: Enums.ViewportType.STACK,
            element: stackEl,
          });

          let tg = ToolGroupManager.getToolGroup(stackTgId);
          if (!tg) {
            tg = ToolGroupManager.createToolGroup(stackTgId);
            for (const t of STACK_TOOLS) {
              if (t.id === ArrowAnnotateTool.toolName) {
                tg.addTool(ArrowAnnotateTool.toolName, {
                  getTextCallback: (cb) => cb(window.prompt("Annotation text:", "") || ""),
                });
              } else {
                tg.addTool(t.id);
              }
              if (t.clinicianOnly) {
                if (effectiveReadOnly) {
                  tg.setToolEnabled(t.id);
                } else {
                  tg.setToolPassive(t.id);
                }
              }
            }
            if (!effectiveReadOnly) {
              tg.setToolActive(WindowLevelTool.toolName, {
                bindings: [{ mouseButton: ToolsEnums.MouseBindings.Primary }],
              });
              tg.setToolActive(PanTool.toolName, {
                bindings: [{ mouseButton: ToolsEnums.MouseBindings.Auxiliary }],
              });
              tg.setToolActive(ZoomTool.toolName, {
                bindings: [{ mouseButton: ToolsEnums.MouseBindings.Secondary }],
              });
            }
            tg.setToolActive(StackScrollTool.toolName, {
              bindings: [{ mouseButton: ToolsEnums.MouseBindings.Wheel }],
            });
          }
          tg.addViewport(stackVpId, engineId);

          stackEl.addEventListener(Enums.Events.STACK_NEW_IMAGE, onNewImage);

          const initialIdx =
            activeSlice != null && activeSlice >= 0 && activeSlice < imageIds.length ? activeSlice : 0;
          const viewport = engine.getViewport(stackVpId);
          await viewport.setStack(imageIds, initialIdx);
          frameOfRefRef.current = viewport.getFrameOfReferenceUID?.() || null;

          // Restore saved annotations for this study/series
          try {
            const saved = await api(
              `/imaging/studies/${study.id}/annotations/?series_uid=${encodeURIComponent(activeSeriesUid || "")}`
            );
            for (const ann of saved?.annotations || []) {
              if (isSavableAnnotation(ann) && !annotation.state.getAnnotation(ann.annotationUID)) {
                annotation.state.addAnnotation(ann, stackEl);
              }
            }
          } catch {}

          viewport.render();
          setStackState({ loading: false, total: imageIds.length, index: initialIdx, error: null });

          // Background-prefetch remaining slices in small batches for lag-free scrolling
          (async () => {
            const rest = imageIds.filter((_, i) => i !== initialIdx);
            for (let i = 0; i < rest.length && !cancelled; i += 4) {
              await Promise.allSettled(
                rest.slice(i, i + 4).map((id) => imageLoader.loadAndCacheImage(id))
              );
            }
          })();
          return;
        }

        // Volume modes: MPR (3-plane), 3D Volume, or MPR + 3D
        if (imageIds.length < 2) {
          setStackState({
            loading: false,
            total: imageIds.length,
            index: 0,
            error: "MPR and 3D Volume require a multi-slice series (at least 2 slices).",
          });
          return;
        }

        const safeSeries = (activeSeriesUid || "default").replace(/[^a-zA-Z0-9._-]/g, "_");
        const safeStudy = activeStudyUid.replace(/[^a-zA-Z0-9._-]/g, "_");
        const volumeId = `cornerstoneStreamingImageVolume:${uid}_${safeStudy}_${safeSeries}`;

        let volume = cache.getVolume(volumeId);
        if (!volume) {
          volume = await volumeLoader.createAndCacheVolume(volumeId, { imageIds });
          loadedVolumesRef.current.add(volumeId);
        }
        if (!volume.loadStatus?.loaded) {
          await new Promise((resolve) => {
            if (volume.loadStatus?.loading) {
              const iv = setInterval(() => {
                if (volume.loadStatus?.loaded || cancelled) {
                  clearInterval(iv);
                  resolve();
                }
              }, 80);
              return;
            }
            volume.load((status) => {
              if (
                cancelled ||
                status?.success ||
                volume.loadStatus?.loaded ||
                (status?.totalNumFrames && status?.framesProcessed >= status.totalNumFrames)
              ) {
                resolve();
              }
            });
          });
        }
        if (cancelled) return;

        const targetViewportIds = [];

        if (hasMpr) {
          engine.enableElement({
            viewportId: axialVpId,
            type: Enums.ViewportType.ORTHOGRAPHIC,
            element: axialRef.current,
            defaultOptions: { orientation: Enums.OrientationAxis.AXIAL },
          });
          engine.enableElement({
            viewportId: coronalVpId,
            type: Enums.ViewportType.ORTHOGRAPHIC,
            element: coronalRef.current,
            defaultOptions: { orientation: Enums.OrientationAxis.CORONAL },
          });
          engine.enableElement({
            viewportId: sagittalVpId,
            type: Enums.ViewportType.ORTHOGRAPHIC,
            element: sagittalRef.current,
            defaultOptions: { orientation: Enums.OrientationAxis.SAGITTAL },
          });
          targetViewportIds.push(axialVpId, coronalVpId, sagittalVpId);

          let mprTg = ToolGroupManager.getToolGroup(mprTgId);
          if (!mprTg) {
            mprTg = ToolGroupManager.createToolGroup(mprTgId);
            for (const t of MPR_TOOLS) {
              if (t.id === CrosshairsTool.toolName) {
                mprTg.addTool(CrosshairsTool.toolName, {
                  getReferenceLineColor: (vpId) => {
                    if (vpId === axialVpId) return PLANE_COLORS.axial;
                    if (vpId === coronalVpId) return PLANE_COLORS.coronal;
                    if (vpId === sagittalVpId) return PLANE_COLORS.sagittal;
                    return "#c4b5fd";
                  },
                  getReferenceLineControllable: () => true,
                  getReferenceLineDraggableRotatable: () => true,
                  getReferenceLineSlabThicknessControlsOn: () => false,
                });
              } else if (t.id === ArrowAnnotateTool.toolName) {
                mprTg.addTool(ArrowAnnotateTool.toolName, {
                  getTextCallback: (cb) => cb(window.prompt("Annotation text:", "") || ""),
                });
              } else {
                mprTg.addTool(t.id);
              }
              if (t.clinicianOnly) {
                if (effectiveReadOnly) {
                  mprTg.setToolEnabled(t.id);
                } else {
                  mprTg.setToolPassive(t.id);
                }
              }
            }
            mprTg.setToolActive(CrosshairsTool.toolName, {
              bindings: [{ mouseButton: ToolsEnums.MouseBindings.Primary }],
            });
            mprTg.setToolActive(PanTool.toolName, {
              bindings: [{ mouseButton: ToolsEnums.MouseBindings.Auxiliary }],
            });
            mprTg.setToolActive(ZoomTool.toolName, {
              bindings: [{ mouseButton: ToolsEnums.MouseBindings.Secondary }],
            });
            mprTg.setToolActive(StackScrollTool.toolName, {
              bindings: [{ mouseButton: ToolsEnums.MouseBindings.Wheel }],
            });
          }
          mprTg.addViewport(axialVpId, engineId);
          mprTg.addViewport(coronalVpId, engineId);
          mprTg.addViewport(sagittalVpId, engineId);
        }

        if (has3d) {
          engine.enableElement({
            viewportId: vol3dVpId,
            type: Enums.ViewportType.VOLUME_3D,
            element: vol3dRef.current,
            defaultOptions: {
              background: [0.04, 0.03, 0.07],
              orientation: Enums.OrientationAxis.CORONAL,
            },
          });
          targetViewportIds.push(vol3dVpId);

          let tg3d = ToolGroupManager.getToolGroup(vol3dTgId);
          if (!tg3d) {
            tg3d = ToolGroupManager.createToolGroup(vol3dTgId);
            tg3d.addTool(TrackballRotateTool.toolName);
            tg3d.addTool(PanTool.toolName);
            tg3d.addTool(ZoomTool.toolName);
            tg3d.addTool(OrientationMarkerTool.toolName, {
              overlayMarkerType: OrientationMarkerTool.OVERLAY_MARKER_TYPES.ANNOTATED_CUBE,
            });
            tg3d.setToolActive(TrackballRotateTool.toolName, {
              bindings: [{ mouseButton: ToolsEnums.MouseBindings.Primary }],
            });
            tg3d.setToolActive(PanTool.toolName, {
              bindings: [{ mouseButton: ToolsEnums.MouseBindings.Auxiliary }],
            });
            tg3d.setToolActive(ZoomTool.toolName, {
              bindings: [
                { mouseButton: ToolsEnums.MouseBindings.Secondary },
                { mouseButton: ToolsEnums.MouseBindings.Wheel },
              ],
            });
          }
          tg3d.addViewport(vol3dVpId, engineId);
        }

        await setVolumesForViewports(engine, [{ volumeId }], targetViewportIds);
        if (cancelled) return;

        const axialVp = hasMpr ? engine.getViewport(axialVpId) : null;
        frameOfRefRef.current = axialVp?.getFrameOfReferenceUID?.() || null;

        if (hasMpr && axialRef.current) {
          try {
            const saved = await api(
              `/imaging/studies/${study.id}/annotations/?series_uid=${encodeURIComponent(activeSeriesUid || "")}`
            );
            for (const ann of saved?.annotations || []) {
              if (isSavableAnnotation(ann) && !annotation.state.getAnnotation(ann.annotationUID)) {
                annotation.state.addAnnotation(ann, axialRef.current);
              }
            }
          } catch {}
        }

        engine.resize(true, false);
        for (const vpId of targetViewportIds) {
          const vp = engine.getViewport(vpId);
          if (!vp) continue;
          if (vpId === vol3dVpId) {
            try {
              vp.setProperties({ preset: volumePreset });
            } catch {}
            apply3dView(vp, "anterior");
            continue;
          }
          vp.resetCamera();
        }
        engine.renderViewports(targetViewportIds);
        // The orientation cube needs the 3D actor in place, so enable it after the volume is set.
        if (has3d) {
          try {
            ToolGroupManager.getToolGroup(vol3dTgId)?.setToolEnabled(OrientationMarkerTool.toolName);
          } catch {}
        }
        const axialIdx = axialVp?.getCurrentImageIdIndex?.() ?? 0;
        const axialTotal = axialVp?.getNumberOfSlices?.() || imageIds.length;
        axialEl?.addEventListener(Enums.Events.VOLUME_NEW_IMAGE, onVolumeNewImage);
        setStackState({ loading: false, total: axialTotal, index: axialIdx, error: null });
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
      if (rafSliceId) cancelAnimationFrame(rafSliceId);
      stackEl?.removeEventListener(Enums.Events.STACK_NEW_IMAGE, onNewImage);
      axialEl?.removeEventListener(Enums.Events.VOLUME_NEW_IMAGE, onVolumeNewImage);
    };
  }, [
    dicomwebRoot,
    activeStudyUid,
    activeSeriesUid,
    loading,
    err,
    viewMode,
    hasMpr,
    has3d,
    engineId,
    stackVpId,
    axialVpId,
    coronalVpId,
    sagittalVpId,
    vol3dVpId,
    stackTgId,
    mprTgId,
    vol3dTgId,
  ]);

  // 3. Apply 3D preset changes without reloading the volume
  useEffect(() => {
    if (!has3d || !engineRef.current) return;
    const vp3d = engineRef.current.getViewport(vol3dVpId);
    if (!vp3d) return;
    try {
      vp3d.setProperties({ preset: volumePreset });
      vp3d.render();
    } catch {}
  }, [volumePreset, has3d, vol3dVpId]);

  // 4. Keep Cornerstone viewports sized to container
  useEffect(() => {
    const el = stageRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    let lastW = el.clientWidth;
    let lastH = el.clientHeight;
    let rafId = 0;
    const ro = new ResizeObserver(() => {
      const w = el.clientWidth;
      const h = el.clientHeight;
      if (w === lastW && h === lastH) return;
      lastW = w;
      lastH = h;
      if (rafId) cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => {
        try {
          engineRef.current?.resize(true, true);
        } catch {}
      });
    });
    ro.observe(el);
    return () => {
      if (rafId) cancelAnimationFrame(rafId);
      ro.disconnect();
    };
  }, [viewMode]);

  // 5. Cleanup RenderingEngine, ToolGroups, and viewer-scoped volumes on unmount
  useEffect(() => {
    const vols = loadedVolumesRef.current;
    return () => {
      for (const tgId of [stackTgId, mprTgId, vol3dTgId]) {
        try { ToolGroupManager.destroyToolGroup(tgId); } catch {}
      }
      try { engineRef.current?.destroy(); } catch {}
      engineRef.current = null;
      for (const volId of vols) {
        try { cache.removeVolumeLoadObject(volId); } catch {}
      }
      vols.clear();
    };
  }, [stackTgId, mprTgId, vol3dTgId]);

  // 6. Sync external activeSlice prop in 2D Stack mode
  useEffect(() => {
    if (viewMode !== "stack" || activeSlice == null || stackState.total === 0) return;
    const viewport = engineRef.current?.getViewport(stackVpId);
    if (!viewport) return;
    const clamped = Math.max(0, Math.min(stackState.total - 1, activeSlice));
    if (viewport.getCurrentImageIdIndex() !== clamped) {
      viewport.setImageIdIndex(clamped);
    }
  }, [activeSlice, stackState.total, stackVpId, viewMode]);

  // 6b. Synchronize slice scroll, W/L, and zoom/pan across side-by-side comparison viewports
  useEffect(() => {
    if (!activeSyncId || stackState.loading || stackState.total === 0 || !engineRef.current) return;

    const getOrCreate = (id, eventName, handler, options) =>
      SynchronizerManager.getSynchronizer(id) ||
      SynchronizerManager.createSynchronizer(id, eventName, handler, options);

    let sliceLock = false;
    let syncSliceRaf = 0;
    let pendingSyncTarget = null;
    const sliceSyncHandler = (_sync, sourceVp, targetVp) => {
      if (sliceLock) return;
      const sVp = getRenderingEngine(sourceVp.renderingEngineId)?.getViewport(sourceVp.viewportId);
      const tVp = getRenderingEngine(targetVp.renderingEngineId)?.getViewport(targetVp.viewportId);
      if (!sVp || !tVp) return;
      const srcIdx = sVp.getCurrentImageIdIndex?.();
      const srcTotal = sVp.getImageIds?.()?.length ?? sVp.getNumberOfSlices?.() ?? 0;
      const tgtTotal = tVp.getImageIds?.()?.length ?? tVp.getNumberOfSlices?.() ?? 0;
      if (srcIdx == null || srcIdx < 0 || srcTotal <= 0 || tgtTotal <= 0) return;
      const tgtIdx =
        srcTotal === tgtTotal
          ? srcIdx
          : Math.round((srcIdx / Math.max(1, srcTotal - 1)) * Math.max(0, tgtTotal - 1));
      if (tVp.getCurrentImageIdIndex?.() === tgtIdx) return;
      pendingSyncTarget = { tVp, tgtIdx };
      if (!syncSliceRaf) {
        syncSliceRaf = requestAnimationFrame(() => {
          syncSliceRaf = 0;
          const job = pendingSyncTarget;
          pendingSyncTarget = null;
          if (!job) return;
          sliceLock = true;
          try {
            if (typeof job.tVp.setImageIdIndex === "function") {
              job.tVp.setImageIdIndex(job.tgtIdx);
            } else {
              utilities.jumpToSlice(job.tVp.element, { imageIndex: job.tgtIdx });
            }
          } finally {
            sliceLock = false;
          }
        });
      }
    };

    let voiLock = false;
    const voiSyncHandler = (_sync, _sourceVp, targetVp, modifiedEvent) => {
      if (voiLock) return;
      const range = modifiedEvent?.detail?.range;
      if (
        !range ||
        !Number.isFinite(range.lower) ||
        !Number.isFinite(range.upper) ||
        range.upper <= range.lower
      ) {
        return;
      }
      const tVp = getRenderingEngine(targetVp.renderingEngineId)?.getViewport(targetVp.viewportId);
      if (!tVp) return;
      voiLock = true;
      try {
        tVp.setProperties({ voiRange: range });
        tVp.render();
      } finally {
        voiLock = false;
      }
    };

    let camLock = false;
    const zoomPanSyncHandler = (_sync, sourceVp, targetVp) => {
      if (camLock) return;
      const sVp = getRenderingEngine(sourceVp.renderingEngineId)?.getViewport(sourceVp.viewportId);
      const tVp = getRenderingEngine(targetVp.renderingEngineId)?.getViewport(targetVp.viewportId);
      if (!sVp || !tVp || !sVp.getZoom || !tVp.setZoom) return;
      const sZoom = sVp.getZoom();
      const sPan = sVp.getPan();
      const tZoom = tVp.getZoom();
      const tPan = tVp.getPan();
      const zoomChanged = Math.abs(sZoom - tZoom) > 1e-4;
      const panChanged = Math.abs(sPan[0] - tPan[0]) > 0.5 || Math.abs(sPan[1] - tPan[1]) > 0.5;
      if (!zoomChanged && !panChanged) return;
      camLock = true;
      try {
        if (zoomChanged) tVp.setZoom(sZoom);
        if (panChanged) tVp.setPan(sPan);
        tVp.render();
      } finally {
        camLock = false;
      }
    };

    const attached = [];
    const bind = (syncId, eventName, handler, options, vpId) => {
      try {
        const s = getOrCreate(syncId, eventName, handler, options);
        const vpInfo = { renderingEngineId: engineId, viewportId: vpId };
        s.add(vpInfo);
        attached.push({ s, vpInfo });
      } catch {}
    };

    const sliceOpts = { auxiliaryEvents: [{ name: Enums.Events.VOLUME_NEW_IMAGE }] };

    if (viewMode === "stack") {
      bind(`${activeSyncId}-stack-slice`, Enums.Events.STACK_NEW_IMAGE, sliceSyncHandler, sliceOpts, stackVpId);
      bind(`${activeSyncId}-voi`, Enums.Events.VOI_MODIFIED, voiSyncHandler, undefined, stackVpId);
      bind(`${activeSyncId}-zp`, Enums.Events.CAMERA_MODIFIED, zoomPanSyncHandler, undefined, stackVpId);
    } else if (hasMpr) {
      for (const [plane, vpId] of [
        ["axial", axialVpId],
        ["coronal", coronalVpId],
        ["sagittal", sagittalVpId],
      ]) {
        bind(`${activeSyncId}-${plane}-slice`, Enums.Events.STACK_NEW_IMAGE, sliceSyncHandler, sliceOpts, vpId);
        bind(`${activeSyncId}-voi`, Enums.Events.VOI_MODIFIED, voiSyncHandler, undefined, vpId);
        bind(`${activeSyncId}-zp`, Enums.Events.CAMERA_MODIFIED, zoomPanSyncHandler, undefined, vpId);
      }
    }

    return () => {
      if (syncSliceRaf) cancelAnimationFrame(syncSliceRaf);
      for (const { s, vpInfo } of attached) {
        try { s.remove(vpInfo); } catch {}
      }
    };
  }, [
    activeSyncId,
    viewMode,
    hasMpr,
    stackState.loading,
    stackState.total,
    engineId,
    stackVpId,
    axialVpId,
    coronalVpId,
    sagittalVpId,
  ]);

  // 6c. Destroy comparison synchronizers when comparison or sync is turned off
  useEffect(() => {
    if (isCompareChild) return;
    if (compareOpen && syncCompare) return;
    for (const s of SynchronizerManager.getAllSynchronizers()) {
      if (s?.id?.startsWith(`${ownSyncId}-`)) {
        try { SynchronizerManager.destroySynchronizer(s.id); } catch {}
      }
    }
  }, [isCompareChild, compareOpen, syncCompare, ownSyncId]);

  // 7. Switch primary mouse tool (for 2D stack or MPR)
  const selectTool = (toolName) => {
    if (effectiveReadOnly) return;
    const isStack = viewMode === "stack";
    const tgId = isStack ? stackTgId : mprTgId;
    const toolsList = isStack ? STACK_TOOLS : MPR_TOOLS;
    const tg = ToolGroupManager.getToolGroup(tgId);
    if (tg) {
      for (const t of toolsList) {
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
    if (isStack) {
      setActiveTool(toolName);
    } else {
      setMprTool(toolName);
    }
  };

  const rotate90 = () => {
    if (effectiveReadOnly) return;
    const viewport = engineRef.current?.getViewport(stackVpId);
    if (!viewport) return;
    const { rotation = 0 } = viewport.getProperties();
    viewport.setProperties({ rotation: (rotation + 90) % 360 });
    viewport.render();
  };

  const resetView = () => {
    if (effectiveReadOnly) return;
    const engine = engineRef.current;
    if (!engine) return;
    for (const vp of engine.getViewports()) {
      vp.resetProperties();
      if (vp.id === vol3dVpId) {
        try {
          vp.setProperties({ preset: volumePreset });
        } catch {}
        apply3dView(vp, "anterior");
      } else {
        vp.resetCamera();
      }
      vp.render();
    }
  };

  const set3dView = (viewId) => {
    const vp = engineRef.current?.getViewport(vol3dVpId);
    if (!vp) return;
    apply3dView(vp, viewId);
    vp.render();
  };

  const goToSlice = (idx) => {
    const engine = engineRef.current;
    if (!engine || stackState.total === 0) return;
    const clamped = Math.max(0, Math.min(stackState.total - 1, Number(idx)));
    if (viewMode === "stack") {
      const viewport = engine.getViewport(stackVpId);
      if (viewport) viewport.setImageIdIndex(clamped);
    } else if (hasMpr) {
      const axialVp = engine.getViewport(axialVpId);
      if (axialVp?.element) {
        utilities.jumpToSlice(axialVp.element, { imageIndex: clamped });
        setStackState((prev) => ({ ...prev, index: clamped }));
      }
    }
  };

  const captureAnnotatedPng = () => {
    try {
      const stage = stageRef.current;
      if (!stage) return null;
      const canvases = Array.from(stage.querySelectorAll("canvas"));
      if (!canvases.length) return null;
      const base = canvases[0];
      if (!base.width || !base.height) return null;
      const out = document.createElement("canvas");
      out.width = base.width;
      out.height = base.height;
      const ctx = out.getContext("2d");
      ctx.fillStyle = "#000000";
      ctx.fillRect(0, 0, out.width, out.height);
      for (const c of canvases) {
        if (c.width && c.height) {
          ctx.drawImage(c, 0, 0, out.width, out.height);
        }
      }
      return out.toDataURL("image/png");
    } catch {
      return null;
    }
  };

  const saveAnnotations = async (withSnapshot = false) => {
    if (!study?.id || effectiveReadOnly) return;
    setSaveStatus("saving");
    try {
      const fuid = frameOfRefRef.current;
      const all = annotation.state.getAllAnnotations() || [];
      const scoped = all.filter(
        (a) => isSavableAnnotation(a) && (!fuid || a?.metadata?.FrameOfReferenceUID === fuid)
      );
      const payload = scoped.map((a) => toPlainJson(a));
      const body = {
        series_uid: activeSeriesUid || "",
        annotations: payload,
        notes: studyNotes,
      };
      if (linkedRecordId === "__new__") {
        body.create_record = true;
      } else {
        body.record = linkedRecordId ? Number(linkedRecordId) : null;
      }
      if (withSnapshot && includeSnapshot) {
        const snap = captureAnnotatedPng();
        if (snap) body.snapshot_data = snap;
      }
      const saved = await api(`/imaging/studies/${study.id}/annotations/`, {
        method: "PUT",
        body,
      });
      if (saved?.record) {
        setLinkedRecordId(String(saved.record));
        if (study?.patient) {
          api(`/records/?patient=${study.patient}`).then((rows) => {
            if (Array.isArray(rows)) setPatientRecords(rows);
          }).catch(() => {});
        }
      }
      if (saved?.snapshot_url) setSavedSnapshotUrl(saved.snapshot_url);
      setSaveError(null);
      setSaveStatus("saved");
      setTimeout(() => setSaveStatus("idle"), 2000);
    } catch (e) {
      console.error("Saving annotations failed", e);
      setSaveError(e?.status ? errorText(e) : e?.message || "Could not save annotations.");
      setSaveStatus("error");
      setTimeout(() => setSaveStatus("idle"), 4000);
    }
  };

  const closeCompare = () => {
    for (const s of SynchronizerManager.getAllSynchronizers()) {
      if (s?.id?.startsWith(`${ownSyncId}-`)) {
        try { SynchronizerManager.destroySynchronizer(s.id); } catch {}
      }
    }
    setCompareOpen(false);
  };

  const toggleCompare = async () => {
    if (compareOpen) {
      closeCompare();
      return;
    }
    setCompareOpen(true);
    if (compareStudies.length === 0 && study?.patient) {
      try {
        const res = await api(`/imaging/studies/?patient=${study.patient}`);
        const list = Array.isArray(res) ? res : res?.results || [];
        setCompareStudies(list);
        const other = list.find((s) => s.id !== study.id) || list[0];
        if (other) setCompareStudyId(String(other.id));
      } catch {}
    }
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

  const activeToolbarTools = (viewMode === "stack" ? STACK_TOOLS : hasMpr ? MPR_TOOLS : []).filter(
    (t) => !(effectiveReadOnly && t.clinicianOnly)
  );
  const currentSelectedTool = viewMode === "stack" ? activeTool : mprTool;
  const compareStudy = compareStudies.find((s) => String(s.id) === String(compareStudyId)) || null;

  const viewerShell = (
    <section className={`dv-shell${fullScreen && !compareOpen ? " dv-fullscreen" : ""}`} aria-label="Embedded DICOM viewer">
      <header className="dv-bar" role="toolbar" aria-label="DICOM viewer controls">
        <div className="dv-title">
          <Icon name="image" size={16} />
          <strong>{MODALITY[study.modality] || study.modality} · {study.body_part || "Imaging"}</strong>
          <small>{study.study_date}</small>
          {effectiveReadOnly && <span className="dv-ro-pill" title="Read-only"><Icon name="lock" size={12} /></span>}
        </div>

        {!effectiveReadOnly && (
          <div className="dv-tool-group">
            {activeToolbarTools.map((t) => (
              <button
                key={t.id}
                type="button"
                title={t.title}
                aria-label={t.title}
                className={`dv-icon-btn${currentSelectedTool === t.id ? " active" : ""}`}
                onClick={() => selectTool(t.id)}
              >
                <Icon name={t.icon} size={15} />
              </button>
            ))}
            {viewMode === "stack" && (
              <button
                type="button"
                className="dv-icon-btn"
                title="Rotate 90° clockwise"
                aria-label="Rotate 90° clockwise"
                onClick={rotate90}
              >
                <Icon name="rotateCw" size={15} />
              </button>
            )}
            <button
              type="button"
              className="dv-icon-btn"
              title="Reset zoom, pan, rotation & W/L"
              aria-label="Reset view"
              onClick={resetView}
            >
              <Icon name="refreshCw" size={15} />
            </button>

            {has3d && (
              <select
                className="dv-preset-select"
                value={volumePreset}
                onChange={(e) => setVolumePreset(e.target.value)}
                title="3D volume rendering preset"
                aria-label="3D volume rendering preset"
              >
                {DEFAULT_PRESET_LIST.map((name) => (
                  <option key={name} value={name}>{name}</option>
                ))}
              </select>
            )}
            {has3d && (
              <div className="dv-view3d-group" role="group" aria-label="3D camera view">
                {VIEWS_3D.map((v) => (
                  <button
                    key={v.id}
                    type="button"
                    className="dv-icon-btn dv-view3d-btn"
                    title={v.title}
                    aria-label={v.title}
                    onClick={() => set3dView(v.id)}
                  >
                    {v.label}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        <div className="dv-tools">
          <div className="dv-enhance-wrap">
            <button
              type="button"
              className={`dv-icon-btn${enhanceOn || showEnhance ? " active" : ""}`}
              onClick={(e) => {
                // Open toward whichever side has room for the 250px panel.
                setEnhanceAlignLeft(e.currentTarget.getBoundingClientRect().right < 270);
                setShowEnhance((v) => !v);
              }}
              aria-expanded={showEnhance}
              title="Image enhancement: sharpening, smoothing, noise reduction"
              aria-label="Image enhancement filters"
            >
              <Icon name="sun" size={15} />
            </button>
            {showEnhance && (
              <div className={`dv-enhance-panel${enhanceAlignLeft ? " align-left" : ""}`} role="group" aria-label="Image enhancement filters">
                {ENHANCE_FILTERS.map((f) => (
                  <label key={f.id} className="dv-enhance-row">
                    <span>{f.label}</span>
                    <input
                      type="range"
                      min={0}
                      max={3}
                      step={1}
                      value={enhance[f.id]}
                      onChange={(e) => setEnhance((prev) => ({ ...prev, [f.id]: Number(e.target.value) }))}
                      aria-label={`${f.label} strength`}
                    />
                    <b>{enhance[f.id] === 0 ? "Off" : enhance[f.id]}</b>
                  </label>
                ))}
                <button type="button" className="dv-enhance-reset" onClick={() => setEnhance(NO_ENHANCE)} disabled={!enhanceOn}>
                  Reset filters
                </button>
                <small>Display only — measurements and HU values are not changed.</small>
              </div>
            )}
          </div>
          {!effectiveReadOnly && !(isCompareChild && syncedViewMode) && (
            <div className="dv-mode-switch" role="group" aria-label="View mode">
              {VIEW_MODES.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  className={`dv-icon-btn${viewMode === m.id ? " active" : ""}`}
                  title={m.title}
                  aria-label={m.title}
                  onClick={() => setViewMode(m.id)}
                >
                  <Icon name={m.icon} size={15} />
                </button>
              ))}
            </div>
          )}
          {!effectiveReadOnly && !isCompareChild && viewMode !== "3d" && (
            <button
              type="button"
              className={`dv-save-btn${saveStatus === "saved" ? " saved" : saveStatus === "error" ? " error" : ""}`}
              onClick={() => saveAnnotations(true)}
              disabled={saveStatus === "saving"}
              title={saveStatus === "error" && saveError ? `Save failed: ${saveError}` : "Save measurements & annotations to database"}
              aria-label="Save measurements and annotations"
            >
              <Icon name={saveStatus === "saved" ? "checkCircle" : "save"} size={14} />
              <span>
                {saveStatus === "saving"
                  ? "Saving…"
                  : saveStatus === "saved"
                  ? "Saved"
                  : saveStatus === "error"
                  ? "Error"
                  : "Save"}
              </span>
            </button>
          )}
          {!effectiveReadOnly && !isCompareChild && (
            <button
              type="button"
              className={`dv-icon-btn${showNotes ? " active" : ""}`}
              onClick={() => setShowNotes((v) => !v)}
              aria-expanded={showNotes}
              title="Clinical notes & attach annotated scan to patient record"
              aria-label="Clinical notes and record link"
            >
              <Icon name="clipboard" size={15} />
            </button>
          )}
          {!effectiveReadOnly && !isCompareChild && (
            <button
              type="button"
              className={`dv-icon-btn${compareOpen ? " active" : ""}`}
              onClick={toggleCompare}
              title={compareOpen ? "Close side-by-side comparison" : "Compare with another study"}
              aria-label="Compare studies side-by-side"
            >
              <Icon name="compare" size={15} />
            </button>
          )}
          {!effectiveReadOnly && !fullScreen && !compareOpen && !isCompareChild && study?.id && (
            <button
              type="button"
              className="dv-icon-btn"
              onClick={() => window.open(`/dicom-viewer?study=${study.id}`, "_blank", "noopener")}
              title="Open in full browser tab"
              aria-label="Open in full browser tab"
            >
              <Icon name="maximize" size={15} />
            </button>
          )}
          {viewMode === "stack" && overlays.length > 0 && (
            <button
              type="button"
              className={`dv-icon-btn${showOverlays ? " primary" : ""}`}
              onClick={() => setShowOverlays((v) => !v)}
              title={`${showOverlays ? "Hide" : "Show"} AI findings (${overlays.length})`}
              aria-label="Toggle AI findings"
            >
              <Icon name="eye" size={15} />
            </button>
          )}
          {!effectiveReadOnly && !compareOpen && !isCompareChild && (
            <button
              type="button"
              className={`dv-icon-btn${showMeta ? " active" : ""}`}
              onClick={() => setShowMeta((v) => !v)}
              aria-expanded={showMeta}
              title={showMeta ? "Hide DICOM config" : "DICOM config"}
              aria-label="Toggle DICOM config"
            >
              <Icon name="sliders" size={15} />
            </button>
          )}
          {onClose && (
            <button
              type="button"
              className="dv-icon-btn ghost"
              onClick={onClose}
              title="Close viewer"
              aria-label="Close viewer"
            >
              <Icon name="x" size={15} />
            </button>
          )}
        </div>
      </header>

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

      <div className="dv-stage" ref={stageRef}>
        {loading ? (
          <div className="dv-status">Loading viewer configuration…</div>
        ) : err ? (
          <div className="dv-status"><Msg m={err} /></div>
        ) : (
          <div
            className={`dv-viewport-wrap dv-layout-${viewMode}${enhanceOn ? " dv-enhanced" : ""}`}
            style={enhanceOn ? { "--dv-enhance-filter": `url(#${enhanceFilterId})` } : undefined}
          >
            {enhanceOn && <EnhanceFilterDefs id={enhanceFilterId} enhance={enhance} />}
            {viewMode === "stack" && (
              <div className="dv-pane">
                <div
                  ref={stackRef}
                  className="dv-viewport"
                  onContextMenu={(e) => e.preventDefault()}
                />
                <div className="dv-corner dv-tl">
                  <span>{study.patient_name || "Patient"}</span>
                  <span>{study.patient_mrn || ""}</span>
                </div>
                <div className="dv-corner dv-tr">
                  <span>{MODALITY[study.modality] || study.modality} · {study.body_part || "—"}</span>
                  <span>{study.study_date}</span>
                </div>
                {showOverlays && visibleOverlays.length > 0 && (
                  <svg className="dv-overlay-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="AI finding overlays">
                    {visibleOverlays.map((box, i) => (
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
                {stackState.total > 1 && (
                  <div className="dv-vscroll" title={`Slice ${stackState.index + 1} / ${stackState.total}`}>
                    <input
                      type="range"
                      min={0}
                      max={stackState.total - 1}
                      value={stackState.index}
                      onChange={(e) => goToSlice(e.target.value)}
                      aria-label="Slice scroller"
                    />
                  </div>
                )}
              </div>
            )}

            {hasMpr && (
              <>
                <div className="dv-pane">
                  <div ref={axialRef} className="dv-viewport" onContextMenu={(e) => e.preventDefault()} />
                  <span className="dv-plane-badge" style={{ borderColor: PLANE_COLORS.axial, color: PLANE_COLORS.axial }}>
                    Axial
                  </span>
                  {stackState.total > 1 && (
                    <div className="dv-vscroll" title={`Slice ${stackState.index + 1} / ${stackState.total}`}>
                      <input
                        type="range"
                        min={0}
                        max={stackState.total - 1}
                        value={stackState.index}
                        onChange={(e) => goToSlice(e.target.value)}
                        aria-label="Axial slice scroller"
                      />
                    </div>
                  )}
                </div>
                <div className="dv-pane">
                  <div ref={coronalRef} className="dv-viewport" onContextMenu={(e) => e.preventDefault()} />
                  <span className="dv-plane-badge" style={{ borderColor: PLANE_COLORS.coronal, color: PLANE_COLORS.coronal }}>
                    Coronal
                  </span>
                </div>
                <div className="dv-pane">
                  <div ref={sagittalRef} className="dv-viewport" onContextMenu={(e) => e.preventDefault()} />
                  <span className="dv-plane-badge" style={{ borderColor: PLANE_COLORS.sagittal, color: PLANE_COLORS.sagittal }}>
                    Sagittal
                  </span>
                </div>
              </>
            )}

            {has3d && (
              <div className="dv-pane">
                <div ref={vol3dRef} className="dv-viewport" onContextMenu={(e) => e.preventDefault()} />
                <span className="dv-plane-badge dv-plane-3d">
                  3D Volume · {volumePreset}
                </span>
              </div>
            )}

            {(stackState.loading || stackState.error) && (
              <div className="dv-center-note dv-center-overlay">
                <Icon name="layers" size={30} />
                <strong>{stackState.loading ? "Loading DICOM volume…" : "DICOMweb status"}</strong>
                <p>{stackState.loading ? `Fetching from ${dicomwebRoot}` : stackState.error}</p>
              </div>
            )}
          </div>
        )}
      </div>

      {!effectiveReadOnly && showNotes && !isCompareChild && (
        <div
          style={{
            padding: "10px 14px",
            borderTop: "1px solid rgba(148,163,184,0.25)",
            borderBottom: "1px solid rgba(148,163,184,0.25)",
            background: "rgba(15,23,42,0.85)",
            color: "#e2e8f0",
            display: "grid",
            gap: 8,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <strong style={{ fontSize: 13 }}>Radiology Note &amp; Patient Record Link</strong>
            {savedSnapshotUrl && (
              <small style={{ color: "#93c5fd" }}>Annotated snapshot saved with study</small>
            )}
          </div>
          <textarea
            rows={2}
            value={studyNotes}
            onChange={(e) => setStudyNotes(e.target.value)}
            placeholder="Enter radiology observations, lesion measurements summary, or clinical notes…"
            style={{ width: "100%", borderRadius: 6, padding: 8, background: "#0f172a", color: "#f8fafc", border: "1px solid #334155" }}
          />
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10 }}>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12 }}>
              <span>Attach to medical record:</span>
              <select
                value={linkedRecordId}
                onChange={(e) => setLinkedRecordId(e.target.value)}
                style={{ borderRadius: 6, padding: "4px 8px", background: "#0f172a", color: "#f8fafc", border: "1px solid #334155" }}
              >
                <option value="">Not linked to a visit record</option>
                <option value="__new__">+ Create new medical record from this note</option>
                {patientRecords.map((r) => (
                  <option key={r.id} value={String(r.id)}>
                    Record #{r.id} ({new Date(r.created_at).toLocaleDateString()}) — {(r.notes || "").slice(0, 40)}
                  </option>
                ))}
              </select>
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12 }}>
              <input
                type="checkbox"
                checked={includeSnapshot}
                onChange={(e) => setIncludeSnapshot(e.target.checked)}
              />
              Capture annotated slice snapshot
            </label>
            <button
              type="button"
              className="primary sm"
              disabled={saveStatus === "saving"}
              onClick={() => saveAnnotations(true)}
            >
              {saveStatus === "saving" ? "Saving…" : "Save Annotations & Note"}
            </button>
          </div>
        </div>
      )}

      {!effectiveReadOnly && showMeta && cfg && (
        <pre className="dv-meta">{JSON.stringify(cfg, null, 2)}</pre>
      )}
    </section>
  );

  if (isCompareChild) {
    return viewerShell;
  }

  return (
    <div className={compareOpen ? `dv-compare-wrap${fullScreen ? " dv-compare-fullscreen" : ""}` : undefined}>
      {viewerShell}
      {compareOpen && (
        <div className="dv-compare-pane">
          <div className="dv-compare-bar">
            <span>Compare</span>
            <select
              value={compareStudyId}
              onChange={(e) => setCompareStudyId(e.target.value)}
              aria-label="Select study for comparison"
            >
              {compareStudies.length === 0 && <option value="">Loading studies…</option>}
              {compareStudies.map((s) => (
                <option key={s.id} value={String(s.id)}>
                  {MODALITY[s.modality] || s.modality} · {s.body_part || "Imaging"} ({s.study_date})
                </option>
              ))}
            </select>
            <button
              type="button"
              className={`dv-icon-btn${syncCompare ? " active" : ""}`}
              onClick={() => setSyncCompare((v) => !v)}
              title={syncCompare ? "Synchronized (scroll, W/L, zoom & pan) — click to unlink" : "Independent — click to synchronize"}
              aria-label="Toggle synchronized comparison"
            >
              <Icon name="link" size={15} />
            </button>
            <button
              type="button"
              className="dv-icon-btn ghost"
              onClick={closeCompare}
              title="Close comparison"
              aria-label="Close comparison"
            >
              <Icon name="x" size={15} />
            </button>
          </div>
          <EmbeddedDicomViewer
            key={compareStudy?.id || "empty-compare"}
            study={compareStudy}
            readOnly={effectiveReadOnly}
            fullScreen={fullScreen}
            isCompareChild
            syncGroupId={syncCompare ? ownSyncId : null}
            syncedViewMode={syncCompare ? viewMode : null}
          />
        </div>
      )}
    </div>
  );
}
