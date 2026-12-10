// CDSS AI Reports & Model Registry module (owner: Aya). Features F15, F16.
// Clinician-in-the-loop workflow: run MONAI lung nodule detection -> report starts Pending Review ->
// clinician inspects localized slice boxes and accepts, edits, or rejects.
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../../api.js";
import { ConfirmDialog } from "../../shared/ConfirmDialog.jsx";
import { EmbeddedDicomViewer } from "../../shared/EmbeddedDicomViewer.jsx";
import { Icon } from "../../shared/Icon.jsx";
import { Badge, Field, Msg, Table, errorText, useList } from "../../shared/ui.jsx";
import { useQueryState } from "../../shared/url.js";
import "../patients/patients.css";
import "./cdss.css";

const fmtDate = (v) => (v ? new Date(v).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—");

function toViewerOverlays(findings = [], activeSlice = null) {
  return findings
    .filter((f) => activeSlice == null || f.slice_index == null || f.slice_index === activeSlice)
    .map((f) => {
      const pct = f.location_json?.box_pct;
      if (!pct) return null;
      return {
        id: f.id,
        x: pct.x,
        y: pct.y,
        w: pct.w,
        h: pct.h,
        slice_index: f.slice_index,
        label: f.edited_text || f.label,
        confidence: f.confidence,
      };
    })
    .filter(Boolean);
}

const WINDOWS = [
  { id: "lung", label: "Lung (-600 / 1500)", wl: -600, ww: 1500 },
  { id: "soft", label: "Mediastinum (40 / 400)", wl: 40, ww: 400 },
  { id: "bone", label: "Bone (400 / 1800)", wl: 400, ww: 1800 },
];

function SlicePreviewViewer({ report, studyObj, activeSlice, onSelectSlice }) {
  const [mode, setMode] = useState("slice"); // "slice" | "cornerstone"
  const [winId, setWinId] = useState("lung");
  const [showBoxes, setShowBoxes] = useState(true);
  const [imgUrl, setImgUrl] = useState(null);
  const [meta, setMeta] = useState({ total: 0, slice: activeSlice ?? 0, instance: null, source: "" });
  const [unavailable, setUnavailable] = useState(false);
  const [loading, setLoading] = useState(false);

  const currentSlice = activeSlice ?? meta.slice ?? 0;
  const win = WINDOWS.find((w) => w.id === winId) || WINDOWS[0];
  const overlays = toViewerOverlays(report.findings, currentSlice);

  useEffect(() => {
    if (mode !== "slice") return;
    let alive = true;
    let createdUrl = null;
    setLoading(true);
    setUnavailable(false);

    const token = localStorage.getItem("access");
    const url = `/api/cdss/reports/${report.id}/slice-image/?slice=${currentSlice}&wl=${win.wl}&ww=${win.ww}`;
    fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
      .then(async (res) => {
        if (!res.ok) throw new Error(String(res.status));
        const total = Number(res.headers.get("X-Total-Slices") || 0);
        const sl = Number(res.headers.get("X-Slice-Index") || currentSlice);
        const inst = res.headers.get("X-Instance-Number");
        const src = res.headers.get("X-CDSS-Dicom-Source") || "";
        const blob = await res.blob();
        createdUrl = URL.createObjectURL(blob);
        if (!alive) {
          URL.revokeObjectURL(createdUrl);
          return;
        }
        setImgUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return createdUrl;
        });
        setMeta({ total, slice: sl, instance: inst, source: src });
      })
      .catch(() => {
        if (alive) setUnavailable(true);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });

    return () => {
      alive = false;
    };
  }, [report.id, currentSlice, win.wl, win.ww, mode]);

  useEffect(() => () => {
    if (imgUrl) URL.revokeObjectURL(imgUrl);
  }, []);

  if (mode === "cornerstone" || unavailable) {
    return (
      <>
        {!unavailable && (
          <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: 8 }}>
            <button type="button" className="sm" onClick={() => setMode("slice")}>
              Switch to CT Slice Preview
            </button>
          </div>
        )}
        <EmbeddedDicomViewer
          study={studyObj}
          readOnly={false}
          overlays={toViewerOverlays(report.findings, activeSlice)}
          activeSlice={activeSlice}
          onSliceChange={onSelectSlice}
        />
      </>
    );
  }

  return (
    <section className="dv-shell" aria-label="CT Slice Preview with AI boxes">
      <header className="dv-bar">
        <div className="dv-title">
          <Icon name="image" size={18} />
          <strong>CT · {studyObj.body_part || "Chest"} · Slice #{meta.slice}</strong>
          <small>
            {meta.total ? `of ${meta.total}` : ""}
            {meta.instance ? ` · Inst ${meta.instance}` : ""}
            {meta.source === "pilot-LIDC-IDRI-0229" ? " · LIDC-IDRI-0229" : ""}
          </small>
        </div>
        <div className="dv-tools">
          <button
            type="button"
            className={`sm ${showBoxes ? "primary" : ""}`}
            onClick={() => setShowBoxes((v) => !v)}
          >
            {showBoxes ? "Hide AI boxes" : "Show AI boxes"} ({overlays.length})
          </button>
          <button type="button" className="sm" onClick={() => setMode("cornerstone")}>
            Cornerstone3D Mount
          </button>
        </div>
      </header>

      <div className="cdss-slice-frame">
        {imgUrl ? (
          <img
            src={imgUrl}
            alt={`CT slice ${meta.slice} with AI nodule overlay`}
            className="cdss-slice-img"
          />
        ) : (
          <div className="dv-status">{loading ? "Rendering DICOM slice…" : "Preparing DICOM slice…"}</div>
        )}

        <div className="dv-corner dv-tl">
          <span>{report.patient_name || "Patient"}</span>
          <span>{report.patient_mrn || ""}</span>
        </div>
        <div className="dv-corner dv-tr">
          <span>WL {win.wl} / WW {win.ww}</span>
          <span>Slice #{meta.slice}</span>
        </div>

        {showBoxes && overlays.length > 0 && (
          <svg className="dv-overlay-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="AI finding overlays">
            {overlays.map((box, i) => (
              <g key={box.id || i}>
                <rect x={box.x} y={box.y} width={box.w} height={box.h} className="dv-overlay-rect" />
                <text x={box.x + 1} y={Math.max(4, box.y - 1.2)} className="dv-overlay-label">
                  {box.label}{box.confidence != null ? ` ${Math.round(box.confidence * 100)}%` : ""}
                </text>
              </g>
            ))}
          </svg>
        )}

        <div className="dv-corner dv-bl">
          <span>{overlays.length ? `${overlays.length} AI box(es) on slice` : "No boxes on this slice"}</span>
        </div>
        <div className="dv-corner dv-br">
          <span>{loading ? "LOADING…" : "DICOM SLICE"}</span>
        </div>
      </div>

      <div className="cdss-slice-controls">
        <button
          type="button"
          className="sm"
          disabled={currentSlice <= 0}
          onClick={() => onSelectSlice(Math.max(0, currentSlice - 1))}
        >
          ◀ Prev
        </button>
        <input
          type="range"
          min={0}
          max={Math.max(0, (meta.total || 141) - 1)}
          value={currentSlice}
          onChange={(e) => onSelectSlice(Number(e.target.value))}
          aria-label="Slice index"
        />
        <button
          type="button"
          className="sm"
          disabled={meta.total > 0 && currentSlice >= meta.total - 1}
          onClick={() => onSelectSlice(currentSlice + 1)}
        >
          Next ▶
        </button>
        <select value={winId} onChange={(e) => setWinId(e.target.value)} aria-label="CT window preset">
          {WINDOWS.map((w) => (
            <option key={w.id} value={w.id}>{w.label}</option>
          ))}
        </select>
      </div>
    </section>
  );
}

