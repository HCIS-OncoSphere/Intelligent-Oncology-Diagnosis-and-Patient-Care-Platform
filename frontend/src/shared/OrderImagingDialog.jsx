// Native <dialog> for ordering imaging from a visit (POST /api/orders/, triggers HL7 ORM)
// or uploading real DICOM files to Orthanc / syncing an existing Orthanc study for the patient.
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { Icon } from "./Icon.jsx";
import { Msg, errorText } from "./ui.jsx";
import "./order-imaging.css";

export const MODALITIES = [
  ["CT", "CT"],
  ["MR", "MRI"],
  ["PT", "PET"],
  ["CR", "X-ray"],
  ["US", "Ultrasound"],
  ["OT", "Other"],
];

const QUICK_PARTS = ["Chest", "Abdomen", "Brain", "Pelvis", "Spine", "Breast"];

const fmtVisit = (a) => {
  if (!a?.start_time) return null;
  const d = new Date(a.start_time);
  return d.toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
};

export function OrderImagingDialog({
  appointment = null,
  patient = null,
  orderId = null,
  canOrder = true,
  initialMode = null,
  initialValues = null,
  onClose,
  onDone,
}) {
  const ref = useRef(null);
  const defaultMode = initialMode || (canOrder ? "order" : "study");
  const [mode, setMode] = useState(defaultMode);
  const [modality, setModality] = useState(initialValues?.modality || "CT");
  const [bodyPart, setBodyPart] = useState(initialValues?.body_part || "");
  const [description, setDescription] = useState(initialValues?.description || "");
  const [files, setFiles] = useState([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  const patientId = appointment?.patient ?? patient?.id;
  const patientName = appointment?.patient_name || patient?.name || `Patient #${patientId}`;
  const patientMrn = appointment?.patient_mrn || patient?.mrn || "";
  const visitText = fmtVisit(appointment);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    d.showModal();
    return () => { if (d.open) d.close(); };
  }, []);

  const markOrderCompleted = async (study) => {
    if (!orderId || !study) return false;
    const label = [study.modality, study.body_part].filter(Boolean).join(" ") || "Study";
    try {
      await api(`/orders/${orderId}/result/`, {
        method: "POST",
        body: {
          result_text: `DICOM study #${study.id} uploaded (${label}, UID: ${study.orthanc_study_uid})`,
        },
      });
      return true;
    } catch {
      return false;
    }
  };

  const syncFromOrthanc = async () => {
    if (busy || !patientMrn) return;
    setErr(null);
    setBusy(true);
    try {
      const synced = await api("/imaging/studies/sync/", {
        method: "POST",
        body: { mrn: patientMrn },
      });
      const first = Array.isArray(synced) ? synced[0] : synced;
      const orderCompleted = await markOrderCompleted(first);
      const count = Array.isArray(synced) ? synced.length : 1;
      onDone?.(
        `Synced ${count} DICOM ${count === 1 ? "study" : "studies"} from Orthanc${orderCompleted ? " · pending order marked completed" : ""}.`,
        { kind: "study", data: first },
      );
    } catch (x) {
      setErr({ ok: false, text: errorText(x) });
    } finally {
      setBusy(false);
    }
  };

  const submit = async (e) => {
    e.preventDefault();
    if (busy || !patientId) return;
    setErr(null);

    if (mode === "study" && files.length === 0) {
      setErr({ ok: false, text: "Select at least one DICOM (.dcm) or .zip file to upload, or sync from Orthanc." });
      return;
    }

    setBusy(true);
    try {
      if (mode === "order") {
        const order = await api("/orders/", {
          method: "POST",
          body: {
            patient: Number(patientId),
            appointment: appointment?.id ? Number(appointment.id) : null,
            order_type: "imaging",
            modality,
            body_part: bodyPart.trim(),
            description: description.trim(),
          },
        });
        const label = [order.modality, order.body_part].filter(Boolean).join(" ") || order.description || "Imaging";
        onDone?.(`Imaging ordered (${label})${appointment?.id ? ` for visit #${appointment.id}` : ""}.`, { kind: "order", data: order });
      } else {
        const fd = new FormData();
        fd.append("patient", String(patientId));
        if (appointment?.id) fd.append("appointment", String(appointment.id));
        if (bodyPart.trim()) fd.append("body_part", bodyPart.trim());
        if (description.trim()) fd.append("description", description.trim());
        for (const f of files) fd.append("files", f);

        const res = await fetch("/api/imaging/orthanc-studies/upload/", {
          method: "POST",
          headers: { Authorization: `Bearer ${localStorage.getItem("access")}` },
          body: fd,
        });
        const payload = await res.json().catch(() => ({}));
        if (!res.ok) throw payload;

        const uploaded = Array.isArray(payload.studies) ? payload.studies[0] : payload;
        const label = [uploaded?.modality || modality, uploaded?.body_part || bodyPart].filter(Boolean).join(" ") || "Study";
        const orderCompleted = await markOrderCompleted(uploaded);
        onDone?.(
          `DICOM scan uploaded (${label})${appointment?.id ? ` and linked to visit #${appointment.id}` : ""}${orderCompleted ? " · pending order marked completed" : ""}.`,
          { kind: "study", data: uploaded },
        );
      }
    } catch (x) {
      setErr({ ok: false, text: errorText(x) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={ref}
      className="confirm oi-dialog"
      aria-labelledby="oi-title"
      onClose={onClose}
      onClick={(e) => { if (e.target === ref.current && !busy) onClose(); }}
    >
      <header className="oi-head">
        <div>
          <h2 id="oi-title">{mode === "order" ? "Order imaging" : "Upload / sync DICOM scan"}</h2>
          <p className="oi-sub">
            <strong>{patientName}</strong>
            {patientMrn ? ` · ${patientMrn}` : ""}
            {visitText ? ` · Visit ${visitText}` : ""}
          </p>
        </div>
        <button type="button" className="icon-btn" onClick={onClose} disabled={busy} aria-label="Close">
          <Icon name="x" size={18} />
        </button>
      </header>

      {canOrder ? (
        <div className="segmented oi-mode" role="tablist" aria-label="Imaging action">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "order"}
            className={mode === "order" ? "active" : ""}
            onClick={() => { setMode("order"); setErr(null); }}
          >
            Order imaging
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "study"}
            className={mode === "study" ? "active" : ""}
            onClick={() => { setMode("study"); setErr(null); }}
          >
            Upload completed scan
          </button>
        </div>
      ) : (
        <p className="hint oi-note">
          Clinical doctors place new imaging orders; reception/admin staff can upload DICOM files or sync completed studies from Orthanc.
        </p>
      )}

      <form className="stack oi-form" onSubmit={submit}>
        <div className="grid-2">
          {mode === "order" && (
            <label>
              Modality
              <select value={modality} onChange={(e) => setModality(e.target.value)} disabled={busy}>
                {MODALITIES.map(([val, lbl]) => <option key={val} value={val}>{lbl}</option>)}
              </select>
            </label>
          )}
          <label style={mode === "study" ? { gridColumn: "1 / -1" } : undefined}>
            Body part
            <input
              type="text"
              placeholder="e.g. Chest, Abdomen, Brain"
              value={bodyPart}
              onChange={(e) => setBodyPart(e.target.value)}
              maxLength={100}
              required={mode === "order"}
              disabled={busy}
            />
          </label>
        </div>

        <div className="oi-chips" aria-label="Quick body parts">
          {QUICK_PARTS.map((part) => (
            <button
              key={part}
              type="button"
              className={`sm${bodyPart.toLowerCase() === part.toLowerCase() ? " primary" : ""}`}
              onClick={() => setBodyPart(part)}
              disabled={busy}
            >
              {part}
            </button>
          ))}
        </div>

        {mode === "study" && (
          <>
            <label>
              DICOM files (.dcm or .zip)
              <input
                type="file"
                multiple
                accept=".dcm,.dicom,.zip,application/dicom,application/zip"
                onChange={(e) => setFiles(Array.from(e.target.files || []))}
                disabled={busy}
              />
              <small className="hint">
                {files.length > 0
                  ? `${files.length} file${files.length === 1 ? "" : "s"} selected · uploads directly to Orthanc and links real series.`
                  : "Upload real DICOM files so the study opens immediately in the viewer with valid series."}
              </small>
            </label>
            {patientMrn && (
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
                <span className="hint">Already uploaded in Orthanc under {patientMrn}?</span>
                <button type="button" className="sm" onClick={syncFromOrthanc} disabled={busy}>
                  Sync from Orthanc
                </button>
              </div>
            )}
          </>
        )}

        <label>
          {mode === "order" ? "Clinical indication / notes" : "Study description (optional)"}
          <textarea
            rows={2}
            maxLength={200}
            placeholder={mode === "order" ? "e.g. Staging CT chest with contrast; evaluate lung nodule" : "e.g. Chest CT w/ contrast"}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            disabled={busy}
          />
        </label>

        {mode === "order" && (
          <p className="hint oi-note">
            Creates a clinical imaging order linked to this visit and dispatches an HL7 ORM message automatically.
          </p>
        )}

        <Msg m={err} />

        <div className="oi-actions">
          <button type="button" onClick={onClose} disabled={busy}>Cancel</button>
          <button type="submit" className="primary with-icon" disabled={busy}>
            <Icon name="image" size={16} />
            {busy ? "Saving…" : mode === "order" ? "Place imaging order" : "Upload & link scan"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
