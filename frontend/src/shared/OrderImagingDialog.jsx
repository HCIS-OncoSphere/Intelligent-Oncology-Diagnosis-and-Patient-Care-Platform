// Native <dialog> for ordering imaging from a visit (POST /api/orders/, triggers HL7 ORM)
// or uploading real DICOM files to Orthanc / syncing an existing Orthanc study for the patient.
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { Icon } from "./Icon.jsx";
import {
  BodyPartPicker,
  ImagingItemsEditor,
  MODALITIES,
  joinBodyParts,
  makeDefaultItem,
  parseBodyParts,
  validateImagingItems,
} from "./ImagingOrderFields.jsx";
import { Msg, errorText } from "./ui.jsx";
import "./order-imaging.css";

export { MODALITIES };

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
  const mode = canOrder ? "order" : (initialMode || "study");
  const [items, setItems] = useState(() => [makeDefaultItem([], initialValues)]);
  const [studyBodyParts, setStudyBodyParts] = useState(() => parseBodyParts(initialValues?.body_part || ""));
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

    if (mode === "order") {
      const validationErr = validateImagingItems(items);
      if (validationErr) {
        setErr({ ok: false, text: validationErr });
        return;
      }
    } else if (files.length === 0) {
      setErr({ ok: false, text: "Select at least one DICOM (.dcm) or .zip file to upload, or sync from Orthanc." });
      return;
    }

    setBusy(true);
    try {
      if (mode === "order") {
        const created = [];
        for (const item of items) {
          const order = await api("/orders/", {
            method: "POST",
            body: {
              patient: Number(patientId),
              appointment: appointment?.id ? Number(appointment.id) : null,
              order_type: "imaging",
              modality: item.modality,
              body_part: joinBodyParts(item.bodyParts),
              description: description.trim(),
            },
          });
          created.push(order);
        }
        const labels = created
          .map((o) => [o.modality, o.body_part].filter(Boolean).join(" ") || o.description || "Imaging")
          .join(", ");
        const prefix = created.length === 1 ? "Imaging ordered" : `${created.length} imaging orders placed`;
        onDone?.(
          `${prefix} (${labels})${appointment?.id ? ` for visit #${appointment.id}` : ""}.`,
          { kind: "order", data: created[0], all: created },
        );
      } else {
        const bpText = joinBodyParts(studyBodyParts);
        const fd = new FormData();
        fd.append("patient", String(patientId));
        if (appointment?.id) fd.append("appointment", String(appointment.id));
        if (bpText) fd.append("body_part", bpText);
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
        const label = [uploaded?.modality || initialValues?.modality, uploaded?.body_part || bpText].filter(Boolean).join(" ") || "Study";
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

      {!canOrder && (
        <p className="hint oi-note">
          Clinical doctors place new imaging orders; reception/admin staff can upload DICOM files or sync completed studies from Orthanc.
        </p>
      )}

      <form className="stack oi-form" onSubmit={submit}>
        {mode === "order" ? (
          <ImagingItemsEditor items={items} onChange={setItems} disabled={busy} />
        ) : (
          <div style={{ marginBottom: 12 }}>
            <BodyPartPicker
              values={studyBodyParts}
              onChange={setStudyBodyParts}
              disabled={busy}
              label="Body part(s) (optional)"
            />
          </div>
        )}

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
            Creates {items.length === 1 ? "an imaging order" : `${items.length} imaging orders`} linked to this visit and dispatches HL7 ORM automatically.
          </p>
        )}

        <Msg m={err} />

        <div className="oi-actions">
          <button type="button" onClick={onClose} disabled={busy}>Cancel</button>
          <button type="submit" className="primary with-icon" disabled={busy}>
            <Icon name="image" size={16} />
            {busy
              ? "Saving…"
              : mode === "order"
                ? (items.length > 1 ? `Place ${items.length} imaging orders` : "Place imaging order")
                : "Upload & link scan"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