function PrintableAiReport({ report }) {
  const keptFindings = (report.findings || []).filter((f) => f.review_status !== "rejected");
  const latestReview = (report.reviews || [])[0];
  return createPortal(
    <article className="cdss-print">
      <h1>OncoSphere — AI-Assisted Radiology Report</h1>
      <p className="cdss-print-meta">
        Report #{report.id} · Status: <strong>{report.status.replace("_", " ")}</strong> · Generated: {fmtDate(report.created_at)}
      </p>
      <div className="cdss-print-grid">
        <div><strong>Patient:</strong> {report.patient_name} ({report.patient_mrn})</div>
        <div><strong>Study:</strong> {report.study_description}</div>
        <div><strong>AI Model:</strong> {report.model_name} {report.model_version}</div>
        <div><strong>Confidence / Threshold:</strong> {Math.round((report.overall_confidence || 0) * 100)}% (threshold {Number(report.confidence_threshold ?? 0.5).toFixed(2)})</div>
        <div><strong>Reviewed by:</strong> {report.reviewed_by_name || "—"}</div>
        <div><strong>Reviewed at:</strong> {fmtDate(report.reviewed_at)}</div>
        {report.record && <div><strong>Medical Record:</strong> #{report.record}</div>}
      </div>

      <h2>Diagnostic Summary</h2>
      <p>{report.summary || "No summary provided."}</p>
      {latestReview?.comment && (
        <p><strong>Clinician note:</strong> {latestReview.comment}</p>
      )}

      <h2>Verified Findings ({keptFindings.length})</h2>
      <Table
        head={["#", "Finding", "Slice / Inst", "Diameter", "Box (px)", "Confidence", "Status"]}
        empty="No accepted or edited findings."
        rows={keptFindings.map((f, idx) => {
          const bx = f.location_json?.box_px;
          return (
            <tr key={f.id}>
              <td>{idx + 1}</td>
              <td>
                <strong>{f.edited_text || f.label}</strong>
                {f.edited_text && f.edited_text !== f.label && (
                  <small>AI original: {f.label}</small>
                )}
              </td>
              <td>
                {f.slice_index != null ? `#${f.slice_index}` : "—"}
                {f.instance_number != null ? ` (inst ${f.instance_number})` : ""}
              </td>
              <td>{f.approx_diameter_mm != null ? `${f.approx_diameter_mm} mm` : "—"}</td>
              <td>{bx ? `(${bx.x}, ${bx.y}) ${bx.w}×${bx.h}` : "—"}</td>
              <td>{Math.round((f.confidence || 0) * 100)}%</td>
              <td>{f.review_status}</td>
            </tr>
          );
        })}
      />

      <p className="cdss-print-foot">
        Clinician-verified AI decision-support report. Original DICOM study remains unaltered.
      </p>
    </article>,
    document.body
  );
}

export function ReportDetail({ report, studies, onReviewed, canReview = true }) {
  const [editing, setEditing] = useState(false);
  const [summary, setSummary] = useState(report.summary || "");
  const [comment, setComment] = useState("");
  const [findingEdits, setFindingEdits] = useState({});
  const [records, setRecords] = useState([]);
  const [recordId, setRecordId] = useState(report.record || "");
  const [activeSlice, setActiveSlice] = useState(null);
  const [askReject, setAskReject] = useState(false);
  const [printing, setPrinting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({});

  useEffect(() => {
    if (!printing) return;
    const done = () => setPrinting(false);
    window.addEventListener("afterprint", done);
    const id = requestAnimationFrame(() => window.print());
    return () => {
      cancelAnimationFrame(id);
      window.removeEventListener("afterprint", done);
    };
  }, [printing]);

  useEffect(() => {
    setEditing(false);
    setAskReject(false);
    setSummary(report.summary || "");
    setComment("");
    setFindingEdits({});
    setRecordId(report.record || "");
    setMsg({});
    const firstSlice = report.findings?.find((f) => f.slice_index != null)?.slice_index ?? null;
    setActiveSlice(firstSlice);

    if (report.patient) {
      api(`/records/?patient=${report.patient}`)
        .then((d) => setRecords(Array.isArray(d) ? d : d?.results || []))
        .catch(() => setRecords([]));
    }
  }, [report.id]);

  const studyObj = studies.find((s) => s.id === report.study) || {
    id: report.study,
    modality: "CT",
    body_part: "Chest",
    description: report.study_description,
    patient_name: report.patient_name,
    patient_mrn: report.patient_mrn,
    study_date: fmtDate(report.created_at),
    series: [],
  };

  const submitReview = async (action) => {
    setBusy(true);
    setMsg({});
    try {
      const body = { action, comment };
      if (recordId && (action === "accept" || action === "edit")) {
        body.record = Number(recordId);
      }
      if (action === "edit") {
        body.summary = summary;
        const edits = Object.entries(findingEdits)
          .filter(([, text]) => String(text).trim() !== "")
          .map(([fid, text]) => ({ finding: Number(fid), edited_text: String(text).trim() }));
        if (edits.length) body.finding_edits = edits;
      }
      const updated = await api(`/cdss/reports/${report.id}/review/`, { method: "POST", body });
      setMsg({ ok: true, text: `Report marked as ${updated.status.replace("_", " ")}.` });
      setEditing(false);
      onReviewed(updated);
    } catch (e) {
      setMsg({ ok: false, text: errorText(e) });
    } finally {
      setBusy(false);
    }
  };

  const pending = report.status === "pending_review" && report.job_status === "completed";
  const canPrint = (report.status === "accepted" || report.status === "edited") && report.job_status === "completed";
  const slices = [...new Set((report.findings || []).map((f) => f.slice_index).filter((x) => x != null))];

  return (
    <div className="cdss-grid">
      <div className="card">
        <div className="pc-section-head">
          <div>
            <h3 style={{ margin: 0 }}>
              Report #{report.id} · {report.study_description}
            </h3>
            <small className="hint">
              Patient: <b>{report.patient_name}</b> ({report.patient_mrn}) · Model:{" "}
              <code>{report.model_name} {report.model_version}</code>
            </small>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            {canPrint && (
              <button type="button" className="sm" onClick={() => setPrinting(true)}>
                Print / save as PDF
              </button>
            )}
            <Badge s={report.status} />
          </div>
        </div>
        {printing && <PrintableAiReport report={report} />}

        <div className="cdss-meta-pills" style={{ marginTop: 10 }}>
          <span className="cdss-pill info">
            Confidence: {Math.round((report.overall_confidence || 0) * 100)}%
          </span>
          <span className="cdss-pill">
            Threshold: {Number(report.confidence_threshold ?? 0.5).toFixed(2)}
          </span>
          <span className="cdss-pill">
            Findings: {report.findings?.length || 0}
          </span>
          {report.reviewed_by_name && (
            <span className="cdss-pill ok">
              Reviewed by {report.reviewed_by_name} · {fmtDate(report.reviewed_at)}
            </span>
          )}
        </div>

        <div className="cdss-summary-box">
          <strong>AI Summary:</strong>
          <p style={{ margin: "4px 0 0" }}>{report.summary || "No summary provided."}</p>
        </div>

        <h4 style={{ margin: "0 0 8px" }}>Detected Findings (click a row to inspect slice)</h4>
        <Table
          head={["#", "Finding", "Slice / Inst", "Diameter", "Box (px)", "Conf.", "Status"]}
          empty="No findings above the confidence threshold."
          rows={(report.findings || []).map((f, idx) => {
            const bx = f.location_json?.box_px;
            const isSelected = activeSlice != null && f.slice_index === activeSlice;
            return (
              <tr
                key={f.id}
                className={`cdss-finding-row${isSelected ? " active" : ""}`}
                onClick={() => f.slice_index != null && setActiveSlice(f.slice_index)}
              >
                <td>{idx + 1}</td>
                <td>
                  {editing ? (
                    <input
                      className="cdss-edit-input"
                      type="text"
                      placeholder={f.label}
                      value={findingEdits[f.id] ?? f.edited_text ?? ""}
                      onChange={(e) => setFindingEdits({ ...findingEdits, [f.id]: e.target.value })}
                      onClick={(e) => e.stopPropagation()}
                    />
                  ) : (
                    <>
                      <strong>{f.edited_text || f.label}</strong>
                      {f.edited_text && f.edited_text !== f.label && (
                        <div><small>AI original: {f.label}</small></div>
                      )}
                    </>
                  )}
                </td>
                <td>
                  {f.slice_index != null ? `#${f.slice_index}` : "—"}
                  {f.instance_number != null && <small> (inst {f.instance_number})</small>}
                </td>
                <td>{f.approx_diameter_mm != null ? `${f.approx_diameter_mm} mm` : "—"}</td>
                <td>
                  {bx ? <small>({bx.x}, {bx.y}) {bx.w}×{bx.h}</small> : "—"}
                </td>
                <td>
                  <span className="pc-conf-bar">
                    <span className="pc-conf-track">
                      <span className="pc-conf-fill" style={{ width: `${Math.round((f.confidence || 0) * 100)}%` }} />
                    </span>
                    <strong>{Math.round((f.confidence || 0) * 100)}%</strong>
                  </span>
                </td>
                <td><Badge s={f.review_status} /></td>
              </tr>
            );
          })}
        />

        {pending && canReview && (
          <div className="cdss-review-box">
            <h4 style={{ margin: "0 0 8px" }}>Clinician Review</h4>
            {editing && (
              <label style={{ display: "flex", marginBottom: 10 }}>
                Corrected summary
                <textarea
                  rows={2}
                  value={summary}
                  onChange={(e) => setSummary(e.target.value)}
                />
              </label>
            )}
            <div className="form-row">
              <label style={{ flex: 1 }}>
                Clinical note / comment (optional)
                <input
                  type="text"
                  placeholder="e.g. Verified right upper lobe nodule, schedule follow-up CT"
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                />
              </label>
              {records.length > 0 && (
                <label>
                  Link to medical record
                  <select value={recordId} onChange={(e) => setRecordId(e.target.value)}>
                    <option value="">None</option>
                    {records.map((rec) => (
                      <option key={rec.id} value={rec.id}>
                        Record #{rec.id} ({new Date(rec.created_at).toLocaleDateString()})
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>

            <div className="cdss-actions">
              {!editing ? (
                <>
                  <button type="button" className="primary" disabled={busy} onClick={() => submitReview("accept")}>
                    Accept findings
                  </button>
                  <button type="button" disabled={busy} onClick={() => setEditing(true)}>
                    Edit findings / summary
                  </button>
                  <button type="button" className="danger" disabled={busy} onClick={() => setAskReject(true)}>
                    Reject
                  </button>
                </>
              ) : (
                <>
                  <button type="button" className="primary" disabled={busy} onClick={() => submitReview("edit")}>
                    Save edited review
                  </button>
                  <button type="button" className="ghost" disabled={busy} onClick={() => setEditing(false)}>
                    Cancel edit
                  </button>
                </>
              )}
            </div>
          </div>
        )}

        <Msg m={msg} />
        {askReject && (
          <ConfirmDialog
            tone="danger"
            icon="x"
            title="Reject this AI report?"
            message={`Report #${report.id} (${report.study_description}) will be marked rejected and will not be attached to the patient's medical record.`}
            confirmLabel="Reject report"
            cancelLabel="Keep pending"
            onCancel={() => setAskReject(false)}
            onConfirm={() => { setAskReject(false); submitReview("reject"); }}
          />
        )}
      </div>

      <div>
        {slices.length > 0 && (
          <div className="card" style={{ marginBottom: 12, padding: "12px 16px" }}>
            <div className="form-row" style={{ marginBottom: 0 }}>
              <span className="hint" style={{ fontWeight: 600 }}>Finding slices:</span>
              <button
                type="button"
                className={`sm${activeSlice == null ? " primary" : ""}`}
                onClick={() => setActiveSlice(null)}
              >
                All ({report.findings?.length || 0})
              </button>
              {slices.map((sl) => (
                <button
                  key={sl}
                  type="button"
                  className={`sm${activeSlice === sl ? " primary" : ""}`}
                  onClick={() => setActiveSlice(sl)}
                >
                  Slice #{sl}
                </button>
              ))}
            </div>
          </div>
        )}
        <SlicePreviewViewer
          report={report}
          studyObj={studyObj}
          activeSlice={activeSlice}
          onSelectSlice={setActiveSlice}
        />
      </div>
    </div>
  );
}

function ModelsTab({ isAdmin, models, reloadModels, statusInfo }) {
  const [f, setF] = useState({
    name: "",
    version_tag: "",
    framework: "MONAI",
    dataset_name: "",
    license: "Apache-2.0",
    confidence_threshold: "0.5",
  });
  const [msg, setMsg] = useState({});
  const [busy, setBusy] = useState(false);

  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const registerModel = async (e) => {
    e.preventDefault();
    setBusy(true);
    setMsg({});
    try {
      await api("/cdss/models/", {
        method: "POST",
        body: {
          ...f,
          confidence_threshold: Number(f.confidence_threshold || 0.5),
          split_info: { split_unit: "patient" },
          metrics_json: {},
        },
      });
      setMsg({ ok: true, text: `Model ${f.name} (${f.version_tag}) registered.` });
      setF({ name: "", version_tag: "", framework: "MONAI", dataset_name: "", license: "Apache-2.0", confidence_threshold: "0.5" });
      reloadModels();
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {statusInfo && (
        <div className="cdss-meta-pills">
          <span className={`cdss-pill ${statusInfo.live_inference_ready ? "ok" : "info"}`}>
            {statusInfo.live_inference_ready
              ? "Live MONAI bundle + DICOM pipeline ready"
              : "Pilot output mode (install requirements-ai.txt + bundle for live inference)"}
          </span>
          <span className={`cdss-pill ${statusInfo.bundle_ready ? "ok" : ""}`}>
            Bundle weights: {statusInfo.bundle_ready ? "Found" : "Not mounted"}
          </span>
          <span className={`cdss-pill ${statusInfo.dicom_root_ready ? "ok" : ""}`}>
            DICOM dataset: {statusInfo.dicom_root_ready ? "Found" : "Not mounted"}
          </span>
        </div>
      )}

      {isAdmin && (
        <fieldset>
          <legend>Register AI model version</legend>
          <form onSubmit={registerModel}>
            <div className="form-row">
              <Field label="Model name" placeholder="lung_nodule_ct_detection" value={f.name} onChange={set("name")} required />
              <Field label="Version tag" placeholder="v0.7.0" value={f.version_tag} onChange={set("version_tag")} required />
              <Field label="Framework" value={f.framework} onChange={set("framework")} required />
              <Field label="Dataset" placeholder="LUNA16 / LIDC-IDRI" value={f.dataset_name} onChange={set("dataset_name")} required />
              <Field label="License" value={f.license} onChange={set("license")} />
              <Field label="Threshold" type="number" step="0.05" min="0" max="1" value={f.confidence_threshold} onChange={set("confidence_threshold")} />
              <button type="submit" className="primary" disabled={busy}>Register model</button>
            </div>
          </form>
          <Msg m={msg} />
        </fieldset>
      )}

      <Table
        head={["Model", "Version", "Framework", "Dataset & License", "Eval Metrics"]}
        empty="No AI models registered yet. Run `python manage.py seed_cdss` or register one above."
        rows={models.map((m) => (
          <tr key={m.id}>
            <td><strong>{m.name}</strong></td>
            <td><code>{m.version_tag}</code></td>
            <td>{m.framework}</td>
            <td>
              {m.dataset_name}
              {m.license && <div><small>License: {m.license}</small></div>}
            </td>
            <td>
              {m.metrics_json && Object.keys(m.metrics_json).length > 0 ? (
                <small>
                  {Object.entries(m.metrics_json).slice(0, 3).map(([k, v]) => `${k.split("_")[0]}: ${v}`).join(" · ")}
                </small>
              ) : "—"}
            </td>
          </tr>
        ))}
      />
    </>
  );
}

function Cdss({ me }) {
  const isAdmin = me.role === "admin";
  const [rawTab, setTab] = useQueryState("tab", isAdmin ? "models" : "reports");
  const tab = isAdmin ? "models" : (rawTab === "models" ? "models" : "reports");
  const [statusFilter, setStatusFilter] = useQueryState("status", "all", { replace: true });
  const [reports, reloadReports] = useList("/cdss/reports/");
  const [studies] = useList(isAdmin ? "/imaging/studies/?patient=0" : "/imaging/studies/");
  const [models, reloadModels] = useList("/cdss/models/");
  const [statusInfo, setStatusInfo] = useState(null);

  const [studyId, setStudyId] = useState("");
  const [modelId, setModelId] = useState("");
  const [threshold, setThreshold] = useState("0.5");
  const [selectedId, setSelectedId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({});

  useEffect(() => {
    api("/cdss/models/pipeline-status/").then(setStatusInfo).catch(() => {});
  }, []);

  useEffect(() => {
    if (!studyId && studies.length) setStudyId(String(studies[0].id));
  }, [studies, studyId]);

  useEffect(() => {
    if (!modelId && models.length) setModelId(String(models[0].id));
  }, [models, modelId]);

  useEffect(() => {
    if (!selectedId && reports.length) setSelectedId(reports[0].id);
  }, [reports, selectedId]);

  const runAnalysis = async (e) => {
    e.preventDefault();
    if (!studyId) return;
    setBusy(true);
    setMsg({});
    try {
      const created = await api("/cdss/reports/analyze/", {
        method: "POST",
        body: {
          study: Number(studyId),
          ...(modelId ? { model: Number(modelId) } : {}),
          threshold: Number(threshold || 0.5),
        },
      });
      setMsg({ ok: true, text: `AI report #${created.id} created (Pending review).` });
      setSelectedId(created.id);
      reloadReports();
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    } finally {
      setBusy(false);
    }
  };

  const filteredReports = reports.filter((r) => statusFilter === "all" || r.status === statusFilter);
  const activeReport = reports.find((r) => r.id === selectedId) || filteredReports[0] || null;
  const pendingCount = reports.filter((r) => r.status === "pending_review").length;
  const acceptedCount = reports.filter((r) => r.status === "accepted" || r.status === "edited").length;

  return (
    <>
      <div className="pc-ai-banner" role="note">
        <Icon name="shield" size={20} />
        <div>
          <strong>Clinician review required for all AI outputs</strong>
          <span className="hint">
            MONAI lung nodule detections are decision-support drafts only and never replace clinical judgment. Original DICOM studies are never altered.
          </span>
        </div>
      </div>

      <div className="tiles" style={{ marginBottom: 18 }}>
        <div className="tile accent"><div className="label">AI reports</div><div className="value">{reports.length}</div></div>
        <div className="tile"><div className="label">Pending review</div><div className="value">{pendingCount}</div></div>
        <div className="tile"><div className="label">Accepted / edited</div><div className="value">{acceptedCount}</div></div>
        <div className="tile"><div className="label">Registered models</div><div className="value">{models.length}</div></div>
      </div>

      <div className="segmented">
        {!isAdmin && (
          <button type="button" className={tab === "reports" ? "active" : ""} onClick={() => setTab("reports")}>
            AI Analysis &amp; Review
          </button>
        )}
        <button type="button" className={tab === "models" ? "active" : ""} onClick={() => setTab("models")}>
          Model Registry ({models.length})
        </button>
      </div>

      {isAdmin && (
        <p className="hint" style={{ marginTop: -8, marginBottom: 14 }}>
          Administrators manage the AI model registry and pipeline configuration. Clinical scan analysis and AI report sign-off are restricted to doctors.
        </p>
      )}

      {tab === "models" ? (
        <ModelsTab
          isAdmin={isAdmin}
          models={models}
          reloadModels={reloadModels}
          statusInfo={statusInfo}
        />
      ) : (
        <>
          <fieldset>
            <legend>Run AI inference on imaging study</legend>
            <form onSubmit={runAnalysis}>
              <div className="form-row">
                <label style={{ flex: 1 }}>
                  Imaging study
                  <select value={studyId} onChange={(e) => setStudyId(e.target.value)} required>
                    <option value="">Choose a study…</option>
                    {studies.map((s) => (
                      <option key={s.id} value={s.id}>
                        #{s.id} · {s.patient_name} ({s.patient_mrn}) — {s.modality} {s.body_part} ({s.study_date})
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  AI Model
                  <select value={modelId} onChange={(e) => setModelId(e.target.value)}>
                    {models.length === 0 && <option value="">No model registered</option>}
                    {models.map((m) => (
                      <option key={m.id} value={m.id}>{m.name} ({m.version_tag})</option>
                    ))}
                  </select>
                </label>
                <label>
                  Confidence threshold
                  <input
                    type="number"
                    min="0"
                    max="1"
                    step="0.05"
                    value={threshold}
                    onChange={(e) => setThreshold(e.target.value)}
                    style={{ width: 110 }}
                  />
                </label>
                <button type="submit" className="primary" disabled={busy || !studyId}>
                  {busy ? "Analyzing…" : "Run AI analysis"}
                </button>
              </div>
            </form>
            <Msg m={msg} />
          </fieldset>

          <div className="form-row" style={{ justifyContent: "space-between" }}>
            <div className="segmented" style={{ marginBottom: 8 }}>
              {[
                ["all", "All"],
                ["pending_review", "Pending review"],
                ["accepted", "Accepted"],
                ["edited", "Edited"],
                ["rejected", "Rejected"],
              ].map(([val, lbl]) => (
                <button
                  key={val}
                  type="button"
                  className={statusFilter === val ? "active" : ""}
                  onClick={() => setStatusFilter(val)}
                >
                  {lbl}
                </button>
              ))}
            </div>
            <button type="button" className="sm" onClick={reloadReports}>Refresh</button>
          </div>

          <Table
            head={["Generated", "Patient", "Study", "Model", "Confidence", "Findings", "Status", ""]}
            empty="No AI reports yet. Run AI analysis on an imaging study above."
            rows={filteredReports.map((r) => (
              <tr key={r.id} className={activeReport?.id === r.id ? "cdss-finding-row active" : "cdss-finding-row"} onClick={() => setSelectedId(r.id)}>
                <td>{fmtDate(r.created_at)}</td>
                <td>
                  <strong>{r.patient_name}</strong>
                  <div><small>{r.patient_mrn}</small></div>
                </td>
                <td>{r.study_description}</td>
                <td><code>{r.model_version}</code></td>
                <td>
                  <span className="pc-conf-bar">
                    <span className="pc-conf-track">
                      <span className="pc-conf-fill" style={{ width: `${Math.round((r.overall_confidence || 0) * 100)}%` }} />
                    </span>
                    <strong>{Math.round((r.overall_confidence || 0) * 100)}%</strong>
                  </span>
                </td>
                <td>{r.findings?.length || 0}</td>
                <td><Badge s={r.status} /></td>
                <td>
                  <button type="button" className={`sm${activeReport?.id === r.id ? " primary" : ""}`} onClick={(e) => { e.stopPropagation(); setSelectedId(r.id); }}>
                    {r.status === "pending_review" ? "Review" : "Inspect"}
                  </button>
                </td>
              </tr>
            ))}
          />

          {activeReport && (
            <ReportDetail
              report={activeReport}
              studies={studies}
              onReviewed={() => reloadReports()}
            />
          )}
        </>
      )}
    </>
  );
}

export default {
  id: "cdss",
  label: "AI Reports",
  description: "MONAI lung nodule detection, confidence review, and clinician sign-off.",
  order: 55,
  roles: ["clinical", "admin"],
  Component: Cdss,
};
