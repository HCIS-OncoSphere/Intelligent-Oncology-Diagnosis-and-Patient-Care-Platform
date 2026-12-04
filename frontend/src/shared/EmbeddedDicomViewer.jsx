// Reusable embedded DICOM viewer container.
// Today: fetches /imaging/studies/<id>/viewer-config/ and renders a dark viewer workspace shell
// ready for Aliaa's Cornerstone3D component. When Cornerstone3D is ready, mount it inside `.dv-stage`
// using the same props: { study, readOnly, overlays, activeSlice, onSliceChange }.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Icon } from "./Icon.jsx";
import { Msg, errorText } from "./ui.jsx";

const MODALITY = { CT: "CT", MR: "MRI", PT: "PET", CR: "X-ray", US: "Ultrasound", OT: "Other" };

export function EmbeddedDicomViewer({
  study,
  readOnly = false,
  overlays = [],
  activeSlice = null,
  onClose = null,
}) {
  const [cfg, setCfg] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState(null);
  const [selectedSeries, setSelectedSeries] = useState(0);
  const [showOverlays, setShowOverlays] = useState(true);
  const [showMeta, setShowMeta] = useState(false);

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

  if (!study) {
    return (
      <div className="dv-shell dv-empty">
        <Icon name="image" size={32} />
        <strong>No study selected</strong>
        <p className="hint">Select an imaging study above to load it in the embedded DICOM viewer.</p>
      </div>
    );
  }

  const effectiveReadOnly = readOnly || cfg?.read_only;
  const seriesList = study.series || [];
  const activeSeriesUid = cfg?.series_uids?.[selectedSeries] || seriesList[selectedSeries]?.orthanc_series_uid || null;

  return (
    <section className="dv-shell" aria-label="Embedded DICOM viewer">
      <header className="dv-bar">
        <div className="dv-title">
          <Icon name="image" size={18} />
          <strong>{MODALITY[study.modality] || study.modality} · {study.body_part || "Imaging study"}</strong>
          <small>{study.study_date}{study.description ? ` · ${study.description}` : ""}</small>
          {effectiveReadOnly && <span className="dv-ro-pill">Read-only</span>}
        </div>
        <div className="dv-tools">
          {overlays.length > 0 && (
            <button
              type="button"
              className={`sm ${showOverlays ? "primary" : ""}`}
              onClick={() => setShowOverlays((v) => !v)}
            >
              {showOverlays ? "Hide AI boxes" : "Show AI boxes"} ({overlays.length})
            </button>
          )}
          <button
            type="button"
            className="sm"
            onClick={() => setShowMeta((v) => !v)}
            aria-expanded={showMeta}
          >
            {showMeta ? "Hide DICOM config" : "DICOM config"}
          </button>
          {onClose && (
            <button type="button" className="sm ghost" onClick={onClose} aria-label="Close viewer">
              <Icon name="x" size={16} />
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

      <div className="dv-stage">
        {loading ? (
          <div className="dv-status">Loading viewer configuration…</div>
        ) : err ? (
          <div className="dv-status"><Msg m={err} /></div>
        ) : (
          <div className="dv-canvas-placeholder">
            <div className="dv-corner dv-tl">
              <span>{study.patient_name || "Patient"}</span>
              <span>{study.patient_mrn || ""}</span>
            </div>
            <div className="dv-corner dv-tr">
              <span>{MODALITY[study.modality] || study.modality} · {study.body_part || "—"}</span>
              <span>{study.study_date}</span>
            </div>
            <div className="dv-center-note">
              <Icon name="layers" size={34} />
              <strong>Cornerstone3D Viewer Mount</strong>
              <p>
                Connected to <code>{cfg?.dicomweb_root || "DICOMweb"}</code>
                {activeSeriesUid ? <> · Series <code>{activeSeriesUid}</code></> : null}
                {activeSlice != null ? <> · Slice #{activeSlice}</> : null}
              </p>
              <small>
                Study UID: <code>{cfg?.study_uid || study.orthanc_study_uid}</code> ·{" "}
                {effectiveReadOnly ? "Read-only mode" : "Interactive clinician mode (zoom, pan, W/L, MPR, 3D ready)"}
              </small>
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
              <span>Series: {seriesList.length || cfg?.series_uids?.length || 0}</span>
            </div>
            <div className="dv-corner dv-br">
              <span>{effectiveReadOnly ? "READ-ONLY" : "CLINICIAN VIEW"}</span>
            </div>
          </div>
        )}
      </div>

      {showMeta && cfg && (
        <pre className="dv-meta">{JSON.stringify(cfg, null, 2)}</pre>
      )}
    </section>
  );
}
